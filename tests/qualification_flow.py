"""Settled, overloaded, and post-release qualification waves on disposable CPU state."""

from collections import Counter
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from fixtures.drivers import FittedReplay, advance_check, drain_run
from fixtures.qualification_cases import entries
from oeis_learn.run import Run
from qualification_replay import effects


def workload(i):
    if i % 4 < 2:
        return proposal(i, entry="A000001" if i % 4 else "A000002")
    if i % 4 == 2:
        return proposal(i, "(program (return (int 1)))")
    return proposal(i, "(program (return (add $index (param.get p0))))", [str(i)])


def wave(session, start, length, *, period=0, width=4, inherited=0, distinct=False):
    """Meter arrivals independently from successful dispatch and retire all debt."""
    clock = time.monotonic
    opening = clock()
    prior = Counter(session.stats())
    replies, trace, backlog = [], [], []
    next_id = start
    waiting = []
    while next_id < start+length or waiting or session.ledger.pending() or session.feedback_ready():
        while next_id < start+length and clock()-opening >= (next_id-start)*period:
            waiting.append(proposal(next_id, "(program (return (add $index (param.get p0))))",
                                    [str(next_id)]) if distinct else workload(next_id))
            next_id += 1
        admitted = session.admit_ready(waiting[:width]) if waiting else 0
        del waiting[:admitted]
        progressed = advance_check(session)
        for group, delta in session.deliveries():
            for p in group:
                replies.append((p["cursor"], delta["origins"][p["prompt"]["entry"]], delta["survivors"]))
        snapshot = session.stats()
        backlog.append((len(waiting), snapshot["pending"], snapshot["pending_visible"], snapshot["oldest_age"]))
        if not admitted and not progressed:
            if waiting and not snapshot["pending"] and not snapshot["pending_visible"]:
                raise ValueError("blocked after release")
            if snapshot["parked"]:
                raise ValueError("unexpected parked case")
            if next_id < start+length:
                time.sleep(min(.001, period))
        if next_id == start+length and not waiting and not trace:
            trace.append(len(replies))
    assert sorted(x[0] for x in replies) == list(range(start-inherited, start+length))
    assert backlog[-1][:3] == (0, 0, 0)
    changes = Counter(session.stats()) - prior
    summary = {k: changes[k] for k in ("guest_calls", "checked", "new_eligible", "new_verdicts", "first_current",
                                         "screen_attachments", "slices", "origin_jobs", "pressure_events")}
    signature = hashlib.sha256(json.dumps([effects(session), sorted(replies)], sort_keys=True).encode()).hexdigest()
    return dict(size=length, inherited=inherited, at_release=trace[0], seconds=clock()-opening, peak=list(map(max,zip(*backlog))),
                closing=backlog[-1], changes=summary, digest=signature)


def flow(catalog, root, period, *, shared, width, raised=False, inherited=0):
    with FittedReplay(catalog, root, max_pending=8) as session:
        # Admitted before the direct policy takes effect. Each retains its own
        # comparison duty and cursor, even if the next binding is identical.
        for i in range(inherited):
            session.enqueue([proposal(i+1, "(program (return (add $index (int 0))))")])
        assert session.ledger.pending() == inherited
        session.guard_rewrites = False
        session.share_screens = shared
        if raised:
            session.grant_policy = "prefix-fuel/v2"
        start = 1 + inherited
        for n, interval in [(12, period), (12, period), (48, 0), (12, period)]:
            yield wave(session, start, n, period=interval, width=width, inherited=inherited)
            start += n
            inherited = 0
        yield wave(session, start, 12, period=period, width=width, distinct=True)


