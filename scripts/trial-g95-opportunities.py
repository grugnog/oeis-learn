#!/usr/bin/env python3
"""Screen the remaining G95 candidates sequentially and run one same-save throughput pair for eligible winners."""

import argparse
from contextlib import ExitStack
import fcntl
import json
import math
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assessment.collector import file_digest, read, save

REFERENCE = "de31422de988a2949044b1fd91ff74b2d956ac1e"
ORDER = "ABBA"


def comparison(costs):
    a, b, c, d = costs
    if any(not math.isfinite(v) or v <= 0 for v in costs):
        raise ValueError("missing or invalid primary measurement")
    noise = abs(a-d) / ((a+d)/2)
    gains = [1-b/a, 1-c/d]
    return dict(costs=costs, reference_spread=noise, gains=gains, advance=min(gains) > noise)


def training_check(ref, candidate):
    drift = False
    for a, b in zip(ref, candidate, strict=True):
        if any(a[k] != b[k] for k in ("draws", "draw_rng", "rng")):
            raise ValueError("training draws or final RNG changed")
        if not math.isclose(a["loss"], b["loss"], rel_tol=1e-4, abs_tol=2e-5):
            raise ValueError("training loss exceeds tolerance")
        if not all(v["close"] for v in b["differences"].values()):
            raise ValueError("gradient or updated weight exceeds tolerance")
        drift |= a["loss"] != b["loss"] or not all(v["exact"] for v in b["differences"].values())
    return drift


