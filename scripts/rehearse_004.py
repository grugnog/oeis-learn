"""One private continuation, checkpoint and fresh-process restart on a stopped writer."""

import argparse
import copy
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
import zipfile
from collections import Counter
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path

ROUTINE = dict(fast_workers=2, solver_workers=16, check_workers=12,
               proposal_batch_size=64, training_batch_size=32,
               archive_transfer=True, cross_target_matching=True)
GIB = 1 << 30


def log(message):
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {message}", flush=True)


def record(args, message, **values):
    path = args.output / "summary.json"
    report = json.loads(path.read_text()) if path.is_file() else {}
    report.update(values, stage=message, elapsed_s=round(time.monotonic() - args.started, 2))
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    pending.replace(path)
    log(message)


def clone(source, dest):
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Expected regular file {source}")
    try:
        with source.open("rb") as src, dest.open("xb") as out:
            fcntl.ioctl(out, 0x40049409, src.fileno())  # Linux FICLONE, never a hard link
    except OSError:
        shutil.copyfile(source, dest)


def copy_stopped(args):
    from oeis_learn.archive_reader import ARCHIVE_FORMAT, latest, publication

    source, state = args.source, args.state
    record(args, f"1/{args.stages} Waiting for the stopped writer (up to 10 minutes)")
    start = time.monotonic()
    with (source / "writer.lock").open("rb") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() - start >= 600:
                    raise ValueError("Stop the trainer before repeating the rehearsal") from None
                time.sleep(5)
        record(args, f"1/{args.stages} Copying only the archived state, checkpoint and visible index")
        paths = [source / "archive.sqlite"]
        for suffix in ("-wal", "-journal"):
            side = source / ("archive.sqlite" + suffix)
            if side.is_file() and side.stat().st_size:
                paths.append(side)
        index = source / "visible-index.sqlite"
        if index.is_file() and not (source / "visible-index.sqlite-wal").exists():
            paths.append(index)
        size = sum(p.stat().st_size for p in paths)
        bundle = max((p.stat().st_size for p in source.glob("generation-*.pt")), default=0)
        free = shutil.disk_usage(state).free
        # Private archive, one source bundle, new checkpoint, verification spool and headroom.
        if free < size + 4 * bundle + 2 * GIB:
            raise ValueError(f"Insufficient free space for a private copy ({free / GIB:.1f} GiB free)")
        for path in paths:
            log(f"Copying {path.name} ({path.stat().st_size/GIB:.2f} GiB)")
            clone(path, state / path.name)
        # Open only the copy. SQLite reconstructs its own shared memory from committed WAL frames.
        with closing(sqlite3.connect(state / "archive.sqlite")) as db:
            head = latest(db)
            if not head or db.execute("PRAGMA user_version").fetchone()[0] != ARCHIVE_FORMAT:
                raise ValueError("Need a complete compact training state")
            receipt, _, name = publication(db, head[0])
            if name != f"generation-{head[0]:08d}.pt":
                raise ValueError("Unrecognized checkpoint path")
        clone(source / name, state / name)
    record(args, f"Source released. Using only the private G{head[0]} copy", source=receipt,
           source_bundle_bytes=(state / name).stat().st_size, free_before_bytes=free)
    return receipt


def signature(run):
    """Probe ordered winners, future draws and pending work without consuming any of them."""
    from oeis_learn.training_snapshot import winners

    archive = copy.copy(run.archive)
    archive.request_stateful = None
    rng = copy.deepcopy(run.learning_rng)
    pool = hashlib.sha256()
    for row in winners(archive):
        pool.update(json.dumps(row, separators=(",", ":")).encode())
    draws = [list(archive.sample_examples(rng, 8)) for _ in range(6)]

    def digest(data):
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    return dict(pool=pool.hexdigest(), stats=archive.stats(), draws=digest([draws, rng.getstate()]),
                search=digest([run.cursor, run.passes, run.ordinal, run.rng.getstate(), run.learn_due,
                               run.pending_training_draws, list(run.decoded_pages)]),
                pending=digest([(stage, job["cursor"]) for stage, job in run.workers.pending()]),
                generation=archive.generation, model_version=run.writer.version)


