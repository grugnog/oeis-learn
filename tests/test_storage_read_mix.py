"""Installed CPU replay counts training reads separately from deliberate cold probes."""

from importlib import import_module

import pytest


@pytest.mark.parametrize("transfer", [True, False])
def test_training_reads_and_cold_control(tmp_path, transfer):
    pytest.importorskip("pyarrow")
    probe = import_module("specs.010-reduce-discovery-storage.read_probe")
    result = probe.compare(tmp_path, pages=4, transfer=transfer)
    sqlite, parquet = result["sqlite"], result["parquet"]
    assert sqlite == parquet
    work = sqlite["work"]
    assert work["pages"] == 4 and work["saves"] == len(sqlite["proof"]["saves"]) == 2
    assert work["updates"] > 0 and work["examples"] >= work["updates"]
    assert work["model"] == work["independent"] > 0
    assert work["edit"] > 0 and bool(work["archive_transfer"]) == transfer
    assert work["fits"] > 0 and work["fit_requests"] >= work["submissions"]
    assert work["edit_slots"] >= work["edit"] + work["archive_transfer"]
    assert work["submissions"] == sum(work[k] for k in ("model", "independent", "edit", "archive_transfer"))
    assert work["transfer_refits"] + work["transfer_mutations"] == work["archive_transfer"]
    assert work["transfer_refits"] == sqlite["reads"]["edit"]["donor"]
    # Transfers here select unchanged donors. Their authenticated empty
    # trace needs no historical refit. Cold simplified reads below still do.
    assert sqlite["reads"]["edit"]["selection"] == 0
    assert bool(sqlite["reads"]["edit"]["donor"]) == transfer
    frequency = sqlite["per_1000_submissions"]
    assert frequency["selection"] == 1000 * sqlite["reads"]["edit"]["selection"] / work["submissions"]
    assert frequency["audit"] == frequency["page"] == 0
    for phase in ("update", "save"):
        assert not any(sqlite["reads"][phase].values())
    for read in ("review", "audit", "donor", "selection", "receipt", "page"):
        assert sqlite["reads"]["cold"][read] > 0
    assert sqlite["proof"]["cold"] == sqlite["proof"]["warm"]


@pytest.mark.parametrize("request_id, answer", [(2, "a"), (1, "b")])
def test_equal_counts_cannot_hide_changed_reads(monkeypatch, request_id, answer):
    probe = import_module("specs.010-reduce-discovery-storage.read_probe")

    def recorded(key, result):
        monkeypatch.setattr(probe.Reader, "audit", lambda _, ordinal: result)
        trace = probe.Reads()
        with trace.observe():
            probe.Reader.audit(None, key)
        return trace

    left, right = recorded(1, "a"), recorded(request_id, answer)
    assert left.counts == right.counts
    with pytest.raises(ValueError, match="unequal"):
        probe.reconcile(left.events, right.events)
