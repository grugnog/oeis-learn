#!/usr/bin/env python3
"""Run the fixed sampler checks, paired HIP replay and matched G95 discovery windows."""

import argparse
from collections import Counter
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import statistics
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
profile = SimpleNamespace(**runpy.run_path(str(REPO / "scripts/profile-hip.py")))
G95 = "a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390"
BUILDS = {
    "compact": ("360d6c0d69f123a896b44a2fbc5a02b81f6877a9", "22935491d52097aa86cfc3a8b26bad3cecf607b4"),
    "original": ("a4000c927cfa4412a2b70da7b184aca6c644562e", "a1d9b95748326ef3fa29d9ed0ced23a83e20f0e1"),
}
ARMS = ("reference", "candidate")
SAVE_PHASES = ("capture_state", "publish", "bundle_write", "bundle_hash", "compact_weights",
               "commit_generation", "export_model")


def read(path):
    return json.loads(path.read_text())


def fixed_trials(worker, dest):
    expected = {}
    for device in ("cpu", "hip"):
        for label, arm in (("reference-1", "reference"), ("reference-2", "reference"), ("candidate", "candidate")):
            path = dest / f"verify-{device}-{label}.json"
            worker(arm, "verify", device, path)
            receipt = read(path)
            if label == "reference-1":
                expected[device] = receipt
            elif receipt != expected[device]:
                raise ValueError(f"{device} ordered draws, counters, RNG or resume differ in {path.name}")

    rounds = []
    for n in range(5):
        measurements = {}
        for arm in (ARMS if n % 2 == 0 else reversed(ARMS)):
            path = dest / f"time-hip-{n + 1}-{arm}.json"
            worker(arm, "time", "hip", path)
            cases = read(path)["cases"]
            measured = {}
            for row, checked in zip(cases, expected["hip"]["cases"], strict=True):
                if any(row[k] != checked[k] for k in ("kind", "tokens", "steps")):
                    raise ValueError(f"timed work differs from checked work in {path.name}")
                measured.setdefault(row["kind"], Counter()).update(
                    {k: row[k] for k in ("wall_ns", "thread_cpu_ns", "tokens", "steps")})
            measurements[arm] = measured
        rounds.append(measurements)
    by_kind = {}
    for kind in rounds[0]["reference"]:
        ratios = [r["candidate"][kind]["wall_ns"] / r["reference"][kind]["wall_ns"] for r in rounds]
        by_kind[kind] = dict(median_wall_ratio=statistics.median(ratios), faster_pairs=sum(v < 1 for v in ratios))
        for arm in ARMS:
            rows = [r[arm][kind] for r in rounds]
            by_kind[kind][arm] = dict(median_wall_ms=statistics.median(r["wall_ns"] for r in rows) / 1e6,
                median_thread_cpu_ms=statistics.median(r["thread_cpu_ns"] for r in rows) / 1e6,
                median_tokens_per_second=statistics.median(r["tokens"] * 1e9 / r["wall_ns"] for r in rows))
    ordinary = by_kind["ordinary"]
    return dict(rounds=rounds, by_kind=by_kind,
                advance=ordinary["faster_pairs"] >= 3 and ordinary["median_wall_ratio"] < 1)


def counters(p):
    timing = p["coordinator_timing"]
    phases, gc = timing["phase_ns"], timing["full_gc"]
    sources = p["proposal_sources"]
    return dict(seconds=p["elapsed_seconds"], submissions=sum(s["submitted"] for s in sources.values()),
                model=sources["model"]["submitted"], tokens=p["decoded_tokens"], steps=p["decoder_steps"],
                updates=p["training_metrics"]["optimizer_steps"], sample_ns=phases["sample"][0],
                saves=p["save_generation"], save_ns=sum(phases.get(k, [0])[0] for k in SAVE_PHASES),
                full_gc=gc["collections"], gc_ns=gc["wall_ns"], full_ids=p["solved_full"],
                worker_failures=p["worker_failures"])


def normalized(totals):
    def ratio(num, denom):
        return num / denom if denom else None
    secs, tokens, full = totals["seconds"], totals["tokens"], totals["full_ids"]
    return dict(seconds=secs, submissions_s=ratio(totals["submissions"], secs), model_proposals_s=ratio(totals["model"], secs),
                tokens_s=ratio(tokens, secs), updates_s=ratio(totals["updates"], secs),
                sample_ns_per_token=ratio(totals["sample_ns"], tokens), mean_live_rows=ratio(tokens, totals["steps"]),
                full_ids=full, full_ids_hour=ratio(3600 * full, secs),
                full_ids_per_million=ratio(1e6 * full, totals["submissions"]), worker_failures=totals["worker_failures"],
                publications=totals["saves"], save_seconds=totals["save_ns"] / 1e9,
                full_collections=totals["full_gc"], full_gc_seconds=totals["gc_ns"] / 1e9)


