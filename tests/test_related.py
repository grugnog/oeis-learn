"""A query is reproducible from one committed generation and its visible projection."""

import json
from pathlib import Path

import pytest

from oeis_learn import attribution
from oeis_learn.cli import main
from oeis_learn.evaluation import FittedReplay

IDENTITY = "(program (return $index))"
BRANCH = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
QUERY = "(program (return (add (param.get p0) $index)))"


@pytest.fixture
def search(catalog, tmp_path):
    import torch
    from oeis_learn.learning import Learner

    root = catalog({"A000001": [(i, -i) for i in range(42)],
                    "A000002": [(i, i) for i in range(40)],
                    "A000003": [(i, i) for i in range(40)],
                    "A000004": [(i, i if i != 27 else -i) for i in range(40)]})
    state = tmp_path / "state"
    with FittedReplay(root, state, slice_limit=32, rules=[]) as session:
        session.enqueue([dict(run="fixture", cursor=i, entry="A000001", solver="fast",
                              model_version=0, policy="fixed", origin=attribution.origin("model"),
                              rng_ref=f"seed/{i}", structure=structure, assignment=assignment)
                         for i, (structure, assignment) in enumerate((
                             (IDENTITY, []), (BRANCH, ["80", "1"]), (BRANCH, ["90", "2"])
                         ), 1)])
        session.drain()
        assert session.publisher.training().entry_ids == ["A000002", "A000003"]
        session.save({})  # fixed-input replay without a learner
        with torch.random.fork_rng():
            torch.manual_seed(51)
            session.save(dict(bundle=dict(learner=Learner("cpu").capture()),
                              summary=dict(model_version=0, save_generation=2)))
        session.publisher.publish(withdraw=[row[0] for row in session.db.execute(
            "SELECT verdict FROM current_support WHERE entry='A000002'")])
        session.save({})
    program = tmp_path / "input.json"
    program.write_text(json.dumps(dict(structure=QUERY, assignment=["4"])))
    return dict(state=str(state), catalog=str(root), program=str(program))


def run_query(query, capsys, *, generation=1, mode="structure", limit=10, fmt="json", **options):
    args = dict(query, generation=generation, mode=mode, limit=limit, format=fmt, **options)
    if "entry" in options:
        args.pop("program")
    result = main(["related", *(v for k, value in args.items() for v in ("--" + k, str(value)))])
    capture = capsys.readouterr()
    assert result == 0, capture.err
    return json.loads(capture.out) if fmt == "json" else capture.out


def test_generation_frozen_results_ties_alternatives_and_evidence(search, capsys):
    got = run_query(search, capsys)
    assert got == run_query(search, capsys)
    assert got["format"] == "oeis-related/v1" and got["generation"] == 1
    assert got["query"]["constants"] == ["4"] and "(int 4)" in got["query"]["ground"]
    assert got["available_signals"] == ["structure"]
    assert got["catalog"]["snapshot"] and got["feature_policy"] and got["rank_policy"]
    assert got["scope"]["distinct_structures"] == 2 and got["scope"]["exhaustive"]
    assert got["scope"]["fewer_than_requested"]
    assert [r["entry"] for r in got["results"]] == ["A000002", "A000003"]
    assert len(got["evidence"]) == 2
    for rank, row in enumerate(got["results"], 1):
        assert row["rank"] == rank and row["tied"] and "evidence" not in row
        assert {"constants", "ground", "structure", "scores", "binding", "witness"} <= row.keys()
        assert {"shared", "differences"} <= row["witness"].keys()
        assert got["evidence"][row["id"]]["held_out"] == 20
    programs = run_query(search, capsys, group="program")
    assert len(programs["results"]) == len(programs["evidence"]) == 6
    assert len({r["id"] for r in programs["results"]}) == 6
    first = run_query(search, capsys, limit=1)
    assert first["results"] == got["results"][:1]
    assert not first["scope"]["fewer_than_requested"]
    text = run_query(search, capsys, fmt="text")
    assert text.index("A000002") < text.index("A000003")
    assert all(r["binding"] in text and r["ground"] in text for r in got["results"])
    assert len(run_query(search, capsys, generation=3)["results"]) == 1


