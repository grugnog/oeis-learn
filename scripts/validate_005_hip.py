#!/usr/bin/env python3
"""Run and resume the Spec 005 HIP comparison on disposable copies."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from statistics import median


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from assessment import sampler_workstation as workstation
from assessment.sampler_files import atomic_output, catalog_identity, checkpoint, file_digest, stopped_source, write_json as write
from assessment.sampler_validation import (
    DECODER_VARIANTS, IncompleteEvidence, MODES, VARIANTS, WORKLOAD_SETTINGS, alternating, checks_criteria,
    comparison_variants,
    compiler_evidence, decision, discovery_arm, fixed_evidence, stage_problem, summarize_trace, trace_evidence,
    trace_panels, variant_evidence, window_accounting,
)


REVIEW_FILES = ("manifest.json", "evidence.json", "result.json", "attempts.json")
REVIEW_LIMIT = 30 << 20
PROBE = """
import hashlib, json, sys, torch
from oeis_learn import _native
from oeis_learn.qualification import POLICY
from oeis_learn.run import discovery_settings
if _native.build_revision() != sys.argv[1]:
    raise ValueError("installed learner differs from the pinned checkout")
if not torch.version.hip or not torch.cuda.is_available():
    raise ValueError("no HIP device available")
print(json.dumps(dict(torch=str(torch.__version__), rocm=torch.version.hip,
                      gpu=torch.cuda.get_device_name(), arch=torch.cuda.get_device_properties(0).gcnArchName,
                      guest_sha256=hashlib.sha256(_native.guest_bytes()).hexdigest(),
                      vocabulary=_native.vocabulary(),
                      discovery=dict(discovery_settings(), qualification_policy=POLICY))))
