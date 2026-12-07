#!/usr/bin/env python3
"""Calibrate the linear shapes in the frozen G95 HIP replays on the stopped workstation."""

import argparse
from collections import Counter
from contextlib import ExitStack
import csv
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time


# Names vary by GPU. Preserve the full device inventory and each counter's native units.
COUNTERS = {
    "fp32_add": ("SQ_INSTS_VALU_ADD_F32",),
    "fp32_mul": ("SQ_INSTS_VALU_MUL_F32",),
    "fp32_fma": ("SQ_INSTS_VALU_FMA_F32",),
    "fp16": ("SQ_INSTS_VALU_FMA_F16", "SQ_INSTS_VALU_F16"),
    "cache": ("L2CacheHit", "TCC_HIT"),
    "dram_read": ("FetchSize", "TCC_EA_RDREQ"),
    "dram_write": ("WriteSize", "TCC_EA_WRREQ"),
    "waves": ("SQ_WAVES",),
    "occupancy": ("OccupancyPercent", "MeanOccupancyPerCU"),
    "execution_stall": ("ALUStalledByLDS",),
    "memory_stall": ("MemUnitStalled",),
}


def replay_training(data, model, device):
    import torch
    from assessment.replay_sampler import seed_all
    from oeis_learn.learning import Learner
    from oeis_learn.timing import CoordinatorTiming

    rows = json.loads((data / "training.json").read_text())

    class FrozenDraws:
        examples = True
        revision = model["publication"]["catalog_revision"]

        def sample_examples(self, rng, size):
            return [(entry, (prompt, target, reserved)) for entry, prompt, target, reserved in rng.sample(rows, size)]

    # Match the original calibration's model, warm feature cache and four independent draws.
    learner = Learner(device, CoordinatorTiming(True))
    learner.load_compact(model)
    seed_all(95)
    learner.inputs([dict(entry=e, revision=FrozenDraws.revision, terms=p) for e, p, _, _ in rows])
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    if learner.update(FrozenDraws(), random.Random(95), (8,) * 4) != 32:
        raise ValueError("expected a 32-row training update")


def observed_shapes(data):
    import torch
    from assessment.replay_sampler import seed_all
    from oeis_learn.learning import Learner

    device = torch.device("cuda")
    model = torch.load(data / "model.pt", map_location="cpu", weights_only=True)
    learner = Learner(device)
    learner.load_compact(model)
    cases = torch.load(data / "inputs-hip.pt", map_location=device, weights_only=True)
    counts, events, active = Counter(), {}, {}
    def start(module, args):
        if isinstance(module, torch.nn.Linear):
            x = args[0]
            key = (phase, tuple(x.shape), tuple(x.stride()), tuple(module.weight.shape),
                   tuple(module.weight.stride()), str(x.dtype), module.bias is not None)
            counts[key] += 1
            if key not in events:
                a, b = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
                a.record()
                events[key] = a, b
                active[module] = b
    def finish(module, args, result):
        if module in active:
            active.pop(module).record()
    with ExitStack() as stack:
        hooks = torch.nn.modules.module
        stack.callback(hooks.register_module_forward_pre_hook(start).remove)
        stack.callback(hooks.register_module_forward_hook(finish).remove)
        for case in cases:
            phase = "decoder_" + case["kind"]
            seed_all(case["seed"])
            learner.writer.sample(case["memory"], case["padding"], case["budgets"])
        phase = "training"
        replay_training(data, model, device)
    torch.cuda.synchronize()
    shapes = []
    for key, calls in counts.items():
        phase, shape, stride, weight, weight_stride, dtype, bias = key
        a, b = events[key]
        flops = 2 * math.prod(shape) * weight[0]
        shapes.append(dict(phase=phase, shape=shape, stride=stride, weight=weight, weight_stride=weight_stride,
                           dtype=dtype, bias=bias, flops=flops, calls=calls, observed_device_ms=a.elapsed_time(b)))
    return shapes


def measure(fn, sync, seconds=.15):
    for _ in range(3):
        fn()
    sync()
    start, calls = time.perf_counter(), 0
    while True:
        for _ in range(8):
            fn()
        calls += 8
        sync()
        elapsed = time.perf_counter() - start
        if elapsed >= seconds:
            return elapsed / calls


