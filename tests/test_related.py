"""A query is reproducible from one committed generation and its visible projection."""

import json
from pathlib import Path

import pytest

from fixtures.drivers import FittedReplay, drain_checks
from oeis_learn import attribution
from oeis_learn.cli import main


IDENTITY = "(program (return $index))"
BRANCH = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
QUERY = "(program (return (add (param.get p0) $index)))"


@pytest.fixture
def search(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, -i) for i in range(42)],
                    "A000002": [(i, i) for i in range(40)],
                    "A000003": [(i, i) for i in range(40)],
                    "A000004": [(i, i if i != 27 else -i) for i in range(40)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", seed=51, fast_workers=1, solver_workers=1, check_workers=1)) as run:
        session = run.archive
        session.rules = []
        session.enqueue([dict(run="fixture", cursor=i, entry="A000001", solver="fast",
                              model_version=0, policy="fixed", origin=attribution.origin("model"),
                              rng_ref=f"seed/{i}", structure=structure, assignment=assignment)
                         for i, (structure, assignment) in enumerate((
                             (IDENTITY, []), (BRANCH, ["80", "1"]), (BRANCH, ["90", "2"])
                         ), 1)])
        drain_checks(session)
        assert session.publisher.training().entry_ids == ["A000002", "A000003"]
        session.generation = session.save({})["generation"]  # fixed-input replay without a learner
        session.refresh()
        run.save()  # Complete scoring publication, including the independent training summary.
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
    assert got["scope"]["shortlist"] is None and got["scope"]["bindings"] == 6
    assert got["scope"]["fewer_than_requested"]
    assert [r["entry"] for r in got["results"]] == ["A000002", "A000003"]
    assert len(got["evidence"]) == 2
    for rank, row in enumerate(got["results"], 1):
        assert row["rank"] == rank and row["tied"] and "evidence" not in row
        assert row["signals"] == ["structure"] and row["model_version"] is None
        assert {"constants", "ground", "structure", "scores", "binding", "witness"} <= row.keys()
        assert {"shared", "differences"} <= row["witness"].keys()
        assert got["evidence"][row["id"]]["held_out"] == 20
    programs = run_query(search, capsys, group="program")
    assert len(programs["results"]) == len(programs["evidence"]) == 6
    rows = programs["results"]
    assert len({r["id"] for r in rows}) == 6
    # Two equivalent bindings per entry share one rank. Ties use entry then binding.
    assert [(r["structure"], r["entry"], r["ranks"]["structure"]) for r in rows] == [
        (BRANCH, "A000002", 1), (BRANCH, "A000002", 1),
        (BRANCH, "A000003", 1), (BRANCH, "A000003", 1),
        (IDENTITY, "A000002", 2), (IDENTITY, "A000003", 2)]
    assert [r["binding"] for r in rows[:2]] == [r["binding"] for r in rows[2:4]]
    assert rows[0]["binding"] < rows[1]["binding"] and rows[2]["binding"] < rows[3]["binding"]
    assert rows[0]["score"] == pytest.approx(0.10260061026398004)
    assert rows[-1]["score"] == pytest.approx(0.06063155730276945)
    first = run_query(search, capsys, limit=1)
    assert first["results"] == got["results"][:1]
    assert not first["scope"]["fewer_than_requested"]
    text = run_query(search, capsys, fmt="text")
    assert text.index("A000002") < text.index("A000003")
    assert all(r["binding"] in text and r["ground"] in text for r in got["results"])
    newer = run_query(search, capsys, generation=3)
    assert [r["entry"] for r in newer["results"]] == ["A000003"]
    assert newer["scope"]["membership"] != got["scope"]["membership"]
    assert newer["scope"]["membership_generation"] > got["scope"]["membership_generation"]
    assert run_query(search, capsys, generation=1) == got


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
        assert got["scope"]["exhaustive"] and got["scope"]["shortlist"] is None
        assert all(r["signals"] == channels and r["model_version"] == 0 for r in got["results"])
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


def test_saved_query_rejects_a_model_change_during_scoring(search, monkeypatch, capsys):
    from oeis_learn import learning

    score = learning.related_log_probabilities

    def change_version(learner, prompt, rows):
        values = score(learner, prompt, rows)
        learner.invalidate()
        return values

    monkeypatch.setattr(learning, "related_log_probabilities", change_version)
    code = main(["related", "--state", search["state"], "--catalog", search["catalog"],
                 "--generation", "2", "--mode", "combined", "--entry", "A000002", "--format", "json"])
    captured = capsys.readouterr()
    assert code == 2 and "stale related model" in captured.err and not captured.out


@pytest.mark.parametrize("withdraw_primary", [False, True])
def test_same_binding_multiple_proofs_keeps_one_donor(search, tmp_path, capsys, withdraw_primary):
    from oeis_learn.related import _archive_donors

    state = tmp_path / "multiple"
    args = dict(search, state=str(state))
    with FittedReplay(Path(search["catalog"]), state, slice_limit=32, rules=[]) as session:
        for i, rules in enumerate(([], ["cast-round-trip"])):
            session.rules = rules
            session.enqueue([dict(run="multiple", cursor=i, entry="A000001", solver="fast",
                                  model_version=0, policy="fixed", origin=attribution.origin("model"),
                                  rng_ref=f"seed/{i}", structure=IDENTITY, assignment=[])])
            drain_checks(session)
        proofs = [row[0] for row in session.db.execute(
            "SELECT verdict FROM current_support WHERE entry='A000002' ORDER BY verdict")]
        assert len(proofs) == 2
        view = session.publisher.training()
        assert len(view.examples["A000002"]) == 1
        donors, _, receipts = _archive_donors(session.db, session.snapshot)
        item, = [d for d in donors if d.entry == "A000002"]
        assert receipts[item.id] == view.support["A000002", IDENTITY]
        session.save({})
        victim = next(v for v in proofs if (v == receipts[item.id]) == withdraw_primary)
        session.publisher.publish(withdraw=[victim])
        session.save({})
        session.publisher.advance_training(view)
        assert len(view.examples["A000002"]) == 1
        assert view.support["A000002", IDENTITY] == next(v for v in proofs if v != victim)
        surviving = view.support["A000002", IDENTITY]
    first = run_query(args, capsys, generation=1)
    second = run_query(args, capsys, generation=2)
    assert first["results"] == second["results"]
    assert [row["id"] for row in first["results"] if row["entry"] == "A000002"] == [item.id]
    assert first["evidence"][item.id]["verdict"] == receipts[item.id]
    assert second["evidence"][item.id]["verdict"] == surviving != victim


def test_saved_query_refuses_sidecars_and_indirect_work_images(search, capsys):
    recovery = Path(search["state"]) / "recovery"
    marker, = recovery.glob("0000000000000003-*.commit")
    work = recovery / json.loads(marker.read_bytes())["work"]
    args = ["related", "--state", search["state"], "--catalog", search["catalog"],
            "--generation", "3", "--program", search["program"], "--mode", "structure"]

    def rejected(reason):
        assert main(args) == 2
        result = capsys.readouterr()
        assert not result.out and reason in result.err

    for suffix in ("-wal", "-journal"):
        sidecar = recovery / (work.name + suffix)
        sidecar.write_bytes(b"unfinished")
        rejected("sidecar")
        sidecar.unlink()
        sidecar.symlink_to(recovery / "missing")
        rejected("sidecar")
        sidecar.unlink()
    original = work.rename(recovery / "original")
    work.symlink_to(original)
    rejected("indirect recovery image")
