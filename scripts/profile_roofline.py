"""Warm-up metadata and bounded, seeded capacity probes outside the learner."""
from collections import Counter
import csv
import hashlib
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time


def observe(path):
    """Observe metadata only. Remove the probes before the first stack sample."""
    import torch
    import torch.nn.functional as F
    from torch.optim.optimizer import register_optimizer_step_post_hook

    counts = Counter()
    original = F.scaled_dot_product_attention

    def add(operator, x, work, **props):
        if x.numel():
            key = dict(operator=operator, shape=list(x.shape), stride=list(x.stride()),
                       dtype=str(x.dtype).split(".")[-1], grad=torch.is_grad_enabled(), input_grad=x.requires_grad,
                       flops=work, **props)
            counts[json.dumps(key, sort_keys=True)] += 1

    def record(module, inputs):
        if isinstance(module, torch.nn.Linear):
            add("projection", inputs[0], 2*inputs[0].numel()*module.out_features,
                outputs=module.out_features, bias=module.bias is not None)
        elif isinstance(module, torch.nn.LayerNorm):
            add("normalization", inputs[0], 5*inputs[0].numel(), normalized=list(module.normalized_shape))
        elif isinstance(module, torch.nn.Embedding):
            add("embedding", inputs[0], 0, outputs=module.embedding_dim, vocab=module.num_embeddings,
                weight_dtype=str(module.weight.dtype).split(".")[-1], padding_idx=module.padding_idx)

    def attention(q, k, v, *args, **kwargs):
        mask = kwargs.get("attn_mask", args[0] if args else None)
        add("attention", q, 4*q.numel()*k.size(-2), key_shape=list(k.shape), key_stride=list(k.stride()),
            value_stride=list(v.stride()), causal=kwargs.get("is_causal", args[2] if len(args)>2 else False),
            mask_shape=list(mask.shape) if mask is not None else None,
            mask_dtype=str(mask.dtype).split(".")[-1] if mask is not None else None)
        return original(q, k, v, *args, **kwargs)

    def update(optimizer, args, kwargs):
        if isinstance(optimizer, torch.optim.AdamW):
            for group in optimizer.param_groups:
                for p in group["params"]:
                    if p.grad is not None:
                        add("adamw", p, 0)

    hook = torch.nn.modules.module.register_module_forward_pre_hook(record)
    step = register_optimizer_step_post_hook(update)
    F.scaled_dot_product_attention = attention

    def finish(*_):
        hook.remove()
        step.remove()
        F.scaled_dot_product_attention = original
        rows = [dict(json.loads(key), calls=n) for key, n in counts.items()]
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(rows))
        temp.replace(path)

    signal.signal(signal.SIGUSR1, finish)


def select(rows):
    selected = []
    for op, grad in sorted({(r.get("operator", "projection"), r["grad"]) for r in rows}):
        group = [s for s in rows if s["grad"] == grad and s.get("operator", "projection") == op]
        for reason, shape in (
            ("frequent", max(group, key=lambda s: s["calls"])),
            ("work", max(group, key=lambda s: s["calls"] * (s["flops"] or math.prod(s["shape"])))),
            ("tail", min(group, key=lambda s: math.prod(s["shape"][:-1])))):
            if shape not in selected:
                if "operator" in shape:
                    shape["reason"] = reason
                selected.append(shape)
    if not selected:
        raise ValueError("No operator shapes observed during warmup")
    return selected


def trials(fn, sync, deadline, repeat=8):
    """Record host issue and end-to-end time for the same iterations."""
    if time.monotonic() >= deadline:
        return {"status":"truncated"}
    for _ in range(3):
        fn()
    sync()
    times, dispatch = [], []
    for _ in range(7):
        if time.monotonic() >= deadline:
            break
        start = time.perf_counter_ns()
        for _ in range(repeat):
            fn()
        issued = time.perf_counter_ns()
        sync()
        times.append((time.perf_counter_ns()-start)/(repeat*1e9))
        dispatch.append((issued-start)/(repeat*1e9))
    return dict(status="complete" if len(times) == 7 else "truncated", warmup=3, repetitions=len(times)*repeat,
                dispatch_s=dispatch, service_s=times, seconds=statistics.median(times) if times else None)


