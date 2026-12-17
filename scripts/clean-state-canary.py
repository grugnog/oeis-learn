"""Train, save and reopen one disposable HIP copy of a completed conversion."""

import argparse
import json
import sys
import os
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path



def maintenance():
    from oeis_learn.clean_state import cutover, rollback

    parser = argparse.ArgumentParser(description="Select a prepared state only after an authorized clean stop")
    commands = parser.add_subparsers(dest="operation", required=True)
    switch = commands.add_parser("select")
    for option in ("catalog", "state", "candidate", "history", "launch"):
        switch.add_argument("--" + option, type=Path, required=True)
    switch.add_argument("--history-root", type=Path, action="append", default=[])
    switch.add_argument("--pause-seconds", type=float, required=True,
                        help="full launcher exclusion budget through final precommit verification")
    switch.add_argument("--max-extra-bytes", type=int, required=True)
    switch.add_argument("--max-bulk-seconds", type=float, required=True)
    switch.add_argument("--minimum-free-bytes", type=int, required=True)
    switch.add_argument("--exhaustive", action="store_true")
    switch.add_argument("--rebuild-workers", type=int, default=1)
    switch.add_argument("--image", required=True, help="immutable sha256 digest of the validated HIP image")
    switch.add_argument("--expected", type=Path, help="optional exact stopped publication JSON")
    switch.add_argument("--authorize-cutover", action="store_true", required=True)
    back = commands.add_parser("rollback")
    back.add_argument("--launch", type=Path, required=True)
    back.add_argument("--max-extra-bytes", type=int)
    back.add_argument("--authorize-rollback", action="store_true", required=True)
    args = parser.parse_args()
    if args.operation == "rollback":
        result = rollback(args.launch, authorize=args.authorize_rollback, max_extra_bytes=args.max_extra_bytes)
    else:
        from oeis_learn import _native
        if not _native.build_revision() or os.environ.get("OEIS_CODE_REVISION") != _native.build_revision():
            parser.error("maintenance revision differs from installed engine")
        if os.environ.get("OEIS_IMAGE_DIGEST") != args.image:
            parser.error("image differs from maintenance runtime")
        result = cutover(args.catalog, args.state, args.candidate, args.launch,
                         history=args.history, history_roots=args.history_root,
                         expected=json.loads(args.expected.read_bytes()) if args.expected else None,
                         image=args.image, authorize=args.authorize_cutover, device="hip",
                         pause_seconds=args.pause_seconds, max_extra_bytes=args.max_extra_bytes,
                         minimum_free_bytes=args.minimum_free_bytes, max_bulk_seconds=args.max_bulk_seconds,
                         workers=args.rebuild_workers, selective=not args.exhaustive)
    print(json.dumps(result, sort_keys=True))



def check_history(state, roots, *, originals=None):
    """Check every referenced original, including pre-conversion and relocated records."""
    import time
    from contextlib import ExitStack
    from assessment.storage_study import read_cache
    from assessment.validation_progress import report
    from oeis_learn.archive_reader import open_reader
    from oeis_learn.rebuild_inventory import resolve_history

    checked = interrupted = 0
    with ExitStack() as stack:
        db = stack.enter_context(closing(open_reader(state, immutable=True)))
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        readers = {}
        for root in roots:
            for path in (root / "lineage.sqlite", root / "qualified/archive.sqlite"):
                if path.is_file():
                    # read_cache privately recovers committed WAL frames when present.
                    readers[path] = stack.enter_context(read_cache(path, scratch))
        total, = db.execute("SELECT count(*) FROM clean_events").fetchone()
        start = last = time.monotonic()
        # The primary index selects a small deterministic panel. Resolve each
        # saved fit once, in the same pass that verifies every origin.
        targets = {} if originals is None else dict(db.execute(
            "SELECT id,entry FROM clean_events WHERE json_extract(extra,'$.rewrite') IS NOT NULL "
            "ORDER BY id LIMIT 128"))
        report("Checking audit origins", total=total)
        for identity, raw, result, winner in db.execute("SELECT id,extra,result,representative FROM clean_events"):
            ref = json.loads(raw).get("rewrite")
            if ref is None and not winner and db.execute(
                    "SELECT stop_reason FROM clean_results WHERE id=?", (result,)
            ).fetchone() == ("worker_interrupted",):
                interrupted += 1
            elif ref and (original := resolve_history(ref, roots, readers=readers).get("original")):
                checked += 1
                if identity in targets:
                    originals[identity] = targets[identity], original
            else:
                raise ValueError(f"missing original for {identity}")
            if time.monotonic() - last >= 15:
                report("Checking audit origins", started=start, done=checked+interrupted, total=total)
                last = time.monotonic()
    report(f"Verified {checked:,} origins, {interrupted:,} interruptions without references")
    return dict(checked=checked, interrupted_without_reference=interrupted, total=total)


