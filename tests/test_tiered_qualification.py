"""Public API checks against the exact two pinned regression b-files."""
import hashlib
import json
from math import isqrt

import pytest

from fixtures.parents import parent_choices
from fixtures.queues import take_job
from oeis_learn import _native


def beatty_term(n):
    return (123 * n + isqrt(5 * (55 * n) ** 2)) // 2


def compile_program(source):
    package, _ = json.loads(_native.visible_batch([(source, [("0", "0")])]))[0]
    return json.dumps(package)


def reference_program(entry):
    if entry == "A055642":
        digits = "(int 1)"
        for length in range(2, 6):
            digits = f"(select (le (int {10 ** (length - 1)}) $index) (int {length}) {digits})"
        return f"(program (return {digits}))"

    # For 1 <= n <= 10,000, the successive changes of the correction fall
    # at multiples of 123: floor(k * phi**10) = 123*k - 1 for k <= 82.
    # Determine floor(n/123) by long division in the guest's integer language.
    body = ["(local $rem bigint)", "(local $quot bigint)", "(set $rem $index)"]
    for bit in reversed(range(7)):
        step = 123 * (1 << bit)
        body.append(f"(if (le (int {step}) (get $rem)) "
                    f"(then (set $rem (sub (get $rem) (int {step}))) "
                    f"(set $quot (add (get $quot) (int {1 << bit})))) (else))")
    body.append("(return (select (eq $index (int 0)) (int 0) "
                "(sub (sub (mul (int 123) $index) (int 1)) (get $quot))))")
    return "(program " + " ".join(body) + ")"


@pytest.mark.parametrize(
    "entry,term,oid,shortcut,failing_index,expected,actual",
    [
        (
            "A055642",
            lambda n: len(str(n)),
            "25db98a312992d131ca31c629d0a615cda7dc6f712b5b028ba02f668029ecd2b",
            "(program (return (select (le $index (int 9)) (int 1) (int 2))))",
            100, 3, 2,
        ),
        (
            "A004925",
            beatty_term,
            "1de47872c13e1ba06cd6701d31324e9062db974d9915eec319495a4f47035b98",
            "(program (return (select (eq $index (int 0)) (int 0) (sub (mul (int 123) $index) (int 1)))))",
            123, 15127, 15128,
        ),
    ],
)
def test_qualification_uses_original_and_stops_at_first_mismatch(
    catalog, entry, term, oid, shortcut, failing_index, expected, actual,
):
    root = catalog({entry: [(n, term(n)) for n in range(10_001)]})
    assert hashlib.sha256((root / "git-bfiles" / oid).read_bytes()).hexdigest() == oid
    reader = _native.CatalogReader(str(root))
    executable = compile_program(shortcut)
    verdict = json.loads(reader.qualify(entry, reader.revision, executable, _native.guest_bytes()))
    assert verdict["band"] == "100-999"
    assert verdict["stop_reason"] == "mismatch"
    assert verdict["eligible"] is False
    assert verdict["matched"] == failing_index
    assert verdict["executed"] == failing_index + 1
    assert verdict["checked_indices"] == list(map(str, range(failing_index + 1)))
    failure = verdict["first_failure"]
    assert (failure["index"], failure["expected"], failure["actual"]) == (
        str(failing_index), str(expected), str(actual),
    )
    reference = compile_program(reference_program(entry))
    complete = json.loads(reader.qualify(entry, reader.revision, reference, _native.guest_bytes()))
    assert complete["matched"] == complete["executed"] == 10_001
    assert complete["band"] == "1000-10001"
    assert complete["eligible"] and complete["source_end"] and complete["stop_reason"] == "source_end"


@pytest.mark.parametrize(
    "source,expected_stop,eligible",
    [("bfile", "source_end", True), ("main", "source_limited", False), ("missing", "source_unavailable", False)],
)
def test_qualification_distinguishes_sources(catalog, source, expected_stop, eligible):
    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(-5, 25)]}, source=source)
    reader = _native.CatalogReader(str(root))
    result = json.loads(reader.qualify(
        entry, reader.revision, compile_program("(program (return $index))"), _native.guest_bytes(),
    ))
    assert result["stop_reason"] == expected_stop
    assert result["eligible"] is eligible
    if source != "missing":
        assert result["matched"] == result["executed"] == 30
        assert result["band"] == "20-99"
        assert result["checked_indices"] == list(map(str, range(-5, 25)))


