#!/usr/bin/env python3
"""Run the five fixed G95 replays sequentially on the stopped workstation."""

import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import signal
import statistics
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from assessment.focused_inputs import find_core, unpack_core

profile = SimpleNamespace(**runpy.run_path(str(REPO / "scripts/profile-hip.py")))
REFERENCE = "de3db8b725750196b2b12a0dd442d2c275873b8e"
CANDIDATE = "7e0471ea1a7c1f0aaec65b6743c700723d5f9f3f"
TARGETS_ONLY = "f5ce0c59eedec60e7fcb30e368b2b9533a97e4a6"
FOLLOWUP_ORDERS = {"matching": ("A", "T", "T", "A"), "training": ("A", "T", "B", "B", "T", "A")}
FIXTURES = ("workers", "matching", "archive", "training", "decoder")
UNITS = dict(workers="coordinator CPU ns/job", matching="checker CPU ns/probe",
             archive="activation ns/row", training="ns/update", decoder="ns/token")
ORDER = ("A", "B", "B", "A")


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identify(data):
    return {str(p.relative_to(data)): sha(p) for p in sorted(data.rglob("*")) if p.is_file()}


def compare(rows):
    a, b, c, d = (r["primary"] for r in rows)
    if any(not math.isfinite(v) or v <= 0 for v in (a, b, c, d)):
        raise ValueError("invalid primary measurement")
    if len({r["count"] for r in rows}) != 1:
        raise ValueError("different amounts of timed work")
    for key in ("jobs", "probes", "rows", "batch_size", "ordinary_tokens", "partial_tokens", "tail_tokens",
                "ordinary_steps", "partial_steps", "tail_steps"):
        if len({row["metrics"].get(key) for row in rows}) != 1:
            raise ValueError(f"timed work differs for {key}")
    spread = abs(a - d) / statistics.mean((a, d))
    gains = [1 - b / a, 1 - c / d]
    guards = {"peak_rss_kib": [r["peak_rss_kib"] for r in rows]}
    for key in ("sparse_p99_refill_ms", "backlogged_p99_refill_ms", "ordinary_ns", "tail_ns", "partial_ns",
                "save_ns", "peak_rss_growth_kib", "rss_retained_growth_kib",
                "device_peak_allocated_bytes", "device_peak_reserved_bytes"):
        if all(key in row["metrics"] for row in rows):
            guards[key] = [row["metrics"][key] for row in rows]
    regressions = [key for key, (w, x, y, z) in guards.items() if min(x, y) > max(w, z)]
    if all("jobs_per_second" in row["metrics"] for row in rows):
        a_rate, b_rate, c_rate, d_rate = (row["metrics"]["jobs_per_second"] for row in rows)
        if max(b_rate, c_rate) < min(a_rate, d_rate):
            regressions.append("jobs_per_second")
    verdict = "review_guardrails" if min(gains) > spread else "no_repeatable_gain"
    if regressions:
        verdict = "isolate_regression"
    return dict(outcome=verdict, regressions=regressions, paired_reductions=gains, reference_spread=spread,
                peak_rss_kib=[r["peak_rss_kib"] for r in rows],
                metrics=[r["metrics"] for r in rows])


