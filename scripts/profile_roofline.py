"""Device references and an ideal-traffic Roofline for observed linear layers."""

from collections import Counter
import csv
import json
import math
import signal
import subprocess
import sys
import time


def observe(path):
    """Collect shapes during Python warmup only. Detach before sampling stacks."""
    import torch

    counts = Counter()

    def record(module, inputs):
        if isinstance(module, torch.nn.Linear):
            x = inputs[0]
            counts[tuple(x.shape), tuple(x.stride()), module.out_features, module.bias is not None,
                   str(x.dtype).split(".")[-1], torch.is_grad_enabled()] += 1

    hook = torch.nn.modules.module.register_module_forward_pre_hook(record)

    def finish(*_):
        hook.remove()
        rows = [dict(shape=shape, stride=stride, outputs=n, bias=bias, dtype=dtype, grad=grad,
                     calls=calls, flops=2 * math.prod(shape) * n)
                for (shape, stride, n, bias, dtype, grad), calls in counts.items() if math.prod(shape)]
        path.write_text(json.dumps(rows))

    signal.signal(signal.SIGUSR1, finish)


def select(rows):
    selected = []
    for grad in (False, True):
        group = [s for s in rows if s["grad"] == grad]
        if group:
            for shape in (max(group, key=lambda s: s["calls"]),
                          max(group, key=lambda s: s["calls"] * s["flops"]),
                          min(group, key=lambda s: math.prod(s["shape"][:-1]))):
                if shape not in selected:
                    selected.append(shape)
    if not selected:
        raise ValueError("No linear projections observed during warmup")
    return selected


def measure(fn, sync):
    for _ in range(3):
        fn()
    sync()
    begin = time.perf_counter()
    calls = 0
    while True:
        for _ in range(8):
            fn()
        sync()
        calls += 8
        elapsed = time.perf_counter() - begin
        if elapsed >= .15:
            return elapsed / calls


def projection(row, device):
    import torch

    dtype = getattr(torch, row["dtype"])
    x = torch.empty_strided(row["shape"], row["stride"], device=device, dtype=dtype).fill_(.1)
    w = x.new_full((row["outputs"], row["shape"][-1]), .2)
    b = w.new_zeros(w.shape[0]) if row["bias"] else None
    items = x.numel() + w.numel() + math.prod(x.shape[:-1]) * w.shape[0] + (b.numel() if b is not None else 0)
    return lambda: torch.nn.functional.linear(x, w, b), items * x.element_size()


def bandwidth_test(hip):
    import torch

    # Working sets larger than typical caches. Copies count both reads and writes.
    size = 128 * 1024**2
    host = torch.empty(size, dtype=torch.uint8, pin_memory=hip).fill_(1)
    other = torch.empty_like(host)
    bandwidth = dict(host=2 * size / measure(lambda: other.copy_(host), lambda: None))
    if hip:
        a, b = host.cuda(), host.cuda()
        sync = torch.cuda.synchronize
        bandwidth.update(device=2 * size / measure(lambda: b.copy_(a), sync),
                         h2d=size / measure(lambda: a.copy_(host, non_blocking=True), sync),
                         d2h=size / measure(lambda: host.copy_(a, non_blocking=True), sync))
    return bandwidth


def calibrate(directory, hip):
    import torch

    torch.set_num_threads(1)
    device = "cuda" if hip else "cpu"
    sync = torch.cuda.synchronize if hip else lambda: None
    shapes = select(json.loads((directory / "shapes.json").read_text()))
    bandwidth = bandwidth_test(hip)
    compute = {}
    for row in shapes:
        kind = row["dtype"]
        if kind not in compute:
            n = 4096 if hip else 512
            a = torch.full((n, n), .1, device=device, dtype=getattr(torch, kind))
            b = torch.full_like(a, .2)
            compute[kind] = 2*n**3 / measure(lambda: torch.mm(a, b), sync)
        operation, traffic = projection(row, device)
        elapsed = measure(operation, sync)
        intensity = row["flops"] / traffic
        roof = min(compute[kind], intensity * bandwidth["device" if hip else "host"])
        rate = row["flops"] / elapsed
        row.update(ideal_bytes=traffic, flop_per_byte=intensity, seconds=elapsed,
                   flop_s=rate, reference_roof_flop_s=roof, fraction_of_reference=rate / roof)
    props = torch.cuda.get_device_properties(0) if hip else None
    return dict(torch=str(torch.__version__), hip=torch.version.hip, device=props.name if hip else device,
                architecture=getattr(props, "gcnArchName", None), compute_units=getattr(props, "multi_processor_count", None),
                bytes_s=bandwidth, gemm_flop_s=compute, projections=shapes)


def counter_values(folder, name):
    values = []
    for path in folder.rglob("*counter_collection.csv"):
        with path.open() as stream:
            for raw in csv.DictReader(stream):
                row = {k.lower(): v for k, v in raw.items() if k}
                if row.get("counter_name") == name and (row.get("dispatch_id") or "").strip():
                    try:
                        value = float(row.get("counter_value"))
                    except (TypeError, ValueError):
                        continue
                    if math.isfinite(value):
                        values.append(value)
    if not values:
        raise ValueError(f"No valid dispatch rows for {name} in {folder}")
    return values


def counters(directory, names, shapes):
    for name in names:
        for i, shape in enumerate(shapes):
            folder = directory / f"{name}-{i}"
            folder.mkdir()
            with (folder / "rocprof.log").open("w") as log:
                subprocess.run(["rocprofv3", "--selected-regions", "--pmc", name, "--output-format", "csv",
                                "--output-directory", str(folder), "--", sys.executable, __file__, json.dumps(shape)],
                               check=True, cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=120)
            shape.setdefault("dispatch_counters", {})[name] = counter_values(folder, name)


if __name__ == "__main__":
    # An optional PMC replay isolates one warmed projection from all reference benchmarks.
    import ctypes
    import torch

    operation, _ = projection(json.loads(sys.argv[1]), "cuda")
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