def candidate_stage():
    """Validate a pin on the read-only mount or advance a fresh disposable clone."""
    import time
    from assessment.validation_progress import report
    from oeis_learn import _native
    from oeis_learn.run import Run
    from assessment import rewrite_validation
    from assessment.recovery_study import signature
    from assessment.storage_study import growth, saved_inventory

    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-stage", choices=["parity", "history", "workers", "continue"], required=True)
    parser.add_argument("--catalog", type=Path, default=Path("/catalog"))
    parser.add_argument("--state", type=Path, default=Path("/source"))
    parser.add_argument("--history-root", type=Path, action="append", default=[])
    parser.add_argument("--device", choices=["hip", "cpu"], default="cpu")
    parser.add_argument("--run-seconds", type=int)
    parser.add_argument("--solver-workers", type=int, default=2)
    parser.add_argument("--check-workers", type=int, default=2)
    parser.add_argument("--rules")
    parser.add_argument("--all-rules", action="store_true")
    parser.add_argument("--failure-output", type=Path)
    args = parser.parse_args()
    stage, state = args.candidate_stage, args.state
    if args.rules is not None:
        parser.error("candidate mode accepts only defaults or --all-rules, omit --rules")
    if args.failure_output and (not args.all_rules or stage not in ("history", "workers")):
        parser.error("failure export requires all-rules history or workers")
    result = dict(status="passed", stage=stage,
                  rewrite_policy=dict(version=_native.REWRITE_VERSION, rules=list(_native.DEFAULT_REWRITE_RULES)))

    if args.all_rules:
        result["rewrite_policy"] = rewrite_validation.ALL_RULES

    def verify_policy(run):
        if args.all_rules:
            rewrite_validation.configure(run)
        elif run.withdrawal or run.workers.rewrite_rules is not None:
            raise ValueError("candidate requires a default-policy save")
        else:
            # This historical canary labels the original twelve-rule baseline.
            run.workers.rewrite_rules = list(_native.DEFAULT_REWRITE_RULES)

    if stage == "history":
        originals = {} if args.all_rules else None
        result.update(check_history(state, args.history_root, originals=originals))
        if args.all_rules:
            panel = rewrite_validation.review_panel(args.catalog, originals)
            result["measured_rewrites"] = panel.summary(args.failure_output)
    elif stage == "parity":
        if args.all_rules:
            report("Checking each registered rewrite switch and the combined policy")
            result["rule_checks"] = rewrite_validation.check_switches()
        for exhaustive in ("0", "1"):
            report(("Direct" if exhaustive == "0" else "Exhaustive") + " CPU recovery and draw signature")
            os.environ["OEIS_EXHAUSTIVE_RECOVERY"] = exhaustive
            with closing(Run(args.catalog, state, "cpu", inspect_only=True)) as run:
                verify_policy(run)
                actual = signature(run)
                if actual != result.setdefault("signature", actual):
                    raise ValueError("exhaustive CPU training parity failed")
                result.update(generation=run.archive.generation, model_version=run.writer.version)
    else:
        if state.resolve() == Path("/source") or not (state.parent / "disposable").is_file():
            raise ValueError("continuation requires a disposable clone")
        history = state.parent / "history"
        history.mkdir()
        os.environ.update(OEIS_HISTORY_DIR=str(history), OEIS_CONVERSION_HISTORY=str(history),
                          OEIS_TESTED_SEED="", OEIS_PHASE_TIMING="1", OEIS_HANDOFF_METRICS="1")
        before = saved_inventory(state, [history])
        pin = before["pin"]
        workers = dict(fast_workers=2, solver_workers=args.solver_workers, check_workers=args.check_workers,
                       cross_target_matching=stage == "workers", archive_transfer=stage == "workers")
        report(f"Recovering disposable G{pin['generation']} on {args.device}")
        startup = time.monotonic()
        with closing(Run(args.catalog, state, args.device, **workers)) as run:
            verify_policy(run)
            if run.archive.generation != pin["generation"]:
                raise ValueError("unexpected fallback during continuation")
            if stage == "workers":
                if not args.run_seconds or args.run_seconds <= 0:
                    raise ValueError("missing worker arm duration")
                from assessment.recipient_study import frozen_streams, prepare_workers, worker_settings, worker_stream
                def synchronize():
                    if args.device == "hip":
                        import torch
                        torch.cuda.synchronize()
                measurements = rewrite_validation.Measurements() if args.all_rules else None
                settings = worker_settings(args.run_seconds)
                failures = run.worker_failures
                report(f"Processing {run.workers.depth()} restored jobs in fixed order before timing")
                result["restored"] = prepare_workers(run)
                streams = frozen_streams(run, settings)
                synchronize()
                result.update(settings=settings, startup_s=time.monotonic() - startup, streams=[])
                timer = state.parent.parent / "arm.running"
                timer.touch()
                started = time.monotonic()
                submitted = run.submitted
                try:
                    for name, jobs in streams.items():
                        report(f"Running {name} stream, {len(jobs)} proposals")
                        row = worker_stream(run, name, jobs, settings, synchronize, rewrites=measurements)
                        result["streams"].append(row)
                        if time.monotonic() - started > args.run_seconds:
                            raise ValueError("worker arm exceeded time budget")
                except (ValueError, RuntimeError, OSError) as exc:
                    metrics = run.timing.handoffs.snapshot(run.workers)
                    print(json.dumps(dict(status="failed", workload=name, detail=str(exc),
                                          split=metrics["split"], cap=metrics["cap"], pools=metrics["pools"],
                                          counts=metrics["counts"]), allow_nan=False), flush=True)
                    raise
                finally:
                    timer.unlink(missing_ok=True)
                elapsed = time.monotonic() - started
                if run.workers.depth() or run.worker_failures != failures:
                    raise ValueError("worker arm failed or did not drain")
                if measurements is not None:
                    result["measured_rewrites"] = measurements.summary(args.failure_output)
                result.update(elapsed=elapsed, submitted=run.submitted-submitted, workers=workers,
                              stateful_probes=sum(row["stateful_probes"] for row in result["streams"]),
                              recipients=run.recipient_audits, pending=run.workers.depth(),
                              handoffs=run.timing.handoffs.snapshot(run.workers))
            else:
                report("Performing one optimizer update")
                run.update_learner(8)
                if run.writer.version != pin["model_version"] + 1:
                    raise ValueError("no completed optimizer update")
            report("Saving disposable checkpoint")
            pause = time.monotonic()
            run.save()
            result["save_pause_ms"] = (time.monotonic() - pause) * 1000
            for row in result.get("streams", []):
                row["save_pause_ms"] = result["save_pause_ms"]
            version = run.writer.version
        report("Reopening and checking the new generation")
        with closing(Run(args.catalog, state, args.device, **workers)) as reopened:
            verify_policy(reopened)
            if args.all_rules:
                result["saved_rewrites"] = reopened.archive.saved_rewrites
            if reopened.archive.generation != pin["generation"]+1 or reopened.writer.version != version:
                raise ValueError("trained checkpoint failed to reopen")
        after = saved_inventory(state, [history])
        result.update(before=before, after=after, growth=growth(before, after))
        if stage == "workers" and result["growth"]["proposals"] != result["submitted"]:
            raise ValueError("saved proposals differ from the drained worker arm")
    print(json.dumps(result, allow_nan=False))


