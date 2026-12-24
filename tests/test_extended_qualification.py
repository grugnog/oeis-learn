"""Original source verification across proposals, gaps, probe failures and restarts."""

import json
import os
from pathlib import Path

import pytest

from fixtures.catalog import CatalogEntry
from fixtures.evaluation import evaluate
from oeis_learn import _native, matching

IDENTITY = "(program (return $index))"
COUNT = ("(program (local $b0 bigint) (local $c0 control) "
         "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
         "(return (get $b0)))")
# Exercise a costly final input after many inexpensive terms, including a sparse gap.
EXPENSIVE = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control (select (lt $index (param.get p0)) (int 0) $index)) "
             "(set $b0 (add (get $b0) (int 1)))) "
             "(return (select (lt $index (param.get p0)) $index (get $b0))))")


def indexed(root, store):
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        return _native.CatalogIndex(path, receipt["digest"]), snapshot["revision"]


def visible(index, entry, structure, assignment=()):
    assignment = list(assignment)
    package = _native.frozen_package(structure, assignment)
    work = index.start(structure, assignment, package, [entry])
    result = json.loads(work.advance(100))
    assert result["complete"] and entry in result["survivors"]
    return work


def test_source_changed_during_verification_is_unresolved(catalog, tmp_path):
    entry = "A000001"
    root = catalog({entry: ((i, i) for i in range(1400))})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    assert json.loads(checks.advance(19))["pending"] == {entry: 19}
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    verdict = json.loads(checks.advance(2000))["checks"][entry]
    assert verdict["stop_reason"] == "source_conflict" and not verdict["eligible"]
    assert verdict["first_unresolved"] == verdict["matched"]
    assert not verdict["source_end"] and verdict["first_failure"] is None


@pytest.mark.parametrize("errors", [(31, 72), (31,), ()])
def test_restart_on_each_probe_and_when_filling_the_gap(catalog, tmp_path, errors):
    entry = "A000001"
    pairs = [(n, -n if i in errors else n) for i, n in enumerate(range(-20, 151, 2))]
    root = catalog({entry: CatalogEntry(pairs, offset=0)})
    expected = evaluate(root, _native.frozen_package(IDENTITY, []))["checks"][entry]
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    checks.probe(entry, 72)
    cursor = 0
    for ordinal in [None, 0, 1, 10, 19, 30, 31]:
        saved = checks.checkpoint()
        del checks, work
        work = visible(index, entry, IDENTITY)
        checks = work.check(str(root), revision, [entry], checkpoint=saved)
        if ordinal is None:
            probe = json.loads(checks.advance(1))
            assert probe["pending"] == {entry: 0} and not probe["checks"]
            sample, = probe["sparse"][entry]
            assert sample["ordinal"] == 72 and sample["index"] == str(pairs[72][0])
            assert sample["matched"] == (72 not in errors)
        else:
            delta = json.loads(checks.advance(ordinal - cursor + 1))
            cursor = ordinal + 1
            if ordinal < 31:
                assert delta["pending"] == {entry: ordinal + 1}
    if not errors:
        delta = json.loads(checks.advance(100))
        assert delta["new_calls"] == len(pairs) - 32 - 1  # no rerun of the successful probe
    assert delta["checks"][entry] == expected
    if errors:
        assert delta["checks"][entry]["first_failure"]["ordinal"] == 31
        assert delta["sparse"][entry][0]["ordinal"] == 72


def test_unresolved_gap_preserves_later_counterexample(catalog, tmp_path):
    entry = "A000001"
    # The conversion fails definitively after the unresolved, costly input.
    pairs = [(n, n) for n in range(32)] + [(100000000, 0), (1 << 32, 0)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], escalating=True)
    checks.probe(entry, 33)
    assert json.loads(checks.advance(1))["pending"] == {entry: 0}
    saved = checks.checkpoint()
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
    delta = json.loads(checks.advance(100))
    verdict = delta["checks"][entry]
    assert verdict["stop_reason"] == "fuel_exhausted" and verdict["first_unresolved"] == 32
    assert verdict["first_failure"] is None and verdict["matched"] == 32
    assert not verdict["eligible"] and not verdict["weight"]
    assert delta["sparse"][entry][0]["error"] == "invalid_operation"


