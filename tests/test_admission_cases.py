"""Verify direct and managed admission, partial overlap and durable receipts."""

import hashlib
import json
import sqlite3
from contextlib import closing
from copy import deepcopy

import pytest

from fixtures.admission import check, panel
from fixtures.catalog import CatalogEntry
from fixtures.evaluation import evaluate
from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store
from oeis_learn.workers import Workers, audit_job

_IDENTITY = "(program (return $index))"


def test_catalog_streams_signed_original_separately_from_prompt(catalog):
    # A one-shot iterator. Only the offset-based projection fits in inventory.
    start = -(2**90)
    terms = ((start + 2 * i, -(2**200 + i)) for i in range(10_003))
    root = catalog({"A000001": CatalogEntry(terms, offset=start + 2)})
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db:
        row = json.loads(db.execute("SELECT result FROM processed").fetchone()[0])
    assert row["available_terms"] == 10_003
    assert row["indices"] == [str(start + 2 * i) for i in range(1, 61)]
    with (root / row["raw_path"]).open("rb") as original:
        assert hashlib.file_digest(original, "sha256").hexdigest() == row["bfile"]["oid"]
        original.seek(0)
        assert original.readline() == f"{start} {-2**200}\n".encode()
        assert sum(1 for _ in original) == 10_002
    reader = _native.CatalogReader(str(root))
    assert json.loads(reader.prompt("A000001"))["terms"] == [
        [str(start + 2 * i), str(-(2**200 + i))] for i in range(1, 21)
    ]


def test_serial_oracle_preserves_later_hits_and_checks_each_original(catalog, monkeypatch):
    # The three recipients omit 2. Their ten visible positions are identical.
    indices = [-7, 0, 1, *range(3, 21)]

    def entry(*wrong):
        return CatalogEntry([(i, i + (i in wrong)) for i in indices], offset=0)

    root = catalog({
        "A000001": [(0, 0), (2, 4), (5, 5), (8, -1), *[(i, i) for i in range(9, 13)]],
        "A000002": entry(),
        "A000003": entry(13, 19),
        "A000004": entry(-7),
    })
    calls = []
    execute = _native.execute_frozen

    def record(executable, guest, inputs):
        calls.extend(inputs)
        return execute(executable, guest, inputs)

    monkeypatch.setattr(_native, "execute_frozen", record)
    result = evaluate(root, _native.frozen_package(_IDENTITY, []), ["A000001", "A000001"])
    assert result["survivors"] == ["A000002", "A000003", "A000004"]
    assert result["excluded"] == ["A000001"]
    assert not result["unavailable"] and not result["unresolved"]
    assert result["origins"] == {"A000001": dict(
        match_mask=[True, False, True, False], exact=2, errors=[0, 0.5, 0, 1],
        mean_error=0.375, error_ratio=["3", "8"], failures={}, outcomes=["value"] * 4,
    )}
    good, late, early = (result["checks"][aid] for aid in result["survivors"])
    assert (good["stop_reason"], good["matched"], good["held_out"]) == ("source_end", 21, 11)
    assert good["source_end"] and good["eligible"] and good["weight"] == 11 / 91
    assert (late["matched"], late["held_out"], late["executed"]) == (13, 3, 14)
    assert late["first_failure"] == dict(ordinal=13, index="13", expected="14", actual="13", error=None)
    assert (early["matched"], early["held_out"], early["executed"]) == (0, 0, 1)
    assert early["first_failure"]["ordinal"] == 0 and early["first_failure"]["index"] == "-7"
    for failure in (late, early):
        assert failure["stop_reason"] == "mismatch"
        assert not failure["eligible"] and failure["weight"] == 0
    # No cached overlap across prompts, checks or duplicate layouts. No calls after failure.
    assert calls == list(map(str, [0, 2, 5, 8] + indices[1:11] * 3 + indices + indices[:14] + [-7]))


