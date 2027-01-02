"""Shared guest results cannot establish eligibility or replace source verification."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from fixtures.admission import indexed
from oeis_learn import _native as native, matching

IDENTITY = "(program (return $index))"


def test_independent_workers_share_only_executed_values(catalog, tmp_path):
    root = catalog({
        "A000001": [(i, i + int(i == 21)) for i in range(-7, 350)],
        "A000002": [(i, i) for i in range(-5, 350)],
    })
    snapshot = matching.project_catalog(root, tmp_path / "visible")
    receipt = matching.build_ranges(tmp_path / "visible", snapshot)
    pages = tmp_path / "pages"
    with matching.open_ranges(tmp_path / "visible", receipt) as path:
        # Independent interpreter, no verdict cache. Its first failure at
        # index 21 is a value the second recipient must still compare.
        subprocess.run([sys.executable, "-c", """
import sys, json
from oeis_learn import _native as n
path, digest, pages, catalog, revision, source = sys.argv[1:]
index = n.CatalogIndex(path, digest)
work = index.start(source, [], n.frozen_package(source, []), ["A000001"])
work.share(n.ExecutionPages(pages), "one")
assert json.loads(work.advance(50))["complete"]
checks = work.check(catalog, revision, ["A000001"])
q = json.loads(checks.advance(500))["checks"]["A000001"]
assert q["matched"] == 28 and q["stop_reason"] == "mismatch"
""", path, receipt["digest"], str(pages), str(root), snapshot["revision"], IDENTITY], check=True)
        index = native.CatalogIndex(path, receipt["digest"])
    work = index.start(IDENTITY, [], native.frozen_package(IDENTITY, []), ["A000002"])
    work.share(native.ExecutionPages(str(pages)), "two")
    assert json.loads(work.advance(50))["new_calls"] == 0
    check = work.check(str(root), snapshot["revision"], ["A000002"])
    result = json.loads(check.advance(500))
    assert result["calls"] == 328
    assert result["checks"]["A000002"]["eligible"]
    assert result["checks"]["A000002"]["matched"] == 355


def test_frozen_pairs_keep_late_differences_and_distinct_limits():
    source = "(program (return (select (eq $index (param.get p0)) (int 0) $index)))"
    a = native.frozen_package(IDENTITY, [])
    b = native.frozen_package(source, ["213"])

    def compare(right, stop, left=a):
        return json.loads(native.compare_frozen(left, right, native.guest_bytes(), list(map(str, range(stop)))))

    assert compare(b, 200)["disposition"] == "agreement"
    assert compare(b, 257)["executed"] == 214
    assert compare(native.frozen_package(source, ["17"]), 200)["executed"] == 18
    limited = [json.loads(exe) for exe in (a, b)]
    for package in limited:
        package["rules"]["fuel"] = 1
    assert compare(json.dumps(limited[1]), 50, json.dumps(limited[0]))["stop_reason"] == "dual_exhaustion"
    assert compare(b, 257)["executed"] == 214


def test_pool_preserves_guest_boundary():
    left = native.frozen_package(IDENTITY, [])
    right = native.frozen_package("(program (return (add $index (int 0))))", [])

    def compare(guest):
        return json.loads(native.compare_frozen(left, right, guest, ["-1", "0", str(2**300)]))

    guest = native.guest_bytes()
    expected = compare(guest)
    assert expected["disposition"] == "agreement"
    assert compare(b"\0asm\1\0\0\0")["stop_reason"] == "worker_failure"
    assert compare(guest) == expected


def test_execution_profile_counts_owner_and_module_reuse(catalog, tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    index, _ = indexed(root, tmp_path / "visible")
    source = "(program (return (sub $index (param.get p0))))"

    def profile():
        def start(slot):
            return index.start(source, [slot], native.frozen_package(source, [slot]), [])

        owner, joined, changed = start("-12"), start("-12"), start("12")
        inputs = ["-200", "4", "8", "-200"]
        a, b, c = (json.loads(item.predict(inputs)) for item in (owner, joined, changed))
        assert [v["value"] for v, _ in a] == ["-188", "16", "20", "-188"]
        assert [v for v, _ in b] == [v for v, _ in a]
        assert c[0][0]["value"] == "-212"
        assert [sum(called for _, called in row) for row in (a, b, c)] == [3, 0, 3]
        return json.loads(native.tested_stats())["profile.wasm"]

    # The runtime is thread-local and reads profiling flags on creation.
    with ThreadPoolExecutor(1) as pool:
        wasm = pool.submit(profile).result()
    assert wasm["executions"] == 6 and wasm["compilations"] == 1
    assert wasm["prepared_hits"] == wasm["module_hits"] == 1


def test_execution_pages_separate_artifact_aliases_and_limits(catalog, tmp_path):
    root = catalog({"A000001": [(i, 1) for i in range(40)]})
    index, _ = indexed(root, tmp_path / "visible")
    source = "(program (return (param.get p0)))"
    literal = "(program (return (int 1)))"
    guest = native.guest_bytes()
    package = native.frozen_package(source, ["1"])
    assert package == native.frozen_package(literal, [])
    limited = json.loads(package)
    limited["rules"]["fuel"] = 0
    selected = index.start(source, ["1"], package, [])
    alias = index.start(literal, [], package, [])
    exhausted = index.start(source, ["1"], json.dumps(limited), [])
    external = native.binding_identity(source, ["1"], package, guest + bytes([0, 2, 0, 1]))
    assert len({bytes(item.identity) for item in (selected, alias, exhausted)} | {bytes(external)}) == 4
    pages = native.ExecutionPages(str(tmp_path / "pages"))
    for item in (selected, alias, exhausted):
        item.share(pages, "work")
        results = json.loads(item.predict(["-7"] * 4))
        expected = "fuel_exhausted" if item is exhausted else "value"
        assert all(result["outcome"] == expected for result, _ in results)
        assert [called for _, called in results] == [True, False, False, False]

def test_over_budget_live_execution_survives_restart_and_releases_last_owner(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    from pathlib import Path

    # A prior in-process execution can warm the guest even before page one.
    subprocess.run([sys.executable, "-c", """
