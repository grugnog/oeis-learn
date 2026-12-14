"""Small frozen study-9 panel with independently specified expected cohorts."""
from dataclasses import dataclass, replace

import pytest


@dataclass(frozen=True)
class Exposure:
    earlier: int | None
    later: int
    families: dict
    # Positive training receipts survive gaps. Negative claims need coverage
    # of the entire family, including the run before conversion.
    trained: tuple
    preconversion_complete: frozenset
    through: dict
    expected: dict


@pytest.fixture
def exposure():
    return Exposure(
        earlier=34, later=52,
        families={"A000001": "old", "A000002": "new", "A000003": "held",
                  "A000004": "gap", "A000005": "relative", "A000006": "relative",
                  "A000007": "partial"},
        trained=((12, "A000001"), (42, "A000002"), (52, "A000006"), (53, "A000003")),
        preconversion_complete=frozenset({"old", "new", "held", "relative", "partial"}),
        through={"old": 52, "new": 52, "held": 52, "gap": 52, "relative": 52, "partial": 51},
        expected={"A000001": "retention", "A000002": "acquisition", "A000003": "unseen",
                  "A000004": "unknown", "A000005": "exposed-relative",
                  "A000006": "acquisition", "A000007": "unknown"})


@pytest.fixture
def single_checkpoint(exposure):
    return replace(exposure, earlier=None)


def unseen_control(panel):
    complete = {family for family in panel.preconversion_complete if panel.through[family] >= panel.later}
    exposed = {panel.families[aid] for gen, aid in panel.trained if gen <= panel.later}
    return {aid for aid, family in panel.families.items() if family in complete - exposed}


def test_membership_receipts_bracket_endpoints(exposure):
    p = exposure
    retained = {aid for gen, aid in p.trained if gen <= p.earlier}
    acquired = {aid for gen, aid in p.trained if p.earlier < gen <= p.later} - retained
    assert retained == {k for k, v in p.expected.items() if v == "retention"}
    assert acquired == {k for k, v in p.expected.items() if v == "acquisition"}
    assert unseen_control(p) == {k for k, v in p.expected.items() if v == "unseen"}
    assert "A000005" in unseen_control(replace(p, later=51))
    assert "A000005" not in unseen_control(p)
    assert "A000003" not in unseen_control(replace(p, trained=p.trained+((52, "A000003"),)))


def test_missing_history_is_not_negative_evidence(exposure):
    assert exposure.expected["A000004"] == exposure.expected["A000007"] == "unknown"
    repaired = replace(exposure, preconversion_complete=exposure.preconversion_complete | {"gap"},
                       through=dict(exposure.through, partial=52))
    assert unseen_control(repaired) - unseen_control(exposure) == {"A000004", "A000007"}


def test_missing_endpoint_preserves_present_reliance_panel(single_checkpoint, exposure):
    assert single_checkpoint.earlier is None
    assert single_checkpoint.later == exposure.later
    assert unseen_control(single_checkpoint) == unseen_control(exposure) == {"A000003"}


def test_actual_exposure_partition_and_gaps(exposure):
    from assessment.workstation_retention import classify

    p = exposure
    def partition(pre, through):
        return classify(p.families, p.trained, pre, through, p.earlier, p.later)

    assert partition(p.preconversion_complete, p.through) == p.expected
    missing = partition(set(), {})
    assert missing["A000001"] == "retention"  # Positive membership survives the gap.
    assert missing["A000002"] == missing["A000003"] == "unknown"
    assert missing["A000005"] != "unseen"
    assert partition(p.preconversion_complete, dict(p.through, held=51))["A000003"] == "unknown"