def test_expensive_end_recovered_after_speculative_exhaustion(catalog, tmp_path):
    entry = "A000001"
    pairs = [(n, n) for n in range(10002)] + [(245060, 245060)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, EXPENSIVE, ["10002"])
    checks = work.check(str(root), revision, [entry], escalating=True)
    checks.probe(entry, len(pairs) - 1)
    first = json.loads(checks.advance(1))
    assert first["sparse"][entry][0]["error"] == "fuel_exhausted"
    head = json.loads(checks.advance(10001))
    assert head["pending"] == {entry: 10001}
    saved = checks.checkpoint()
    assert len(saved) < 8192
    del checks, work
    work = visible(index, entry, EXPENSIVE, ["10002"])
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
    final = json.loads(checks.advance(10))
    verdict = final["checks"][entry]
    assert verdict["eligible"] and verdict["matched"] == len(pairs)
    assert verdict["source_end"] and verdict["held_out"] == len(pairs) - 20
    assert verdict["weight"] == verdict["held_out"] / (verdict["held_out"] + 80)
    assert final["receipts"][entry]["count"] == len(pairs)
    assert final["receipts"][entry]["verified_end"]
    assert not final["pending"]


def test_reject_changed_source_binding_or_cursor_on_restart(catalog, tmp_path):
    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(40)]})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    checks.advance(14)
    saved = checks.checkpoint()
    forged = saved.replace('"matched":14', '"matched":15')
    assert forged != saved
    with pytest.raises(ValueError):
        work.check(str(root), revision, [entry], checkpoint=forged)
    different = visible(index, entry, COUNT)
    with pytest.raises(ValueError):
        different.check(str(root), revision, [entry], checkpoint=saved)
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    with pytest.raises(ValueError):
        work.check(str(root), revision, [entry], checkpoint=saved)


# Private replay uses only the original five named witnesses. No archive is needed in CI.
if "OEIS_LONG_REWRITES" in os.environ or "OEIS_LONG_EXPORT" in os.environ:
    def test_five_pinned_historical_bindings(catalog, tmp_path, monkeypatch):
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] /
                                       "specs/008-expand-program-discovery/study"))
        from long_controls import ORIGINALS, catalog_from_export, controls

        root = catalog_from_export(os.environ["OEIS_LONG_EXPORT"], tmp_path, catalog)
        index, revision = indexed(root, tmp_path / "index")
        cases = controls(os.environ["OEIS_LONG_REWRITES"])
        for case in cases:
            entry = case["entry"]
            assert index.prompt(entry) == list(map(tuple, case["prompt"]))
            work = visible(index, entry, case["structure"], case["assignment"])
            checks = work.check(str(root), revision, [entry], escalating=True)
            before = json.loads(checks.advance(10001))
            assert not before["checks"] and before["pending"] == {entry: 10001}
            saved = checks.checkpoint()
            del checks, work
            work = visible(index, entry, case["structure"], case["assignment"])
            checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
            result = json.loads(checks.advance(2000))
            verdict = result["checks"][entry]
            assert result["receipts"][entry]["count"] == ORIGINALS[entry][0]
            assert verdict["source_id"] == "sha256:" + ORIGINALS[entry][1]
            assert verdict["matched"] == 11361 and verdict["executed"] == 11362
            assert verdict["held_out"] == 11341 and verdict["first_failure"]["index"] == "11362"
            assert verdict["first_failure"]["ordinal"] == 11361
            assert not verdict["weight"] and not verdict["eligible"] and not verdict["source_end"]
            assert verdict["stop_reason"] == "mismatch"


def test_resume_suspended_check_at_its_exact_ordinal(catalog, tmp_path):
    entry = "A000001"
    pairs = [(n, n) for n in range(32)] + [(50000, 50000)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], release_completed=True)
    delta = json.loads(checks.advance(50))
    assert delta["checks"][entry]["first_unresolved"] == 32
    saved = delta["suspended"][entry]
    del checks, work
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True,
                        release_completed=True)
    result = json.loads(checks.advance(1))
    assert result["pairs"] == result["positions"] == result["new_calls"] == 1
    assert not result["suspended"] and result["checks"][entry]["eligible"]
    assert result["checks"][entry]["held_out"] == 17
    retry, = result["retries"][entry]
    assert retry == dict(start=32, end=33, attempts=[[16000000, "fuel_exhausted"], [64000000, "value"]])


