"""Private periodic checkpoint trial. The installed trainer needs no diagnostic switches."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import time
import traceback
import zlib

if __package__:
    from . import verify_migrated_run as base
else:
    import verify_migrated_run as base


# The host reads a reviewed, tracked receipt. A trial cannot nominate a
# different report or bless itself by supplying a digest on the command line.
REPO = Path(__file__).resolve().parent.parent
STAGES = ("fast", "solver", "evaluation")
NATIVE_INPUTS = ("crates", "Cargo.lock", "Cargo.toml", "rust-toolchain.toml")


def receipt():
    return json.loads(base.read(REPO/"specs/010-reduce-discovery-storage/reviewed-audit.json"))


def reader_digest(package=REPO/"src/oeis_learn"):
    # Cover transitive imports too. A package manager can hard-link the
    # installed sources, so compare contents independently of save ownership.
    return base.digest({str(path.relative_to(package)): sha256(path.read_bytes()).hexdigest()
                        for path in package.rglob("*.py")})


def native_digest(candidate):
    if not re.fullmatch("[0-9a-f]{40}", candidate):
        raise ValueError("invalid checkpoint build")
    objects = subprocess.check_output(["git", "-C", str(REPO), "rev-parse",
                                       *(f"{candidate}:{name}" for name in NATIVE_INPUTS)])
    return sha256(objects).hexdigest()


def approved(revision, image, device, marker, candidate):
    proof = receipt()
    if (set(proof) != {"format", "candidate_revision", "report_sha256", "installation", "initial", "reader", "native"}
            or proof["format"] != "checkpoint-series/v1"
            or not re.fullmatch("[0-9a-f]{40}", proof["candidate_revision"])
            or any(not re.fullmatch("[0-9a-f]{64}", proof[k]) for k in ("report_sha256", "initial"))
            or proof["reader"] != reader_digest() or proof["native"] != native_digest(candidate)
            or proof["installation"] != base.digest([revision, image, device, marker])):
        raise ValueError("installation or reader differs from the reviewed audit")
    return proof


def check_initial(first, proof):
    if proof and proof["initial"] != base.digest(first):
        raise ValueError("starting checkpoint differs from the reviewed audit")


def check_prefix(reader, initial):
    from oeis_learn import evidence_snapshots

    # Opening a fresh Run authenticates the actual replica files. Also
    # recompute the immutable SQLite rows and views that interpret those files.
    report = reader.report
    expected = report.get("imported")
    if (report["layout"] != "parquet" or report["events"] != initial["events"]
            or base.digest(report) != initial["history"] or not expected
            or evidence_snapshots.imported_seal(reader.db, expected["bounds"]) != expected):
        raise ValueError("changed imported evidence")
    evidence_snapshots.recheck(reader)


def resources(root=Path("/sys/fs/cgroup")):
    """Cumulative controller counters. Some rootless containers lack controllers."""
    out = {}
    for kind in ("cpu.stat", "io.stat", "io.pressure", "memory.pressure"):
        try:
            lines = (root/kind).read_text().splitlines()
            if kind == "cpu.stat":
                out["cpu_usec"] = int(dict(row.split() for row in lines)["usage_usec"])
            elif kind == "io.stat":
                devices = [dict(field.split("=") for field in row.split()[1:]) for row in lines]
                if devices:
                    out.update(read_bytes=sum(int(d["rbytes"]) for d in devices),
                               write_bytes=sum(int(d["wbytes"]) for d in devices))
            else:
                some = next(row for row in lines if row.startswith("some "))
                out[kind.split(".")[0]+"_pressure_usec"] = int(some.split("total=")[1])
        except (OSError, ValueError, IndexError, StopIteration, KeyError):
            continue
    return out


def sample(gauges):
    node = os.environ.get("OEIS_RENDER_NODE")
    if node:
        for name in ("gpu_busy_percent", "mem_busy_percent"):
            try:
                n = int((Path("/sys/class/drm")/Path(node).name/"device"/name).read_text())
                if 0 <= n <= 100:
                    for suffix, value in (("_sum", n), ("_samples", 1)):
                        gauges[name+suffix] = gauges.get(name+suffix, 0) + value
            except (OSError, ValueError):
                pass
    try:
        n = int(Path("/sys/fs/cgroup/memory.current").read_text())
        gauges["peak_memory_bytes"] = max(gauges.get("peak_memory_bytes", 0), n)
    except (OSError, ValueError):
        pass


def activity(run):
    state = run.training_metrics
    return dict(**base.completions(run), optimizer_steps=state["optimizer_steps"], examples=state["examples"],
                pages=state["released_pages"], solver_timeouts=run.worker_failure_causes.get("solver_wall_timeout", 0))


def health(run):
    # A solver deadline has its own ordinary receipt and may need an exit save.
    return run.source_errors, run.worker_failures-run.worker_failure_causes.get("solver_wall_timeout", 0)


def delta(current, previous):
    return {k: v-previous[k] for k, v in current.items() if k in previous}


CAUSES = ("worker_loss", "handler_error", "transport_timeout", "solver_wall_timeout")
STAGE_ERRORS = {f"{stage}.{kind}" for stage in STAGES for kind in ("lost", "failed", "timeout")}
FAILURE_PHASES = ("before_save", "verification", "settlement", "after_save", "before_shutdown",
                  "shutdown", "continuation")
ERROR_TYPES = {"AssertionError", "BufferError", "DatabaseError", "FileNotFoundError", "IndexError",
               "IntegrityError", "KeyError", "MemoryError", "OperationalError", "OSError", "OverflowError",
               "RuntimeError", "TimeoutError", "TypeError", "ValueError", "other"}


def failure_counts(run):
    # Restored runs include earlier failures. A single poll can deliver several
    # errors, including a solver deadline that overwrites last_worker_failure.
    sources, workers = health(run)
    return dict(source_errors=sources, unexpected_worker_failures=workers,
                **{k: run.worker_failure_causes.get(k, 0) for k in CAUSES},
                **{k: run.workers.flow.get(k, 0) for k in STAGE_ERRORS})


def verification_state(future):
    if future is None:
        return "idle"
    if not future.done():
        return "pending"
    if future.cancelled():
        return "cancelled"
    return "failed" if future.exception() is not None else "finished"


def record_failure(root, run, baseline, phase, generation, *, pending=None, error=None, **progress):
    """Report before close waits for pending work. Keep private text on the local terminal."""
    changes = delta(failure_counts(run), baseline)
    changes = {k: n for k, n in changes.items() if n}
    row = dict(phase=phase, generation=generation, verification=verification_state(pending),
               execution_full=run.execution_full, changes=changes, progress=progress)
    worker = run.last_worker_failure or {}
    detail = worker.get("detail", "") if changes.get("handler_error") else ""
    if changes.get("unexpected_worker_failures") and worker.get("cause") != "solver_wall_timeout":
        row["worker_stage"] = worker.get("stage", "unknown")
        if "elapsed_seconds" in worker:
            progress["worker_elapsed_ns"] = round(worker["elapsed_seconds"] * 1e9)
    if error is not None:
        detail = "".join(traceback.format_exception(error))
    if detail:
        # Evaluation workers send a formatted traceback. Keep its location
        # without exporting paths, source lines, IDs or exception messages.
        detail = detail[-4096:]
        frames = re.findall(r'File "[^"]*/oeis_learn/([a-z_0-9]+\.py)", line ([0-9]{1,8})\b', detail)
        if frames:
            row["file"], line = frames[-1]
            row["line"] = int(line)
        kinds = re.findall(r"^(?:\w+\.)*(\w+Error)(?::|$)", detail, re.MULTILINE)
        row["exception"] = kinds[-1] if kinds and kinds[-1] in ERROR_TYPES else "other"
    print("Checkpoint trial stopped", json.dumps(row, sort_keys=True), file=sys.stderr, flush=True)
    if changes.get("source_errors"):
        print("Catalog error", ascii(str(run.last_source_error)[-1024:]), file=sys.stderr, flush=True)
    if changes.get("handler_error") and worker.get("detail"):
        print("Worker error", ascii(worker["detail"][-4096:]), file=sys.stderr, flush=True)
    try:
        base.write(root/"failure.json", row)
    except OSError as write_error:
        # A full volume can be the original cause. Preserve the stop and its traceback.
        print("Cannot write checkpoint diagnostics", type(write_error).__name__, file=sys.stderr, flush=True)
    return row


def read_failure(root):
    """Only accept bounded counters and known labels from the disposable guest."""
    try:
        row = json.loads(base.read(root/"failure.json", 4096))
        if (not isinstance(row, dict) or row.keys() - {"phase", "generation", "verification", "execution_full",
                                                       "changes", "progress", "worker_stage", "exception",
                                                       "file", "line"}
                or row["phase"] not in FAILURE_PHASES
                or row["verification"] not in ("idle", "pending", "cancelled", "failed", "finished")
                or row.get("worker_stage", "unknown") not in (*STAGES, "solver_fit", "unknown")
                or row.get("exception", "other") not in ERROR_TYPES
                or ("file" in row) != ("line" in row)
                or "file" in row and row["file"] not in {p.name for p in (REPO/"src/oeis_learn").glob("*.py")}
                or type(row["execution_full"]) is not bool):
            return None
        numeric({"generation": row["generation"], "line": row.get("line", 0)}, {"generation", "line"})
        numeric(row["changes"], (), {*CAUSES, *STAGE_ERRORS, "source_errors", "unexpected_worker_failures"})
        numeric(row["progress"], (), {*STAGES, "optimizer_steps", "examples", "pages", "solver_timeouts",
                                      "batches", "wall_ns", "batch_ns", "save_ns", "worker_elapsed_ns"})
        return row
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


WORKLOAD = {"fast_workers", "solver_workers", "check_workers", "worker_budget", "sizing_settled",
            "proposal_batch_size", "training_batch_size", "fast_depth", "solver_depth", "evaluation_depth",
            "ready_training"}


def workload(run):
    """Snapshot sizing and backlog once at the end of an activity window."""
    scaler = run.worker_scaler
    return dict(fast_workers=run.fast_workers, solver_workers=run.solver_workers, check_workers=run.check_workers,
                worker_budget=scaler.budget, sizing_settled=int(scaler.settled),
                proposal_batch_size=run.proposal_batch_size, training_batch_size=run.training_batch_size,
                ready_training=run.archive.ledger.ready_training(),
                **{stage+"_depth": run.workers.depth(stage) for stage in STAGES})


def train(run, root, reserve, *, seconds=0, pending=None, phase="before_save", generation=None, save_ns=0):
    """Only count entire batches observed while the verifier was still running."""
    failures = health(run)
    counts = failure_counts(run)
    initial = last = activity(run)
    baseline = latest = resources()
    gauges = {}
    batches = longest = 0
    start = end = sampled = time.monotonic_ns()
    begin_cpu = cpu = time.process_time_ns()
    due, log = start, start + 30_000_000_000

    def stopped(error=None):
        # Preserve the last fully observed interval, excluding the failing batch.
        return record_failure(root, run, counts, phase, generation or run.archive.generation, pending=pending,
                              error=error, batches=batches, wall_ns=end-start, batch_ns=time.monotonic_ns()-batch,
                              save_ns=save_ns, **delta(last, initial))

    while pending is None or not pending.done():
        if end >= due:
            base.check_space(root, 0, reserve)
            sample(gauges)
            if batches:
                latest, sampled = resources(), time.monotonic_ns()
            due = end + 1_000_000_000
        if end >= log:
            print(f"Training {batches} batches, {last['optimizer_steps']-initial['optimizer_steps']} updates "
                  f"in {(end-start)/1e9:.0f}s, verifying={pending is not None}", flush=True)
            log = end + 30_000_000_000
        batch = time.monotonic_ns()
        try:
            run.batch()
        except Exception as error:
            stopped(error)
            raise
        finished, spent = time.monotonic_ns(), time.process_time_ns()
        if run.execution_full or health(run) != failures:
            failure = stopped()
            triggers = [k for k in ("source_errors", "worker_loss", "handler_error", "transport_timeout")
                        if k in failure["changes"]]
            if failure["execution_full"]:
                triggers.append("execution_full")
            raise ValueError(f"checkpoint trial training health check failed ({', '.join(triggers) or 'worker failure'})")
        # Run.batch can itself settle at entry. Never assign the crossing
        # batch or its settlement stall to concurrent training.
        if pending is not None and pending.done():
            break
        last = activity(run)
        end, cpu = finished, spent
        longest = max(longest, end-batch)
        batches += 1
        if (pending is None and end-start >= seconds*1e9 and last["optimizer_steps"] > initial["optimizer_steps"]
                and any(last[k] > initial[k] for k in STAGES)):
            latest, sampled = resources(), time.monotonic_ns()
            break
    result = dict(delta(last, initial), wall_ns=end-start, process_cpu_ns=cpu-begin_cpu,
                  batches=batches, max_batch_ns=longest)
    if batches:
        result.update(gauges)
        if getattr(run, "worker_scaler", None) is not None:
            result.update(workload(run))
    if sampled > start:
        result.update(counter_span_ns=sampled-start)
        result.update({k: v for k, v in delta(latest, baseline).items() if v >= 0})
    return result


ASYNC_COUNTERS = {"checkpoint_" + phase for phase in (
    "background_ns", "background_cpu_ns", "wait_ns", "settle_ns", "verification_lag_ns", "queued_bytes")}
SETTLEMENT = {f"settle_{stage}_ns" for stage in ("recheck", "training", "export", "commit", "retire")}
ASYNC_COUNTERS.update(SETTLEMENT)
ASYNC_COUNTERS.update("background_"+phase+"_ns" for phase in base.SAVE_PHASES)


def previous(points, generation):
    path, = [p for p in points._records(strict=True) if p.name.startswith(f"{generation:016d}-")]
    return points._marker(path)


def periodic(run, root, space, seconds, total):
    points = run.archive.points
    parent = points.head
    index = parent["generation"]
    reserve, image = space["reserve_bytes"], space["image_bytes"]
    remaining = space["after_copy"]-image if index == 1 else (2+3*(total+3-index))*image
    base.check_space(root, remaining, reserve, space["save_inodes"] if index == 1 else 256)
    print(f"Training before periodic save {index}/{total}", flush=True)
    before = train(run, root, reserve, seconds=seconds)
    counters = run.timing.counters.copy()
    # Advance just the due time. The live clock, cadence implementation
    # and storage path are the trainer's own.
    run.last_save = run.clock()-3601
    start, cpu = time.monotonic_ns(), time.process_time_ns()
    if not run.maybe_save() or points.pending is None or points.head != parent:
        raise ValueError("periodic checkpoint did not enter pending verification")
    obs = dict(save_ns=time.monotonic_ns()-start, save_cpu_ns=time.process_time_ns()-cpu)
    pending = points.pending
    probe = time.monotonic_ns()
    captured = base.learner_snapshot(run)
    obs["learner_probe_ns"] = time.monotonic_ns()-probe
    completed = base.completions(run)
    print(f"Captured generation {index+1} in {obs['save_ns']/1e9:.1f}s. Training during verification.", flush=True)
    during = train(run, root, reserve, pending=pending.future, phase="verification", generation=index+1,
                   save_ns=obs["save_ns"])
    counts = failure_counts(run)
    try:
        run.settle_checkpoint()
    except Exception as error:
        record_failure(root, run, counts, "settlement", index+1, pending=pending.future, error=error,
                       save_ns=obs["save_ns"], batches=during["batches"], wall_ns=during["wall_ns"],
                       optimizer_steps=during["optimizer_steps"])
        raise
    item = run.timing.publications[-1]
    if (item["outcome"] != "complete" or item["generation"] != index+1 or item["trigger"] != "periodic"
            or points.pending is not None or points.head != pending.record
            or points.head["parent"] != [index, parent["work"]]):
        raise ValueError("unexpected periodic checkpoint or parent")
    obs.update(settle_ns=item["settle_ns"], total_ns=item["settled_ns"]-start)
    obs.update(base.save_observations(run.timing, counters, index+1))
    obs.update({k: run.timing.counters[k]-counters.get(k, 0) for k in ASYNC_COUNTERS if k in run.timing.counters})
    point = base.snapshot(run, captured=captured)
    retired = False
    if index > 1:
        prior = previous(points, index-1)
        retired = not points.work_path(prior).exists() and not points.learner_path(prior).exists()
    print(f"Committed generation {index+1}, slot {point['slot']}, settlement {item['settle_ns']/1e9:.2f}s, "
          f"verification {obs['checkpoint_background_ns']/1e9:.1f}s, "
          f"{during['optimizer_steps']} concurrent updates, retired older pair {retired}", flush=True)
    return dict(checkpoint=point, observations=obs, before=before, during=during, retired=retired), completed


# Sample the two complete private images after the timed exit save. Keep
# a common set of offsets across candidate widths, including tails and growth.
WIDTHS = (4, 8, 16, 32, 64)
BLOCK = 64 << 10
MAX_SAMPLE = 4096


def sample_ranges(previous, latest, generation):
    start = time.monotonic_ns()
    if previous.samefile(latest):
        raise ValueError("dependent work images")
    with previous.open("rb") as source, latest.open("rb") as target:
        a, b = os.fstat(source.fileno()), os.fstat(target.fileno())
        total = (b.st_size+BLOCK-1)//BLOCK
        count = min(MAX_SAMPLE, total)
        sample = dict(generation=generation, source_bytes=a.st_size, target_bytes=b.st_size, frames=count)
        for width in WIDTHS:
            size = width << 10
            sample[f"index_{width}"] = ((b.st_size+size-1)//size)*76
            sample[f"changed_{width}"] = sample[f"compressed_{width}"] = 0
        rng = random.Random(0)
        for i in range(count):
            offset = BLOCK*rng.randrange(i*total//count, (i+1)*total//count)
            source.seek(offset)
            target.seek(offset)
            old, new = source.read(BLOCK), target.read(BLOCK)
            if old == new:
                continue
            for width in WIDTHS:
                size = width << 10
                for j in range(0, len(new), size):
                    chunk = new[j:j+size]
                    if chunk != old[j:j+size]:
                        sample[f"changed_{width}"] += len(chunk)
                        sample[f"compressed_{width}"] += len(zlib.compress(chunk, 1))
    return dict(sample, elapsed_ns=time.monotonic_ns()-start)


def check_ranges(sample, generation):
    numeric(sample, {"generation", "frames", "source_bytes", "target_bytes", "elapsed_ns",
                     *(f"{field}_{w}" for field in ("index", "changed", "compressed") for w in WIDTHS)})
    size = sample["target_bytes"]
    if (sample["generation"] != generation or not size or not sample["source_bytes"] or not sample["elapsed_ns"]
            or sample["frames"] != min(MAX_SAMPLE, (size+BLOCK-1)//BLOCK)):
        raise ValueError("invalid work image sample")
    last = 0
    for width in WIDTHS:
        frame = width << 10
        changed = sample[f"changed_{width}"]
        compressed = sample[f"compressed_{width}"]
        if (sample[f"index_{width}"] != 76*((size+frame-1)//frame)
                or not last <= changed <= min(size, sample["frames"]*BLOCK)
                or bool(compressed) != bool(changed) or compressed > changed + 1024*((changed+frame-1)//frame)):
            raise ValueError("inconsistent work image measurements")
        last = changed


def exit_observations(timing, start, parent, late):
    """Include both synchronous writes if quiescing produced a late receipt."""
    rows = [v for v in timing.publications if v["trigger"] == "exit"]
    if (len(rows) != 1+late or any(row["outcome"] != "complete" or row["generation"] != parent+i
                                  or row["end_ns"] <= row["start_ns"] for i, row in enumerate(rows, 1))):
        raise ValueError("missing shutdown publication")
    out = dict(exit_saves=len(rows), exit_capture_ns=sum(v["end_ns"]-v["start_ns"] for v in rows))
    for key in base.SAVE_COUNTERS:
        if key in timing.counters:
            out[key] = timing.counters[key]-start.get(key, 0)
    for key in base.SAVE_PHASES:
        if any(key in v["phases"] for v in rows):
            out[key+"_ns"] = sum(v["phases"].get(key, (0,))[0] for v in rows)
    return out


def shutdown(run, root, space, seconds, counts, *, production):
    points = run.archive.points
    parent = points.head
    print("Measuring training after verification, then saving on clean stop", flush=True)
    after = train(run, root, space["reserve_bytes"], seconds=seconds, phase="before_shutdown")
    base.check_space(root, 8*space["image_bytes"], space["reserve_bytes"], 256)
    counters = run.timing.counters.copy()
    late = run.finish()
    extra = {}
    if production:
        extra["observations"] = exit_observations(run.timing, counters, parent["generation"], late)
    if late:
        prior = previous(points, parent["generation"]+1)
        if (prior["parent"] != [parent["generation"], parent["work"]]
                or prior["compact_weights_sha256"] != points.head["compact_weights_sha256"]
                or prior["evidence"]["slot"] == parent["evidence"]["slot"]):
            raise ValueError("unexpected checkpoint before late receipt")
        parent = prior
    if points.pending is not None or points.head["parent"] != [parent["generation"], parent["work"]]:
        raise ValueError("incomplete checkpoint at shutdown")
    if production:
        print("Sampling SQLite changes between the two retained generations", flush=True)
        extra["ranges"] = sample_ranges(points.work_path(parent), points.work_path(points.head),
                                         points.head["generation"])
    return dict(checkpoint=base.snapshot(run), after=after, completed=delta(base.completions(run), counts),
                late_receipt=late, publication_ns=round(run.shutdown_timing["publication_seconds"]*1e9),
                drain_ns=round(run.shutdown_timing["drain_seconds"]*1e9), **extra)


def audit_mode(pins):
    if pins["overlap"] not in base.OVERLAP_MODES or bool(pins["review"]) != (pins["overlap"] != "full"):
        raise ValueError("missing audit decision")
    if pins["review"]:
        import oeis_learn
        if reader_digest(Path(oeis_learn.__file__).resolve().parent) != pins["review"]["reader"]:
            raise ValueError("installed reader differs from the reviewed audit")
    return pins["review"]


def reopen(root, catalog):
    pins = json.loads(base.read(root/"inputs.json", 8 << 20))
    base.candidate_build(pins)
    proof = audit_mode(pins)
    handoff = json.loads(base.read(root/"handoff.json"))
    initial, expected = handoff["initial"], handoff["checkpoint"]
    check_initial(initial, proof)
    start = time.monotonic_ns()
    with closing(base.open_run(root, catalog, pins["device"], generation=expected["generation"],
                               production=pins["overlap"] == "production")) as run:
        fresh = dict(restore_ns=time.monotonic_ns()-start, restarted=base.snapshot(run))
        if fresh["restarted"] != expected:
            raise ValueError("different checkpoint after restart")
        print(f"Restored generation {expected['generation']} in {fresh['restore_ns']/1e9:.1f}s", flush=True)
        started = time.monotonic_ns()
        if proof:
            print("Rechecking imported evidence against the reviewed audit", flush=True)
            check_prefix(run.archive.points.evidence, initial)
            fresh["prefix_ns"] = time.monotonic_ns()-started
        else:
            print("Performing the requested exhaustive audit", flush=True)
            run.archive.points.evidence.verify()
            fresh["audit_ns"] = time.monotonic_ns()-started
        space = json.loads(base.read(root/"space.json"))
        fresh["continued"] = train(run, root, space["reserve_bytes"], phase="continuation")
        fresh["learner"] = base.learner_snapshot(run)
    base.write(root/"reopened.json", fresh)


def exercise(root, catalog, pins):
    proof = audit_mode(pins)
    space = json.loads(base.read(root/"space.json"))
    reserve = space["reserve_bytes"]
    base.check_space(root, space["after_copy"], reserve, space["save_inodes"])
    production = pins["overlap"] == "production"
    total = base.periodic_saves(pins["overlap"])
    print(f"Restoring a private copy for {total} periodic saves, automatic workers={production}", flush=True)
    start = time.monotonic_ns()
    seconds = 15 if pins["device"] == "hip" else 0
    with closing(base.open_run(root, catalog, pins["device"], generation=1, production=production)) as run:
        obs = dict(first_open_ns=time.monotonic_ns()-start)
        initial = base.snapshot(run)
        check_initial(initial, proof)
        if proof:
            started = time.monotonic_ns()
            check_prefix(run.archive.points.evidence, initial)
            obs["initial_prefix_ns"] = time.monotonic_ns()-started
        saves = []
        counts = base.completions(run)
        failures = health(run)
        baseline = failure_counts(run)
        for index in range(total):
            # Give the ordinary startup scaler its observation windows before
            # the first HIP cut. A still-unsettled pool is reported as such.
            warm = 95 if production and index == 0 and pins["device"] == "hip" else seconds
            row, current = periodic(run, root, space, warm, total)
            row["completed"] = delta(current, counts)
            counts = current
            if health(run) != failures:
                record_failure(root, run, baseline, "after_save", run.archive.generation,
                               save_ns=row["observations"]["save_ns"])
                raise ValueError("unexpected source or worker failure")
            saves.append(row)
        final = shutdown(run, root, space, seconds, counts, production=production)
        if health(run) != failures:
            record_failure(root, run, baseline, "shutdown", run.archive.generation, save_ns=final["publication_ns"])
            raise ValueError("unexpected source or worker failure at shutdown")
        start = time.monotonic_ns()
    final["close_ns"] = time.monotonic_ns()-start
    base.check_space(root, 2*space["image_bytes"], reserve)
    base.write(root/"handoff.json", dict(initial=initial, checkpoint=final["checkpoint"]))
    print("Checking recovery and continuation in a fresh process", flush=True)
    start = time.monotonic_ns()
    subprocess.run([sys.executable, "-u", "-B", str(Path(__file__).resolve()), str(root), str(catalog)], check=True)
    obs["fresh_process_ns"] = time.monotonic_ns()-start
    base.check_space(root, 0, reserve)
    base.write(root/"result.json", dict(initial=initial, saves=saves, shutdown=final, observations=obs))


def numeric(row, required, optional=()):
    if (not isinstance(row, dict) or not set(required) <= row.keys() <= set(required) | set(optional)
            or any(type(v) is not int or not 0 <= v < 2**64 for v in row.values())):
        raise ValueError("invalid overlap measurements")


def window(row, *, quiet=False, production=False):
    busy = ("gpu_busy_percent", "mem_busy_percent")
    required = WORKLOAD if production and isinstance(row, dict) and row.get("batches") else set()
    numeric(row, {*required, *STAGES, "optimizer_steps", "examples", "pages", "solver_timeouts", "wall_ns", "process_cpu_ns",
                  "batches", "max_batch_ns"},
            {"counter_span_ns", "cpu_usec", "read_bytes", "write_bytes", "memory_pressure_usec", "io_pressure_usec",
             "peak_memory_bytes", *(name+suffix for name in busy for suffix in ("_sum", "_samples"))})
    if (not quiet and (not row["optimizer_steps"] or not sum(row[k] for k in STAGES))
            or bool(row["optimizer_steps"]) != bool(row["examples"])
            or row["max_batch_ns"] > row["wall_ns"]
            or not row["batches"] and any(row.values()) or row["batches"] and not row["wall_ns"]):
        raise ValueError("invalid or missing training work")
    if required and (row["fast_workers"] != 2 or min(row["solver_workers"], row["check_workers"]) == 0
                     or sum(row[k] for k in ("fast_workers", "solver_workers", "check_workers")) > row["worker_budget"]
                     or row["sizing_settled"] > 1 or row["proposal_batch_size"] != 64 or row["training_batch_size"] != 32):
        raise ValueError("unexpected production workload")
    for name in busy:
        if ((name+"_samples" in row) != (name+"_sum" in row)
                or row.get(name+"_sum", 0) > 100*row.get(name+"_samples", 0)):
            raise ValueError("invalid utilization samples")


def measurements(obs, events, history_bytes):
    numeric(obs, {"save_ns", "save_cpu_ns", "settle_ns", "total_ns", "learner_probe_ns", "checkpoint_background_ns",
                  "checkpoint_verification_lag_ns", "checkpoint_wait_ns", "checkpoint_queued_bytes",
                  "verified_imported_events", "verified_integrity_ns", "background_verify_ledger_ns",
                  "background_verify_imported_ns", "background_verify_references_ns", "publication_inputs_ns",
                  "new_work_image_bytes", "evidence_written_bytes", "evidence_reused_bytes"},
            base.SAVE_COUNTERS | ASYNC_COUNTERS | {k+"_ns" for k in base.SAVE_PHASES})
    size = obs["evidence_written_bytes"] + obs["evidence_reused_bytes"]
    if (not size or history_bytes not in (None, size) or obs["verified_imported_events"] != events
            or not obs["checkpoint_queued_bytes"] or not obs["new_work_image_bytes"]
            or not 0 < obs["checkpoint_background_ns"] <= obs["checkpoint_verification_lag_ns"] <= obs["total_ns"]
            or not 0 < obs["verified_integrity_ns"] <= obs["background_verify_ledger_ns"]
            or not 0 < obs["settle_ns"] or obs["checkpoint_wait_ns"] > obs["settle_ns"]
            or not 0 < obs["save_ns"] <= obs["total_ns"]-obs["settle_ns"]):
        raise ValueError("inconsistent verification, pause or replica measurements")
    return size


def check_exit(final, events, previous_bytes):
    obs = final["observations"]
    check_ranges(final["ranges"], final["checkpoint"]["generation"])
    numeric(obs, {"verified_imported_events", "new_work_image_bytes", "exit_saves", "exit_capture_ns",
                  "sqlite_backup_ns", "verify_ledger_ns", "verified_integrity_ns"},
            base.SAVE_COUNTERS | {k+"_ns" for k in base.SAVE_PHASES})
    if (obs["exit_saves"] != 1+final["late_receipt"] or not obs["new_work_image_bytes"]
            or obs["verified_imported_events"] != events*obs["exit_saves"]
            or obs["new_work_image_bytes"] != (final["ranges"]["target_bytes"]
                                                + final["late_receipt"]*final["ranges"]["source_bytes"])
            or not final["late_receipt"] and final["ranges"]["source_bytes"] != previous_bytes
            or not 0 < obs["verified_integrity_ns"] <= obs["verify_ledger_ns"]
            or not 0 < obs["sqlite_backup_ns"] <= obs["exit_capture_ns"] <= final["publication_ns"]):
        raise ValueError("inconsistent exit save")


def validate(result, fresh, proof, *, production=False):
    """Reconstruct totals on the host from directly checked cuts and fresh process evidence."""
    if set(result) != {"initial", "saves", "shutdown", "observations"}:
        raise ValueError("invalid overlap record")
    first, saves, final, obs = (result[k] for k in ("initial", "saves", "shutdown", "observations"))
    if production and not proof:
        raise ValueError("production workload requires the reviewed audit")
    count = base.periodic_saves("production" if production else "reviewed")
    check_initial(first, proof)
    audit = dict(kind="reviewed", report_sha256=proof["report_sha256"]) if proof else dict(kind="full")
    numeric(obs, {"first_open_ns", "fresh_process_ns"} | ({"initial_prefix_ns"} if proof else set()))
    field = "prefix_ns" if proof else "audit_ns"
    if set(fresh) != {"restarted", "restore_ns", field, "continued", "learner"}:
        raise ValueError("missing fresh restart evidence")
    numeric({k: fresh[k] for k in (field, "restore_ns")}, (field, "restore_ns"))
    window(fresh["continued"], production=production)
    if (not all(obs.values()) or not fresh[field] or not fresh["restore_ns"]
            or fresh[field]+fresh["restore_ns"]+fresh["continued"]["wall_ns"] > obs["fresh_process_ns"]
            or not isinstance(saves, list) or len(saves) != count):
        raise ValueError("incomplete restart measurements")
    fields = {"checkpoint", "completed", "after", "late_receipt", "drain_ns", "publication_ns", "close_ns"}
    if production:
        fields.update(("observations", "ranges"))
    if (set(final) != fields
            or type(final["late_receipt"]) is not bool):
        raise ValueError("missing shutdown measurements")
    numeric({k: final[k] for k in ("drain_ns", "publication_ns", "close_ns")},
            ("drain_ns", "publication_ns", "close_ns"))
    if not final["publication_ns"]:
        raise ValueError("missing exit save")
    prior, size, during = first, None, {}
    total = dict.fromkeys(STAGES, 0)
    for i, cut in enumerate([*saves, final], 1):
        exit_save = i == count+1
        if not exit_save and (set(cut) != {"checkpoint", "completed", "observations", "before", "during", "retired"}
                              or type(cut["retired"]) is not bool or i == 1 and cut["retired"]):
            raise ValueError("invalid periodic checkpoint")
        point, completed = cut["checkpoint"], cut["completed"]
        progress = base.progress(prior, point, fresh["restarted"] if exit_save else point, completed,
                                 generation=i, late_receipt=exit_save and final["late_receipt"])
        before = cut["after"] if exit_save else cut["before"]
        window(before, production=production)
        for key in (*STAGES, "optimizer_steps", "examples"):
            if before[key]+during.get(key, 0) > (completed[key] if key in STAGES else progress[key]):
                raise ValueError("activities exceed published work")
        for stage in STAGES:
            total[stage] += completed[stage]
        if not exit_save:
            size = measurements(cut["observations"], first["events"], size)
            during = cut["during"]
            window(during, quiet=True, production=production)
            if production:
                obs = cut["observations"]
                if (not SETTLEMENT <= obs.keys() or "checkpoint_settle_ns" not in obs
                        or sum(obs[k] for k in SETTLEMENT) + obs["checkpoint_wait_ns"] != obs["checkpoint_settle_ns"]
                        or obs["checkpoint_settle_ns"] > obs["settle_ns"]):
                    raise ValueError("inconsistent settlement cost")
            if during["wall_ns"] > cut["observations"]["checkpoint_background_ns"]:
                raise ValueError("overlap exceeds background work")
        prior = point
    if production:
        check_exit(final, first["events"], saves[-1]["observations"]["new_work_image_bytes"])
    learner = fresh["learner"]
    if (set(learner) != {"model_version", "weights", "optimizer_steps", "examples"}
            or not re.fullmatch("[0-9a-f]{64}", learner["weights"]) or learner["weights"] == prior["weights"]):
        raise ValueError("missing continued learner proof")
    for key in ("model_version", "optimizer_steps", "examples"):
        increment = fresh["continued"]["optimizer_steps" if key == "model_version" else key]
        if type(learner[key]) is not int or learner[key] != prior[key]+increment:
            raise ValueError("unexpected learner after continuation")
    return dict(result, audit=audit, completed=total, restarted=prior,
                during_steps=sum(cut["during"]["optimizer_steps"] for cut in saves),
                optimizer_steps=prior["optimizer_steps"]-first["optimizer_steps"],
                examples=prior["examples"]-first["examples"], fresh=fresh)


def checked_summary(root, new, proof, *, production=False):
    summary = validate(json.loads(base.read(root/"result.json", 128 << 10)),
                       json.loads(base.read(root/"reopened.json")), proof, production=production)
    space = json.loads(base.read(root/"space.json"))
    base.check_space_report(space, new, summary["initial"])
    return dict(summary, space=space)


if __name__ == "__main__":
    reopen(Path(sys.argv[1]), Path(sys.argv[2]))
