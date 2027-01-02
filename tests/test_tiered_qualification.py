"""Public API checks against the exact two pinned regression b-files."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from math import isqrt

import pytest

from fixtures.admission import fitted, indexed, proposal
from fixtures.drivers import drain_checks, drain_run, next_page
from fixtures.parents import parent_choices
from fixtures.queues import take_job
from oeis_learn import _native, qualification
from oeis_learn.tested import TestedStore as Store

ENTRY = "A000001"
IDENTITY = "(program (return $index))"


def beatty_term(n):
    return (123 * n + isqrt(5 * (55 * n) ** 2)) // 2


def binding(source):
    """Represent the fixture's constants in ordinary writer parameter slots."""
    slots = []

    def parameter(match):
        value = match[1]
        if value in ("0", "1"):
            return match[0]
        if value not in slots:
            slots.append(value)
        return f"(param.get p{slots.index(value)})"

    return re.sub(r"\(int (\d+)\)", parameter, source), slots


def submit_fit(run, prompt, structure, assignment):
    """Supply a fixed, reproducible fit at the ordinary completion boundary."""
    run.submit(prompt, structure, source="independent")
    job = take_job(run.workers, "fast")
    fit = dict(structure=structure, assignment=assignment, outcome="fitted",
               ground=_native.validate_assignment(structure, assignment))
    run.accept_results([("fast", job, fit, None)])


def check(index, revision, root, entry=ENTRY, source=IDENTITY):
    structure, slots = binding(source)
    work = index.start(structure, slots, _native.frozen_package(structure, slots), [entry])
    assert entry in json.loads(work.advance(20))["survivors"]
    records = work.check(str(root), revision, [entry])
    return json.loads(records.advance(20_000))["checks"][entry]


def reference_program(entry):
    if entry == "A055642":
        digits = "(int 1)"
        for length in range(2, 6):
            digits = f"(select (le (int {10 ** (length - 1)}) $index) (int {length}) {digits})"
        return f"(program (return {digits}))"

    # For 1 <= n <= 10,000, the successive changes of the correction fall
    # at multiples of 123: floor(k * phi**10) = 123*k - 1 for k <= 82.
    # Determine floor(n/123) by long division in the guest's integer language.
    body = ["(local $b0 bigint)", "(local $b1 bigint)", "(set $b0 $index)"]
    for bit in reversed(range(7)):
        step = 123 * (1 << bit)
        body.append(f"(if (le (int {step}) (get $b0)) "
                    f"(then (set $b0 (sub (get $b0) (int {step}))) "
                    f"(set $b1 (add (get $b1) (int {1 << bit})))) (else ))")
    body.append("(return (select (eq $index (int 0)) (int 0) "
                "(sub (sub (mul (int 123) $index) (int 1)) (get $b1))))")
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
    catalog, tmp_path, entry, term, oid, shortcut, failing_index, expected, actual,
):
    root = catalog({entry: [(n, term(n)) for n in range(10_001)]})
    assert hashlib.sha256((root / "git-bfiles" / oid).read_bytes()).hexdigest() == oid
    index, snapshot = indexed(root, tmp_path / "visible")
    verdict = check(index, snapshot["revision"], root, entry, shortcut)
    assert qualification.current_band(verdict["matched"]) == "100-999"
    assert verdict["stop_reason"] == "mismatch"
    assert verdict["eligible"] is False
    assert verdict["matched"] == failing_index
    assert verdict["executed"] == failing_index + 1
    assert verdict["first_failure"]["ordinal"] == failing_index
    failure = verdict["first_failure"]
    assert (failure["index"], failure["expected"], failure["actual"]) == (
        str(failing_index), str(expected), str(actual),
    )
    complete = check(index, snapshot["revision"], root, entry, reference_program(entry))
    assert complete["matched"] == complete["executed"] == 10_001
    assert qualification.current_band(complete["matched"]) == "10000-99999"
    assert complete["eligible"] and complete["source_end"] and complete["stop_reason"] == "source_end"


@pytest.mark.parametrize(
    "source,expected_stop,eligible",
    [("bfile", "source_end", True), ("main", "source_limited", False), ("missing", "source_unavailable", False)],
)
def test_qualification_distinguishes_sources(catalog, tmp_path, source, expected_stop, eligible):
    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(-5, 25)]}, source=source)
    index, snapshot = indexed(root, tmp_path / "visible")
    result = check(index, snapshot["revision"], root)
    assert result["stop_reason"] == expected_stop
    assert result["eligible"] is eligible
    if source != "missing":
        assert result["matched"] == result["executed"] == 30
        assert qualification.current_band(result["matched"]) == "20-99"
        assert result["held_out"] == 15


