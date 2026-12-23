"""Verify direct and managed admission, partial overlap and durable receipts."""

import json
from contextlib import closing
from copy import deepcopy

import pytest

from fixtures.admission import check, panel
from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store
from oeis_learn.workers import Workers, audit_job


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
