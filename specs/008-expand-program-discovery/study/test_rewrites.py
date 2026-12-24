"""Small public witnesses for frozen trial cohorts and the structural survey."""
import copy
from hashlib import sha256

import pytest


def test_survey_distinguishes_dominated_dead_and_unreachable_store():
    from rewrites import syntax

    source = ("(program (local $c0 control) (local $c1 control) "
              "(loop $c0 (to_control $index) ) (set $c0 (to_control $index)) (return $index))")
    assert {"loop", "unused", "trailing", "dominated"} <= syntax(source)
    guarded = source.replace("(loop $c0 (to_control $index) )",
                             "(if (false) (then (set $c0 (to_control $index))) (else ))")
    assert "dominated" not in syntax(guarded)
    assert "trailing" not in syntax(source.replace("(return $index)", "(return (to_bigint (get $c0)))"))


def test_exploration_rejects_connected_holdout_and_does_not_consult_its_result():
    from rewrites import exploration

    def first(predicate):
        return next(s for i in range(1000) if predicate(sha256((s := str(i)).encode()).digest()[0]))

    high, low = first(lambda v: v >= 51), first(lambda v: v < 51)
    rows = [
        dict(structure=high, partition="explore", rewrite=dict(original=dict(structure=high))),
        dict(structure=low, partition="holdout", rewrite=dict(proposed=dict(structure=high))),
    ]
    assert list(exploration(rows[:1])) == rows[:1]
    assert list(exploration(rows)) == []


def test_frozen_registration_binds_each_trial_and_order():
    from rewrites import require_freeze

    expected = dict(panel="fixture", trials=[["a", "b"], ["b"]])
    require_freeze(expected, copy.deepcopy(expected))
    changed = copy.deepcopy(expected)
    changed["trials"][0].reverse()
    with pytest.raises(ValueError, match="frozen"):
        require_freeze(expected, changed)


def test_study_window_uses_full_indices_and_forced_pairing(tmp_path):
    import sys
    from pathlib import Path

    from inputs import REVISION
    from oeis_learn import _native, matching
    from rewrites import binding, compared, normalize, registration

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
    try:
        from fixtures.catalog import fixture_catalog
    finally:
        sys.path.pop(0)

    spec = registration()
    assert spec["trials"][-1] == list(_native.TRIAL_REWRITE_RULES)
    entry = "A000001"
    root = fixture_catalog(tmp_path)({entry: [(i, i if i != 26 else 0) for i in range(41)]}, revision=REVISION)
    store = tmp_path / "visible"
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    source = "(program (local $c0 control) (set $c0 (to_control $index)) (set $c0 (to_control $index)) (return $index))"
    before = binding(source, [])
    rules = ["dominated-store"]
    after = binding(normalize(before, rules)["structure"], [])
    assert before != after
    report = compared(_native.CatalogReader(str(root)), index, before, after, entry, rules)
    assert report["complete"] and report["disposition"] == "agreement"
    assert report["original"]["matched"] == 26 and report["published"] == 41


def test_aggregate_receipt_requires_complete_windows_and_all_recipients():
    import json
    from rewrite_receipt import audit

    header = dict(row=1, origin="A000001", original={}, proposed={}, rules=["unit"], trace=["unit"],
                  missing=["A000002"])
    side = dict(matched=1, numeric=2, invalid=0, exhausted=0, held_out=0)
    record = dict(row=1, recipient="A000001", rules=["unit"],
                  evidence=dict(source=dict(entry="A000001", verified_end=True, count=2),
                                published=2, supplemental=0, complete=True, disposition="agreement",
                                original=side, replacement=side,
                                first_difference=None, first_inconclusive=None, first_recovery=None))
    counts = dict(unit=dict(rows=1, changed=1, recipient_pairs=2, missing=1, published=2, agreement=1,
                            kept_original=1))
    assert audit(map(json.dumps, [header, record]), counts)["published"] == 2
    with pytest.raises(ValueError):
        audit(map(json.dumps, [header]), counts)
    with pytest.raises(ValueError):
        audit(map(json.dumps, [header, record, record]), counts)
    record["evidence"]["published"] = 1
    with pytest.raises(ValueError):
        audit(map(json.dumps, [header, record]), counts)


def test_aggregate_receipt_rejects_missing_origin_even_if_total_pairs_agree():
    import json
    from rewrite_receipt import audit

    header = dict(row=1, origin="A000001", original={}, proposed={}, rules=["unit"], trace=["unit"],
                  missing=["A000002"])
    counts = dict(unit=dict(rows=1, changed=1, recipient_pairs=1, missing=1, kept_original=1))
    with pytest.raises(ValueError, match="origin"):
        audit([json.dumps(header)], counts)
    header["missing"] = ["A000001"]
    assert audit([json.dumps(header)], counts)["missing"] == 1


def test_normalization_counts_include_unchanged_inputs():
    from rewrite_receipt import expected_bindings

    raw = ("(program (local $c0 control) (set $c0 (to_control $index)) "
           "(set $c0 (to_control $index)) (return $index))")
    cases = [(i, dict(entry="A000001", structure=source, assignment=[]))
             for i, source in enumerate([raw, "(program (return $index))"])]
    expected, work = expected_bindings(cases, [["dominated-store"], ["unused-local"]])
    assert set(expected) == {(0, "dominated-store")}
    assert work["dominated-store"]["trace"] == {"dominated-store": 1}
    assert work["unused-local"]["trace"] == {}
    assert all(row["calls"] == 2 for row in work.values())


def test_receipt_counts_recoveries_even_when_dual_exhaustion_blocks_selection():
    import json
    from rewrite_receipt import audit

    header = dict(row=1, origin="A000001", original={}, proposed={}, rules=["unit"], trace=["unit"], missing=[])
    original = dict(matched=0, numeric=0, invalid=1, exhausted=5, held_out=0)
    proposed = dict(matched=0, numeric=3, invalid=1, exhausted=2, held_out=0)
    record = dict(row=1, recipient="A000001", rules=["unit"],
                  evidence=dict(source=dict(entry="A000001", verified_end=True, count=6),
                                published=6, supplemental=0, complete=True, disposition="inconclusive",
                                original=original, replacement=proposed, first_difference=None,
                                first_inconclusive={"ordinal": 5}, first_recovery={"ordinal": 0}))
    counts = dict(unit=dict(rows=1, changed=1, recipient_pairs=1, missing=0, published=6,
                            inconclusive=1, kept_original=1))
    outcomes = {}
    totals = audit(map(json.dumps, [header, record]), counts, positions=outcomes)
    assert totals["recovered_positions"] == outcomes["unit"]["recovered_positions"] == 3
    assert outcomes["unit"]["dual_exhausted_positions"] == 2
    record["evidence"]["first_recovery"] = None
    with pytest.raises(ValueError, match="recovery"):
        audit(map(json.dumps, [header, record]), counts)
