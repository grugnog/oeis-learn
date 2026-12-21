"""Frozen, exploratory comparisons. Only aggregate evidence leaves the workstation."""

import json
import re
from statistics import median
from zipfile import ZIP_DEFLATED, ZipFile

from ..sampler_files import atomic_output
from ..trial_records import digest

CAP = 30 << 20
PANELS = ("allocation", "compilation", "cache", "admission")


def schedule(mode, *, pages=12_000, templates=2048, incoming=False):
    if mode == "solver" and templates > 0:
        panels = ["archive", "requests"] if incoming else ["archive"]
        return dict(
            mode=mode,
            templates=templates,
            incoming=incoming,
            arms=[dict(kind=p, name=p) for p in panels],
        )
    if mode != "hip" or pages < 1:
        raise ValueError("invalid study or work count")
    arms = [dict(name="capture", kind="capture")]
    # Balance early/late placement of isolated controls and loaded observations.
    for i, panel in enumerate(PANELS):
        for busy in (bool(i % 2), not i % 2):
            arms.append(
                dict(name=panel + ("-busy" if busy else "-idle"), kind=panel, pressure=busy)
            )
    variants = {
        key: dict(manager=manager, runtime=runtime, split=[2, 12, checks])
        for key, (runtime, checks, manager) in zip(
            "ABCDEFGH",
            (
                (runtime, checks, manager)
                for runtime, checks in (
                    ("reference", 12),
                    ("indexed", 12),
                    ("pooled", 12),
                    ("reference", 14),
                )
                for manager in ("python", "rust")
            ),
            strict=True,
        )
    }
    for block, keys in enumerate(("A", "ABCDEFGH", "HGFEDCBA")):
        for key in keys:
            arms.append(
                dict(
                    kind="application",
                    name=f"app-{block}-{key}",
                    variant=key,
                    block=block,
                    pages=pages,
                    warmup=max(1, pages // 10),
                    **variants[key],
                )
            )
    return dict(mode=mode, pages=pages, arms=arms)


def _rates(m):
    if m["ns"] <= 0 or m["proposals"] <= 0 or any(s["residual"] for s in m["stages"].values()):
        raise ValueError("unbalanced application work")
    return dict(
        submissions_per_s=m["proposals"] * 1e9 / m["ns"],
        pages_per_s=m["pages"] * 1e9 / m["ns"],
        stage_completions_per_s=m["completed"] * 1e9 / m["ns"],
        updates_per_s=m["optimizer_steps"] * 1e9 / m["ns"],
        pending_change=sum(s["closing"] - s["opening"] for s in m["stages"].values()),
        worker_failures=m["worker_failures"],
        replacements=m["replacements"],
    )


def compare(arms, results):
    blocks = {}
    for arm in arms:
        if arm["kind"] != "application" or arm["name"] not in results:
            continue
        m = results[arm["name"]]
        if any(
            m.get(k, arm[k]) != arm[k] for k in ("pages", "warmup", "manager", "runtime", "split")
        ):
            raise ValueError("wrong application work or configuration")
        blocks[arm["block"], arm["variant"]] = _rates(m)
    comparisons = {}
    # Include incremental runtime effects, both manager effects and both allocations.
    for x, y in ("BA", "CA", "DB", "DC", "EC", "FD", "FE", "GA", "HB", "HG", "EA", "FA", "DA"):
        pairs = [
            (blocks[i, x], blocks[i, y]) for i in (1, 2) if (i, x) in blocks and (i, y) in blocks
        ]
        if pairs:
            comparisons[f"{x}/{y}"] = {
                **{
                    k + "_gain": [a[k] / b[k] - 1 if b[k] else None for a, b in pairs]
                    for k in pairs[0][0]
                    if k.endswith("_per_s")
                },
                **{
                    k: [a[k] for a, _ in pairs]
                    for k in ("pending_change", "worker_failures", "replacements")
                },
            }
    refs = [r["submissions_per_s"] for (_, name), r in blocks.items() if name == "A"]
    if len(refs) > 1:
        comparisons["reference"] = dict(
            submissions_per_s=refs, spread=(max(refs) - min(refs)) / median(refs)
        )
    return comparisons


def _check(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "guest" and isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v):
                continue
            if k in {
                "assignment",
                "structure",
                "ground",
                "prompt",
                "terms",
                "entry",
                "jobs",
                "executable",
                "guest",
                "cases",
                "inputs",
                "state",
                "path",
                "binding",
            }:
                raise ValueError(f"private field {k}")
            _check(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _check(v)
    elif isinstance(value, str) and (value.startswith("/") or "(program " in value):
        raise ValueError("private string in review")


def _review(key, plan, rows, verified, revision):
    _check(rows)
    config = {k: v for k, v in plan.items() if k != "arms"}
    if (
        schedule(**config) != plan
        or not re.fullmatch("[0-9a-f]{64}", key)
        or not re.fullmatch("[0-9a-f]{40}", revision)
        or [r["name"] for r in rows] != [a["name"] for a in plan["arms"][: len(rows)]]
    ):
        raise ValueError("inconsistent comparison schedule")
    results = {row["name"]: row["metrics"] for row in rows}
    return dict(
        key=key,
        revision=revision,
        plan=plan,
        rows=rows,
        verified=verified,
        complete=verified and len(rows) == len(plan["arms"]),
        comparisons=compare(plan["arms"], results),
        decision="exploratory",
    )


def write(path, key, plan, rows, verified, revision):
    result = _review(key, plan, rows, verified, revision)
    result["digest"] = digest(result)
    raw = json.dumps(result, allow_nan=False, sort_keys=True).encode()
    if len(raw) > CAP:
        raise ValueError("aggregate results exceed the review budget")
    with atomic_output(path) as stream, ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("measurements.json", raw)
    return result


def read(path):
    with ZipFile(path) as z:
        if z.namelist() != ["measurements.json"] or z.infolist()[0].file_size > CAP:
            raise ValueError("invalid short review")
        value = json.loads(z.read("measurements.json"))
    checksum = value.pop("digest", None)
    if checksum != digest(value) or value != _review(
        value["key"], value["plan"], value["rows"], value["verified"], value["revision"]
    ):
        raise ValueError("invalid short review")
    return dict(value, digest=checksum)
