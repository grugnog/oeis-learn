"""Correctness replay and separate resumable timing of verifier strategies.

    python study/verification_comparison.py check
    python study/verification_comparison.py time PRIVATE_DIRECTORY

The two generated panels have no archive or reserve dependency. A check takes
no comparison clocks. A timing run always uses replay.run's isolation guard.
"""
import argparse
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from oeis_learn import _native, matching
from replay import Result, capture, run
from source_access import Tape, synthetic
from workloads import paired

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "tests"))
from fixtures.catalog import CatalogEntry, fixture_catalog
from fixtures.evaluation import _Source, _check
from test_extended_qualification import EXPENSIVE, IDENTITY, indexed

SLICE = 256
# Fixed per-input baseline and successive total allowances, independently
# specified for the serial oracle. Prefix lengths are *source ordinals*.
TIERS = ((0, 16000000), (20, 64000000), (1000, 256000000), (10000, 1024000000))
SIZE = 245060


def panel(name):
    def row(length, tail=(), wrong=None, start=0, gap=1):
        return CatalogEntry([(n, n if n != wrong else -n)
                             for n in (*range(start, length, gap), *tail)], offset=0)

    if name == "cheap":
        return IDENTITY, [], {
            "A000001": row(19), "A000002": row(20),
            "A000003": row(1000, wrong=31), "A000004": row(700, start=-90, gap=3),
            "A000005": row(11364, wrong=11362), "A000006": row(11364),
        }
    if name != "costly":
        raise ValueError("unknown panel")
    return EXPENSIVE, ["10002"], {
        "A000001": row(32, [50000]), "A000002": row(1000, [245060]),
        "A000003": row(10001, [425000]), "A000004": row(1000, [100000000]),
        "A000005": row(1000, [50000], wrong=50000), "A000006": row(31, [1 << 32]),
    }


