"""Read ordinary Linux capacity samples and summarize independent trace windows."""

from collections import Counter, defaultdict
from contextlib import closing, contextmanager, suppress
from functools import cache
import csv
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import statistics
import time


if __package__:
    from . import profile_workload as workload
else:
    import profile_workload as workload


def distribution(values):
    values = sorted(values)
    if values:
        return dict(n=len(values), mean=statistics.mean(values), min=values[0],
                    p50=statistics.median(values), p95=values[math.ceil(.95 * len(values)) - 1],
                    p99=values[math.ceil(.99 * len(values)) - 1],
                    max=values[-1])


def summarize(samples):
    series = defaultdict(list)
    for sample in samples:
        for name, value in sample.items():
            if isinstance(value, (int, float)):
                series[name].append(value)
    return {k: distribution(v) for k, v in series.items()}


@contextmanager
def trace_evaluations(path, *, attempts=16):
    """One private stream per detailed coordinator. Keep private programs out of the trace."""
    from oeis_learn.evaluation import CurrentArchive

    salt = os.urandom(16)
    with gzip.open(path, "xt", encoding="utf8", newline="", compresslevel=1) as stream:
        writer = csv.writer(stream)
        writer.writerow(("queue", "work", "epoch", "cursor", "sent_ns", "queue_ns", "worker_ns", "commit_ns", "details"))

        def observe(lease, sent, queued, service, committed, detail=None):
            work = hashlib.blake2b(lease.work_id.encode(), key=salt, digest_size=12).hexdigest()
            writer.writerow((lease.queue, work, lease.epoch, lease.cursor, sent, queued, service, committed,
                             json.dumps(detail or {}, separators=(",", ":"))))

        if CurrentArchive.slice_observer is not None:
            raise ValueError("Evaluation timing already active")
        if not 0 <= attempts <= 256:
            raise ValueError("invalid attempt sample size")
        CurrentArchive.attempt_trace_limit = attempts
        CurrentArchive.slice_observer = staticmethod(observe)
        try:
            yield
        finally:
            del CurrentArchive.slice_observer
            del CurrentArchive.attempt_trace_limit


def slice_costs(path, start, end):
    """Match completions to the same right-closed window as the work counters."""
    result = defaultdict(Counter)
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            committed = int(row["commit_ns"])
            if not start < committed <= end:
                continue
            sent, queued, service = (int(row[k]) for k in ("sent_ns", "queue_ns", "worker_ns"))
            lag = committed - sent - queued - service
            if min(queued, service, lag) < 0 or row["queue"] not in workload.QUEUES:
                raise ValueError("Invalid evaluation slice")
            out = result[row["queue"]]
            out.update(count=1, continued=int(row["cursor"] != "0"), carried_in=int(sent < start),
                       queue_ns=queued, worker_ns=service, completion_to_commit_ns=lag)
            for name, value in (("max_worker_ns", service), ("max_queue_ns", queued), ("max_to_commit_ns", lag)):
                out[name] = max(out[name], value)
    return dict(result)


def footprint(state, *, inventory=True):
    sizes = Counter()
    for base, dirs, files in os.walk(state, followlinks=False):
        relative = Path(base).relative_to(state)
        if not relative.parts:
            dirs[:] = [name for name in dirs if inventory and name in ("history", "recovery", "prompts")]
        for name in files:
            with suppress(FileNotFoundError):
                info = (Path(base) / name).lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                size = info.st_size
                if inventory:
                    sizes["state_bytes"] += size
                if name.endswith(".parquet"):
                    sizes["parquet_bytes"] += size
                    sizes["parquet_files"] += 1
                elif name.endswith(".pack"):
                    sizes["packed_bytes"] += size
                elif name.endswith(".idx"):
                    sizes["range_index_bytes"] += size
                if relative.parts and relative.parts[0] in ("recovery", "prompts"):
                    sizes[relative.parts[0] + "_bytes"] += size
                if name.endswith("-wal"):
                    sizes["wal_bytes"] += size
                elif name.endswith(".sqlite"):
                    sizes[name + "_bytes"] += size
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


def clocks(device, sysfs=Path("/sys")):
    """Read advertised telemetry only. A GPU cap need not be a package limit."""
    metrics, frequencies = {}, []
    for path in (sysfs / "devices/system/cpu/cpufreq").glob("policy*/scaling_cur_freq"):
        with suppress(OSError, ValueError):
            frequencies.append(int(path.read_text()))
    if frequencies:
        metrics.update(cpu_min_khz=min(frequencies), cpu_mean_khz=statistics.mean(frequencies),
                       cpu_max_khz=max(frequencies), cpu_policies=len(frequencies))
    for zone in (sysfs / "class/powercap").glob("*"):
        with suppress(OSError, ValueError):
            if (zone / "name").read_text().strip() == "package-0":
                for index in range(2):
                    path = zone / f"constraint_{index}_power_limit_uw"
                    with suppress(OSError, ValueError):
                        metrics[f"power_package0_limit{index}_uw"] = int(path.read_text())
    if device:
        for hwmon in (device / "hwmon").glob("hwmon*"):
            for name in ("power1_average", "power1_input", "power1_cap", "power1_cap_default",
                         "temp1_input", "temp2_input", "freq1_input", "freq2_input", "fan1_input",
                         "temp1_crit", "temp2_crit"):
                with suppress(OSError, ValueError):
                    metrics[name] = int((hwmon / name).read_text())
    return metrics


def capacity(device):
    metrics = clocks(device)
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