def test_saved_entry_self_unsolved_and_unavailable_signals(search, capsys):
    got = run_query(search, capsys, entry="A000002", group="program")
    assert all(row["entry"] != "A000002" for row in got["results"])
    unsolved = run_query(search, capsys, entry="A000001")
    assert not unsolved["results"] and "unsolved" in str(unsolved["omissions"])
    absent = run_query(search, capsys, mode="writer", target="A000001")
    assert not absent["results"] and "model" in str(absent["omissions"])
    unprompted = run_query(search, capsys, generation=2, mode="encoder")
    assert not unprompted["results"] and "prompt" in str(unprompted["omissions"])
    Path(search["program"]).write_text(IDENTITY)
    by_file = run_query(search, capsys, group="program")
    assert len(by_file["results"]) == 4
    assert all(r["structure"] != IDENTITY for r in by_file["results"])


def test_pinned_weights_and_fused_channels(search, capsys):
    for mode in ("encoder", "writer", "combined"):
        got = run_query(search, capsys, generation=2, mode=mode, target="A000001")
        assert got == run_query(search, capsys, generation=2, mode=mode, target="A000001")
        assert got["model"]["version"] == 0 and got["model"]["digest"]
        assert len(got["results"]) == 2
        channels = ["structure", "encoder", "writer"] if mode == "combined" else [mode]
        assert got["available_signals"] == channels
        assert all(c in got["results"][0]["scores"] for c in channels)
        if mode == "combined":
            assert got["results"][0]["score"] == pytest.approx(sum(
                1 / (1 + r) for r in got["results"][0]["ranks"].values()))
    by_entry = run_query(search, capsys, generation=2, entry="A000001", mode="combined")
    assert by_entry["available_signals"] == ["encoder", "writer"]


def test_query_conflicts_and_damaged_receipts(search, capsys):
    base = ["related", "--state", search["state"], "--generation", "1", "--catalog", search["catalog"]]
    for args in ([], ["--entry", "A000001", "--program", search["program"]],
                 ["--entry", "A000001", "--target", "A000002"], ["--entry", "A000001", "--limit", "0"]):
        with pytest.raises(SystemExit):
            main(base + args)
    for raw in ("()", '{"structure":"(program (return $index))","assignment":["1"]}'):
        Path(search["program"]).write_text(raw)
        assert main(base + ["--program", search["program"]]) == 2
    Path(search["program"]).write_text(IDENTITY)
    marker, = (Path(search["state"]) / "recovery").glob("0000000000000001-*.commit")
    marker.write_text("{}")
    assert main(base + ["--program", search["program"]]) == 2
    assert "digest" in capsys.readouterr().err


def test_structure_only_survives_missing_model_but_never_uses_damaged_weights(search, capsys):
    state = Path(search["state"]) / "recovery"
    marker, = state.glob("0000000000000002-*.commit")
    model = state / json.loads(marker.read_bytes())["learner"]
    model.write_bytes(b"wrong")
    assert run_query(search, capsys, generation=2)["results"]
    code = main(["related", "--generation", "2", "--catalog", search["catalog"],
                 "--state", search["state"], "--mode", "writer", "--entry", "A000001"])
    assert code == 2 and "corrupt learner" in capsys.readouterr().err
    model.unlink()
    assert run_query(search, capsys, generation=2)["results"]
    unavailable = run_query(search, capsys, generation=2, mode="writer", entry="A000001")
    assert "no saved model" in unavailable["omissions"]


def test_writer_grammar_required_even_for_structural_queries(search, capsys):
    base = ["related", "--state", search["state"], "--generation", "1", "--catalog", search["catalog"],
            "--mode", "structure", "--program", search["program"]]
    for text in ("(program (return (int 2)))",
                 json.dumps(dict(structure="(program (return (int 2)))", assignment=[]))):
        Path(search["program"]).write_text(text)
        failures = []
        for fmt in ("json", "text"):
            assert main([*base, "--format", fmt]) == 2
            failures.append(capsys.readouterr().err)
        assert failures[0] == failures[1] and "nonstructural literal" in failures[0]
    Path(search["program"]).write_text(QUERY)
    report = run_query(search, capsys)
    assert report["query"]["constants"] is None and report["results"]