def replay(row, device):
    """Match tensor metadata, never replay a training example or reuse its parameters."""
    import torch
    from torch.nn import functional as F
    op = row.get("operator", "projection")
    shape = row["shape"]
    grad = row["grad"] and op != "adamw"
    dtype = getattr(torch, row.get("weight_dtype", row["dtype"]))
    params = []
    traffic = 0

    def make(dims, stride=None, *, train=False, kind=dtype):
        nonlocal traffic
        if stride is not None and (len(dims) != len(stride) or min(stride, default=0) < 0):
            raise ValueError("Invalid replay layout")
        space = 1+sum((d-1)*s for d,s in zip(dims, stride)) if stride else math.prod(dims)
        if (dims and min(dims) <= 0) or max(space, math.prod(dims)) > 32*1024**2:
            raise ValueError("Replay exceeds memory limit")
        x = (torch.empty_strided(dims, stride, device=device, dtype=kind) if stride is not None
             else torch.empty(dims, device=device, dtype=kind))
        x.fill_(.1 if x.is_floating_point() else 1)
        if train:
            params.append(x.requires_grad_())
        traffic += x.numel()*x.element_size()
        return x

    if op == "adamw":
        p = make(shape, row["stride"], train=True)
        p.grad = torch.full_like(p, .01)
        optimizer = torch.optim.AdamW([p], lr=3e-4)
        return optimizer.step, 7*traffic, params
    if op == "embedding":
        indices = make(shape, row["stride"], kind=getattr(torch, row["dtype"]) if row["dtype"] in ("int32", "int64") else torch.long)
        indices.random_(0, row["vocab"])
        w = make((row["vocab"], row["outputs"]), train=grad)
        fn = lambda: F.embedding(indices, w, row.get("padding_idx"))
        output = indices.numel()*row["outputs"]*w.element_size()
        traffic = indices.numel()*indices.element_size()+output
    else:
        x = make(shape, row["stride"], train=grad and row.get("input_grad", True))
        output = x.numel()*x.element_size()
        if op == "projection":
            w = make((row["outputs"], shape[-1]), train=grad)
            b = make((row["outputs"],), train=grad) if row["bias"] else None
            fn = lambda: F.linear(x, w, b)
            output = output//shape[-1]*row["outputs"]
        elif op == "normalization":
            dims = row.get("normalized", [shape[-1]])
            w, b = make(dims, train=grad), make(dims, train=grad)
            fn = lambda: F.layer_norm(x, dims, w, b)
        elif op == "attention":
            dims = row.get("key_shape", shape)
            k = make(dims, row.get("key_stride"), train=grad)
            v = make(dims, row.get("value_stride"), train=grad)
            mask = None
            if row.get("mask_shape"):
                mask = make(row["mask_shape"], kind=getattr(torch, row["mask_dtype"]))
                mask.fill_(True if mask.dtype == torch.bool else 0.)
            elif row.get("padding"):
                mask = torch.arange(dims[-2], device=device) < dims[-2]-row["padding"]
                mask = mask[None, :]
            fn = lambda: F.scaled_dot_product_attention(x, k, v, mask, is_causal=row.get("causal", False))
        else:
            raise ValueError("Unsupported operator")
    if not grad:
        return fn, traffic+output, params

    upstream = torch.ones_like(fn())
    def train():
        for p in params:
            p.grad = None
        fn().backward(upstream)
    return train, 2*(traffic+output), params


def bandwidth_test(hip, deadline, compute_types):
    import torch
    sync = torch.cuda.synchronize if hip else lambda: None
    size = 128 * 1024**2
    src = torch.empty(size, dtype=torch.uint8, pin_memory=hip).fill_(1)
    dst = torch.empty_like(src)
    results = []
    def probe(kind, fn, work, unit, pressure=False, dtype=None):
        trial = trials(fn, sync, deadline)
        rate = work/trial["seconds"] if trial.get("seconds") else None
        results.append(dict(trial, name=kind, work=work, unit=unit, pressure=pressure, rate=rate, dtype=dtype))
    probe("host", lambda: dst.copy_(src), 2*size, "bytes/s")
    threads = min(16, len(os.sched_getaffinity(0)))
    torch.set_num_threads(threads)
    probe("multicore", lambda: dst.copy_(src), 2*size, "bytes/s")
    torch.set_num_threads(1)
    if hip:
        host, a, b = torch.empty_like(src, pin_memory=True), src.cuda(), src.cuda()
    def run(pressure):
        if hip:
            probe("device", lambda: b.copy_(a), 2*size, "bytes/s", pressure)
            probe("h2d", lambda: a.copy_(host, non_blocking=True), size, "bytes/s", pressure)
            probe("d2h", lambda: host.copy_(a, non_blocking=True), size, "bytes/s", pressure)
        for kind in sorted(compute_types):
            n = 4096 if hip else 512
            x = torch.full((n, n), .1, device="cuda" if hip else "cpu", dtype=getattr(torch, kind))
            probe("gemm", lambda: torch.mm(x, x), 2*n**3, "operations/s", pressure, kind)
    run(False)
    competing_rate = None
    if hip and time.monotonic() < deadline:
        stop = threading.Event()
        count = 0
        def contend():
            nonlocal count
            while not stop.is_set():
                dst.copy_(src)
                count += 1
        begin = time.monotonic()
        thread = threading.Thread(target=contend)
        thread.start()
        try:
            run(True)
        finally:
            stop.set()
            thread.join()
        competing_rate = count*2*size/(time.monotonic()-begin)
    return results, competing_rate, threads