def independent(root, executable, rising):
    """The T010 serial reader, without projection filtering or result reuse."""
    guest = _native.guest_bytes()
    versions = []
    for threshold, fuel in (TIERS if rising else TIERS[:1]):
        package = json.loads(executable)
        package["rules"]["fuel"] = fuel
        versions.append((threshold, json.dumps(package)))
    truth = {}
    with closing(sqlite3.connect((root / "inventory.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for record in db.execute("SELECT e.*, p.result FROM entries e JOIN processed p USING(aid)"):
            source = _Source.load(root, record)
            ordinal = 0

            def execute(indices):
                nonlocal ordinal
                for threshold, package in versions:
                    if threshold > ordinal:
                        break
                    result, = json.loads(_native.execute_frozen(package, guest, indices))
                    if result["outcome"] != "fuel_exhausted":
                        break
                ordinal += 1
                return [result]

            truth[record["aid"]] = _check(source, source.prompt(), execute)
    return truth


def outcome(checks):
    # The reference uses integer zero for a failed check, Rust emits 0.0.
    normalized = {e: dict(q, weight=float(q["weight"])) for e, q in checks.items()}
    return dict(verdict_digest=capture.digest(normalized), eligible=sum(q["eligible"] for q in checks.values()),
                recipients=len(checks), reasons=dict(Counter(q["stop_reason"] for q in checks.values())),
                ordered_pairs=sum(q["executed"] for q in checks.values()))


def truth(name, rising):
    structure, assignment, rows = panel(name)
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture_catalog(Path(tmp))(rows)
        return independent(root, _native.frozen_package(structure, assignment), rising)


class Verification:
    def __init__(self, root, name, arm, seed):
        self.arm = arm
        structure, assignment, rows = panel(name)
        self.entries = list(rows)
        self.sizes = {entry: len(r.pairs) for entry, r in rows.items()}
        self.root = fixture_catalog(root)(rows)
        self.index, self.revision = indexed(self.root, root / "index")
        executable = _native.frozen_package(structure, assignment)
        self.start = lambda: self.index.start(structure, assignment, executable,
                                               [self.entries[seed % len(rows)]])
        self.options = dict(escalating=arm != "fixed", release_completed=True)

    def probe(self, checks, pending, first):
        for entry, cursor in pending.items():
            n = self.sizes[entry]
            if self.arm == "lookahead" and cursor + 16 < n:
                checks.probe(entry, cursor + 16)
            if self.arm == "geometric" and first:
                distance = 32
                while distance < n - 1:
                    checks.probe(entry, distance)
                    distance *= 2
                checks.probe(entry, n - 1)

    def execute(self, expected, timed):
        clock = time.monotonic_ns if timed else lambda: 0
        started = clock()
        work = self.start()
        visible = json.loads(work.advance(SLICE))
        if not visible["complete"] or visible["survivors"] != self.entries:
            return Result({}, {}, mismatch="visible fixture disagreement")
        checks = work.check(str(self.root), self.revision, self.entries, **self.options)
        pending = dict.fromkeys(self.entries, 0)
        counters, completed = Counter(), {}
        last = json.loads(work.stats())
        counters["visible_calls"] = last["calls"]
        while pending:
            self.probe(checks, pending, not counters["slices"])
            result = json.loads(checks.advance(SLICE))
            if (set(result["checks"]) | set(result["pending"]) != set(pending)
                    or set(result["checks"]) & set(result["pending"])):
                return Result(dict(counters), {}, mismatch="incorrect verification partition")
            for key in ("positions", "pairs", "new_calls", "speculative_calls"):
                counters[key] += result[key]
            counters["slices"] += 1
            current = json.loads(work.stats())
            for key in ("fuel_used", "retries", "interrupted", "calls"):
                counters[key] += current[key] - last[key]
            counters["peak_pinned_at_handoff"] = max(counters["peak_pinned_at_handoff"], current["pinned"])
            counters["parked"] += len(result["suspended"])
            last = current
            completed.update(result["checks"])
            pending = result["pending"]
            if pending and counters["slices"] == 1:
                # A real private spill, cold owner and fresh source authorization.
                cursor, owner = checks.checkpoint().encode(), work.snapshot()
                payload = cursor + owner
                digest = hashlib.sha256(payload).digest()
                with tempfile.TemporaryFile(dir=self.root.parent) as spill:
                    spill.write(payload)
                    spill.flush()
                    os.fsync(spill.fileno())
                    counters["spill_bytes"] = spill.tell()
                    del checks, work
                    spill.seek(0)
                    read = spill.read()
                if hashlib.sha256(read).digest() != digest:
                    return Result(dict(counters), {}, mismatch="bad spill")
                work = self.start()
                work.restore(read[len(cursor):])
                checks = work.check(str(self.root), self.revision, list(pending),
                                    checkpoint=read[:len(cursor)].decode(), **self.options)
                last = json.loads(work.stats())
        if timed:
            # All checks arrive together. A suspended case is still outstanding.
            counters["oldest_age_at_drain_or_suspension_ns"] = clock() - started
        if counters["calls"] != counters["new_calls"]:
            return Result(dict(counters), {}, mismatch="guest call accounting")
        mismatch = None if completed == expected else "different serial verdict"
        return Result(dict(counters), outcome(completed), outcome(expected), mismatch=mismatch)


class Access:
    def __init__(self, root, mode, arm, seed, size):
        self.mode, self.seed, self.size = mode, seed, size
        raw = root / "signed.txt"
        source, self.expected = synthetic(raw, size)
        self.build = lambda: Tape(raw, source, root / "mapped" if arm == "pack" else None)
        if mode != "build":
            self.tape = self.build()
            if mode == "warm":
                self.tape.read(seed)

    def execute(self):
        if self.mode == "build":
            self.tape = self.build()
        work, actual = self.tape.run(self.seed, self.mode)
        reads = {"build": 1, "cold": 1, "warm": 3, "concurrent": 2}[self.mode]
        return Result(work, dict(reads=actual), dict(reads=[[self.size, self.expected]] * reads))


def units(seeds=None):
    controls = [
        (["source-" + name for name in ("build", "cold", "warm", "concurrent")], ["stream", "pack"]),
        (["budget-cheap", "budget-costly"], ["fixed", "ordered"]),
        (["order-cheap", "order-costly"], ["ordered", "lookahead", "geometric"]),
    ]
    for names, arms in controls:
        yield from paired(names, arms, **({"seeds": seeds} if seeds else {}))


def compare(destination=None):
    timed = destination is not None
    size = SIZE if timed else 8193
    answers = {(name, rising): truth(name, rising)
               for name in ("cheap", "costly") for rising in (False, True)}
    # Make each arm own its scratch state. Never acquire the replay clock in check mode.
    from contextlib import ExitStack

    with ExitStack() as scratch:
        task = None

        def setup(unit, arm):
            nonlocal task
            scratch.close()
            path = Path(scratch.enter_context(tempfile.TemporaryDirectory()))
            kind, name = unit.name.split("-")
            if kind == "source":
                task = Access(path, name, arm, unit.seed, size)
            else:
                task = Verification(path, name, arm, unit.seed)

        def execute(unit, arm):
            if isinstance(task, Access):
                return task.execute()
            name = unit.name.split("-")[1]
            return task.execute(answers[name, arm != "fixed"], timed)

        if not timed:
            report = {}
            for unit in units((8,)):
                for arm in unit.order:
                    setup(unit, arm)
                    result = execute(unit, arm)
                    if result.mismatch or result.outcomes != result.expected:
                        raise ValueError(f"{unit.name} {arm} {result.mismatch or 'oracle disagreement'}")
                    report[f"{unit.name}/{arm}"] = dict(work=result.work, outcomes=result.outcomes)
            return report
        files = [Path(__file__), HERE / "source_access.py", HERE / "workloads.py",
                 REPO / "tests/test_extended_qualification.py", REPO / "tests/fixtures/evaluation.py",
                 REPO / "tests/fixtures/catalog.py", Path(matching.__file__), Path(_native.__file__)]
        bindings = []
        for name in ("cheap", "costly"):
            program, params, rows = panel(name)
            bindings.append((program, params, {k: asdict(row) for k, row in rows.items()}))
        receipts = dict(panel=capture.digest(bindings), code={p.name: capture.file_digest(p) for p in files},
                        features="native release, CPU", guest=hashlib.sha256(_native.guest_bytes()).hexdigest(),
                        model=None, catalog=capture.digest(bindings), split=matching.SPLIT)
        settings = dict(tiers=TIERS, arm_slice=SLICE, source_pairs=size, source_units="logical bytes",
                        cold="new reader, OS page cache uncontrolled", shared="two Python threads",
                        baseline="fixed per-position allowance", stop="scheduled pairs or clean stop")
        result = run(destination, receipts, settings, list(units()), execute, setup=setup)
        return {k: result[k] for k in ("status", "unsafe", "pending", "timing_pairs", "retry_timing")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "time"))
    parser.add_argument("destination", nargs="?", type=Path)
    args = parser.parse_args()
    if (args.action == "time") != (args.destination is not None):
        parser.error("time requires an output directory, check accepts no output directory")
    print(json.dumps(compare(args.destination), sort_keys=True, indent=2))