def measure_fixture(name, receipts, execute, seconds, order=ORDER, expected=None):
    # Only the controller promotes a successful child result to a resumable receipt.
    def result(label, arm, action, *args):
        path = receipts / f"{name}-{label}.json"
        cached = path.exists()
        pending = receipts / "child.json"
        if not cached:
            pending.unlink(missing_ok=True)
            execute(arm, action, name, "--output", "/receipts/child.json", *args)
        row = read(path if cached else pending)
        if not isinstance(row, dict):
            raise ValueError(f"{path.name} contains an invalid {action} result")
        if action == "verify":
            if not isinstance(row.get("correctness"), str) or not row["correctness"]:
                raise ValueError(f"{path.name} has no fixed-output digest")
        elif (type(row.get("count")) is not int or row["count"] < 1
              or ("--count" in args and row["count"] != int(args[args.index("--count") + 1]))
              or not isinstance(row.get("primary"), (float, int)) or not math.isfinite(row["primary"])
              or row["primary"] <= 0 or not isinstance(row.get("metrics"), dict)
              or type(row.get("peak_rss_kib")) is not int or row["peak_rss_kib"] <= 0):
            raise ValueError(f"{path.name} contains invalid measurements or a different work count")
        if not cached:
            pending.replace(path)
        return row

    arms = list(dict.fromkeys(order))
    checks = [result("verify-" + arm, arm, "verify")["correctness"] for arm in arms]
    if len(set(checks)) != 1 or (expected is not None and checks[0] != expected):
        raise ValueError(f"{name} fixed outputs differ; see verification receipts")
    blocks = []
    for i, arm in enumerate(order, 1):
        options = ("--seconds", str(seconds)) if not blocks else ("--count", str(blocks[0]["count"]))
        blocks.append(result(f"{i}-{arm}", arm, "time", *options))
    if order == ORDER:
        return dict(unit=UNITS[name], **compare(blocks))
    # Each arm occurs twice in mirror order. Pair the two outer/inner observations.
    pairs = {}
    for i, base in enumerate(arms):
        for candidate in arms[i + 1:]:
            pairs[f"{candidate}_vs_{base}"] = compare([r for arm, r in zip(order, blocks, strict=True)
                                                       if arm in (base, candidate)])
    return dict(unit=UNITS[name], order=order, outcome="review_comparisons", comparisons=pairs)


def images_for(revisions, temp, stack):
    images = {}
    for arm, revision in revisions.items():
        git = ["git", "-C", REPO]
        if subprocess.run([*git, "cat-file", "-e", revision + "^{commit}"], stderr=subprocess.DEVNULL).returncode:
            profile.run(*git, "fetch", "--no-tags", "origin", revision)
        checkout = temp / arm
        profile.run(*git, "worktree", "add", "--quiet", "--detach", checkout, revision)
        stack.callback(profile.run, *git, "worktree", "remove", checkout)
        images[arm] = profile.image_id(revision, checkout)
    return images