def test_serial_oracle_short_sources_main_only_and_incomplete_receipts(catalog):
    pairs = [(i, i) for i in range(21)]
    root = catalog({
        "A000001": pairs[:19],
        "A000002": pairs[:20],
        "A000003": CatalogEntry(pairs, source="main"),
        "A000004": CatalogEntry(pairs, source="missing"),
        "A000005": CatalogEntry(pairs, corrupt_projection=True),
        "A000006": [],
        "A000007": CatalogEntry(pairs, projection=[*pairs[:20], (20, -20)]),
    })
    result = evaluate(root, _native.frozen_package(_IDENTITY, []))
    assert result["unavailable"] == ["A000005", "A000006"]
    assert result["survivors"] == ["A000001", "A000002", "A000003", "A000004", "A000007"]
    short, full, main, absent, corrupt = (result["checks"][aid] for aid in result["survivors"])
    assert (short["matched"], short["held_out"], short["source_end"]) == (19, 10, True)
    assert (full["matched"], full["held_out"], full["weight"]) == (20, 10, 1 / 9)
    assert full["eligible"]
    assert (main["matched"], main["stop_reason"]) == (21, "source_limited")
    assert (absent["stop_reason"], corrupt["stop_reason"]) == ("source_unavailable", "source_conflict")
    for unresolved in (absent, corrupt):
        assert unresolved["first_unresolved"] == 0 and unresolved["first_failure"] is None
    for rejected in (short, main, absent, corrupt):
        assert not rejected["eligible"] and rejected["weight"] == 0


def test_serial_oracle_invalid_operations_and_unresolved_calls_are_distinct(catalog):
    root = catalog({
        "A000001": [(i, 0) for i in range(8)],
        "A000002": [(i, 0) for i in range(-5, 5)],
        "A000003": [(i, int(i == 1)) for i in range(8)],
    })
    costly = (
        "(program (local $b0 bigint) (local $c0 control) "
        "(if (eq $index (int 0)) (then (loop $c0 (control 9000) "
        "(set $b0 (add (get $b0) (int 1))))) (else )) (return (get $b0)))"
    )
    exe = json.loads(_native.frozen_package(costly, []))
    exe["rules"]["fuel"] = 20_000
    result = evaluate(root, exe, ["A000001"])
    assert result["unresolved"] == ["A000001"]
    assert result["survivors"] == ["A000002"]
    assert result["excluded"] == ["A000003"]  # unknown at 0, wrong at 1
    score = result["origins"]["A000001"]
    assert score["match_mask"] == [False, True, True, True]
    assert score["failures"] == {"fuel_exhausted": 1}
    pending = result["checks"]["A000002"]
    assert (pending["stop_reason"], pending["first_unresolved"]) == ("fuel_exhausted", 5)
    assert pending["matched"] == 5 and pending["first_failure"] is None
    assert not pending["eligible"] and pending["weight"] == 0
    exe["rules"]["memory_bytes"] = 1
    memory = evaluate(root, exe, ["A000001"])
    assert memory["origins"]["A000001"]["failures"] == {"memory_exhausted": 4}
    assert len(memory["unresolved"]) == 3

    terms = [(-1, 0), (0, 1), (1, 2), (2, 2), (3, 2)]
    root = catalog({"A000001": terms, "A000002": CatalogEntry(terms, offset=0)}, name="invalid")
    invalid = "(program (return (select (control.lt (to_control $index) (control 1)) (int 1) (int 2))))"
    result = evaluate(root, _native.frozen_package(invalid, []), ["A000001"])
    assert result["excluded"] == ["A000001"]
    assert result["origins"]["A000001"]["outcomes"] == ["invalid_operation", "value"]
    check = result["checks"]["A000002"]
    assert check["stop_reason"] == "invalid_operation" and check["first_unresolved"] is None
    assert check["first_failure"] == dict(
        ordinal=0, index="-1", expected="0", actual=None, error="invalid_operation",
    )


