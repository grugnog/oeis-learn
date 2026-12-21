"""Private visible-only CPU replay. No live solver selector or result cache."""

import json
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
from itertools import batched
from multiprocessing import get_context
from pathlib import Path
from resource import RUSAGE_CHILDREN, getrusage
from socket import socketpair
from time import monotonic, monotonic_ns, process_time_ns

from oeis_learn import _native, validate_solver_fit_seconds
from oeis_learn.workers import TRANSPORT_SECONDS, SolverConnection

from .. import trial_fitting
from ..sampler_files import file_digest, write_json
from ..trial_records import digest
from ..trial_workstation import milestone
from . import reporting

# 'presolve' includes all incumbent presolve rules, stopping at the SMT boundary.
PLANS = {
    "reference": ("fast", "z3"),
    "replace": ("bounded", "z3"),
    "supplement": ("fast", "bounded", "z3"),
    "no_z3": ("fast", "bounded", "presolve"),
    "challenger": ("fast", "cvc5"),
}


def _inputs(cases):
    result = []
    seen = set()
    for case in cases:
        key = case["id"]
        prompt = case["prompt"]
        family = case.get("family", "other")
        if (
            not isinstance(key, str)
            or not key
            or key in seen
            or family not in {"fast", "single", "multiple", "control", "other"}
            or prompt.get("entry", case["entry"]) != case["entry"]
            or type(case.get("known", False)) is not bool
            or "(param.get " not in case["structure"]
        ):
            raise ValueError("invalid development cohort")
        visible = {
            "entry": case["entry"],
            "revision": "replay",
            "terms": prompt["terms"],
        }
        trial_fitting.fit_identity({"prompt": visible, "cursor": 0, "structure": case["structure"]})
        trial_fitting._positions(case["subset"], len(visible["terms"]))
        # Project explicitly. No archive assignment or other terms enter either worker.
        result.append(
            {
                "id": key,
                "family": family,
                "entry": case["entry"],
                "structure": case["structure"],
                "terms": visible["terms"],
                "subset": case["subset"],
                "known": case.get("known", False),
            }
        )
        seen.add(key)
    if not result:
        raise ValueError("empty development cohort")
    return result


def _prepare(plan):
    native = _native.trial_fit
    if "cvc5" in plan or any(isinstance(step, dict) for step in plan):
        import cvc5  # noqa: F401 - charge library import to cold worker setup

        from . import policies
        from .challenger import fit

    def execute(mode, source, selected, terms, subset, seconds):
        if isinstance(mode, dict):
            return policies.fit(mode, source, selected, seconds)
        if mode == "cvc5":
            return fit(source, selected, terms, subset, seconds)
        return json.loads(native(source, selected, mode))

    return execute


def _kind(step):
    return "policy" if isinstance(step, dict) else step


def _serve(connection, plan, prepare, seconds):
    """One fresh interpreter per strategy. Return early receipts before a slow engine."""
    with closing(connection):
        execute = prepare(plan)
        connection.send("ready")
        while request := connection.recv():
            source, terms, subset = request
            start = monotonic_ns()
            connection.send(start)
            selected = [terms[i] for i in subset]
            for step in plan:
                mode = _kind(step)
                before, cpu = monotonic_ns(), process_time_ns()
                remaining = seconds - (before - start) / 1e9
                if remaining <= 0:
                    return
                answer = execute(step, source, selected, terms, subset, remaining)
                status = answer["outcome"]
                calls = answer["engine_calls"]
                if (
                    status not in trial_fitting.FIT_OUTCOMES | {"timeout"}
                    or type(calls) is not int
                    or not 0 <= calls <= (2 if mode == "policy" else 1)
                    or (calls and mode not in ("z3", "cvc5", "policy"))
                ):
                    raise ValueError("invalid solver reply")
                done, used = monotonic_ns(), process_time_ns()
                connection.send(
                    (
                        done,
                        used,
                        {
                            "mode": mode,
                            **({"attempts": answer["attempts"]} if mode == "policy" else {}),
                            "ns": done - before,
                            "cpu_ns": used - cpu,
                            "calls": calls,
                            "outcome": status,
                            "binding": answer.get("assignment") if status == "fitted" else None,
                        },
                    )
                )
                if status != "needs_solver":
                    break


def _children_cpu():
    usage = getrusage(RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1e9)


