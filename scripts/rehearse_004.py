"""One private continuation, checkpoint and fresh-process restart on a stopped writer."""

import argparse
import copy
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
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
    record(args, "1/5 Waiting for the stopped writer (up to 10 minutes)")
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
        record(args, "1/5 Copying only the archived state, checkpoint and visible index")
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
                deferrals=run.proposal_deferrals, deferred_seconds=run.proposal_deferral_seconds)


def window(args, run):
    import torch

    busy = Path("/sys/class/drm") / os.environ.get("OEIS_RENDER_NAME", "renderD128") / "device/gpu_busy_percent"
    readings, samples = [], []
    prior_timeouts = len(run.timeout_receipts)
    before, causes, failures = counters(run), Counter(run.worker_failure_causes), run.execution_failures.copy()
    run.workers.dispatch()
    start = sample = time.monotonic()
    while time.monotonic() - start < args.seconds:
        run.batch()
        now = time.monotonic()
        if now >= sample:
            sample = now + 1
            depths = {k: run.workers.depth(k) for k in run.workers.queues}
            samples.append(dict(s=round(now-start, 2), queues=depths, **counters(run)))
            if args.device == "hip":
                try:
                    readings.append(int(busy.read_text()))
                except (OSError, ValueError):
                    pass
            if len(samples) % 15 == 0:
                log(f"Training {now-start:.0f}/{args.seconds}s, "
                    f"{counters(run)['optimizer_steps']-before['optimizer_steps']} updates, queues {depths}")
    if args.device == "hip":
        torch.cuda.synchronize()
    elapsed = time.monotonic() - start
    delta = {k: v - before[k] for k, v in counters(run).items()}
    return dict(seconds=elapsed, totals=delta, per_second={k: delta[k]/elapsed for k in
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
        record(args, "5/5 Fresh process, verified snapshot and first optimizer step (target under 10 min)")
    else:
        receipt = copy_stopped(args)
        record(args, "2/5 Restore the source once (previous G84 direct recovery took about 30 min)")
    start = time.monotonic()
    with closing(Run(args.catalog, args.state, args.device, **args.settings)) as run:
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
            return

        model = export_source(args, run, receipt)
        record(args, f"3/5 Normal training for {args.seconds}s", bootstrap=recovery, model=model,
               settings=run.settings_history[-1]["settings"])
        # Fence the window boundaries, never each update in the throughput sample.
        run.timing.study.synchronize = None
        if args.device == "hip":
            torch.cuda.synchronize()
        metrics = window(args, run)
        record(args, "4/5 Publishing one private checkpoint and sealing the archive", training=metrics)
        saved = time.monotonic()
        run.save()
        pause = time.monotonic() - saved
        record(args, f"Private save complete in {pause:.1f}s. Comparing upcoming work",
               save_seconds=pause, checkpoint_bytes=(args.state / f"generation-{archive.generation:08d}.pt").stat().st_size,
               block_bytes={k: run.timing.counters[k] for k in ("training_row_block_bytes", "parent_block_bytes")},
               save_timing=run.timing.study.snapshot(), signature=signature(run), audits=new_audits(args, archive))
        if not metrics["totals"]["optimizer_steps"] or not metrics["totals"]["proposals"]:
            raise ValueError("No optimizer or proposal progress in the training window")


def supervise(args, restart):
    started = time.monotonic()
    child = get_context("spawn").Process(target=stage, args=(args, restart, started))
    child.start()
    try:
        while child.is_alive():
            child.join(30)
            if not child.is_alive():
                break
            elapsed = time.monotonic() - args.started
            phase = json.loads((args.output / "summary.json").read_text())["stage"]
            log(f"{phase} | elapsed {elapsed/60:.1f} min | {shutil.disk_usage(args.state).free/GIB:.1f} GiB free")
            if time.monotonic() - started > (1500 if restart else 7200):
                raise TimeoutError(f"Time limit exceeded during {phase}")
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
    parser.add_argument("--seconds", type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300:
        parser.error("Use a window of 1 to 300 seconds")
    args.started = time.monotonic()
    args.output.mkdir(exist_ok=True, parents=True)
    if (args.output / "summary.json").exists():
        parser.error("Use a fresh output directory")
    args.settings = ROUTINE if args.device == "hip" else dict(
        ROUTINE, fast_workers=1, solver_workers=1, check_workers=1, proposal_batch_size=8, training_batch_size=8)
    record(args, "Starting isolated rehearsal", status="running", device=args.device, workers=args.settings,
           revision=os.environ.get("OEIS_CODE_REVISION"), image=os.environ.get("OEIS_IMAGE_DIGEST"))
    try:
        with tempfile.TemporaryDirectory(prefix="private-", dir=args.output) as directory:
            args.state = Path(directory)
            os.environ["TMPDIR"] = directory
            supervise(args, False)
            supervise(args, True)
        record(args, "Rehearsal finished. Live state and launch selection unchanged.", status="complete")
    except BaseException:
        last = json.loads((args.output / "summary.json").read_text())["stage"]
        record(args, "Rehearsal interrupted", status="failed", failed_stage=last, error=traceback.format_exc())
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
