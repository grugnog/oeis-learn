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
                  major_faults=int(fields[9]), minor_faults=int(fields[7]))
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
    for root, prefix in ((Path("/proc/vmstat"), "host"), (cgroup / "memory.stat", "cgroup")):
        with suppress(OSError, ValueError):
            for key, value in map(str.split, root.read_text().splitlines()):
                if key.startswith(("pgscan", "pgsteal", "pgmajfault", "pswp", "workingset_refault")):
                    metrics[f"{prefix}_{key}"] = int(value)
    for kind in ("cpu", "memory", "io"):
        with suppress(OSError, ValueError, IndexError):
            for line in (cgroup / f"{kind}.pressure").read_text().splitlines():
                metrics[f"cgroup_{kind}_{line.split()[0]}_us"] = int(line.split()[-1].split("=")[1])
    if device:
        for name in ("gpu_busy_percent", "mem_busy_percent", "mem_info_vram_used", "mem_info_vram_total",
                     "mem_info_gtt_used", "mem_info_gtt_total"):
            with suppress(OSError, ValueError):
                metrics[name] = int((device / name).read_text())
        for hwmon in (device / "hwmon").glob("hwmon*"):
            for name in ("power1_average", "power1_input", "power1_cap", "temp1_input", "temp2_input",
                         "freq1_input", "freq2_input", "fan1_input", "temp1_crit", "temp2_crit"):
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
            if any((Path("/sys/class/block") / name / "slaves").glob("*")):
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
                                                     start=fields[19], role=roles[pid])
                row = threads[f"{pid}/{task.name}"]
                running, waiting, *_ = (task / "schedstat").read_text().split()
                row.update(running_ns=int(running), runnable_ns=int(waiting))
                row["wait"] = (task / "wchan").read_text().strip()
    return threads


class Samples:
    """Keep the raw per-PID evidence. Count deltas only across identical process lifetimes."""

    def __init__(self, stream, state, render):
        self.stream, self.state = stream, state
        self.device = Path("/sys/class/drm") / Path(render).name / "device" if render else None
        self.previous = {}
        self.threads = {}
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
            with suppress(OSError, ValueError, IndexError):
                for line in (Path("/proc") / pid / "smaps_rollup").read_text().splitlines():
                    field = line.split(":")[0]
                    if field in ("Pss", "Private_Clean", "Private_Dirty", "Shared_Clean", "Shared_Dirty"):
                        key_bytes = field.split("_")[0].lower()+"_bytes"
                        count = int(line.split()[1])*1024
                        sums[key_bytes] += count
                        processes[key][key_bytes] = processes[key].get(key_bytes, 0)+count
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
        snapshot = thread_state(roles)
        if tick:
            for identity, row in snapshot.items():
                previous = self.threads.get(identity)
                interval = scheduler(previous, row, now-self.clock) if previous else None
                if interval is None:
                    sums["unclassified_threads"] += 1
                    continue
                for key, value in interval.items():
                    sums[row["role"]+"."+key] += value
            sums["missing_threads"] = len(self.threads.keys() - snapshot.keys())
            sums["other_host_cores_estimate"] = max(0, (len(cpus)-1)*metrics["host_busy_pct"]/100 - sums["cores"])
        self.threads = snapshot
        metrics.update(sums)
        self.rows[stage].append(metrics)
        print(json.dumps(dict(monotonic_ns=now, unix_ns=time.time_ns(), stage=stage, report_gap_s=gap,
                              metrics=metrics, processes=processes, cpu_ticks=cpus, disks=disks(),
                              threads=snapshot if self.clock is not None else None)),
              file=self.stream, flush=True)
        self.host, self.clock, self.stage, self.previous = host, now, stage, processes


def delta(a, b):
    return {k: v - a.get(k, 0) for k, v in b.items() if a.get(k, 0) != v}


def phases(a, b, key):
    return {k: [x-y for x, y in zip(v, a[key].get(k, [0, 0]))] for k, v in b[key].items()}


