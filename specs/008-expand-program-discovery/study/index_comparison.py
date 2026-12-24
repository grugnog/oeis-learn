"""Compare complete visible recipient sets. The check path takes no timings."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from importlib.metadata import version
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile

from inputs import Export, MANIFEST, check
from joins import measure
from panels import SEEDS
from probe_inputs import HISTORICAL, GUEST
from replay import Result, capture, run
from workloads import paired

HERE = Path(__file__).resolve().parent
PACKED = {
    "current": ["all"], "asc": ["all"], "desc": ["all"], "greedy": ["all"],
    "endpoint": ["all", "compressed", "direct1", "direct8", "direct64"],
    "dense": ["all", "known", "adaptive", "direct32", "direct1024"],
    "roaring": ["all", "direct32", "direct1024"],
}
GROUPS = {
    "orders": ("current", "asc", "desc", "greedy", "endpoint"),
    "postings": ("current", "dense", "roaring"),
    "joins": ("duckdb", "polars"),
    "native": ("current", "production"),
}
PINS = dict(HISTORICAL, **{
    "current": "c5033dc7b84a8ad7fd1102e49554a43f12d1b798f4f5872aa502ee0621641f16",
    "cost": "65ed00f34c6002f992e9af9286c107410dd5a4f98618c504b59b02d22ed35bbc",
    "ascending": "dea8986605cf7064a13e21a49dc6f5f0562de1b0fedf8da27fde5eae9dc8dc0e",
    "truth.json": "92a8a2648f1a68c0f0346bff4b621194ba0a7b78f8d92fc20c9a6908b58e6e0e",
    "queries.jsonl": "a3f89d0a5020120b6b8e718c0509a515044249f0f591a01ca7efe952271e103e",
})


def compile_indexes(pack):
    subprocess.run(["rustc", "--edition=2021", "-O", HERE / "indexes.rs", "-o", pack / "bench"],
                   check=True)


def production(export, seed, timed):
    """Same ordered probes and exact recipient assertions as ranges.py."""
    from oeis_learn import _native, matching
    from ranges import build, verify

    with tempfile.TemporaryDirectory(dir=".") as scratch, ExitStack() as stack:
        root = Path(scratch)
        source = Export(export)
        receipt, construction = measure(timed, lambda: build(source, root))

        def open_index():
            path = stack.enter_context(matching.open_ranges(root, receipt))
            return _native.CatalogIndex(path, receipt["digest"])

        index, mapping = measure(timed, open_index)
        cases = list(map(json.loads, Path("queries.jsonl").read_bytes().splitlines()))
        offset = seed % len(cases)
        cases = cases[offset:] + cases[:offset]

        def evaluate(batch):
            return [verify(index, [q])["calls"] for q in batch]

        calls, cold = measure(timed, lambda: evaluate(cases))
        if timed:
            runs, warm = measure(True, lambda: [evaluate(cases) for _ in range(4)])

            def parallel():
                with ThreadPoolExecutor(2) as pool:
                    a, b = pool.map(evaluate, (cases[:64], cases[64:]))
                return a + b

            shared, concurrent = measure(True, parallel)
            if any(run != calls for run in [*runs, shared]):
                raise ValueError("inconsistent repeat probes")
        else:
            warm = concurrent = [0, 0]
        return dict(engine="production", build=construction, mapping=mapping, cold=cold,
                    warm4=warm, two_readers=concurrent, receipt=receipt,
                    index_bytes=(root / receipt["digest"]).stat().st_size,
                    peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    calls=calls[-offset:] + calls[:-offset])


def worker(pack, arm, seed, operation, export):
    """One isolated child per arm. No process, mutable cache or output is shared."""
    reverse = seed in SEEDS and SEEDS.index(seed) % 2 == 1
    if arm in PACKED:
        variants = PACKED[arm][::-1] if reverse else PACKED[arm]
        cmd = [pack / "bench", arm, operation, str(seed), *variants]
    elif arm == "production":
        cmd = [sys.executable, __file__, "_production", export, str(seed), operation]
    else:
        cmd = [sys.executable, HERE / "joins.py", arm, operation, str(seed), str(int(reverse))]
    raw = subprocess.check_output(cmd, cwd=pack, env=dict(os.environ, POLARS_MAX_THREADS="1"))
    return list(map(json.loads, raw.splitlines()))


def evaluate(pack, truth, arm, seed, *, timed=False, export=None):
    rows = worker(pack, arm, seed, "time" if timed else "check", export)
    work, counts = {}, {}
    for row in rows:
        name = row.pop("engine")
        if error := row.get("mismatch"):
            return Result(work, counts, mismatch=f"{name} {error}")
        if arm != "production":
            # Compare every sorted list before reducing the observation. The
            # native arm checks the original A numbers inside ranges.verify.
            actual = row.pop("hits")
            if actual != truth:
                return Result(work, counts, mismatch=f"{name} differs from row oracle")
        if len(row["calls"]) != len(truth):
            raise ValueError("missing probe counts")
        work[name] = row
        counts[name] = [dict(queries=len(block), matches=sum(map(len, block)),
                             extra_calls=sum(row["calls"][i:i + 64]))
                        for i in range(0, len(truth), 64) if (block := truth[i:i + 64])]
    variants = len(PACKED[arm]) if arm in PACKED else (1 if arm == "production" else 2)
    if len(counts) != variants:
        raise ValueError("incomplete set of challengers")
    return Result(work, counts)


def check_all(pack, export=None):
    truth = json.loads((pack / "truth.json").read_bytes())
    arms = [*PACKED, "duckdb", "polars"]
    if export:
        arms.append("production")
    counts = {}
    for arm in arms:
        result = evaluate(pack, truth, arm, 0, export=export)
        if result.mismatch:
            raise ValueError(result.mismatch)
        counts.update(result.outcomes)
    return counts


def report(summary):
    """Keep individual paired units, CPU and elapsed clocks in matching order."""
    samples = {}
    for key in summary["timing_pairs"]:
        observation = summary["pairs"][key]
        unit = observation["unit"]
        for arm in observation["observations"]:
            if arm["arm"] in summary["unsafe"]:
                continue
            for name, row in arm["work"].items():
                item = dict(seed=unit["seed"], peak_kib=row["peak_kib"],
                            counts=arm["outcomes"][name], build_ms=[x / 1e6 for x in row["build"]])
                if "prepare" in row:
                    item["prepare_ms"] = [x / 1e6 for x in row["prepare"]]
                if "mapping" in row:
                    item["mapping_ms"] = [x / 1e6 for x in row["mapping"]]
                for phase in ("cold", "warm", "warm4", "two_readers", "verification", "warm_verification"):
                    if phase in row:
                        scale = len(row["calls"]) * (4000 if phase == "warm4" else 1000)
                        item[phase + "_us"] = [x / scale for x in row[phase]]
                samples.setdefault(unit["name"], {}).setdefault(name, []).append(item)
    return samples


def benchmark(pack, destination, groups, export):
    truth = json.loads((pack / "truth.json").read_bytes())
    units = [u for group in groups for u in paired([group], GROUPS[group])]
    files = ["indexes.rs", "probe_inputs.py", "index_comparison.py", "joins.py",
             "workloads.py", "ranges.py"]
    code = {p: capture.file_digest(HERE / p) for p in files}
    code["bench"] = capture.file_digest(pack / "bench")
    features = {"rustc": subprocess.check_output(["rustc", "-V"], text=True).strip()}
    if "joins" in groups:
        features.update({engine: version(engine) for engine in ("polars", "duckdb")})
    if "native" in groups:
        from oeis_learn import _native, matching
        if not export:
            raise ValueError("missing verified export for production build")
        code["native"] = capture.file_digest(Path(_native.__file__))
        code["matching"] = capture.file_digest(Path(matching.__file__))
    receipts = dict(panel=PINS, code=code, catalog=MANIFEST, guest=GUEST, model=None,
                    features=features, split="04-visible-001.zip")
    settings = dict(groups=groups, scope="visible only", clocks=["elapsed_ns", "cpu_ns"],
                    readers=[1, 2], database_threads=1, order="rotate all 128 queries by seed")

    def execute(unit, arm):
        return evaluate(pack, truth, arm, unit.seed, timed=True, export=export)

    summary = run(destination, receipts, settings, units, execute)
    capture.write(destination / "samples.json", dict(study=summary["study"], groups=report(summary)))
    print(json.dumps({k: summary[k] for k in ("completed", "pending", "unsafe", "retry_timing", "unverified_timing")}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["_production"]:
        try:
            output = production(sys.argv[2], int(sys.argv[3]), sys.argv[4] == "time")
        except ValueError as exc:
            output = dict(engine="production", mismatch=str(exc))
        print(json.dumps(output))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("operation", choices=["check", "time"])
        parser.add_argument("pack", type=Path)
        parser.add_argument("--export", type=Path)
        parser.add_argument("--destination", type=Path)
        parser.add_argument("--groups", nargs="+", choices=GROUPS, default=list(GROUPS))
        args = parser.parse_args()
        folder = args.pack.resolve()
        source = args.export.resolve() if args.export else None
        for path, expected in PINS.items():
            check(folder / path, expected)
        if args.operation == "check":
            compile_indexes(folder)
            print(json.dumps(check_all(folder, source), indent=2))
        elif args.destination:
            benchmark(folder, args.destination, args.groups, source)
        else:
            parser.error("--destination is required for timed runs")