def execution_allocation(pid):
    """Count allocated memfd blocks once at the owner. Sparse file length overstates use."""
    with suppress(OSError):
        for fd in (Path("/proc") / pid / "fd").iterdir():
            with suppress(OSError):
                if os.readlink(fd) == "/memfd:oeis-indexed (deleted)":
                    return fd.stat().st_blocks * 512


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
        self.clock = self.host = self.stage = self.inventory_ns = None
        self.rows = defaultdict(list)

    def take(self, stage, roles, gap):
        now = time.monotonic_ns()
        # Avoid re-statting every immutable shard at the process sampling rate.
        inventory = self.stage != stage or self.inventory_ns is None or now-self.inventory_ns >= 60_000_000_000
        if inventory:
            self.inventory_ns = now
        metrics = footprint(self.state, inventory=inventory)
        metrics["footprint_ns"] = time.monotonic_ns() - now
        metrics.update(capacity(self.device))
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
            if role == "coordinator":
                allocated = execution_allocation(pid)
                if allocated is not None:
                    sums["shared_execution_allocated_bytes"] = allocated
            with suppress(OSError, ValueError, IndexError):
                for line in (Path("/proc") / pid / "smaps_rollup").read_text().splitlines():
                    field = line.split(":")[0]
                    if field in ("Pss", "Private_Clean", "Private_Dirty", "Shared_Clean", "Shared_Dirty"):
                        key_bytes = field.split("_")[0].lower()+"_bytes"
                        count = int(line.split()[1])*1024
                        sums[key_bytes] += count
                        if key_bytes == "private_bytes":
                            sums[f"{role}.{key_bytes}"] += count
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
            complete = len(processes) == len(roles) and processes.keys() == self.previous.keys()
            if complete and all(v["role"] == self.previous[k]["role"] and v["cpu_s"] >= self.previous[k]["cpu_s"]
                                for k, v in processes.items()):
                sums["tree_cpu_ns"] = round(sum(v["cpu_s"] - self.previous[k]["cpu_s"]
                                                for k, v in processes.items()) * 1e9)
                sums["tree_elapsed_ns"] = now - self.clock
            for identity, row in snapshot.items():
                previous = self.threads.get(identity)
                interval = scheduler(previous, row, now-self.clock) if previous else None
                if interval is None:
                    sums["unclassified_threads"] += 1
                    continue
                for key, value in interval.items():
                    sums[row["role"]+"."+key] += value
                    # Report a subset of the process, preserving its original totals.
                    if row["role"] == "coordinator":
                        lane = {"oeis-worker-io": "supervisor", "oeis-checks": "helper"}.get(row["name"])
                        if lane:
                            sums[lane+"."+key] += value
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


def installed_draws(rows, examples):
    """Count draws of representatives installed after the selected opening report."""
    opening = rows[0].get("profile_draws", {}).get("report")
    if opening is None:
        return
    totals = dict(admit=0, cross_admit=0)
    for index, row in enumerate(rows[1:], opening + 1):
        draws = row.get("profile_draws", {})
        if draws.get("report") != index:
            return  # The missing interval could contain draws from either route.
        for stage in totals:
            for installation, count in draws[stage].items():
                if not 0 <= int(installation) <= index or type(count) is not int or count < 0:
                    raise ValueError("Invalid training draw interval")
                if int(installation) > opening:
                    totals[stage] += count
    return dict(totals, existing=examples - sum(totals.values()))


def solver_buckets(rows):
    """Keep checks only when both the solver reply and publication fall in the selected window."""
    opening = rows[0].get("profile_solver")
    if opening is None:
        return
    limits = opening["limits_ms"]
    bins = [Counter() for _ in range(len(limits) + 1)]
    for index, row in enumerate(rows[1:], opening["report"] + 1):
        observed = row.get("profile_solver", {})
        if observed.get("report") != index or observed.get("limits_ms") != limits:
            return  # Do not interpret a gap or settings change as zero late fits.
        for origin, bucket, counts in observed["rows"]:
            if not 0 <= origin <= index or not 0 <= bucket < len(bins):
                raise ValueError("Invalid solver report interval or duration bucket")
            if origin > opening["report"]:
                bins[bucket].update(counts)
    return [dict(counts, upper_ms=limit) for counts, limit in zip(bins, [*limits, None])]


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
    if "verification" in last:
        result["verification"] = workload.verification(rows, result.get("current"))
    result["segments"] = [dict(start_ns=g[0]["monotonic_ns"], end_ns=g[-1]["monotonic_ns"],
                               reports=len(g), selected=g is rows) for g in groups]
    if "learning_exposure" in first and "learning_exposure" in last:
        result["learning_exposure"] = [row["learning_exposure"] for row in (first, last)]
    result["writer"] = last.get("model_writer", {})
    if "cross_target_mode" in last:
        if any(r.get("cross_target_mode") != last["cross_target_mode"] for r in rows):
            raise ValueError("Matching policy changed within the measurement window")
        result["cross_target_mode"] = last["cross_target_mode"]
    result["balance"] = work_balance(first, last)
    for key in ("solver_capacity_skips", "solver_capacity_recoveries"):
        if key in first and key in last:
            result["balance"]["flow"]["solver." + key.removeprefix("solver_")] = last[key] - first[key]
    result["endpoints"] = [endpoint(first), endpoint(last)]
    result["catalog_cost"] = delta(first.get("catalog_cost", {}), last.get("catalog_cost", {}))
    result["worker_failure_causes"] = {k: v for k, v in failure_window(first, last).items() if v}
    result["occupancy"] = occupancy_window(first, last)
    result["training_metrics"] = delta(first["training_metrics"], last["training_metrics"])
    draws = None if "verification" in result else installed_draws(rows, result["training_metrics"].get("examples", 0))
    if draws is not None:
        result["draws"] = draws
    buckets = solver_buckets(rows)
    if buckets is not None:
        result["solver_buckets"] = buckets
    if "matching_metrics" in first and "matching_metrics" in last:
        result["matching"] = delta(first["matching_metrics"], last["matching_metrics"])
    if "recipient_audits" in first and "recipient_audits" in last:
        result["recipient_audits"] = {
            lane: delta(first["recipient_audits"][lane], last["recipient_audits"][lane])
            for lane in ("reserved", "general")
        }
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
        current = b.get("verification", {})
        verification = workload.counters_between(a["verification"], current) if "verification" in a else {}
        verification.update({k: current[k] for k in workload.GAUGES if k in current})
        result["timeline"].append(dict(verification=verification, pending_generation=b.get("pending_generation"),
                                       start_ns=a["monotonic_ns"], end_ns=b["monotonic_ns"],
                                       position=b.get("profile_position", {}),
                                       flow=delta(a.get("profile_flow", {}), b.get("profile_flow", {})),
                                       proposals_s=w["proposals_per_second"], steps_s=w["steps_per_second"],
                                       waits_s=w["proposal_deferral_seconds"], saves_s=w["save_stalls"],
                                       queued=b["queued_by_stage"], failures=w["worker_failures"],
                                       pending=b["pending_by_stage"], submissions=w["proposals"],
                                       updates=w["optimizer_steps"], tokens=w["decoded_tokens"],
                                       phase_ns=phases(a["coordinator_timing"], b["coordinator_timing"], "phase_ns")
                                       if "coordinator_timing" in a and "coordinator_timing" in b else {},
                                       occupancy=occupancy_window(a, b)))
    if all("coordinator_timing" in row for row in rows):
        a, b = first["coordinator_timing"], last["coordinator_timing"]
        for key in ("phase_ns", "input_gap_phase_ns"):
            result[key] = phases(a, b, key)
        result["input_gaps"] = b["input_gaps"] - a["input_gaps"]
        result["counters"] = delta(a["counters"], b["counters"])
        # Outstanding originals describe the end of the window. A successful
        # retry may reduce this gauge even while the cumulative counters rise.
        result["counters"].update({k: n for k, n in b["counters"].items()
                                   if k.startswith("checkpoint_outstanding_")})
        result["calls"] = {
            name: histogram_delta(a.get("calls", {}).get(name, {}).get("bins", [0]*64), hist["bins"])
            for name, hist in b.get("calls", {}).items()}
        for k in ("gc_generation_ns", "gc_main_ns"):
            if k in a and k in b:
                result[k] = phases(a, b, k)
        result["startup"] = dict(phase_ns=a["phase_ns"], session_start_ns=a.get("session_start_ns"),
                                 first_update_ns=b.get("first_update_ns"))
        result["startup"].update({k: v for k, v in a["counters"].items() if k.startswith("recovery_")})
        result["startup"]["deserialize_calls"] = a["counters"].get("calls.deserialize_bundle")
        result["residual_ns"] = round(result["active_seconds"]*1e9)-sum(t[0] for t in result["phase_ns"].values())
        # A capture can precede this window and settle inside it. Retain
        # the newest observed state even if the last sample evicted the cut.
        result["publications"] = list({p["generation"]: p for row in rows
            for p in row["coordinator_timing"].get("publications", [])
            if p.get("settled_ns", p["end_ns"]) >= first["monotonic_ns"] or p.get("outcome") == "pending"}.values())
        result["updates"] = list({u["batch"]: u for r in rows for u in r["coordinator_timing"].get("updates", [])
                                  if u["end_ns"] >= first["monotonic_ns"]}.values())
        result["pauses"] = [r["coordinator_timing"]["longest_input_gap"] for r in rows[1:]
                            if r["coordinator_timing"].get("longest_input_gap")]
        result["gap_open"] = b.get("gap_open")
        for dest, field, identity in (("gc", "recent_gc", "start_ns"), ("proposals_seen", "proposals", "cursor")):
            result[dest] = list({p[identity]: p for row in rows for p in row["coordinator_timing"].get(field, [])
                                if p.get("end_ns", p.get("submitted_ns", 0)) >= first["monotonic_ns"]}.values())
        # A burst of young collections may rotate the short all-generation
        # ring between reports. Give full collections their own retention.
        full = {p["start_ns"]: p for row in rows for p in row["coordinator_timing"].get("recent_full_gc", ())
                if p["end_ns"] >= first["monotonic_ns"]}
        full.update({p["start_ns"]:p for p in result["gc"]})
        result["gc"] = [full[key] for key in sorted(full)]
        result["full_gc"] = delta(a["full_gc"], b["full_gc"])
        result["timeouts"] = list({p["end_ns"]: p for row in rows
                                  for p in row["coordinator_timing"].get("timeouts", ())
                                  if first["monotonic_ns"] <= p["end_ns"] <= last["monotonic_ns"]}.values())
    if all("worker_handoffs" in row for row in rows):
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
                                  trailing_pools=b["pools"])
    if len(rows) > 1 and "phase_ns" in result:
        stamps = [row["coordinator_timing"] for row in rows]
        if all("monotonic_ns" in row for row in stamps):
            result["coordination"] = coordinator_interval(stamps, result)
    return result


