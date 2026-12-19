"""Run one bounded sampler comparison arm on a disposable managed state."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from .sampler_files import checkpoint, file_digest, write_json
from .sampler_validation import IncompleteEvidence, opening_identity


STARTUP_SECONDS = 3600
REPORT_GRACE_SECONDS = 180
REOPEN = """
import json, sys
from contextlib import closing
from pathlib import Path
from oeis_learn.matching import index_metadata
from oeis_learn.run import Run
from oeis_learn.state import saved_status

catalog, state, device, backend, settings, expected = sys.argv[1:]
options, expected = json.loads(settings), json.loads(expected)
variant = expected.pop("variant", "eager")
saved = saved_status(state, immutable=True)
if options['cross_target_matching'] and not index_metadata(Path(state) / 'visible-index.sqlite',
                                                            saved['catalog_revision'], immutable=True):
    raise ValueError('no matching visible index in the ending publication')
with closing(Run(catalog, state, device, writer_backend=backend, writer_variant=variant, **options)) as run:
    actual = dict(generation=run.archive.generation, model_version=run.writer.version,
                  checkpoint_digest=saved['checkpoint_digest'])
    if actual != expected:
        raise ValueError('reopen selected a different publication')
    print(json.dumps(dict(actual, workload={key: getattr(run, key) for key in options},
                          backend=run.writer.backend, variant=run.writer.variant, visible_index=run.index_info)))
