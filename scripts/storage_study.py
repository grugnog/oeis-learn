"""Validate frozen training designs, paired observations and observer studies."""

import json

from scripts.profile_workload import is_digest
from scripts.storage_cut import _document, _unique_fields, engine_review

DRAWS = 10_000
SEED = 10
MIN_TAIL_SAMPLES = 100
RATES = {"checks_hour", "steps_hour", "late_checks_hour", "late_steps_hour"}
READ_TAILS = {"point_cold", "point_warm", "donor_cold", "donor_warm"}
TIMED = {"cpu", "live_rates", "save_restore", "install_time", "calibration", "mature_reads"}


def study_designs(directory, scope, target):
    """Each study pins one real v4 freeze per component, including the integration."""
    from scripts.compare_storage import design_error
    from scripts.profile_storage import workloads

    designs = _document(directory, scope["targets"][target])
    if set(designs) != set(scope["builds"]):
        raise ValueError("missing component design")
    for name, design in designs.items():
        if (design_error(design, candidate=True) or design["accelerator"] != target
                or design["arms"][1]["revision"] != scope["builds"][name]
                or design["draws"] != DRAWS or design["pairs"] not in (12, 24, 48)
                or design["repeat"]*6 < MIN_TAIL_SAMPLES or not 6 <= design["waves"] <= 8192
                or design["strata"] != workloads(design["seconds"], design["waves"], stopped=True,
                                                 burst_waves=design.get("burst_waves"))):
            raise ValueError("unmatched host, build or workload")
        pins = design["stopped"]
        if set(pins) != {"control", "held-out"}:
            raise ValueError("missing stopped inputs")
        for pin in pins.values():
            if (len(pin["arms"]) != 2 or pin["source"] != pin["arms"][0]
                    or not all(map(is_digest, (*pin["arms"],pin["workload"])))):
                raise ValueError("unmatched stopped inputs")
        if (pins["control"]["workload"] == pins["held-out"]["workload"]
                or set(pins["control"]["arms"]).intersection(pins["held-out"]["arms"])):
            raise ValueError("reused calibration work")
    return designs


def import_arms(directory, scope, record, *, calibration):
    """Separate pinned end-to-end imports from the equal-layout engine control."""
    from scripts.profile_storage import fingerprint

    engines = engine_review(scope, directory)
    controls = {"reference": engines["reference"]["build"]}
    if engines["disposition"] == "replace":
        controls["engine"] = engines["control"]["build"]
    sources = set()
    for cut in record["held_out"]:
        if calibration:
            selection = _document(directory, cut["evidence"]["provenance"])["calibration"]
            sources.add(fingerprint(selection))
        else:
            sources.add(cut["source"]["inventory"])
    return {f"import/{label}/{src}":build for label,build in controls.items() for src in sources}


def required_cells(gate, design, imports):
    strata = design["strata"]
    work = {k for k in strata if k.endswith("/work")}
    time = {k for k in strata if k.endswith("/time")}
    return {
        "cpu":work, "equal_work":work, "save_restore":work, "live_rates":time,
        "peak":work | time, "parity":work | time,
        "calibration":work | time | set(imports), "install_time":set(imports),
        "mature_reads":set(strata)-work-time, "live_slopes":{"repeated","mixed","unique"},
        "accuracy":{"observer"},
    }.get(gate, {gate})