def coordinator_interval(stamps, result):
    """Phase totals partition the owner. Process CPU already includes all its threads."""
    observed = {}
    for a, b in zip(stamps, stamps[1:]):
        elapsed = b["monotonic_ns"] - a["monotonic_ns"]
        if elapsed <= 0 or a.get("session_start_ns") != b.get("session_start_ns"):
            raise ValueError("Stopped or changed coordinator clock")
        partition = phases(a, b, "phase_ns")
        if (not a["phase_ns"].keys() <= b["phase_ns"].keys()
                or any(not all(map(workload.natural, row)) for row in partition.values())
                or sum(row[0] for row in partition.values()) != elapsed):
            raise ValueError("Exclusive phases do not reconcile with the coordinator clock")
    for name in ("process_cpu_ns", "shifted_cpu_ns"):
        if all(row.get(name) is not None for row in stamps):
            if any(not workload.natural(row[name]) for row in stamps) or any(
                    b[name] < a[name] for a, b in zip(stamps, stamps[1:])):
                raise ValueError("Reset coordinator CPU clock")
            observed[name] = stamps[-1][name] - stamps[0][name]
    observed["owner_cpu_ns"] = sum(cpu for wall, cpu in result["phase_ns"].values())
    bounds = stamps[0]["monotonic_ns"], stamps[-1]["monotonic_ns"]
    observed["wall_ns"] = bounds[1] - bounds[0]
    model = [(r["start_ns"], r["end_ns"]) for r in result["updates"] if "start_ns" in r]
    service = [(r["start_ns"], r["finish_ns"]) for r in result.get("receipts", ())
               if all(workload.natural(r.get(t)) for t in ("start_ns", "finish_ns", "collected_ns"))
               and r["start_ns"] <= r["finish_ns"] <= r["collected_ns"]]
    overlap = intersection_ns(model, service, bounds)
    if overlap is not None:
        observed.update(model_service_overlap_ns=overlap, observed_updates=len(model), observed_replies=len(service))
    return observed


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


def intersection_ns(left, right, bounds):
    """Observed same-clock overlap. Merge nested spans before counting shared time."""
    if not left or not right:
        return None
    a, b = ([piece for span in spans if (piece := clip(span, bounds))] for spans in (left, right))
    return union_ns(a) + union_ns(b) - union_ns(a + b)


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
                workload.verification_period(groups[-1][-1], row)
                groups[-1].append(row)
                continue
            except ValueError:
                pass
        groups.append([row])
    return groups


def work_balance(a, b):
    # Preserve explicit zeros for enabled collectors. A missing family
    # means the collector wasn't available in this pass.
    left = a.get("profile_flow", {})
    flow = {key: value - left.get(key, 0) for key, value in b.get("profile_flow", {}).items()}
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
    if "current_discovery" in row:
        d = row["current_discovery"]
        events = dict(first_ids=d["first_current"], first_by_route=d["by_route"],
                      first_by_source=d["by_strategy"], first_by_band=d["by_band"],
                      retries=d["retried"])
    else:
        events = row["discovery_events"]
    return dict(active_seconds=row["discovery_clock"]["active_seconds"],
                save_stalls=row["discovery_clock"]["save_stalls"],
                generation=row["save_generation"], decoded_tokens=row["decoded_tokens"],
                optimizer_steps=row["training_metrics"]["optimizer_steps"],
                submitted={s: v["submitted"] for s, v in row["proposal_sources"].items()},
                events=events)