def measured_window(report, before, revision, image):
    if not read(report / "result.json")["complete"]:
        raise ValueError(f"incomplete system window at {report}")
    env, saved = read(report / "environment.json"), read(report / "before.json")
    if (env["revision"] != revision or env["image"] != image or env["options"]["mode"] != "system"
            or saved != before):
        raise ValueError(f"workstation image, mode or starting save differs at {report}")
    start, end = [read(report / f"system-{side}.json")["progress"] for side in ("start", "end")]
    with (report / "system-progress.jsonl").open() as f:
        points = [json.loads(line)["progress"] for line in f]
    if points[0] != start or points[-1] != end:
        raise ValueError(f"progress endpoints differ at {report}")
    observations = [counters(p) for p in points]
    whole, ordinary, block = Counter(), Counter(), Counter()
    blocks = []
    for previous, current in zip(observations, observations[1:]):
        delta = {k: v - previous[k] for k, v in current.items()}
        if not any(delta.values()):
            continue
        if delta["seconds"] <= 0 or any(v < 0 for v in delta.values()):
            raise ValueError(f"nonmonotonic progress in {report}")
        whole.update(delta)
        block.update(delta)
        if not delta["saves"] and not delta["full_gc"] and delta["seconds"] < 10:
            ordinary.update(delta)
        if block["seconds"] >= 300:
            blocks.append(normalized(block))
            block.clear()
    if block:
        blocks.append(normalized(block))
    if whole["tokens"] <= 0 or whole["submissions"] <= 0:
        raise ValueError(f"empty search window at {report}")
    return dict(totals=whole, ordinary_totals=ordinary, whole=normalized(whole),
                ordinary=normalized(ordinary), blocks=blocks)


def verdict(windows):
    def compare(scope):
        sides = {}
        for arm in ARMS:
            total = Counter()
            for row in windows:
                if row["arm"] == arm:
                    total.update(row[scope])
            sides[arm] = normalized(total)
        base = sides["reference"]["submissions_s"]
        rate = sides["candidate"]["submissions_s"]
        gain = rate / base - 1 if base and rate else None
        return dict(gain=gain, **sides)
    whole, ordinary = compare("totals"), compare("ordinary_totals")
    pairs = []
    for i in (0, 2):
        rows = {r["arm"]: r for r in windows[i:i + 2]}
        pairs.append(rows["candidate"]["whole"]["submissions_s"] / rows["reference"]["whole"]["submissions_s"] - 1)
    outcome = "below_target"
    if (whole["gain"] >= .02 and min(pairs) > 0 and
            whole["candidate"]["sample_ns_per_token"] < whole["reference"]["sample_ns_per_token"]):
        outcome = "met_target" if ordinary["gain"] is not None and ordinary["gain"] >= .02 else "inconclusive_pause_sensitive"
    return dict(outcome=outcome, whole_window=whole, excluding_pause_intervals=ordinary, paired_gains=pairs)


