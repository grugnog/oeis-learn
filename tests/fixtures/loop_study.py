"""CPU study inputs for the optional loop rules. No discovery or training writes."""
from collections import Counter
from hashlib import sha256
import json
import random
import zipfile

from oeis_learn import _native

RULES = ("loop-counter", "loop-range", "loop-bound")
ARMS = ((), *((name,) for name in RULES), RULES)
# The pre-existing panel of discarded loops. Work IDs within the attached
# capture are stable, unlike a new filter based on trial success.
CONTROL = {
    "direct": (1352, 1834, 3178, 23, 1644, 1389, 1637, 188, 823, 2402, 2696, 712, 2644, 2376,
               3367, 2615, 3445, 922, 3614, 3654, 3710, 514, 4100, 2980, 4066, 4185),
    "backlog": (2580, 1490, 301, 1295, 267, 2152, 1770, 2868, 5205, 3204, 5304, 569, 766, 536,
                3145, 4027, 4953, 2088, 1230, 251, 705, 2472, 1986, 2291, 3068, 3859, 2714,
                762, 4338, 2897, 898, 775, 977, 632, 2934, 4734, 1399, 5126, 3641, 3346,
                4514, 5369, 3472, 1916, 1249, 3541, 866, 2905),
}
STRESS = (-10, -1, 0, 1, 2, 3, 7, 10, 20, 21, 50, 99, 100, 101, 500, 999, 1000, 2000, 5000,
          10000, 20000, 50000, 65069, 100000, 250000, 500000, 2147483646, 2147483647,
          2147483648, 2147483649, 10**40)
RESOURCES = {"fuel_exhausted", "memory_exhausted"}


def controls(capture):
    with zipfile.ZipFile(capture) as z:
        for side, ids in CONTROL.items():
            jobs = {row["id"]: row["selected"] for row in json.loads(z.read(f"{side}/jobs.json")) if row["id"] in ids}
            for work in ids:
                source, assignment, rules = jobs[work]
                if rules != dict(abi="oeis.big.v1", fuel=16000000, memory_bytes=67108864):
                    raise ValueError("incompatible capture rules")
                yield f"{side}/{work}", source, assignment, STRESS


def generated(holdout):
    """Complete constructed sources. Group rebinding and all arms by family."""
    expressions = ("(increment (get $c0))", "(increment (to_control (param.get p0)))",
                   "(to_control $index)", "(increment (increment (get $c0)))",
                   "(select (eq $index (int 0)) (get $c0) (to_control (param.get p0)))")
    for i, expr in enumerate(expressions):
        for j in range(4):
            family = f"counted/{i}/{j}"
            key = sha256(("holdout/v1/" + family).encode()).hexdigest()
            if (int(key, 16) % 5 == 0) != holdout:
                continue
            rng = random.Random(f"511/{family}")
            update = f"(set $b0 (add (get $b0) (to_bigint {expr})))"
            if j == 1:
                update = f"(if (lt $index (int 1)) (then {update}) (else ))"
            elif j == 2:
                update = f"(loop $c1 (increment (control 1)) {update})"
            # Give each family a distinct surviving polynomial, including
            # when its unused loop vanishes. Keep all four bindings together.
            power = "$index"
            for _ in range(i):
                power = f"(mul $index {power})"
            for _ in range(j):
                power = f"(add (int 1) {power})"
            offset = "(get $b0)" if j == 3 else "(param.get p0)"
            extra = "(local $c1 control) " if j == 2 else ""
            source = (f"(program (local $b0 bigint) (local $c0 control) {extra}"
                      f"(set $b0 (param.get p0)) (loop $c0 (to_control $index) {update}) "
                      f"(return (add {power} {offset})))")
            for binding in (rng.randint(2, 100), -1, 2147483647, 2147483648):
                # Each finite source ends here. Include signed starts, gaps and
                # all later positions even when the first conversion fails.
                yield family, source, [str(binding)], range(-3, 125, 2)


def package(source, assignment, extra):
    result = json.loads(_native.normalize(source, [*_native.DISCOVERY_REWRITE_RULES, *extra], assignment))
    return result["trace"], _native.frozen_package(result["structure"], result["assignment"])


def execute(executable, guest, inputs):
    return json.loads(_native.execute_frozen(executable, guest, inputs))