def test_serial_oracle_keeps_reserved_values_and_lengths_out_of_visible_results(catalog):
    sentinel = -(2**255 + 13)
    results = []
    for size, fail in [(40, False), (47, True), (51, False)]:
        pairs = [(i, sentinel if fail and i == 24 else i) for i in range(size)]
        root = catalog({"A000001": pairs}, name=f"hidden-{size}")
        result = evaluate(root, _native.frozen_package(_IDENTITY, []), ["A000001"])
        check = result.pop("checks")["A000001"]
        assert str(sentinel) not in json.dumps(result)
        assert check["eligible"] == (not fail)
        if fail:
            assert check["first_failure"]["expected"] == str(sentinel)
            assert (check["matched"], check["held_out"], check["weight"]) == (24, 4, 0)
        else:
            assert check["weight"] == (size - 20) / (size + 60)
        results.append(result)
    assert results[0] == results[1] == results[2]


def test_serial_oracle_catches_failure_immediately_beyond_former_cap(catalog):
    root = catalog({"A000001": ((i, i + (i == 10_001)) for i in range(10_003))})
    package = _native.frozen_package(_IDENTITY, [])
    check = evaluate(root, package)["checks"]["A000001"]
    assert (check["matched"], check["held_out"], check["executed"]) == (10_001, 9_981, 10_002)
    assert check["first_failure"] == dict(
        ordinal=10_001, index="10001", expected="10002", actual="10001", error=None,
    )
    assert check["stop_reason"] == "mismatch" and not check["eligible"]
    # Damage outside the checked prefix must still invalidate the source.
    original, = (root / "git-bfiles").iterdir()
    with original.open("ab") as stream:
        stream.write(b"# changed tail\n")
    broken = evaluate(root, package)["checks"]["A000001"]
    assert broken["stop_reason"] == "source_conflict" and broken["first_failure"] is None
    assert broken["executed"] == 0


def test_cold_partial_and_reopened_admissions(tmp_path):
    catalog, jobs = panel(tmp_path, full=False)
    assert [job["cursor"] for job in jobs.values()] == list(range(1, len(jobs) + 1))
    reader = _native.CatalogReader(str(catalog))
    path = tmp_path / "tested-v2.sqlite"

    def run(name, mode):
        evidence, errors = audit_job(reader, jobs[name], cache=cache)
        assert not errors
        check(name, evidence)
        assert evidence["rewrite"]["coverage"]["mode"] == mode
        return evidence

    with closing(Store(path)) as cache:
        first = run("signed20", "fresh")
        other = run("shift20", "fresh")
        assert len(set(first["checked_indices"]) & set(other["checked_indices"])) == 10
        run("signed20", "reused")
        for name in sorted(jobs.keys() - {"signed20", "shift20"}):
            run(name, "fresh")

    with closing(Store(path)) as cache:
        for name in jobs:
            run(name, "reused")

    for section, field in [
        ("qualification", "checked_indices"),
        ("rewrite", "disposition"),
    ]:
        broken = deepcopy(first)
        broken[section][field] = None
        with pytest.raises(AssertionError):
            check("signed20", broken)