def workstation(args, out):
    focused = runpy.run_path(str(ROOT / "scripts/trial-focused.py"))
    profile = focused["profile"]
    data, state, catalog = (p.resolve(strict=True) for p in (args.inputs, args.state, args.catalog))
    node = Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve(strict=True)
    digests = read(data.parent / "input-digests.json")
    used = ("model.pt", "training.json", "inputs-hip.pt", "inputs-cpu.pt", "publication.json", "db/archive.sqlite")
    for name in used:
        if file_digest(data / name) != digests[name]:
            raise ValueError(f"changed frozen input: {name}")
    if any((data / ("db/archive.sqlite" + s)).is_file() for s in ("-wal", "-journal")):
        raise ValueError("expected the finalized frozen fixture database without a journal")
    pub = read(data / "publication.json")["publication"]
    revisions = dict(A=REFERENCE, B=profile.output("git", "-C", ROOT, "rev-parse", "HEAD"))
    os.environ.pop("OEIS_HIP_IMAGE", None)
    results, winners = {}, {}
    with ExitStack() as stack:
        lock = stack.enter_context((state / "writer.lock").open("rb"))
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out.parent)))
        images = focused["images_for"](revisions, scratch, stack)
        save(out / "manifest.json", dict(revisions=revisions, images=images, inputs={k: digests[k] for k in used},
             state=str(state), catalog=str(catalog), device=str(node), publication=pub, live_seconds=args.live_seconds))
        def execute(action, arm, label, copy=None, **opts):
            name = f"{action}-{label}"
            cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
                   "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(node),
                   "-e", f"OEIS_EXPECT_REVISION={revisions[arm]}", "-e", f"OEIS_CODE_REVISION={revisions[arm]}",
                   "-e", f"OEIS_IMAGE_DIGEST={images[arm]}", "-e", "PYTHONHASHSEED=0", "-e", "PYTHONDONTWRITEBYTECODE=1", "-w", "/trial",
                   *profile.mount(ROOT / "assessment", "/trial/assessment"), *profile.mount(data, "/inputs"),
                   *profile.mount(catalog, "/catalog"), *profile.mount(out, "/out", False)]
            if action not in ("ordinary", "lifecycle"):
                cmd += ["-e", "OMP_NUM_THREADS=1", "-e", "MKL_NUM_THREADS=1"]
            if copy:
                cmd += profile.mount(copy, "/state", action == "matching")
            if action == "lifecycle":
                cmd += ["-e", "OEIS_PHASE_TIMING=1"]
            program = ("import sys,json; from pathlib import Path; from assessment.g95_opportunities import child; "
                       "from assessment.collector import save; save(Path(sys.argv[3]),child(sys.argv[1],json.loads(sys.argv[2])))")
            print(f"Running {name}", flush=True)
            with (out / (name + ".log")).open("w") as log:
                subprocess.run([*cmd, "--entrypoint", "python3", images[arm], "-c", program, action, json.dumps(opts),
                                f"/out/{name}.json"], stdout=log, stderr=subprocess.STDOUT, check=True)
            return read(out / (name + ".json"))

        def stage(name, fn):
            try:
                results[name] = fn()
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
                results[name] = dict(error=str(exc))
                print(f"{name} failed: {exc}", file=sys.stderr, flush=True)
            save(out / "results.json", results)

        def hardware():
            profile.run(sys.executable, ROOT / "scripts/profile-roofline.py", "--inputs", data, "--output-dir", out)
            manifest, = out.glob("oeis-roofline-*/manifest.json")
            return read(manifest)
        stage("hardware", hardware)

        def model(name):
            checks = []
            for a in "AB":
                checks.append(execute(name, a, "verify-" + a, model_arm=a, verify=True, count=1))
            if name == "decoder" and checks[0]["receipts"] != checks[1]["receipts"]:
                raise ValueError("sampler choices, order, RNG or resumed outputs differ")
            drift = name == "training" and training_check(*checks)
            count = 32 if name == "training" else 3
            blocks = [execute(name, a, f"{i}-{a}", model_arm=a, verify=False, count=count) for i, a in enumerate(ORDER)]
            if name == "decoder":
                work = [{k: v for k, v in r["totals"].items() if k.endswith(("_tokens", "_steps"))} for r in blocks]
                if any(r != work[0] for r in work):
                    raise ValueError("timed decoder work differs")
            result = comparison([r["primary"] for r in blocks])
            if result["advance"] and not drift:
                winners[name] = True
            return dict(**result, numerical_drift=drift)
        for name in ("decoder", "training"):
            stage(name, lambda: model(name))

        def archive():
            rows = [execute("archive", a, f"{i}-{a}") for i, a in enumerate(ORDER)]
            if any(r[2] != rows[0][2] for r in rows):
                raise ValueError("archive ordering, tags, draws or small publication changed")
            return comparison([r[0] for r in rows])
        stage("archive_prefix", archive)

        private = scratch / "diagnostic"
        def snapshot(path):
            path.mkdir()
            profile.snapshot(state, path)
            before = profile.status(images["B"], path)
            if before["checkpoint_digest"] != pub["checkpoint_digest"] or before["run_id"] != pub["run_id"]:
                raise ValueError("stopped checkpoint differs from the frozen G95 publication")
        def lifecycle():
            snapshot(private)
            result = execute("lifecycle", "B", "diagnostic", private, seconds=args.capture_seconds)
            after = profile.status(images["B"], private)
            if result["ending"] != after["checkpoint_digest"]:
                raise ValueError("ending publication changed during verification")
            result["readback"] = profile.verify_ending_bundle(private, after)
            return result
        stage("lifecycle", lifecycle)

        def matching():
            streams = read(out / "probes.json")
            if not streams or max(map(len, streams.values())) <= 32:
                raise ValueError("insufficient per-checker traffic to fill the 32-entry cache")
            modes = ("terms", "none", "indices")
            checks = [execute("matching", "B", "verify-" + m, private, mode=m, verify=True) for m in modes]
            if not checks[0]["audits"]:
                raise ValueError("no independently auditable recipients in captured streams")
            if any((r["verdicts"], r["answers"], r["audits"]) !=
                   (checks[0]["verdicts"], checks[0]["answers"], checks[0]["audits"]) for r in checks):
                raise ValueError("independent audits or probe outputs changed")
            order = (*modes, *reversed(modes))
            rows = [execute("matching", "B", f"{i}-{m}", private, mode=m, verify=False) for i, m in enumerate(order)]
            results = {m: comparison([r["primary"] for key, r in zip(order, rows) if key in ("terms", m)])
                       for m in modes[1:]}
            best = max(modes[1:], key=lambda m: min(results[m]["gains"]))
            if results[best]["advance"]:
                winners["cache"] = best
            return dict(comparisons=results, order=order)
        stage("matching", matching)

        def live_pair():
            if "error" in results["lifecycle"] or "error" in results["archive_prefix"]:
                return dict(status="blocked by recovery verification", eligible=winners)
            if not winners or args.focused_only:
                return dict(status="skipped", eligible=winners)
            arms = []
            for arm in "AB":
                with tempfile.TemporaryDirectory(dir=scratch) as folder:
                    copy = Path(folder) / "state"
                    snapshot(copy)
                    arms.append(execute("ordinary", "B", arm, copy, options=winners if arm == "B" else {},
                                        seconds=args.live_seconds))
            a, b = arms
            if a["opening"] != b["opening"] or a["settings"] != b["settings"]:
                raise ValueError("ordinary arm starting publications or settings differ")
            gain = b["submissions_per_second"]/a["submissions_per_second"]-1
            return dict(eligible=winners, submissions_gain=gain, clears_two_percent=gain >= .02,
                        worker_failure_delta=[r["delta"]["failures"] for r in arms])
        stage("ordinary", live_pair)
    return all("error" not in r for r in results.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=Path.home()/"oeis-g95-focused/inputs")
    parser.add_argument("--state", type=Path, default=os.environ.get("OEIS_RUN", "/home/owen/oeis-state"))
    parser.add_argument("--catalog", type=Path, default=os.environ.get("OEIS_CATALOG", "/home/owen/oeis-corpus-001"))
    parser.add_argument("--output-dir", type=Path, default=Path.home())
    parser.add_argument("--capture-seconds", type=int, default=120)
    parser.add_argument("--live-seconds", type=int, default=600)
    parser.add_argument("--focused-only", action="store_true", help="stop after the fixed-work and lifecycle screens")
    args = parser.parse_args()
    if min(args.capture_seconds, args.live_seconds) < 1:
        parser.error("durations must be positive")
    parent = args.output_dir.resolve()
    if any(parent.is_relative_to(p.resolve()) for p in (args.state, args.catalog, args.inputs)):
        parser.error("choose output outside the state, catalog and frozen inputs")
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="oeis-g95-opportunities-", dir=parent))
    print(f"Results in {out}", flush=True)
    try:
        return workstation(args, out)
    finally:
        for p in out.glob("training-reference-*.pt"):
            p.unlink()
        with tarfile.open(str(out) + ".tar.gz", "w:gz") as archive:
            archive.add(out, arcname=out.name)
        print(f"Return {out}.tar.gz", flush=True)


if __name__ == "__main__":
    try:
        sys.exit(0 if main() else 1)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
