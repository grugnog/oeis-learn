"""CPU intake sensitivity, separate from the learner and device trial.

Run python study/arrivals.py PRIVATE_DIRECTORY. Each arm has one local
service slot. The serial oracle reads each entry independently. Its queue
and complete-result cache are in memory, with no publication or checkpoint
cost. Use this as an equal-coverage control, not a production speed ranking.
"""

from bisect import bisect_right
from contextlib import ExitStack
from dataclasses import asdict
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep

from oeis_learn import _native, attribution, evaluation, matching
from oeis_learn.obligations import WorkPressure
from replay import Result, capture, run
from scheduling import ROOT, fixture_catalog
from fixtures.evaluation import evaluate
import workloads


ARMS = ("owner", "independent")
CAPACITY = 12
COUNT = 36
ROWS = workloads.controls(fanout=4)
# Canonicalize the fixture's local names, using no simplification rules.
BINDINGS = tuple((entry, json.loads(_native.normalize(source, [], []))["structure"])
                 for entry, source in workloads.BINDINGS)


def panel(count=COUNT):
    return {f"{s.name}-{s.cache}": s for s in workloads.slices(count=count, bindings=BINDINGS)}


def claims_digest(claims):
    return capture.digest(sorted(claims))


def expected(events):
    # In controls(), identity misses the altered first entry. Counting loops
    # also fail on negatives and exhaust visible fuel on the distant layout.
    # Every surviving fixture reaches the true end, including the sparse tail.
    identity, loop = BINDINGS[0][1], BINDINGS[3][1]
    claims, deliveries = set(), []
    parked = checked = 0
    for cursor, event in enumerate(events):
        parked += event.program == loop
        recipients = sorted(ROWS)[1:] if event.program == identity else (
            sorted(ROWS)[3:] if event.program == loop else [])
        checked += len(recipients)
        deliveries.append((cursor, recipients, int(event.program == loop)))
        for entry in recipients:
            claims.add((event.program, entry, 24, 12, "source_end", True))
    return dict(accepted=len(events), completed=len(events) - parked, checked=checked,
                parked=parked, unresolved=parked, pending_checks=0, backlog=0,
                verdicts=claims_digest(claims), delivered=claims_digest(deliveries))