def delays(a, b):
    bits = b.get("latency_bits", 0)
    if bits not in (0, 5) or a.get("latency_bits", 0) != bits:
        raise ValueError("Inconsistent worker histogram precision")
    result = {}
    for k in sorted(a["histograms"].keys() | b["histograms"].keys()):
        bins = Counter({int(i): v for i, v in b["histograms"].get(k, {}).items()})
        bins.subtract({int(i): v for i, v in a["histograms"].get(k, {}).items()})
        if any(v < 0 for v in bins.values()):
            raise ValueError("Worker histogram reset within a measurement window")
        n = sum(bins.values())
        if n:
            bucket = dict(n=n)
            total = 0
            for i, count in sorted(bins.items()):
                total += count
                for p in (50, 95, 99):
                    if total * 100 >= p * n and f"p{p}" not in bucket:
                        bucket[f"p{p}"] = delay_bounds(k, i, bits)
            result[k] = bucket
    return result


def delay_bounds(key, index, bits):
    if key.endswith("_items"):
        return [index, index]
    if bits and key.endswith("_ns"):
        shift = max(0, (index >> bits) - 1)
        low = (index - (shift << bits)) << shift
        return [low, low + (1 << shift) - 1]
    return [1 << (index - 1) if index else 0, (1 << index) - 1 if index < 63 else None]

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
    # perf can leave Rust path components length-prefixed on the host.
    if symbol.startswith(("_r", "_zn")) and "oeis_core" in symbol:
        for component, group in (("supervisor", "supervision"), ("scheduler", "scheduling"),
                                 ("shared_execution", "shared_execution"), ("retained", "retained"),
                                 ("prepared", "execution")):
            if component in symbol:
                return group
    for label, parts in (
        ("supervision", ("workers::supervisor", "workers::process", "oeis-worker-io")),
        ("scheduling", ("workers::scheduler", "workers::binding::scheduler")),
        ("shared_execution", ("shared_execution::",)),
        ("retained", ("retained::", "retained_loops::", "parentpool", "looppool")),
        ("sqlite", ("sqlite",)),
        ("allocation", ("alloc", "memcpy", "memmove", "dealloc")),
        ("qualification", ("qualif", "audit_job", "verified")),
        ("simplification", ("simplif", "rewrite")),
        ("solving", ("solver", "solve", "z3")),
        ("fitting", ("fit::", "fit_", "affine")),
        ("execution", ("execute", "runtime::prepared", "wasm", "interpret", "cranelift")),
        ("data", ("catalog", "tested", "archive", "index", "lookup", "read_at")),
        ("worker", ("recv", "send", "pickle", "collect_ready", "collect_many", "poll", "supervisor", "worker")),
        ("training", ("backward", "adam", "torch", "aten", "forward", "optimizer", "encoder")),
        ("generation", ("writer", "decode", "sample", "grammar")),
        ("wait", ("sleep", "wait", "futex", "select")),
    ):
        if any(item in symbol for item in parts):
            return label
    return "unresolved"


def native_site(symbol, library):
    # The DSO disambiguates e.g. Z3's own rewriter from program simplification.
    name = os.path.basename(library)
    if name.startswith("libz3.so"):
        return "z3_integer" if "mpn_manager::" in symbol or "mpz_manager<" in symbol else "solving"
    if re.fullmatch(r"perf-\d+\.map", name) and symbol == "[unknown]":
        return "anonymous"  # A JIT mapping alone cannot identify the runtime.
    if name.startswith(("libsqlite3", "_sqlite3.")):
        return "sqlite"
    label = site(symbol)
    if label == "unresolved" and name.startswith("_native."):
        return "extension"
    return label


def native_sites(lines, roles):
    totals = defaultdict(Counter)
    lost = 0
    for line in lines:
        if "PERF_RECORD_LOST" in line:
            lost += 1
            continue
        # -G prints one instruction per sample. Discard addresses, symbols
        # and paths after classification, including paths with spaces.
        match = re.match(r"\s*(\d+)(?:/\d+)?\s+(\d+)\s+(?:0x)?[0-9a-fA-F]+\s+(.+?)\s+\((.*)\)\s*$", line)
        if match:
            pid, period, symbol, library = match.groups()
            totals[roles.get(pid, "unresolved")][native_site(symbol, library)] += int(period)
    return dict(by_role_ns=dict(totals), lost_records=lost,
                sampled_ns=sum(sum(v.values()) for v in totals.values()))

def kernel_group(name):
    name = name.lower()
    for group, parts in (
        ("attention", ("attention", "fmha", "flash_attn", "sdpa")),
        ("gemm", ("gemm", "matmul", "matrix_multiply", "cijk_", "aten::mm", "aten::addmm", "aten::bmm", "aten::linear")),
        ("normalization", ("layer_norm", "layernorm", "rms_norm")),
        ("softmax", ("softmax", "soft_max")),
        ("optimizer", ("adam", "multi_tensor_apply")),
        ("indexing", ("index", "scatter", "gather", "embedding")),
        ("reduction", ("reduce", "reduction")),
        ("copy", ("memcpy", "copy_kernel", "memset")),
        ("elementwise", ("elementwise", "pointwise")),
    ):
        if any(k in name for k in parts):
            return group
    return "unresolved"


def phase_lookup(markers):
    """Find an unambiguous enclosing annotation on the issuing thread."""
    from bisect import bisect_right
    lanes = {}
    for lane, spans in markers.items():
        spans.sort(key=lambda s: (s[0], -s[1]))
        starts, high = [], []
        for a, b, *_ in spans:
            starts.append(a)
            high.append(max(b, high[-1]) if high else b)
        lanes[lane] = starts, high, spans

    def lookup(api):
        lane = lanes.get((api.get("scope"), api.get("issuer")))
        if lane:
            starts, high, spans = lane
            i = bisect_right(starts, api["start"])-1
            selected = None
            while i >= 0 and high[i] >= api["end"]:
                span = spans[i]
                if span[1] >= api["end"]:
                    if selected is None:
                        selected = span
                    elif span[1] < selected[1] or (span[:2] == selected[:2] and span != selected):
                        return "unresolved", None
                i -= 1
            if selected:
                return selected[2:]
        return "unresolved", None
    return lookup