def test_short_listings_and_signed_successors_survive_save_and_replay(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    root = catalog({ENTRY: [(n, n) for n in range(19)], "A000002": [(n, n) for n in range(-234, 0)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        run.submit(next_page(run)[0], IDENTITY)
        drain_run(run, learn=False)
        assert run.archive.entry_ids == ["A000002"]
        assert run.progress()["possible_extensions"] == 2
        for entry, expected in [(ENTRY, "19"), ("A000002", "0")]:
            verdict, = run.archive.db.execute("SELECT id FROM recipient_verdicts WHERE entry=?", (entry,)).fetchone()
            assert qualification.read_extension(run.archive.db, verdict) == {"index": expected, "value": expected}

    summary = saved_status(state)
    assert summary["sequences_solved"] == summary["qualified_entries_by_band"]["100-999"] == 1
    assert summary["possible_extensions"] == 2
    for entry, count in [(ENTRY, 19), ("A000002", 234)]:
        record, = saved_status(state, entry)["qualifications"]
        result = record["qualification"]
        assert result["matched"] == result["executed"] == count
        assert result["held_out"] == count - min(20, count // 2)
        assert result["eligible"] == (count == 234)
        assert result["source_end"] and "extension_observation" not in result
        replayed, = replay(root, state, entry)
        assert replayed["outcome"] == "pass" and replayed["recorded"] == result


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
        for prompt in next_page(run):
            _, structure, assignment, _ = candidates[prompt["entry"]]
            submit_fit(run, prompt, structure, assignment)
        drain_run(run)
        assert not run.archive.entry_ids and run.writer.version == 0
    for entry, (_, _, _, count) in candidates.items():
        status = saved_status(state, entry)
        assert status["first_solution"] is None
        record, = status["qualifications"]
        verdict = record["qualification"]
        assert not record["representative"] and not verdict["eligible"]
        assert (verdict["matched"], verdict["executed"], verdict["stop_reason"]) == (count, count + 1, "mismatch")
        repeat, = replay(root, state, entry)
        assert repeat["outcome"] == "pass" and repeat["recorded"] == verdict


def test_retry_missing_source_after_saved_suspension(catalog, tmp_path):
    from fixtures.drivers import FittedReplay

    pairs = [(n, n) for n in range(131)]
    root = catalog({ENTRY: pairs}, source="missing")
    destination = tmp_path / "state"
    with FittedReplay(root, destination) as session:
        session.enqueue([proposal()])
        drain_checks(session)
        assert not session.publisher.training().entry_ids
        assert session.stats()["missing_source"] > 0 and session.ledger.pending()
        assert not session.db.execute("SELECT 1 FROM recipient_verdicts").fetchone()
        session.save({})
    raw = "".join(f"{n} {v}\n" for n, v in pairs).encode()
    original = root / "git-bfiles" / hashlib.sha256(raw).hexdigest()
    original.parent.mkdir(exist_ok=True)
    original.write_bytes(raw)
    with FittedReplay(root, destination, restore=True) as session:
        session.retry()
        drain_checks(session)
        assert session.publisher.training().entry_ids == [ENTRY]
        assert not session.ledger.pending()
        verdict, = session.db.execute("SELECT id FROM recipient_verdicts").fetchone()
        result = session.publisher.verdict(verdict)["check"]
        assert result["stop_reason"] == "source_end" and result["matched"] == len(pairs)


def test_equivalent_bindings_keep_one_deterministic_representative(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    structure = "(program (return (select (lt $index (int 0)) (param.get p0) $index)))"
    root = catalog({"A000001": [(n, n) for n in range(24)]})
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        prompt = next_page(run)[0]
        for n in ("9", "2", "2"):
            submit_fit(run, prompt, structure, [n])
            drain_run(run, learn=False)
            if n == "9":
                run.save()
        verdict = run.archive.view.support[ENTRY, structure]
        assert run.archive.publisher.verdict(verdict)["binding"]["assignment"] == ["2"]
        assert len(run.archive.examples["A000001"]) == 1
    status = saved_status(destination, "A000001")
    assert len(status["qualifications"]) == 2
    assert [a["assignment"] for a in status["qualifications"] if a["representative"]] == [["2"]]
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        verdict = run.archive.view.support[ENTRY, structure]
        assert run.archive.publisher.verdict(verdict)["binding"]["assignment"] == ["2"]
        assert len(run.archive.examples["A000001"]) == 1


def test_hidden_failure_position_does_not_change_correction(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    winner_and_edit = []
    for failure in (22, 23):
        root = catalog({"A000001": [(n, -failure if n == failure else n) for n in range(40)]},
                       name=f"corpus-{failure}")
        destination = tmp_path / f"state-{failure}"
        with Run(root, destination, "cpu", solver_workers=1, check_workers=1, seed=8) as run:
            prompt, = next_page(run)
            run.submit(prompt, "(program (return $index))")
            drain_run(run, learn=False)
            winner_and_edit.append((parent_choices(run.parents["A000001"])[0], run.edit_proposals([prompt], [0])))
            assert not run.archive.entry_ids
        audit, = saved_status(destination, "A000001")["qualifications"]
        assert audit["qualification"]["first_failure"]["index"] == str(failure)
    assert winner_and_edit[0] == winner_and_edit[1]


def test_original_must_confirm_the_visible_projection(catalog, tmp_path):
    from fixtures.catalog import projection_digest

    root = catalog({"A000001": [(n, n) for n in range(131)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        record = json.loads(db.execute("SELECT result FROM processed").fetchone()[0])
        record["indices"].pop(4)
        record["values"].pop(4)
        record["projections"]["terms"]["sha256"] = projection_digest(zip(record["indices"], record["values"]))
        db.execute("UPDATE processed SET result=?", (json.dumps(record),))
    index, snapshot = indexed(root, tmp_path / "visible")
    result = check(index, snapshot["revision"], root)
    assert result["stop_reason"] == "source_conflict" and not result["eligible"]
    assert result["first_unresolved"] == result["matched"] == 0


@pytest.mark.parametrize("damage", ["wrong_at_eof", "unknown_stop", "wrong_error",
                                    "extension_on_published_index", "non_integer_prediction"])
def test_inconsistent_receipt_cannot_be_published(catalog, tmp_path, damage):
    from oeis_learn import publication

    root = catalog({ENTRY: [(n, n) for n in range(20)]})
    index, snapshot = indexed(root, tmp_path / "visible")
    group = fitted(index, snapshot, proposal())
    assert group.advance(20)["complete"]
    with closing(Store(tmp_path / "cache")) as store:
        result = qualification.OriginalVerifier(root, snapshot, store).start(group).advance(40)["checks"]
        qualification.observe_extensions(store, group, result)
    record = result[ENTRY]
    if damage in {"wrong_at_eof", "wrong_error"}:
        record.update(executed=21, first_failure=dict(ordinal=20, index="20", expected="20", actual="-1", error=None))
        if damage == "wrong_error":
            record.update(stop_reason="fuel_exhausted", source_end=False, eligible=False)
    elif damage == "extension_on_published_index":
        record["extension_observation"]["prediction"]["index"] = "19"
    elif damage == "non_integer_prediction":
        record["extension_observation"]["prediction"]["value"] = "1.5"
    else:
        record.update(stop_reason="unknown", source_end=False, eligible=False)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, group.snapshot)
        with pytest.raises(ValueError):
            publisher.publish(publication.prepare(group, result))
        assert not publisher.training().examples


def test_two_perfect_visible_parents_survive_resume(catalog, tmp_path):
    from oeis_learn.run import Run

    outcomes = []
    for failure in (22, 38):
        root = catalog({"A000001": [(i, -i if i == failure else i) for i in range(50)]}, name=f"c{failure}")
        state = tmp_path / f"s{failure}"
        structures = [IDENTITY, "(program (return (select (lt $index (int 0)) (int 1) $index)))"]
        with Run(root, state, "cpu", seed=9) as run:
            prompt, = next_page(run)
            for source in structures:
                run.submit(prompt, source)
                drain_run(run, learn=False)
        with Run(root, state, "cpu") as run:
            assert [p["structure"] for p in parent_choices(run.parents[prompt["entry"]])] == structures
            edits = [run.edit_proposals([prompt], [0])[0] for _ in range(32)]
            outcomes.append(edits)
            assert len({e[2]["parent"]["structure_binding_sha256"] for e in edits}) == 2
    assert outcomes[0] == outcomes[1]


@pytest.mark.parametrize("prefix", [24, 80])
def test_sparse_projection_survives_loss_after_dispatch(catalog, tmp_path, prefix):
    pairs = [(i, i) for i in [*range(prefix), *range(120, 151)]]
    root = catalog({"A000001": pairs})
    index, snapshot = indexed(root, tmp_path / "visible")
    original, = (root / "git-bfiles").iterdir()
    original.rename(root / "saved")
    missing = check(index, snapshot["revision"], root)
    assert missing["stop_reason"] == "source_unavailable" and not missing["eligible"]
    assert missing["matched"] == missing["first_unresolved"] == 0
    (root / "saved").rename(original)
    repaired = check(index, snapshot["revision"], root)
    assert repaired["stop_reason"] == "source_end"
    assert repaired["matched"] == repaired["executed"] == len(pairs)
    assert repaired["held_out"] == len(pairs) - 20


@pytest.mark.parametrize(("fault", "reason"), [
    ("absent", "source_unavailable"),
    ("read_error", "source_unavailable"),
    ("digest_mismatch", "source_conflict"),
    ("missing_index", "source_conflict"),
])
def test_original_failure_preserves_reason_and_coverage(catalog, tmp_path, fault, reason):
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
    index, snapshot = indexed(root, tmp_path / "visible")
    result = check(index, snapshot["revision"], root)
    assert result["stop_reason"] == reason and not result["eligible"]
    assert result["matched"] == result["first_unresolved"] == 0


@pytest.mark.parametrize("source", ["main", "bfile"])
def test_full_keyword_requires_bfile_for_eligibility(catalog, tmp_path, source):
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
    state = tmp_path / "state"
    with Run(root, state, "cpu", archive_transfer=True) as run:
        prompt, = next_page(run)
        run.submit(prompt, "(program (return $index))")
        drain_run(run)
        assert bool(run.archive.entry_ids) == (source == "bfile")
        assert bool(run.archive.examples) == (source == "bfile")
        assert run.progress()["possible_extensions"] == 0
    audit, = saved_status(state, "A000001")["qualifications"]
    assert audit["qualification"]["stop_reason"] == ("source_end" if source == "bfile" else "source_limited")


def test_long_references_through_live_worker_save_and_replay(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    cases = {"A055642": (10001, lambda n: len(str(n))), "A004925": (10001, beatty_term),
             "A000001": (10002, lambda n: n)}
    root = catalog({entry: [(n, term(n)) for n in range(count)] for entry, (count, term) in cases.items()})
    state = tmp_path / "state"
    bindings = {}
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, archive_transfer=True) as run:
        for prompt in next_page(run):
            entry = prompt["entry"]
            reference = "(program (return $index))" if entry == "A000001" else reference_program(entry)
            structure, slots = binding(reference)
            submit_fit(run, prompt, structure, slots)
            bindings[entry] = (structure, slots)
        drain_run(run, learn=False)
        assert set(run.archive.entry_ids) == set(cases)
    assert saved_status(state)["qualified_entries_by_band"]["10000-99999"] == 3
    with Run(root, state, "cpu", archive_transfer=True) as run:
        assert set(run.archive.entry_ids) == set(cases)
        for entry, (structure, slots) in bindings.items():
            normalized = json.loads(_native.normalize(structure, list(_native.DISCOVERY_REWRITE_RULES), slots))
            verdict = run.archive.view.support[entry, normalized["structure"]]
            record = run.archive.publisher.verdict(verdict)
            assert record["binding"]["assignment"] == normalized["assignment"]
            assert len(run.archive.examples[entry]) == 1
            assert run.archive.donor_parent(entry, normalized["structure"])["reference"]["entry"] == entry
            replayed, = replay(root, state, entry)
            assert replayed["outcome"] == "pass"
            result = replayed["recorded"]
            assert result["eligible"] and result["executed"] == result["matched"] == cases[entry][0]
            assert result["source_end"] and result["stop_reason"] == "source_end"
            assert "checked_indices" not in result
            assert len(json.dumps(result)) < 8192


def test_evaluation_deadline_includes_blocked_dispatch(monkeypatch):
    import os
    import signal
    import time
    from oeis_learn import workers

    monkeypatch.setattr(workers, "TRANSPORT_SECONDS", 0.1)
    with closing(workers.Workers(None, check_workers=1)) as pool:
        child = pool.slots[-1].process
        os.kill(child.pid, signal.SIGSTOP)
        os.waitpid(child.pid, os.WUNTRACED)
        pool.submit("evaluation", dict(cursor=1, payload=b"x" * (2 << 20)))
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if result := pool.poll(0.05):
                break
        assert result[0][3]["cause"] == "transport_timeout"
        assert not child.is_alive() and not pool.pending()


def deep_case(iterations, invalid=False):
    suffix = ("(to_bigint (to_control (select (get $q0) (sub (int 0) (int 1)) (int 0))))"
              if invalid else "(select (get $q0) (int 1) (int 0))")
    return (f"(program (local $c0 control) (local $q0 bool) "
            f"(if (eq $index (int 20000)) (then (loop $c0 (to_control (int {iterations})) "
            f"(set $q0 (select (get $q0) (false) (true))))) (else )) "
            f"(return (add (add (mul $index (int 4)) (int 2)) {suffix})))")


@pytest.mark.parametrize("iterations,invalid,reason", [
    (100_000_000, False, "source_end"),
    (100_000_001, False, "mismatch"),
    (100_000_001, True, "invalid_operation"),
    (250_000_000, False, "fuel_exhausted"),
])
def test_automatic_deep_grant_and_short_signed_sibling(catalog, tmp_path, iterations, invalid, reason):
    deep, sibling = "A016825", "A000001"
    root = catalog({deep: [(i, 4*i+2) for i in range(20_001)],
                    sibling: [(i, 4*i+2) for i in [*range(-90, -10, 2), 20_000]]})
    index, snapshot = indexed(root, tmp_path / "index")
    program, slots = binding(deep_case(iterations, invalid))

    def visible():
        work = index.start(program, slots, _native.frozen_package(program, slots), [deep, sibling])
        assert sorted(json.loads(work.advance(100))["survivors"]) == [sibling, deep]
        return work

    options = dict(escalating=True, release_completed=True, grant_policy="prefix-fuel/v2",
                   priority={deep: (4, False, 7), sibling: (0, False, 7)})
    args = str(root), snapshot["revision"], [deep, sibling]
    work = visible()
    checks = work.check(*args, **options)
    # Stop just before the shared final input. Reopen without execution scratch.
    assert json.loads(checks.advance(20_040))["pending"] == {deep: 20_000, sibling: 40}
    saved = checks.checkpoint()
    del checks, work
    work = visible()
    resumed = work.check(*args, **options, checkpoint=saved)
    result = json.loads(resumed.advance(4))
    assert result["new_calls"] == 2
    assert result["checks"][sibling]["first_unresolved"] == 40
    assert result["checks"][sibling]["stop_reason"] == "fuel_exhausted"
    assert result["grants"][sibling][-1]["grants"][-1]["limit"] == 64_000_000
    check = result["checks"][deep]
    assert check["stop_reason"] == reason and check["executed"] == 20_001
    assert check["matched"] == 20_000 + int(reason == "source_end")
    assert check["eligible"] is (reason == "source_end")
    assert bool(check["weight"]) is check["eligible"]
    assert result["grants"][deep][-1]["grants"][-1]["limit"] == 2_048_000_000
    if reason in ("mismatch", "invalid_operation"):
        assert (check["first_failure"]["ordinal"], check["first_failure"]["index"]) == (20_000, "20000")
        assert check["first_failure"]["actual"] == (None if invalid else "80003")
    else:
        assert check["first_failure"] is None
    if reason == "fuel_exhausted":
        parked = result["suspended"][deep]
        del resumed, work
        retry = visible().check(*args[:2], [deep], checkpoint=parked, **options)
        assert json.loads(retry.advance(10))["new_calls"] == 0


def test_soft_turn_and_hard_watchdog_are_independent():
    assert qualification.turn_limit(64, 1, 64, 256, 500_000_000) == 128
    assert qualification.turn_limit(10, 1_000_000_000, 64, 256, 500_000_000) == 5
    assert qualification.turn_limit(1, 1_000_000_000, 1, 256, 500_000_000) == 1
    transport = 300_000_000_000
    for allowance, extra in ((1, 8), (2, 16), (4, 64), (8, 256)):
        assert _native.evaluation_watchdog_ns(transport, allowance) == transport + extra * 1_000_000_000
    for invalid in (0, 3, 16):
        assert _native.evaluation_watchdog_ns(transport, invalid) is None
    assert _native.evaluation_watchdog_ns(2**64 - 1, 1) is None
