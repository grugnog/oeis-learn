"""Read ordinary Linux capacity samples and summarize independent trace windows."""

from collections import Counter, defaultdict
from contextlib import closing, suppress
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import statistics
import time


def distribution(values):
    values = sorted(values)
    if values:
        return dict(n=len(values), mean=statistics.mean(values), min=values[0],
                    p50=statistics.median(values), p95=values[math.ceil(.95 * len(values)) - 1],
                    max=values[-1])


def summarize(samples):
    series = defaultdict(list)
    for sample in samples:
        for name, value in sample.items():
            if isinstance(value, (int, float)):
                series[name].append(value)
    return {k: distribution(v) for k, v in series.items()}


def footprint(state):
    sizes = Counter()
    for folder in (state, state / "history"):
        if folder.is_dir():
            for path in folder.iterdir():
                with suppress(FileNotFoundError):
                    if path.is_file():
                        size = path.stat().st_size
                        sizes["state_bytes"] += size
                        if path.name.endswith("-wal"):
                            sizes["wal_bytes"] += size
                        elif path.name.endswith(".sqlite"):
                            sizes[path.name + "_bytes"] += size
    fs = os.statvfs(state)
    return dict(sizes, free_bytes=fs.f_bavail * fs.f_frsize)


def process(pid):
    root = Path("/proc") / str(pid)
    # stat field 2 may contain spaces and parentheses. Index 0 here is field 3.
    fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
    counts = dict(cpu_s=(int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
                  major_faults=int(fields[9]))
    with suppress(OSError, ValueError):
        for line in (root / "io").read_text().splitlines():
            key, value = line.split()
            if key in ("read_bytes:", "write_bytes:", "rchar:", "wchar:"):
                counts[key[:-1]] = int(value)
    with suppress(OSError, ValueError, IndexError):
        running, waiting, *_ = (root / "schedstat").read_text().split()
        counts.update(main_run_s=int(running) / 1e9, main_runnable_s=int(waiting) / 1e9)
    return fields[19], int(fields[21]) * os.sysconf("SC_PAGE_SIZE"), int(fields[17]), counts


def capacity(device):
    metrics = {}
    cgroup = Path("/sys/fs/cgroup")
    for name in ("memory.current", "memory.max", "memory.peak", "memory.swap.current"):
        with suppress(OSError, ValueError):
            metrics[name] = int((cgroup / name).read_text())
    with suppress(OSError, ValueError):
        for key, value in map(str.split, (cgroup / "cpu.stat").read_text().splitlines()):
            metrics[f"cgroup_{key}"] = int(value)
    with suppress(OSError, ValueError):
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.split(":")[0] in ("MemAvailable", "MemTotal", "Dirty", "Writeback", "SwapFree"):
                metrics[line.split(":")[0] + "_bytes"] = int(line.split()[1]) * 1024
    for kind in ("cpu", "memory", "io"):
        with suppress(OSError, ValueError, IndexError):
            for line in Path("/proc/pressure", kind).read_text().splitlines():
                metrics[f"{kind}_{line.split()[0]}_avg10"] = float(line.split()[1].split("=")[1])
    if device:
        for name in ("gpu_busy_percent", "mem_busy_percent", "mem_info_vram_used", "mem_info_vram_total",
                     "mem_info_gtt_used", "mem_info_gtt_total"):
            with suppress(OSError, ValueError):
                metrics[name] = int((device / name).read_text())
        for hwmon in (device / "hwmon").glob("hwmon*"):
            for name in ("power1_average", "power1_input", "power1_cap", "temp1_input", "temp2_input",
                         "freq1_input", "freq2_input", "fan1_input"):
                with suppress(OSError, ValueError):
                    metrics[name] = int((hwmon / name).read_text())
    return metrics


def disks():
    """Whole-device counters. Partitions and stacked devices must never be added together."""
    result = {}
    with suppress(OSError):
        for line in Path("/proc/diskstats").read_text().splitlines():
            fields = line.split()
            name = fields[2]
            if name.startswith(("loop", "ram")) or (Path("/sys/class/block") / name / "partition").exists():
                continue
            result[name] = dict(read_sectors=int(fields[5]), write_sectors=int(fields[9]),
                                busy_ms=int(fields[12]), weighted_ms=int(fields[13]))
    return result


def thread_state(roles):
    """Two or more samples during a long gap can distinguish running from sleeping."""
    threads = {}
    for pid in roles:
        for task in (Path("/proc") / pid / "task").glob("[0-9]*"):
            with suppress(OSError, ValueError, IndexError):
                fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
                threads[f"{pid}/{task.name}"] = dict(state=fields[0], name=(task / "comm").read_text().strip(),
                                                     cpu_ticks=int(fields[11]) + int(fields[12]),
                                                     start=fields[19], wait=(task / "wchan").read_text().strip())
    return threads


class Samples:
    """Keep the raw per-PID evidence. Count deltas only across identical process lifetimes."""

    def __init__(self, stream, state, render):
        self.stream, self.state = stream, state
        self.device = Path("/sys/class/drm") / Path(render).name / "device" if render else None
        self.previous = {}
        self.clock = self.host = self.stage = None
        self.rows = defaultdict(list)

    def take(self, stage, roles, gap):
        now = time.monotonic_ns()
        metrics = capacity(self.device) | footprint(self.state)
        cpus = {row[0]: list(map(int, row[1:9])) for row in map(str.split, Path("/proc/stat").read_text().splitlines())
                if row and row[0].startswith("cpu")}
        ticks = cpus["cpu"]
        host = sum(ticks), ticks[3], ticks[4]
        tick = self.stage == stage and host[0] > self.host[0]
        if tick:
            idle = 100 * (host[1] - self.host[1]) / (host[0] - self.host[0])
            metrics["host_iowait_pct"] = 100 * (host[2] - self.host[2]) / (host[0] - self.host[0])
            metrics["host_busy_pct"] = 100 - idle - metrics["host_iowait_pct"]
        processes, sums = {}, Counter()
        for pid, role in roles.items():
            try:
                start, rss, threads, counts = process(pid)
            except (OSError, ValueError, IndexError):
                continue  # Worker exited between reports.
            key = f"{pid}/{start}"
            processes[key] = dict(role=role, rss=rss, threads=threads, **counts)
            sums["rss_sum_bytes"] += rss
            sums[f"{role}.rss_sum_bytes"] += rss
            if tick and key in self.previous:
                elapsed = (now - self.clock) / 1e9
                for name, value in counts.items():
                    prior = self.previous[key].get(name)
                    if prior is not None and prior <= value:
                        rate = "cores" if name == "cpu_s" else name + "_per_s"
                        sums[rate] += (value - prior) / elapsed
                        sums[f"{role}.{rate}"] += (value - prior) / elapsed
        metrics.update(sums)
        self.rows[stage].append(metrics)
        print(json.dumps(dict(monotonic_ns=now, unix_ns=time.time_ns(), stage=stage, report_gap_s=gap,
                              metrics=metrics, processes=processes, cpu_ticks=cpus, disks=disks(),
                              threads=thread_state(roles) if gap >= 10 else None)),
              file=self.stream, flush=True)
        self.host, self.clock, self.stage, self.previous = host, now, stage, processes


def delta(a, b):
    return {k: v - a.get(k, 0) for k, v in b.items() if a.get(k, 0) != v}


def phases(a, b, key):
    return {k: [x-y for x, y in zip(v, a[key].get(k, [0, 0]))] for k, v in b[key].items()}


def training(rows):
    from oeis_learn.discovery_windows import benchmark_window, failure_window, occupancy_window

    first, last = rows[0], rows[-1]
    result = benchmark_window(first, last)
    if len(segment(rows)) > 1:
        raise ValueError("discontinuous measurement window")
    result["balance"] = work_balance(first, last)
    result["endpoints"] = [endpoint(first), endpoint(last)]
    result["catalog_cost"] = delta(first.get("catalog_cost", {}), last.get("catalog_cost", {}))
    result["worker_failure_causes"] = {k: v for k, v in failure_window(first, last).items() if v}
    result["occupancy"] = occupancy_window(first, last)
    result["training_metrics"] = delta(first["training_metrics"], last["training_metrics"])
    result["tested_signatures"] = delta(first["tested_signatures"], last["tested_signatures"])
    result["decoder_steps"] = last["decoder_steps"] - first["decoder_steps"]
    result["tokens_per_decoder_step"] = (result["decoded_tokens"] / result["decoder_steps"]
                                         if result["decoder_steps"] else None)
    a, b = first["proposal_deferral_depths"], last["proposal_deferral_depths"]
    if count := b["samples"] - a["samples"]:
        result["mean_pending_when_deferred"] = {k: (v-a["totals"][k])/count for k, v in b["totals"].items()}
    result["wait_pct"] = 100 * result["proposal_deferral_seconds"] / result["active_seconds"] if result["active_seconds"] else None
    result["queued"] = summarize(r["queued_by_stage"] for r in rows)
    result["pending"] = summarize(r["pending_by_stage"] for r in rows)
    result["settings"] = last["settings_history"][-1]
    result["scaling"] = first.get("worker_scaling")
    result["timeline"] = []
    for a, b in zip(rows, rows[1:]):
        w = benchmark_window(a, b)
        result["timeline"].append(dict(start_ns=a["monotonic_ns"], end_ns=b["monotonic_ns"],
                                       proposals_s=w["proposals_per_second"], steps_s=w["steps_per_second"],
                                       waits_s=w["proposal_deferral_seconds"], saves_s=w["save_stalls"],
                                       queued=b["queued_by_stage"], failures=w["worker_failures"],
                                       pending=b["pending_by_stage"], submissions=w["proposals"],
                                       updates=w["optimizer_steps"], tokens=w["decoded_tokens"],
                                       phase_ns=phases(a["coordinator_timing"], b["coordinator_timing"], "phase_ns")
                                       if "coordinator_timing" in a and "coordinator_timing" in b else {},
                                       occupancy=occupancy_window(a, b)))
    if "coordinator_timing" in last:
        a, b = first["coordinator_timing"], last["coordinator_timing"]
        for key in ("phase_ns", "input_gap_phase_ns"):
            result[key] = phases(a, b, key)
        result["input_gaps"] = b["input_gaps"] - a["input_gaps"]
        result["counters"] = delta(a["counters"], b["counters"])
        result["calls"] = {
            name: histogram_delta(a.get("calls", {}).get(name, {}).get("bins", [0]*64), hist["bins"])
            for name, hist in b.get("calls", {}).items()}
        for k in ("gc_generation_ns", "gc_main_ns"):
            if k in a and k in b:
                result[k] = phases(a, b, k)
        result["startup"] = dict(phase_ns=a["phase_ns"], session_start_ns=a.get("session_start_ns"),
                                 first_update_ns=b.get("first_update_ns"))
        result["residual_ns"] = round(result["active_seconds"]*1e9)-sum(t[0] for t in result["phase_ns"].values())
        result["publications"] = [p for p in b.get("publications", []) if p["end_ns"] >= first["monotonic_ns"]]
        result["updates"] = list({u["batch"]: u for r in rows for u in r["coordinator_timing"].get("updates", [])
                                  if u["end_ns"] >= first["monotonic_ns"]}.values())
        result["pauses"] = [r["coordinator_timing"]["longest_input_gap"] for r in rows[1:]
                            if r["coordinator_timing"].get("longest_input_gap")]
        result["gap_open"] = b.get("gap_open")
        result["full_gc"] = delta(a["full_gc"], b["full_gc"])
    if "worker_handoffs" in last:
        a, b = first["worker_handoffs"], last["worker_handoffs"]
        # Pool snapshots include warmup. Difference cumulative worker-seconds for this split.
        pools = {}
        for name, right in b["pools"].items():
            left = a["pools"][name]
            capacity = (right["seconds"] - left["seconds"]) * last[name + "_workers"]
            pools[name] = dict(service_fraction=(right["busy_worker_s"] - left["busy_worker_s"]) / capacity,
                               assigned_fraction=(right["assigned_worker_s"] - left["assigned_worker_s"]) / capacity,
                               completed=right["completed"] - left["completed"])
        result["delays"] = delays(a, b) if "histograms" in a and "histograms" in b else {}
        result["handoffs"] = dict(counts=delta(a["counts"], b["counts"]), pools=pools,
                                  trailing_pools=b["pools"], trailing_direct_p95_ms=b["direct_p95_ms"])
    return result


def stacks(path, roles):
    data = json.loads(path.read_text())
    frames = data["shared"]["frames"]
    counts, leaves = Counter(), defaultdict(Counter)
    for profile in data["profiles"]:
        name = profile.get("name", "?")
        match = re.search(r"Process (\d+) Thread (\d+)", name)
        role = "other"
        if match:
            pid, tid = match.groups()
            role = roles.get(pid, role) if pid == tid else "background"
        for sample in profile["samples"]:
            if sample:
                frame = frames[sample[-1]]
                leaves[role][frame["name"], frame.get("file"), frame.get("line")] += 1
                counts[name] += 1
    if not leaves:
        raise ValueError("Empty Python trace")
    return dict(thread_samples=sum(counts.values()), by_thread=counts,
                top_leaves={k: v.most_common(20) for k, v in leaves.items()})


def union_ns(intervals, gaps=None):
    total = end = 0
    for left, right in sorted(intervals):
        if right < left:
            raise ValueError("Negative ROCm interval")
        if gaps is not None and end and left > end:
            gaps.append((left - end, end, left))
        total += max(0, right - max(left, end))
        end = max(right, end)
    return total


def rocm(directory, window=None):
    kernels, copies, calls, gaps = [], [], [], []
    names, api_names, payloads = Counter(), Counter(), Counter()
    api = markers = 0
    for path in directory.rglob("*_results.db"):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            api += db.execute("""
                SELECT count(*) FROM rocpd_event e JOIN rocpd_string c ON c.id=e.category_id AND c.guid=e.guid
                WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT'
            """).fetchone()[0]
            for name, start, end in db.execute("""
                SELECT n.string, r.start, r.end
                FROM rocpd_region r JOIN rocpd_string n ON n.id=r.name_id AND n.guid=r.guid
                LEFT JOIN rocpd_event e ON e.id=r.event_id AND e.guid=r.guid
                LEFT JOIN rocpd_string c ON c.id=e.category_id AND c.guid=e.guid
                WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT' OR n.string GLOB 'oeis.*'
            """):
                if name.startswith("oeis."):
                    markers += 1
                else:
                    calls.append((start, end))
                    api_names[name] += end - start
            for name, start, end in db.execute("""
                SELECT coalesce(k.display_name, k.kernel_name, '<unnamed>'), d.start, d.end
                FROM rocpd_kernel_dispatch d LEFT JOIN rocpd_info_kernel_symbol k
                ON k.id=d.kernel_id AND k.guid=d.guid
            """):
                kernels.append((start, end))
                names[name] += end - start
            for name, start, end, size in db.execute("""
                SELECT s.string, m.start, m.end, m.size FROM rocpd_memory_copy m
                JOIN rocpd_string s ON s.id=m.name_id AND s.guid=m.guid
            """):
                copies.append((start, end))
                payloads[name] += size
    kernel_ns = union_ns(kernels)
    if not api or not kernel_ns:
        raise ValueError("Missing HIP API calls or GPU dispatches")
    busy, copy_ns, api_ns = union_ns(kernels + copies, gaps), union_ns(copies), union_ns(calls)
    result = dict(hip_api=api, api_regions=len(calls), api_ns=api_ns, markers=markers,
                  kernels=len(kernels), copies=len(copies),
                  copy_bytes=payloads, kernel_ns=kernel_ns, copy_ns=copy_ns, busy_ns=busy,
                  overlap_ns=kernel_ns+copy_ns-busy, api_device_overlap_ns=api_ns+busy-union_ns(kernels+copies+calls),
                  kernel_duration_ns=distribution(b-a for a, b in kernels),
                  gap_ns=distribution(g[0] for g in gaps), longest_gaps_ns=sorted(gaps, reverse=True)[:20],
                  top_kernels_by_summed_ns=names.most_common(20), top_api_by_summed_ns=api_names.most_common(20))
    if window:
        duration = window["end_ns"] - window["start_ns"]
        span = max(b for a, b in kernels + copies) - min(a for a, b in kernels + copies)
        if span > duration * 1.05:
            raise ValueError("GPU activity extends beyond the gated trace")
        result["busy_fraction"] = busy / duration
    return result


def review(summary):
    """A screening report. Keep attribution in each pass on its own clock."""
    results = summary["results"]
    lines = ["# Training profile", "", f"Checkout {summary['revision']}"]
    for kind, reason in summary["errors"].items():
        lines.append(f"- **Incomplete {kind}** — {reason}")
    if len({tuple(r["split"]) for r in results.values()}) > 1:
        lines += ["", "**Worker splits differ between passes.** Compare queue and stack evidence within each pass."]
    for kind in summary["modes"]:
        if kind not in results:
            continue
        data = results[kind]
        lines.extend(["", f"## {kind.capitalize()} pass", "",
                      f"G{data['before']['generation']} to disposable G{data['after']['generation']}. "
                      f"Fast/solver/check {'/'.join(map(str, data['split']))}. "
                      f"Copy {data['prepare_s']:.1f}s, launch to first live report {data['first_live_s']:.1f}s, "
                      f"warmup {data['warmup_s']:.1f}s, stop through exit {data['stop_to_exit_s']:.1f}s."])
        w = data.get("training")
        if kind == "system":
            lines += ["", f"**{w['proposals_per_second']:.2f} proposals/s, {w['steps_per_second']:.3f} steps/s, "
                      f"{w['tokens_per_second']:.1f} tokens/s** over {w['active_seconds']:.1f} active seconds. "
                      f"Save stalls {w['save_stalls']:.2f}s. Proposal waits {w['wait_pct']:.1f}%. "
                      f"{w['worker_failures']} new worker failures.",
                      "", f"Effective CPU capacity {data['cpu_capacity']} cores. GPU readings cover the whole device.",
                      "", "| Resource | Mean | p95 | Peak |", "|---|---:|---:|---:|"]
            stats = data["resources"].get("measure", {})
            for key in ("cores", "coordinator.cores", "fast.cores", "solver.cores", "check.cores",
                        "gpu_busy_percent", "mem_busy_percent", "mem_info_vram_used", "rss_sum_bytes",
                        "read_bytes_per_s", "write_bytes_per_s", "host_iowait_pct", "memory_some_avg10", "wal_bytes"):
                v = stats.get(key)
                if v:
                    lines.append(f"| {key} | {v['mean']:.3g} | {v['p95']:.3g} | {v['max']:.3g} |")
            if data["device"] == "hip" and "gpu_busy_percent" not in stats:
                lines += ["", "GPU busy telemetry unavailable. Check the render node and sysfs permissions."]
            if w["worker_failure_causes"]:
                lines += ["", "New worker outcomes by cause", ""] + [
                    f"- {name} — {count}" for name, count in w["worker_failure_causes"].items()]
            if w["occupancy"]:
                lines += ["", "Share of available worker time during measurement",
                          "", "| Pool | Assigned | In service |", "|---|---:|---:|"]
                for name, pool in w["occupancy"].items():
                    service = f"{pool['service']:.1%}" if pool["service"] is not None else "—"
                    lines.append(f"| {name} | {pool['assigned']:.1%} | {service} |")
            lines += ["", "Peak sampled waiting jobs by stage", ""] + [
                f"- {name} — {v['max']}" for name, v in w["queued"].items()]
        if kind == "python":
            lines += ["", "Coordinator time in the instrumented pass. The last column assumes that halving "
                      "that phase shortens the critical path by the entire saving. Overlap can erase the gain.",
                      "", "| Phase | Wall s | Main CPU s | Time in input gaps (s) | Conditional speedup |",
                      "|---|---:|---:|---:|---:|"]
            for phase, (wall, cpu) in sorted(w["phase_ns"].items(), key=lambda p: -p[1][0]):
                if wall:
                    gap = w["input_gap_phase_ns"].get(phase, [0])[0]
                    speedup = 1 / (1 - .5 * min(1, wall / (w["active_seconds"] * 1e9)))
                    lines.append(f"| {phase} | {wall/1e9:.4f} | {cpu/1e9:.4f} | {gap/1e9:.4f} | {speedup:.3f}× |")
            if handoffs := w.get("handoffs"):
                lines += ["", "| Pool | Service / slot time | Assigned / slot time | Completed |",
                          "|---|---:|---:|---:|"]
                for pool, values in handoffs["pools"].items():
                    lines.append(f"| {pool} | {values['service_fraction']:.1%} | "
                                 f"{values['assigned_fraction']:.1%} | {values['completed']} |")
            if stacks_data := data.get("python"):
                lines += ["", "Most sampled leaves include idle time. Counts are per group of threads.", ""]
                for role, leaves in stacks_data["top_leaves"].items():
                    top = ", ".join(f"{name} ({n})" for (name, _, _), n in leaves[:3])
                    lines.append(f"- {role} — {top}")
            if roof := data.get("roofline"):
                lines += ["", "Isolated warmed projections. The roof uses ideal traffic and measured copy and GEMM "
                          "references. Cache reuse or a weak reference can put a shape above 100%.",
                          "", "| Input → width | Calls in warmup | FLOP/B | µs | % of reference |",
                          "|---|---:|---:|---:|---:|"]
                for s in roof["projections"]:
                    lines.append(f"| {s['shape']} → {s['outputs']} | {s['calls']} | {s['flop_per_byte']:.2f} | "
                                 f"{1e6*s['seconds']:.2f} | {100*s['fraction_of_reference']:.2f} |")
        if gpu := data.get("gpu"):
            lines += ["", f"{gpu['kernels']} dispatches, {gpu['hip_api']} HIP calls, {gpu['copies']} copies. "
                      f"Union of kernel and copy intervals covers {gpu['busy_fraction']:.1%} of the gate. "
                      f"Copy and kernel overlap {gpu['overlap_ns']/1e6:.2f} ms. "
                      f"HIP API and device overlap {gpu['api_device_overlap_ns']/1e6:.2f} ms. "
                      "Summed kernel durations can exceed wall time.",
                      "", "| Kernel | Summed ms |", "|---|---:|"]
            for name, ns in gpu["top_kernels_by_summed_ns"]:
                lines.append(f"| {name.replace('|', '/')} | {ns/1e6:.3f} |")
    return "\n".join(lines) + "\n"


def clip(interval, bounds):
    start, end = interval
    if end < start or bounds[1] < bounds[0]:
        raise ValueError("Negative interval")
    left, right = max(start, bounds[0]), min(end, bounds[1])
    return (left, right) if left < right else None


def clock_fit(points):
    """Map instrument ns to host monotonic ns using bracketed marker midpoints."""
    if len(points) < 3 or any(lo > hi for _, lo, hi in points):
        raise ValueError("Missing clock anchors")
    times = [x for x, _, _ in points]
    mids = [(lo + hi) // 2 for _, lo, hi in points]
    if any(a >= b for seq in (times, mids) for a, b in zip(seq, seq[1:])):
        raise ValueError("Non-monotonic anchors")
    scale = (mids[-1]-mids[0]) / (times[-1]-times[0])
    offset = mids[0] - scale*times[0]
    error = max(abs(scale*x + offset-y) for x, y in zip(times, mids))
    width = max(hi-lo for _, lo, hi in points)
    if abs(scale-1) > .01 or error > width + 1000:
        raise ValueError("Clock drift or marker residual outside coverage")
    return dict(scale=scale, offset_ns=offset, residual_ns=error, uncertainty_ns=math.ceil(width+error+1),
                anchors=points, unit="ns", source="monotonic")


def ratio(numerator, denominator, unit):
    valid = numerator is not None and denominator is not None and denominator > 0
    return dict(numerator=numerator, denominator=denominator, unit=unit,
                value=numerator/denominator if valid else None,
                reason=None if valid else "zero denominator" if denominator == 0 else "unavailable")


def histogram_delta(before, after, censored=0):
    counts = [b-a for a, b in zip(before, after, strict=True)]
    if not counts or min(counts) < 0 or censored < 0:
        raise ValueError("Histogram reset")
    n = sum(counts)
    result = dict(n=n, counts=counts, censored=censored, overflow=counts[-1])
    for p in (50, 95, 99):
        rank = (n*p + 99)//100
        bounds = None
        for i, count in enumerate(counts):
            rank -= count
            if n and rank <= 0:
                bounds = [1 + 2**(i-1) if i else 0, 2**i if i < len(counts)-1 else None]
                break
        result[f"p{p}_ns"] = bounds
    return result

def segment(rows):
    """Split on changed settings, discovery period, or a counter reset."""
    from oeis_learn.discovery_windows import benchmark_window
    groups = []
    for row in rows:
        if groups:
            try:
                benchmark_window(groups[-1][-1], row)
                groups[-1].append(row)
                continue
            except ValueError:
                pass
        groups.append([row])
    return groups


def work_balance(a, b):
    flow = delta(a.get("profile_flow", {}), b.get("profile_flow", {}))
    stages = {}
    for name in a["pending_by_stage"].keys() | b["pending_by_stage"].keys():
        record = dict(opening=a["pending_by_stage"].get(name, 0), closing=b["pending_by_stage"].get(name, 0))
        for key in ("entered", "exited", "attempts", "completed", "failed", "lost", "timeout",
                    "requeued", "published", "service_ns"):
            record[key] = flow.get(name+"."+key, 0)
        if "profile_flow" in a and "profile_flow" in b:
            record["residual"] = record["opening"] + record["entered"] - record["exited"] - record["closing"]
            record["ns_per_receipt"] = (record["service_ns"]/record["exited"] if record["exited"] else None)
        else:
            record["residual"] = None
        stages[name] = record
    left, right = (row["proposal_sources"] for row in (a, b))
    submitted = {s: v["submitted"] - left.get(s, {}).get("submitted", 0) for s, v in right.items()}
    return dict(submitted=submitted, stages=stages, flow=flow)


def endpoint(row):
    return dict(active_seconds=row["discovery_clock"]["active_seconds"],
                save_stalls=row["discovery_clock"]["save_stalls"],
                generation=row["save_generation"], decoded_tokens=row["decoded_tokens"],
                optimizer_steps=row["training_metrics"]["optimizer_steps"],
                submitted={s: v["submitted"] for s, v in row["proposal_sources"].items()},
                events=row["discovery_events"])


def delays(a, b):
    result = {}
    for k, hist in b["histograms"].items():
        before = a["histograms"].get(k, {})
        bins = [hist.get(str(i), 0) - before.get(str(i), 0) for i in range(64)]
        if min(bins) < 0:
            continue
        n = sum(bins)
        if n:
            bucket = dict(n=n)
            for p in (50, 95, 99):
                i = next(i for i in range(64) if sum(bins[:i+1])*100 >= p*n)
                bucket[f"p{p}"] = [i, i] if k.endswith("_items") else [
                    1 << (i-1) if i else 0, (1 << i)-1 if i < 63 else None]
            result[k] = bucket
    return result
