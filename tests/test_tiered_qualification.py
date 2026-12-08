"""Public API checks against the exact two pinned regression b-files."""
import hashlib
import json
from math import isqrt

import pytest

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
            job = run.workers.queues["fast"].pop()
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
    assert result == ([] if runs is None else [
        dict(operator="le", index_on_left=True, threshold="9", visible_runs=runs),
    ])


def test_retry_keeps_source_failure_and_can_qualify(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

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


def test_equivalent_bindings_keep_one_deterministic_representative(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    from oeis_learn.workers import native_stage

    structure = "(program (return (select (eq (int 0) (int 1)) (param.get p0) $index)))"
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
        assert run.archive.has_binding("A000001", structure, ["2"])
        assert len(run.archive.training_rows["A000001"]) == 1
    status = saved_status(destination, "A000001")
    assert len(status["qualifications"]) == 2
    assert [a["assignment"] for a in status["qualifications"] if a["representative"]] == [["2"]]
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        assert run.archive.has_binding("A000001", structure, ["2"])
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
        assert db.execute("DELETE FROM qualification_audits WHERE representative=0").rowcount == 1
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
            winner_and_edit.append((run.parents["A000001"].winner, run.edit_proposals([prompt], [0])))
            assert not run.archive.entry_ids
        audit, = saved_status(destination, "A000001")["qualifications"]
        assert audit["qualification"]["first_failure"]["index"] == str(failure)
    assert winner_and_edit[0] == winner_and_edit[1]


def test_original_must_confirm_the_visible_projection(catalog):
    import sqlite3

    from conftest import projection_digest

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