def run_trial(args, out, work, stack):
    source, catalog = args.state, args.catalog
    lock = stack.enter_context((source / "writer.lock").open("rb"))
    try:
        # Existing G95 collectors hold shared locks for the lifetime of their runs.
        # Check for one before reserving the stopped save for our own shared-lock readers.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("the learner or another collector is using this state; start after its comparison finishes") from None
    fcntl.flock(lock, fcntl.LOCK_SH)
    os.environ.pop("OEIS_HIP_IMAGE", None)
    profile.tools_ready("system", ())
    render = Path(os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve(strict=True)
    fixed = out / "fixed"
    fixed.mkdir()
    revisions = dict(zip(ARMS, BUILDS[args.archive], strict=True))
    checkouts, images = {}, {}
    for arm, revision in revisions.items():
        checkout = work / arm
        profile.run("git", "-C", REPO, "worktree", "add", "--detach", checkout, revision)
        stack.callback(profile.run, "git", "-C", REPO, "worktree", "remove", checkout)
        checkouts[arm] = checkout
        images[arm] = profile.image_id(revision, checkout)
    profile.write(out / "builds.json", dict(archive=args.archive, revisions=revisions, images=images,
                  collector=profile.output("git", "-C", REPO, "rev-parse", "HEAD"), checkpoint=args.checkpoint))

    data = work / "inputs"
    db = data / "db"
    db.mkdir(parents=True)
    files = [source / "archive.sqlite"]
    files.extend(p for suffix in ("-wal", "-shm", "-journal") if (p := source / ("archive.sqlite" + suffix)).exists())
    profile.run("cp", "--dereference", "--reflink=auto", "--sparse=always", "--", *files, db)

    def worker(arm, action, device, result):
        print(f"{action} {arm} {device or 'inputs'} → {result.name}", flush=True)
        cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
               "--group-add=keep-groups", "--device", "/dev/kfd", "--device", str(render), "--entrypoint", "python3",
               "-e", f"OEIS_EXPECT_REVISION={revisions[arm]}", "-e", "PYTHONHASHSEED=0", "-e", "OMP_NUM_THREADS=1",
               "-e", "MKL_NUM_THREADS=1", "-w", "/trial", *profile.mount(REPO / "assessment", "/trial/assessment"),
               *profile.mount(catalog, "/catalog"), *profile.mount(data, "/inputs", action != "prepare"),
               *profile.mount(fixed, "/receipts", False)]
        if action == "prepare":
            cmd += profile.mount(source, "/source")
        cmd += [images[arm], "-m", "assessment.replay_sampler", action, "--catalog", "/catalog", "--work", "/inputs",
                "--output", f"/receipts/{result.name}"]
        if action == "prepare":
            cmd += ["--source", "/source", "--checkpoint", args.checkpoint]
        else:
            cmd += ["--device", device]
            if arm == "candidate":
                cmd.append("--candidate")
        profile.run(*cmd)

    worker("reference", "prepare", None, fixed / "inputs.json")
    before = read(data / "before.json")
    profile.write(out / "before.json", before)
    shutil.rmtree(db)
    fixed_result = fixed_trials(worker, fixed)
    profile.write(out / "fixed-summary.json", fixed_result)
    if not fixed_result["advance"]:
        return dict(outcome="stopped_after_fixed_replay", fixed=fixed_result["by_kind"])

    windows = []
    for n, arm in enumerate(("reference", "candidate", "candidate", "reference"), 1):
        dest = out / f"live-{n}-{arm}"
        print(f"Starting ordinary G95 window {n}/4 ({arm})", flush=True)
        profile.run(sys.executable, REPO / "scripts/profile-hip.py", "--mode", "system", "--warmup-seconds", "300",
                    "--system-seconds", "1800", "--learner-checkout", checkouts[arm], "--output-dir", dest)
        report, = [p for p in dest.glob("oeis-perf-*") if p.is_dir()]
        windows.append(dict(arm=arm, **measured_window(report, before, revisions[arm], images[arm])))
        profile.write(out / "windows.json", windows)
    return verdict(windows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", choices=BUILDS, default="compact", help="archive representation in both builds")
    p.add_argument("--checkpoint", default=G95, help="expected stopped checkpoint SHA-256")
    p.add_argument("--output-dir", type=Path, default=Path.home(), help="parent of the result directory and archive")
    args = p.parse_args()
    args.state = Path(os.environ.get("OEIS_RUN") or "/home/owen/oeis-state").resolve()
    args.catalog = Path(os.environ.get("OEIS_CATALOG") or "/home/owen/oeis-corpus-001").resolve()
    parent = args.output_dir.resolve()
    if any(parent.is_relative_to(path) for path in (args.state, args.catalog)):
        p.error("use an output directory outside the stopped state and catalog")
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="oeis-sampler-", dir=parent))
    print(f"Sampler trial evidence: {out}", flush=True)
    try:
        with tempfile.TemporaryDirectory(dir=out) as tmp, ExitStack() as stack:
            result = run_trial(args, out, Path(tmp), stack)
        profile.write(out / "result.json", dict(complete=True, **result))
        print(f"Sampler trial: {result['outcome']}", flush=True)
    except (Exception, KeyboardInterrupt) as exc:
        profile.write(out / "result.json", dict(complete=False, error=str(exc) or type(exc).__name__))
        raise
    finally:
        bundle = out.with_suffix(".tar.gz")
        with tarfile.open(bundle.with_suffix(".pending"), "w:gz", compresslevel=1) as archive:
            for path in sorted([*out.glob("*.json"), *out.glob("fixed/*.json"), *out.glob("live-*/*.tar.gz")]):
                archive.add(path, arcname=str(path.relative_to(out.parent)))
        bundle.with_suffix(".pending").replace(bundle)
        print(f"Return {bundle}", flush=True)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    main()