def timeline(events, start, end, lost=False, updates=()):
    """Sweep half-open intervals once. Never infer a dependency from proximity."""
    from bisect import bisect_right
    from profile_review import PHASES
    if start >= end:
        raise ValueError("Empty device window")
    edges = defaultdict(Counter)
    edges[start], edges[end] = Counter(), Counter()
    apis, parents = {}, {}
    markers, operations = defaultdict(list), defaultdict(list)
    kernels, symbols, phases, operators = Counter(), Counter(), Counter(), Counter()
    batches = defaultdict(Counter)
    symbol_cache = {}
    memory = defaultdict(Counter)
    fences = []
    devices, host = [], []
    seen = set()
    duplicates = 0
    totals, payloads, categories = Counter(), Counter(), Counter()
    for event in events:
        kind = event["kind"]
        if kind == "memory":
            if start <= event["start"] < end:
                counts = memory[event["device"]]
                size = event["size"]
                if size:
                    counts["allocations" if size > 0 else "frees"] += 1
                    counts["allocated_bytes" if size > 0 else "freed_bytes"] += abs(size)
            continue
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
            name = event["name"]
            categories[site(name)] += hi-lo
            if kind == "kernel":
                if name not in symbol_cache:
                    symbol_cache[name] = kernel_group(name), hashlib.sha256(name.encode()).hexdigest()[:16]
                group, tag = symbol_cache[name]
                kernels[group] += hi-lo
                symbols[tag] += hi-lo
        elif kind == "api":
            if key:
                apis[scope, key] = None if (scope, key) in apis else event
            if event.get("issuer") is not None and event.get("stack"):
                parent = scope, event["issuer"], event["stack"]
                parents[parent] = None if parent in parents else event
            if "synchronize" in event["name"].lower():
                totals["fences"] += 1
                fences.append((event, hi-lo))
                edges[lo]["fence"] += 1
                edges[hi]["fence"] -= 1
        else:
            match = re.match(r"oeis\.(\w+)(?: batch=(\d+))?", event["name"])
            if match and match[1] in PHASES and event.get("issuer") is not None:
                markers[scope, event["issuer"]].append(
                    (event["start"], event["end"], match[1], int(match[2]) if match[2] else None))
            elif event["name"].startswith("aten::") and event.get("issuer") is not None:
                operations[scope, event["issuer"]].append(
                    (event["start"], event["end"], kernel_group(event["name"]), None))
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
    # A prefix sum of the device union at each clipped update boundary
    # gives exact temporal overlap on the fitted clock, independent of issue.
    boundaries = {}
    for row in updates:
        pair = clip((row["start_ns"], row["end_ns"]), (start, end))
        if pair:
            for point in pair:
                edges[point]
                boundaries[point] = None
    prior, opened = start, None
    gap_fences = {}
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
            if not n and active["fence"]:
                totals["idle_fence_ns"] += dt
            for k in ("api", "copy", "kernel", "fence"):
                if active[k]:
                    totals[k+"_ns"] += dt
        if x in boundaries:
            boundaries[x] = totals["busy_ns"]
        active.update(edges[x])
        if not active["kernel"] and not active["copy"] and x != end:
            if opened is None:
                opened = x
                fence_base = totals["idle_fence_ns"]
        elif opened is not None:
            gaps.append((opened, x))
            if x-opened >= 10_000_000:
                gap_fences[opened] = totals["idle_fence_ns"]-fence_base
            opened = None
        prior = x

    delays, submits, launches, examples = [], [], [], []
    following = {b for a, b in gaps if a in gap_fences}
    starts, finishes = {}, {}
    owner = phase_lookup(markers)
    operator = phase_lookup(operations)
    fence_phases = Counter()
    for fence, duration in fences:
        fence_phases[owner(fence)[0]] += duration
    for event in devices:
        scope, key = event.get("scope"), event.get("key")
        api = None
        if key and (scope, key) in apis:
            api = apis[scope, key]
            rule = "correlation"
        elif event.get("parent") and event.get("issuer") is not None:
            api = parents.get((scope, event["issuer"], event["parent"]))
            rule = "issuer_parent"
        begin, finish = event["start"], event["end"]
        phase, batch = owner(api) if api else ("unresolved", None)
        duration = min(end, finish)-max(start, begin)
        phases[phase] += duration
        if operations:
            operators[operator(api)[0] if api else "unresolved"] += duration
        if batch is not None:
            batches[batch][phase] += duration
        # Ties have no definite adjacent activity. Use the same link as
        # launch accounting, including zero-ID RocPD issuer/parent links.
        if begin in following:
            starts[begin] = None if begin in starts else (
                event["kind"], api, rule if api else None, phase)
        if finish in gap_fences:
            finishes[finish] = None if finish in finishes else event["kind"]
        if api is None:
            continue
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
        kind, api, rule, phase = starts.get(b) or (None, None, None, "unresolved")
        spans.append(dict(start_ns=a, end_ns=b, prior=finishes.get(a), following=kind,
                          host_summed_ns=occupied[i], fence_ns=gap_fences[a],
                          outstanding=bisect_right(submits, a)-bisect_right(launches, a),
                          next_api_ns=api["start"] if api else None,
                          next_return_ns=api["end"] if api else None, next_rule=rule, next_phase=phase))
    top = dict(symbols.most_common(32))
    if len(symbols) > len(top):
        top["other"] = sum(symbols.values())-sum(top.values())
    idle = end-start-totals["busy_ns"]
    return dict(start_ns=start, end_ns=end, busy_ns=totals["busy_ns"], concurrent_ns=totals["concurrent_ns"],
                kernel_ns=totals["kernel_ns"], copy_ns=totals["copy_ns"], overlap_ns=totals["overlap_ns"],
                api_device_overlap_ns=totals["api_device_overlap_ns"], api_ns=totals["api_ns"],
                idle_ns=idle if valid else None, unknown_ns=0 if valid else idle, lost=lost,
                significant_gaps=len(spans), gaps=spans, short_gaps=len(gaps)-len(spans) if valid else None,
                short_gap_ns=sum(b-a for a, b in gaps if b-a < 10_000_000) if valid else None,
                counts=totals, copy_bytes=payloads, duplicate_copies=duplicates, summed_sites_ns=categories,
                kernel_summed_ns=kernels, kernel_symbols_ns=top, phase_summed_ns=phases,
                fence_phase_summed_ns=fence_phases,
                batch_launches=dict(batches), memory=dict(memory), operator_summed_ns=operators,
                busy_prefix_ns=boundaries if valid else {},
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
    result = timeline(mapped(), lo, hi, lost=lost, updates=window.get("updates", ()))
    result.update(clock=fit, uncovered_ns=window["end_ns"]-window["start_ns"]-(hi-lo))
    return result


@contextmanager
def trace_database(path, sealed):
    """Do not let SQLite create a WAL index inside a sealed attempt."""
    wal = path.with_name(path.name + "-wal")
    if sealed and wal.exists() and wal.stat().st_size:
        import shutil
        import tempfile
        # An immutable SQLite connection would silently ignore the WAL.
        with tempfile.TemporaryDirectory() as temp:
            for part in (path, wal):
                shutil.copyfile(part, Path(temp) / part.name)
            with trace_database(Path(temp) / path.name, False) as db:
                yield db
        return
    options = "?mode=ro&immutable=1" if sealed else "?mode=ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + options, uri=True)) as db:
        yield db


def rocm(directory, window=None, *, sealed=False):
    kernels, copies, calls, gaps, records = [], [], [], [], []
    names, api_names, payloads = Counter(), Counter(), Counter()
    anchors = defaultdict(list)
    api = markers = 0
    for path in directory.rglob("*_results.db"):
        with trace_database(path, sealed) as db:
            api += db.execute("""SELECT count(*) FROM rocpd_event e JOIN rocpd_string c
                ON c.id=e.category_id AND c.guid=e.guid
                WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT'""").fetchone()[0]
            event_fields = {r[1] for r in db.execute("PRAGMA table_info(rocpd_event)")}
            agents = {}
            agent_fields = {r[1] for r in db.execute("PRAGMA table_info(rocpd_info_agent)")}
            type_field = next((k for k in ("type", "agent_type") if k in agent_fields), None)
            if type_field and {"guid", "id"} <= agent_fields:
                for guid, agent, label in db.execute(f"SELECT guid,id,{type_field} FROM rocpd_info_agent"):
                    # Only explicit agent types imply direction. Ordinals have no fixed meaning.
                    category = {"CPU":"h", "GPU":"d"}.get(str(label).upper())
                    if category:
                        agents[guid, agent] = category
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
                if kind == "copy":
                    cols += [column("src_agent_id", "source_agent_id"), column("dst_agent_id", "destination_agent_id")]
                where = ""
                if kind == "api":
                    extra += " LEFT JOIN rocpd_string c ON c.id=e.category_id AND c.guid=e.guid"
                    where = "WHERE c.string GLOB 'HIP*API' OR c.string GLOB 'HIP*API_EXT' OR n.string GLOB 'oeis.*'"
                query = f"SELECT {label},x.start,x.end,x.guid,{','.join(cols)} FROM rocpd_{table} x {join} {extra} {where}"
                for row in db.execute(query):
                    name, start, end, guid, key, issuer, stack, parent, device, stream, size, pid = row[:12]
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
                        src, dst = (agents.get((guid, agent)) for agent in row[12:])
                        if src and dst:
                            name = src + "2" + dst
                        if size is not None:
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
                # Kineto reports signed allocator events on the trace clock.
                device = {0:"cpu", 1:"gpu", 6:"gpu", "CPU":"cpu", "CUDA":"gpu", "HIP":"gpu"}.get(
                    args.get("Device Type"), "unknown")
                if "ts" in event and type(args.get("Bytes")) is int:
                    stamp = round(1000*event["ts"])
                    yield dict(kind="memory", start=stamp, end=stamp, device=device, size=args["Bytes"])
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
    memory = result.pop("memory")
    for key in ("allocations", "allocated_bytes"):
        stats[key] = sum(v[key] for v in memory.values())
    updates = []
    prefix = result.pop("busy_prefix_ns")
    for update in window["updates"]:
        u = update.copy()
        pair = clip((u["start_ns"], u["end_ns"]), (result["start_ns"], result["end_ns"]))
        if pair and prefix:
            a, b = pair
            u.update(busy_overlap_ns=prefix[b]-prefix[a], covered_ns=b-a)
        if u["batch"] in result["batch_launches"]:
            u["launch_summed_ns"] = result["batch_launches"][u["batch"]]
        updates.append(u)
    result["training"] = dict(stats, memory=memory, updates=updates, partial=window["partial"])
    return result


def storage_categories_path():
    """Find the pure labels without importing the learner or native solver."""
    local = Path(__file__).resolve().parents[1] / "src/oeis_learn/storage_categories.py"
    if local.is_file():
        return local
    # A profiling guest mounts only scripts and has a wheel installed.
    from importlib.util import find_spec

    spec = find_spec("oeis_learn")
    for folder in spec.submodule_search_locations if spec is not None else ():
        candidate = Path(folder) / "storage_categories.py"
        if candidate.is_file():
            return candidate
    raise ValueError("storage accounting requires the matching wheel or checkout")


@cache
def _categories():
    from runpy import run_path

    return run_path(str(storage_categories_path()))


def storage_category(role, parts):
    return _categories()["storage_category"](role, parts)


def storage_cut(roots, work=None, *, pins=None):
    """Full stopped cut. First declared owner wins across overlapping roots."""
    seen, volumes = set(), {}
    aliases = links = vanished = allocated = logical = 0
    # Distinguish an empty verified set from an unavailable inventory.
    pinned = set()
    for path in pins or ():
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing or indirect pinned file")
        info = path.stat()
        pinned.add((info.st_dev, info.st_ino))

    def fail(error):
        nonlocal vanished
        if isinstance(error, FileNotFoundError):
            vanished += 1
            return
        raise error

    for role, root in roots.items():
        root = Path(root)
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f"missing or indirect {role} directory")
        for path, info in _categories()["inventory_entries"](root, fail):
            if info is None:
                links += 1
                continue
            identity = info.st_dev, info.st_ino
            if identity in seen:
                aliases += 1
                continue
            seen.add(identity)
            device = str(info.st_dev)
            if device not in volumes:
                try:
                    fs = os.statvfs(path.parent)
                except FileNotFoundError:
                    vanished += 1
                    continue
                volumes[device] = dict(categories={}, free=fs.f_bavail * fs.f_frsize, pinned=None if pins is None else 0,
                                       logical=0, allocated=0, files=0)
            volume = volumes[device]
            category = storage_category(role, path.relative_to(root).parts)
            group = volume["categories"].setdefault(category, dict(logical=0, allocated=0, files=0))
            for row in (group, volume):
                row["files"] += 1
                row["allocated"] += info.st_blocks * 512
                row["logical"] += info.st_size
            if identity in pinned:
                pinned.remove(identity)
                volume["pinned"] += info.st_blocks * 512
                group["pinned"] = group.get("pinned", 0) + info.st_blocks * 512
            allocated += info.st_blocks * 512
            logical += info.st_size
    if pinned:
        raise ValueError("pin outside the measured inventory")
    limitations = ["directory metadata", "extent sharing", "open unlinked files", "filesystem compression"]
    if pins is None:
        limitations.append("recovery pins unavailable")
    return dict(allocated=allocated, logical=logical, volumes=volumes, aliases=aliases,
                symlinks=links, vanished=vanished, work=work or {},
                per_unit={k: allocated/n if n and n > 0 else None for k, n in (work or {}).items()},
                limitations=limitations)


