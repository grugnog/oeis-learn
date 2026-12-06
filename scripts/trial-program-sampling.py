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
LIVE_ORDER = ("reference", "candidate", "candidate", "reference")
WARMUP_SECONDS = 300
WINDOW_SECONDS = 1800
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


class IncompleteWindow(ValueError):
    """The collector failed before it produced a usable measurement."""


def shutdown_error(report):
    result = read(report / "result.json")
    if result["complete"]:
        if not (report / "after.json").is_file():
            raise IncompleteWindow(f"{report.name}: missing final publication receipt")
        return None
    error = result.get("error", "incomplete collector report")
    if "workload_exit_code" in result:
        stopped = result["workload_exit_code"] == 139 and result.get("stop_requested") is True
    else:
        # Older collectors stored the Podman exit status in the error message alone.
        stopped = error.startswith("Workload exited with 139. See ")
    phases = report / "phases.jsonl"
    if stopped and phases.is_file():
        marks = [json.loads(s) for s in phases.read_text().splitlines()]
        if ([m["phase"] for m in marks[-2:]] == ["ordinary system measurements end", "save and stop copied learner"]
                and (report / "system-end.json").is_file()
                and read(report / "system-end.json")["monotonic_ns"] <= marks[-2]["monotonic_ns"] <= marks[-1]["monotonic_ns"]):
            return error
    raise IncompleteWindow(f"{report.name}: {error}")


