"""Linux workstation probes used by profile-hip.py --mode stall."""

import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path


def native_tool(image):
    """Run the unwinder in the learner's PID and mount namespaces for matching DSOs."""
    run = ["podman", "run", "--rm", "--network=none"]
    options = ["--cap-add=SYS_PTRACE"]
    probe = subprocess.run([*run, "--entrypoint", "sh", image, "-c", "eu-stack --version >/dev/null && command -v eu-stack"],
                           capture_output=True, text=True, timeout=30)
    if probe.returncode == 0 and probe.stdout.strip():
        return probe.stdout.strip(), options
    binary = shutil.which("eu-stack")
    if binary:
        path = Path(binary).resolve(strict=True)
        if path.is_relative_to("/nix/store"):
            return str(path), [*options, "--volume", "/nix/store:/nix/store:ro"]
        dest = "/tmp/oeis-eu-stack"
        mount = ["--volume", f"{path}:{dest}:ro"]
        probe = subprocess.run([*run, *mount, "--entrypoint", dest, image, "--version"],
                               capture_output=True, timeout=30)
        if probe.returncode == 0:
            return dest, [*options, *mount]
    if shutil.which("nix"):
        binary = subprocess.check_output(["nix", "shell", "nixpkgs#elfutils", "-c", "sh", "-c", "command -v eu-stack"],
                                         text=True).strip()
        return str(Path(binary).resolve(strict=True)), [*options, "--volume", "/nix/store:/nix/store:ro"]
    raise ValueError("Provide a compatible eu-stack (elfutils) in the learner image, on the host, or via nix shell.")


def native_stacks(tool, cid, pid, path):
    # The inner deadline also releases the tracee if the host-side Podman client dies.
    cmd = ["podman", "exec", "--user", "0", "--env", "DEBUGINFOD_URLS=", cid,
           "timeout", "--kill-after=1", "8", "stdbuf", "-oL", tool, "-m", "-b", "-n", "48", "-p", str(pid)]
    start = time.monotonic_ns()
    with path.open("w") as log:
        try:
            result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=12)
            code, error = result.returncode, None
        except (OSError, subprocess.TimeoutExpired) as exc:
            code, error = None, str(exc)
    end = time.monotonic_ns()
    # A capped or partial unwind can return 1 while still yielding useful frames.
    frame_counts = {}
    tid = None
    for row in path.read_text(errors="replace").splitlines():
        if match := re.fullmatch(r"TID (\d+):", row):
            tid = int(match[1])
            frame_counts[tid] = 0
        elif tid is not None and re.match(r"^#\d+\s+0x[0-9a-fA-F]+", row):
            frame_counts[tid] += 1
    return dict(command=cmd, start_ns=start, end_ns=end, returncode=code, error=error,
                frame_counts=frame_counts,
                container_tids_with_stacks=[tid for tid, count in frame_counts.items() if count >= 2])