def storage_interval(before, after, peaks):
    """Complete, matched save-to-save cuts. Peaks include the transient rotation."""
    keys = ("run", "build", "policy", "catalog", "layout", "mix")
    if (any(not before.get(k) or before[k] != after.get(k) for k in keys)
            or any(cut.get("phase") != "retired" or cut.get("symlinks") for cut in (before, after)) or before["end_ns"] >= after["end_ns"]
            or before["volumes"].keys() != after["volumes"].keys()
            or before["work"].keys() != after["work"].keys() or before["vanished"] or after["vanished"]):
        raise ValueError("incompatible or incomplete storage cut")
    work = {k: n - before["work"][k] for k, n in after["work"].items()}
    if (any(not math.isfinite(n) or n < 0 for n in work.values()) or work.get("saves") != 1
            or not work.get("active_seconds")):
        raise ValueError("reset clock, work counter or missing save")
    work["active_hours"] = work.pop("active_seconds") / 3600
    result = dict(start=before["end_ns"], end=after["end_ns"], work=work, volumes={},
                  **{k: before[k] for k in keys})
    for device, last in after["volumes"].items():
        first = before["volumes"][device]
        growth = last["allocated"] - first["allocated"]
        if type(peaks.get(device)) is not int:
            raise ValueError("missing device peak")
        transient = peaks[device] - max(last["allocated"], first["allocated"])
        if transient < 0:
            raise ValueError("missed observed peak")
        def sizes(cut):
            values = Counter({k: v["allocated"] for k, v in cut["categories"].items()})
            if (any(type(n) is not int or n < 0 for n in values.values())
                    or values.total() != cut["allocated"]
                    or (sum(v.get("pinned", 0) for v in cut["categories"].values())
                        != (0 if cut.get("pinned") is None else cut["pinned"]))
                    or any(not 0 <= v.get("pinned", 0) <= v["allocated"] for v in cut["categories"].values())):
                raise ValueError("inconsistent allocation or pin inventory")
            return values
        old, new = sizes(first), sizes(last)
        classes = {k: dict(before=old[k], after=new[k]) for k in sorted(old.keys() | new.keys())}
        delta = new.copy()
        delta.subtract(old)
        disposable = delta["tested"] + delta["executions"] + delta["cache"]
        # Cache growth does not imply returned blocks. Charge all retained
        # bytes until an actual retirement or eviction is observed.
        result["volumes"][device] = dict(growth=growth, categories=dict(delta), transient=transient,
                                         classes=classes, pinned=last.get("pinned"),
                                         cache_growth=disposable, reclaimable=None, retained=growth,
                                         free=last["free"], residual=first["free"]-last["free"]-growth,
                                         per_unit={k: growth/n if n else None for k, n in work.items()})
    return result