from pathlib import Path
import sys
from test_shared_execution import pressure_replay
pressure_replay(*map(Path, sys.argv[1:]))
""", str(root), str(tmp_path)], cwd=Path(__file__).parent, check=True)


def pressure_replay(root, tmp_path):
    path = str(tmp_path / "pages")
    live = {"initial", "second"}

    def screen(n, source, owner):
        index, _ = indexed(root, tmp_path / f"visible-{n}")
        pages = native.ExecutionPages(path, max_bytes=1, resident_bytes=0)
        work = index.start(source, [], native.frozen_package(source, []), ["A000001"])
        work.share(pages, owner, lambda keys: [k for k in keys if k in live])
        result = json.loads(work.advance(100))
        assert result["complete"]
        return result, pages.occupancy()

    first, (used, owners, _) = screen(1, IDENTITY, "initial")
    assert used > 1 and owners == 1 and first["new_calls"] > 0
    second, (_, owners, _) = screen(2, IDENTITY, "second")
    assert second["new_calls"] == 0 and first["survivors"] == second["survivors"]
    live.remove("initial")
    screen(3, "(program (return (int 1)))", "pressure")
    again, _ = screen(4, IDENTITY, "second")
    assert not again["new_calls"]
    live.clear()
    screen(5, "(program (return (int 0)))", "more-pressure")
    cold, _ = screen(6, IDENTITY, "restart")
    assert cold["new_calls"] == first["new_calls"] and cold["survivors"] == first["survivors"]


def test_mixed_group_boundaries_preserve_order_and_independent_results(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.qualification_cases import entries
    from oeis_learn.evaluation import CurrentArchive
    from qualification_replay import replay, effects

    root = catalog(entries())
    rows = [proposal(i+1, f"(program (return {expr}))", entry=entry)
            for i, (entry, expr) in enumerate([
                ("A000001", "$index"), ("A000003", "$index"),
                ("A000007", "(int 1)"), ("A000001", "(int 1)"),
                ("A000003", "$index"), ("A000007", "(int 1)")])]
    results = []
    for i, (shared, width) in enumerate(((False, 1), (True, 1), (True, 2), (True, 3))):
        with CurrentArchive(root, tmp_path / f"state{i}") as session:
            session.guard_rewrites = False
            session.share_screens = shared
            observed = []
            for result in replay(session, [rows[k:k+width] for k in range(0, len(rows), width)]):
                observed += [(p["cursor"], delta["origins"].get(p["prompt"]["entry"]), delta["survivors"])
                             for proposals, delta in result for p in proposals]
            assert session.ledger.pending() == 0
            assert not session.feedback_ready()
            assert sorted(p[0] for p in observed) == list(range(1, len(rows)+1))
            assert list(session.db.execute("SELECT count(*) FROM screen_waiters")) == [(0,)]
            results.append((sorted(observed), effects(session)))
            if shared:
                assert session.stats()["screen_owners"] == 2
            session.enqueue(rows)
            assert not list(session.deliveries())
    assert results == [results[0]] * len(results)