def training(rows, *, windows=None):
    if windows is None:
        from oeis_learn import discovery_windows as windows
    benchmark_window, failure_window = windows.benchmark_window, windows.failure_window
    occupancy_window = windows.occupancy_window

    groups = segment(rows, benchmark_window)
    if not groups:
        raise ValueError("Empty measurement window")
    # Keep discontinuities explicit. Never bridge a reset or a resize.
    rows = max(groups, key=lambda g: g[-1]["monotonic_ns"]-g[0]["monotonic_ns"])
    first, last = rows[0], rows[-1]
    result = benchmark_window(first, last)
    result["segments"] = [dict(start_ns=g[0]["monotonic_ns"], end_ns=g[-1]["monotonic_ns"],
                               reports=len(g), selected=g is rows) for g in groups]
    result["writer"] = last.get("model_writer", {})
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
        for dest, field, identity in (("gc", "recent_gc", "start_ns"), ("proposals_seen", "proposals", "cursor")):
            result[dest] = list({p[identity]: p for row in rows for p in row["coordinator_timing"].get(field, [])
                                if p.get("end_ns", p.get("submitted_ns", 0)) >= first["monotonic_ns"]}.values())
        result["full_gc"] = delta(a["full_gc"], b["full_gc"])
    if "worker_handoffs" in last:
        a, b = first["worker_handoffs"], last["worker_handoffs"]
        # Pool snapshots include warmup. Difference cumulative worker-seconds for this split.
        pools = {}
        for name, right in b["pools"].items():
            left = a["pools"][name]
            capacity = (right["seconds"] - left["seconds"]) * last[name + "_workers"]
            served = right["busy_worker_s"] - left["busy_worker_s"]
            assigned = right["assigned_worker_s"] - left["assigned_worker_s"]
            pools[name] = dict(service_fraction=served/capacity if capacity > 0 and 0 <= served <= assigned <= capacity else None,
                               assigned_fraction=assigned/capacity if capacity > 0 and 0 <= assigned <= capacity else None,
                               completed=right["completed"] - left["completed"])
        result["receipts"] = [r for row in rows[1:] for r in row["worker_handoffs"].get("recent", ())
                              if r["collected_ns"] >= first["monotonic_ns"]]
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
    categories = defaultdict(Counter)
    for role, entries in leaves.items():
        for (name, filename, _), count in entries.items():
            categories[role][site(f"{name} {filename}")] += count
    return dict(thread_samples=sum(counts.values()), by_thread=counts, by_role=dict(categories),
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

def segment(rows, benchmark_window=None):
    """Split on changed settings, discovery period, or a counter reset."""
    if benchmark_window is None:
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
                    "requeued", "published", "service_ns", "failed_service_ns"):
            record[key] = flow.get(name+"."+key, 0)
        if "profile_flow" in a and "profile_flow" in b:
            record["residual"] = record["opening"] + record["entered"] - record["exited"] - record["closing"]
            record["ns_per_completion"] = record["service_ns"]/record["completed"] if record["completed"] else None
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

def scheduler(before, after, elapsed_ns):
    if before["start"] != after["start"] or "running_ns" not in before or "running_ns" not in after:
        return None
    running, runnable = (after[k]-before[k] for k in ("running_ns", "runnable_ns"))
    rest = elapsed_ns - running - runnable
    if min(rest, running, runnable) < 0:
        return None
    blocked = rest if after["state"] in ("S", "D") and after.get("wait") not in (None, "", "0") else 0
    return dict(running_ns=running, runnable_ns=runnable, blocked_estimate_ns=blocked, unclassified_ns=rest-blocked)


def site(symbol):
    """Stable groups for cross-checking wall stacks and user CPU samples."""
    symbol = symbol.lower()
    for label, parts in (
        ("allocation", ("alloc", "memcpy", "memmove", "dealloc")),
        ("qualification", ("qualif", "audit_job", "verified")),
        ("simplification", ("simplif", "rewrite")),
        ("solving", ("solver", "solve", "z3")),
        ("fitting", ("fit::", "fit_", "affine")),
        ("execution", ("execute", "wasm", "interpret", "cranelift")),
        ("data", ("sqlite", "catalog", "tested", "archive", "index", "lookup", "read_at")),
        ("worker", ("recv", "send", "pickle", "collect_ready", "poll", "relay", "worker")),
        ("training", ("backward", "adam", "torch", "aten", "forward", "optimizer", "encoder")),
        ("generation", ("writer", "decode", "sample", "grammar")),
        ("wait", ("sleep", "wait", "futex", "select")),
    ):
        if any(item in symbol for item in parts):
            return label
    return "unresolved"


