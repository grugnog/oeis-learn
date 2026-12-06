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
profile = SimpleNamespace(**runpy.run_path(str(REPO / "scripts/profile-hip.py")))
REFERENCE = "de3db8b725750196b2b12a0dd442d2c275873b8e"
CANDIDATE = "7e0471ea1a7c1f0aaec65b6743c700723d5f9f3f"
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
    for key in ("sparse_p99_refill_ms", "backlogged_p99_refill_ms", "ordinary_ns", "tail_ns", "partial_ns", "save_ns"):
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


def measure_fixture(name, receipts, execute, seconds):
    # Only the controller promotes a successful child result to a resumable receipt.
    def result(label, arm, action, *args):
        path = receipts / f"{name}-{label}.json"
        if not path.exists():
            pending = receipts / "child.json"
            pending.unlink(missing_ok=True)
            execute(arm, action, name, "--output", "/receipts/child.json", *args)
            save(path, read(pending))
            pending.unlink()
        return read(path)

    checks = [result("verify-" + arm, arm, "verify") for arm in ("A", "B")]
    if not checks[0]["correctness"] or checks[0]["correctness"] != checks[1]["correctness"]:
        raise ValueError(f"{name} fixed outputs differ; see both verification receipts")
    blocks = []
    for i, arm in enumerate(ORDER, 1):
        options = ("--seconds", str(seconds)) if not blocks else ("--count", str(blocks[0]["count"]))
        row = result(f"{i}-{arm}", arm, "time", *options)
        blocks.append(row)
    return dict(unit=UNITS[name], **compare(blocks))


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
    data = out / "inputs"
    receipts = out / "receipts"
    receipts.mkdir(exist_ok=True)
    revisions = dict(A=REFERENCE, B=args.candidate)
    os.environ.pop("OEIS_HIP_IMAGE", None)
    temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out)))
    images = images_for(revisions, temp, stack)
    node = Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128"))
    gpu = str((Path("/sys/class/drm") / node.name / "device").resolve(strict=True)) if args.device == "hip" else None
    harness = temp / "assessment"
    harness.mkdir()
    for module in (REPO / "assessment").glob("*.py"):
        (harness / module.name).write_bytes(module.read_bytes())
    config = dict(revisions=revisions, images=images, device=args.device, gpu=gpu,
                  state=str(args.state), core=str(args.core), catalog=str(args.catalog),
                  harness={p.name: sha(p) for p in [Path(__file__), REPO / "scripts/profile-hip.py",
                           *sorted(harness.glob("*.py"))]}, seconds=args.seconds)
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
            cmd += [*profile.mount(args.core, "/core"), *profile.mount(args.state, "/source")]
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

    if not data.exists():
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
            summary[name] = measure_fixture(name, receipts, execute, args.seconds)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            summary[name] = dict(outcome="failed", error=str(exc))
        save(out / "results.json", summary)
    return all(summary[name]["outcome"] != "failed" for name in args.fixtures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, default=os.environ.get("OEIS_G95_CORE"), help="extracted G95 follow-up core")
    parser.add_argument("--state", type=Path, default=os.environ.get("OEIS_RUN", "/home/owen/oeis-state"))
    parser.add_argument("--catalog", type=Path, default=os.environ.get("OEIS_CATALOG", "/home/owen/oeis-corpus-001"))
    parser.add_argument("--output", type=Path, help="new report or existing report to resume")
    parser.add_argument("--fixtures", nargs="+", choices=FIXTURES, default=FIXTURES)
    parser.add_argument("--candidate", default=CANDIDATE, help="full candidate commit, for a focused ablation")
    parser.add_argument("--seconds", type=float, default=20, help="target timed seconds per block")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    args = parser.parse_args()
    if not args.core or not (math.isfinite(args.seconds) and args.seconds > 0) or len(args.candidate) != 40 or any(c not in "0123456789abcdef" for c in args.candidate):
        parser.error("supply --core or OEIS_G95_CORE, a full candidate SHA and a positive finite block duration")
    args.core, args.state, args.catalog = (p.resolve(strict=True) for p in (args.core, args.state, args.catalog))
    out = args.output.resolve() if args.output else Path(tempfile.mkdtemp(prefix="oeis-focused-", dir=Path.home()))
    if any(out.is_relative_to(p) or p.is_relative_to(out) for p in (args.core, args.state, args.catalog, REPO)):
        parser.error("use a separate output directory outside the inputs and checkout")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()) and not (out / "trial.lock").is_file():
        parser.error("output already contains unrelated files")
    print(f"Report and resume directory: {out}", flush=True)
    with ExitStack() as stack:
        for path, mode in ((out / "trial.lock", "a+b"), (args.state / "writer.lock", "rb")):
            lock = stack.enter_context(path.open(mode))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            return trial(args, out, stack)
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
    sys.exit(0 if main() else 1)