class Trial(ExitStack):
    """One isolated publisher or one serial oracle with the same intake cap."""

    def __init__(self, trace, seed, arm, *, capacity=CAPACITY):
        super().__init__()
        self.trace, self.capacity = trace, capacity
        # Keep compilation warm across both arms. A cold slice still starts
        # with no reusable results, trained state or cached memberships.
        for program in sorted({event.program for event in trace.arrivals}):
            _native.execute_frozen(_native.frozen_package(program, []), _native.guest_bytes(), ["0"])
        root = Path(self.enter_context(TemporaryDirectory()))
        self.catalog = fixture_catalog(root)(ROWS)
        self.session = None
        self.claims, self.cache = set(), {}
        if arm == "owner":
            self.session = self.enter_context(evaluation.FittedReplay(
                self.catalog, root / "state", rules=(), max_pending=capacity))
        elif arm != "independent":
            raise ValueError("unknown arrival control")
        self.fits = [dict(cursor=i, entry=event.origin, solver="fast", model_version=seed,
                          policy="model", rng_ref=f"{seed}/{i}", origin=attribution.origin("model"),
                          structure=event.program, assignment=list(event.assignment))
                     for i, event in enumerate(trace.arrivals)]
        self.offsets = [event.ns for event in trace.arrivals]
        self.prior = 0
        if trace.cache == "warm":
            # Prime exactly the same ordered inputs outside both study clocks.
            # Prior suspended work remains charged. Give new arrivals fresh IDs.
            self.prior = self.serve("prime")["parked"]

    def independent(self, cursor):
        proposal = self.fits[cursor]
        program, entry = proposal["structure"], proposal["entry"]
        key = program, tuple(proposal["assignment"]), entry
        result = self.cache.get(key)
        if result is None:
            package = _native.frozen_package(program, proposal["assignment"])
            result = evaluate(self.catalog, package, [entry])
            if not result["unresolved"] and all(
                    check["first_unresolved"] is None for check in result["checks"].values()):
                self.cache[key] = result
        for recipient, check in result["checks"].items():
            self.claims.add((program, recipient, check["matched"], check["held_out"],
                             check["stop_reason"], check["eligible"]))
        return result

    def serve(self, phase):
        session = self.session
        offsets = self.offsets if phase == "measure" else [0] * len(self.fits)
        samples, active, parked, deliveries = [], {}, set(), []
        accepted = checked = unresolved = service_ns = 0
        before = session.stats() if session else {}
        start = monotonic_ns()

        def sample(pressure=False):
            now = monotonic_ns() - start
            offered = bisect_right(offsets, now)
            external = offered - accepted
            oldest = min(active, default=accepted)
            samples.append(dict(ns=now, offered=offered, accepted=accepted, external=external,
                                ready=len(active), backlog=external + len(active), parked=len(parked),
                                unresolved=unresolved, completed=accepted - len(active) - len(parked),
                                checked=checked, pressured=pressure,
                                oldest_ns=now - offsets[oldest] if oldest < offered else 0,
                                parked_age_ns=now - offsets[min(parked)] if parked else 0))
            return offered

        while True:
            due = sample()
            while accepted < due and len(active) < self.capacity:
                if session:
                    try:
                        if session.enqueue([dict(self.fits[accepted], run=phase)]) != 1:
                            raise ValueError("fitted arrival not admitted")
                    except WorkPressure:
                        break
                active[accepted] = None
                accepted += 1
            sample(accepted < due)
            if not active:
                if accepted == len(self.fits) or accepted < due:
                    break
                sleep(max(0, start + offsets[accepted] - monotonic_ns()) / 1e9)
                continue
            tick = monotonic_ns()
            if session:
                lease = session.claim()
                if lease is None:
                    raise ValueError("lost runnable obligation")
                cursor = evaluation.unpack(lease.results[0])["proposals"][0]["cursor"]
                session.receive(lease, session.execute(lease))
                for fits, delta in session.deliveries():
                    deliveries.extend((p["cursor"], delta["survivors"], delta["unresolved"]) for p in fits)
                state = session.db.execute("SELECT state FROM work_items WHERE id=?", (lease.work_id,)).fetchone()
                if state is None or state == ("parked",):
                    del active[cursor]
                    if state:
                        parked.add(cursor)
                counts = session.stats()
                checked = counts["checked"] - before["checked"]
                unresolved = counts["pending_layouts"] - before["pending_layouts"]
            else:
                cursor = next(iter(active))
                result = self.independent(cursor)
                gaps = len(result["unresolved"])
                checked += len(result["checks"])
                unresolved += gaps
                deliveries.append((cursor, result["survivors"], gaps))
                del active[cursor]
                if gaps:
                    parked.add(cursor)
            service_ns += monotonic_ns() - tick
        end = samples[-1]
        cut = next((s for s in reversed(samples) if s["ns"] <= offsets[-1]), samples[0])
        return dict(samples=samples, elapsed_ns=end["ns"], drain_ns=max(0, end["ns"] - offsets[-1]),
                    service_ns=service_ns, delivered=claims_digest(deliveries), prior_parked=self.prior,
                    backlog_at_last_release=len(offsets) - cut["completed"] - cut["parked"],
                    external_at_last_release=len(offsets) - cut["accepted"],
                    pressure=sum(row["pressured"] for row in samples),
                    peak_backlog=max(row["backlog"] for row in samples),
                    oldest_ns=max(row["oldest_ns"] for row in samples),
                    programs_s=end["completed"] * 1e9 / end["ns"], recipients_s=checked * 1e9 / end["ns"],
                    **{key: end[key] for key in ("accepted", "completed", "checked", "parked", "unresolved", "backlog")})

    def execute(self):
        work = self.serve("measure")
        outcomes = {key: work[key] for key in ("accepted", "completed", "checked", "parked",
                                               "unresolved", "backlog", "delivered")}
        outcomes["pending_checks"] = 0
        missing = dict(model_updates="bound CPU inputs only")
        if self.session:
            counts = self.session.stats()
            outcomes.update(pending_checks=counts["pending_checks"], parked=counts["parked"] - self.prior)
            work.update(ledger_bytes=counts["bytes"], execution_bytes=counts["execution_bytes"],
                        scheduler_age_ticks=counts["oldest_age"])
            for binding, entry, raw in self.session.db.execute("""
                    SELECT e.binding, v.entry, v.result FROM recipient_verdicts v
                    JOIN fitted_evaluations e ON v.evaluation=e.id"""):
                check = json.loads(raw)
                self.claims.add((json.loads(binding)["structure"], entry, check["matched"],
                                 check["held_out"], check["stop_reason"], check["eligible"]))
            start = monotonic_ns()
            self.session.save({})
            work["save_ns"] = monotonic_ns() - start
            self.session.close()
            start = monotonic_ns()
            with evaluation.FittedReplay(self.catalog, self.session.root, rules=(), restore=True,
                                         max_pending=self.capacity) as restored:
                work["restore_ns"] = monotonic_ns() - start
                if restored.ledger.pending() != self.prior + outcomes["parked"]:
                    raise ValueError("changed obligations after restart")
        else:
            missing["save_restore"] = "in-memory serial control"
        outcomes["verdicts"] = claims_digest(self.claims)
        work.update(source=self.trace.source, cache=self.trace.cache, last_arrival_ns=self.offsets[-1])
        return Result(work, outcomes, expected(self.trace.arrivals), missing=missing)


def main(destination):
    schedules = panel()
    units = workloads.paired(schedules, ARMS, seeds=(8, 19))
    files = [Path(_native.__file__), ROOT / "tests/fixtures/evaluation.py"]
    pins = dict(catalog=capture.digest(ROWS), code=[capture.file_digest(p) for p in files],
                panel=capture.digest([asdict(s) for s in schedules.values()]), split=matching.SPLIT,
                guest=evaluation.address(_native.guest_bytes()), features="CPU release", model=None)
    settings = dict(count=COUNT, capacity=CAPACITY, service_slots=1, rules=[], slice_limit=256,
                    compilation="warmed outside measurement", cache="arm-local, complete serial results only",
                    source="synthetic 591/s estimate, half, double and 32-event bursts",
                    scope="fixed binding arrivals, warm priming outside clocks, no learner")
    trial = None

    def setup(unit, arm):
        nonlocal trial
        trial = Trial(schedules[unit.name], unit.seed, arm)

    def execute(unit, arm):
        with trial:
            return trial.execute()

    result = run(destination, pins, settings, units, execute, setup=setup)
    print(json.dumps({k: result[k] for k in ("unsafe", "pending", "timing_pairs", "retry_timing")}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
