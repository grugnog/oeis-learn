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