def test_full_matches_include_short_listings_and_record_the_first_prediction(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    root = catalog({"A000001": [(n, n) for n in range(19)], "A000002": [(n, n) for n in range(-234, 0)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        for prompt in run.page():
            run.submit(prompt, "(program (return $index))")
        run.drain(learn=False)
        report = run.progress()
        assert report["qualification_stop_reasons"]["source_end"] == 2
        assert report["full_matches"] == report["possible_extensions"] == 2
        assert report["sequences_solved"] == 1
    audit, = saved_status(state, "A000002")["qualifications"]
    q = audit["qualification"]
    assert q["matched"] == q["executed"] == len(q["checked_indices"]) == 234
    assert q["checked_indices"][-1] == "-1" and q["held_out"] == 214
    assert q["possible_extension"] == {"index": "0", "value": "0"}
    assert replay(root, state, "A000002")[0]["possible_extension"] == q["possible_extension"]

    from fixtures.learner import command
    from oeis_learn.qualification import BANDS

    summary = saved_status(state)
    generation = summary["save_generation"]

    def listed(*filters):
        return command("list", "sequences", "--state", state, "--generation", generation,
                       "--format", "ids", *filters).stdout.splitlines()

    assert len(listed()) == summary["sequences_solved"] == 1
    assert {band: len(listed("--tier", band)) for band in BANDS} == summary["qualified_entries_by_band"]
    assert len(listed("--category", "full-match")) == summary["full_matches"] == 2
    assert len(listed("--category", "possible-extension")) == summary["possible_extensions"] == 2
    result = command("list", "programs", "--state", state, "--entry", "A000002",
                     "--category", "possible-extension", "--format", "jsonl")
    program = json.loads(result.stdout)
    assert program["audit_id"] == audit["audit_id"] and program["program"] == "(program (return $index))"
    assert program["possible_extension"] == q["possible_extension"]


def test_failed_next_execution_preserves_a_full_match(catalog):
    from oeis_learn.rewrite import review

    root = catalog({"A000001": [(n, -n) for n in range(-23, 1)]}, source="main")
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    program = "(program (return (to_bigint (to_control (sub (int 0) $index)))))"
    package = json.loads(_native.frozen_package(program, []))
    q = review(reader, prompt, program, [], package, _native.guest_bytes(), rules=[])["qualification"]
    assert (q["stop_reason"], q["executed"], q["matched"]) == ("source_limited", 24, 24)
    assert not q["eligible"] and "possible_extension" not in q
    assert json.loads(_native.execute(program, ["1"]))[0]["outcome"] == "invalid_operation"


def test_lost_probe_and_historical_audits_do_not_invent_predictions(catalog, tmp_path):
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    program = "(program (return $index))"
    with Run(root, state, "cpu") as run:
        prompt, = run.page()
        selected = []
        evidence = review(run.reader, prompt, program, [], json.loads(_native.frozen_package(program, [])),
                          _native.guest_bytes(), selected=selected.append)
        completed = selected[-1]["completed_audit"]
        job = dict(cursor=1, prompt=prompt, executable=evidence["executable"], fit=dict(structure=program, assignment=[]))
        run.workers.submit("admit", job)
        slot = next(s for s in run.workers.slots if s.lane == "check")
        from unittest.mock import patch
        with patch.object(run.workers, "_send"):
            run.workers.dispatch()
        assert slot.stage == "admit"
        pending = run.workers.pending()
        run.workers.receive(slot, "audit_selected", {"completed_audit": completed}, None)
        assert "audit_selected" not in pending[0][1]
        run.accept_results(run.workers.receive(slot, "done", [None], (1000, "worker_failure")))
        assert run.progress()["sequences_solved"] == run.progress()["full_matches"] == 1
        assert run.progress()["possible_extensions"] == 0
    assert "possible_extension" not in replay(root, state, "A000001")[0]
    with Run(root, state, "cpu") as run:
        assert run.progress()["full_matches"] == 1 and run.progress()["possible_extensions"] == 0
        run.verified(evidence)
        run.verified(evidence)
    totals = saved_status(state)
    assert totals["full_matches"] == totals["possible_extensions"] == totals["verified_structures"] == 1


@pytest.mark.parametrize(("domain", "expected"), [("finite", None), ("unknown", None), ("infinite", "6")])
def test_sparse_extension_needs_a_known_next_input(catalog, domain, expected):
    import sqlite3
    from oeis_learn.rewrite import review

    root = catalog({"A000001": [(1, 1), (3, 3), (5, 5)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain',?)", (domain,))
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    program = "(program (return $index))"
    q = review(reader, prompt, program, [], json.loads(_native.frozen_package(program, [])),
               _native.guest_bytes())["qualification"]
    assert q["matched"] == 3
    assert q.get("possible_extension") == ({"index": expected, "value": expected} if expected else None)


def test_extension_is_never_a_published_main_entry_term(catalog):
    import sqlite3
    from oeis_learn.rewrite import review

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET main_terms=?", (json.dumps(list(map(str, range(25)))),))
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    program = "(program (return $index))"
    q = review(reader, prompt, program, [], json.loads(_native.frozen_package(program, [])),
               _native.guest_bytes())["qualification"]
    assert q["checked_indices"][-1] == "23" and "possible_extension" not in q


def test_live_shortcuts_remain_reportable_and_untrained(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    candidates = {
        "A004925": (beatty_term, "(program (return (select (eq $index (int 0)) (int 0) "
                    "(sub (mul (param.get p0) $index) (int 1)))))", ["123"], 123),
        "A055642": (lambda n: len(str(n)), "(program (return (select (le $index (param.get p0)) "
                    "(int 1) (param.get p1))))", ["9", "2"], 100),
    }
    root = catalog({entry: [(n, term(n)) for n in range(10_001)]
                    for entry, (term, _, _, _) in candidates.items()})
    state = tmp_path / "state"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        for prompt in run.page():
            _, structure, assignment, _ = candidates[prompt["entry"]]
            # Start at the ordinary visible worker with a fixed fit for reproducible counterexamples.
            ground = _native.validate_assignment(structure, assignment)
            run.submit(prompt, structure, source="independent")
            job = take_job(run.workers, "fast")
            job["fit"] = dict(structure=structure, assignment=assignment, ground=ground, outcome="fitted")
            run.workers.submit("visible", job)
        run.drain()
        assert not run.archive.entry_ids and run.writer.version == 0
    for entry, (_, _, _, count) in candidates.items():
        status = saved_status(state, entry)
        assert status["first_solution"] is None
        record, = status["qualifications"]
        verdict = record["qualification"]
        assert not record["representative"] and not verdict["eligible"]
        if entry == "A055642":
            observation, = record["threshold_observations"]
            assert (observation["threshold"], observation["visible_runs"]) == ("9", 2)
        assert (verdict["matched"], verdict["executed"], verdict["band"]) == (count, count + 1, "100-999")
        repeat, = replay(root, state, entry)
        assert repeat["outcome"] == "mismatch" and repeat["first_failure"] == verdict["first_failure"]


def test_live_worker_validates_prompt_and_package(catalog):
    from oeis_learn.workers import native_stage

    reader = _native.CatalogReader(str(catalog({"A000001": [(n, n + 2) for n in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    structure = "(program (return (add $index (param.get p0))))"
    fit = dict(structure=structure, assignment=["2"])
    executable = json.loads(compile_program("(program (return (add $index (int 2))))"))
    job = dict(prompt=prompt, fit=fit, executable=executable)
    bad_limits = dict(executable, rules=dict(executable["rules"], fuel=executable["rules"]["fuel"] + 1))
    bad_literals = dict(executable, literals=["3"])
    bad_prompt = dict(prompt, terms=[["0", "4"], *prompt["terms"][1:]])
    with pytest.raises(ValueError, match="prompt"):
        native_stage(reader, "admit", [dict(job, prompt=bad_prompt)])
    failed_limits, failed_literals, passed = native_stage(reader, "admit", [
        dict(job, executable=bad_limits), dict(job, executable=bad_literals), job,
    ])
    assert failed_limits == failed_literals == (None, {"invalid_source": 1})
    assert passed[0]["qualification"]["eligible"] and not passed[1]


@pytest.mark.parametrize("values,runs", [([1, 1, 1], 1), ([1, 1, 2], 2), ([1, 2, 1], None)])
def test_index_threshold_diagnostic_is_based_on_visible_targets(values, runs):
    source = "(program (return (select (le $index (int 9)) (int 1) (int 2))))"
    result = json.loads(_native.threshold_observations(source, [(str(i), str(v)) for i, v in enumerate(values)]))
    terms = [(str(i), str(v)) for i, v in enumerate(values)]
    local = "(program (local $q bool) (set $q (le $index (int 9))) %s (return (select (get $q) (int 1) (int 2))))"
    assert json.loads(_native.threshold_observations(local % "", terms)) == result
    assert json.loads(_native.threshold_observations(local % "(set $q (false))", terms)) == []
    typed = "(program (return (select (control.lt (to_control $index) (control 1)) (int 1) (int 2))))"
    assert json.loads(_native.threshold_observations(typed, terms)) == ([] if runs is None else [
        dict(operator="control.lt", index_on_left=True, threshold="1", visible_runs=runs)])
    assert json.loads(_native.execute(typed, ["-1"]))[0]["outcome"] == "invalid_operation"
    unused = "(program (local $q bool) (set $q (le $index (int 9))) (return (int 0)))"
    assert json.loads(_native.threshold_observations(unused, terms)) == []
    assert result == ([] if runs is None else [
        dict(operator="le", index_on_left=True, threshold="9", visible_runs=runs),
    ])


def test_retry_keeps_source_failure_and_can_qualify(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    pairs = [(n, n) for n in range(131)]
    root = catalog({"A000001": pairs}, source="missing")
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
        assert not run.archive.entry_ids
    raw = "".join(f"{n} {v}\n" for n, v in pairs).encode()
    original = root / "git-bfiles" / hashlib.sha256(raw).hexdigest()
    original.parent.mkdir()
    original.write_bytes(raw)
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        run.submit(json.loads(run.reader.prompt("A000001")), "(program (return $index))")
        run.drain()
        assert run.archive.entry_ids == ["A000001"]
    audits = saved_status(destination, "A000001")["qualifications"]
    assert [(a["qualification"]["stop_reason"], a["qualification"]["matched"]) for a in audits] == [
        ("source_unavailable", 120), ("source_end", 131),
    ]
    records = replay(root, destination, "A000001")
    changed, = [row for row in records if row.get("replay_changed")]
    assert changed["recorded"] == audits[0]["qualification"]
    assert changed["outcome"] == "pass" and changed["matched"] == 131
    assert changed["projection_receipt"] == changed["recorded"]["projection_receipt"]
    assert len({r["audit_context"] for r in records}) == 1
    assert {r["audit_id"] for r in records} == {r["audit_id"] for r in audits}


def test_replay_checks_the_recorded_projection_receipt(catalog):
    from oeis_learn.workers import replay_evidence

    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(131)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt(entry))["terms"]
    executable = compile_program("(program (return $index))")
    guest = _native.guest_bytes()
    observed = json.loads(reader.qualify(entry, reader.revision, executable, guest, prompt=prompt))
    assert observed.pop("projection_receipt")
    with pytest.raises(ValueError, match="differs from archived evidence"):
        replay_evidence(reader, entry, reader.revision, guest=guest, qualification=observed,
                        prompt=prompt, **json.loads(executable))


def test_equivalent_bindings_keep_one_deterministic_representative(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    from oeis_learn.workers import native_stage

    structure = "(program (return (select (lt $index (int 0)) (param.get p0) $index)))"
    root = catalog({"A000001": [(n, n) for n in range(24)]})
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        prompt = run.page()[0]
        for n in ("9", "2", "2"):
            assignment = [n]
            ground = _native.validate_assignment(structure, assignment)
            executable = json.loads(compile_program(ground))
            fit = dict(structure=structure, assignment=assignment, ground=ground)
            (evidence, errors), = native_stage(run.reader, "admit", [dict(prompt=prompt, fit=fit, executable=executable)])
            assert not errors and evidence["qualification"]["eligible"]
            run.verified(evidence)
            if n == "9":
                run.save()
        assert json.loads(run.archive.representatives["A000001", structure][-2]) == ["2"]
        assert len(run.archive.training_rows["A000001"]) == 1
    status = saved_status(destination, "A000001")
    assert len(status["qualifications"]) == 2
    assert [a["assignment"] for a in status["qualifications"] if a["representative"]] == [["2"]]
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        assert json.loads(run.archive.representatives["A000001", structure][-2]) == ["2"]
        assert len(run.archive.training_rows["A000001"]) == 1


def test_removing_a_partial_audit_prevents_archive_activation(catalog, tmp_path):
    import sqlite3

    from oeis_learn.run import Run

    root = catalog({"A000001": [(n, n) for n in range(23)] + [(23, -1)]})
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    with sqlite3.connect(destination / "archive.sqlite") as db:
        assert db.execute("DELETE FROM clean_events WHERE representative=0").rowcount == 1
    with pytest.raises(ValueError, match="qualification (membership|count)"):
        Run(root, destination, "cpu", solver_workers=1, check_workers=1)


def test_hidden_failure_position_does_not_change_correction(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    winner_and_edit = []
    for failure in (22, 23):
        root = catalog({"A000001": [(n, -failure if n == failure else n) for n in range(40)]},
                       name=f"corpus-{failure}")
        destination = tmp_path / f"state-{failure}"
        with Run(root, destination, "cpu", solver_workers=1, check_workers=1, seed=8) as run:
            prompt, = run.page()
            run.submit(prompt, "(program (return $index))")
            run.drain(learn=False)
            winner_and_edit.append((parent_choices(run.parents["A000001"])[0], run.edit_proposals([prompt], [0])))
            assert not run.archive.entry_ids
        audit, = saved_status(destination, "A000001")["qualifications"]
        assert audit["qualification"]["first_failure"]["index"] == str(failure)
    assert winner_and_edit[0] == winner_and_edit[1]


def test_original_must_confirm_the_visible_projection(catalog):
    import sqlite3

    from fixtures.catalog import projection_digest

    root = catalog({"A000001": [(n, n) for n in range(131)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        record = json.loads(db.execute("SELECT result FROM processed").fetchone()[0])
        record["indices"].pop(4)
        record["values"].pop(4)
        record["projections"]["terms"]["sha256"] = projection_digest(zip(record["indices"], record["values"]))
        db.execute("UPDATE processed SET result=?", (json.dumps(record),))
    reader = _native.CatalogReader(str(root))
    q = json.loads(reader.qualify("A000001", reader.revision, compile_program("(program (return $index))"),
                                 _native.guest_bytes()))
    assert q["stop_reason"] == "source_conflict" and not q["eligible"]
    assert (q["matched"], q["executed"]) == (4, 4)


@pytest.mark.parametrize("damage", ["wrong_at_eof", "repeated_index", "unknown_stop", "wrong_error",
                                    "extension_on_published_index", "non_integer_prediction"])
def test_inconsistent_receipts_are_rejected_on_write_and_read(damage, tmp_path):
    from oeis_learn import qualification as receipts

    terms = [[str(i), str(i)] for i in range(10)]
    q = dict(policy=receipts.POLICY, entry="A000001", revision="rev", matched=20, executed=20,
             held_out=10, checked_indices=list(map(str, range(20))), band="20-99", source_end=True,
             stop_reason="source_end", first_failure=None, eligible=True, source_id="sha256:test")
    if damage in {"wrong_at_eof", "wrong_error"}:
        q.update(executed=21, checked_indices=q["checked_indices"] + ["20"],
                 first_failure=dict(index="20", expected="20", actual="-1", error=None))
        if damage == "wrong_error":
            q.update(stop_reason="fuel_exhausted", source_end=False, eligible=False)
    elif damage == "repeated_index":
        q["checked_indices"][-1] = "12"
    elif damage == "extension_on_published_index":
        q["possible_extension"] = dict(index="19", value="42")
    elif damage == "non_integer_prediction":
        q["possible_extension"] = dict(index="20", value="1.5")
    else:
        q.update(stop_reason="unknown", source_end=False, eligible=False)
    payload = receipts.encode(dict(qualification=q, prompt=terms, storage_format=receipts.ARCHIVE_FORMAT))
    key = receipts.identifier(q["entry"], "structure", "rule", b"wasm", payload)
    row = receipts.AuditRow(key, 1, q["entry"], "structure", "rule", b"wasm", payload, 0)
    with pytest.raises(ValueError):
        receipts.validate(q, q["entry"], "rev", terms)
    with pytest.raises(ValueError):
        receipts.read_record(row, "rev")
    from contextlib import closing
    from oeis_learn.state import Archive
    with closing(Archive(tmp_path / "state", "rev")) as archive:
        with pytest.raises(ValueError):
            archive.accept(dict(entry=q["entry"], revision="rev", qualification=q, structure="structure",
                                assignment=[], prompt=terms, executable={}))
        assert not archive.entry_ids and not archive.training_rows


def test_two_perfect_visible_parents_survive_resume(catalog, tmp_path):
    from oeis_learn.run import Run

    outcomes = []
    for failure in (22, 38):
        root = catalog({"A000001": [(i, -i if i == failure else i) for i in range(50)]}, name=f"c{failure}")
        state = tmp_path / f"s{failure}"
        structures = ["(program (return $index))", "(program (return (add $index (int 0))))"]
        with Run(root, state, "cpu", seed=9) as run:
            prompt, = run.page()
            for source in structures:
                run.submit(prompt, source)
                run.drain(learn=False)
        with Run(root, state, "cpu") as run:
            assert [p["structure"] for p in parent_choices(run.parents[prompt["entry"]])] == structures
            edits = [run.edit_proposals([prompt], [0])[0] for _ in range(32)]
            outcomes.append(edits)
            assert len({e[2]["parent"]["structure_binding_sha256"] for e in edits}) == 2
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("prefix", [24, 80])
def test_sparse_projection_survives_loss_after_dispatch(catalog, prefix):
    from oeis_learn.workers import native_stage

    pairs = [(i, i) for i in [*range(prefix), *range(120, 151)]]
    root = catalog({"A000001": pairs})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    original, = (root / "git-bfiles").iterdir()
    original.rename(root / "saved")
    source = "(program (return $index))"
    job = dict(prompt=prompt, fit=dict(structure=source, assignment=[]), executable=json.loads(compile_program(source)))
    for matched, stop in [(prefix, "source_unavailable"), (len(pairs), "source_end")]:
        fresh_reader = _native.CatalogReader(str(root))
        (d, _), = native_stage(fresh_reader, "admit", [job])
        q = d["qualification"]
        assert (q["matched"], q["executed"], q["held_out"], q["stop_reason"]) == (matched, matched, matched-20, stop)
        if stop == "source_unavailable":
            (root / "saved").rename(original)


@pytest.mark.parametrize(("fault", "reason"), [
    ("absent", "source_unavailable"),
    ("read_error", "source_unavailable"),
    ("digest_mismatch", "source_conflict"),
    ("missing_index", "source_conflict"),
])
def test_original_failure_preserves_reason_and_coverage(catalog, tmp_path, fault, reason):
    import sqlite3
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(130)]})
    original, = (root / "git-bfiles").iterdir()
    if fault == "absent":
        original.unlink()
    elif fault == "read_error":
        # The path resolves and opens on Linux, but reading it returns EISDIR.
        original.unlink()
        original.mkdir()
    elif fault == "digest_mismatch":
        with original.open("ab") as stream:
            stream.write(b"# changed bytes\n")
    else:
        # Replace a projected row with a later row in a correctly hashed object.
        raw = "".join(f"{i} {i}\n" for i in range(131) if i != 119).encode()
        original.write_bytes(raw)
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.execute("UPDATE processed SET result=json_set(result,'$.bfile.oid',?)",
                       (hashlib.sha256(raw).hexdigest(),))
    state = tmp_path / "state"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
        assert entry not in run.archive.entry_ids
    row, = saved_status(state, entry)["qualifications"]
    q = row["qualification"]
    assert (q["stop_reason"], q["matched"], q["executed"]) == (reason, 120, 120)
    assert q["checked_indices"] == list(map(str, range(120)))
    if fault == "missing_index":
        assert "missing projected indices" in q["detail"]


@pytest.mark.parametrize("source", ["main", "bfile"])
def test_full_keyword_requires_bfile_for_eligibility(catalog, tmp_path, source):
    import sqlite3
    import subprocess
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(40)]}, source=source)
    blob = "%S A000001 " + ",".join(map(str, range(40))) + "\n%O A000001 0,1\n%K A000001 full\n"
    repo = root / "oeisdata.git"
    subprocess.run(["git", "init", "--bare", "-q", repo], check=True)
    oid = subprocess.check_output(["git", "--git-dir", repo, "hash-object", "-w", "--stdin"],
                                  text=True, input=blob).strip()
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET entry_oid=?,metadata=json_set(metadata,'$.keywords',json_array('full'))", (oid,))
        db.execute("UPDATE processed SET result=json_set(result,'$.entry_oid',?)", (oid,))
    from oeis_learn.state import saved_status
    reader = _native.CatalogReader(str(root))
    with pytest.raises(ValueError, match="unknown qualification policy"):
        reader.qualify("A000001", reader.revision, compile_program("(program (return $index))"),
                       _native.guest_bytes(), policy="oeis-indexed-prefix/v1")
    state = tmp_path / "state"
    with Run(root, state, "cpu", archive_transfer=True) as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return $index))")
        run.drain()
        assert bool(run.archive.entry_ids) == (source == "bfile")
        assert bool(run.archive.training_rows) == (source == "bfile")
        assert run.progress()["full_matches"] == 1
        assert run.progress()["possible_extensions"] == 0
    audit, = saved_status(state, "A000001")["qualifications"]
    assert audit["qualification"]["stop_reason"] == ("source_end" if source == "bfile" else "source_limited")


def test_long_references_through_live_worker_save_and_replay(catalog, tmp_path):
    import re
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    cases = {"A055642": (10001, lambda n: len(str(n))), "A004925": (10001, beatty_term),
             "A000001": (10002, lambda n: n)}
    root = catalog({entry: [(n, term(n)) for n in range(count)] for entry, (count, term) in cases.items()})
    state = tmp_path / "state"
    bindings = {}
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, archive_transfer=True) as run:
        for prompt in run.page():
            entry = prompt["entry"]
            reference = "(program (return $index))" if entry == "A000001" else reference_program(entry)
            slots = []
            def parameter(match):
                value = match[1]
                if value in ("0", "1"):
                    return match[0]
                if value not in slots:
                    slots.append(value)
                return f"(param.get p{slots.index(value)})"
            structure = re.sub(r"\(int (\d+)\)", parameter, reference)
            ground = _native.validate_assignment(structure, slots)
            run.submit(prompt, structure, source="independent")
            job = take_job(run.workers, "fast")
            job["fit"] = dict(structure=structure, assignment=slots, ground=ground, outcome="fitted")
            run.workers.submit("visible", job)
            bindings[entry] = (structure, slots)
        run.drain(learn=False)
        assert run.progress()["full_matches"] == 3
        assert run.progress()["possible_extensions"] == 0
    assert saved_status(state)["full_matches"] == 3
    with Run(root, state, "cpu", archive_transfer=True) as run:
        assert set(run.archive.entry_ids) == set(cases)
        assert run.progress()["full_matches"] == 3 and run.progress()["possible_extensions"] == 0
        for entry, (structure, slots) in bindings.items():
            normalized = json.loads(_native.normalize(structure, list(_native.REWRITE_RULES), slots))
            assert json.loads(run.archive.representatives[entry, normalized["structure"]][-2]) == normalized["assignment"]
            assert len(run.archive.training_rows[entry]) == 1
            assert run.archive.donor_parent(entry, normalized["structure"])["reference"]["entry"] == entry
            verdict, = replay(root, state, entry)
            assert verdict["eligible"] and verdict["executed"] == verdict["matched"] == 10001
            assert verdict["band"] == "1000-10001" and verdict["source_end"] == (entry != "A000001")
            assert verdict["stop_reason"] == ("cap" if entry == "A000001" else "source_end")


@pytest.mark.parametrize("stage,interrupt", [("admit", "timeout"), ("cross_admit", "kill")])
def test_interrupted_live_check_records_progress_and_retries(catalog, tmp_path, monkeypatch, stage, interrupt):
    import os
    import time
    from oeis_learn import workers
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(131)], "A000002": [(i, i) for i in range(40)]})
    path = next(p for p in (root / "git-bfiles").iterdir() if p.read_bytes().count(b"\n") == 131)
    state = tmp_path / "state"
    with Run(root, state, "cpu", check_workers=1, solver_workers=1) as run:
        prompt, healthy = run.page()
        source = "(program (return $index))"
        # Warm the checker before starting the short test deadline.
        run.submit(healthy, source)
        run.drain(learn=False)
        run.submit(prompt, source)
        job = take_job(run.workers, "fast")
        job.update(fit=dict(structure=source, assignment=[], ground=source, outcome="fitted"),
                   executable=json.loads(compile_program(source)))
        path.rename(tmp_path / "original")
        os.mkfifo(path)
        monkeypatch.setattr(workers, "AUDIT_WALL_SECONDS", 3 if interrupt == "timeout" else 30)
        run.workers.submit(stage, job)
        slot = next(s for s in run.workers.slots if s.lane == "check")
        until = time.monotonic() + 10
        while len(slot.matched_indices) < 120 and time.monotonic() < until:
            run.poll_results(0.05)
        assert slot.matched_indices == list(map(str, range(120)))
        if interrupt == "kill":
            slot.process.kill()
        run.drain(learn=False)
        path.unlink()
        (tmp_path / "original").rename(path)
        assert entry not in run.archive.entry_ids
        run.submit(prompt, source)
        run.drain(learn=False)
        assert entry in run.archive.entry_ids
    audits = saved_status(state, entry)["qualifications"]
    assert [a["qualification"]["stop_reason"] for a in audits] == ["worker_interrupted", "source_end"]
    first = audits[0]
    assert first["qualification"]["matched"] == first["qualification"]["executed"] == 120
    assert first["attempt"] == {"cursor": job["cursor"], "stage": stage}
    assert first["audit_context"] == audits[1]["audit_context"]
    assert all(r["outcome"] == "pass" for r in replay(root, state, entry))


def test_long_unpublished_receipts_have_bounded_resident_staging(catalog, tmp_path):
    import tracemalloc
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    from oeis_learn.workers import native_stage

    root = catalog({"A000001": [(i, i) for i in range(10001)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu") as run:
        source = "(program (return $index))"
        job = dict(prompt=run.page()[0], fit=dict(structure=source, assignment=[]),
                   executable=json.loads(compile_program(source)))
        (d, _), = native_stage(run.reader, "admit", [job])
        tracemalloc.start()
        try:
            for i in range(32):
                run.archive.record_audit(dict(d, attempt={"cursor": i}))
                if i == 3:
                    initial = tracemalloc.get_traced_memory()[0]
            growth = tracemalloc.get_traced_memory()[0] - initial
        finally:
            tracemalloc.stop()
        count, size = run.archive.staging.execute("SELECT count(*),sum(length(payload)) FROM audits").fetchone()
        assert count == 32 and size > 2_000_000
        assert growth < 512_000, (growth, size)
        print(f"4 to 32 audits: retained Python growth {growth} bytes; staged payloads {size} bytes")
    assert len(saved_status(state, "A000001")["qualifications"]) == 32


def test_audit_deadline_includes_a_blocked_dispatch(monkeypatch):
    import os
    import signal
    import time
    from contextlib import closing
    from oeis_learn import workers

    monkeypatch.setattr(workers, "AUDIT_WALL_SECONDS", 0.1)
    with closing(workers.Workers(None, check_workers=1)) as pool:
        child = pool.slots[-1].process
        os.kill(child.pid, signal.SIGSTOP)
        os.waitpid(child.pid, os.WUNTRACED)
        pool.submit("admit", dict(cursor=1, payload=b"x" * (2 << 20)))
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if result := pool.poll(0.05):
                break
        assert result[0][3]["cause"] == "audit_wall_timeout"
        assert not child.is_alive() and not pool.pending()


def test_checked_indices_reuse_exact_vectors_only_within_one_operation(monkeypatch):
    from unittest.mock import Mock
    from oeis_learn import qualification

    walk = Mock(wraps=qualification.increasing_indices)
    monkeypatch.setattr(qualification, "increasing_indices", walk)
    check = qualification.index_validator()
    vector = ["-100", "-20", "0", "9" * 5000]
    assert check(vector) and check(vector.copy()) and walk.call_count == 1
    assert qualification.index_validator()(vector) and walk.call_count == 2
    vector[-1] = "0"
    assert not check(vector)
    for invalid in ("01", "-0", True, None, 0, [], {}):
        with pytest.raises(ValueError, match="integer"):
            check(["-1", invalid])
    for n in range(16):
        assert check([str(n)])
    calls = walk.call_count
    assert not check(vector)
    assert walk.call_count == calls + 1