def calibrate(shapes, counters_only=False):
    import torch
    torch.set_num_threads(1)
    sync = torch.cuda.synchronize
    rows = []
    for shape in shapes:
        dtype = getattr(torch, shape["dtype"].split(".")[-1])
        x = torch.empty_strided(shape["shape"], shape["stride"], device="cuda", dtype=dtype).fill_(.1)
        w = torch.empty_strided(shape["weight"], shape["weight_stride"], device="cuda", dtype=dtype).fill_(.2)
        bias = w.new_zeros(w.shape[0]) if shape["bias"] else None
        def linear():
            return torch.nn.functional.linear(x, w, bias)
        if counters_only:
            for _ in range(5):
                linear()
            sync()
            api = ctypes.CDLL(None)
            if not hasattr(api, "roctxProfilerResume"):
                api = ctypes.CDLL("librocprofiler-sdk-roctx.so.1")
            api.roctxProfilerResume.argtypes = api.roctxProfilerPause.argtypes = [ctypes.c_uint64]
            if api.roctxProfilerResume(0) != 0:
                raise RuntimeError("counter collection could not start")
            try:
                linear()
                sync()
            finally:
                if api.roctxProfilerPause(0) != 0:
                    raise RuntimeError("counter collection could not pause")
            continue
        seconds = measure(linear, sync)
        logical_bytes = (x.numel() + w.numel() + math.prod(x.shape[:-1]) * w.shape[0]
                         + (bias.numel() if bias is not None else 0)) * x.element_size()
        rows.append(dict(shape=shape, warmed_us=seconds * 1e6, gflops=shape["flops"] / seconds / 1e9, logical_operand_bytes=logical_bytes,
                         flops_per_logical_byte=shape["flops"] / logical_bytes,
                         observed_fraction_of_calibrated_rate=(seconds * 1000 / shape["observed_device_ms"]
                                                               if shape["observed_device_ms"] else None)))
    return rows


def references(shapes):
    import torch
    size = 64 << 20
    host = torch.ones(size, dtype=torch.uint8, pin_memory=True)
    target = torch.empty(size, dtype=torch.uint8, pin_memory=True)
    device = host.to("cuda")
    gpu_out = torch.empty_like(device)
    def bench():
        ops = {"cpu": (lambda: target.copy_(host), lambda: None), "gpu": (lambda: gpu_out.copy_(device), torch.cuda.synchronize),
               "host_to_gpu": (lambda: device.copy_(host, non_blocking=True), torch.cuda.synchronize),
               "gpu_to_host": (lambda: target.copy_(device, non_blocking=True), torch.cuda.synchronize)}
        return dict(linear=calibrate(shapes), copy_payload_gb_s={k: size / measure(fn, sync) / 1e9 for k, (fn, sync) in ops.items()})
    solo = bench()
    other, dest = torch.ones_like(host), torch.empty_like(host)
    ready, stop = Event(), Event()
    def compete():
        while not stop.is_set():
            dest.copy_(other)
            ready.set()
    thread = Thread(target=compete)
    thread.start()
    try:
        ready.wait()
        contended = bench()
    finally:
        stop.set()
        thread.join()
    return dict(solo=solo, concurrent_cpu_copy=contended, copy_bytes=size, cpu_threads=torch.get_num_threads())


def select_shapes(shapes):
    phases = sorted({s["phase"] for s in shapes})
    tail = [s for s in shapes if s["phase"] == "decoder_tail" and tuple(s["shape"]) == (1, 1, 64)
            and tuple(s["weight"]) == (64, 64)]
    if not tail:
        raise ValueError("frozen decoder replay did not observe the one-row 64x64 projection")
    selected = [max(tail, key=lambda s: s["calls"])]
    for phase in phases:
        busiest = max((s for s in shapes if s["phase"] == phase), key=lambda s: s["flops"] * s["calls"])
        if busiest not in selected:
            selected.append(busiest)
    return selected