def measured_window(report, before, revision, image, *, gpu_device=None):
    error = shutdown_error(report)
    env, saved = read(report / "environment.json"), read(report / "before.json")
    options = env["options"]
    if (env["revision"] != revision or env["image"] != image or saved != before or options["mode"] != "system"
            or options["warmup_seconds"] != WARMUP_SECONDS or options["system_seconds"] != WINDOW_SECONDS
            or options.get("cold_index") or (gpu_device is not None and env["gpu_device"] != gpu_device)):
        raise ValueError(f"workstation image, GPU, measurement settings or starting save differs at {report}")
    first = read(report / "first-live.json")["progress"]
    start, end = [read(report / f"system-{side}.json")["progress"] for side in ("start", "end")]
    if (first["save_generation"] != before["save_generation"]
            or any(p["source_revision"] != revision or p["run_id"] != before["run_id"]
                   or p["catalog_revision"] != before["catalog_revision"] or profile.settings(p) != profile.settings(before)
                   for p in (first, start, end))):
        raise ValueError(f"live publication or settings differ from the starting save at {report}")
    if (start["elapsed_seconds"] - first["elapsed_seconds"] < WARMUP_SECONDS
            or end["elapsed_seconds"] - start["elapsed_seconds"] < WINDOW_SECONDS):
        raise IncompleteWindow(f"warmup or measurement ended early at {report}")
    if error:
        if profile.system_summary(report) != read(report / "system-summary.json"):
            raise ValueError(f"raw system measurements differ from the saved summary at {report}")
    else:
        after = read(report / "after.json")
        if (after["run_id"] != before["run_id"] or after["catalog_revision"] != before["catalog_revision"]
                or after["source_revision"] != revision or after["save_generation"] <= before["save_generation"]
                or profile.settings(after) != profile.settings(before) or not profile.advancing(before, after)):
            raise ValueError(f"final publication differs from the measured learner at {report}")
    with (report / "system-progress.jsonl").open() as f:
        points = [json.loads(line)["progress"] for line in f]
    if (not points or points[0] != start or points[-1] != end
            or any(p["run_id"] != before["run_id"] or p["source_revision"] != revision for p in points)):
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
    return dict(shutdown_error=error, collector=env["collector_revision"],
                totals=whole, ordinary_totals=ordinary, whole=normalized(whole),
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
    failures = [dict(window=n, arm=r["arm"], error=r["shutdown_error"]) for n, r in enumerate(windows, 1)
                if r.get("shutdown_error")]
    # A known reference stop failure predates the sampler. Require at least one clean
    # reference shutdown and both candidate shutdowns before recommending adoption.
    qualified = any(r["arm"] == "reference" and not r.get("shutdown_error") for r in windows)
    if any(f["arm"] == "candidate" for f in failures):
        qualified = False
    return dict(outcome="inconclusive_shutdown" if outcome == "met_target" and not qualified else outcome,
                throughput_outcome=outcome, shutdown_failures=failures, whole_window=whole,
                excluding_pause_intervals=ordinary, paired_gains=pairs)


def collect_window(checkout, dest, before, revision, image, gpu_device):
    try:
        profile.run(sys.executable, REPO / "scripts/profile-hip.py", "--mode", "system",
                    "--warmup-seconds", str(WARMUP_SECONDS), "--system-seconds", str(WINDOW_SECONDS),
                    "--learner-checkout", checkout, "--output-dir", dest, env={**os.environ, "OEIS_HIP_IMAGE": image})
    except subprocess.CalledProcessError:
        reports = list(dest.glob("oeis-perf-*/result.json"))
        if len(reports) != 1 or read(reports[0])["complete"]:
            raise
        # Read the collector's own error and check whether measurement finished before shutdown.
    report, = [p for p in dest.glob("oeis-perf-*") if p.is_dir()]
    return measured_window(report, before, revision, image, gpu_device=gpu_device)


def reuse_window(previous, dest, before, revision, image, gpu_device):
    archives = list((previous / dest.name).glob("oeis-perf-*.tar.gz"))
    if not archives:
        return None
    archive, = archives
    with profile.previous_report(archive) as report:
        try:
            window = measured_window(report, before, revision, image, gpu_device=gpu_device)
        except IncompleteWindow as exc:
            print(f"Repeating {dest.name}: {exc}", flush=True)
            return None
    dest.mkdir()
    shutil.copyfile(archive, dest / archive.name)
    print(f"Reused {dest.name}.", flush=True)
    return window


def fixed_receipts_available(previous, recorded, gpu_device):
    if not (previous / "fixed-summary.json").is_file():
        return False
    if "gpu_device" in recorded:
        return True
    # The first launcher recorded GPU identity only in its nested live report.
    first_archives = list((previous / "live-1-reference").glob("oeis-perf-*.tar.gz"))
    if not first_archives:
        return False
    first_archive, = first_archives
    with profile.previous_report(first_archive) as first_report:
        environment = first_report / "environment.json"
        if not environment.is_file():
            return False
        if read(environment)["gpu_device"] != gpu_device:
            raise ValueError("resume requires the original workstation GPU")
    return True


def run_trial(args, out, work, stack, previous=None):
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
    gpu_device = str((Path("/sys/class/drm") / render.name / "device").resolve())
    fixed = out / "fixed"
    fixed.mkdir()
    revisions = dict(zip(ARMS, BUILDS[args.archive], strict=True))
    recorded = read(previous / "builds.json") if previous else None
    if recorded:
        if (recorded["archive"] != args.archive or recorded["revisions"] != revisions
                or recorded["checkpoint"] != args.checkpoint):
            raise ValueError("resume requires the original archive representation, learner revisions and checkpoint")
        if recorded.get("gpu_device", gpu_device) != gpu_device:
            raise ValueError("resume requires the original workstation GPU")
    checkouts, images = {}, {}
    for arm, revision in revisions.items():
        checkout = work / arm
        profile.run("git", "-C", REPO, "worktree", "add", "--detach", checkout, revision)
        stack.callback(profile.run, "git", "-C", REPO, "worktree", "remove", checkout)
        checkouts[arm] = checkout
        images[arm] = (profile.inspect_image(recorded["images"][arm], revision) if recorded
                       else profile.image_id(revision, checkout))
    builds = dict(archive=args.archive, revisions=revisions, images=images, checkpoint=args.checkpoint,
                  collector=profile.output("git", "-C", REPO, "rev-parse", "HEAD"), gpu_device=gpu_device)
    reuse_fixed = False
    if previous:
        if recorded["images"] != images:
            raise ValueError("resume requires the original learner images")
        reuse_fixed = fixed_receipts_available(previous, recorded, gpu_device)
        builds["resumed_from"] = str(args.resume.resolve())
    profile.write(out / "builds.json", builds)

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

    if reuse_fixed:
        # Read status from our private copy. Even SQLite status can open sidecars.
        before = profile.status(images["reference"], db)
        inputs = read(previous / "fixed/inputs.json")
        publication = inputs["publication"]
        if (before != read(previous / "before.json") or before["checkpoint_digest"] != args.checkpoint
                or publication["generation"] != before["save_generation"]
                or any(publication[k] != before[k] for k in ("run_id", "checkpoint_digest", "model_version", "catalog_revision"))):
            raise ValueError("starting save differs from the fixed sampler replay")
    else:
        worker("reference", "prepare", None, fixed / "inputs.json")
        before = read(data / "before.json")
    profile.write(out / "before.json", before)
    shutil.rmtree(db)
    if reuse_fixed:
        shutil.copyfile(previous / "fixed/inputs.json", fixed / "inputs.json")

        def reuse_receipt(arm, action, device, path):
            shutil.copyfile(previous / "fixed" / path.name, path)

        fixed_result = fixed_trials(reuse_receipt, fixed)
        if fixed_result != read(previous / "fixed-summary.json"):
            raise ValueError("fixed replay receipts differ from the recorded summary")
        builds["fixed_collector"] = recorded.get("fixed_collector", recorded["collector"])
        profile.write(out / "builds.json", builds)
        print("Reused verified CPU and HIP replays and five timed pairs.", flush=True)
    else:
        fixed_result = fixed_trials(worker, fixed)
    profile.write(out / "fixed-summary.json", fixed_result)
    if not fixed_result["advance"]:
        return dict(outcome="stopped_after_fixed_replay", fixed=fixed_result["by_kind"])

    windows = []
    for n, arm in enumerate(LIVE_ORDER, 1):
        dest = out / f"live-{n}-{arm}"
        identity = before, revisions[arm], images[arm], gpu_device
        window = reuse_window(previous, dest, *identity) if previous else None
        if window is None:
            previous = None  # Only reuse a contiguous prefix of the original run order.
            print(f"Starting ordinary G95 window {n}/4 ({arm})", flush=True)
            window = collect_window(checkouts[arm], dest, *identity)
        if window["shutdown_error"]:
            print(f"{dest.name} finished measurement but shutdown failed: {window['shutdown_error']}", flush=True)
        windows.append(dict(arm=arm, **window))
        profile.write(out / "windows.json", windows)
    return verdict(windows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", choices=BUILDS, default="compact", help="archive representation in both builds")
    p.add_argument("--checkpoint", default=G95, help="expected stopped checkpoint SHA-256")
    p.add_argument("--output-dir", type=Path, default=Path.home(), help="parent of the result directory and archive")
    p.add_argument("--resume", type=Path, metavar="REPORT", help="reuse fixed receipts and completed windows from a sampler directory or .tar.gz")
    args = p.parse_args()
    args.state = Path(os.environ.get("OEIS_RUN") or "/home/owen/oeis-state").resolve()
    args.catalog = Path(os.environ.get("OEIS_CATALOG") or "/home/owen/oeis-corpus-001").resolve()
    parent = args.output_dir.resolve()
    if any(parent.is_relative_to(path) for path in (args.state, args.catalog)):
        p.error("use an output directory outside the stopped state and catalog")
    if args.resume and parent.is_relative_to(args.resume.resolve()):
        p.error("use an output directory outside the prior sampler report")
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="oeis-sampler-", dir=parent))
    print(f"Sampler trial evidence: {out}", flush=True)
    try:
        with tempfile.TemporaryDirectory(dir=out) as tmp, ExitStack() as stack:
            previous = stack.enter_context(profile.previous_report(args.resume))
            result = run_trial(args, out, Path(tmp), stack, previous)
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
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error) or "Interrupted")
