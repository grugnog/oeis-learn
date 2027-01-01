"""Installed CPU replay counts training reads separately from deliberate cold probes."""

import pytest

from fixtures import storage_reads


@pytest.mark.parametrize("transfer", [True, False])
def test_training_reads_and_cold_control(tmp_path, transfer):
    pytest.importorskip("pyarrow")
    result = storage_reads.compare(tmp_path, pages=4, transfer=transfer)
    parquet = result["parquet"]
    assert result["sqlite"] == parquet
    work = parquet["work"]
    assert work["pages"] == 4 and work["saves"] == len(parquet["proof"]["saves"]) == 2
    assert work["updates"] > 0 and work["examples"] >= work["updates"]
    assert work["model"] == work["independent"] > 0
    assert work["edit"] > 0 and bool(work["archive_transfer"]) == transfer
    assert work["fits"] > 0 and work["fit_requests"] >= work["submissions"]
    assert work["edit_slots"] >= work["edit"] + work["archive_transfer"]
    assert work["submissions"] == sum(work[k] for k in ("model", "independent", "edit", "archive_transfer"))
    assert work["transfer_refits"] + work["transfer_mutations"] == work["archive_transfer"]
    assert work["transfer_refits"] == parquet["reads"]["edit"]["donor"]
    # Transfers here select unchanged donors. Their authenticated empty
    # trace needs no historical refit. Cold simplified reads below still do.
    assert parquet["reads"]["edit"]["selection"] == 0
    assert bool(parquet["reads"]["edit"]["donor"]) == transfer
    frequency = parquet["per_1000_submissions"]
    assert frequency["selection"] == 1000 * parquet["reads"]["edit"]["selection"] / work["submissions"]
    assert frequency["audit"] == frequency["page"] == 0
    for phase in ("update", "save"):
        assert not any(parquet["reads"][phase].values())
    for read in ("review", "audit", "donor", "selection", "receipt", "page"):
        assert parquet["reads"]["cold"][read] > 0
    assert parquet["proof"]["cold"] == parquet["proof"]["warm"]


@pytest.mark.parametrize("request_id, answer", [(2, "a"), (1, "b")])
def test_equal_counts_cannot_hide_changed_reads(monkeypatch, request_id, answer):
    def recorded(key, result):
        monkeypatch.setattr(storage_reads.Reader, "audit", lambda _, ordinal: result)
        trace = storage_reads.Reads()
        with trace.observe():
            storage_reads.Reader.audit(None, key)
        return trace

    left, right = recorded(1, "a"), recorded(request_id, answer)
    assert left.counts == right.counts
    with pytest.raises(ValueError, match="unequal"):
        storage_reads.reconcile(left.events, right.events)


def test_donor_and_page_trace_preserves_order_and_repeats(monkeypatch):
    from fixtures.storage_oracle import digest

    def donor(_, entry, index):
        return (entry, index, "chosen")

    monkeypatch.setattr(storage_reads.CurrentArchive, "donor_parent", donor)
    monkeypatch.setattr(storage_reads.Reader, "page", lambda _, ids: [f"row-{i}" for i in ids])
    trace = storage_reads.Reads()
    with trace.observe():
        storage_reads.CurrentArchive.donor_parent(None, "A000001", 7)
        storage_reads.Reader.page(None, [3, 1, 3])
        storage_reads.CurrentArchive.donor_parent(None, "A000001", 7)
    item = ("donor", digest((("A000001", 7), {})), digest(("A000001", 7, "chosen")))
    page = ("page", digest((([3, 1, 3],), {})), digest(["row-3", "row-1", "row-3"]))
    assert trace.events["open"] == [item, page, item]
    with pytest.raises(ValueError, match="unequal"):
        storage_reads.reconcile(trace.events["open"], [item, item, page])