def export_source(args, run, receipt):
    import torch
    from oeis_learn.learning import compact_model, compact_weights_digest

    # Export the actual restored source before this experiment changes any weights.
    model = compact_model(run.learner.capture(), receipt)
    digest = compact_weights_digest(model)
    expected = run.archive.expected_summary.get("compact_weights_sha256")
    if expected is not None and expected != digest:
        raise ValueError("Model differs from source publication")
    path = args.output / "model.pt"
    torch.save(model, path)
    if compact_weights_digest(torch.load(path, map_location="cpu", weights_only=True)) != digest:
        raise ValueError("Compact model round trip failed")
    return dict(weights_sha256=digest, publication_digest_present=expected is not None, bytes=path.stat().st_size)


def counters(run):
    return dict(optimizer_steps=run.training_metrics["optimizer_steps"], examples=run.training_metrics["examples"],
                proposals=run.submitted, worker_failures=run.worker_failures, source_errors=run.source_errors,
                deferrals=run.proposal_deferrals, deferred_seconds=run.proposal_deferral_seconds,
                solver_capacity_skips=run.solver_capacity_skips)


def drain(run):
    run.drain()
    run.drain(learn=False)  # A final draw may have requested a stateful witness.


def window(args, run, seconds, *, through_drain=False):
    """A None duration runs exactly one real calibration, keeping its pending work."""
    import torch
    from oeis_learn.timing import WorkerResources

    busy = Path("/sys/class/drm") / os.environ.get("OEIS_RENDER_NAME", "renderD128") / "device/gpu_busy_percent"
    readings, samples = [], []
    prior_timeouts = len(run.timeout_receipts)
    before, causes, failures = counters(run), Counter(run.worker_failure_causes), run.execution_failures.copy()
    if args.device == "hip":
        torch.cuda.synchronize()
    resources = WorkerResources()
    run.workers.dispatch()
    start = sample = time.monotonic()
    while (not run.worker_scaler.settled if seconds is None else time.monotonic() - start < seconds):
        run.batch()
        now = time.monotonic()
        if seconds is None and now - start > 120:
            raise TimeoutError("Startup controller did not settle")
        if now >= sample:
            sample = now + 1
            resources.sample(run.workers.slots, force=True)
            depths = {k: run.workers.depth(k) for k in run.workers.queues}
            split = [run.fast_workers, run.solver_workers, run.check_workers]
            samples.append(dict(s=round(now-start, 2), queues=depths, split=split, **counters(run)))
            if args.device == "hip":
                try:
                    readings.append(int(busy.read_text()))
                except (OSError, ValueError):
                    pass
            if len(samples) % 15 == 0:
                log(f"Training {now-start:.0f}/{seconds or 90}s, workers {split}, "
                    f"{counters(run)['optimizer_steps']-before['optimizer_steps']} updates, queues {depths}")
    released = time.monotonic()
    if through_drain:
        drain(run)
    if args.device == "hip":
        torch.cuda.synchronize()
    end = time.monotonic()
    elapsed = end - start
    resources.sample(run.workers.slots, force=True)
    delta = {k: v - before[k] for k, v in counters(run).items()}
    return dict(seconds=elapsed, drain_s=end-released if through_drain else None, totals=delta,
                resources=resources.snapshot(), pending=run.workers.depth(),
                per_second={k: delta[k]/elapsed for k in
                ("optimizer_steps", "examples", "proposals")}, samples=samples,
                last_source_error=run.last_source_error if delta["source_errors"] else None,
                last_worker_failure=run.last_worker_failure if delta["worker_failures"] else None,
                timeout_receipts=run.timeout_receipts[prior_timeouts:prior_timeouts + 8],
                gpu_busy_percent=readings or None, worker_causes=dict(Counter(run.worker_failure_causes)-causes),
                execution_failures=dict(run.execution_failures-failures))


def new_audits(args, archive):
    from oeis_learn import compact, _native
    from oeis_learn.rewrite_metrics import FAILURES

    budgets, rates, policies, examples = Counter(), Counter(), Counter(), []
    rows = archive.db.execute("""SELECT e.id, e.entry, e.extra, r.payload FROM clean_events e
        JOIN clean_results c ON c.id=e.result JOIN clean_programs p ON p.id=c.program
        JOIN rules r ON r.id=p.rule WHERE e.generation=?""", (archive.generation,))
    for identity, entry, raw, payload in rows:
        budgets[json.loads(payload)["fuel"]] += 1
        ref = json.loads(raw).get("rewrite")
        if not ref:
            continue
        audit = compact.expand(ref, [archive.lineage.directory])
        rates[str(audit.get("coverage", {}).get("rate"))] += 1
        policies["all" if audit.get("rules") == list(_native.REWRITE_RULES) else "other"] += 1
        if audit["disposition"] in FAILURES and len(examples) < 12:
            examples.append(dict(entry=entry, id=identity, rewrite=audit))
    return dict(fuel=dict(budgets), rates=dict(rates), policies=dict(policies),
                metrics=archive.saved_rewrites, fallback_examples=examples)