def pressure_trial(load, operation, sync, deadline, repeat, device_path):
    """Hold the replay fixed. Measure achieved load on one independent CPU thread."""
    import torch
    from profile_report import clocks

    stop, ready = threading.Event(), threading.Event()
    count = 0
    if load == "compute":
        # Small, repeatedly reused operands to favour cache-resident arithmetic.
        x = torch.full((128, 128), .1)
        y = torch.empty_like(x)
        work = 2*128**3
        def step():
            torch.mm(x, x, out=y)
    elif load == "copy":
        x = torch.ones(64*1024**2, dtype=torch.uint8)
        y = torch.empty_like(x)
        work = 2*x.numel()
        def step():
            y.copy_(x)

    def run():
        nonlocal count
        try:
            while not stop.is_set():
                step()
                count += 1
                ready.set()
        finally:
            ready.set()

    thread = None
    if load != "idle":
        thread = threading.Thread(target=run)
        thread.start()
    try:
        if thread and not ready.wait(max(0, deadline-time.monotonic())):
            return dict(status="truncated")
        before = clocks(device_path)
        initial = count
        start = time.monotonic()
        trial = trials(operation, sync, deadline, repeat)
        elapsed, steps = time.monotonic()-start, count-initial
        trial.update(before=before, after=clocks(device_path), block_s=elapsed)
        if thread:
            trial.update(load_rate=steps*work/elapsed if elapsed else 0, load_steps=steps)
            if not steps or not thread.is_alive():
                trial["status"] = "truncated"
        return trial
    finally:
        stop.set()
        if thread:
            thread.join()


def contention(shapes, device, sync, deadline, device_path):
    """Counterbalance control order for the most frequent projection of each type."""
    results = []
    for grad in (False, True):
        choices = [s for s in shapes if s["operator"] == "projection" and s["grad"] == grad
                   and s["status"] == "complete"]
        if not choices:
            results.append(dict(load="idle", grad=grad, status="unsupported"))
            continue
        row = max(choices, key=lambda r: r["calls"])
        if time.monotonic() >= deadline:
            results.append(dict(index=row["index"], load="idle", status="truncated"))
            break
        try:
            operation, _, _ = replay(row, device)
            # Target at least ~30 ms per synchronized group, with bounded work.
            repeat = max(8, min(2048, round(.03/max(1e-6, row.get("seconds", .0001)))))
            for order, load in enumerate(("idle", "compute", "copy", "copy", "compute", "idle")):
                if time.monotonic() >= deadline:
                    results.append(dict(index=row["index"], order=order, load=load, status="truncated"))
                    break
                trial = pressure_trial(load, operation, sync, deadline, repeat, device_path)
                results.append(dict(trial, index=row["index"], order=order, load=load))
            del operation
        except (ValueError, RuntimeError, MemoryError):
            results.append(dict(index=row["index"], load="idle", status="unsupported"))
    return results


def calibrate(directory, hip, requested=(), device_path=None):
    import torch
    deadline = time.monotonic()+300
    torch.manual_seed(6)
    torch.set_num_threads(1)
    device = "cuda" if hip else "cpu"
    sync = torch.cuda.synchronize if hip else lambda: None
    raw = (directory / "shapes.json").read_bytes()
    rows = json.loads(raw)
    shapes = select(rows)
    refs, pressure, threads = bandwidth_test(hip, deadline, {r.get("weight_dtype", r["dtype"]) for r in shapes})
    for i, row in enumerate(shapes):
        row["index"] = i
        try:
            if time.monotonic() >= deadline:
                row["status"] = "truncated"
                continue
            operation, traffic, params = replay(row, device)
            # Dot products have one parameter-gradient and optionally
            # one input-gradient product. Other arithmetic counts are models.
            multiplier = (2 + int(row.get("input_grad", True))) if row["grad"] else 1
            row.update(ideal_bytes=traffic, work=row["flops"]*multiplier,
                       direction="update" if row["operator"] == "adamw" else "training" if row["grad"] else "forward",
                       **trials(operation, sync, deadline))
            del operation, params
        except (ValueError, RuntimeError, MemoryError):
            row["status"] = "unsupported"
    controls = contention(shapes, device, sync, deadline, device_path) if hip else []
    counters = probe_counters(directory, requested, shapes, deadline) if hip else []
    props = torch.cuda.get_device_properties(0) if hip else None
    return dict(torch=str(torch.__version__), hip=torch.version.hip, device=props.name if hip else device,
                architecture=getattr(props, "gcnArchName", None), compute_units=getattr(props, "multi_processor_count", None),
                references=refs, controls=controls, competing_bytes_s=pressure, threads=threads, shapes=shapes, counters=counters,
                total_calls=sum(r["calls"] for r in rows), selected_calls=sum(r["calls"] for r in shapes),
                shape_digest=hashlib.sha256(raw).hexdigest(), budget_s=300, trial_timeout_s=120,
                elapsed_s=time.monotonic()+300-deadline)