def learner(catalog, root, mode, shared, rotation, raised):
    """Same curriculum, optimizer and page opportunities, including a periodic save."""
    os.environ["OEIS_PHASE_TIMING"] = mode
    os.environ["OEIS_HANDOFF_METRICS"] = str(int(mode == "1"))
    if mode == "1":
        from profile_report import trace_evaluations
        observer = trace_evaluations(root.with_suffix(".gz"), attempts=8)
    else:
        observer = nullcontext()
    results = []
    with observer, Run(catalog, root, "cpu", seed=511, fast_workers=1, solver_workers=1, check_workers=1,
                       learning_rotation=rotation) as run:
        run.archive.share_screens = shared
        if raised:
            run.archive.grant_policy = "prefix-fuel/v2"
        prompt = json.loads(run.reader.prompt("A000001"))
        before = time.monotonic()
        started = time.monotonic_ns()
        opportunities = 0
        for group in range(4):
            for _ in range(4):
                for expression in ("$index", "(int 1)", "$index"):
                    run.submit(prompt, f"(program (return {expression}))")
                # One ordinary opportunity per page after first eligibility.
                if run.archive.examples:
                    run.learn_due = True
                drain_run(run)
            # Replay the same logical pressure trace after each group. Only the
            # experimental rotation arm can add an opportunity on this trace.
            if run.rotation:
                for step in range(9):
                    turn = 8*group + step
                    for _ in range(2):
                        if run.rotation.observe(turn, 4, 16*turn):
                            opportunities += 1
                            run.learn_due = True
                        run.train_pending()
            if group == 1:
                run.save(periodic=True)
                run.settle_checkpoint(wait=True)
            current = run.progress()
            verified = current["verification"]
            assert not verified["pending"] and not verified["pending_visible"]
            results.append(dict(steps=run.writer.version, elapsed=time.monotonic()-before,
                                exposure=current.get("learning_exposure"),
                                counts={k: verified.get(k) for k in ("new_eligible", "first_current", "first_historical",
                                        "restoration", "improvement", "withdrawal", "used", "pairs", "screen_attachments")}))
        assert results[-1]["steps"] > results[-2]["steps"]
        ended = time.monotonic_ns()
        if run.rotation:
            assert opportunities == 8 and run.capture()["pending_search"]["learning_rotation"] == [36, 512]
    detail = {}
    if mode == "1":
        from profile_report import qualification_costs
        detail = qualification_costs(root.with_suffix(".gz"), started, ended)
        assert detail["intervals"] and detail["attempts"]["observed"]
    from resource import RUSAGE_SELF, getrusage
    return dict(arms=results, opportunities=opportunities, service=detail,
                rss_kb=getrusage(RUSAGE_SELF).ru_maxrss,
                output=root.with_suffix(".gz").stat().st_size if mode == "1" else 0)


def reserved_bindings(panel):
    """One frozen fit per held-out connected source/structure family."""
    from zipfile import ZipFile
    from qualification_bench import heldout

    parents, rows = {}, []

    def leader(node):
        while parents.setdefault(node, node) != node:
            node = parents[node]
        return node

    with ZipFile(panel) as z:
        data = json.loads(z.read("sample.json"))
        available = set(z.namelist())
        for entry, key, *_ in data["observations"]:
            if entry + ".txt" not in available:
                continue
            source, assignment = data["programs"][key]
            first, second = sorted((leader(entry), leader("structure/" + source)))
            parents[second] = first
            rows.append((entry, key, source, assignment))
        selected = {}
        for entry, key, source, assignment in sorted(rows):
            family = leader(entry)
            if heldout(family):
                selected.setdefault(family, (entry, source, assignment))
        terms = {}
        for entry, _, _ in selected.values():
            terms[entry] = []
            for line in z.read(entry + ".txt").decode().splitlines():
                if pair := line.split("#")[0].split():
                    index, value = pair
                    terms[entry].append((int(index), value))
    return terms, list(selected.values())