def native_sites(lines, roles):
    totals = defaultdict(Counter)
    lost = 0
    for line in lines:
        if "PERF_RECORD_LOST" in line:
            lost += 1
        match = re.match(r"\s*(\d+)\s+(\d+)\s+(.+)", line)
        if match:
            pid, period, symbol = match.groups()
            totals[roles.get(pid, "unresolved")][site(symbol)] += int(period)
    return dict(by_role_ns=dict(totals), lost_records=lost,
                sampled_ns=sum(sum(v.values()) for v in totals.values()))

def timeline(events, start, end, lost=False):
    """Sweep half-open intervals once. Never infer a dependency from proximity."""
    from bisect import bisect_right
    if start >= end:
        raise ValueError("Empty device window")
    edges = defaultdict(Counter)
    edges[start], edges[end] = Counter(), Counter()
    apis = defaultdict(list)
    parents = defaultdict(list)
    devices, host = [], []
    seen = set()
    duplicates = 0
    totals, payloads, categories = Counter(), Counter(), Counter()
    for event in events:
        kind = event["kind"]
        pair = clip((event["start"], event["end"]), (start, end))
        if not pair:
            continue
        lo, hi = pair
        scope, key = event.get("scope"), event.get("key")
        if kind == "copy":
            identity = scope, event.get("device"), event.get("stream"), key, lo, hi, event.get("size")
            if identity in seen:
                duplicates += 1
                continue
            seen.add(identity)
            if event.get("size") is not None:
                payloads[event["name"]] += event["size"]
        if kind in ("kernel", "copy"):
            devices.append(event)
            categories[site(event["name"])] += hi-lo
        elif kind == "api":
            if key:
                apis[scope, key].append(event)
            if event.get("issuer") is not None and event.get("stack"):
                parents[scope, event["issuer"], event["stack"]].append(event)
            if "synchronize" in event["name"].lower():
                totals["fences"] += 1
        else:
            host.append((lo, hi, event["name"]))
            continue
        edges[lo][kind] += 1
        edges[hi][kind] -= 1
        totals["copies" if kind == "copy" else kind+"s"] += 1

    gaps, spans, active = [], [], Counter()
    # Add bin edges to the sweep, so long events contribute to each bin
    # without expanding an event into individual time samples.
    width = max(10_000_000, (end-start+4095)//4096)
    activity = []
    for boundary in range(start, end, width):
        edges[boundary]
        activity.append(dict(start_ns=boundary, end_ns=min(end, boundary+width), busy_ns=0, api_ns=0))
    prior, opened = start, None
    for x in sorted(edges):
        dt = x-prior
        n = active["kernel"] + active["copy"]
        if dt:
            bucket = activity[(prior-start)//width]
            if active["api"]:
                bucket["api_ns"] += dt
            if n:
                bucket["busy_ns"] += dt
                totals["busy_ns"] += dt
                if active["api"]:
                    totals["api_device_overlap_ns"] += dt
                if n > 1:
                    totals["concurrent_ns"] += dt
                if active["kernel"] and active["copy"]:
                    totals["overlap_ns"] += dt
            for k in ("api", "copy", "kernel"):
                if active[k]:
                    totals[k+"_ns"] += dt
        active.update(edges[x])
        if not active["kernel"] and not active["copy"] and x != end:
            if opened is None:
                opened = x
        elif opened is not None:
            gaps.append((opened, x))
            opened = None
        prior = x

    delays, submits, launches, examples = [], [], [], []
    starts, finishes = {}, {}
    for event in devices:
        scope, key = event.get("scope"), event.get("key")
        links = apis[scope, key] if key else ()
        rule = "correlation"
        if not links and event.get("parent") and event.get("issuer") is not None:
            links = parents[scope, event["issuer"], event["parent"]]
            rule = "issuer_parent"
        begin, finish = event["start"], event["end"]
        starts[begin], finishes[finish] = event, event
        if len(links) != 1:
            continue
        api = links[0]
        delays.append(begin-api["end"])
        if begin > api["end"]:
            submits.append(api["end"])
            launches.append(begin)
        if len(examples) < 32:
            examples.append(dict(rule=rule, issued_ns=api["start"], returned_ns=api["end"],
                                 start_ns=begin, end_ns=finish, kind=event["kind"]))
        totals[rule] += 1
    submits.sort()
    launches.sort()
    valid = bool(devices) and not lost
    # Gaps are disjoint. Index host events by their first potential intersection.
    significant = [(a, b) for a, b in gaps if b-a >= 10_000_000] if valid else []
    right = [b for _, b in significant]
    occupied = [Counter() for _ in significant]
    for a, b, label in host:
        i = bisect_right(right, a)
        while i < len(right) and significant[i][0] < b:
            occupied[i][site(label)] += min(right[i], b)-max(significant[i][0], a)
            i += 1
    for i, (a, b) in enumerate(significant):
        next_event = starts.get(b, {})
        key = next_event.get("key")
        links = apis.get((next_event.get("scope"), key), [])
        spans.append(dict(start_ns=a, end_ns=b, prior=finishes.get(a, {}).get("kind"),
                          following=next_event.get("kind"), host_summed_ns=occupied[i],
                          outstanding=bisect_right(submits, a)-bisect_right(launches, a),
                          next_api_ns=links[0]["start"] if len(links) == 1 else None))
    idle = end-start-totals["busy_ns"]
    return dict(start_ns=start, end_ns=end, busy_ns=totals["busy_ns"], concurrent_ns=totals["concurrent_ns"],
                kernel_ns=totals["kernel_ns"], copy_ns=totals["copy_ns"], overlap_ns=totals["overlap_ns"],
                api_device_overlap_ns=totals["api_device_overlap_ns"], api_ns=totals["api_ns"],
                idle_ns=idle if valid else None, unknown_ns=0 if valid else idle, lost=lost,
                significant_gaps=len(spans), gaps=spans, short_gaps=len(gaps)-len(spans) if valid else None,
                short_gap_ns=sum(b-a for a, b in gaps if b-a < 10_000_000) if valid else None,
                counts=totals, copy_bytes=payloads, duplicate_copies=duplicates, summed_sites_ns=categories,
                linked=len(delays), unmatched=len(devices)-len(delays), launch_delay_ns=distribution(delays),
                activity=activity if valid else [], examples=examples)


def aligned(records, window, anchors, lost=False):
    points = []
    for i, bracket in enumerate(window.get("anchors", ())):
        observed = anchors.get(f"oeis.anchor.{i}", [])
        if len(observed) != 1:
            raise ValueError("Missing or duplicate trace marker")
        points.append((observed[0], *bracket))
    fit = clock_fit(points)
    def convert(x):
        return round(x*fit["scale"] + fit["offset_ns"])
    lo = max(window["start_ns"], convert(points[0][0]))
    hi = min(window["end_ns"], convert(points[-1][0]))
    def mapped():
        for row in records:
            row["start"], row["end"] = convert(row["start"]), convert(row["end"])
            yield row
    result = timeline(mapped(), lo, hi, lost=lost)
    result.update(clock=fit, uncovered_ns=window["end_ns"]-window["start_ns"]-(hi-lo))
    return result


def rocm(directory, window=None):
    kernels, copies, calls, gaps, records = [], [], [], [], []
    names, api_names, payloads = Counter(), Counter(), Counter()
    anchors = defaultdict(list)
    api = markers = 0
    for path in directory.rglob("*_results.db"):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            api += db.execute("""SELECT count(*) FROM rocpd_event e JOIN rocpd_string c
                ON c.id=e.category_id AND c.guid=e.guid
                WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT'""").fetchone()[0]
            event_fields = {r[1] for r in db.execute("PRAGMA table_info(rocpd_event)")}
            # SDK versions may store point markers separately from ranges.
            instant = {r[1] for r in db.execute("PRAGMA table_info(rocpd_instant)")}
            stamp = next((key for key in ("timestamp", "start", "ts") if key in instant), None)
            if stamp and {"name_id", "guid"} <= instant:
                for name, ts in db.execute(f"""SELECT n.string, i.{stamp} FROM rocpd_instant i
                    JOIN rocpd_string n ON n.id=i.name_id AND n.guid=i.guid
                    WHERE n.string GLOB 'oeis.anchor.*'"""):
                    anchors[name].append(ts)
            for kind, table, label, join in (
                ("api", "region", "n.string", "JOIN rocpd_string n ON n.id=x.name_id AND n.guid=x.guid"),
                ("kernel", "kernel_dispatch", "coalesce(k.display_name,k.kernel_name,'<unnamed>')",
                 "LEFT JOIN rocpd_info_kernel_symbol k ON k.id=x.kernel_id AND k.guid=x.guid"),
                ("copy", "memory_copy", "n.string", "JOIN rocpd_string n ON n.id=x.name_id AND n.guid=x.guid")):
                fields = {r[1] for r in db.execute(f"PRAGMA table_info(rocpd_{table})")}
                extra = ""
                if "event_id" in fields:
                    extra = "LEFT JOIN rocpd_event e ON e.id=x.event_id AND e.guid=x.guid"
                def column(*choices):
                    for col in choices:
                        if col in fields:
                            return "x."+col
                        if extra and col in event_fields:
                            return "e."+col
                    return "NULL"
                cols = [column(*opts) for opts in (("correlation_id", "correlation_id_internal", "internal_correlation_id"),
                        ("thread_id", "tid", "issuer_id", "issuer", "thread"), ("stack_id",), ("parent_stack_id", "parent_id", "parent_stack"),
                        ("agent_id", "device_id"), ("queue_id", "stream_id"), ("size",), ("pid", "process_id"))]
                where = ""
                if kind == "api":
                    extra += " LEFT JOIN rocpd_string c ON c.id=e.category_id AND c.guid=e.guid"
                    where = "WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT' OR n.string GLOB 'oeis.*'"
                query = f"SELECT {label},x.start,x.end,x.guid,{','.join(cols)} FROM rocpd_{table} x {join} {extra} {where}"
                for name, start, end, guid, key, issuer, stack, parent, device, stream, size, pid in db.execute(query):
                    category = kind
                    if kind == "api" and name.startswith("oeis."):
                        markers += 1
                        category = "host"
                        if name.startswith("oeis.anchor."):
                            anchors[name].append(start)
                            continue
                    elif kind == "api":
                        calls.append((start, end))
                        api_names[name] += end-start
                    elif kind == "kernel":
                        kernels.append((start, end))
                        names[name] += end-start
                    else:
                        copies.append((start, end))
                        payloads[name] += size
                    if window and window.get("anchors"):
                        records.append(dict(name=name, start=start, end=end, key=key, scope=(path, guid, pid),
                                            kind=category, issuer=issuer, stack=stack, parent=parent,
                                            device=device, stream=stream, size=size))
    if not api or not union_ns(kernels):
        raise ValueError("Missing HIP API calls or GPU dispatches")
    busy = union_ns(kernels+copies, gaps)
    result = dict(hip_api=api, api_regions=len(calls), markers=markers,
                  kernels=len(kernels), copies=len(copies), kernel_duration_ns=distribution(b-a for a, b in kernels),
                  gap_ns=distribution(g[0] for g in gaps), longest_gaps_ns=sorted(gaps, reverse=True)[:20],
                  top_kernels_by_summed_ns=names.most_common(20), top_api_by_summed_ns=api_names.most_common(20))
    if window and window.get("anchors"):
        # Whole-capture rankings include the margins. All portable totals
        # below use the fitted interval and deduplicated activity instead.
        result.update(aligned(records, window, anchors, window.get("lost", False)))
        result["busy_fraction"] = result["busy_ns"] / (result["end_ns"]-result["start_ns"])
        result.update(copies=result["counts"]["copies"], kernels=result["counts"]["kernels"])
        return result
    result.update(kernel_ns=union_ns(kernels), copy_ns=union_ns(copies), busy_ns=busy, api_ns=union_ns(calls),
                  copy_bytes=payloads, overlap_ns=union_ns(kernels)+union_ns(copies)-busy,
                  api_device_overlap_ns=union_ns(calls)+busy-union_ns(kernels+copies+calls))
    if window:
        duration = window["end_ns"] - window["start_ns"]
        span = max(b for a, b in kernels + copies) - min(a for a, b in kernels + copies)
        if span > duration * 1.05:
            raise ValueError("GPU activity extends beyond the gated trace")
        result["busy_fraction"] = busy / duration
    return result

def chrome_events(path):
    """Read the traceEvents array one event at a time, including multiline args."""
    decoder = json.JSONDecoder()
    with path.open() as source:
        buffer = ""
        while True:
            part = source.read(65536)
            if not part or len(buffer) > 1 << 20:
                raise ValueError("Missing traceEvents array")
            buffer += part
            found = re.search(r'"traceEvents"\s*:\s*\[', buffer)
            if found:
                buffer = buffer[found.end():]
                break
        i = 0
        while True:
            while i < len(buffer) and buffer[i] in " \t\n\r,":
                i += 1
            if i < len(buffer) and buffer[i] == "]":
                return
            try:
                event, i = decoder.raw_decode(buffer, i)
            except ValueError:
                part = source.read(65536)
                if not part or len(buffer)-i > 16 << 20:
                    raise ValueError("Truncated or excessive trace event") from None
                buffer = buffer[i:]+part
                i = 0
                continue
            yield event


def kineto(path, window):
    anchors = defaultdict(list)
    stats = Counter()
    forward, backward = Counter(), Counter()
    by_stamp, flows = {}, defaultdict(dict)
    def records():
        for event in chrome_events(path):
            name = event.get("name", "")
            args = event.get("args", {})
            if name == "[memory]":
                stats["allocations"] += 1
                stats["allocated_bytes"] += max(0, args.get("Bytes", 0))
                continue
            if event.get("cat") == "fwdbwd" and event.get("ph") in ("s", "f"):
                key = event.get("pid"), event["id"]
                side = event["ph"]
                if side in flows[key]:
                    flows[key][side] = None
                else:
                    flows[key][side] = event["tid"], event["ts"]
                continue
            if event.get("ph") != "X":
                continue
            start = round(1000*event["ts"])
            category = event.get("cat", "")
            if name.startswith("oeis.anchor.") and category == "user_annotation":
                anchors[name].append(start)
                continue
            kind = {"kernel":"kernel", "gpu_memcpy":"copy", "cuda_runtime":"api", "hip_runtime":"api",
                    "cuda_driver":"api", "cpu_op":"host", "user_annotation":"host"}.get(category)
            if not kind:
                continue
            seq, thread = args.get("Sequence number", -1), args.get("Fwd thread id", 0)
            if category == "cpu_op" and seq >= 0 and not name.startswith("autograd::engine::evaluate_function"):
                by_stamp[event.get("pid"), event["tid"], event["ts"]] = (seq, thread)
                if thread:
                    backward[thread, seq] += 1
                else:
                    forward[event["tid"], seq] += 1
            yield dict(kind=kind, name=name, start=start, end=start+round(1000*event["dur"]),
                       scope="kineto", key=args.get("correlation"), issuer=event.get("tid"),
                       stream=args.get("stream"), device=args.get("device"), size=args.get("bytes"))
    rows = list(records())
    if flows:
        # Kineto Fwd thread id is a logical PyTorch thread, whereas the
        # Chrome lane is an OS TID. Verify the exact scoped flow endpoints
        # and sequence before accepting a logical-to-OS thread mapping.
        thread_map, pairs = defaultdict(set), []
        for (pid, _), pair in flows.items():
            if not pair.get("s") or not pair.get("f"):
                continue
            a, b = pair["s"], pair["f"]
            src = by_stamp.get((pid, *a))
            dst = by_stamp.get((pid, *b))
            if src and dst and src[0] == dst[0] and not src[1] and dst[1] and a[1] < b[1]:
                thread_map[pid, dst[1]].add(a[0])
                pairs.append((pid, dst[1]))
        stats["autograd_links"] = sum(len(thread_map[k]) == 1 for k in pairs)
        stats["autograd_unmatched"] = max(len(flows), sum(backward.values()))-stats["autograd_links"]
    else:
        stats["autograd_links"] = sum(n for key, n in backward.items() if forward[key] == 1)
        stats["autograd_unmatched"] = sum(backward.values())-stats["autograd_links"]
    result = aligned(rows, window, anchors, window.get("lost", False))
    result["training"] = dict(stats, updates=window["updates"], partial=window["partial"])
    return result
