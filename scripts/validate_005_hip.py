#!/usr/bin/env python3
"""Run and resume the Spec 005 HIP comparison on disposable copies."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from assessment.collector import atomic_output, file_digest
from assessment.sampler_validation import MODES, alternating, decision, window_accounting
from assessment.validation_progress import Progress
from scripts.validate_requalification_hip import catalog_identity, checkpoint, stopped_source


REVIEW_FILES = ("manifest.json", "evidence.json", "result.json", "attempts.json")
REVIEW_LIMIT = 30 << 20
PROBE = """
import hashlib, json, sys, torch
from oeis_learn import _native
if _native.build_revision() != sys.argv[1]:
    raise ValueError("installed learner differs from the pinned checkout")
if not torch.version.hip or not torch.cuda.is_available():
    raise ValueError("no HIP device available")
print(json.dumps(dict(torch=str(torch.__version__), rocm=torch.version.hip,
                      gpu=torch.cuda.get_device_name(), arch=torch.cuda.get_device_properties(0).gcnArchName,
                      guest_sha256=hashlib.sha256(_native.guest_bytes()).hexdigest(),
                      vocabulary=_native.vocabulary())))
"""


class ValidationBudget(RuntimeError):
    pass


def output_bytes(output):
    return sum(path.stat().st_blocks * 512 for path in output.rglob("*")
               if not path.is_symlink() and path.is_file())


class ValidationProgress(Progress):
    steps = ("capture", "image", "checks", "compiler", "trace", "fixed", "pair1", "pair2", "pair3", "recheck", "review")

    def __init__(self, output, wall, limit):
        super().__init__(output, wall, {})
        self.output, self.limit = output, limit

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


def write(path, data):
    with atomic_output(path) as stream:
        stream.write(json.dumps(data, sort_keys=True, indent=2, allow_nan=False).encode() + b"\n")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


class Receipts:
    """Reuse a whole verified stage, never a partial pair."""

    def __init__(self, output, identity):
        self.output = Path(output)
        self.identity = fingerprint(identity)
        self.output.mkdir(parents=True, exist_ok=True)
        self.stages = {}

    def attempts(self):
        records = []
        for path in sorted((self.output / "attempts").glob("*/attempt.json")):
            records.append(read(path))
        return sorted(records, key=lambda row: row["started_ns"])

    def run(self, name, inputs, action):
        key = fingerprint([self.identity, inputs])
        path = self.output / f"{name}.receipt.json"
        if path.is_file():
            try:
                receipt = read(path)
                previous = self.output / "attempts" / receipt["attempt"] / "payload.json"
                if (receipt["key"] == key and
                        receipt["sha256"] == file_digest(previous) and
                        read(previous) == receipt["payload"] and
                        not receipt["payload"].get("incomplete")):
                    self.stages[name] = receipt["payload"]
                    return receipt["payload"]
            except (OSError, TypeError, ValueError, KeyError):
                pass
        attempts = self.output / "attempts"
        attempts.mkdir(exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=attempts))
        journal = directory / "attempt.json"
        record = dict(stage=name, attempt=directory.name, key=key, status="started", started_ns=time.time_ns())
        write(journal, record)
        try:
            payload = action(directory)
        except BaseException as error:
            record.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "incomplete",
                          reason=str(error) or type(error).__name__)
            raise
        else:
            write(directory / "payload.json", payload)
            write(path, dict(key=key, sha256=file_digest(directory / "payload.json"),
                             attempt=directory.name, payload=payload))
            record["status"] = ("failed" if payload.get("failure") else
                                "incomplete" if payload.get("incomplete") else "complete")
            self.stages[name] = payload
            return payload
        finally:
            record["finished_ns"] = time.time_ns()
            write(journal, record)


def run_stages(receipts, driver):
    checks = receipts.run("checks", "fixed checks", lambda work: driver.fixed("checks", work))
    if any(checks.get(key) is not True for key in ("grammar", "draws", "resume", "faults")):
        return
    compiler = receipts.run("compiler", fingerprint(checks), lambda work: driver.fixed("compiler", work))
    def comparable(stage, work):
        result = driver.fixed(stage, work)
        if not result.get("failure") and result.get("identity") != checks.get("identity"):
            result["failure"] = f"{stage} inputs differ from fixed replay"
        return result

    trace = receipts.run("trace", fingerprint([checks, compiler]), lambda work: comparable("trace", work))
    if trace.get("failure") or trace.get("incomplete"):
        return
    fixed = receipts.run("fixed", fingerprint([checks, trace]), lambda work: comparable("fixed", work))
    if fixed.get("failure") or decision(receipts.stages)["criteria"]["SC-004"]["status"] != "passed":
        return
    for index in range(1, 4):
        pair = receipts.run(f"pair{index}", [fingerprint(fixed), index], lambda work: driver.pair(index, work))
        if pair.get("cleanup_pending"):
            break


def capture_report(output, manifest, stages, attempts, problem=None):
    evidence = dict(stages=stages, manifest_sha256=fingerprint(manifest))
    result = decision(stages)
    result["attempts"] = len(attempts)
    if problem:
        result.update(problem=problem, decision="keep-reference")
    statuses = [row["status"] for row in result["criteria"].values()]
    result["measurement_status"] = ("failed" if "failed" in statuses else "incomplete"
                                    if problem or "incomplete" in statuses or stages.get("input_recheck") is not True
                                    else "complete")
    write(output / "evidence.json", evidence)
    write(output / "result.json", result)
    write(output / "attempts.json", attempts)
    with atomic_output(output / "review.zip") as stream:
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in REVIEW_FILES:
                path = output / name
                if path.is_file():
                    archive.write(path, name)
                elif name == "manifest.json":
                    archive.writestr(name, json.dumps(manifest))
        if stream.tell() > REVIEW_LIMIT:
            raise ValueError("the compact review exceeds 30 MiB")
    return result


def review(path):
    if path.is_dir():
        docs = {name: read(path / name) for name in REVIEW_FILES}
    else:
        with zipfile.ZipFile(path) as archive:
            docs = {name: json.loads(archive.read(name)) for name in REVIEW_FILES}
    evidence = docs["evidence.json"]
    original = docs["result.json"]
    if evidence["manifest_sha256"] != fingerprint(docs["manifest.json"]):
        raise ValueError("review manifest differs from its receipt")
    outcome = decision(evidence["stages"])
    if original.get("problem"):
        outcome["decision"] = "keep-reference"
    if original["decision"] != outcome["decision"] or original["criteria"] != outcome["criteria"]:
        raise ValueError("review verdict differs from the evidence")
    return original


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
    names = ("archive.sqlite", "archive.sqlite-wal", "visible-index.sqlite")
    for file in sorted({*path.glob("generation-*.pt"), *path.glob("model-*.pt"), *(path / name for name in names)}):
        if file.is_file():
            if file.is_symlink():
                raise ValueError(f"unexpected link in stopped state: {file.name}")
            files[file.name] = file_digest(file)
    if "archive.sqlite" not in files:
        raise ValueError("expected a stopped discovery archive")
    return files


def installed_build(profile, revision, checkout, previous):
    if previous:
        return profile["inspect_image"](previous["image"], revision)
    os.environ.pop("OEIS_HIP_IMAGE", None)
    return profile["image_id"](revision, checkout)


def endpoint(row):
    keys = (*window_accounting()["SETTINGS"], "save_generation", "checkpoint_digest", "elapsed_seconds", "discovery_clock",
            "proposal_sources", "training_metrics", "discovery_events", "decoded_tokens", "decoder_steps",
            "worker_failures", "worker_failure_causes", "model_writer", "coordinator_timing")
    data = {key: row[key] for key in keys if key in row}
    if "coordinator_timing" in data:
        data["coordinator_timing"] = {key: data["coordinator_timing"][key]
                                      for key in ("phase_ns", "session_start_ns")
                                      if key in data["coordinator_timing"]}
    return data


class Workstation:
    def __init__(self, args, profile, checkout, manifest, pin, progress, started):
        self.args, self.profile, self.checkout = args, profile, checkout
        self.manifest, self.pin, self.progress, self.started = manifest, pin, progress, started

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
        remaining = self.budget()
        self.progress.note(stage, f"running {stage} on the pinned HIP image")
        cidfile = directory / "container.cid"
        argv = podman(self.args.render, self.manifest["image"], self.checkout, self.pin, self.args.catalog)
        argv += ["--cidfile", str(cidfile), *self.profile["mount"](directory, "/output", False),
                 "--entrypoint", "python3", self.manifest["image"], "-m", "assessment.replay_sampler",
                 stage, "--catalog", "/catalog", "--state", "/source", "--output", "/output"]
        try:
            with (directory / "log.txt").open("wb") as log:
                process = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT,
                                         timeout=min(remaining, 1800), check=False)
        except subprocess.TimeoutExpired:
            return dict(incomplete=f"{stage} exceeded its diagnostic time allowance")
        finally:
            # Only this invocation's diagnostic container may need cleanup.
            if cidfile.is_file():
                removed = subprocess.run(["podman", "rm", "--force", "--ignore", cidfile.read_text().strip()],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)
                if removed.returncode != 0:
                    raise RuntimeError(f"diagnostic container cleanup pending: {cidfile}")
                cidfile.unlink()
        self.budget()
        path = directory / "result.json"
        if path.exists():
            result = read(path)
            if process.returncode and "failure" not in result:
                result["failure"] = f"{stage} exited {process.returncode}"
            return result
        return dict(incomplete=f"{stage} returned no receipt (exit {process.returncode})")

    def pair(self, index, directory):
        order = alternating(index)
        pair = dict(order=order)
        for mode in order:
            self.budget()
            self.progress.note(f"pair{index}", f"{mode} on a new same-save copy",
                               eta_s=self.args.warmup_seconds + self.args.system_seconds)
            report = directory / mode
            report.mkdir()
            options = argparse.Namespace(**(self.profile["DURATIONS"] | dict(
                mode="system", cold_index=False, learner_checkout=str(self.checkout),
                writer_backend=mode, warmup_seconds=self.args.warmup_seconds, system_seconds=self.args.system_seconds,
            )))
            publication = self.manifest["publication"]
            before = dict(publication["status"], checkpoint_digest=publication["digest"])
            try:
                self.profile["run_live"](options, report, self.pin, self.args.catalog, directory / "private",
                                         (), expected_save=before)
            except ValidationBudget:
                raise
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                measured = isinstance(error, self.profile["WorkloadExit"]) or (report / "system-end.json").is_file()
                pair["failure" if measured else "incomplete"] = f"{mode}: {error}"
                pair["failed_mode"] = mode
                pair["cleanup_pending"] = (report / "cleanup-pending.json").is_file()
                for name in ("before", "first-live", "system-start", "system-end", "after", "ordinary-outcome", "reopen"):
                    if (report / f"{name}.json").exists():
                        raw = read(report / f"{name}.json")
                        data = raw if name in ("ordinary-outcome", "reopen") else endpoint(raw.get("progress", raw))
                        pair.setdefault("available_endpoints", {})[name] = data
                break
            self.budget()
            after = read(report / "after.json")
            opening = read(report / "before.json")
            begin, end = (read(report / f"system-{side}.json")["progress"] for side in ("start", "end"))
            sealed = read(report / "ordinary-outcome.json")["bundle"]
            reopened = read(report / "reopen.json")
            if (reopened["generation"], reopened["checkpoint_digest"]) != (after["save_generation"], sealed["sha256"]):
                pair["failure"] = f"{mode} reopened a different publication"
                break
            if any(row["model_writer"]["requested"] != mode for row in (begin, end)):
                pair["failure"] = f"{mode} did not run with the pinned writer setting"
                break
            if end["model_writer"]["batches"].get(mode, 0) <= begin["model_writer"]["batches"].get(mode, 0):
                pair["failure"] = f"{mode} did not sample a batch in the measurement window"
                break
            pair[mode] = dict(start=endpoint(begin), end=endpoint(end), opening=endpoint(opening),
                              after=endpoint(after), bundle=sealed, clean=True, reopened=True,
                              reopen_receipt=reopened,
                              lifecycle=[json.loads(line) for line in (report / "phases.jsonl").read_text().splitlines()])
        return pair


def podman(render, image, checkout, pin, catalog):
    return ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
            "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(render),
            "--volume", f"{catalog}:/catalog:ro", "--volume", f"{pin}:/source:ro",
            "--volume", f"{checkout}/assessment:/trial/assessment:ro",
            "--workdir", "/trial", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "OMP_NUM_THREADS=1",
            "-e", f"OEIS_IMAGE_DIGEST={image}"]


def command(args, progress, started, stages):
    previous = read(args.output / "manifest.json") if (args.output / "manifest.json").exists() else None
    controller = checked_out_revision(REPO)
    revision = previous["revision"] if previous else controller
    controller_code = {name: file_digest(REPO / name) for name in (
        "scripts/validate_005_hip.py", "assessment/sampler_validation.py", "src/oeis_learn/discovery_windows.py",
    )}
    if previous and previous["controller"]["files"] != controller_code:
        raise ValueError("resume from the original validation controller or open a new output")
    pin = args.output / "pin"
    progress.note("capture", "verifying stopped state and catalog")
    with stopped_source(args.source):
        source = state_seal(args.source)
        catalog = catalog_identity(args.catalog, progress)
        publication = checkpoint(args.source, verify_bytes=False, immutable=True)
        name = f"generation-{publication['generation']:08d}.pt"
        if source.get(name) != publication["digest"]:
            raise ValueError("stopped checkpoint bytes differ from the head publication")
        settings = dict(source=str(args.source), catalog=str(args.catalog), source_files=source, catalog_files=catalog,
                        publication=publication, warmup_seconds=args.warmup_seconds,
                        system_seconds=args.system_seconds, render=str(args.render))
        if previous and settings != previous["settings"]:
            raise ValueError("source, catalog or measurement settings changed; use a new output for a new comparison")
        if not args.render.exists() or not Path("/dev/kfd").exists():
            raise ValueError("HIP device is unavailable; no workstation measurements started")
        checkout = pinned_checkout(args.output, revision)
        profile = runpy.run_path(str(checkout / "scripts/profile-hip.py"))
        progress.note("image", "checking the revision-pinned HIP image")
        image = installed_build(profile, revision, checkout, previous)
        if not pin.exists():
            with tempfile.TemporaryDirectory(dir=args.output, prefix="seal-") as temporary:
                pending = Path(temporary) / "pin"
                pending.mkdir()
                profile["snapshot"](args.source, pending)
                model = args.source / f"model-{publication['generation']:08d}.pt"
                if model.is_file():
                    shutil.copyfile(model, pending / model.name)
                (pending / "writer.lock").touch()
                pending.rename(pin)
        pinned_files = state_seal(pin)
        if (pinned_files.get(name) != publication["digest"]
                or pinned_files.get("archive.sqlite") != source["archive.sqlite"]
                or any(source.get(key) != value for key, value in pinned_files.items())
                or (previous and pinned_files != previous["pinned_files"])):
            raise ValueError("the private publication pin does not match the sealed source")
        probe = subprocess.check_output(
            [*podman(args.render, image, checkout, pin, args.catalog), "--entrypoint", "python3",
             image, "-c", PROBE, revision], text=True, timeout=120,
        )
        module_version = Path("/sys/module/amdgpu/version")
        driver = dict(kernel=platform.release(),
                      amdgpu=module_version.read_text().strip() if module_version.is_file() else None)
        manifest = dict(format=1, revision=revision, image=image, device=json.loads(probe), driver=driver, settings=settings,
                        controller=dict(revision=previous["controller"]["revision"] if previous else controller,
                                        files=controller_code),
                        publication=publication, pinned_files=pinned_files, fixed_pairs=5, discovery_pairs=3,
                        timing_variant="eager")
        if previous and previous != manifest:
            raise ValueError("workstation build or device identity changed")
        write(args.output / "manifest.json", manifest)
        os.environ["OEIS_HIP_IMAGE"] = image
        os.environ["OEIS_RENDER_NODE"] = str(args.render)
        os.environ.setdefault("OEIS_HISTORY_DIR", str(args.source) + ".history")
        historical = Path.home() / "oeis-clean-105/history"
        if historical.is_dir():
            os.environ.setdefault("OEIS_CONVERSION_HISTORY", str(historical))
        receipts = Receipts(args.output, manifest)
        receipts.stages = stages
        try:
            run_stages(receipts, Workstation(args, profile, checkout, manifest, pin, progress, started))
        finally:
            progress.note("recheck", "checking that all source and catalog inputs still match")
            stages["input_recheck"] = (source == state_seal(args.source) and
                                        catalog == catalog_identity(args.catalog, progress))
            if not stages["input_recheck"]:
                raise ValueError("source or catalog bytes changed during validation")
        return manifest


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
    parser.add_argument("--review", type=Path, help="recompute the verdict from a local result directory or review.zip")
    args = parser.parse_args(argv)
    if args.review:
        print(json.dumps(review(args.review), indent=2))
        return 0
    if min(args.warmup_seconds, args.system_seconds, args.max_seconds, args.max_extra_bytes) <= 0:
        parser.error("validation time and scratch limits must be positive")
    args.source, args.catalog, args.output, args.render = (
        path.resolve() for path in (args.source, args.catalog, args.output, args.render)
    )
    if any(args.output.is_relative_to(path) or path.is_relative_to(args.output) for path in (args.source, args.catalog)):
        parser.error("use a private output directory separate from the source and catalog")
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(LC_ALL="C", TZ="UTC", S_TIME_FORMAT="ISO")
    time.tzset()
    began = time.monotonic()
    stages, problem = {}, None
    with (args.output / "handoff.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        progress = ValidationProgress(args.output, args.max_seconds, args.max_extra_bytes)
        try:
            with limits(args.max_seconds), progress, device_lock(args.render):
                command(args, progress, began, stages)
        except (KeyboardInterrupt, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            problem = str(error) or "interrupted"
            progress.note("review", problem, status="incomplete")
        manifest_path = args.output / "manifest.json"
        manifest = read(manifest_path) if manifest_path.exists() else {"format": 1, "initialization": "incomplete"}
        result = capture_report(args.output, manifest, stages, Receipts(args.output, manifest).attempts(), problem)
        progress.note("review", f"{result['decision']}, evidence in {args.output / 'review.zip'}",
                      status=result["measurement_status"])
    return 130 if problem == "interrupted" else int(result["measurement_status"] == "incomplete")


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    main_result = main()
    sys.exit(main_result)
