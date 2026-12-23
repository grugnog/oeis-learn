"""Three reference pairs. Preserve unsuccessful measurements for review."""

from math import isfinite
from statistics import median

from ..trial_metrics import gain_status
from . import value

ORDER = ("RC", "CR", "RC")
DEADLINES = {"solver_wall_timeout", "stateful_wall_timeout"}
ABNORMAL = {"worker_loss", "handler_error", "transport_timeout", "audit_wall_timeout"}


def schedule():
    arms = [
        dict(
            kind="application",
            name=f"app-{block}-{key}",
            variant=key,
            block=block,
            matched=True,
            finalist=True,
            coverage=True,
            solver="z3",
            split=[2, 12, 14],
            warmup=24_000,
            min_warmup=300,
            seconds=3900,
            manager="python" if key == "R" else "rust",
            runtime="reference" if key == "R" else "pooled",
        )
        for block, keys in enumerate(ORDER, 1)
        for key in keys
    ]
    return dict(mode="matched", arms=arms)


def _timeline(arm, m):
    # Active ns, catalog pass, usable, pages, submissions, model version,
    # pending, generation, worker failures, tokens and optimizer updates.
    samples = m["samples"]
    initial = m["startup"]["initial"]
    if len(samples) < 2 or any(
        len(row) != 11 or any(type(n) is not int or n < 0 for n in row)
        for row in [initial, *samples]
    ):
        raise ValueError("missing matched coordinates")
    start, end = samples[0], samples[-1]
    limit = arm["seconds"] * 1_000_000_000
    for left, right in zip([initial, *samples[:-1]], samples):
        if (
            left[1:3] > right[1:3]
            or any(left[k] > right[k] for k in (3, 4, 5, 7, 8, 9, 10))
            or (left is not initial and not left[0] < right[0])
        ):
            raise ValueError("matched counter reset")
    if (
        not isfinite(m["active_s"])
        or start[0] != 0
        or not samples[-2][0] < limit <= end[0] <= round(m["active_s"] * 1e9)
        or start[1:3] != m["region"]
        or end[1:3] != m["end_region"]
        or start[3] - initial[3] != m["warmup"]
        or start[7] != m["checkpoint"]["prior"]
        or end[7] != m["routine"][-1]["generation"]
        or end[5] != m["end_version"]
        or any(
            end[k] - start[k] != m[key]
            for k, key in (
                (3, "pages"),
                (4, "proposals"),
                (8, "worker_failures"),
                (9, "decoded_tokens"),
                (10, "optimizer_steps"),
            )
        )
        or any(
            type(m["restart"][k]) is not int or m["restart"][k] < 0
            for k in ("submissions", "completions")
        )
    ):
        raise ValueError("inconsistent matched coordinates")


def validate_causes(m, *extra):
    for part, expected in [(m["startup"], m["warmup_worker_failures"])] + [
        (part, part["worker_failures"]) for part in (m, *extra)
    ]:
        counts = part["causes"]
        if (
            not isinstance(counts, dict)
            or counts.keys() - (DEADLINES | ABNORMAL)
            or any(type(n) is not int or n <= 0 for n in counts.values())
            or sum(counts.values()) != expected
        ):
            raise ValueError("unreconciled failure causes")


def validate(arm, m):
    value.validate(m)
    try:
        saves = m["routine"]
        final = m["checkpoint"]
        previous = final["prior"]
        if (
            not saves
            or m["variant"] != arm["variant"]
            or m["warmup"] != arm["warmup"]
            or not arm["seconds"] <= m["active_s"]
            or any(type(n) is not int or n < 0 for n in m["region"] + m["end_region"])
            or len(m["region"]) != 2
            or len(m["end_region"]) != 2
            or m["end_region"] < m["region"]
        ):
            raise ValueError("incomplete matched work")
        _timeline(arm, m)
        validate_causes(m, final, m["restart"])
        version = m["samples"][0][5]
        for save in saves:
            if (
                save["generation"] != previous + 1
                or not 0 < save["ns"] <= m["ns"]
                or not version <= save["version"] <= m["end_version"] <= final["version"]
            ):
                raise ValueError("inconsistent routine checkpoint")
            version = save["version"]
            previous += 1
        if final["generation"] not in (previous + 1, previous + 2):
            raise ValueError("missing final publication")
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("missing matched evidence") from exc