def training_pairs(args, run, startup):
    """Measure normal training on a single evolving trajectory after the last save."""
    from assessment.worker_scale import fixed, order, set_split
    from oeis_learn import OPTIONAL_AUDIT_CAPACITY

    budget = startup["budget"]
    splits = dict(fixed=fixed(budget), auto=startup["split"])
    study = dict(startup=startup, budget=budget, cap=OPTIONAL_AUDIT_CAPACITY,
                 generation=run.archive.generation, order=[], pairs=[],
                 training="Alternating windows on one evolving private restart, timed through drain",
                 replay="Matched two-sequence fixture on fresh copies at the measured counts")
    run.timing.study.synchronize = None
    backlog = run.workers.depth()
    record(args, f"6/7 Finishing {backlog} jobs after restart before comparing worker counts")
    started = time.monotonic()
    drain(run)
    study["restored_drain"] = dict(initial=backlog, pending=run.workers.depth(),
                                   seconds=time.monotonic() - started,
                                   last_worker_failure=run.last_worker_failure,
                                   timeout_receipts=run.timeout_receipts[:8])
    log(f"Restart backlog drained in {study['restored_drain']['seconds']:.1f}s")
    previous = None
    for repeat, arm in order(("fixed", "auto")):
        split = splits[arm]
        label = f"6/7 Pair {repeat+1}/3 {arm} {split}"
        warm = None
        if split != previous:
            record(args, f"{label} warming workers and draining warmup jobs", worker_study=study)
            set_split(run, split, budget)
            warm = window(args, run, 2 if args.device == "hip" else 1, through_drain=True)
            previous = split
        record(args, f"{label} measuring {args.seconds}s plus drain", worker_study=study)
        row = window(args, run, args.seconds, through_drain=True)
        totals, rates = row["totals"], row["per_second"]
        row.update(split=split, warmup=warm, proposals_s=rates["proposals"], updates_s=rates["optimizer_steps"],
                   worker_failures=totals["worker_failures"], source_errors=totals["source_errors"])
        if arm == "auto":
            row["scaling"] = {k: startup[k] for k in ("settled", "split", "error")}
        if repeat == len(study["pairs"]):
            study["pairs"].append({})
        study["pairs"][repeat][arm] = row
        study["order"].append(arm)
        record(args, f"{label} {row['proposals_s']:.1f} proposals/s, {row['updates_s']:.2f} steps/s, "
               f"{row['drain_s']:.1f}s drain, {row['worker_failures']} worker failures", worker_study=study)


def controlled_pairs(args):
    """No large recovery or live training state in this process."""
    import torch
    from assessment.storage_study import fixture
    from assessment.worker_scale import compare, options, order, replay
    from oeis_learn.run import Run

    study = json.loads((args.output / "summary.json").read_text())["worker_study"]
    for name in ("OEIS_HISTORY_DIR", "OEIS_CONVERSION_HISTORY", "OEIS_HISTORY_ROOTS",
                 "OEIS_TESTED_SEED", "OEIS_RECOVERY_STUDY", "OEIS_RECOVERY_PROGRESS"):
        os.environ.pop(name, None)
    root = args.state / "controls"
    root.mkdir()
    catalog, pin = root / "catalog", root / "pin"
    record(args, "7/7 Small matched replay, six trials, no further source reads")
    fixture(catalog, pin, 32)
    os.environ.update(OEIS_PHASE_TIMING="1", OEIS_HANDOFF_METRICS="1")
    fence = torch.cuda.synchronize if args.device == "hip" else lambda: None
    proposals = 480 if args.device == "hip" else 96
    for repeat, arm in order(("fixed", "auto")):
        row = study["pairs"][repeat][arm]
        record(args, f"7/7 Replay {repeat+1}/3 {arm} {row['split']}, 3 × {proposals} proposals", worker_study=study)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            state = shutil.copytree(pin, Path(directory) / "state")
            with closing(Run(catalog, state, args.device, training_batch_size=32, archive_transfer=True,
                             cross_target_matching=True, **options(row["split"]))) as run:
                row["replay"] = replay(run, proposals=proposals, synchronize=fence)
    summary = compare(study["pairs"], study["budget"])
    if args.device == "hip":
        summary["checks"]["workstation_reference"] = study["budget"] == 30
    summary["passed"] = all(summary["checks"].values())
    study["summary"] = summary
    missed = [key for key, ok in summary["checks"].items() if not ok]
    outcome = f"Review {', '.join(missed)}" if missed else "All measured checks passed"
    record(args, f"Worker comparisons complete. {outcome}", worker_study=study)