def test_frozen_pair_early_late_and_recovery():
    """Adverse pairs that a correct simplifier should never have to propose."""
    guest = _native.guest_bytes()
    identity = "(program (return $index))"

    def compare(left, right, positions, *, fuel=None):
        def package(program):
            raw = _native.frozen_package(program, [])
            if fuel is None:
                return raw
            exe = json.loads(raw)
            exe["rules"]["fuel"] = fuel
            return json.dumps(exe)

        return json.loads(
            _native.compare_frozen(
                package(left), package(right), guest, [str(i) for i in positions]
            )
        )

    indices = range(-57, 43)
    for pos in (0, 99):
        i = indices[pos]
        wrong = f"(program (return (select (eq $index (int {i})) (int 0) $index)))"
        result = compare(identity, wrong, indices)
        assert result["disposition"] == "rejected" and result["numeric"] == pos
        assert result["executed"] == pos + 1
        assert result["first_difference"] == [
            {"index": str(i), "outcome": "value", "value": str(value)}
            for value in (i, 0)
        ]

    # Exhaust only on index zero. A recovery there must not mask a later loss.
    costly = (
        "(program (local $b0 bigint) (local $c0 control) "
        "(if (eq $index (int 0)) (then (loop $c0 (control 9000) "
        "(set $b0 (add (get $b0) (int 1))))) (else )) (return (get $b0)))"
    )
    for positions in ([0], [0, 1, 2]):
        result = compare(costly, identity, positions, fuel=20_000)
        assert result["recoveries"] == [
            {"index": "0", "outcome": "value", "value": "0"}
        ]
        if len(positions) == 1:
            assert result["disposition"] == "improvement" and result["executed"] == 1
        else:
            assert result["disposition"] == "rejected" and result["executed"] == 2
            assert [a["value"] for a in result["first_difference"]] == ["0", "1"]
    exhausted = compare(costly, "(program (return (add $index (int 0))))", [0, 1], fuel=1)
    assert exhausted["stop_reason"] == "dual_exhaustion"
    assert exhausted["disposition"] == "inconclusive" and exhausted["executed"] == 1


def test_managed_admissions_match_the_direct_receipts(tmp_path):
    """Exercise the same source stamps and prompts on both sides of restart."""
    catalog, jobs = panel(tmp_path)
    names = list(jobs)
    reader = _native.CatalogReader(str(catalog))
    # The uncached loop witness is a tuple. The JSON-backed witness
    # is a list, even on first publication. Use the same store in both.
    reference = {}
    with closing(Store(tmp_path / "direct.sqlite")) as direct:
        for name, job in jobs.items():
            progress = []

            def report(source, receipt, indices, progress=progress):
                progress.extend(indices)

            evidence, errors = audit_job(reader, job, report=report, cache=direct)
            assert not errors
            check(name, evidence)
            answer = evidence["qualification"]
            assert progress == answer["checked_indices"][: len(progress)]
            assert len(progress) <= answer["matched"]
            if answer["eligible"]:
                assert progress == answer["checked_indices"]
            reference[name] = evidence
        rows = _rows(direct)

    path = tmp_path / "workers.sqlite"
    known = set()
    for subset in (names[::2], names, names[::-1]):
        received = _collect(catalog, path, jobs, subset)
        assert set(received) == set(subset)
        for name, evidence in received.items():
            coverage = evidence["rewrite"]["coverage"]
            assert coverage["mode"] == ("reused" if name in known else "fresh")
            coverage["mode"] = "fresh"
            assert evidence == reference[name]
        known.update(subset)
        with closing(Store(path)) as reopened:
            assert reopened.db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            if len(known) == len(jobs):
                assert _rows(reopened) == rows


def _rows(store):
    return store.db.execute(
        "SELECT * FROM completed ORDER BY fingerprint, identity"
    ).fetchall()


def _collect(catalog, path, jobs, names):
    results = {}

    def collect(stage, job, evidence):
        assert job["case"] not in results
        results[job["case"]] = evidence

    with closing(
        Workers(str(catalog), fast_workers=1, solver_workers=1, check_workers=2)
    ) as pool:
        pool.tested_path = str(path)
        pool.on_verified = lambda *args, **kwargs: None
        pool.publish_audit = collect
        workers = {s.process.pid for s in pool.slots}
        for i, name in enumerate(names):
            stage = "admit" if i % 2 == 0 else "cross_admit"
            pool.submit(stage, {**jobs[name], "case": name})
        while pool.depth():
            for *_, error in pool.poll(0.05):
                assert error is None
            assert {s.process.pid for s in pool.slots} == workers
    return results