"""


class ValidationBudget(RuntimeError):
    pass


def output_bytes(output):
    return sum(path.stat().st_blocks * 512 for path in output.rglob("*")
               if not path.is_symlink() and path.is_file())


def duration(seconds):
    hours, remainder = divmod(round(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


class ValidationProgress:
    steps = ("capture", "image", "checks", "compiler", "trace", "fixed", "pair1", "pair2", "pair3", "recheck", "review")

    def __init__(self, output, wall, limit, *, bakeoff=()):
        if bakeoff:
            trials = tuple(f"{name}/{stage}" for name in bakeoff for stage in ("checks", "trace", "fixed"))
            self.steps = ("capture", "image", *trials, "pair1", "pair2", "pair3", "recheck", "review")
        self.start = self.since = time.monotonic()
        self.path = output / "progress.jsonl"
        self.wall, self.summary = wall, {}
        self.output, self.limit = output, limit
        self.interval = 30
        self.stage, self.message, self.eta = "preflight", "Preparing validation", None
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.thread = threading.Thread(target=self.heartbeat, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()

    def note(self, stage, message, *, status="progress", eta_s=None):
        with self.lock:
            if self.stage != stage:
                self.since = time.monotonic()
            self.stage, self.message = stage, message
            self.eta = time.monotonic() + eta_s if eta_s else None
            self.emit(status)

    def emit(self, status):
        now = time.monotonic()
        elapsed = now - self.start
        left = max(0, self.wall - elapsed)
        peak = self.summary.get("peak_bytes", 0)
        step = self.steps.index(self.stage) + 1 if self.stage in self.steps else 0
        stamp = time.strftime("%H:%M:%S UTC", time.gmtime())
        row = dict(stage=self.stage, status=status, step=step, steps=len(self.steps), time=stamp,
                   elapsed_s=elapsed, stage_s=now - self.since, wall_left_s=left, peak_bytes=peak, message=self.message)
        line = (f"[{stamp}] {step:02}/{len(self.steps)} {self.stage} {status} | {self.message}"
                f" | stage {duration(now - self.since)}, elapsed {duration(elapsed)}")
        if self.eta:
            row["eta_s"] = max(0, self.eta - now)
            line += " | current task estimate " + (duration(row["eta_s"]) + " left" if self.eta > now else "overrun")
        line += f" | wall budget left {duration(left)}, peak {peak / (1 << 30):.2f} GiB"
        print(line, file=sys.stderr, flush=True)
        with self.path.open("a") as log:
            print(json.dumps(row), file=log)

    def heartbeat(self):
        while not self.stop.wait(self.interval):
            try:
                used = output_bytes(self.output)
            except FileNotFoundError:
                continue  # A private arm finished and removed its copy during sampling.
            if used > self.limit:
                os.kill(os.getpid(), signal.SIGUSR1)
                return
            with self.lock:
                self.summary["peak_bytes"] = max(used, self.summary.get("peak_bytes", 0))
                self.emit("running")


@contextmanager
def limits(seconds):
    def stop(signum, _):
        reason = "scratch budget exceeded" if signum == signal.SIGUSR1 else "wall budget elapsed"
        raise ValidationBudget(reason)

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGUSR1, signal.SIGALRM)}
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


@contextmanager
def device_lock(render):
    path = Path(tempfile.gettempdir()) / f"oeis-spec005-{os.getuid()}-{render.name}.lock"
    with path.open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another Spec 005 comparison is using this device") from error
        yield


def read(path):
    return json.loads(path.read_text())


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


ARM_FILES = ("before.json", "first-live.json", "system-start.json", "system-end.json", "after.json",
             "ordinary-outcome.json", "reopen.json", "visible-index.json", "phases.jsonl", "pauses.json",
             "system-progress.jsonl", "arm-timing.json", "shutdown.json", "last-live.json", "terminal-progress.json")


def manifest_key(manifest):
    return fingerprint({key: value for key, value in manifest.items() if key != "fixed_replay"})


def stage_files(directory, name):
    if name.startswith("pair"):
        paths = [directory / mode / file for mode in MODES for file in ("arm.json", *ARM_FILES)]
    else:
        paths = [directory / "result.json"]
        if name == "trace":
            paths.extend(directory / f"{mode}{suffix}.trace.json" for mode in MODES for suffix in ("", ".ordinary-1", ".ordinary-2", ".ordinary-3", ".tail"))
    return {str(path.relative_to(directory)): file_digest(path) for path in paths if path.is_file()}


class Receipts:
    """Reuse verified evidence with its exact dependency attempts and on-disk outputs."""

    def __init__(self, output, identity):
        self.output = Path(output)
        self.manifest = identity
        self.identity = manifest_key(identity)
        self.output.mkdir(parents=True, exist_ok=True)
        self.stages = {}
        self.selected = {}

    def attempts(self):
        records = []
        for path in sorted((self.output / "attempts").glob("*/attempt.json")):
            try:
                record = read(path)
                if record["manifest"] != self.identity:
                    continue
                if "evidence_sha256" in record:
                    evidence = path.parent / "payload.json"
                    payload = read(evidence)
                    if (fingerprint(payload) != record["evidence_sha256"]
                            or file_digest(evidence) != record["payload_sha256"]):
                        raise ValueError("retained stage payload digest changed")
                    record["payload"] = payload
            except (OSError, ValueError, KeyError) as error:
                record = dict(stage="unknown", manifest=self.identity, attempt=path.parent.name, status="incomplete",
                              evidence_error=f"cannot read retained attempt: {error}", started_ns=0)
            record["arms"] = []
            for mode in MODES:
                arm = path.parent / mode / "arm.json"
                if arm.is_file():
                    try:
                        record["arms"].append(read(arm))
                    except (OSError, ValueError) as error:
                        record["evidence_error"] = f"cannot read retained arm {arm}: {error}"
            records.append(record)
        return sorted(records, key=lambda row: (row["started_ns"], row["attempt"]))

    def verify_outputs(self, name, payload, files, directory):
        if stage_problem(payload):
            return
        if name in ("checks", "trace", "fixed"):
            variant_evidence(name, payload, self.manifest)
        if name == "checks":
            criteria = checks_criteria(payload, self.manifest)
            for criterion, result in criteria.items():
                if result["status"] == "failed":
                    raise ValueError(f"{criterion}: {result['reason']}")
                if result["status"] == "incomplete":
                    raise IncompleteEvidence(f"{criterion}: {result['reason']}")
        elif name == "trace":
            trace_evidence(payload, self.stages["checks"])
            for suffix, panel in trace_panels(payload):
                for mode in MODES:
                    row = panel[mode]
                    trace = f"{mode}{suffix}.trace.json"
                    if row["trace_sha256"] != files[trace]:
                        raise IncompleteEvidence(f"{trace} differs from its retained digest")
                    observed = summarize_trace(read(directory / trace)["traceEvents"],
                                               decoder=self.manifest.get("format") == 4)
                    if any(row[key] != value for key, value in observed.items()):
                        raise IncompleteEvidence(f"{trace} differs from its decoded events")
        elif name == "fixed":
            fixed_evidence(self.stages["trace"], payload, self.stages["checks"], self.manifest)
        elif name == "compiler":
            compiler_evidence(payload, self.stages["checks"])
        else:
            if payload["order"] != alternating(int(name[-1])):
                raise ValueError("invalid discovery order")
            for mode in MODES:
                if not all(f"{mode}/{file}" in files for file in ("arm.json", *ARM_FILES)):
                    raise IncompleteEvidence(f"{mode} is missing retained arm evidence")
                arm = payload[mode]
                report = directory / mode
                journal = read(report / "arm.json")
                endpoints = arm_endpoints(report)
                if (journal["mode"] != mode or journal["status"] != "complete" or journal["endpoints"] != endpoints
                        or any(arm[key] != row for key, row in endpoints.items())
                        or arm["publication_outcome"] != read(report / "ordinary-outcome.json")
                        or arm["reopen_receipt"] != read(report / "reopen.json")
                        or arm["visible_index"] != read(report / "visible-index.json")
                        or arm["pauses"] != read(report / "pauses.json")
                        or arm["durations"] != arm_durations(report, journal)
                        or arm["shutdown"] != journal["shutdown"]
                        or arm["lifecycle"] != json_rows(report / "phases.jsonl")):
                    raise IncompleteEvidence(f"{mode} arm differs from its retained journal or endpoints")
                discovery_arm(arm, self.manifest, mode)
            return
        if "result.json" not in files:
            raise IncompleteEvidence(f"{name} is missing its process receipt")
        if read(directory / "result.json") != {key: value for key, value in payload.items() if key != "exit_code"}:
            raise IncompleteEvidence(f"{name} differs from its original process receipt")

    def cached(self, name, key, dependencies, path):
        receipt = read(path)
        directory = self.output / "attempts" / receipt["attempt"]
        if directory.parent != self.output / "attempts" or not directory.name.startswith(f"{name}-"):
            raise ValueError("invalid attempt directory")
        previous = directory / "payload.json"
        files = stage_files(directory, name)
        payload = read(previous)
        record = read(directory / "attempt.json")
        outcome = stage_problem(payload)
        identity = fingerprint(receipt)
        digest = file_digest(previous)
        if (receipt["key"] != key or receipt["depends"] != dependencies or receipt["files"] != files
                or receipt["sha256"] != digest or record["key"] != key or record["depends"] != dependencies
                or record["manifest"] != self.identity or record["attempt"] != directory.name or record["stage"] != name
                or record["status"] != (outcome["status"] if outcome else "complete")
                or record["payload_sha256"] != digest or record["evidence_sha256"] != fingerprint(payload)
                or record["artifacts"] != files or record["receipt_sha256"] != identity or not record["finished_ns"]
                or (outcome and outcome["status"] == "incomplete")):
            raise ValueError("stage receipt and attempt journal are not an eligible completed commit")
        self.verify_outputs(name, payload, files, directory)
        self.selected[name] = identity
        self.stages[name] = payload
        return payload

    def run(self, name, inputs, action, *, depends=()):
        dependencies = {stage: self.selected[stage] for stage in depends}
        key = fingerprint([self.identity, inputs, dependencies])
        path = self.output / f"{name}.receipt.json"
        if path.is_file():
            try:
                return self.cached(name, key, dependencies, path)
            except (OSError, ArithmeticError, TypeError, ValueError, KeyError, IndexError):
                pass
        attempts = self.output / "attempts"
        attempts.mkdir(exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=attempts))
        journal = directory / "attempt.json"
        record = dict(stage=name, attempt=directory.name, manifest=self.identity, key=key,
                      depends=dependencies, status="started", started_ns=time.time_ns())
        write(journal, record)
        try:
            payload = action(directory)
            files = stage_files(directory, name)
            if not stage_problem(payload):
                try:
                    self.verify_outputs(name, payload, files, directory)
                except (IncompleteEvidence, KeyError, IndexError, AttributeError, TypeError, ArithmeticError) as error:
                    payload["incomplete"] = f"{name} evidence unavailable: {error}"
                except ValueError as error:
                    payload["failure"] = f"{name} failed verification: {error}"
            write(directory / "payload.json", payload)
            receipt = dict(key=key, depends=dependencies, sha256=file_digest(directory / "payload.json"),
                           attempt=directory.name, files=files)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "incomplete",
                          reason=str(error) or type(error).__name__, artifacts=stage_files(directory, name),
                          finished_ns=time.time_ns())
            write(journal, record)
            raise
        # Persist the evidence and terminal journal before publishing the
        # cache pointer. An interruption during pointer publication can
        # leave an unused journal, but never select an unfinished one.
        identity = fingerprint(receipt)
        outcome = stage_problem(payload)
        record.update(status=outcome["status"] if outcome else "complete", reason=outcome["reason"] if outcome else None,
                      artifacts=files, finished_ns=time.time_ns(), receipt_sha256=identity,
                      payload_sha256=receipt["sha256"], evidence_sha256=fingerprint(payload))
        write(journal, record)
        write(path, receipt)
        self.selected[name] = identity
        self.stages[name] = payload
        return payload


def run_stages(receipts, driver, *, fixed_only=False):
    checks = receipts.run("checks", "fixed checks", lambda work: driver.fixed("checks", work))
    criteria = checks_criteria(checks, receipts.manifest)
    if stage_problem(checks) or any(row["status"] != "passed" for row in criteria.values()):
        return
    if "fixed_replay" not in receipts.manifest:
        receipts.manifest["fixed_replay"] = checks["identity"]
        write(receipts.output / "manifest.json", receipts.manifest)

    def comparable(stage, work):
        result = driver.fixed(stage, work)
        if not stage_problem(result) and result.get("identity") != checks["identity"]:
            result["failure"] = f"{stage} inputs differ from fixed replay"
        return result

    variant = receipts.manifest["timing_variant"]
    if "variants" not in receipts.manifest:
        compiler = receipts.run("compiler", "eager diagnostic", lambda work: comparable("compiler", work), depends=("checks",))
        if stage_problem(compiler):
            return
    trace = receipts.run("trace", f"{variant} ROCm trace", lambda work: comparable("trace", work), depends=("checks",))
    if stage_problem(trace) or decision(receipts.stages, receipts.manifest)["criteria"]["SC-004"]["status"] == "failed":
        return
    fixed = receipts.run("fixed", f"five {variant} pairs", lambda work: comparable("fixed", work), depends=("checks", "trace"))
    if fixed_only or stage_problem(fixed) or decision(receipts.stages, receipts.manifest)["criteria"]["SC-004"]["status"] != "passed":
        return
    run_pairs(receipts, driver)


def run_pairs(receipts, driver):
    for index in range(1, 4):
        depends = ("fixed",) if index == 1 else ("fixed", f"pair{index - 1}")
        pair = receipts.run(f"pair{index}", index, lambda work: driver.pair(index, work), depends=depends)
        if pair.get("cleanup_pending") or pair.get("incomplete"):
            break


def all_attempts(output, manifest):
    if "variants" not in manifest:
        return Receipts(output, manifest).attempts()
    records = []
    for name in comparison_variants(manifest):
        trial = Receipts(output / "variants" / name, dict(manifest, timing_variant=name))
        records.extend(dict(row, variant=name) for row in trial.attempts())
    return sorted(records, key=lambda row: (row["started_ns"], row["attempt"]))


def rank_variants(manifest, stages, attempts):
    """Recompute eligibility from fixed evidence only, before any discovery arm."""
    names = comparison_variants(manifest)
    if manifest["timing_variant"] != "bakeoff":
        raise ValueError("variant order or comparison mode changed")
    ranking, reference = {}, None
    for name in names:
        trial = stages.get("variants", {}).get(name, {})
        records = [r for r in attempts if r["variant"] == name]
        local = dict(manifest, timing_variant=name)
        result = decision(trial, local, records)
        gates = [result["checks_process"], *(result["criteria"][f"SC-00{i}"] for i in range(1, 5))]
        block = next((g for g in gates if g["status"] == "failed"),
                     next((g for g in gates if g["status"] != "passed"), None))
        status = block["status"] if block else "passed"
        reason = block["reason"] if block else None
        if block and block.get("control") and not result["superseded_failures"]:
            status = "control"
        for stage in ("checks", "trace", "fixed"):
            if stage not in trial:
                continue
            outcome = stage_problem(trial[stage])
            expected = outcome["status"] if outcome else "complete"
            digest = fingerprint(trial[stage])
            if not any(r.get("evidence_sha256") == digest and r["status"] == expected
                       and r.get("payload") == trial[stage] and r["stage"] == stage for r in records):
                status, reason = "incomplete", f"missing matching {stage} receipt"
        if all(g["status"] == "passed" for g in gates[:4]):
            if trial["checks"]["identity"] != manifest.get("fixed_replay"):
                status, reason = "failed", "unmatched frozen replay"
            else:
                control = [row["arms"]["reference"] for row in trial["checks"]["draw_receipts"]]
                if reference is None:
                    reference = control
                elif control != reference:
                    status, reason = "failed", "reference draws changed across trials"
        if trial.get("checks", {}).get("unavailable") and status == "failed":
            status, reason = "unavailable", trial["checks"]["unavailable"]
        timing = result["criteria"]["SC-004"]
        summary = dict(status=status, reason=reason, median_savings_percent=timing.get("median_savings_percent"),
                       criteria={f"SC-00{i}": gates[i]["status"] for i in range(1, 5)})
        if "observed_trace_round_trips_per_step" in timing:
            ordinary = trial["trace"]["ordinary"]
            fixed = trial["fixed"]
            median_ns = {}
            for mode in MODES:
                calls = [pair[mode]["ordinary"] for pair in fixed["pairs"]]
                median_ns[mode] = median(row["elapsed_ns"] / row["tokens"] for row in calls)
            summary.update(waits_per_step=timing["observed_trace_round_trips_per_step"],
                           median_ns_per_token=median_ns,
                           per_pair_savings_percent=timing["per_pair_savings_percent"],
                           ordinary_steps=sum(row["device"]["steps"] for row in ordinary),
                           kernels={m: sum(row[m]["kernels"] for row in ordinary) for m in MODES},
                           grammar_kernels={phase: sum(row["device"].get("kernels_by_phase", {}).get(phase, 0)
                                                       for row in ordinary)
                                            for phase in ("grammar_mask", "grammar_step")},
                           graph_launches=sum(row["device"].get("graph_launches", 0) for row in ordinary),
                           warmup_ns=fixed.get("warmup_ns"),
                           capture_ns=fixed["runtime"]["capture_ns"],
                           builds=len(fixed["runtime"]["builds"]))
            if name in DECODER_VARIANTS:
                runtime = fixed["runtime"]
                summary["decoder"] = {key: runtime[key] for key in (
                    "grammar_backend", "bias_builds", "index_uploads", "expanded_replays", "fused_choices")}
                summary["ordinary_dispatch"] = [row["device"]["dispatch"] for row in ordinary]
                summary["other_savings_percent"] = {
                    kind: median(100 * (1 - p["device"][kind]["elapsed_ns"] / p["reference"][kind]["elapsed_ns"])
                                 for p in fixed["pairs"])
                    for kind in ("partial", "singleton", "simultaneous", "tail")
                }
        ranking[name] = summary

    pending = any(row["status"] == "incomplete" for row in ranking.values())
    eligible = [name for name in names if not name.startswith("rust-") and ranking[name]["status"] == "passed"]
    winner = max(eligible, key=lambda name: ranking[name]["median_savings_percent"]) if eligible and not pending else None
    return ranking, winner, pending


def run_bakeoff(output, manifest, stages, make_driver):
    trials = stages["variants"] = {}
    runs = {}
    for name in comparison_variants(manifest):
        local = dict(manifest, timing_variant=name)
        receipts = Receipts(output / "variants" / name, local)
        driver = make_driver(local)
        runs[name] = receipts, driver
        trials[name] = receipts.stages
        run_stages(receipts, driver, fixed_only=True)
        if "fixed_replay" in local and "fixed_replay" not in manifest:
            manifest["fixed_replay"] = local["fixed_replay"]
            write(output / "manifest.json", manifest)
    attempts = all_attempts(output, manifest)
    ranking, winner, _ = rank_variants(manifest, stages, attempts)
    for name, row in ranking.items():
        print(f"{name} | {row['status']} | median savings % {row['median_savings_percent']} | {row['reason'] or ''}",
              flush=True)
    if winner:
        if any(r["variant"] != winner and r["stage"].startswith("pair") for r in attempts):
            raise IncompleteEvidence("a different implementation already started discovery")
        print(f"Discovery candidate {winner}", flush=True)
        run_pairs(*runs[winner])


def comparison_result(manifest, stages, attempts, problem):
    ranking, winner, pending = rank_variants(manifest, stages, attempts)
    # Report the closest timed miss when no implementation qualifies.
    candidates = [k for k in ranking if not k.startswith("rust-")]
    timed = [k for k in candidates if ranking[k]["median_savings_percent"] is not None]
    selected = winner or (max(timed, key=lambda k: ranking[k]["median_savings_percent"]) if timed else candidates[0])
    trial = dict(stages.get("variants", {}).get(selected, {}), input_recheck=stages.get("input_recheck"),
                 closing_inputs_sha256=stages.get("closing_inputs_sha256"))
    if any(row.get("evidence_error") for row in attempts):
        problem = problem or "a retained trial attempt has unreadable evidence"
    if any(row["stage"].startswith("pair") and row["variant"] != winner for row in attempts):
        problem = problem or "discovery attempts differ from the winning implementation"
    result = report_result(dict(manifest, timing_variant=selected), trial,
                           [r for r in attempts if r["variant"] == selected], problem)
    result.update(variants=ranking, winner=winner, reported_variant=selected, attempts=len(attempts),
                  attempt_statuses={status: sum(row["status"] == status for row in attempts)
                                    for status in sorted({row["status"] for row in attempts})})
    if manifest["format"] == 4:
        controls = [k for k, row in ranking.items() if row["status"] == "control"]
        result["fastest_control"] = max(controls, key=lambda k: ranking[k]["median_savings_percent"], default=None)
    if not winner or pending or problem:
        result["decision"] = "keep-reference"
        unsealed = stages.get("input_recheck") is not True
        result["measurement_status"] = "incomplete" if pending or problem or unsealed else "failed"
    return result


def report_result(manifest, stages, attempts, problem):
    if manifest.get("timing_variant") == "bakeoff":
        return comparison_result(manifest, stages, attempts, problem)
    result = decision(stages, manifest, attempts)
    result["attempts"] = len(attempts)
    result["attempt_statuses"] = {name: sum(row["status"] == name for row in attempts)
                                  for name in sorted({row["status"] for row in attempts})}
    if result["decision"] == "recommend-device":
        completed = {(row["stage"], row.get("evidence_sha256")) for row in attempts if row["status"] == "complete"}
        required = ("checks", "compiler", "trace", "fixed", "pair1", "pair2", "pair3")
        if "variants" in manifest:
            required = tuple(stage for stage in required if stage != "compiler")
        inputs = ("source_files", "catalog_files", "inputs")
        closing = {key: manifest["settings"][key] for key in inputs}
        if (any((stage, fingerprint(stages[stage])) not in completed for stage in required)
                or fingerprint(closing) != stages.get("closing_inputs_sha256")):
            problem = problem or "the review lacks matching completed attempts or closing input seals"
        problem = problem or next((row["evidence_error"] for row in attempts if "evidence_error" in row), None)
    if problem:
        result.update(problem=problem, decision="keep-reference")
    statuses = [result["checks_process"]["status"], *(row["status"] for row in result["criteria"].values())]
    result["measurement_status"] = ("failed" if "failed" in statuses else "incomplete"
                                    if problem or "incomplete" in statuses or stages.get("input_recheck") is not True
                                    else "complete")
    return result


def capture_report(output, manifest, stages, attempts, problem=None):
    evidence = dict(stages=stages, manifest_sha256=fingerprint(manifest), attempts_sha256=fingerprint(attempts),
                    invocation_problem=problem)
    result = report_result(manifest, stages, attempts, problem)
    documents = dict(zip(REVIEW_FILES, (manifest, evidence, result, attempts), strict=True))
    for name in REVIEW_FILES[1:]:
        write(output / name, documents[name])
    with atomic_output(output / "review.zip") as stream:
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in documents.items():
                archive.writestr(name, json.dumps(data, sort_keys=True, allow_nan=False))
        if stream.tell() > REVIEW_LIMIT:
            raise ValueError("the compact review exceeds 30 MiB")
    return result


def review(path):
    if path.is_dir():
        path = path / "review.zip"
    with zipfile.ZipFile(path) as archive:
        docs = {name: json.loads(archive.read(name)) for name in REVIEW_FILES}
    manifest, evidence, original, attempts = (docs[name] for name in REVIEW_FILES)
    if evidence["manifest_sha256"] != fingerprint(manifest) or evidence["attempts_sha256"] != fingerprint(attempts):
        raise ValueError("review manifest or attempts differ from their receipts")
    if "variants" in manifest:
        names = comparison_variants(manifest)
        if any(r.get("variant") not in names or r["manifest"] != manifest_key(dict(manifest, timing_variant=r["variant"]))
               for r in attempts):
            raise ValueError("review attempt belongs to another variant")
    elif any(row["manifest"] != manifest_key(manifest) for row in attempts):
        raise ValueError("review attempts belong to another comparison")
    outcome = report_result(manifest, evidence["stages"], attempts, evidence["invocation_problem"])
    if original != outcome:
        raise ValueError("review verdict or attempt counts differ from the evidence")
    return outcome


def checked_out_revision(path):
    return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()


def pinned_checkout(output, revision):
    checkout = output / "checkout"
    if not checkout.exists():
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(checkout), revision],
                       check=True, stdout=sys.stderr)
    dirty = subprocess.check_output(["git", "-C", str(checkout), "status", "--porcelain"], text=True)
    if checked_out_revision(checkout) != revision or dirty:
        raise ValueError(f"validation checkout must be clean and at {revision}: {checkout}")
    return checkout


def state_seal(path):
    files = {}
    names = ("archive.sqlite", "archive.sqlite-wal", "visible-index.sqlite",
             "visible-index.sqlite-wal", "visible-index.sqlite-shm", "visible-index.sqlite-journal")
    for file in sorted({*path.glob("generation-*.pt"), *path.glob("model-*.pt"), *(path / name for name in names)}):
        if file.is_file():
            if file.is_symlink():
                raise ValueError(f"unexpected link in stopped state: {file.name}")
            files[file.name] = file_digest(file)
    if "archive.sqlite" not in files:
        raise ValueError("expected a stopped discovery archive")
    return files


def history_seal(path):
    if not path.exists():
        return None
    if not path.is_dir():
        raise ValueError(f"expected a history directory at {path}")
    files = {}
    for child in sorted(path.rglob("*")):
        if child.is_symlink() or not (child.is_dir() or child.is_file()):
            raise ValueError(f"history contains an unsupported input: {child}")
        if child.is_file():
            if child.name.endswith("-shm"):
                continue  # SQLite rebuilds its transient WAL index on each copy.
            if child.name.endswith("-journal") and child.stat().st_size:
                raise ValueError(f"close the history SQLite writer before validation: {child}")
            files[str(child.relative_to(path))] = file_digest(child)
    return files


def input_paths(source):
    live = Path(os.environ.get("OEIS_HISTORY_DIR") or source / "history").resolve()
    cache = os.environ.get("OEIS_TESTED_SEED")
    return dict(live=live, tested=Path(cache).resolve() if cache else None)


def sealed_inputs(paths, source_files):
    live = paths["live"]
    data = dict(live=dict(path=str(live), files=history_seal(live)))
    seed = paths["tested"]
    if seed is not None:
        if not seed.is_file():
            raise ValueError(f"OEIS_TESTED_SEED is missing: {seed}")
        if any((side := seed.with_name(seed.name + suffix)).is_file() and side.stat().st_size
               for suffix in ("-wal", "-journal")):
            raise ValueError(f"close the tested-cache writer before validation: {seed}")
    data["tested"] = dict(path=str(seed) if seed else None, sha256=file_digest(seed) if seed else None,
                          policy="explicit" if seed else "history")
    sidecars = any(name.startswith("visible-index.sqlite-") for name in source_files)
    copied = "visible-index.sqlite" in source_files and not sidecars
    data["visible_index"] = dict(policy="copied" if copied else "absent",
                                 source_reason="sqlite sidecars present" if sidecars else None,
                                 sha256=source_files.get("visible-index.sqlite"))
    return data


def pin_histories(output, inputs):
    pin = output / "history-inputs"
    if not pin.exists():
        with tempfile.TemporaryDirectory(dir=output, prefix="history-seal-") as temporary:
            pending = Path(temporary) / "inputs"
            pending.mkdir()
            if inputs["live"]["files"] is not None:
                workstation.copy_history(Path(inputs["live"]["path"]), pending / "live")
            if inputs["tested"]["path"]:
                subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                                inputs["tested"]["path"], str(pending / "tested.sqlite")], check=True)
            verify_histories(pending, inputs)
            pending.rename(pin)
    verify_histories(pin, inputs)
    tested = pin / "tested.sqlite"
    return dict(live=str(pin / "live"), tested=str(tested) if tested.exists() else None)


def verify_histories(pin, inputs):
    if history_seal(pin / "live") != inputs["live"]["files"]:
        raise ValueError("private live history differs from the sealed input")
    seed = pin / "tested.sqlite"
    if (file_digest(seed) if seed.is_file() else None) != inputs["tested"]["sha256"]:
        raise ValueError("private tested-cache seed differs from the sealed input")


def verify_workload(status):
    missing = [key for key in WORKLOAD_SETTINGS if key not in status]
    if missing:
        raise ValueError(f"save lacks verified workload settings ({', '.join(missing)}); "
                         "take a complete save with the intended settings before validation")
    settings = {key: status[key] for key in WORKLOAD_SETTINGS}
    for key, value in settings.items():
        expected = bool if key in ("archive_transfer", "cross_target_matching") else int
        if key == "solver_fit_seconds":
            valid = type(value) in (int, float) and math.isfinite(value) and value > 0
        else:
            valid = type(value) is expected and (expected is bool or value >= 1)
        if not valid:
            raise ValueError(f"save contains an invalid workload setting: {key}")
    return settings


CONTAINER_LABEL = "io.oeis.spec005"


def require_no_gpu_containers(render, output):
    ids = subprocess.check_output(["podman", "ps", "-q"], text=True, timeout=15).split()
    if ids:
        containers = json.loads(subprocess.check_output(["podman", "inspect", "--type", "container", *ids],
                                                        text=True, timeout=15))
        for container in containers:
            config = container.get("Config") or {}
            host = container.get("HostConfig") or {}
            devices = [device.get("PathOnHost", "") for device in host.get("Devices") or []]
            create = config.get("CreateCommand") or []
            for i, arg in enumerate(create):
                if arg == "--device" and i + 1 < len(create):
                    devices.append(create[i + 1].split(":", 1)[0])
                elif arg.startswith("--device="):
                    devices.append(arg.split("=", 1)[1].split(":", 1)[0])
            renders = {Path(device).resolve() for device in devices if Path(device).name.startswith("renderD")}
            if (render in renders or "/dev/dri" in devices or ("/dev/kfd" in devices and not renders)
                    or (config.get("Labels") or {}).get(CONTAINER_LABEL) == str(output)):
                raise IncompleteEvidence(f"HIP device is occupied by {container.get('Name', 'a Podman workload')}; "
                                         "retry after it finishes")


def require_idle(render, output):
    """Check ownership and allow brief GPU activity to settle before launch."""
    for pattern in ("attempts/**/*.cid", "variants/*/attempts/**/*.cid", "probe-*.cid"):
        check_containers(output.glob(pattern))
    require_no_gpu_containers(render, output)
    wait_for_idle(render, output)


def check_containers(paths):
    for cidfile in sorted(paths):
        cid = cidfile.read_text().strip()
        if not cid:
            raise IncompleteEvidence(f"unresolved container ID at {cidfile}; check Podman before resuming")
        exists = subprocess.run(["podman", "container", "exists", cid], check=False, timeout=15)
        if exists.returncode != 1:
            raise IncompleteEvidence(f"cleanup unresolved for validation container {cid}; retry after it is removed")
        cidfile.unlink()


def wait_for_idle(render, output):
    busy = Path("/sys/class/drm") / render.name / "device/gpu_busy_percent"
    readings = []
    # The sensor may still show work from a recently completed diagnostic.
    for sample in range(21):
        try:
            readings.append(int(busy.read_text()))
        except (OSError, ValueError) as error:
            raise IncompleteEvidence(f"cannot verify GPU idleness using {busy}: {error}") from error
        if readings[-3:] == [0, 0, 0]:
            if any(readings):
                require_no_gpu_containers(render, output)
            return
        if sample < 20:
            time.sleep(0.5)
    raise IncompleteEvidence(
        f"{render} is busy; retry in an idle workstation window (gpu_busy_percent samples {readings})"
    )


def device_available(render):
    return render.exists() and Path("/dev/kfd").exists()


def installed_build(revision, checkout, previous):
    if previous:
        return workstation.inspect_image(previous["image"], revision)
    return workstation.image_id(revision, checkout)


def endpoint(row):
    keys = (*window_accounting()["SETTINGS"], *WORKLOAD_SETTINGS, "save_generation", "checkpoint_digest", "model_version",
            "elapsed_seconds", "discovery_clock", "proposal_sources", "training_metrics", "discovery_events",
            "decoded_tokens", "decoder_steps", "worker_failures", "worker_failure_causes", "model_writer",
            "coordinator_timing", "source_errors", "last_source_error", "last_worker_failure", "timeout_receipts",
            "shutdown_timing", "recovery_seconds")
    data = {key: row[key] for key in keys if key in row}
    if "coordinator_timing" in data:
        data["coordinator_timing"] = {key: data["coordinator_timing"][key]
                                      for key in ("phase_ns", "session_start_ns", "monotonic_ns", "full_gc")
                                      if key in data["coordinator_timing"]}
    return data


def json_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def arm_endpoints(directory):
    names = dict(opening="before", first="first-live", start="system-start", end="system-end", after="after",
                 last_observed="last-live", terminal="terminal-progress")
    return {key: endpoint(raw.get("progress", raw)) for key, name in names.items()
            if (path := directory / f"{name}.json").is_file() and (raw := read(path))}


def retain_arm(directory, mode, error=None, *, measured=False):
    """Commit the completed arm or the available endpoints before another arm can start."""
    endpoints = arm_endpoints(directory)
    outcome_path = directory / "ordinary-outcome.json"
    outcome = read(outcome_path) if outcome_path.is_file() else {}
    record = dict(mode=mode, endpoints=endpoints, publication_outcome=outcome,
                  status="failed" if measured else "incomplete" if error else "complete",
                  reason=str(error) or type(error).__name__ if error else None)
    reopen = directory / "reopen.json"
    if reopen.is_file():
        record["reopen_receipt"] = read(reopen)
    if (directory / "shutdown.json").is_file():
        record["shutdown"] = read(directory / "shutdown.json")
    if isinstance(error, subprocess.SubprocessError) or hasattr(error, "code"):
        record["exit_code"] = getattr(error, "returncode", getattr(error, "code", None))
    write(directory / "arm.json", record)
    return record


def arm_durations(directory, journal):
    return dict(read(directory / "arm-timing.json"),
                final_drain_seconds=journal["endpoints"]["terminal"]["shutdown_timing"]["drain_seconds"],
                final_publication_seconds=journal["endpoints"]["terminal"]["shutdown_timing"]["publication_seconds"],
                stop_to_exit_seconds=journal["shutdown"]["stop_to_exit_seconds"],
                reopen_seconds=journal["reopen_receipt"]["elapsed_seconds"])


class Workstation:
    def __init__(self, args, checkout, manifest, pin, progress, started, histories):
        self.args, self.checkout = args, checkout
        self.manifest, self.pin, self.progress, self.started = manifest, pin, progress, started
        self.histories = histories

    def budget(self):
        remaining = self.args.max_seconds - (time.monotonic() - self.started)
        if remaining <= 0:
            raise ValidationBudget("wall budget elapsed")
        used = output_bytes(self.args.output)
        self.progress.summary["peak_bytes"] = max(used, self.progress.summary.get("peak_bytes", 0))
        if used > self.args.max_extra_bytes:
            raise ValidationBudget("private output exceeded its scratch budget")
        return remaining

    def fixed(self, stage, directory):
        require_idle(self.args.render, self.args.output)
        remaining = self.budget()
        label = f"{self.manifest['timing_variant']}/{stage}" if "variants" in self.manifest else stage
        self.progress.note(label, f"running {label} on the pinned HIP image")
        cidfile = directory / "container.cid"
        argv = podman(self.args.render, self.manifest["image"], self.checkout, self.pin, self.args.catalog)
        argv += ["--label", f"{CONTAINER_LABEL}={self.args.output}", "--cidfile", str(cidfile),
                 *workstation.mount(directory, "/output", False),
                 "--entrypoint", "python3", self.manifest["image"], "-m", "assessment.replay_sampler",
                 stage, "--catalog", "/catalog", "--state", "/source", "--output", "/output", "--immutable-source"]
        if "variants" in self.manifest:
            argv += ["--variant", self.manifest["timing_variant"]]
        try:
            with (directory / "log.txt").open("wb") as log:
                process = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT,
                                         timeout=min(remaining, 1800), check=False)
        except subprocess.TimeoutExpired:
            return dict(incomplete=f"{stage} exceeded its diagnostic time allowance")
        finally:
            if cidfile.is_file():
                removed = subprocess.run(["podman", "rm", "--force", "--ignore", cidfile.read_text().strip()],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)
                if removed.returncode != 0:
                    raise IncompleteEvidence(f"diagnostic container cleanup pending: {cidfile}")
                cidfile.unlink()
        path = directory / "result.json"
        if path.exists():
            try:
                result = read(path)
                if not isinstance(result, dict):
                    raise ValueError("expected a JSON object")
            except ValueError as error:
                reason = f"{stage} produced an invalid receipt (exit {process.returncode}): {error}"
                if stage == "checks" and process.returncode:
                    return dict(failure=reason, exit_code=process.returncode)
                return dict(incomplete=reason)
            result["exit_code"] = process.returncode
            if process.returncode:
                result["failure"] = (f"{stage} exited {process.returncode}: {result['failure']}" if result.get("failure")
                                     else f"{stage} exited {process.returncode}")
            return result
        reason = f"{stage} returned no receipt (exit {process.returncode})"
        if stage == "checks" and process.returncode:
            return dict(failure=reason, exit_code=process.returncode)
        return dict(incomplete=reason)

    def before_launch(self):
        self.budget()
        require_idle(self.args.render, self.args.output)

    def pair(self, index, directory):
        order = alternating(index)
        pair = dict(order=order)
        for mode in order:
            self.before_launch()
            self.progress.note(f"pair{index}", f"{mode} on a new same-save copy",
                               eta_s=self.args.warmup_seconds + self.args.system_seconds)
            report = directory / mode
            report.mkdir()
            argv = podman(self.args.render, self.manifest["image"], self.checkout, self.pin, self.args.catalog)
            argv += ["--label", f"{CONTAINER_LABEL}={self.args.output}"]
            started = time.monotonic_ns()
            try:
                workstation.run_live(report, self.pin, directory / "private", argv, manifest=self.manifest,
                                     histories=self.histories, mode=mode, before_launch=self.before_launch)
                raw = json_rows(report / "system-progress.jsonl")
                pauses = workstation.validation_pauses([row["progress"] for row in raw])
                write(report / "pauses.json", pauses)
                record = retain_arm(report, mode)
                arm = dict(record["endpoints"], bundle=record["publication_outcome"]["bundle"],
                           clean=True, reopened=True, reopen_receipt=record["reopen_receipt"],
                           shutdown=record["shutdown"], durations=arm_durations(report, record),
                           publication_outcome=record["publication_outcome"], visible_index=read(report / "visible-index.json"),
                           lifecycle=json_rows(report / "phases.jsonl"), pauses=pauses,
                           total_wall_seconds=(time.monotonic_ns() - started) / 1e9)
                discovery_arm(arm, self.manifest, mode)
            except (KeyboardInterrupt, ValidationBudget) as error:
                retain_arm(report, mode, error)
                raise
            except (OSError, RuntimeError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
                # No endpoints or missing output means this attempt can be retried.
                ended = (report / "system-end.json").is_file()
                measured = isinstance(error, workstation.WorkloadExit) or (
                    ended and not isinstance(error, (IncompleteEvidence, FileNotFoundError, KeyError, subprocess.TimeoutExpired)))
                retain_arm(report, mode, error, measured=measured)
                pair["failure" if measured else "incomplete"] = f"{mode}: {error}"
                pair["failed_mode"] = mode
                pair["cleanup_pending"] = (report / "cleanup-pending.json").is_file()
                break
            else:
                pair[mode] = arm
            # The arm receipt above is durable even if the budget runs out or
            # the run is interrupted before the other copy starts.
            self.budget()
        return pair


def podman(render, image, checkout, pin, catalog):
    return ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
            "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(render),
            "--volume", f"{catalog}:/catalog:ro", "--volume", f"{pin}:/source:ro",
            "--volume", f"{checkout}/assessment:/trial/assessment:ro",
            "--workdir", "/trial", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "OMP_NUM_THREADS=1",
            "-e", "TRITON_HOME=/tmp/triton", "-e", "TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor",
            "-e", f"OEIS_IMAGE_DIGEST={image}"]


CONTROLLER_FILES = (
    "scripts/validate-005-hip.sh", "scripts/validate_005_hip.py", "assessment/sampler_validation.py",
    "assessment/replay_sampler.py", "assessment/sampler_files.py", "assessment/sampler_workstation.py",
    "src/oeis_learn/archive_reader.py", "src/oeis_learn/discovery_windows.py",
    "src/oeis_learn/device_grammar.py", "src/oeis_learn/triton_grammar.py", "src/oeis_learn/writer_variants.py",
    "src/oeis_learn/writer.py", "src/oeis_learn/run.py", "src/oeis_learn/cli.py",
)


def capture_source(args):
    try:
        publication = checkpoint(args.source)
    except sqlite3.Error as error:
        raise IncompleteEvidence(f"cannot read the stopped SQLite publication in {args.source}: {error}; "
                                 "supply a valid closed archive") from error
    files = state_seal(args.source)
    name = f"generation-{publication['generation']:08d}.pt"
    if files.get(name) != publication["digest"]:
        raise ValueError("stopped checkpoint bytes differ from the head publication")
    return files, catalog_identity(args.catalog), publication


def setup_pin(args, pin, source, publication, previous):
    number = publication["generation"]
    if not pin.exists():
        with tempfile.TemporaryDirectory(dir=args.output, prefix="seal-") as temporary:
            pending = Path(temporary) / "pin"
            pending.mkdir()
            workstation.snapshot(args.source, pending)
            model = args.source / f"model-{number:08d}.pt"
            if model.is_file():
                shutil.copyfile(model, pending / model.name)
            (pending / "writer.lock").touch()
            pending.rename(pin)
    files = state_seal(pin)
    index = "visible-index.sqlite"
    copy_index = index in source and not any(key.startswith(index + "-") for key in source)
    required = {"archive.sqlite", f"generation-{number:08d}.pt"}
    if copy_index:
        required.add(index)
    if f"model-{number:08d}.pt" in source:
        required.add(f"model-{number:08d}.pt")
    if (any(files.get(key) != source[key] for key in required)
            or any(source.get(key) != value for key, value in files.items())
            or (index in files) != copy_index
            or (previous and files != previous["pinned_files"])):
        raise ValueError("the private publication pin does not match the sealed source")
    return files


def probe_device(args, checkout, pin, image, revision):
    cidfile = args.output / f"probe-{time.time_ns()}.cid"
    try:
        probe = json.loads(subprocess.check_output(
            [*podman(args.render, image, checkout, pin, args.catalog),
             "--label", f"{CONTAINER_LABEL}={args.output}", "--cidfile", str(cidfile), "--entrypoint", "python3",
             image, "-c", PROBE, revision], text=True, timeout=120))
    except subprocess.SubprocessError as error:
        raise IncompleteEvidence(f"cannot start the pinned HIP image on {args.render}: {error}") from error
    # Podman completed the probe with --rm. On an interrupted probe the
    # identity stays on disk for the resumed idle check.
    cidfile.unlink(missing_ok=True)
    return probe


def command(args, progress, started, stages):
    previous = read(args.output / "manifest.json") if (args.output / "manifest.json").exists() else None
    capture_path = args.output / "capture.json"
    captured = read(capture_path) if capture_path.exists() else None
    original = previous or captured
    if original and list(args.bakeoff) != original.get("variants", []):
        raise ValueError("resume with the original comparison selection or open a new output")
    controller = checked_out_revision(REPO)
    revision = original["revision"] if original else controller
    controller_code = {name: file_digest(REPO / name) for name in CONTROLLER_FILES}
    if original and original["controller"]["files"] != controller_code:
        raise ValueError("resume from the original validation controller or open a new output")
    pin = args.output / "pin"
    progress.note("capture", "verifying stopped state, catalog, history and caches")
    with stopped_source(args.source):
        source, catalog, publication = capture_source(args)
        paths = input_paths(args.source)
        assert_disjoint(args, paths)
        inputs = sealed_inputs(paths, source)
        pinned_files = None
        manifest = None
        try:
            workload = verify_workload(publication["status"])
            settings = dict(source=str(args.source), catalog=str(args.catalog), source_files=source, catalog_files=catalog,
                            inputs=inputs, workload=workload, warmup_seconds=args.warmup_seconds,
                            system_seconds=args.system_seconds, render=str(args.render))
            capture = dict(revision=revision, settings=settings, publication=publication,
                           controller=dict(revision=original["controller"]["revision"] if original else controller,
                                           files=controller_code))
            if args.bakeoff:
                capture.update(format=4 if args.bakeoff == DECODER_VARIANTS else 3,
                               timing_variant="bakeoff", variants=list(args.bakeoff))
            if original and any(capture[key] != original[key] for key in capture):
                raise IncompleteEvidence("source, catalog, history, cache or measurement settings changed; "
                                         "restore the original inputs or open a new output")
            if not captured:
                write(capture_path, capture)
            if not device_available(args.render):
                raise IncompleteEvidence("HIP device is unavailable; no workstation measurements started")
            require_idle(args.render, args.output)
            checkout = pinned_checkout(args.output, revision)
            progress.note("image", "checking the revision-pinned HIP image")
            image = installed_build(revision, checkout, previous)
            pinned_files = setup_pin(args, pin, source, publication, previous)
            histories = pin_histories(args.output, inputs)
            require_idle(args.render, args.output)
            probe = probe_device(args, checkout, pin, image, revision)
            module_version = Path("/sys/module/amdgpu/version")
            driver = dict(kernel=platform.release(),
                          amdgpu=module_version.read_text().strip() if module_version.is_file() else None)
            manifest = dict(capture, image=image, device=probe, driver=driver,
                            pinned_files=pinned_files, fixed_pairs=5, discovery_pairs=3)
            if not args.bakeoff:
                manifest.update(format=2, timing_variant="eager")
            if previous and "fixed_replay" in previous:
                manifest["fixed_replay"] = previous["fixed_replay"]
            if previous and previous != manifest:
                raise ValueError("workstation build or device identity changed")
            write(args.output / "manifest.json", manifest)

            def driver(trial):
                return Workstation(args, checkout, trial, pin, progress, started, histories)

            if args.bakeoff:
                run_bakeoff(args.output, manifest, stages, driver)
            else:
                receipts = Receipts(args.output, manifest)
                receipts.stages = stages
                run_stages(receipts, driver(manifest))
        finally:
            original_error = sys.exc_info()[1]
            progress.note("recheck", "checking sealed source, catalog, history and cache inputs")
            stages["input_recheck"] = False
            try:
                closing_files = state_seal(args.source)
                closing = dict(source_files=closing_files, catalog_files=catalog_identity(args.catalog),
                               inputs=sealed_inputs(input_paths(args.source), closing_files))
                if closing != dict(source_files=source, catalog_files=catalog, inputs=inputs):
                    raise ValueError("source, catalog, history or cache bytes changed during validation")
                if pinned_files is not None and state_seal(pin) != pinned_files:
                    raise ValueError("private checkpoint or visible index changed during validation")
                if (args.output / "history-inputs").exists():
                    verify_histories(args.output / "history-inputs", inputs)
                stages["input_recheck"] = True
                stages["closing_inputs_sha256"] = fingerprint(closing)
            except (OSError, ValueError, sqlite3.Error) as error:
                stages["input_recheck_error"] = str(error)
                if original_error is None:
                    raise
    return manifest


def assert_disjoint(args, paths):
    for path in (args.source, args.catalog, *paths.values()):
        if path is not None and (args.output.is_relative_to(path) or path.is_relative_to(args.output)):
            raise ValueError(f"use a private output directory separate from {path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(os.environ.get("OEIS_RUN", Path.home() / "oeis-state")))
    parser.add_argument("--catalog", type=Path, default=Path(os.environ.get("OEIS_CATALOG", Path.home() / "oeis-corpus-001")))
    parser.add_argument("--output", type=Path, default=Path(os.environ.get("OEIS_005_OUTPUT", Path.home() / "oeis-005-review")))
    parser.add_argument("--render", type=Path, default=Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")))
    parser.add_argument("--warmup-seconds", type=int, default=300)
    parser.add_argument("--system-seconds", type=int, default=3900)
    parser.add_argument("--max-seconds", type=int, default=36 * 3600)
    parser.add_argument("--max-extra-bytes", type=int, default=256 << 30)
    comparisons = parser.add_mutually_exclusive_group()
    comparisons.add_argument("--bakeoff", action="store_const", const=VARIANTS, default=(),
                             help="compare the six Phase 9 device implementations on one pin")
    comparisons.add_argument("--decoder-bakeoff", dest="bakeoff", action="store_const", const=DECODER_VARIANTS,
                             help="compare four Rust decoder controls and two Triton candidates on one pin")
    parser.add_argument("--review", type=Path, help="recompute the verdict from a local result directory or review.zip")
    args = parser.parse_args(argv)
    if args.review:
        try:
            print(json.dumps(review(args.review), indent=2))
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
            parser.error(f"cannot review {args.review}: {error}")
        return 0
    if min(args.warmup_seconds, args.system_seconds, args.max_seconds, args.max_extra_bytes) <= 0:
        parser.error("validation time and scratch limits must be positive")
    args.source, args.catalog, args.output, args.render = (
        path.resolve() for path in (args.source, args.catalog, args.output, args.render)
    )
    try:
        assert_disjoint(args, input_paths(args.source))
    except ValueError as error:
        parser.error(str(error))
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(LC_ALL="C", TZ="UTC", S_TIME_FORMAT="ISO")
    time.tzset()
    began = time.monotonic()
    stages, problem = {}, None
    with (args.output / "handoff.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        progress = ValidationProgress(args.output, args.max_seconds, args.max_extra_bytes, bakeoff=args.bakeoff)
        try:
            with limits(args.max_seconds), progress, device_lock(args.render):
                command(args, progress, began, stages)
        except (KeyboardInterrupt, OSError, RuntimeError, ValueError, KeyError, TypeError,
                sqlite3.Error, subprocess.SubprocessError) as error:
            problem = str(error) or "interrupted"
            progress.note("review", problem, status="incomplete")
        manifest = {"format": 2, "initialization": "incomplete"}
        try:
            if (args.output / "manifest.json").is_file():
                manifest = read(args.output / "manifest.json")
            elif (args.output / "capture.json").is_file():
                manifest.update(read(args.output / "capture.json"))
        except (OSError, ValueError) as error:
            problem = problem or f"cannot read the prior comparison manifest: {error}"
        attempts = all_attempts(args.output, manifest)
        destination = args.output
        if (args.output / "review.zip").is_file():
            try:
                existing = review(args.output / "review.zip")
            except (KeyError, ValueError, OSError, zipfile.BadZipFile):
                existing = None
            next_result = report_result(manifest, stages, attempts, problem)
            preserve = (existing is None and problem) or (
                existing and existing.get("measurement_status") in ("complete", "failed")
                and (problem or next_result["measurement_status"] == "incomplete"))
            if preserve:
                destination = Path(tempfile.mkdtemp(dir=args.output, prefix="resume-incomplete-"))
                write(destination / "manifest.json", manifest)
        result = capture_report(destination, manifest, stages, attempts, problem)
        progress.note("review", f"{result['decision']}, evidence in {destination / 'review.zip'}",
                      status=result["measurement_status"])
    return 130 if problem == "interrupted" else int(result["measurement_status"] == "incomplete")


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    main_result = main()
    sys.exit(main_result)