@pytest.mark.parametrize("disprove", [False, True])
def test_ordered_failure_between_geometric_probes(catalog, tmp_path, disprove):
    entry = "A000001"
    errors = {69, 128} if disprove else {69}
    root = catalog({entry: [(n, -n if n in errors else n) for n in range(300)]})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry], release_completed=True)
    for ordinal in [32, 64, 128, 256]:
        checks.probe(entry, ordinal)
    delta = json.loads(checks.advance(300))
    # A known miss at 128 cancels the more distant probe, yet a success at
    # both endpoints of [64,128] does not settle the hole inside.
    samples = delta["sparse"][entry]
    assert [s["ordinal"] for s in samples] == ([32, 64, 128] if disprove else [32, 64, 128, 256])
    assert samples[2]["matched"] is not disprove
    assert delta["checks"][entry]["first_failure"]["ordinal"] == 69
    assert delta["checks"][entry]["executed"] == 70
    assert delta["speculative_calls"] == len(samples)
    assert delta["calls"] == 70 + len(samples) - 2
    assert delta["pairs"] == 70 + len(samples)


def test_restart_after_the_shorter_source_finished(catalog, tmp_path):
    entries = ["A000001", "A000002"]
    root = catalog({e: [(i, i) for i in range(n)] for e, n in zip(entries, (20, 60), strict=True)})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entries[0], IDENTITY)
    checks = work.check(str(root), revision, entries, release_completed=True)
    first = json.loads(checks.advance(20))
    assert list(first["checks"]) == entries[:1] and first["pending"] == {entries[1]: 20}
    assert first["pairs"] == 40 and first["calls"] == 20
    saved = checks.checkpoint()
    with pytest.raises(ValueError):
        work.check(str(root), revision, entries[:1], checkpoint=saved, release_completed=True)
    for rest in (entries, entries[1:]):
        resumed = work.check(str(root), revision, rest, checkpoint=saved, release_completed=True)
        last = json.loads(resumed.advance(100))
        assert last["pairs"] == last["new_calls"] == 40
        assert list(last["checks"]) == entries[1:] and last["checks"][entries[1]]["eligible"]
        assert not last["pending"]


if os.environ.get("OEIS_LONG_SCALE") == "1":
    def test_replay_largest_generated_sources_in_bounded_slices(catalog, tmp_path):
        """Scale control, with a fresh execution owner after every source boundary."""
        short, long = "A000001", "A000002"
        sizes = {short: 500001, long: 1578727}
        root = catalog({e: ((i, i) for i in range(n)) for e, n in sizes.items()})
        index, revision = indexed(root, tmp_path / "index")
        entries = list(sizes)
        work = visible(index, short, IDENTITY)
        options = dict(escalating=True, release_completed=True)
        checks = work.check(str(root), revision, entries, **options)
        checks.probe(long, sizes[long] - 1)
        calls = json.loads(work.stats())["calls"]
        total = pairs = 0
        for stop in (10001, 500000, 500001, 1500000, 1578727):
            while total < stop:
                # The first allowance includes one speculative tail position.
                budget = min(stop - total, 16384) + int(total == 0)
                delta = json.loads(checks.advance(budget))
                total += delta["positions"] - int(total == 0)
                calls += delta["new_calls"]
                pairs += delta["pairs"]
                assert delta["positions"] == budget
                assert json.loads(work.stats())["pinned"] <= 21
                for entry, verdict in delta["checks"].items():
                    assert sizes[entry] == total == verdict["matched"]
                    assert verdict["eligible"] and verdict["source_end"]
                    assert verdict["held_out"] == total - 20
                    assert verdict["weight"] == (total - 20) / (total + 60)
                    assert delta["receipts"][entry]["count"] == total
                    entries.remove(entry)
                assert delta["pending"] == dict.fromkeys(entries, total)
            if entries:
                cursor, owner = checks.checkpoint(), work.snapshot()
                assert len(cursor) < 8192 and len(owner) < 65536
                del checks, work
                work = index.start(IDENTITY, [], _native.frozen_package(IDENTITY, []), [entries[0]])
                work.restore(owner)
                assert json.loads(work.stats())["calls"] == 0
                checks = work.check(str(root), revision, entries, checkpoint=cursor, **options)
        assert not entries and calls == sizes[long]
        assert pairs == sum(sizes.values()) + 1
