"""Short installed-layout comparison on private samples. The packer needs only host Python."""

import argparse
import json
import os
from pathlib import Path
from statistics import median
import tempfile
import time
import traceback
import zipfile


def _write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, allow_nan=False, indent=2)+"\n")
    temporary.replace(path)


def _summary(case):
    """Separate whole private images from marginal costs. Never infer a full-save fit."""
    result = {}
    for arm, row in case["arms"].items():
        first, second = row["first"], row["second"]
        if len(second["copies"]) != 2 or first["stage"] != second["stage"]:
            raise ValueError("inconsistent recovery allocation")
        wall = {k: median(w for w, _ in pairs)/1e6 for k, pairs in row["timing"].items()}
        result[arm] = dict(discovery_bytes=first["discovery_bytes"],
                           ratio_to_sample=first["discovery_bytes"]/case["source_bytes"],
                           installed_after_save=second["installed"]["allocated"],
                           shards=first["segment_count"], median_ms=wall,
                           proc_gaps={d: p["proc_gaps"] for d, p in row["peaks"].items() if p.get("proc_gaps")},
                           peak_extra_bytes={d: p["through_replay"] for d, p in row["peaks"].items()})
    return result


def _growth(cases):
    if "reuse" not in cases:
        return None
    small, large = cases["spread"], cases["reuse"]
    events = large["graph"]["events"]-small["graph"]["events"]
    if events <= 0 or small["graph"]["results"] != large["graph"]["results"]:
        raise ValueError("expected a nested sample sharing the result set")
    rates = {"format6": (large["source_bytes"]-small["source_bytes"])/events}
    for arm in small["arms"]:
        rates[arm] = (large["summary"][arm]["discovery_bytes"]-small["summary"][arm]["discovery_bytes"])/events
    return dict(additional_events=events, additional_templates=large["templates"]-small["templates"],
                discovery_bytes_per_additional_event=rates,
                scope="Same results, including different origins, templates, shard and page boundaries")


def _comparison(output, root, state, catalog, size):
    import pyarrow.parquet
    from fixtures.format6_cut import capture
    from scripts import evidence_pilot, profile_storage, storage_peak

    build = profile_storage.installed_build("cpu")
    if os.getenv("OEIS_CODE_REVISION", build["revision"]) != build["revision"]:
        raise ValueError("installed comparison wheel differs from checkout")
    started = time.monotonic()
    print(f"Sampling up to {size} spread events and {size} additional occurrences", flush=True)
    cuts = capture(state, catalog, root, size=size, seed=evidence_pilot.SEED)
    result = dict(samples=cuts, build=build, pyarrow=pyarrow.__version__, capture_seconds=time.monotonic()-started,
                  image=os.environ.get("OEIS_IMAGE_DIGEST"), cases={}, matched=False,
                  scope="Sampled format-6 evidence, test optimizer, warm OS cache possible. No production fit decision.")
    report = output/"storage.json"
    _write(report, result)
    for name, sample in cuts.items():
        count = sample["events"]
        print(f"{name} | authenticating {count} sampled events and preparing the control", flush=True)
        case = result["cases"][name] = dict(arms={}, matched=False)

        def record(design, arm, row):
            source = design["source"]
            case.update(source_bytes=sum(f["allocated"] for f in source["files"]), graph=source["graph"],
                        templates=source["templates"], positions=design["positions"], settings=design["settings"],
                        source_digest=source["source"], oracle=design["oracle"])
            if row["revision"] != build["revision"] or row["work"]["events"] != count:
                raise ValueError("changed installed wheel or work")
            case["arms"][arm] = row
            result["elapsed_seconds"] = time.monotonic()-started
            _write(report, result)
            print(f"{name} {arm} | saved at {result['elapsed_seconds']:.1f}s", flush=True)
            if any(p["proc_gaps"] for p in row["peaks"].values()):
                print(f"{name} {arm} | incomplete /proc access, peak may miss open deleted files", flush=True)

        storage_peak.installed_cut(root, name, count, captured=True, reverse=name == "reuse", record=record)
        case["summary"] = _summary(case)
        case["matched"] = True
        _write(report, result)
        for arm, item in case["summary"].items():
            print(f"{name} {arm} | {item['discovery_bytes']:,} discovery bytes, "
                  f"{item['installed_after_save']:,} installed after save", flush=True)
    result["growth"] = _growth(result["cases"])
    result["matched"] = True
    result["elapsed_seconds"] = time.monotonic()-started
    _write(report, result)
    return result


def compare(output, state, catalog, *, size=256):
    """Put every spill, temporary install and restore on the measured device."""
    output = output.resolve()
    state, catalog = state.absolute(), catalog.absolute()
    if any(p.resolve() != p or output.is_relative_to(p) or p.is_relative_to(output) for p in (state, catalog)):
        raise ValueError("expected disjoint, direct source, catalog and output directories")
    output.mkdir(mode=0o700)
    from unittest.mock import patch

    try:
        with tempfile.TemporaryDirectory(dir=output) as folder:
            with patch.dict(os.environ, TMPDIR=folder, SQLITE_TMPDIR=folder), patch.object(tempfile, "tempdir", folder):
                return _comparison(output, Path(folder), state, catalog, size)
    except Exception as exc:
        # Include the failing catalog dependency and paths. Unrelated exceptions
        # can contain raw source values and stay in the local log.
        error = dict(error=type(exc).__name__, frames=[
            [f.filename, f.name, f.lineno] for f in traceback.extract_tb(exc.__traceback__)])
        if isinstance(exc, ValueError) and str(exc).startswith(
                ("retryable catalog read for ", "invalid sampled b-file path for ")):
            error["reason"] = str(exc)
        _write(output/"error.json", error)
        raise


def pack(output, storage_exit, trace_exit=None):
    """Explicit allowlist. No sampled database, catalog, checkpoint, private log or scratch files."""
    names = ["comparison/storage.json", "comparison/error.json"]
    if trace_exit is not None:
        names.extend(["trial/design.json", "trial/raw.jsonl", "trial/summary.json", "trial/attempt.json"])
    status = dict(storage_exit=storage_exit, trace_exit=trace_exit)
    with zipfile.ZipFile(output/"review.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("status.json", json.dumps(status))
        for name in names:
            path = output/name
            if path.is_file() and path.resolve() == path.absolute():
                archive.write(path, name)
    trace = "trace skipped" if trace_exit is None else f"trace exit {trace_exit}"
    print(f"Review {output/'review.zip'} | storage exit {storage_exit}, {trace}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compare", nargs=2, type=Path, metavar=("STOPPED_FORMAT6", "CATALOG"))
    mode.add_argument("--pack", nargs="+", type=int, metavar="EXIT", help="storage exit and optional trace exit")
    args = parser.parse_args()
    if args.pack:
        if len(args.pack) > 2:
            parser.error("expected storage exit and optional trace exit")
        pack(args.output, *args.pack)
        return
    compare(args.output, *args.compare)


if __name__ == "__main__":
    main()
