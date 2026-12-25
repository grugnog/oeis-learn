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
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        target, (structure, subset), tags = run.edit_proposals([b], [0])[0]
        assert target == b and structure == LINE and subset is None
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
        assert saved["origin"]["operation"] == "transfer_refit" and saved["origin"]["parent"]["entry"] == a["entry"]
    for p in ((a,) if bad_reserved else (a, b)):
        assert [row["outcome"] for row in replay(root, dest, p["entry"])] == ["pass"]


def test_one_mutation_survives_deferred_selection_and_uses_original_recipient(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)],
                    "A000002": [(i, 2*i) for i in range(100)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        a, b = run.page()
        run.submit(a, "(program (return $index))", source="model")
        run.submit(b, ZERO)
        run.drain(learn=False)
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        _, change, tags = run.edit_proposals([b], [0])[0]
        run.propose(b, *change, tags=tags, source="archive_transfer")
        run.drain(learn=False)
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
        monkeypatch.setattr(run.allocation, "transfer", lambda **_: True)
        monkeypatch.setattr(run.rng, "getrandbits", lambda n: 45 if n == 64 else 0)
        for op in ("transfer_refit", "transfer_mutation"):
            prompt, change, tags = run.edit_proposals([b], [0])[0]
            assert tags["operation"] == op
            run.propose(prompt, *change, source="archive_transfer", tags=tags)
            run.drain(learn=False)
        assert run.archive.short == 2 and parent_choices(run.parents[b["entry"]])[0]["assignment"] == ["2"]
        assert run.progress()["current_discovery"]["by_strategy"]["transfer_mutation"] == 1
        assert run.transfer_metrics["selected_slots"] == 2 and not run.transfer_ready
        assert run.proposal_sources["archive_transfer"]["submitted"] == 2


def test_live_related_union_rejects_stale_dispatch_and_keeps_visible_only():
    from oeis_learn.learning import Learner
    from oeis_learn.related import Donor, RelatedSearch

    entries = ["A000001", "A000002", "A000003", "A000004"]
    target, near, other, wrong = entries
    prompt = lambda entry, values: dict(entry=entry, revision="fixture",
                                        terms=[(str(i), str(n)) for i, n in enumerate(values)])
    prompts = dict(zip(entries, [prompt(target, [2, 3, 4]), prompt(near, [2, 3, 4]),
                                prompt(other, [10, -5, 8]), prompt(wrong, [0, 0, 0])], strict=True))
    learner = Learner("cpu")
    search = RelatedSearch(3, "root", [Donor(near, LINE, "near", ("1", "2")),
                                        Donor(other, "(program (return $index))", "other"),
                                        Donor(wrong, ZERO, "wrong")], prompts, learner)
    p = prompts[target]
    retrieved = search.live(p, [ZERO], structures=["(program (return $index))"], limit=1)
    assert retrieved["scope"]["shortlist"] == 3
    assert not retrieved["scope"]["exhaustive"] and len(retrieved["results"]) == 1
    result, = retrieved["results"]
    assert search.dispatch(result, p, "root", learner).entry == result["entry"]
    with pytest.raises(ValueError, match="stale"):
        search.dispatch(result, p, "changed", learner)
    with pytest.raises(ValueError, match="stale"):
        search.dispatch(result, dict(p, terms=[("0", "0")]), "root", learner)
    with pytest.raises(ValueError, match="stale"):
        search.dispatch(dict(result, binding="forged"), p, "root", learner)
    learner.invalidate()
    with pytest.raises(ValueError, match="stale"):
        search.dispatch(result, p, "root", learner)


def test_related_origin_miss_never_limits_publication_to_the_shortlist(catalog, tmp_path):
    from oeis_learn import attribution
    from oeis_learn.evaluation import FittedReplay
    from oeis_learn.related import Donor, RelatedSearch

    origin, donor, recipient = "A000001", "A000002", "A000003"
    root = catalog({origin: [(i, 2 * i + 1) for i in range(40)],
                    donor: [(i, 0) for i in range(40)], recipient: [(i, i) for i in range(40)]})
    with FittedReplay(root, tmp_path / "replay", rules=[], slice_limit=8) as session:
        prompts = {entry: dict(entry=entry, terms=session.index.prompt(entry),
                               revision=session.snapshot["revision"]) for entry in (origin, donor)}
        search = RelatedSearch(3, "root", [Donor(donor, ZERO, "zero")], prompts)
        chosen, = search.live(prompts[origin], [ZERO])["results"]
        parent = search.dispatch(chosen, prompts[origin], "root", None)
        tags = attribution.origin("transfer_mutation")
        tags["parent"] = attribution.reference(parent.entry, parent.structure, [])
        session.enqueue([dict(run="related", cursor=1, entry=origin, solver="fast", model_version=0,
                              policy="fixed", origin=tags, rng_ref="seed/0",
                              structure="(program (return $index))", assignment=[])])
        session.drain()
        assert session.publisher.training().entry_ids == [recipient]
        verdict, = session.db.execute("SELECT verdict FROM current_examples").fetchone()
        proposal, = session.publisher.verdict(verdict)["proposals"]
        assert proposal["origin"]["parent"] == tags["parent"]
        assert proposal["prompt"]["entry"] == origin


def test_live_related_refit_pins_scores_and_rechecks_constants(catalog, tmp_path):
    import json

    root = catalog({"A000001": [(i, 3*i+4) for i in range(30)],
                    "A000002": [(i, 5*i+2) for i in range(30)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True,
             fast_workers=1, solver_workers=1, check_workers=1, seed=4) as run:
        first, second = (json.loads(run.reader.prompt(e)) for e in ("A000001", "A000002"))
        run.submit(first, LINE)
        run.drain()
        assert run.archive.entry_ids == ["A000001"]
        candidate = run.related_edit(second, [LINE])
        structure, tags = candidate
        assert tags["retrieval"]["source"] == "A000001"
        assert tags["retrieval"]["target"] == "A000002"
        assert tags["retrieval"]["version"] == run.writer.version
        assert tags["retrieval"]["scores"]
        run.submit(second, structure, tags=tags, source="archive_transfer")
        run.drain()
        assert run.archive.entry_ids == ["A000001", "A000002"]
        # Refit the original request. The new binding's own normalization
        # decides its independently verified training structure.
        assert structure == LINE
        selected, = run.archive.examples["A000002"]
        row = run.archive.publisher.verdict(run.archive.view.support["A000002", selected])
        assert list(map(int, row["binding"]["assignment"])) == [5, 2]
        proposal = row["supporting_proposal"]
        assert proposal["rewrite"]["original"]["structure"] == structure
        assert proposal["rewrite"]["selected"] == row["binding"]
        assert proposal["origin"]["retrieval"] == tags["retrieval"]
