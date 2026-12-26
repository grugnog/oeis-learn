import pytest

from fixtures.drivers import drain_run, next_page
from fixtures.parents import parent_choices
from oeis_learn import _native, attribution
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

LINE = "(program (return (add (mul (param.get p0) $index) (param.get p1))))"
IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"


def test_visible_donor_buckets_exclude_self_and_weight_each_id_once():
    donors = _native.DonorIndex()
    a = [("-5", "1"), ("3", str(1 << 200))]
    donors.add("A000005", a)
    assert donors.choose("A000005", a, 2) is None
    donors.add("A000005", a)
    donors.add("A000002", a)
    donors.add("A000001", [("-5", "0"), ("3", "2")])
    assert donors.choose("A000003", a, 2) == "A000002"
    assert donors.choose("A000003", [("0", "0")], 2) is None


@pytest.mark.parametrize("bad_reserved", [False, True])
def test_transfer_refits_frozen_donor_and_replays(catalog, tmp_path, monkeypatch, bad_reserved):
    rows = range(-7, 193, 2)
    root = catalog({"A000001": [(n, 2*n + 5) for n in rows],
                    "A000002": [(n, 3*n + 7 + int(bad_reserved and n == rows[-1])) for n in rows]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        a, b = next_page(run)
        run.submit(a, LINE, source="independent")
        run.submit(b, ZERO, source="model")
        drain_run(run, learn=False)
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        target, (structure, subset), tags = run.edit_proposals([b], [0])[0]
        assert target == b and structure == LINE and subset is None
        assert tags["parent"]["entry"] == a["entry"] and tags["parents"] == ["independent"]
        run.propose(b, structure, subset, source="archive_transfer", tags=tags)
    with Run(root, dest, "cpu") as run:
        drain_run(run)
        assert run.transfer_metrics["refits"] == 1
        assert parent_choices(run.parents[b["entry"]])[0]["assignment"] == ["3", "7"]
        assert len(run.archive.entry_ids) == (1 if bad_reserved else 2)
        assert not run.transfer_ready
    saved = saved_status(dest, b["entry"])["first_solution"]
    if bad_reserved:
        assert saved is None
    else:
        assert saved["origin"]["operation"] == "transfer_refit" and saved["origin"]["parent"]["entry"] == a["entry"]
    for p in ((a,) if bad_reserved else (a, b)):
        assert [row["outcome"] for row in replay(root, dest, p["entry"])] == ["pass"]


def test_one_mutation_survives_deferred_selection_and_uses_original_recipient(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)],
                    "A000002": [(i, 2*i) for i in range(100)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        a, b = next_page(run)
        run.submit(a, IDENTITY, source="model")
        run.submit(b, ZERO)
        drain_run(run, learn=False)
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        _, change, tags = run.edit_proposals([b], [0])[0]
        run.propose(b, *change, tags=tags, source="archive_transfer")
        drain_run(run, learn=False)
        assert len(run.transfer_ready) == 1
    with Run(root, dest, "cpu") as run:
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: False)
        run.edit_proposals([a], [0])
        assert len(run.transfer_ready) == 1
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        prompt, change, tags = run.edit_proposals([a], [0])[0]
        assert prompt == b and tags["operation"] == "transfer_mutation"
        assert tags["parent"]["entry"] == a["entry"] and not run.transfer_ready
        run.propose(prompt, *change, source="archive_transfer", tags=tags)
        drain_run(run, learn=False)
        assert not run.transfer_ready
        job = dict(prompt=b, structure=ZERO, origin=dict(tags, operation="transfer_refit"))
        for _ in range(65):
            run.schedule_mutation(job)
        assert len(run.transfer_ready) == 64 and run.transfer_metrics["followup_drops"] == 1


def test_expression_change_in_a_borrowed_recurrence_solves_a_short_entry(catalog, tmp_path, monkeypatch):
    loop = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (int 1)))) (return (get $b)))")
    root = catalog({"A000001": [(i, i) for i in range(24)], "A000002": [(i, 2*i) for i in range(24)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True) as run:
        a, b = next_page(run)
        run.submit(a, loop, source="model")
        run.submit(b, ZERO)
        drain_run(run, learn=False)
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        monkeypatch.setattr(run.rng, "getrandbits", lambda n: 45 if n == 64 else 0)
        for op in ("transfer_refit", "transfer_mutation"):
            prompt, change, tags = run.edit_proposals([b], [0])[0]
            assert tags["operation"] == op
            run.propose(prompt, *change, source="archive_transfer", tags=tags)
            drain_run(run, learn=False)
        assert run.archive.short == 2 and parent_choices(run.parents[b["entry"]])[0]["assignment"] == ["2"]
        assert run.progress()["current_discovery"]["by_strategy"]["transfer_mutation"] == 1
        assert run.transfer_metrics["selected_slots"] == 2 and not run.transfer_ready
        assert run.proposal_sources["archive_transfer"]["submitted"] == 2


def test_transfer_rejects_a_stale_donor_before_refresh_and_drops_withdrawn_support(
        catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(40)],
                    "A000002": [(i, 2*i) for i in range(40)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True) as run:
        donor, target = next_page(run)
        run.submit(donor, IDENTITY, source="model")
        run.submit(target, ZERO)
        drain_run(run, learn=False)
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        assert run.donors.choose(target["entry"], target["terms"], 2) == donor["entry"]
        proof = run.archive.view.support[donor["entry"], IDENTITY]
        run.archive.publisher.publish(withdraw=[proof])
        with pytest.raises(ValueError, match="stale donor projection"):
            run.edit_proposals([target], [0])
        run.accept_results([])
        assert not run.transfer_available(target["entry"])
        assert run.donors.choose(target["entry"], target["terms"], 2) is None
        with pytest.raises(ValueError, match="withdrawn donor support"):
            run.archive.donor_parent(donor["entry"], IDENTITY)


def test_transfer_mutation_misses_origin_but_qualifies_another_recipient(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(40)],
                    "A000002": [(i, 2*i+2) for i in range(40)],
                    "A000003": [(i, 1) for i in range(40)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True) as run:
        donor, target, recipient = next_page(run)
        run.submit(donor, IDENTITY, source="model")
        run.submit(target, ZERO)
        drain_run(run, learn=False)
        assert run.archive.entry_ids == [donor["entry"]]
        parent = run.archive.view.origins[donor["entry"], IDENTITY]
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        # Seed 2 mutates the identity expression into the literal 1.
        monkeypatch.setattr(run.rng, "getrandbits", lambda n: 2 if n == 64 else 0)
        for operation in ("transfer_refit", "transfer_mutation"):
            prompt, change, tags = run.edit_proposals([target], [0])[0]
            assert prompt == target and tags["operation"] == operation
            assert tags["parent"] == attribution.reference(donor["entry"], IDENTITY, [])
            assert tags["parent_proposal"] == parent
            run.propose(prompt, *change, source="archive_transfer", tags=tags)
            drain_run(run, learn=False)
        assert run.archive.entry_ids == [donor["entry"], recipient["entry"]]
        verdict = run.archive.view.support[recipient["entry"], "(program (return (int 1)))"]
        row = run.archive.publisher.verdict(verdict)
        assert row["check"]["matched"] == 40
        proposal = row["supporting_proposal"]
        assert proposal["origin"] == dict(tags, route=attribution.CROSS)
        assert proposal["prompt"]["entry"] == target["entry"]


def test_transfer_refits_constants_and_records_the_producing_version(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, 3*i+4) for i in range(30)],
                    "A000002": [(i, 5*i+2) for i in range(30)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True,
             fast_workers=1, solver_workers=1, check_workers=1, seed=4) as run:
        first, second = next_page(run)
        run.submit(first, LINE)
        drain_run(run)
        assert run.archive.entry_ids == ["A000001"]
        version = run.writer.version
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        target, (structure, subset), tags = run.edit_proposals([second], [0])[0]
        assert target == second and structure == LINE and subset is None
        # Transfer reopens the pre-commutation request while citing the selected binding.
        normalized = "(program (return (add (mul $index (param.get p0)) (param.get p1))))"
        assert tags["parent"] == attribution.reference(first["entry"], normalized, ["3", "4"])
        assert tags["refit"]["structure"] == LINE and tags["refit"]["slot_map"] == [0, 1]
        assert run.donors.choose(second["entry"], second["terms"], tags["donor_seed"]) == first["entry"]
        run.propose(target, structure, subset, tags=tags, source="archive_transfer")
        drain_run(run)
        assert run.archive.entry_ids == ["A000001", "A000002"]
        selected, = run.archive.examples["A000002"]
        row = run.archive.publisher.verdict(run.archive.view.support["A000002", selected])
        assert list(map(int, row["binding"]["assignment"])) == [5, 2]
        proposal = row["supporting_proposal"]
        assert proposal["model_version"] == version
        assert proposal["rewrite"]["original"]["structure"] == structure
        assert proposal["rewrite"]["selected"] == row["binding"]
        assert proposal["origin"] == tags