def between_pauses(m):
    """Exclude whole sampling intervals containing a save or a full collection."""
    from scripts.profile_review import between_pauses as summarize

    if m["stalls"]["missing"]:
        return None
    # The discovery clock starts just before and ends just after the
    # measured monotonic interval. Expand each collection by the full
    # uncertainty at the left boundary plus a microsecond for rounding.
    margin = max(0, round(m["active_s"] * 1e9) - m["ns"]) + 1000
    timeline = [
        {
            "pass": "system",
            "kind": "gc",
            "generation": 2,
            "start_ns": event["start_ns"] - m["start_ns"] - 1000,
            "end_ns": event["end_ns"] - m["start_ns"] + margin,
        }
        for event in m["stalls"]["events"]
    ]
    saves = {s["generation"]: s["ns"] / 1e9 for s in m["routine"]}
    for left, right in zip(m["samples"], m["samples"][1:]):
        timeline.append(
            {
                "pass": "system",
                "kind": "work",
                "start_ns": left[0],
                "end_ns": right[0],
                "submissions": right[4] - left[4],
                "saves_s": sum(v for k, v in saves.items() if left[7] < k <= right[7]),
            }
        )
    return summarize(
        {
            "proposals": m["proposals"],
            "save_stalls": sum(saves.values()),
            "counters": {"gc_generation_2_collections": m["stalls"]["collections"]},
        },
        timeline,
    )


def assess(arms, results, comparison):
    """Report variation and the guard observations, never automatic promotion."""
    single = len(arms) == 2 and arms[1].get("native_loops")
    if len(results) != len(arms) or not (single or len(arms) == 6):
        return
    grouped = {key: [results[a["name"]] for a in arms if a["variant"] == key] for key in "RC"}
    refs = [m["proposals"] / m["active_s"] for m in grouped["R"]]
    gain = median(comparison["submissions_per_s_gain"])
    spread = (max(refs) - min(refs)) / median(refs)
    flags = set()
    if len({tuple(m["region"]) for m in results.values()}) != 1:
        flags.add("catalog_alignment")
    for a in arms:
        m = results[a["name"]]
        start = m["startup"]
        if start["end_ns"] - start["start_ns"] < a["min_warmup"] * 1e9 or any(
            start["initial"][k] >= m["samples"][0][k] for k in (4, 9, 10)
        ):
            flags.add("warmup")
        if not m["restart"]["submissions"] or not m["restart"]["completions"]:
            flags.add("restart_work")
        if any(
            part["causes"].keys() & ABNORMAL
            for part in (m["startup"], m, m["checkpoint"], m["restart"])
        ):
            flags.add("unexpected_failure")
        if m["end_version"] <= m["routine"][-1]["version"]:
            flags.add("post_save_update")
        if m["restart"]["final_version"] <= m["checkpoint"]["version"]:
            flags.add("restart_update")
        if any(s["lost"] or s["failed"] for s in m["stages"].values()):
            flags.add("worker_loss")
        if m["stalls"]["missing"]:
            flags.add("incomplete_gc_history")
    for key, get in (
        ("save", lambda m: median(s["ns"] for s in m["routine"])),
        (
            "direct_p95",
            lambda m: (
                m["coverage"]["wait_ns"]["admit"][2]
                if m["coverage"]["wait_ns"]["admit"][0]
                and not m["coverage"]["unknown_waits"]["admit"]
                else None
            ),
        ),
    ):
        controls, candidates = ([get(m) for m in grouped[k]] for k in "RC")
        if not all(controls + candidates):
            flags.add(key + "_unknown")
        elif median(candidates) > median(controls) * 1.05:
            flags.add(key)
    if single:
        comparison.update(
            single_gain=gain,
            reached_target=gain >= 0.25,
            review_flags=sorted(flags),
            rate_screen="unreplicated",
        )
        return
    comparison.update(
        median_gain=gain,
        reference_spread=spread,
        rate_screen=gain_status(gain, spread),
        reached_target=gain >= 0.25,
        review_flags=sorted(flags),
    )
