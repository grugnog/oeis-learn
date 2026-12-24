"""Isolation tests have no dependency on the private export or reserved panel."""

import pytest

from relatives import Fixture, Solution, adapt, arms, clean, serial_recipients


def test_split_follows_ungrounded_clones_and_future_records():
    hidden = "(program (return (mul $index $index)))"
    first = "(program (return (int 1)))"
    before = Solution(1, "A000001", first)
    records = [
        before, Solution(1, "A000002", hidden), Solution(3, "A000003", hidden),
        Solution(1, "A000004", "(program (return (int 0)))", alternatives=(hidden,)),
        Solution(4, "A000005", first),
    ]
    assert clean(records, {"A000003"}, 2) == [before]
    with pytest.raises(ValueError, match="exposed"):
        clean(records, {"A000001"}, 2)


def test_fixture_replays_every_donor_and_seals_evaluation_labels():
    for cut in (1, 2):
        data = Fixture(cut)
        assert not (set(data.queries) & set(data.archive))
        assert all(set(p) == {"entry", "revision", "terms"} and len(p["terms"]) == 20
                   for p in data.prompts.values())
        assert all(d.entry in serial_recipients(data.rows, d.structure, d.assignment)
                   for d in data.archive.values())
        assert any(not data.relatives(entry) for entry in data.queries)
        assert not any(e.startswith("A9002") for e in data.archive if cut == 1)
        assert "current" in arms() and "live+adapt" in arms()


def test_simple_typed_template_preserves_sharing_and_leaves_control_untouched():
    source = ("(program (local $c0 control) (loop $c0 (control 1)) "
              "(return (add (int 1) (int 1))))")
    changed = adapt(source)
    assert changed.count("(param.get p0)") == 2 and "(control 1)" in changed


def test_chronology_audit_counts_clones_aliases_and_unknowns_without_results():
    from related_audit import MANIFEST, eligibility

    rows = [(1, "early", "clone"), (1, "unlabeled", "other"), (5, "mid", "absent"),
            (19, "late", "clone"), (19, "late", "variant"), (20, "future", "other")]
    panel = dict(manifest=MANIFEST, cuts={"1": ["future", "late", "mid"], "18": ["future", "late"]},
                 families={"early": "component", "mid": "component", "late": "component"})
    report = eligibility(lambda: iter(rows), panel)
    assert report["unique_queries"] == 3 and report["overlap_queries"] == 2
    assert report["training_exposure_verified"] is False
    first, next_cut = report["cuts"].values()
    assert first["earlier_entries"] == 2 and next_cut["earlier_entries"] == 3
    assert first["with_earlier_component"] == 2 and next_cut["with_earlier_component"] == 1
    assert first["with_exact_predecessor"] == 2 and first["flagged"] == 3
    assert next_cut["missing_component"] == 1 and next_cut["flagged"] == 2
    assert first["repeated_structures"] == first["excluded_memberships"] == 2
    panel["cuts"]["18"].append("mid")
    with pytest.raises(ValueError, match="contaminated"):
        eligibility(lambda: iter(rows), panel)