def counter_values(folder, name):
    values = []
    for path in folder.rglob("*counter_collection.csv"):
        with path.open() as stream:
            for raw in csv.DictReader(stream):
                row = {k.lower(): v for k, v in raw.items() if k}
                if row.get("counter_name") == name and (row.get("dispatch_id") or "").strip().isdigit():
                    try:
                        value = float(row.get("counter_value"))
                    except (TypeError, ValueError):
                        continue
                    if math.isfinite(value) and value >= 0:
                        values.append(value)
    if not values:
        raise ValueError(f"No valid dispatch rows for {name} in {folder}")
    return values


UNITS = {"SQ_WAVES":"waves", "GRBM_GUI_ACTIVE":"cycles", "TCC_HIT":"requests",
         "TCC_MISS":"requests", "SQ_WAIT_ANY":"cycles", "FETCH_SIZE":"KiB", "WRITE_SIZE":"KiB"}


def probe_counters(directory, requested, shapes, deadline):
    results = []
    try:
        info = subprocess.check_output(["rocprofv3", "--list-avail"], cwd=directory, text=True,
                                       stderr=subprocess.STDOUT, timeout=min(20, max(.1, deadline-time.monotonic())))
        (directory / "available.txt").write_text(info)
    except (OSError, subprocess.SubprocessError):
        info = ""
    for name in dict.fromkeys([*requested, *UNITS]):
        explicit = name in requested
        record = dict(name=name, unit=UNITS.get(name, "raw"), explicit=explicit)
        if not explicit and not re.search(r"\b"+re.escape(name)+r"\b", info):
            results.append(dict(record, status="unsupported"))
            continue
        for row in shapes:
            if row["status"] != "complete":
                continue
            index = row["index"]
            trial = dict(record, index=index, status="truncated")
            results.append(trial)
            remaining = 120 if explicit else min(30, deadline-time.monotonic())
            if remaining < 1:
                break
            folder = directory / f"{name}-{index}"
            folder.mkdir()
            try:
                with (folder / "rocprof.log").open("w") as log:
                    subprocess.run(["rocprofv3", "--selected-regions", "--pmc", name, "--output-format", "csv",
                                    "--output-directory", str(folder), "--", sys.executable, __file__, json.dumps(row)],
                                   check=True, cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=remaining)
                trial.update(values=counter_values(folder, name), status="complete")
            except subprocess.TimeoutExpired:
                pass
            except (ValueError, OSError, subprocess.CalledProcessError):
                trial["status"] = "unsupported"
            if not explicit:
                break
    return results


if __name__ == "__main__":
    import ctypes
    import torch

    torch.manual_seed(6)
    operation, _, _ = replay(json.loads(sys.argv[1]), "cuda")
    for _ in range(5):
        operation()
    torch.cuda.synchronize()
    api = ctypes.CDLL("librocprofiler-sdk-roctx.so.1")
    if api.roctxProfilerResume(ctypes.c_uint64(0)):
        raise RuntimeError("Cannot resume PMC collection")
    operation()
    torch.cuda.synchronize()
    if api.roctxProfilerPause(ctypes.c_uint64(0)):
        raise RuntimeError("Cannot pause PMC collection")


def verification_traffic(window, seconds):
    """Payload bytes can overlap. Keep separate from DRAM and device counters."""
    details = window["details"]
    result = {}
    for unit in ("request_bytes", "reply_bytes", "continuation_bytes"):
        rows = [row for name, row in (details or {}).items() if name.endswith("." + unit)]
        if rows:
            result[unit] = sum(row["total"] for row in rows)
    for unit in ("spill_bytes", "page_write_bytes", "reclaimed_bytes"):
        if unit in window["counters"]:
            result[unit] = window["counters"][unit]
    return {key: dict(logical_bytes=n, bytes_per_active_second=n / seconds if seconds else None)
            for key, n in result.items()}