def impact(a, b):
    if a["index"] != b["index"]:
        raise ValueError("comparison alignment")
    left, right = a["outcome"], b["outcome"]
    if left in RESOURCES and right in RESOURCES:
        return "dual"
    if left in RESOURCES or right in RESOURCES:
        if "invalid_operation" in (left, right):
            return "hidden"
        if "value" in (left, right):
            return "recovered" if left in RESOURCES else "lost"
        raise ValueError("unknown outcome")
    if a != b:
        return "semantic"
    if left not in ("value", "invalid_operation"):
        raise ValueError("unknown outcome")
    return left


def compare(rows):
    """One row per source and rule set. Keep equal higher-fuel diagnostics separate."""
    guest = _native.guest_bytes()
    for family, source, assignment, positions in rows:
        inputs = list(map(str, positions))
        original = _native.frozen_package(source, assignment)
        base = execute(original, guest, inputs)
        seen = {original: base}
        diagnostics = {}
        for extra in ARMS:
            trace, trial = package(source, assignment, extra)
            if not extra:
                incumbent = trial
            if trial not in seen:
                seen[trial] = execute(trial, guest, inputs)
            pairs = list(zip(base, seen[trial], strict=True))
            assert len(pairs) == len(inputs)
            counts = Counter(impact(a, b) for a, b in pairs)
            obscured = [a["index"] for a, b in pairs if a["outcome"] in RESOURCES or b["outcome"] in RESOURCES]
            higher = Counter()
            if obscured and trial != original:
                for executable in (original, trial):
                    key = executable, tuple(obscured)
                    if key not in diagnostics:
                        loaded = json.loads(executable)
                        loaded["rules"]["fuel"] = 64000000
                        diagnostics[key] = execute(json.dumps(loaded), guest, obscured)
                high = [diagnostics[e, tuple(obscured)] for e in (original, trial)]
                higher.update(impact(a, b) for a, b in zip(*high, strict=True))
                assert sum(higher.values()) == len(obscured)
            yield dict(family=family, binding=assignment, rules=extra, trace=trace, changed=trial != original,
                       incremental=trial != incumbent, counts=counts, higher=higher)


def long_control(capture, panel, reference_stop):
    """Reproduce the isolated long-control observations. No inference earns a receipt."""
    guest = _native.guest_bytes()
    assert sha256(guest).hexdigest() == "df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2"
    with zipfile.ZipFile(capture) as z:
        job = next(row for row in json.loads(z.read("direct/jobs.json")) if row["id"] == 1352)
    assert job["selected"] == job["origins"][0][3]
    digest = sha256(json.dumps(job["selected"], sort_keys=True).encode()).hexdigest()
    assert digest == "ab2c33697e1cd00fa03a5169d4db97aa32dfae4b9d491096a28c66e92ea1be1c"
    source, assignment, rules = job["selected"]
    original = _native.frozen_package(source, assignment)
    outputs = [package(source, assignment, arm)[1] for arm in ARMS]
    assert outputs[0] == outputs[2] == outputs[3] == original
    assert outputs[1] == outputs[4] != original
    trial = outputs[1]
    base = json.loads(original)
    assert base["rules"] == rules == json.loads(trial)["rules"]
    with zipfile.ZipFile(panel) as z:
        files = json.loads(z.read("manifest.json"))["files"]
        for entry, first in (("A000027", 1), ("A001477", 0)):
            rows = z.read(entry + ".txt")
            assert sha256(rows).hexdigest() == files[entry]
            for n, row in zip(range(first, 500001), filter(bool, rows.splitlines()), strict=True):
                assert row == f"{n} {n}".encode()
            yield dict(entry=entry, count=500001-first, digest=files[entry])

    # Diagnostic copy only. A return of -6 skips serialization on success.
    # Require the unique end/end/local.get 0/end site in the pinned package.
    code = base["wasm"]
    site, = [i for i in range(len(code)) if code[i:i+5] == [11, 11, 32, 0, 11]]
    diagnostic = dict(base, wasm=code[:site+2] + [65, 122] + code[site+4:],
                      rules=dict(rules, fuel=32_000_000))
    results = execute(json.dumps(diagnostic), guest, ["1", "65536", "500000"])
    assert [r["outcome"] for r in results] == ["invalid_operation", "fuel_exhausted", "fuel_exhausted"]
    yield dict(diagnostic=results)

    def check(indices, paired):
        inputs = list(map(str, indices))
        values = execute(trial, guest, inputs)
        for i, value in zip(inputs, values, strict=True):
            assert value == dict(index=i, outcome="value", value=i)
        counts = Counter()
        if paired:
            observed = execute(original, guest, inputs)
            for value, row in zip(values, observed, strict=True):
                assert row == value or (row["index"] == value["index"] and row["outcome"] == "fuel_exhausted")
                counts[row["outcome"]] += 1
            values = [observed, values]
        return dict(count=len(inputs), reference=counts, sha256=sha256(json.dumps(values, sort_keys=True).encode()).hexdigest())

    probes = sorted({65536, 500000, *random.Random(511).sample(range(65536, 500001), 64),
                     *(i + j for i in range(131072, 500000, 65536) for j in (-1, 0, 1))})
    sample = check(probes, True)
    assert sample["reference"] == {"fuel_exhausted": 84}
    yield dict(boundaries=sample)
    for first in range(0, reference_stop, 256):
        yield dict(first=first, **check(range(first, min(reference_stop, first+256)), True))
    for first in range(65536, 500001, 8192):
        yield dict(first=first, **check(range(first, min(500001, first+8192)), False))


