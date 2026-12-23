import pytest

from fixtures.parents import parent_choices
from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

LINE = "(program (return (add (mul (param.get p0) $index) (param.get p1))))"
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
        a, b = run.page()
        run.submit(a, LINE, source="independent")
        run.submit(b, ZERO, source="model")
        run.drain(learn=False)
        monkeypatch.setattr(run.rng, "randrange", lambda start, *rest: start if rest else 0)
        target, (structure, subset), tags = run.edit_proposals([b], [0])[0]
        assert target == b and structure == "(program (return (add (mul $index (param.get p0)) (param.get p1))))" and subset is None
        assert tags["parent"]["entry"] == a["entry"] and tags["parents"] == ["independent"]
        run.propose(b, structure, subset, source="archive_transfer", tags=tags)
    with Run(root, dest, "cpu") as run:
        run.drain()
        assert run.transfer_metrics["refits"] == 1
        assert parent_choices(run.parents[b["entry"]])[0]["assignment"] == ["3", "7"]
        assert len(run.archive.entry_ids) == (1 if bad_reserved else 2)
        assert not run.transfer_ready
    saved = saved_status(dest, b["entry"])["first_solution"]
    if bad_reserved:
        assert saved is None
    else:
        assert saved["operation"] == "transfer_refit" and saved["parent"]["entry"] == a["entry"]
    for p in ((a,) if bad_reserved else (a, b)):
        assert [row["outcome"] for row in replay(root, dest, p["entry"])] == ["pass"]


def test_one_mutation_survives_disable_and_uses_original_recipient(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)],
                    "A000002": [(i, 2*i) for i in range(100)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        a, b = run.page()
        run.submit(a, "(program (return $index))", source="model")
        run.submit(b, ZERO)
        run.drain(learn=False)
        monkeypatch.setattr(run.rng, "randrange", lambda start, *rest: start if rest else 0)
        _, change, tags = run.edit_proposals([b], [0])[0]
        run.propose(b, *change, tags=tags, source="archive_transfer")
        run.drain(learn=False)
        assert len(run.transfer_ready) == 1
    with Run(root, dest, "cpu") as run:
        run.edit_proposals([a], [0])
        assert len(run.transfer_ready) == 1
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        monkeypatch.setattr(run.rng, "randrange", lambda start, *rest: start if rest else 0)
        prompt, change, tags = run.edit_proposals([a], [0])[0]
        assert prompt == b and tags["operation"] == "transfer_mutation"
        assert tags["parent"]["entry"] == a["entry"] and not run.transfer_ready
        run.propose(prompt, *change, source="archive_transfer", tags=tags)
        run.drain(learn=False)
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
        a, b = run.page()
        run.submit(a, loop, source="model")
        run.submit(b, ZERO)
        run.drain(learn=False)
        monkeypatch.setattr(run.rng, "randrange", lambda n: 0)
        monkeypatch.setattr(run.rng, "getrandbits", lambda n: 45 if n == 64 else 0)
        for op in ("transfer_refit", "transfer_mutation"):
            prompt, change, tags = run.edit_proposals([b], [0])[0]
            assert tags["operation"] == op
            run.propose(prompt, *change, source="archive_transfer", tags=tags)
            run.drain(learn=False)
        assert run.archive.short == 2 and parent_choices(run.parents[b["entry"]])[0]["assignment"] == ["2"]
        assert run.tags.rows["transfer_mutation"]["first_short"] == 1
        assert run.transfer_metrics["selected_slots"] == 2 and not run.transfer_ready
        assert run.proposal_sources["archive_transfer"]["submitted"] == 2