class _Worker:
    def __init__(self, plan, seconds, oracle):
        self.oracle = oracle
        self.plan = plan
        self.seconds = seconds
        self.process = None

    def start(self):
        left, right = socketpair()
        self.pipe = SolverConnection(left)
        self.before = _children_cpu()
        self.cpu = 0
        with right:
            self.process = get_context("spawn").Process(
                target=_serve,
                args=(SolverConnection(right), self.plan, _prepare, self.seconds),
                daemon=True,
            )
            self.process.start()
        if self.pipe.recv(monotonic() + TRANSPORT_SECONDS) != "ready":
            raise RuntimeError("solver replay worker failed to initialize")

    def close(self):
        if self.process is not None:
            if self.process.is_alive():
                self.process.kill()
            self.pipe.close()
            self.process.join()
            self.process.close()
            self.process = None
            # Only this one subprocess runs at a time. Charge startup and killed
            # work too, including attempts unable to send their own CPU timer.
            self.cpu = max(self.cpu, _children_cpu() - self.before)

    def attempt(self, case, last):
        begin, owner = monotonic_ns(), process_time_ns()
        cold = self.process is None
        if cold:
            self.start()
        previous = self.cpu
        sent = monotonic_ns()
        started = None
        stages = []
        failed = False
        try:
            transport = sent / 1e9 + TRANSPORT_SECONDS
            self.pipe.send((case["structure"], case["terms"], case["subset"]), transport)
            started = self.pipe.recv(transport)
            # A single absolute cutoff includes each first pass and any fallback.
            deadline = started / 1e9 + self.seconds
            for step in self.plan:
                mode = _kind(step)
                done, self.cpu, stage = self.pipe.recv(deadline)
                if stage["mode"] != mode:
                    raise ValueError("out-of-order solver reply")
                if done / 1e9 > deadline:
                    # The call count is known even if the result arrived too late.
                    stage.update(outcome="timeout", binding=None)
                    failed = True
                stages.append(stage)
                if stage["outcome"] != "needs_solver":
                    break
        except (OSError, EOFError) as error:
            timed_out = started is not None and (
                isinstance(error, TimeoutError) or monotonic() >= deadline
            )
            if not timed_out:
                traceback.print_exc()
            mode = _kind(self.plan[len(stages)])
            stages.append(
                {
                    "mode": mode,
                    "outcome": "timeout" if timed_out else "infrastructure",
                    "calls": None if mode in ("z3", "cvc5", "policy") else 0,
                    "binding": None,
                }
            )
            failed = True
        end = monotonic_ns()
        # A cooperative sublimit can finish normally with time left.
        failed |= stages[-1]["outcome"] == "timeout" and stages[-1]["mode"] != "policy"
        if failed or last:
            self.close()
        closed = monotonic_ns()
        final = stages[-1]
        if final["outcome"] == "fitted":
            checked = self.oracle.submit(trial_fitting.verify, case, final["binding"]).result()
        else:
            checked = {"status": final["outcome"], "full": False}
        return dict(
            id=case["id"],
            family=case["family"],
            stages=stages,
            binding=final["binding"],
            **checked,
            cold=cold,
            setup_ns=sent - begin if cold else 0,
            queue_ns=(started or end) - sent,
            service_ns=end - sent,
            elapsed_ns=end - started if started else None,
            retirement_ns=closed - end if failed or last else 0,
            cpu_ns=process_time_ns() - owner + self.cpu - previous,
            fit_cpu_ns=sum(s["cpu_ns"] for s in stages)
            if checked["status"] == "verified"
            else None,
            oracle_ns=monotonic_ns() - closed if final["outcome"] == "fitted" else 0,
            total_ns=monotonic_ns() - begin,
        )


def _pin(cases, seconds):
    def package(name):
        try:
            return version(name)
        except PackageNotFoundError:
            return None

    files = [
        Path(__file__),
        Path(trial_fitting.__file__),
        Path(_native.__file__),
        Path(__file__).with_name("challenger.py"),
    ]
    return digest(
        [
            cases,
            PLANS,
            seconds,
            package("cvc5"),
            package("z3-solver"),
            [file_digest(path) if path.is_file() else None for path in files],
        ]
    )


def _arm(cases, name, directory, pin, seconds, *, plan=None):
    records = []
    milestone(f"solver {name} | {len(cases)} visible cases")
    # The frozen WASM runtime lives in a native thread-local. A fresh verification
    # thread keeps later strategies from inheriting earlier compilation and caches.
    with (
        ThreadPoolExecutor(max_workers=1) as oracle,
        closing(_Worker(plan or PLANS[name], seconds, oracle)) as worker,
    ):
        for number, chunk in enumerate(batched(cases, 64)):
            path = directory / name / f"{number:06}.json"
            key = (pin, name, number)
            rows = []
            if path.exists():
                receipt = json.loads(path.read_bytes())
                rows = receipt["rows"]
                if receipt["seal"] != digest((key, rows)) or (
                    [row["id"] for row in rows] != [case["id"] for case in chunk[: len(rows)]]
                ):
                    raise ValueError("invalid solver receipt")
            saved = monotonic()
            for case in chunk[len(rows) :]:
                n = len(records) + len(rows) + 1
                row = worker.attempt(case, n == len(cases))
                rows.append(row)
                # Bound lost work on a slow fit without fsync for each easy case.
                if len(rows) == len(chunk) or monotonic() - saved >= 2:
                    write_json(path, {"rows": rows, "seal": digest((key, rows))})
                    saved = monotonic()
                    milestone(f"solver {name} | {n}/{len(cases)} | {row['status']}")
            records.extend(rows)
    return records


def run(cases, directory, *, seconds=30):
    """Replay every matched case. Receipts resume this experiment only."""
    cases = _inputs(cases)
    seconds = validate_solver_fit_seconds(seconds)
    directory = Path(directory)
    pin = _pin(cases, seconds)
    manifest = directory / "identity.json"
    if manifest.exists() and json.loads(manifest.read_bytes()) != pin:
        raise ValueError("incompatible solver replay")
    if not manifest.exists():
        write_json(manifest, pin)
    known = {case["id"]: case["structure"] for case in cases if case["known"]}
    arms = {name: _arm(cases, name, directory, pin, seconds) for name in PLANS}
    return dict(
        seconds=seconds,
        plans={k: list(v) for k, v in PLANS.items()},
        **reporting.summary(arms, known),
    )