def trial(args, out, stack):
    previous = getattr(args, "followup", None)
    data = (previous or out) / "inputs"
    receipts = out / "receipts"
    receipts.mkdir(exist_ok=True)
    revisions = dict(A=REFERENCE, B=args.candidate)
    os.environ.pop("OEIS_HIP_IMAGE", None)
    temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out)))
    gpu = None
    if args.device == "hip":
        node = Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve(strict=True)
        if not Path("/dev/kfd").exists():
            raise ValueError("HIP trials require /dev/kfd")
        gpu = str((Path("/sys/class/drm") / node.name / "device").resolve(strict=True))
    if previous:
        original = read(previous / "manifest.json")
        if (original["revisions"] != revisions or original["device"] != args.device or original["gpu"] != gpu
                or original["state"] != str(args.state) or original["catalog"] != str(args.catalog)):
            raise ValueError("follow-up requires the original Trial 1 revisions, device, state and catalog")
        digests = read(previous / "input-digests.json")
        if not data.is_dir() or identify(data) != digests:
            raise ValueError("original frozen fixture files are missing or changed")
        revisions["T"] = TARGETS_ONLY
    elif not data.exists():
        core = unpack_core(args.core, temp / "core")
    images = images_for(revisions, temp, stack)
    harness = temp / "assessment"
    harness.mkdir()
    for module in (REPO / "assessment").glob("*.py"):
        (harness / module.name).write_bytes(module.read_bytes())
    config = dict(revisions=revisions, images=images, device=args.device, gpu=gpu,
                  state=str(args.state), core=str(args.core), catalog=str(args.catalog),
                  harness={p.name: sha(p) for p in [Path(__file__), REPO / "scripts/profile-hip.py",
                           *sorted(harness.glob("*.py"))]}, seconds=args.seconds)
    if previous:
        config["original_images"] = original["images"]
        config["frozen_from"] = str(previous)
        config["input_digests_sha256"] = sha(previous / "input-digests.json")
    manifest = out / "manifest.json"
    if manifest.exists() and read(manifest) != config:
        raise ValueError("resume inputs, images, hardware, harness or block duration changed; use a fresh output directory")
    save(manifest, config)

    def execute(arm, action, *options):
        prepare = action == "prepare"
        cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
               "--entrypoint", "python3", "-e", "OMP_NUM_THREADS=1", "-e", "MKL_NUM_THREADS=1",
               "-e", "PYTHONHASHSEED=0", "-e", "PYTHONDONTWRITEBYTECODE=1",
               "-e", f"OEIS_EXPECT_REVISION={revisions[arm]}", "-w", "/trial",
               *profile.mount(harness, "/trial/assessment"), *profile.mount(args.catalog, "/catalog"),
               *profile.mount(receipts, "/receipts", False)]
        if gpu:
            cmd += ["--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(node)]
        if prepare:
            cmd += [*profile.mount(core, "/core"), *profile.mount(args.state, "/source")]
        cmd += [*profile.mount(staging if prepare else data, "/inputs", not prepare),
                images[arm], "-c", "from assessment.focused_replay import main; main()", action, *options, "--device", args.device]
        # Spawned workers import their normal module without rerunning the Torch benchmark driver.
        log = receipts / f"{arm}-{action}-{options[0] if action != 'prepare' else 'inputs'}.log"
        with log.open("a") as stream:
            try:
                profile.run(*cmd, stdout=stream, stderr=subprocess.STDOUT)
            except subprocess.CalledProcessError as exc:
                with log.open("rb") as source:
                    source.seek(max(0, log.stat().st_size - 2500))
                    reason = source.read().decode(errors="replace").strip()
                raise ValueError(f"{log.name} exited {exc.returncode}\n{reason}") from exc

    if previous:
        save(out / "input-digests.json", digests)
        save(out / "frozen-publication.json", read(data / "publication.json"))
    elif not data.exists():
        if any(receipts.glob("*-*.json")):
            raise ValueError("completed receipts require their original frozen inputs")
        staging = temp / "inputs"
        db = staging / "db"
        db.mkdir(parents=True)
        src = args.state / "archive.sqlite"
        files = [src, *(p for suffix in ("-wal", "-shm", "-journal") if (p := Path(str(src) + suffix)).is_file())]
        profile.run("cp", "--reflink=auto", "--sparse=always", "--", *files, db)
        index = args.state / "visible-index.sqlite"
        if index.is_file() and not any(Path(str(index) + s).exists() for s in ("-wal", "-shm", "-journal")):
            profile.run("cp", "--reflink=auto", "--", index, staging)
        execute("A", "prepare", "--output", "/inputs/publication.json")
        save(out / "input-digests.json", identify(staging))
        staging.rename(data)
    elif identify(data) != read(out / "input-digests.json"):
        raise ValueError("frozen fixture files changed; use a fresh output directory")

    summary = read(out / "results.json") if (out / "results.json").exists() else {}
    for name in args.fixtures:
        print(f"Checking and timing {name}", flush=True)
        try:
            if previous:
                old = [read(previous / "receipts" / f"{name}-verify-{a}.json")["correctness"] for a in ("A", "B")]
                if not old[0] or old[0] != old[1]:
                    raise ValueError(f"{name} did not pass the original output check")
                summary[name] = measure_fixture(name, receipts, execute, args.seconds, FOLLOWUP_ORDERS[name], old[0])
            else:
                summary[name] = measure_fixture(name, receipts, execute, args.seconds)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            summary[name] = dict(outcome="failed", error=str(exc))
            print(f"{name} failed: {exc}", file=sys.stderr, flush=True)
        save(out / "results.json", summary)
    return all(summary[name]["outcome"] != "failed" for name in args.fixtures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, default=os.environ.get("OEIS_G95_CORE"), help="override automatic discovery with the original G95 report, evidence directory, or core.tar.zst")
    parser.add_argument("--state", type=Path, default=os.environ.get("OEIS_RUN", "/home/owen/oeis-state"))
    parser.add_argument("--catalog", type=Path, default=os.environ.get("OEIS_CATALOG", "/home/owen/oeis-corpus-001"))
    parser.add_argument("--followup", nargs="?", type=Path, const=Path.home() / "oeis-g95-focused",
                        help="isolate matching and training using the original report directory")
    parser.add_argument("--output", type=Path,
                        help="report directory to create or resume (default: ~/oeis-g95-focused)")
    parser.add_argument("--fixtures", nargs="+", choices=FIXTURES)
    parser.add_argument("--candidate", default=CANDIDATE, help="full candidate commit, for a focused ablation")
    parser.add_argument("--seconds", type=float, help="target timed seconds per reference block (20 original, 15 follow-up)")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    args = parser.parse_args()
    if args.seconds is None:
        args.seconds = 15 if args.followup else 20
    if args.fixtures is None:
        args.fixtures = tuple(FOLLOWUP_ORDERS) if args.followup else FIXTURES
    if args.followup:
        args.followup = args.followup.expanduser().resolve()
        if args.candidate != CANDIDATE or any(f not in FOLLOWUP_ORDERS for f in args.fixtures):
            parser.error("--followup uses the pinned matching and training variants")
    if not (math.isfinite(args.seconds) and args.seconds > 0):
        parser.error("--seconds must be positive and finite")
    if len(args.candidate) != 40 or any(c not in "0123456789abcdef" for c in args.candidate):
        parser.error("--candidate must be a full commit SHA")
    default_name = "oeis-g95-focused-followup" if args.followup else "oeis-g95-focused"
    out = (args.output or Path.home() / default_name).expanduser().resolve()
    if args.followup and (out.is_relative_to(args.followup) or args.followup.is_relative_to(out)):
        parser.error("keep the follow-up output separate from the original report")
    manifest = out / "manifest.json"
    recorded = Path(read(manifest)["core"]) if (out / "inputs").is_dir() and manifest.is_file() else None
    requested = args.core.expanduser().resolve() if args.core else None
    # A frozen trial can resume its original source even if the export was moved.
    if args.followup:
        args.core = Path(read(args.followup / "manifest.json")["core"])
    elif recorded and (requested is None or requested == recorded
                     or (recorded.name == "manifest.json" and requested == recorded.parent)):
        args.core = recorded
    else:
        args.core = find_core(requested)
    print(f"G95 evidence source: {args.core}", flush=True)
    for flag, files in (("state", ("archive.sqlite", "writer.lock")), ("catalog", ("snapshot.json", "inventory.sqlite"))):
        path = getattr(args, flag).expanduser().resolve()
        for name in files:
            if not (path / name).is_file():
                parser.error(f"--{flag} requires {path / name}")
        setattr(args, flag, path)
    if any(out.is_relative_to(p) or p.is_relative_to(out) for p in (args.core, args.state, args.catalog, REPO)):
        parser.error("use a separate output directory outside the inputs and checkout")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()) and not (out / "trial.lock").is_file():
        parser.error("output already contains unrelated files")
    print(f"Report and resume directory: {out}", flush=True)
    with ExitStack() as stack:
        locks = [(out / "trial.lock", "a+b"), (args.state / "writer.lock", "rb")]
        if args.followup:
            locks.append((args.followup / "trial.lock", "rb"))
        for path, mode in locks:
            lock = stack.enter_context(path.open(mode))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError(f"{path} is busy; run one trial at a time with the learner stopped") from None
        try:
            completed = trial(args, out, stack)
            (out / "setup-error.json").unlink(missing_ok=True)
            return completed
        except (ValueError, OSError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
            save(out / "setup-error.json", {"error": str(exc)})
            raise
        finally:
            # Return small evidence only. Frozen inputs stay on the workstation for resume.
            bundle = out / "report.tar.gz"
            with tarfile.open(out / "report.pending", "w:gz") as tar:
                for p in sorted([*out.glob("*.json"), *out.glob("receipts/*.json"), *out.glob("receipts/*.log"), *out.glob("inputs/publication.json")]):
                    tar.add(p, arcname=str(p.relative_to(out)))
            (out / "report.pending").replace(bundle)
            print(f"Return {bundle}", flush=True)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        sys.exit(0 if main() else 1)
    except (ValueError, OSError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
        sys.exit(f"Trial 1: {exc}")