def run_inside(mode):
    import torch
    from oeis_learn import _native
    data, out = Path("/inputs"), Path("/out")
    if not torch.version.hip or not torch.cuda.is_available() or _native.build_revision() != os.environ["OEIS_EXPECT_REVISION"]:
        raise ValueError("expected the selected HIP image and device")
    if mode == "pmc":
        shapes = json.loads((out / "selected-shapes.json").read_text())
        calibrate([shapes[int(sys.argv[3])]], True)
        return
    torch.set_num_threads(1)
    shapes = observed_shapes(data)
    (out / "observed-shapes.json").write_text(json.dumps(shapes, indent=2))
    selected = select_shapes(shapes)
    (out / "selected-shapes.json").write_text(json.dumps(selected, indent=2))
    stats = references(selected)
    props = torch.cuda.get_device_properties(0)
    stats.update(device=props.name, architecture=getattr(props, "gcnArchName", None),
                 compute_units=props.multi_processor_count, hip=torch.version.hip, torch=str(torch.__version__))
    (out / "calibration.json").write_text(json.dumps(stats, indent=2))


def collect_counter(cmd, image, out, group, counter, compute_units=None, shape_id=0):
    folder = out / group
    folder.mkdir()
    with (folder / "profiler.log").open("w") as log:
        proc = subprocess.run([*cmd, "--workdir", f"/out/{group}", "-e", f"ROCPROF_TMPDIR=/out/{group}",
                               "--entrypoint", "rocprofv3", image, "--selected-regions", "--pmc", counter,
                               "--output-format", "csv", "--output-directory", f"/out/{group}", "--",
                               "python3", "/trial/profile-roofline.py", "--inside", "pmc", str(shape_id)], stdout=log, stderr=subprocess.STDOUT)
    files = list(folder.rglob("*counter_collection.csv"))
    values = []
    waves = {}
    for path in files:
        with path.open() as stream:
            for row in csv.DictReader(stream):
                row = {k.lower(): v for k, v in row.items() if k is not None}
                if row.get("counter_name") == counter and (row.get("dispatch_id") or "").strip():
                    try:
                        value = float(row["counter_value"])
                    except (TypeError, ValueError, KeyError):
                        continue
                    if math.isfinite(value):
                        values.append(value)
                        if counter == "SQ_WAVES" and compute_units and row.get("dispatch_id"):
                            key = (path, row.get("agent_id"), row["dispatch_id"])
                            waves[key] = value / compute_units if key not in waves else None
    receipt = dict(status="collected" if proc.returncode == 0 and values else "unavailable",
                   shape_id=shape_id, returncode=proc.returncode, matched_rows=len(values), min_value=min(values, default=None),
                   max_value=max(values, default=None), files=[str(p.relative_to(out)) for p in files])
    if proc.returncode == 0 and waves and all(v is not None for v in waves.values()):
        receipt["mean_waves_per_cu_per_dispatch"] = sum(waves.values()) / len(waves)
    return receipt