@pytest.mark.parametrize("mode", ["encoder", "writer"])
def test_learned_explanations_are_independent_of_ranking(search, capsys, mode):
    settings = dict(generation=2, mode=mode, target="A000001")
    report = run_query(search, capsys, **settings)
    text = run_query(search, capsys, **settings, fmt="text")
    for row in report["results"]:
        assert set(row["scores"]) == set(row["ranks"]) == {mode}
        assert row["witness"]["query_structure"] == QUERY
        assert row["witness"]["shared"] and row["witness"]["differences"]
    assert "Shared  " in text and "Differences  " in text and f"Matched query  {QUERY}" in text
    absent = run_query(search, capsys, generation=2, mode=mode, entry="A000001")
    assert "no structure for query" in absent["omissions"] and absent["results"]


def test_live_refresh_updates_only_changed_entries_and_evicts_old_postings():
    from oeis_learn.related import Donor, RelatedSearch

    target = dict(entry="A000100", revision="fixture", terms=[("0", "0")])
    prompts = {"A%06d" % i: dict(entry="A%06d" % i, revision="fixture", terms=[("0", str(i))])
               for i in range(1, 100)}
    donors = [Donor(name, IDENTITY, "b") for name in prompts]
    search = RelatedSearch(1, "first", donors, prompts)
    result = search.live(target, [IDENTITY], limit=2)
    assert result["scope"]["shortlist"] <= 6
    old = result["results"][0]
    changed = {"A000001", "A000099"}
    replacement = Donor("A000099", QUERY, "slot", ("0",))
    search.refresh(2, "second", changed, [replacement], {"A000099": prompts["A000099"]})
    with pytest.raises(ValueError, match="stale"):
        search.dispatch(old, target, "first", None)
    expected = RelatedSearch(2, "second", donors[1:-1] + [replacement],
                             {e: p for e, p in prompts.items() if e != "A000001"})
    assert search.live(target, [QUERY], limit=2) == expected.live(target, [QUERY], limit=2)
    assert search.query(program=QUERY) == expected.query(program=QUERY)
    assert "A000099" in [row["entry"] for row in search.live(target, [QUERY], limit=2)["results"]]


@pytest.mark.parametrize("withdraw_primary", [False, True])
def test_same_binding_multiple_proofs_keeps_one_donor(search, tmp_path, capsys, withdraw_primary):
    from oeis_learn.related import _archive_donors, live_search

    state = tmp_path / "multiple"
    args = dict(search, state=str(state))
    with FittedReplay(Path(search["catalog"]), state, slice_limit=32, rules=[]) as session:
        for i, rules in enumerate(([], ["cast-round-trip"])):
            session.rules = rules
            session.enqueue([dict(run="multiple", cursor=i, entry="A000001", solver="fast",
                                  model_version=0, policy="fixed", origin=attribution.origin("model"),
                                  rng_ref=f"seed/{i}", structure=IDENTITY, assignment=[])])
            session.drain()
        proofs = [row[0] for row in session.db.execute(
            "SELECT verdict FROM current_support WHERE entry='A000002' ORDER BY verdict")]
        assert len(proofs) == 2
        view = session.publisher.training()
        assert len(view.training_rows["A000002"]) == 1
        donors, prompts, receipts = _archive_donors(session.db, session.snapshot)
        item, = [d for d in donors if d.entry == "A000002"]
        assert receipts[item.id] == view.support["A000002", IDENTITY]
        index = live_search(session, None, session.publisher.generation)
        assert index.receipts[item.id] == receipts[item.id]
        before = index.live(prompts["A000003"], [IDENTITY])
        session.save({})
        victim = next(v for v in proofs if (v == receipts[item.id]) == withdraw_primary)
        session.publisher.publish(withdraw=[victim])
        session.save({})
        session.publisher.refresh_training(view)
        assert len(view.training_rows["A000002"]) == 1
        assert view.support["A000002", IDENTITY] == next(v for v in proofs if v != victim)
        updated = live_search(session, None, session.publisher.generation, index)
        assert updated is index and index.receipts[item.id] == view.support["A000002", IDENTITY]
        after = index.live(prompts["A000003"], [IDENTITY])
        assert [row["id"] for row in before["results"]] == [row["id"] for row in after["results"]] == [item.id]
    first = run_query(args, capsys, generation=1)
    second = run_query(args, capsys, generation=2)
    assert first["results"] == second["results"]
    assert second["evidence"][item.id]["verdict"] != victim