def worker_trial(root, state, panel, extra):
    """Direct policy through publication, then the same offers on a warm ledger."""
    from .admission import proposal
    from .drivers import FittedReplay, drain_checks
    import time

    waves = []
    with FittedReplay(root, state, rules=(*_native.DISCOVERY_REWRITE_RULES, *extra)) as archive:
        archive.guard_rewrites = False
        for offset in (0, len(panel)):
            requests = [proposal(offset + i, source, assignment)
                        for i, (_, source, assignment, _) in enumerate(panel, 1)]
            start, cpu = time.perf_counter_ns(), time.process_time_ns()
            archive.enqueue(requests)
            drain_checks(archive)
            deliveries = sum(len(proposals) for proposals, _ in archive.deliveries())
            elapsed, active = time.perf_counter_ns() - start, time.process_time_ns() - cpu
            stats = archive.stats()
            assert not stats["pending_checks"] and not stats["pending_audits"]
            assert deliveries == len(requests)
            waves.append(dict(ns=elapsed, cpu_ns=active, deliveries=deliveries, **{
                k: stats[k] for k in ("guest_calls", "fuel", "new_verdicts", "pairs", "slices",
                                      "reused", "page_write_bytes", "offered", "pending_checks")}))
    return waves


def timing(panel, blocks=6):
    """Use a new archive per leg. Warmup and state creation are outside the paired interval."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from .catalog import fixture_catalog

    indices = (*range(1, 21), 21, 34, 55, 89, 144, 233, 377, 610, 987, 1000, 1001, 1024)
    with TemporaryDirectory() as scratch:
        path = Path(scratch)
        root = fixture_catalog(path)({"A000001": [(i, i) for i in indices]})
        yield dict(warmup=worker_trial(root, path / "warmup", panel, ()))
        for arm, extra in enumerate(ARMS):
            for block in range(blocks):
                order = (0, 1) if block % 2 == 0 else (1, 0)
                pair = {}
                for leg in order:
                    state = path / f"{arm}-{block}-{leg}"
                    pair[leg] = worker_trial(root, state, panel, extra if leg else ())
                yield dict(arm=extra, block=block, order=order, pair=pair)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", choices=("dev", "holdout", "control", "timing", "long"))
    parser.add_argument("--capture")
    parser.add_argument("--blocks", type=int, default=6)
    parser.add_argument("--per-side", type=int, default=6, help="timed work IDs per arm of the capture")
    parser.add_argument("--sources", help="original source archive for the long positive control")
    parser.add_argument("--reference-stop", type=int, default=66048, help="exclusive original prefix end")
    args = parser.parse_args()
    if args.panel == "long":
        if not args.capture or not args.sources or not 0 <= args.reference_stop <= 500001:
            parser.error("long requires --capture, --sources and a prefix length between 0 and 500001")
        for row in long_control(args.capture, args.sources, args.reference_stop):
            print(json.dumps(row), flush=True)
        raise SystemExit
    if args.panel in ("control", "timing"):
        if not args.capture:
            parser.error("control and timing require --capture")
        panel = list(controls(args.capture))
        if args.panel == "timing":
            ids = {f"{side}/{work}" for side, rows in CONTROL.items() for work in rows[:args.per_side]}
            panel = [row for row in panel if row[0] in ids]
    else:
        panel = generated(args.panel == "holdout")
    results = timing(panel, args.blocks) if args.panel == "timing" else compare(panel)
    for row in results:
        print(json.dumps(row), flush=True)
