"""Equal-work component contrasts and private clocks for the check-worker study."""

from math import isfinite
from statistics import mean
from unittest.mock import patch

from . import matched, stalls, value

STRIDE = 256
SENSORS = (
    "cpu_mean_khz",
    "gpu_busy_percent",
    "mem_busy_percent",
    "freq1_input",
    "power1_average",
    "cpu_some_avg10",
    "io_some_avg10",
)


def schedule(mode, reuse_reference=False):
    if mode == "confirm":
        arms = matched.schedule()["arms"][:2]
        arms[1].update(shared=True, early_checks=True, reuse=True, native_loops=True)
        return dict(mode=mode, reuse_reference=reuse_reference, arms=arms)
    arms = [
        dict(
            name=f"app-1-{key}",
            variant=key,
            kind="application",
            block=1,
            manager="python" if key == "R" else "rust",
            runtime="reference" if key == "R" else "pooled",
            split=[2, 12, 14],
            coverage=True,
            solver="z3",
            latency=True,
            warmup=4096,
            pages=20_480,
            shared=key in "SDC",
            early_checks=key in "DCP",
            reuse=key in "CP",
            native_loops=key != "R",
        )
        for key in "RSDCP"
    ]
    return dict(mode=mode, arms=arms)


def cache_worker(pipe, catalog, handler, *, target, reuse, detailed):
    # In a fresh child on either wheel. Use the store's existing statement
    # clocks without enabling the high-volume worker handoff profiler.
    from oeis_learn import tested, workers

    store = tested.RecipientStore if reuse else tested.TestedStore

    def connect(path):
        cache = store(path)
        cache.details = detailed
        return cache

    with patch.object(tested, "TestedStore", connect):
        (target or workers.worker)(pipe, catalog, handler)


class Coordinates:
    """Read owner counters at page boundaries. No device reads or new worker messages."""

    def __init__(self, app, start):
        self.start = start
        self.tokens = app.writer.decoded_tokens
        self.steps = app.writer.decoder_steps
        self.base = tuple(app.timing.totals.get("sample", (0, 0)))
        self.rows = []
        self.record(app, start, 0)

    def record(self, app, now, pages):
        elapsed, cpu = app.timing.totals.get("sample", (0, 0))
        self.rows.append(
            [
                now - self.start,
                app.passes,
                app.pass_usable,
                pages,
                app.writer.decoded_tokens - self.tokens,
                elapsed - self.base[0],
                cpu - self.base[1],
                app.writer.decoder_steps - self.steps,
            ]
        )


def pressure(m, samples):
    """Align existing one-second sensor reads to disjoint page intervals."""
    rows = []
    index = 0
    for right in m["coordinates"][1:]:
        stop = m["start_ns"] + right[0]
        begin = index
        # The final drain belongs to the last interval, including an
        # observation exactly on the measured closing boundary.
        while index < len(samples) and (samples[index][0] < stop or right[0] == m["ns"]):
            index += 1
        readings = samples[begin:index]
        row = {"readings": len(readings)}
        for key in SENSORS:
            values = [v[key] for _, v in readings if key in v]
            if values:
                row[key] = mean(values)
        if len(readings) >= 2:
            start, first = readings[0]
            end, last = readings[-1]
            a, b = (v.get("cgroup_usage_usec") for v in (first, last))
            if a is not None and b is not None and b >= a and end > start:
                row["cores"] = (b - a) * 1000 / (end - start)
        rows.append(row)
    return rows


def validate_pressure(m):
    points = m["coordinates"]
    if (
        len(points) != len(m["pressure"]) + 1
        or len(points) < 2
        or any(len(p) != 8 or any(type(v) is not int or v < 0 for v in p) for p in points)
        or points[0][0] != 0
        or any(points[0][3:])
        or points[-1][0] != m["ns"]
        or points[-1][3:]
        != [m["pages"], m["decoded_tokens"], *m["phase_ns"]["sample"], m["decoder_steps"]]
    ):
        raise ValueError("inconsistent sampler totals")
    for a, b, row in zip(points, points[1:], m["pressure"]):
        if (
            a[0] >= b[0]
            or a[1:3] > b[1:3]
            or b[3] != min(a[3] + STRIDE, m["pages"])
            or b[3] <= a[3]
            or any(a[i] > b[i] for i in (4, 5, 6, 7))
            or set(row) - {*SENSORS, "readings", "cores"}
            or type(row["readings"]) is not int
            or any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in row.values())
            or (row["readings"] < 2 and "cores" in row)
            or (not row["readings"] and len(row) > 1)
        ):
            raise ValueError("inconsistent sampler interval")


def validate_delay(coverage):
    for stage in value.ROUTES:
        delay = coverage["delay"][stage]
        n, _, p95, _, peak = coverage["wait_ns"][stage]
        unknown = delay["unknown"]
        tail = delay["tail"]
        if (
            set(delay) != {"queue_ns", "assigned_ns", "unknown", "tail"}
            or type(unknown) is not int
            or not 0 <= unknown <= n
            or len(tail) != 3
            or any(type(v) is not int or v < 0 for v in tail)
            or not 0 <= tail[0] <= n - unknown
            or (n and tail[0] < n // 20 + 1 - unknown)
            or not p95 * tail[0] <= sum(tail[1:]) <= peak * tail[0]
        ):
            raise ValueError("inconsistent check delay tail")
        for key in ("queue_ns", "assigned_ns"):
            count, *times = delay[key]
            if (
                type(count) is not int
                or count != n - unknown
                or len(times) != 4
                or any(type(v) not in (float, int) or not isfinite(v) or v < 0 for v in times)
                or sorted(times) != times
                or times[-1] > peak
                or (not count and any(times))
            ):
                raise ValueError("inconsistent check delay coverage")


def validate(arm, m):
    try:
        value.validate(m)
        stalls.validate(m)
        stalls.validate(m["startup"])
        matched.validate_causes(m)
        validate_pressure(m)
        validate_delay(m["coverage"])
        if (
            m["variant"] != arm["variant"]
            or type(m["sensor_samples"]) is not int
            or sum(v["readings"] for v in m["pressure"]) != m["sensor_samples"]
            or m["startup"]["pages"] != arm["warmup"]
            or m["startup"]["scaling"] is not None
            or m["startup"]["end_ns"] > m["start_ns"]
            or m["controls"] != controls(arm)
            or (
                not arm["shared"]
                and any(k.startswith("shared.") and v for k, v in m["tested"].items())
            )
            or (not arm["reuse"] and any(".window_" in k and v for k, v in m["tested"].items()))
        ):
            raise ValueError("different latency configuration")
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError("missing latency evidence") from exc


def rates(m):
    wall, cpu = m["phase_ns"]["sample"]
    published = sum(m["stages"][s]["published"] for s in value.ROUTES)
    write = m["cache"].get("cache.write_ns", 0)
    return dict(
        sample_ns_per_token=wall / m["decoded_tokens"] if m["decoded_tokens"] else None,
        sample_cpu_ns_per_token=cpu / m["decoded_tokens"] if m["decoded_tokens"] else None,
        sample_ns_per_step=wall / m["decoder_steps"] if m["decoder_steps"] else None,
        write_ns_per_publication=write / published if published else None,
    )


def controls(arm):
    return {k: arm[k] for k in ("shared", "early_checks", "reuse", "native_loops")}