def heldout_wave(catalog, state, fits, shared, raised):
    """Enter at ready-fit admission. Never import workstation verdicts or receipts."""
    os.environ["OEIS_PHASE_TIMING"] = "1"
    os.environ["OEIS_HANDOFF_METRICS"] = "1"
    windows = []
    with Run(catalog, state, "cpu", seed=511, fast_workers=1, solver_workers=1, check_workers=1) as run:
        run.archive.share_screens = shared
        if raised:
            run.archive.grant_policy = "prefix-fuel/v2"
        begin = time.monotonic()
        for wave_id in range(3):
            for offset in range(0, len(fits), 8):
                for entry, source, assignment in fits[offset:offset+8]:
                    run.ordinal += 1
                    run.submitted += 1
                    row = proposal(run.ordinal, source, assignment, entry, solver="visible")
                    run.ready_fits.append(dict(row, run=run.run_id, model_version=run.writer.version,
                        rng_ref=f"{run.run_id}/{run.ordinal}", policy="converted-fit/v1"))
                if run.archive.examples:
                    run.learn_due = True
                drain_run(run)
            pause = 0
            if wave_id == 1:
                before = time.monotonic()
                run.save(periodic=True)
                run.settle_checkpoint(wait=True)
                pause = time.monotonic() - before
            progress = run.progress()
            q = progress["verification"]
            assert q["pending"] == q["parked"] and not q["pending_visible"] and not run.worker_failures
            current = effects(run.archive)
            digest = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest()
            row = dict(shared=shared, raised=raised, wave=wave_id, submissions=run.submitted,
                       active=time.monotonic()-begin, pause=pause, digest=digest,
                       steps=run.writer.version, exposure=progress["learning_exposure"]["new"],
                       counts={k: q[k] for k in ("checked", "guest_calls", "pairs", "screen_attachments",
                            "new_eligible", "new_verdicts", "first_historical", "first_current",
                            "restoration", "withdrawal", "improvement", "alternative", "repeat",
                            "used", "pending", "parked", "pending_visible")})
            windows.append(row)
            print(json.dumps(row), flush=True)
    return [w["digest"] for w in windows]


def panel_trial(panel):
    terms, fits = reserved_bindings(panel)
    print(json.dumps(dict(sources=len(terms), fits=len(fits), pairs=sum(map(len, terms.values())))), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        catalog = fixture_catalog(root)(terms)
        reference = heldout_wave(catalog, root/"direct", fits, False, False)
        assert heldout_wave(catalog, root/"shared", fits, True, False) == reference
        heldout_wave(catalog, root/"higher", fits, True, True)


def main():
    from qualification_bench import system
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        print(json.dumps(system()), flush=True)
        catalog = fixture_catalog(tmp)(entries())
        with FittedReplay(catalog, tmp/"calibration", max_pending=8) as session:
            session.guard_rewrites = session.share_screens = False
            period = wave(session, 1, 24)["seconds"]/24*1.5
        print(json.dumps(dict(period=period)), flush=True)
        for inherited in (0, 4):
            reference = None
            for arm, (share, width, raised) in enumerate(((False, 1, False), (True, 1, False),
                                                          (True, 4, False), (True, 4, True))):
                traces = list(flow(catalog, tmp/f"run-{inherited}-{arm}", period, shared=share,
                                   width=width, raised=raised, inherited=inherited))
                print(json.dumps(dict(arm=arm, inherited=inherited, waves=traces)), flush=True)
                if not raised:
                    outcome = [row["digest"] for row in traces]
                    if reference is not None:
                        assert outcome == reference
                    reference = outcome
        for index, policy in enumerate([("0", False, False, False), ("0", True, False, False),
                                        ("summary", True, False, False), ("1", True, False, False),
                                        ("1", True, False, True), ("1", True, True, True)]):
            result = learner(catalog, tmp/f"learner-{index}", *policy)
            print(json.dumps(dict(policy=policy, **result)), flush=True)
        print(json.dumps(system()), flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", type=Path)
    args = parser.parse_args()
    if args.panel:
        panel_trial(args.panel)
    else:
        main()