def growth_forecast(intervals, reserves, hours=24):
    """Protect the largest measured rotation once, above conservative retained growth."""
    if len(intervals) < 2:
        return dict(status="unknown", reason="need two complete comparable save intervals")
    last = intervals[-1]
    if any(any(a[k] != b[k] for k in ("run", "policy", "build", "catalog", "layout", "mix"))
           or a["end"] != b["start"]
           or a["volumes"].keys() != b["volumes"].keys() for a, b in zip(intervals, intervals[1:])):
        raise ValueError("incompatible storage intervals")
    if not math.isfinite(hours) or hours <= 0:
        raise ValueError("invalid horizon")
    forecasts = {}
    for device, end in last["volumes"].items():
        data = [i["volumes"][device] for i in intervals]
        rates = [r["per_unit"]["active_hours"] for r in data]
        hourly = max(rates) if all(n and math.isfinite(n) and n > 0 for n in rates) else None
        rotation = max(r["transient"] for r in data)
        if type(reserves.get(device)) is not int or reserves[device] < 0:
            raise ValueError("invalid device reserve")
        margin = end["free"] - reserves[device] - rotation
        next_save = margin - max(0, max(r["growth"] for r in data))
        crossing = 0 if next_save < 0 else margin / hourly if hourly else None
        status = "unknown" if crossing is None else "insufficient" if crossing < hours else "fit"
        forecasts[device] = dict(status=status, crossing_hours=crossing, hourly=hourly,
                                 rotation=rotation, next_save_margin=next_save,
                                 per_unit=end["per_unit"], residual=end["residual"],
                                 dominant=max(end["categories"], key=end["categories"].get, default=None))
    known = [d for d, row in forecasts.items() if row["crossing_hours"] is not None]
    limiting = min(known, key=lambda d: forecasts[d]["crossing_hours"], default=None)
    status = next((s for s in ("insufficient", "unknown") if any(
        r["status"] == s for r in forecasts.values())), "fit" if forecasts else "unknown")
    return dict(status=status, hours=hours, limiting=limiting,
                crossing_hours=forecasts[limiting]["crossing_hours"] if limiting else None, volumes=forecasts)


def migration_forecast(observations, volumes):
    """Use total simultaneous device peaks. Evidence credits never reduce the space check."""
    from oeis_learn.migration_capacity import direct_forecast, verdict

    report = direct_forecast(**observations)
    margins = {}
    for name, row in volumes.items():
        if any(type(row[k]) is not int or row[k] < 0 for k in ("free", "reserve")):
            raise ValueError("invalid device budget")
        margins[name] = {}
        for key in ("conversion", "next_save"):
            value = row.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("invalid device peak")
            free = row["free"]-row["reserve"]
            margins[name][key] = dict(status=verdict(value or 0, value, free),
                                      remaining=None if value is None else free-value)
    for key in ("conversion", "next_save"):
        states = {dev[key]["status"] for dev in margins.values()}
        report[key] = "fit" if states == {"fit"} else "insufficient" if "insufficient" in states else "unknown"
        report["review"] |= report[key] != "fit"
    return dict(report, devices=margins)