def text_at(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return None


def threads(task_dir):
    """Read per-task stat, including for the leader. /proc/PID/stat is process-wide."""
    tasks = {}
    stamp = time.monotonic_ns()
    for path in task_dir.iterdir():
        stat = text_at(path / "stat")
        if not stat:
            continue  # A helper may exit while /proc is being read.
        name, fields = stat.rsplit(")", 1)
        fields = fields.split()
        host_tid = int(path.name)
        nspid = re.search(r"^NSpid:\s*(.+)$", text_at(path / "status") or "", re.M)
        sched = (text_at(path / "schedstat") or "").split()
        tasks[host_tid] = dict(host_tid=host_tid, container_tid=int(nspid[1].split()[-1]) if nspid else None,
                               comm=name.partition("(")[2], state=fields[0], wchan=text_at(path / "wchan"),
                               cpu_ticks=int(fields[11]) + int(fields[12]), start_ticks=int(fields[19]),
                               runnable_wait_ns=int(sched[1]) if len(sched) >= 2 else None)
    return stamp, tasks


def thread_delta(before, after, hz):
    start, previous = before
    end, current = after
    rows = []
    for tid, task in current.items():
        old = previous.get(tid)
        if not old or old["start_ticks"] != task["start_ticks"]:
            continue
        ticks = task["cpu_ticks"] - old["cpu_ticks"]
        wait = task["runnable_wait_ns"]
        rows.append(dict(task, cpu_delta_ticks=ticks, cpu_percent=100 * ticks / hz / ((end - start) / 1e9),
                         runnable_wait_delta_ns=wait - old["runnable_wait_ns"]
                         if wait is not None and old["runnable_wait_ns"] is not None else None))
    rows.sort(key=lambda r: (-r["cpu_delta_ticks"], r["host_tid"]))
    return dict(start_ns=start, end_ns=end, threads=rows)


def cpu_windows(task_dir, leader, start_ticks):
    hz = os.sysconf("SC_CLK_TCK")
    previous = threads(task_dir)
    windows = []
    for _ in range(2):
        time.sleep(.5)
        current = threads(task_dir)
        if any(s[1].get(leader, {}).get("start_ticks") != start_ticks for s in (previous, current)):
            raise ValueError("Coordinator exited or its host PID changed during the CPU samples.")
        windows.append(thread_delta(previous, current, hz))
        previous = current
    return windows


def apu_metrics(path):
    try:
        data = path.read_bytes()
    except OSError:
        return None
    # Linux kgd_pp_interface.h, struct gpu_metrics_v3_0 on x86-64. Keep other
    # layouts as raw evidence. Unsupported firmware fields are filled with FF.
    result = {"raw_hex": data.hex()}
    if len(data) < 4:
        return result
    size, major, minor = struct.unpack_from("<HBB", data)
    result.update(size=size, format=major, content=minor)
    if (major, minor, size) == (3, 0, 264) and len(data) == size:
        names = ("prochot", "spl", "fppt", "sppt", "thm_core", "thm_gfx", "thm_soc")
        result["throttle_residency"] = {k: None if v == 0xffffffff else v
                                        for k, v in zip(names, struct.unpack_from("<7I", data, 228))}
    return result


def sensor_inventory(gpu, sysfs=Path("/sys")):
    hwmon = sysfs / "class/hwmon"
    thermal = sysfs / "class/thermal"
    cpu = sysfs / "devices/system/cpu"
    groups = {
        "temperature_mC": [*hwmon.glob("hwmon*/temp*_input"), *thermal.glob("thermal_zone*/temp")],
        "temperature_alarm": list(hwmon.glob("hwmon*/temp*_alarm")),
        "fan_rpm": list(hwmon.glob("hwmon*/fan*_input")),
        "gpu_clock_states": [p for p in (gpu / "pp_dpm_sclk", gpu / "pp_dpm_mclk", gpu / "pp_dpm_fclk")
                             if p.is_file()],
        "power_uW": [*hwmon.glob("hwmon*/power*_input"), *hwmon.glob("hwmon*/power*_average"),
                     *hwmon.glob("hwmon*/power*_cap")],
        "cpu_frequency_kHz": [*cpu.glob("cpufreq/policy*/scaling_cur_freq"),
                              *cpu.glob("cpufreq/policy*/cpuinfo_cur_freq"), *cpu.glob("cpufreq/policy*/scaling_max_freq")],
        "cpu_throttle_count": list(cpu.glob("cpu[0-9]*/thermal_throttle/*throttle_count")),
        "cooling_state": list(thermal.glob("cooling_device*/cur_state")),
    }
    paths = [p for group in groups.values() for p in sorted(group)]
    metadata = [*hwmon.glob("hwmon*/name"), *hwmon.glob("hwmon*/temp*_label"), *hwmon.glob("hwmon*/temp*_crit"),
                *hwmon.glob("hwmon*/temp*_max"), *thermal.glob("*/type"), *thermal.glob("thermal_zone*/trip_point_*_temp"),
                *thermal.glob("thermal_zone*/trip_point_*_type"), *cpu.glob("cpufreq/policy*/related_cpus")]
    metrics = gpu / "gpu_metrics"
    inventory = dict(groups={k: sorted(map(str, v)) for k, v in groups.items()},
                     labels_and_limits={str(p): text_at(p) for p in sorted(metadata)}, amdgpu_metrics_path=str(metrics))

    def sample():
        values = {}
        for p in paths:
            value = text_at(p)
            values[str(p)] = (int(value) if value and value.lstrip("-").isdigit()
                              else value if p.name.startswith("pp_dpm_") else None)
        return dict(boottime_ns=time.clock_gettime_ns(time.CLOCK_BOOTTIME),
                    readings=values, amdgpu_metrics=apu_metrics(metrics))

    return inventory, sample


class Heartbeats:
    """Keep the complete progress records bracketing a missed heartbeat."""

    def __init__(self, log, begin, progress_record):
        self.log = log
        self.progress_record = progress_record
        self.before = dict(timestamp=begin["stamp"], progress=begin["progress"])
        self.armed_ns = time.monotonic_ns()
        self.trigger = self.watchdog_time = self.after = None

    def poll(self):
        while True:
            position = self.log.tell()
            row = self.log.readline()
            if not row.endswith(b"\n"):
                self.log.seek(position)
                break
            stamp, _, body = row.rstrip().partition(b" ")
            if body == b"Timeout (0:00:10)!" and self.watchdog_time is None and self.after is None:
                self.watchdog_time = stamp.decode()
                if self.trigger is None:
                    self.trigger = dict(source="learner_watchdog", unix_ns=time.time_ns(), monotonic_ns=time.monotonic_ns())
            elif body.startswith(b"{") and (rec := self.progress_record(row.decode(errors="replace"))):
                previous = self.before["progress"]["coordinator_timing"]["monotonic_ns"]
                if rec["progress"].get("coordinator_timing", {}).get("monotonic_ns", 0) <= previous:
                    continue
                if self.trigger is None:
                    self.before = rec
                elif self.after is None:
                    self.after = rec
        # The in-process watchdog may itself be starved. Allow half a second
        # for log delivery, and drain queued heartbeats before testing their age.
        now = time.monotonic_ns()
        last = max(self.armed_ns, self.before["progress"]["coordinator_timing"]["monotonic_ns"])
        if self.trigger is None and now - last >= 10_500_000_000:
            self.trigger = dict(source="host_report_gap", unix_ns=time.time_ns(), monotonic_ns=now)

    def wait(self, field, deadline, sampler):
        while time.monotonic() < deadline:
            self.poll()
            if getattr(self, field) is not None:
                return
            if sampler.done():
                sampler.result()
                raise RuntimeError("Host sampler ended while waiting for learner progress.")
            time.sleep(.2)


def kernel_log(path, start, end):
    cmd = ["journalctl", "-k", "-b", "--no-pager", "-o", "short-iso-precise", "-n", "250",
           "--since", f"@{int(start) - 15}", "--until", f"@{int(end) + 1}"]
    try:
        with path.open("w") as stream:
            result = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, timeout=5)
            return dict(command=cmd, returncode=result.returncode)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return dict(command=cmd, error=str(exc))