def timings(pair, metrics, design, control, *, calibration):
    """Reduce post-reconciliation values in collection order, exactly as in the matrix."""
    from scripts.compare_storage import paired

    name = pair["stratum"]
    if not isinstance(pair["samples"], list) or len(pair["samples"]) != 2*(6 if calibration else design["pairs"]):
        raise ValueError("wrong pair budget")
    series = {k: [] for k in metrics}
    for index, sample in enumerate(pair["samples"]):
        i, position = divmod(index, 2)
        arm = position ^ (i % 2)
        build = control if calibration or not arm else design["arms"][1]["revision"]
        if (sample["calibration"] is not calibration or sample["stratum"] != name
                or sample["work"] != pair["work"] or sample["build"] != build
                or (sample["pair"],sample["position"],sample["arm"]) != (i,position,arm)
                or set(sample["values"]) != metrics):
            raise ValueError("swapped metric, work, order or build")
        for key, value in sample["values"].items():
            if key in READ_TAILS | {"save", "restore"}:
                per_block = 8 if key.endswith("_warm") else 2 if key == "save" else 1
                if len(value) != per_block*design["repeat"]:
                    raise ValueError("missing or unmatched tail block")
            series[key].append(dict(sample, value=value))
    results = {k:paired(v, k, calibration=calibration, count=design["pairs"]) for k,v in series.items()}
    if (results != pair["bounds"] or any("ratio" not in r for r in results.values())
            or pair["reference"] != {k: v["reference"] for k, v in results.items()}
            or pair["candidate"] != {k: v["observed"] for k, v in results.items()}):
        raise ValueError("unmatched sample statistic, interval or decision")
    # In Python a boolean compares equal to the numeric values zero and one.
    for k, m in pair["bounds"].items():
        scalars = (m["reference"], m["observed"], m["ratio"], m["lower"], m["upper"], *m["orders"],
                   pair["reference"][k], pair["candidate"][k])
        if (m["calibration"] is not calibration or any(type(x) not in (int, float) for x in scalars)
                or any(type(m[field]) is not int for field in ("seed", "draws", "pairs", "samples_per_arm"))):
            raise ValueError("invalid paired statistic")
    return results


def _variety_cells(observations, *, compare_duplicates=False):
    from fixtures.storage_variety import SIZES, mixes, evaluate_cell

    cells = {(size, mix): {} for size in SIZES for mix in mixes}
    estimates = {}
    for item in observations:
        key, seed = (item["count"], item["mode"]), item["seed"]
        if (type(key[0]) is not int or type(key[1]) is not str or type(seed) is not int
                or key not in cells or seed in cells[key] or type(item["observations"]) is not int
                or item["observations"] != key[0] * mixes[key[1]]):
            raise ValueError("changed variety design, missing draws or duplicate seed")
        if compare_duplicates and estimates.setdefault((key[0], seed), item["estimate"]) != item["estimate"]:
            raise ValueError("changed estimate on duplicate or reordered stream")
        cells[key][seed] = item["estimate"], item["bytes"]
    return {f"{size}/{mix}": evaluate_cell(series, size) for (size, mix), series in cells.items()}


def variety_accuracy(path):
    """Check one observation per predeclared seed in every cell, independent of speed."""
    with path.open() as stream:
        return _variety_cells(json.loads(line, object_pairs_hook=_unique_fields) for line in stream)


def accuracy(directory, scope, build, pair):
    from fixtures.storage_variety import SEEDS
    from oeis_learn.novelty import ESTIMATOR

    matrix = _document(directory, pair["matrix"])
    observer = scope["observer"]
    candidate = pair["candidate"]
    if (matrix["build"] != build or matrix["method"] != ESTIMATOR or observer["method"] != ESTIMATOR
            or not isinstance(observer["period"],str) or not observer["period"].strip()
            or matrix["period"] != observer["period"] or not is_digest(candidate["state"])
            or not is_digest(candidate["decisions"]) or candidate["decisions"] != pair["reference"]["decisions"]
            or candidate["state"] != candidate["duplicate"] or candidate["state"] != candidate["reopened"]):
        raise ValueError("unmatched observer, period or replay evidence")
    cells = _variety_cells(matrix["rows"], compare_duplicates=True)
    if not all(cell["pass"] for cell in cells.values()):
        raise ValueError("incomplete or failed observer study")
    return dict(cells=len(cells), seeds=len(SEEDS), largest_bytes=max(c["largest_bytes"] for c in cells.values()))