def stopped_growth(estimate, observations):
    """Join a stopped estimate to equal-policy, post-install training cuts."""
    try:
        cuts = observations["cuts"]
        peaks = observations["peaks"]
        if len(cuts) < 3 or len(peaks) != len(cuts)-1:
            raise ValueError("missing complete intervals")
        expected = dict(run=estimate["source"]["run_id"], build=estimate["build"],
                        catalog=estimate["target_revision"], policy=estimate["policy"],
                        layout=estimate["layout"], mix=observations["mix"])
        if any(cuts[0].get(k) != value for k, value in expected.items()):
            raise ValueError("unmatched stopped estimate")
        intervals = [storage_interval(a, b, peak)
                     for a, b, peak in zip(cuts[:-1], cuts[1:], peaks, strict=True)]
        reserves = {d: volume["reserve"] for d, volume in estimate["volumes"].items()
                    if {"work", "python_temp", "temp"}.intersection(volume["roles"]) or d in cuts[0]["volumes"]}
        if set(reserves) != set(cuts[0]["volumes"]):
            raise ValueError("unmatched work devices")
        return dict(growth_forecast(intervals, reserves, observations["hours"]), intervals=intervals)
    except (TypeError, KeyError, ValueError, OverflowError, IndexError, AttributeError):
        return dict(status="unknown", reason="need comparable retired saves and peaks for every device")

def sequence_service(rows, window, *, dropped=0):
    """Reconcile physical service first, then divide among beneficiaries."""
    seen = {}
    assigned = Counter()
    edges = defaultdict(list)
    service = shared = unknown = fuel = unknown_fuel = incomplete = 0
    start, end = window
    if start >= end:
        raise ValueError("empty service window")
    lanes = Counter()
    waits, subsequent = [], []
    previous = {}
    for row in rows:
        left, right = row["start"], row["end"]
        if right < left:
            raise ValueError("negative service interval")
        span = clip((left, right), window)
        if not span:
            continue
        key = row["key"]
        if key in seen:
            if seen[key] != row:
                raise ValueError("conflicting service interval")
            continue
        seen[key] = row
        lo, hi = span
        n = hi-lo
        lanes[row.get("queue", "unknown")] += n
        service += n
        clipped = left < start or right > end
        incomplete += int(clipped)
        if clipped or row.get("fuel") is None:
            unknown_fuel += 1
        else:
            fuel += row["fuel"]
        active = sorted(set(row["active"]))
        if not active:
            unknown += n
            continue
        shared += n if len(active) > 1 else 0
        each, remainder = divmod(n, len(active))
        for i, entry in enumerate(active):
            assigned[entry] += each + (i < remainder)
            edges[entry].extend(((lo, 1), (hi, -1)))
            if row.get("sent") is not None:
                waits.append(left - row["sent"])
            prior = previous.get(entry)
            if prior is not None and left >= prior:
                subsequent.append(left-prior)
            previous[entry] = max(right, prior or 0)
    peaks = {}
    for entry, events in edges.items():
        count = peak = 0
        for _, delta in sorted(events):
            count += delta
            peak = max(peak, count)
        peaks[entry] = peak
    if sum(assigned.values()) + unknown != service:
        raise ValueError("nonconserving attribution")
    return dict(service_ns=service, entry_ns=dict(assigned), shared_ns=shared, unknown_ns=unknown,
                dropped=dropped, fuel=fuel, unknown_fuel=unknown_fuel, clipped=incomplete,
                peak_checks=peaks, by_queue=dict(lanes), intervals=len(seen),
                dispatch_wait_ns=distribution(waits), observed_gap_ns=distribution(subsequent),
                concentration={str(n): sum(x for _, x in assigned.most_common(n))/service if service else None
                               for n in (1, 2, 10)})


def _need_group(priority):
    support = priority["support"]
    group = "unsupported" if not support else "one" if support == 1 else "multiple"
    depth = priority["depth"]
    band = next(label for top, label in ((20, "<20"), (100, "20–99"), (1000, "100–999"),
                                        (10000, "1,000–9,999"), (100000, "10,000–99,999"),
                                        (math.inf, "100,000+")) if depth < top)
    return f"{group}/{band}"


def qualification_costs(path, start, end, *, limit=32768):
    """Bound optional detail. Need describes the lead recipient at dispatch."""
    rows = []
    observed = {}
    needs = defaultdict(lambda: dict(service_ns=0, wait_ticks=[], queue_wait_ns=[], first_ns=[], resume_ns=[]))
    dropped = 0
    attempts = Counter()
    decisions = Counter()
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            sent = int(row["sent_ns"])
            left = sent + int(row["queue_ns"])
            right = left + int(row["worker_ns"])
            if not clip((left, right), (start, end)):
                continue
            key = row["work"], row["epoch"], row["cursor"], sent
            fingerprint = hashlib.sha256(repr(row).encode()).digest()
            if key in observed:
                if observed[key] != fingerprint:
                    raise ValueError("conflicting traced invocation")
                continue
            if len(rows) >= limit:
                dropped += 1
                continue
            observed[key] = fingerprint
            sample = json.loads(row.get("details") or "{}")
            if decision := sample.get("scheduling"):
                priority = decision["priority"]
                decisions["observations"] += 1
                decisions["oldest"] += int(decision["oldest"])
                decisions["no_support"] += int(priority["support"] == 0)
                decisions["known_prior"] += int(isinstance(priority["prior"], dict))
                decisions["no_end"] += int(priority["extent"] is None)
                decisions["other_owners"] += int(decision["owners"] > 0)
                if "depth" in priority:
                    group = needs[_need_group(priority)]
                    group["service_ns"] += min(right, end) - max(left, start)
                    group["queue_wait_ns"].append(left - sent)
                    group["first_ns" if not priority["depth"] else "resume_ns"].append(left - sent)
                    if "tick" in decision:
                        group["wait_ticks"].append(decision["tick"] - decision["waiting"])
            trace = sample.get("attempt_trace")
            if trace is None:
                attempts["unobserved_slices"] += 1
            elif left < start or right > end:
                attempts["boundary_slices"] += 1
            else:
                attempts["omitted"] += trace["dropped"]
                for item in trace["records"]:
                    attempts["observed"] += 1
                    attempts["spent"] += item["spent"]
                    attempts["granted"] += item["limit"]
                    attempts["exhausted"] += int(item["outcome"] == "fuel_exhausted")
            rows.append(dict(key=key,
                             start=left, end=right, sent=sent, active=sample.get("active", []),
                             fuel=sample.get("fuel"), queue=row["queue"]))
    totals = sequence_service(sorted(rows, key=lambda r: r["start"]), (start, end), dropped=dropped)
    entries = Counter(totals.pop("entry_ns"))
    peaks = totals.pop("peak_checks")
    totals["busiest"] = [dict(entry=e, service_ns=n, simultaneous=peaks[e])
                         for e, n in entries.most_common(10)]
    totals["entries"] = len(entries)
    totals["attempts"] = dict(attempts)
    totals["scheduling"] = dict(decisions)
    totals["by_need"] = {key: {k: distribution(v) if isinstance(v, list) else v
                               for k, v in charges.items()} for key, charges in needs.items()}
    return totals