def main():
    from oeis_learn.clean_state import lock, write_json
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status
    if sys.argv[1:2] == ["--candidate-stage"]:
        return candidate_stage()
    if len(sys.argv) > 1:
        return maintenance()
    catalog = Path("/catalog")
    directory = Path("/clean")
    active = directory / "oeis-state"
    receipt = json.loads((active / "conversion.receipt.json").read_text())
    manifest = Path("/canary.json")
    checks = json.loads(manifest.read_text()) if manifest.is_file() else {}
    for key, value in checks.get("receipt", {}).items():
        if receipt.get(key) != value:
            raise ValueError(f"conversion receipt differs for {key}")
    original = receipt.get("original_publication")
    if "original_generation" in checks and (original or {}).get("generation") != checks["original_generation"]:
        raise ValueError("unexpected original generation")
    entries = checks.get("entries", {})
    for entry, expected in entries.items():
        audited = receipt["by_entry"][entry]
        if any(audited[key] != value for key, value in expected["inventory"].items()):
            raise ValueError(f"inconsistent original inventory for {entry}")
    workers = checks.get("workers", {"fast_workers": 2, "solver_workers": 16, "check_workers": 12})

    with tempfile.TemporaryDirectory(prefix="canary-", dir=directory) as work:
        state = Path(work) / "oeis-state"
        os.environ["OEIS_HISTORY_DIR"] = str(Path(work) / "new-history")
        os.environ["OEIS_CONVERSION_HISTORY"] = str(directory / "history")
        with lock(active / "writer.lock", shared=True):
            before = saved_status(active)
            if before["save_generation"] != 1 or before["checkpoint_digest"] != receipt["checkpoint_digest"]:
                raise ValueError("the clean baseline already advanced")
            subprocess.run(["cp", "-a", "--reflink=auto", str(active), str(state)], check=True)
        with closing(Run(catalog, state, "hip", **workers)) as run:
            probe = next(iter(run.archive.entry_ids), None)
            run.update_learner(8)
            run.save()
        with closing(Run(catalog, state, "hip", **workers)) as resumed:
            if resumed.archive.generation != before["save_generation"] + 1 or resumed.writer.version != before["model_version"] + 1:
                raise ValueError("checkpoint did not resume the trained writer")
        rows = {}
        if probe is not None:
            for snapshot in (state, directory / "history" / "qualified"):
                evidence = replay(catalog, snapshot, probe)
                if not any(row["outcome"] == "pass" and not row.get("replay_changed") for row in evidence):
                    raise ValueError(f"eligible program failed to replay for {probe} in {snapshot}")
        for entry, expected in entries.items():
            actual = replay(catalog, state, entry)
            if not actual or any(r["outcome"] != expected["clean_outcome"] or r.get("replay_changed") for r in actual):
                raise ValueError(f"clean replay disagrees for {entry}")
            original_rows = replay(catalog, directory / "history" / "original", entry, generation=original["generation"])
            if len(original_rows) != expected["inventory"]["original_rows"] or any(r["outcome"] != expected["original_outcome"] for r in original_rows):
                raise ValueError(f"archived replay disagrees for {entry}")
            rows[entry] = dict(clean_rows=len(actual), original_rows=len(original_rows))
        after = saved_status(state)
        result = dict(status="passed", baseline=receipt["checkpoint_digest"], trained=after["checkpoint_digest"],
                      model_version=after["model_version"], replay=rows, image=os.environ["OEIS_IMAGE_DIGEST"],
                      revision=os.environ["OEIS_CODE_REVISION"])
        write_json(directory / "canary.receipt.json", result)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