def stage(args, restart, launched):
    os.environ.update(OEIS_RECOVERY_STUDY="1", OEIS_RECOVERY_PROGRESS="1", OEIS_EXHAUSTIVE_RECOVERY="0",
                      OEIS_TRAINING_SNAPSHOT="1", OEIS_HISTORY_DIR=str(args.state / "history"), OEIS_TESTED_SEED="")
    from oeis_learn import _native
    from oeis_learn.run import Run
    import torch

    if args.device == "hip" and (not torch.version.hip or not torch.cuda.is_available()
                                 or _native.build_revision() != os.environ["OEIS_CODE_REVISION"]):
        raise ValueError("HIP device or image revision check failed")
    if _native.DEFAULT_FUEL != 16_000_000 or len(_native.REWRITE_RULES) != 27:
        raise ValueError("Unexpected execution policy")
    if restart:
        prior = json.loads((args.output / "summary.json").read_text())
        receipt = prior["source"]
        record(args, f"5/{args.stages} Fresh process, verified snapshot and first optimizer step (target under 10 min)")
    else:
        receipt = copy_stopped(args)
        record(args, f"2/{args.stages} Restore the source once (previous G84 direct recovery took about 30 min)")
    settings = args.settings.copy()
    if args.combined and not restart:
        for key in ("fast_workers", "solver_workers", "check_workers"):
            settings.pop(key)
        settings["auto_workers"] = True
    start = time.monotonic()
    with closing(Run(args.catalog, args.state, args.device, **settings)) as run:
        restore = time.monotonic() - start
        archive = run.archive
        if archive.generation != receipt["generation"] + int(restart) or not archive.entry_ids or run.withdrawal:
            raise ValueError("Expected intact, nonempty source without a withdrawn rule policy")
        recovery = dict(path=archive.recovery_path, seconds=restore, phases=run.recovery_seconds,
                        archive=run.archive_recovery_seconds)
        if restart:
            if archive.recovery_path != "snapshot":
                raise ValueError("Snapshot unavailable, direct fallback ran")
            probe = time.monotonic()
            actual = signature(run)
            probe = time.monotonic() - probe
            mismatch = [k for k, v in actual.items() if v != prior["signature"].get(k)]
            record(args, "Checking continuation and first update", restart=recovery,
                   signature_seconds=probe, mismatched_fields=mismatch, restored_signature=actual)
            if mismatch:
                raise ValueError(f"Restored state differs in {mismatch}")
            previous = counters(run)["optimizer_steps"]
            run.workers.dispatch()
            deadline = time.monotonic() + 120
            while counters(run)["optimizer_steps"] == previous:
                if time.monotonic() >= deadline:
                    raise TimeoutError("No optimizer step after restart")
                run.batch()
            study = run.timing.study.snapshot()
            first = study["first_update_ns"] / 1e9 - launched
            record(args, f"First step after {first:.1f}s including {probe:.1f}s of parity checks",
                   launch_to_first_update_s=first, excluding_signature_s=first-probe, restart_timing=study)
            if args.combined:
                training_pairs(args, run, prior["scaling"])
            return

        model = export_source(args, run, receipt)
        label = "Calibrating worker counts during training (typically 20–90s)" if args.combined else (
            f"Normal training for {args.seconds}s")
        record(args, f"3/{args.stages} {label}", bootstrap=recovery, model=model,
               settings=run.settings_history[-1]["settings"])
        # Fence the window boundaries, never each update in the throughput sample.
        run.timing.study.synchronize = None
        metrics = window(args, run, None if args.combined else args.seconds)
        scaling = run.worker_scaler.report() if run.worker_scaler else None
        if scaling:
            log(f"Settled at {scaling['split']} after {scaling['elapsed_s']:.1f}s ({scaling['reason']})")
        record(args, f"4/{args.stages} Publishing one private checkpoint and sealing the archive (previously about 5 min)",
               training=metrics, scaling=scaling, settings=run.settings_history[-1]["settings"])
        saved = time.monotonic()
        run.save()
        pause = time.monotonic() - saved
        record(args, f"Private save complete in {pause:.1f}s. Comparing upcoming work",
               save_seconds=pause, checkpoint_bytes=(args.state / f"generation-{archive.generation:08d}.pt").stat().st_size,
               block_bytes={k: run.timing.counters[k] for k in ("training_row_block_bytes", "parent_block_bytes")},
               save_timing=run.timing.study.snapshot(), signature=signature(run), audits=new_audits(args, archive))
        if not metrics["totals"]["optimizer_steps"] or not metrics["totals"]["proposals"]:
            raise ValueError("No optimizer or proposal progress in the training window")