def reuse_calibration(directory, out, result):
    previous = json.loads((directory / "manifest.json").read_text())
    if any(result[k] != previous[k] for k in ("image", "revision", "publication", "input_digests", "render_node")):
        raise ValueError("The calibration belongs to a different image, GPU or frozen workload.")
    for name in ("observed-shapes.json", "selected-shapes.json", "calibration.json"):
        shutil.copyfile(directory / name, out / name)
    result["reused_calibration"] = directory.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=Path.home() / "oeis-g95-focused/inputs")
    parser.add_argument("--output-dir", type=Path, default=Path.home())
    parser.add_argument("--no-pmc", action="store_true", help="enumerate counters and calibrate without requesting counter passes")
    parser.add_argument("--capture-environment", type=Path, help="use the ordinary benchmark's exact local image and GPU")
    parser.add_argument("--reuse-calibration", type=Path, help="reuse measured shapes and bandwidth from this capture")
    args = parser.parse_args()
    script = Path(__file__).resolve()
    profile = runpy.run_path(str(script.with_name("profile-hip.py")))
    data = args.inputs.resolve(strict=True)
    digest_file = data.parent / "input-digests.json"
    digests = json.loads(digest_file.read_text())
    for name in ("model.pt", "inputs-hip.pt", "training.json", "publication.json"):
        with (data / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digests[name]:
                raise ValueError(f"changed frozen input {name}")
    if args.output_dir.resolve().is_relative_to(data):
        parser.error("choose an output directory outside the frozen inputs")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="oeis-roofline-", dir=args.output_dir.resolve()))
    print(f"Results in {out}", flush=True)
    root = script.parents[1]
    if args.capture_environment:
        capture = json.loads(args.capture_environment.read_text())
        revision = capture["revision"]
        image = profile["inspect_image"](capture["image"], revision)
        node = capture["render_node"]
        gpu = Path("/sys/class/drm") / Path(node).resolve(strict=True).name / "device"
        if (image.removeprefix("sha256:") != capture["image"].removeprefix("sha256:")
                or str(gpu.resolve(strict=True)) != capture["gpu_device"]):
            raise ValueError("Calibration image or GPU differs from the ordinary capture.")
    else:
        revision = profile["output"]("git", "-C", root, "rev-parse", "HEAD")
        image = profile["image_id"](revision, root)
        node = os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")
    mount = profile["mount"]
    cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
           "--group-add=keep-groups", "--device", "/dev/kfd", "--device", node, "-e", "OMP_NUM_THREADS=1",
           "-e", f"OEIS_EXPECT_REVISION={revision}", "-e", "PYTHONDONTWRITEBYTECODE=1",
           "-e", "PYTHONPATH=/trial", *mount(root / "assessment", "/trial/assessment"),
           *mount(script, "/trial/profile-roofline.py"), *mount(data, "/inputs"), *mount(out, "/out", False)]
    gpu = Path("/sys/class/drm") / Path(node).resolve().name / "device"
    result = dict(image=image, revision=revision, publication=json.loads((data / "publication.json").read_text())["publication"],
                  render_node=node, input_digests={k: digests[k] for k in ("model.pt", "inputs-hip.pt", "training.json")},
                  calibration_version=2, no_pmc=args.no_pmc, start=profile["clock"](), complete=False, counters={})
    try:
        with profile["lifecycle"](out, gpu):
            profile["mark"](out, "enumerate hardware counters")
            try:
                inventory = subprocess.run([*cmd, "--entrypoint", "rocprofv3-avail", image, "info", "--pmc"],
                                           capture_output=True, text=True, timeout=90)
                listing = inventory.stdout + inventory.stderr
                result["enumerator_exit"] = inventory.returncode
            except subprocess.TimeoutExpired:
                listing = "Counter enumeration timed out."
                result["enumerator_exit"] = None
            (out / "counters.txt").write_text(listing)
            names = set(re.findall(r"^\s*Counter_Name\s*:\s*(\w+)", listing, re.M | re.I))
            if args.reuse_calibration and json.loads((args.reuse_calibration / "manifest.json").read_text()).get("calibration_version") == 2:
                reuse_calibration(args.reuse_calibration, out, result)
            else:
                profile["mark"](out, "calibrate frozen linear shapes and copy bandwidth")
                subprocess.run([*cmd, "--entrypoint", "python3", image, "/trial/profile-roofline.py", "--inside", "calibrate"], check=True)
            if result["enumerator_exit"] != 0 or not names:
                raise ValueError("Could not enumerate GPU counters. Calibration is saved. See counters.txt.")
            compute_units = json.loads((out / "calibration.json").read_text())["compute_units"]
            shapes = json.loads((out / "selected-shapes.json").read_text())
            available = {}
            for group in ("waves", *(g for g in COUNTERS if g != "waves")):
                counter = next((c for c in COUNTERS[group] if c in names), None)
                result["counters"][group] = dict(counter=counter, status="skipped" if counter else "unavailable")
                if counter:
                    available[group] = counter
            if not args.no_pmc:
                if not available:
                    raise ValueError("No requested counter is available on this device.")
                for group, counter in available.items():
                    profile["mark"](out, f"counter {counter}")
                    receipt = result["counters"][group]
                    receipt["shapes"] = []
                    for i in range(len(shapes)):
                        row = collect_counter(cmd, image, out, f"{group}-{i}", counter, compute_units, i)
                        receipt["shapes"].append(row)
                        if i == 0 and group == next(iter(available)) and row["status"] != "collected":
                            receipt["status"] = "unavailable"
                            raise ValueError(f"One-row counter smoke failed. See {group}-0/profiler.log.")
                    receipt["status"] = ("collected" if all(r["status"] == "collected" for r in receipt["shapes"])
                                         else "partial")
                if any(result["counters"][g]["status"] != "collected" for g in available):
                    raise ValueError("Missing dispatch-counter rows. See per-shape receipts.")
            result["complete"] = True
    finally:
        result["end"] = profile["clock"]()
        (out / "manifest.json").write_text(json.dumps(result, indent=2))



if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        run_inside(sys.argv[2])
    else:
        main()