"""


def inspect_image(reference, revision):
    fmt = '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
    parts = subprocess.check_output(["podman", "image", "inspect", "--format", fmt, reference], text=True).split()
    if len(parts) != 2 or parts[1] != revision or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", parts[0]):
        raise ValueError(f"image {reference} must be built from checkout {revision}")
    return "sha256:" + parts[0].removeprefix("sha256:")


def image_id(revision, checkout):
    tag = f"oeis-learn:perf-{revision[:12]}"
    probe = subprocess.run(["podman", "image", "exists", tag], check=False)
    if probe.returncode == 1:
        subprocess.run(["podman", "build", "--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", tag, str(checkout)],
                       check=True)
    else:
        probe.check_returncode()
    return inspect_image(tag, revision)


def mount(source, destination, readonly=True):
    return ["--volume", f"{source}:{destination}:{'ro' if readonly else 'rw'}"]


def copy_files(*sources, destination):
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", *sources, destination], check=True)


def snapshot(source, dest):
    generations = sorted(source.glob("generation-*.pt"))
    if not generations:
        raise ValueError("the selected state has no complete generation bundle")
    files = [source / "archive.sqlite", *generations]
    index = source / "visible-index.sqlite"
    copied = index.is_file() and not any(source.glob("visible-index.sqlite-*"))
    if copied:
        files.append(index)
    copy_files(*files, destination=dest)
    return "copied" if copied else "absent"


def copy_history(source, destination):
    if source.is_dir():
        subprocess.run(["cp", "-a", "--reflink=auto", "--sparse=always", "--", source, destination], check=True)
        for transient in destination.rglob("*-shm"):
            if transient.is_file():
                transient.unlink()


class WorkloadExit(RuntimeError):
    def __init__(self, code, logfile):
        super().__init__(f"trainer exited with {code}; see {logfile}")
        self.code = code


@contextmanager
def trainer(command, cidfile, report):
    """Keep the journal and private state until the learner has stopped and saved."""
    logfile = report / "trainer.log"
    with logfile.open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            yield process, logfile
        finally:
            started = time.monotonic()
            shutdown = dict(exit_code=None, stop_requested=False, cleanup_complete=False)
            try:
                if process.poll() is None:
                    deadline = started + 15
                    while not cidfile.is_file() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.1)
                    if process.poll() is None:
                        if not cidfile.is_file():
                            raise IncompleteEvidence("trainer did not report its container ID")
                        cid = cidfile.read_text().strip()
                        stop = subprocess.run(["podman", "kill", "--signal", "INT", cid], check=False, timeout=15,
                                              stdout=subprocess.DEVNULL)
                        shutdown["stop_requested"] = stop.returncode == 0
                code = process.wait(timeout=1800)
                shutdown.update(exit_code=code, stop_to_exit_seconds=time.monotonic() - started)
                if cidfile.is_file():
                    cid = cidfile.read_text().strip()
                    gone = subprocess.run(["podman", "container", "exists", cid], check=False, timeout=15)
                    if gone.returncode != 1:
                        raise IncompleteEvidence(f"trainer cleanup pending: {cidfile}")
                    cidfile.unlink()
                shutdown["cleanup_complete"] = True
                if code:
                    raise WorkloadExit(code, logfile)
            finally:
                write_json(report / "shutdown.json", shutdown)


def progress_record(line):
    text = line.lstrip()
    if text.startswith(b"20"):
        # Also accept timestamped logs retained by earlier workstation trials.
        text = text.split(maxsplit=1)[-1]
    try:
        row = json.loads(text)
    except ValueError:
        return None
    if isinstance(row, dict) and all(key in row for key in ("active_workers", "run_id", "elapsed_seconds")):
        return row


def retain_trainer_progress(report):
    path = report / "trainer.log"
    if not path.is_file():
        return
    last = terminal = None
    with path.open("rb") as stream:
        for line in stream:
            if (row := progress_record(line)) is not None:
                if last is None or row["elapsed_seconds"] >= last["elapsed_seconds"]:
                    last = row
                if "shutdown_timing" in row:
                    terminal = row
    if last is not None:
        write_json(report / "last-live.json", dict(progress=last))
    if terminal is not None:
        write_json(report / "terminal-progress.json", dict(progress=terminal))
    return terminal


def validation_pauses(rows):
    if len(rows) < 2:
        raise IncompleteEvidence("missing progress endpoints for pause accounting")
    pauses = []
    for start, end in zip(rows, rows[1:]):
        seconds = end["elapsed_seconds"] - start["elapsed_seconds"]
        saved = end["save_generation"] - start["save_generation"]
        collected = (end["coordinator_timing"]["full_gc"]["collections"]
                     - start["coordinator_timing"]["full_gc"]["collections"])
        if min(seconds, saved, collected) < 0 or (not seconds and (saved or collected)):
            raise ValueError("cumulative pause counters moved backwards or changed at a duplicate timestamp")
        reasons = [name for name, present in (("publications", saved), ("collections", collected),
                                              ("report_gap", seconds >= 10)) if present]
        if reasons:
            pauses.append(dict(end_elapsed_seconds=end["elapsed_seconds"], seconds=seconds, reasons=reasons))
    return pauses


def mark(report, phase):
    with (report / "phases.jsonl").open("a") as stream:
        print(json.dumps(dict(phase=phase, monotonic_ns=time.monotonic_ns())), file=stream)


def advancing(first, row):
    return (row["decoded_tokens"] > first["decoded_tokens"]
            and row["training_metrics"]["optimizer_steps"] > first["training_metrics"]["optimizer_steps"]
            and row["proposal_sources"]["model"]["submitted"] > first["proposal_sources"]["model"]["submitted"])


def measure(process, logfile, report, opening, revision, workload, mode, warmup, seconds):
    deadline = time.monotonic() + STARTUP_SECONDS
    first = start = None
    with logfile.open("rb") as log, (report / "system-progress.jsonl").open("w", buffering=1) as sample:
        while True:
            position = log.tell()
            line = log.readline()
            if not line.endswith(b"\n"):
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise IncompleteEvidence("trainer stopped or exceeded the time allowance before a required progress report")
                log.seek(position)
                time.sleep(1)
                continue
            row = progress_record(line)
            if row is None or "shutdown_timing" in row:
                continue
            if first is None:
                first = row
                write_json(report / "first-live.json", dict(progress=row))
                expected = {key: opening[key] for key in ("run_id", "catalog_revision", "save_generation")}
                expected.update(workload, source_revision=revision)
                if any(row[key] != value for key, value in expected.items()) or row["model_writer"]["requested"] != mode:
                    raise ValueError("first live progress differs from the selected save, workload or writer")
                mark(report, "first live progress")
                deadline = time.monotonic() + warmup + REPORT_GRACE_SECONDS
            elif start is None and row["elapsed_seconds"] - first["elapsed_seconds"] >= warmup and advancing(first, row):
                start = row
                write_json(report / "system-start.json", dict(progress=row))
                mark(report, "ordinary system measurements start")
                deadline = time.monotonic() + seconds + REPORT_GRACE_SECONDS
            if start is not None:
                print(json.dumps(dict(progress=row)), file=sample)
                if row["discovery_clock"]["active_seconds"] - start["discovery_clock"]["active_seconds"] >= seconds:
                    write_json(report / "system-end.json", dict(progress=row))
                    mark(report, "ordinary system measurements end")
                    return first, row


def run_live(report, source, work_parent, argv, *, manifest, histories, mode, before_launch):
    settings = manifest["settings"]
    workload = settings["workload"]
    work_parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="arm-", dir=work_parent))
    state = work / "state"
    state.mkdir()
    try:
        mark(report, "copy stopped save")
        index_copy = snapshot(source, state)
        index = state / "visible-index.sqlite"
        copied_index = index.stat() if index_copy == "copied" else None
        history = state / "history"
        copy_history(Path(histories["live"]), history)
        if tested := histories["tested"]:
            history.mkdir(exist_ok=True)
            (history / "tested-v2.sqlite-wal").unlink(missing_ok=True)
            copy_files(tested, destination=history / "tested-v2.sqlite")

        started = time.monotonic()
        opening = checkpoint(state)
        before_status = time.monotonic() - started
        before = opening["status"] | dict(checkpoint_digest=opening["digest"])
        write_json(report / "before.json", before)
        if opening_identity(opening) != opening_identity(manifest["publication"]):
            raise ValueError("the copied save differs from the pinned publication")
        variant = manifest["timing_variant"] if mode == "device" else "eager"
        options = ["--writer-variant", variant] if "variants" in manifest else []
        for key, value in workload.items():
            option = "--" + key.replace("_", "-")
            if type(value) is bool:
                if value:
                    options.append(option)
            else:
                options.extend((option, str(value)))
        cidfile = work / "trainer.cid"
        command = [*argv, "--cidfile", str(cidfile), *mount(state, "/state", False), "-e", "OEIS_PHASE_TIMING=1",
                   "-e", "PYTHONFAULTHANDLER=1", manifest["image"], "run", "--catalog", "/catalog", "--state",
                   "/state", "--device", "hip", "--writer-backend", mode, *options]
        before_launch()
        mark(report, "launch learner")
        with trainer(command, cidfile, report) as (process, logfile):
            first, end = measure(process, logfile, report, before, manifest["revision"], workload, mode,
                                 settings["warmup_seconds"], settings["system_seconds"])
            mark(report, "save and stop copied learner")
        terminal = retain_trainer_progress(report)
        started = time.monotonic()
        ending = checkpoint(state)
        after_status = time.monotonic() - started
        saved = opening_identity(ending)
        if terminal is None or any(terminal.get(key) != value for key, value in saved.items()):
            raise ValueError("terminal report does not verify the ending publication")
        after = ending["status"] | dict(checkpoint_digest=ending["digest"], coordinator_timing=terminal["coordinator_timing"])
        write_json(report / "after.json", after)
        mark(report, "verify final checkpoint bytes")
        started = time.monotonic()
        bundle = state / f"generation-{ending['generation']:08d}.pt"
        receipt = dict(file=bundle.name, bytes=bundle.stat().st_size, sha256=file_digest(bundle))
        bundle_verification = time.monotonic() - started
        if receipt["sha256"] != ending["digest"]:
            raise ValueError("ending checkpoint bytes disagree with the published digest")
        write_json(report / "ordinary-outcome.json", dict(complete=True, bundle=receipt, opening_generation=opening["generation"],
                   measured_end_generation=end["save_generation"], ending_generation=ending["generation"],
                   ending_checkpoint=ending["digest"]))
        if workload["cross_target_matching"]:
            recovery = "reused" if copied_index and os.path.samestat(copied_index, index.stat()) else "built"
        else:
            recovery = "unused"
        write_json(report / "visible-index.json", dict(copy=index_copy, recovery=recovery))

        # The managed recovery path acquires a writer lock and may change its
        # archive. Reopen a separate shadow of the verified ending publication.
        shadow = work / "reopen"
        shadow.mkdir()
        snapshot(state, shadow)
        copy_history(state / "history", shadow / "history")
        before_launch()
        mark(report, "reopen ending publication")
        started = time.monotonic()
        expected = dict(generation=ending["generation"], model_version=after["model_version"], checkpoint_digest=ending["digest"])
        if "variants" in manifest:
            expected["variant"] = variant
        reopen_cid = work / "reopen.cid"
        with (report / "reopen.log").open("w") as log:
            data = subprocess.check_output(
                [*argv, "--cidfile", str(reopen_cid), *mount(shadow, "/state", False), "--entrypoint", "python3", manifest["image"],
                 "-c", REOPEN, "/catalog", "/state", "hip", mode, json.dumps(workload), json.dumps(expected)],
                stderr=log, text=True, timeout=STARTUP_SECONDS,
            )
        reopen_cid.unlink(missing_ok=True)  # Podman completed --rm successfully.
        write_json(report / "reopen.json", dict(json.loads(data), elapsed_seconds=time.monotonic() - started))
        write_json(report / "arm-timing.json", dict(before_status_seconds=before_status, after_status_seconds=after_status,
                   recovery_seconds=first["recovery_seconds"], bundle_verification_seconds=bundle_verification))
    finally:
        try:
            retain_trainer_progress(report)
        finally:
            shutdown_path = report / "shutdown.json"
            pending = list(work.glob("*.cid"))
            if pending or (shutdown_path.is_file() and not json.loads(shutdown_path.read_text())["cleanup_complete"]):
                write_json(report / "cleanup-pending.json", dict(cidfiles=[str(path) for path in pending]))
            else:
                shutil.rmtree(work)