def child_stage(args, phase, started):
    try:
        if phase == "replay":
            controlled_pairs(args)
        else:
            stage(args, phase == "restart", started)
    except BaseException:
        # The launcher may be collecting the console log in another process.
        # Persist the exception in the review even if that log is unavailable.
        record(args, json.loads((args.output / "summary.json").read_text())["stage"],
               child_error=traceback.format_exc()[-32768:])
        raise


def supervise(args, phase):
    started = time.monotonic()
    limit = {"upgrade": 7200, "restart": 1500, "replay": 600}[phase]
    child = get_context("spawn").Process(target=child_stage, args=(args, phase, started))
    child.start()
    try:
        while child.is_alive():
            child.join(30)
            if not child.is_alive():
                break
            elapsed = time.monotonic() - args.started
            label = json.loads((args.output / "summary.json").read_text())["stage"]
            log(f"{label} | elapsed {elapsed/60:.1f} min | {shutil.disk_usage(args.state).free/GIB:.1f} GiB free")
            if time.monotonic() - started > limit:
                raise TimeoutError(f"Time limit exceeded during {label}")
        if child.exitcode:
            raise RuntimeError(f"Worker exited with code {child.exitcode}. See the log.")
    finally:
        if child.is_alive():
            child.terminate()
            child.join(10)
            if child.is_alive():
                child.kill()
                child.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "hip"), default="hip")
    parser.add_argument("--combined", action="store_true", help="Include startup and settled worker comparisons")
    parser.add_argument("--seconds", type=int, help="Seconds per training window (combined 15, standalone 90)")
    args = parser.parse_args()
    if args.seconds is None:
        args.seconds = 15 if args.combined else 90
    if not 1 <= args.seconds <= 300:
        parser.error("Use a window of 1 to 300 seconds")
    args.stages = 7 if args.combined else 5
    args.started = time.monotonic()
    args.output.mkdir(exist_ok=True, parents=True)
    if (args.output / "summary.json").exists():
        parser.error("Use a fresh output directory")
    args.settings = ROUTINE.copy() if args.device == "hip" else dict(
        ROUTINE, fast_workers=1, solver_workers=1, check_workers=1, proposal_batch_size=8, training_batch_size=8)
    if args.combined:
        # The wrapper mounts the revision's assessment package next to this script.
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from assessment.worker_scale import fixed, options
        from oeis_learn.autoscale import StartupScaler
        from oeis_learn.timing import WorkerResources

        budget = StartupScaler(WorkerResources.cpu_capacity() or 1).budget
        args.settings.update(options(fixed(budget)))
    record(args, "Starting isolated rehearsal", status="running", device=args.device, workers=args.settings,
           combined=args.combined,
           revision=os.environ.get("OEIS_CODE_REVISION"), image=os.environ.get("OEIS_IMAGE_DIGEST"))
    try:
        with tempfile.TemporaryDirectory(prefix="private-", dir=args.output) as directory:
            args.state = Path(directory)
            os.environ["TMPDIR"] = directory
            supervise(args, "upgrade")
            supervise(args, "restart")
            if args.combined:
                supervise(args, "replay")
        record(args, "Rehearsal finished. Live state and launch selection unchanged.", status="complete")
    except BaseException:
        last = json.loads((args.output / "summary.json").read_text())
        record(args, "Rehearsal interrupted", status="failed", failed_stage=last["stage"],
               error=last.get("child_error", traceback.format_exc()))
        raise
    finally:
        with zipfile.ZipFile(args.output / "review.zip", "w", zipfile.ZIP_DEFLATED) as review:
            for name in ("summary.json", "model.pt"):
                path = args.output / name
                if path.is_file():
                    review.write(path, name)
            path = args.output / "run.log"
            if path.is_file():
                with path.open("rb") as stream:
                    stream.seek(max(0, path.stat().st_size - 256*1024))
                    review.writestr("run.log", stream.read())


if __name__ == "__main__":
    main()
