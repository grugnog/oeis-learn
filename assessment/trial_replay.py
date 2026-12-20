"""Ordered, private inputs and first divergent field for controlled comparisons."""

from pathlib import Path
from random import Random

from .sampler_files import atomic_output
from .trial_records import canonical, digest

CONGESTED = ((14000, 20000), (45000, 51000), (155000, 162000))
SPLIT = (2, 12, 12)


def workload(inputs, *, source="fixture", split=SPLIT, diagnostic=False, **settings):
    return dict(source=source, ordered=digest(inputs), split=list(split), batches=[64, 32],
                regions=[list(pair) for pair in CONGESTED], seeds=[731], cache="fresh copy",
                writer="reference", fitting="z3", clock="diagnostic" if diagnostic else "active",
                tolerance=0, changes=[], **settings)


def _first(a, b, path):
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        for k in sorted(a.keys() | b.keys(), key=canonical):
            child = f"{path}.{k}"
            if k not in a or k not in b:
                return child
            if (field := _first(a[k], b[k], child)) is not None:
                return field
        if canonical(list(a.keys())) != canonical(list(b.keys())) and canonical(a) != canonical(b):
            return path
    elif isinstance(a, (list, tuple)):
        for i, (left, right) in enumerate(zip(a, b)):
            if (field := _first(left, right, f"{path}[{i}]")) is not None:
                return field
        if len(a) != len(b):
            return f"{path}[{min(len(a), len(b))}]"
    elif canonical(a) != canonical(b):
        return path


def compare(a, b, directory=None):
    field = _first(a, b, "")
    if field is None:
        return None
    case = digest([a,b])
    if directory:
        with atomic_output(Path(directory) / case) as stream:
            stream.write(canonical([a, b]))
    return dict(field=field, case=case)


def fixed_replay():
    """Fixed signed positions, legal programs, duplicates and external completion order."""
    from oeis_learn import _native
    rng = Random(731)
    page = ["$index", "(int 0)", "(add $index (int 1))", "$index"] * 2
    pending = list(range(len(page)))
    events = []
    for tick, cursor in enumerate((1,0,2,4,3,7,6,5)):
        draw = rng.randrange(len(page))
        program = f"(program (return {page[draw]}))"
        pending.remove(cursor)
        result = _native.execute(program, [str(cursor - 3)])
        events.append(dict(cursor=cursor, structure=program, draw=draw, result=result,
                           source="independent", indices=[cursor-3], bindings=[], logical=tick,
                           pending=pending.copy(), version=0, save=digest(rng.getstate())))
    return events


def historical(summary):
    """Keep worker service available independently of optional attribution."""
    w = summary["windows"]["system"]
    kinds = {r["kind"] for r in summary["diagnostics"]}
    missing = {}
    if "native" not in kinds:
        missing["native"] = "no decoded samples"
    if not any(r.get("measured_bytes") for r in summary["capacity"]):
        missing["traffic"] = "no usable measured counter"
    if not w.get("between_pauses"):
        missing["between_pauses"] = "incomplete pause boundaries"
    return dict(service_ns={k: row.get("service_ns") for k,row in w["stages"].items()},
                rate=w["proposals_per_second"], missing=missing)


def matched(left, right):
    """Service can overlap elapsed time, so it never enters the exposure denominator."""
    return all(left.get(field) and left[field] == right.get(field) for field in ("split","region"))
