"""Exercise both rewrite policies with a real resource regression."""

import io
import json
import sqlite3
import subprocess
import zipfile
from contextlib import closing

import pytest
from fixtures.learner import command

from oeis_learn import _native
from oeis_learn.rewrite import review
from oeis_learn.rewrite_failures import export_failures, replay_failures
from oeis_learn.rewrite_metrics import RewriteMetrics
from oeis_learn.run import Run
from oeis_learn.state import saved_status

# A015936, G52 audit 6ab8d8 with the historical v4 policy.
HISTORICAL = (
    "(program (local $b0 bigint) (local $c0 control) (set $b0 (to_bigint (select "
    "(le (to_bigint (to_control (get $b0))) (int 1)) (control 1) (to_control (select "
    "(le (int 1) (select (false) (select (eq (int 1) (int 1)) $index (to_bigint (control 0))) "
    "(select (true) (add $index $index) (int 1)))) (int 0) (int 1)))))) "
    "(loop $c0 (to_control $index) (set $b0 (add (mul (sub $index (int 1)) (sub (int 0) "
    "(get $b0))) (to_bigint (control 1))))) (return (int 1)))"
)


# A361374, G52 audit a2d6beb79. The proposal alone runs out of fuel at 1979 under v5.
PROGRAM = (
    "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (local $c1 control) "
    "(set $b0 (int 0)) (loop $c0 (to_control $index) (set $b0 (add (mul (to_bigint "
    "(increment (get $c0))) (get $b0)) (to_bigint (get $c0))))) (return $index))"
)


def test_historical_fuel_failure_remains_reproducible(catalog):
    root = catalog({"A015936": [(i, 1) for i in range(24)] + [(1226, 1)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A015936"))
    package = json.loads(_native.frozen_package(HISTORICAL, []))
    package["rules"]["fuel"] = 10_000_000
    result = review(reader, prompt, HISTORICAL, [], package, _native.guest_bytes(),
                    rules=list(_native.DEFAULT_REWRITE_RULES), compare=True)
    assert result["structure"] == HISTORICAL and result["rewrite"]["disposition"] == "rejected"
    assert result["rewrite"]["comparison"]["first_difference"][1]["index"] == "1226"


def test_breakdown_and_denominators():
    counts = RewriteMetrics()

    def record(disposition, left, right, mode="fresh"):
        pair = [{"outcome": left}, {"outcome": right}] if left else None
        counts.observe(dict(disposition=disposition, trace=["branch", "compare", "branch"],
                            comparison=dict(first_difference=pair), coverage=dict(mode=mode)))

    record("agreement", None, None)
    record("improvement", None, None)
    record("rejected", "value", "value", "reused")
    record("rejected", "value", "invalid_operation")
    record("inconclusive", "fuel_exhausted", "memory_exhausted")
    record("inconclusive", "worker_failure", "value")
    counts.observe(dict(disposition="inconclusive", retry=True, detail="comparison worker interrupted"))
    counts.observe(dict(disposition="identical", trace=[], declined=["cost"]))
    counts.observe(dict(disposition="unchecked"))
    stats = counts.snapshot(7)
    assert stats["attempts"] == 7 and stats["comparisons"] == 6
    assert stats["fresh"] == 5 and stats["reused"] == 1
    assert stats["rejected"] == 2 and stats["inconclusive"] == 3 and stats["retryable"] == 1
    assert stats["alerts"] == dict(numeric_disagreement=1, resource_exhaustion=1)
    assert stats["by_reason"] == dict(numeric_disagreement=1, dual_exhaustion=1, worker_failure=1,
                                     worker_interrupted=1, value_to_invalid_operation=1)
    assert stats["by_rule"]["unattributed"]["attempts"] == 1
    rule = stats["by_rule"]["branch"]
    assert rule == stats["by_rule"]["compare"]
    assert rule["comparisons"] == 6 and rule["rejected"] == 2 and rule["inconclusive"] == 2
    assert "worker_interrupted" not in rule["by_reason"]


def test_live_rejection_save_and_restart(catalog, tmp_path):
    root = catalog({"A361374": [(i, i) for i in range(24)] + [(1979, 1979)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", compare_rewrites=True)) as run:
        prompt, = run.page()
        # The default qualifies just the proposal. It cannot recover this original.
        package = json.loads(_native.frozen_package(PROGRAM, []))
        ordinary = review(run.reader, prompt, PROGRAM, [], package, _native.guest_bytes())
        assert ordinary["rewrite"]["disposition"] == "unchecked"
        assert ordinary["structure"] != PROGRAM
        assert ordinary["qualification"]["stop_reason"] == "fuel_exhausted"
        assert not ordinary["qualification"]["eligible"]
        run.submit(prompt, PROGRAM)
        run.drain()
        live = run.progress()["pending_rewrite_metrics"]
        assert live["generation"] == live["comparisons"] == live["rejected"] == 1
        assert live["alerts"] == dict(numeric_disagreement=0, resource_exhaustion=1)
        assert live["by_reason"] == {"value_to_fuel_exhausted": 1}
        assert live["by_rule"]["redundant-set"]["rejected"] == 1
        assert saved_status(state)["save_generation"] is None
        run.save()
        status = saved_status(state)
        assert status["rewrite_metrics"] == live
        assert "pending_rewrite_metrics" not in status
        assert saved_status(state, "A361374")["first_solution"]["structure"] == PROGRAM
        assert run.progress()["pending_rewrite_metrics"]["attempts"] == 0

        # Keep several MiB of the next save in flight, enough for SQLite to spill dirty
        # pages and block readers if the live writer holds an unbounded transaction.
        for i in range(300):
            run.archive.lineage.store(dict(disposition="rejected", detail=str(i) + "x" * 16_000))
        archive = tmp_path / "failures.zip"
        export = command("export-rewrite-failures", "--state", state, "--since-generation", 0,
                         "--output", archive)
        report = json.loads(export.stdout)
        assert report["through_generation"] == report["occurrences"] == report["cases"] == 1
        assert report["by_reason"] == live["by_reason"]
        with zipfile.ZipFile(archive) as z:
            case = json.loads(z.read("cases.jsonl"))
            assert case["rewrite"]["comparison"]["first_difference"][0]["index"] == "1979"
        replay = command("replay-rewrite-failures", "--input", archive)
        assert json.loads(replay.stdout) == dict(cases=1, occurrences=1, reproduced=1,
                                                diagnostic_only=0, mismatches=[])
    with Run(root, state, "cpu") as resumed:
        assert resumed.progress()["rewrite_metrics"] == live
        assert resumed.progress()["pending_rewrite_metrics"]["generation"] == 2
    assert saved_status(state)["rewrite_metrics"]["rejected"] == 0


@pytest.fixture
def failure_state(tmp_path, catalog, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(-3, 25)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (param.get p0))))"
    package = json.loads(_native.frozen_package(source, ["0"]))
    # Fault injection at normalization. Use the real comparator and fallback qualification.
    broken = json.loads(_native.normalize(source, ["add-zero"], ["0"]))
    broken["structure"] = "(program (return (int 0)))"
    with monkeypatch.context() as patch:
        patch.setattr(_native, "normalize", lambda *args: json.dumps(broken))
        bad = review(reader, prompt, source, ["0"], package, _native.guest_bytes(), rules=["add-zero"], compare=True)
    assert bad["rewrite"]["disposition"] == "rejected"
    state = tmp_path / "training"
    with closing(Run(root, state, "cpu")) as run:
        archive = run.archive
        first = archive.record_audit(bad)
        assert first == archive.record_audit(bad)
        run.save()
        assert archive.record_audit(bad) == first
        assert run.progress()["pending_rewrite_metrics"]["attempts"] == 0
        for cursor in (17, 18):
            archive.record_audit(dict(bad, attempt=dict(cursor=cursor)))
        interrupted = dict(bad["rewrite"], disposition="inconclusive", detail="comparison worker interrupted",
                           retry=True)
        interrupted.pop("comparison")
        archive.record_audit(dict(bad, rewrite=interrupted))
        run.save()
        metrics = saved_status(state)["rewrite_metrics"]
        assert metrics["comparisons"] == metrics["alerts"]["numeric_disagreement"] == 2
        assert metrics["inconclusive"] == metrics["retryable"] == 1
    return state


def test_export_window_dedup_and_unavailable_comparison(failure_state, monkeypatch):
    state = failure_state
    proc = subprocess.run(["oeis-learn", "export-rewrite-failures", "--state", state,
                           "--since-generation", "1", "--output", "-"], capture_output=True, check=True)
    stream = io.BytesIO(proc.stdout)
    with zipfile.ZipFile(stream) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert (manifest["since_generation"], manifest["through_generation"]) == (1, 2)
        assert manifest["occurrences"] == 3 and manifest["cases"] == 2
        generation = json.loads(archive.read("generations.jsonl"))
        assert generation["occurrences"] == dict(rejected=2, inconclusive=1)
        assert generation["rewrite_metrics"]["comparisons"] == 2
        assert manifest["by_reason"] == dict(numeric_disagreement=1, worker_interrupted=1)
        assert len([p for p in archive.namelist() if p.startswith("guests/")]) == 1
        events = list(map(json.loads, archive.read("occurrences.jsonl").splitlines()))
        assert {e["generation"] for e in events} == {2}
        assert len({e["audit_id"] for e in events}) == 3
        assert {e["attempt"]["cursor"] for e in events if e["attempt"]} == {17, 18}
    assert replay_failures(stream) == dict(cases=2, occurrences=3, diagnostic_only=1, reproduced=1, mismatches=[])
    assert export_failures(state, 2, io.BytesIO())["cases"] == 0
    with pytest.raises(ValueError, match="since-generation"):
        export_failures(state, 3, io.BytesIO())
    # A changed runtime must never be reported as a successful reproduction.
    monkeypatch.setattr(_native, "compare_frozen", lambda *a: json.dumps(dict(disposition="agreement")))
    report = replay_failures(stream)
    assert report["reproduced"] == 0 and report["mismatches"][0]["index"] == "-3"


def test_missing_history_or_guest_stops_export(failure_state, tmp_path):
    state = failure_state
    dest = tmp_path / "failure.zip"
    earlier = (state / "history").rename(tmp_path / "earlier")
    args = ("export-rewrite-failures", "--state", state, "--since-generation", 0, "--output", dest)
    failed = command(*args, ok=False)
    assert failed.returncode and "missing key" in failed.stderr and not dest.exists()
    earlier.rename(state / "history")
    report = json.loads(command(*args).stdout)
    assert report["cases"] == 2 and report["occurrences"] == 4
    before = dest.read_bytes()
    with sqlite3.connect(state / "archive.sqlite") as db:
        db.execute("UPDATE guests SET bytes=x'00'")
    failed = command(*args, ok=False)
    assert failed.returncode and "archived guest" in failed.stderr and dest.read_bytes() == before


def test_archived_dual_exhaustion_preserves_limits(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(25)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    package["rules"]["fuel"] = 1
    data = review(reader, prompt, source, [], package, _native.guest_bytes(), compare=True)
    rewrite = data["rewrite"]
    assert rewrite["comparison"].pop("stop_reason") == "dual_exhaustion"
    rewrite.pop("guest_sha256")
    rewrite["policy"] = "frozen-comparison/v1"
    state = tmp_path / "legacy"
    with Run(root, state, "cpu") as run:
        run.archive.record_audit(data)
    archive = io.BytesIO()
    assert export_failures(state, 0, archive)["by_reason"] == {"dual_exhaustion": 1}
    assert replay_failures(archive)["reproduced"] == 1


def test_corrupt_guest_and_missing_event_are_detected(failure_state):
    source = io.BytesIO()
    export_failures(failure_state, 0, source)
    broken = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(broken, "w") as modified:
        for name in original.namelist():
            modified.writestr(name, b"bad guest" if name.startswith("guests/") else original.read(name))
    with pytest.raises(ValueError, match="changed guest"):
        replay_failures(broken)
    with sqlite3.connect(failure_state / "archive.sqlite") as db:
        db.execute("DELETE FROM clean_events WHERE generation=1")
    with pytest.raises(ValueError, match="counts disagree"):
        export_failures(failure_state, 0, io.BytesIO())


def test_comparison_cursor_reuse_and_replay(catalog, tmp_path):
    from oeis_learn import attribution, matching, rewrite, rewrite_failures
    from oeis_learn.tested import TestedStore

    origin, other = "A000001", "A000002"
    root = catalog({origin: [(i, i) for i in range(41)], other: [(i, i) for i in range(30)]})
    reader = _native.CatalogReader(str(root))
    directory = tmp_path / "projection"
    snapshot = matching.project_catalog(root, directory)
    receipt = matching.build_ranges(directory, snapshot)
    with matching.open_ranges(directory, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])

    def fitted(rules):
        batch = matching.FittedBatch(index, snapshot, rules=rules)
        batch.register(run="test", cursor=8, entry=origin, origin=attribution.origin("model"),
                       model_version=0, solver="fast", policy="sample", rng_ref="seed/22",
                       structure="(program (return (add $index (int 0))))", assignment=[])
        group, = batch.start()
        delta = group.advance(100)
        assert delta["survivors"] == [origin, other]
        return group, delta

    disabled, delta = fitted([])
    bypass = rewrite.advance_comparison(reader, disabled, delta, None, 100)
    assert bypass["complete"] and bypass["accepted"] and not bypass["comparisons"]
    group, delta = fitted(["add-zero"])
    with closing(TestedStore(tmp_path / "tested.sqlite")) as cache:
        first = rewrite.advance_comparison(reader, group, delta, None, 22, cache=cache)
        assert first["positions"] == 22 and not first["comparisons"] and not first["complete"]
        assert not first["accepted"] and first["checkpoint"]
        state = json.loads(json.dumps(first["checkpoint"]))
        bad = dict(state, cursor=1)
        with pytest.raises(ValueError, match="checkpoint"):
            rewrite.advance_comparison(reader, group, delta, bad, 22, cache=cache)
        finished = rewrite.advance_comparison(reader, group, delta, state, 100, cache=cache)
        assert finished["complete"] and finished["accepted"] and finished["positions"] == 49
        assert finished["checkpoint"] is None
        left, right = finished["comparisons"]
        assert [left["entry"], right["entry"]] == [origin, other]
        assert left["status"] == right["status"] == "fresh"
        cached = rewrite.advance_comparison(reader, group, delta, None, 100, cache=cache)
        assert cached["complete"] and cached["accepted"] and cached["reused"] == 2
        assert cached["positions"] == 0
        assert [(p["status"], p["evidence"]) for p in cached["comparisons"]] == [
            ("reused", left["evidence"]), ("reused", right["evidence"])]
        changed, visible = fitted(["add-zero", "multiply"])
        fresh = rewrite.advance_comparison(reader, changed, visible, None, 100, cache=cache)
        assert fresh["reused"] == 0 and fresh["positions"] == 71
        assert fresh["comparisons"][0]["key"] != left["key"]
        assert rewrite_failures.full_replay(left) is None
        metrics = RewriteMetrics()
        metrics.observe_full(left)
        metrics.observe_full(cached["comparisons"][1])
        summary = metrics.snapshot(1)
        assert summary["agreement"] == 2 and summary["fresh"] == summary["reused"] == 1
        assert summary["published"] == 71 and summary["supplemental"] == 0


@pytest.mark.parametrize("effect", ["numeric_disagreement", "invalid_change"])
def test_semantic_error_withdraws_dependent_records_and_reviews_original(catalog, tmp_path, monkeypatch, effect):
    from oeis_learn import attribution, review as maintenance, rewrite_failures
    from oeis_learn.evaluation import FittedReplay, unpack

    source = "(program (return (add (int 1) (int 0))))"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if "add-zero" in rules and structure == source:
            if effect == "numeric_disagreement":
                result["structure"] = "(program (return (select (lt $index (param.get p0)) (int 1) (int 0))))"
                result["assignment"] = ["1226"]
            else:
                result["structure"] = ("(program (local $c0 control) (set $c0 "
                                       "(to_control (sub (param.get p0) $index))) (return (int 1)))")
                result["assignment"] = ["1225"]
        return json.dumps(result)

    entry, late = "A015936", "A015937"
    root = catalog({entry: [(i, 1) for i in range(24)], late: [*[(i, 1) for i in range(24)], (1226, 1)]})
    original = json.loads(_native.frozen_package(source, []))
    state = tmp_path / "state"
    with FittedReplay(root, state, rules=list(_native.DEFAULT_REWRITE_RULES)) as session:
        proposal = dict(run="historic", cursor=2, entry=entry, origin=attribution.origin("model"),
                        model_version=0, solver="fast", policy="sample", rng_ref="seed/22",
                        structure=source, assignment=[], executable=original)
        session.enqueue([proposal])
        while session.step():
            pass
        assert session.publisher.training().entry_ids == [entry, late]
        independent = dict(proposal, cursor=3, structure="(program (return (to_bigint (control 1))))")
        del independent["executable"]
        session.enqueue([independent])
        while session.step():
            pass
        assert len(session.publisher.training().support) == 4
        # Only the next occurrence changes a return, at the very last input.
        monkeypatch.setattr(_native, "normalize", faulty)
        session.enqueue([dict(proposal, cursor=4)])
        while session.step():
            pass
        failures = [unpack(blob) for blob, in session.db.execute("SELECT data FROM comparison_log")
                    if unpack(blob)["evidence"]["disposition"] == "rejected"]
        failure, = failures
        assert failure["entry"] == late
        witness = rewrite_failures.full_replay(failure)
        assert witness["first_difference"][1]["index"] == "1226"
        assert session.rewrite_report()["training"]["effects"] == {effect: 1}
        assert set(failure["replay"]["trace"]).isdisjoint(session.rules)
        assert session.compare_rewrites
        affected = list(rewrite_failures.affected_records(session.db))
        assert len(affected) == 1 and affected[0]["entry"] == entry
        assert session.publisher.training().entry_ids == [entry, late]
        assert not set(affected[0]["verdicts"]) & set(session.publisher.training().support.values())
        assert session.db.execute("SELECT count(*) FROM membership_events WHERE kind='withdrawal'").fetchone() == (2,)
        assert rewrite_failures.revoke_on_difference(session, failure) == 0
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "retry", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        lease = session.claim()
        request = unpack(lease.results[0])
        assert request["review"]["universal"]
        assert request["proposals"][0]["rewrite"]["selected"]["executable"] == original
        session.receive(lease, session.execute(lease))
        while session.step():
            pass
        service.tick()
        # A yielded seat now admits the two surviving current links as
        # well. Only one of the three completions is an original repair.
        rows = session.db.execute("""SELECT source,entry FROM review_items
                                  WHERE id='retry' AND state='done' ORDER BY number""").fetchall()
        assert service.report("retry")["completed"] == len(rows) == 3
        assert rows[0] == ("revoked/" + affected[0]["proposal"], entry)
        assert {recipient for source, recipient in rows if source.startswith("current/")} == {entry, late}
        assert session.db.execute("SELECT sum(completed) FROM original_rechecks").fetchone() == (1,)
        assert session.publisher.training().entry_ids == [entry, late]
        session.save(dict(model_version=0))
        archive = tmp_path / "failures.zip"
        with archive.open("wb") as stream:
            summary = export_failures(state, 0, stream)
        assert summary["replayable"] == 1
        assert replay_failures(archive)["reproduced"] == 1
        with io.BytesIO() as empty:
            assert export_failures(state, 1, empty)["cases"] == 0
    with FittedReplay(root, state, restore=True, rules=list(_native.DEFAULT_REWRITE_RULES)) as restored:
        assert restored.compare_rewrites
        assert set(failure["replay"]["trace"]).isdisjoint(restored.rules)
        assert restored.publisher.training().entry_ids == [entry, late]


def historical_candidate(session, entry, binding, history):
    from oeis_learn.migration import create_history

    create_history(session.db)
    data = json.dumps(dict(binding=binding, history=history))
    session.db.execute("INSERT INTO historical_audits VALUES('h',1,?,1,'pending','cap',0,10001,?,NULL)",
                       (entry, data))


def test_universal_review_keeps_earlier_recipients_across_restart(catalog, tmp_path):
    from oeis_learn import review as maintenance
    from oeis_learn.evaluation import FittedReplay, unpack

    short, long = "A000001", "A000002"
    root = catalog({short: [(i, i) for i in range(24)], long: [(i, i) for i in range(135)]})
    state = tmp_path / "state"
    source = "(program (return (add $index (int 0))))"
    original = dict(structure=source, assignment=[], executable=json.loads(_native.frozen_package(source, [])))
    options = dict(rules=["add-zero"], slice_limit=8)
    with FittedReplay(root, state, **options) as session:
        historical_candidate(session, short, original, dict(original=original))
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "both", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        while not session.stats()["checked"]:
            assert session.step()
        assert session.stats()["checked"] == 1
        assert session.publisher.training().entry_ids == [short]
        session.save(dict(model_version=1))
    with FittedReplay(root, state, restore=True, **options) as resumed:
        service = maintenance.Service(resumed)
        while resumed.step():
            pass
        service.tick()
        assert service.report("both")["completed"] == 1
        assert resumed.stats()["checked"] == 2
        assert resumed.publisher.training().entry_ids == [short, long]
        evidence, = resumed.db.execute("SELECT data FROM review_history").fetchone()
        assert sorted(unpack(evidence)) == [short, long]
        assert resumed.publisher.generation == 2


def test_canceled_simplification_preserves_comparisons_across_new_job(catalog, tmp_path):
    from oeis_learn import review as maintenance
    from oeis_learn.evaluation import FittedReplay, unpack

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(26)], "A000002": [(i, i) for i in range(50)]})
    source = "(program (return (add $index (int 0))))"
    original = dict(structure=source, assignment=[], executable=json.loads(_native.frozen_package(source, [])))
    with FittedReplay(root, tmp_path / "state", slice_limit=7) as session:
        historical_candidate(session, entry, original, dict(original=original))
        service = maintenance.Service(session)
        for job in ("first", "second"):
            maintenance.request(service.inbox, job, root, session.snapshot["snapshot"], "simplify", "once", 1, 1 << 20)
            assert service.tick() == 1
            if job == "first":
                while not session.rewrite_report()["maintenance"]["comparisons"]:
                    assert session.step()
                service.inbox.execute("UPDATE requests SET requested='canceled' WHERE id=?", (job,))
            else:
                session.drain()
            service.tick()
        assert service.report("second")["completed"] == 1
        assert not session.publisher.training().entry_ids
        assert session.rewrite_report()["maintenance"]["reused"] == 1
        rows = [unpack(raw) for raw, in session.db.execute("SELECT data FROM comparison_log ORDER BY rowid")]
        assert [(row["job"], row["entry"]) for row in rows] == [
            ("first", entry), ("second", entry), ("second", "A000002")]


def test_rejected_review_restarts_universally_under_the_original_binding(catalog, tmp_path):
    from oeis_learn import review as maintenance, rewrite
    from oeis_learn.evaluation import FittedReplay, unpack

    entry, sibling = "A015936", "A015937"
    root = catalog({entry: [*[(i, 1) for i in range(24)], (1226, 1)], sibling: [(i, 1) for i in range(24)]})
    executable = json.loads(_native.frozen_package(HISTORICAL, []))
    executable["rules"]["fuel"] = 10_000_000
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt(entry))
    rules = list(_native.DEFAULT_REWRITE_RULES)
    selected, history, _, _ = rewrite.select_bound(prompt, HISTORICAL, [], executable, _native.guest_bytes(),
                                                    rules=rules)
    assert selected != history["original"]
    with FittedReplay(root, tmp_path / "state", rules=rules) as session:
        historical_candidate(session, entry, selected, history)
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "both", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        while session.step():
            pass
        service.tick()
        assert service.report("both")["completed"] == 1
        assert session.publisher.training().entry_ids == [entry, sibling]
        evidence, = session.db.execute("SELECT data FROM review_history").fetchone()
        for identity in unpack(evidence).values():
            assert session.publisher.verdict(identity)["binding"] == history["original"]
            # Restrict the qualification only after comparing all applicable
            # survivors. Fallback carries both the veto and the agreement.
            pair, other = session.publisher.comparisons(identity)
            assert other["entry"] == sibling and other["evidence"]["disposition"] == "agreement"
            assert pair["entry"] == entry
            assert pair["evidence"]["disposition"] == "rejected"
            assert pair["evidence"]["effects"]["fuel_triggered"]["count"] == 1
        assert list(session.rules) == rules and not session.compare_rewrites
        assert session.rewrite_report()["maintenance"]["effects"]["fuel_triggered"] == 1


def test_dual_exhaustion_is_insufficient_for_cache_or_rule_rejection(catalog, tmp_path):
    from oeis_learn import attribution, matching, rewrite
    from oeis_learn.tested import TestedStore

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(22)]})
    reader = _native.CatalogReader(str(root))
    store = tmp_path / "prompts"
    snapshot = matching.project_catalog(root, store)
    ranges = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, ranges) as path:
        index = _native.CatalogIndex(path, ranges["digest"])
    source = "(program (return (add $index (int 0))))"
    executable = json.loads(_native.frozen_package(source, []))
    executable["rules"]["fuel"] = 1
    batch = matching.FittedBatch(index, snapshot, rules=["add-zero"])
    batch.register(run="both", cursor=0, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/8",
                   structure=source, assignment=[], executable=executable)
    group, = batch.start()
    delta = group.advance(32)
    with closing(TestedStore(tmp_path / "tested.sqlite")) as cache:
        for _ in range(2):
            tested = rewrite.advance_comparison(reader, group, delta, None, 64, cache=cache)
            assert tested["complete"] and not tested["accepted"]
            assert tested["positions"] == 22 and tested["reused"] == 0
            result, = tested["comparisons"]
            evidence = result["evidence"]
            assert evidence["disposition"] == "inconclusive"
            assert evidence["first_difference"] is None and evidence["first_inconclusive"]


def test_rule_revocation_survives_a_switch_to_an_earlier_inventory():
    from types import SimpleNamespace
    from oeis_learn import rewrite_failures

    with closing(sqlite3.connect(":memory:")) as db:
        session = SimpleNamespace(configuration={"rules": ["add-zero", "control-small"]},
                                  db=db, compare_rewrites=False)
        rewrite_failures.restore_revocations(session)
        assert session.rules == ("add-zero", "control-small") and not session.compare_rewrites
        db.executemany("INSERT INTO rewrite_revocations VALUES(?,?,?)", [
            (_native.STRUCTURAL_REWRITE_VERSION, "control-small", "first"),
            (_native.REWRITE_VERSION, "add-zero", "later")])
        rewrite_failures.restore_revocations(session)
        assert not session.rules and session.compare_rewrites


@pytest.mark.parametrize("mode", ["training", "simplify", "both"])
def test_default_rewrite_guard_records_recovered_fuel_without_awarding_staged_work(catalog, tmp_path, mode):
    from oeis_learn import attribution, review as maintenance
    from oeis_learn.evaluation import FittedReplay, unpack

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(25)]})
    state = tmp_path / "state"
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    package["rules"]["fuel"] = 1800
    original = dict(structure=source, assignment=[], executable=package)
    with FittedReplay(root, state, slice_limit=7) as session:
        assert not session.compare_rewrites
        assert {"dominated-store", "unused-local", "bound-conversion"} <= set(session.rules)
        if mode == "training":
            session.enqueue([dict(run="live", cursor=1, entry=entry, origin=attribution.origin("model"),
                model_version=1, solver="fast", policy="sample", rng_ref="seed/1", **original)])
        else:
            historical_candidate(session, entry, original, dict(original=original))
            service = maintenance.Service(session)
            maintenance.request(service.inbox, mode, root, session.snapshot["snapshot"], mode, "once", 1, 1 << 20)
            assert service.tick() == 1
        session.drain()
        if mode != "training":
            service.tick()
            assert service.report(mode)["completed"] == 1
        if mode == "simplify":
            assert not session.publisher.training().entry_ids
            data, = session.db.execute("SELECT data FROM review_history").fetchone()
            assert unpack(data)["staged"]["structure"] == "(program (return $index))"
        else:
            assert session.publisher.training().entry_ids == [entry]
        channel = "training" if mode == "training" else "maintenance"
        report = session.rewrite_report()
        counts = report[channel]
        assert counts["effects"]["fuel_resolved"] == 25
        assert counts["by_rule"]["add-zero"]["effects"] == {"fuel_resolved": 25}
        assert counts["fresh"] == 1 and counts["published"] == 25
        assert session.rules == tuple(_native.DISCOVERY_REWRITE_RULES)
        session.save({"model_version": 1})
    with FittedReplay(root, state, restore=True, slice_limit=7) as session:
        assert session.rewrite_report() == report
    path = tmp_path / "effects.zip"
    with path.open("wb") as stream:
        result = export_failures(state, 0, stream)
    assert result["by_reason"]["fuel_resolved"] == 1
    assert replay_failures(path)["reproduced"] == 1
    with zipfile.ZipFile(path) as archive:
        event = json.loads(archive.read("occurrences.jsonl"))
        assert event["channel"] == channel and event["positions"] == 25


def test_late_wrong_value_in_a_mixed_review_still_quarantines_the_trace(catalog, tmp_path, monkeypatch):
    from oeis_learn import review as maintenance
    from oeis_learn.evaluation import FittedReplay, unpack

    entry = "A000001"
    root = catalog({entry: [(i, 0) for i in range(36)]})
    prefix = ("(program (local $b0 bigint) (local $c0 control) "
              "(if (eq $index (param.get p0)) (then (loop $c0 (to_control (param.get p1)) "
              "(set $b0 (add (get $b0) (int 1))))) (else )) ")
    source = prefix + "(return (add (get $b0) (int 0))))"
    values = ["24", "9000"]
    package = json.loads(_native.frozen_package(source, values))
    package["rules"]["fuel"] = 20_000
    original = dict(structure=source, assignment=values, executable=package)
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        assert "add-zero" in result["trace"]
        # Recover at 24, lose a return at 25, then change an integer at 26.
        result["structure"] = prefix + "(return (select (eq $index (param.get p2)) (int 1) (int 0))))"
        result["assignment"] = ["25", "9000", "26"]
        return json.dumps(result)

    monkeypatch.setattr(_native, "normalize", faulty)
    state = tmp_path / "state"
    with FittedReplay(root, state, slice_limit=5) as session:
        historical_candidate(session, entry, original, dict(original=original))
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "mixed", root, session.snapshot["snapshot"], "simplify", "once", 1, 1 << 20)
        assert service.tick() == 1
        session.drain()
        assert "add-zero" not in session.rules
        assert not session.publisher.training().entry_ids
        data, = session.db.execute("SELECT data FROM review_history").fetchone()
        assert unpack(data)["staged"] == original
        effects = dict(numeric_disagreement=1, fuel_triggered=1, fuel_resolved=1)
        assert session.rewrite_report()["maintenance"]["effects"] == effects
        session.save({})
    with io.BytesIO() as archive:
        assert export_failures(state, 0, archive)["by_reason"] == effects
        assert replay_failures(archive)["reproduced"] == 3


def test_current_rewrites_in_training_use_reviewed_guards(catalog, tmp_path):
    from oeis_learn import attribution
    from oeis_learn.evaluation import FittedReplay

    entry = "A000001"
    root = catalog({entry: [(i, i*i) for i in range(28)]})
    source = ("(program (local $b0 bigint) (local $c0 control) (local $c1 control) "
              "(loop $c0 (to_control $index) (set $b0 (add (get $b0) $index))) "
              "(set $c1 (to_control $index)) (return (get $b0)))")
    with FittedReplay(root, tmp_path / "run", slice_limit=10) as session:
        proposal = dict(run="live", cursor=0, entry=entry, origin=attribution.origin("model"),
                        model_version=1, solver="fast", policy="sample", rng_ref="seed/0",
                        structure=source, assignment=[])
        for cursor in (0, 1):
            session.enqueue([dict(proposal, cursor=cursor)])
            session.drain()
        verdict, = session.publisher.training().support.values()
        result = session.publisher.verdict(verdict)
        assert "$c1" not in result["binding"]["structure"]
        assert result["rules"][0] == _native.DISCOVERY_REWRITE_VERSION
        stats = session.rewrite_report()["training"]
        assert stats["fresh"] == stats["reused"] == 1
        assert stats["by_rule"]["dominated-store"]["comparisons"] == 2
        assert stats["by_rule"]["unused-local"]["comparisons"] == 2
        assert stats["effects"] == {}


def test_visible_miss_detects_lost_match_and_rematches_original(catalog, tmp_path, monkeypatch):
    from oeis_learn import attribution
    from oeis_learn.evaluation import FittedReplay, unpack

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(36)]})
    source = "(program (return (add $index (int 0))))"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if "add-zero" in rules:
            result["structure"] = "(program (return (int 0)))"
        return json.dumps(result)

    monkeypatch.setattr(_native, "normalize", faulty)
    with FittedReplay(root, tmp_path / "run", slice_limit=6) as session:
        session.enqueue([dict(run="live", cursor=0, entry=entry, origin=attribution.origin("model"),
                              model_version=1, solver="fast", policy="sample", rng_ref="seed/0",
                              structure=source, assignment=[])])
        while not session.stats()["visible_comparison_positions"]:
            assert session.step()
        # Probes consume only the unused part of the final visible slice.
        assert 0 < session.stats()["visible_comparison_positions"] <= 6
        assert "add-zero" in session.rules
        session.save({})
    with FittedReplay(root, tmp_path / "run", restore=True, slice_limit=6) as session:
        session.drain()
        assert session.publisher.training().entry_ids == [entry]
        assert "add-zero" not in session.rules and session.compare_rewrites
        visible = len(session.index.prompt(entry))
        assert session.stats()["visible_comparison_positions"] == visible
        stats = session.rewrite_report()["training"]
        assert stats["visible_events"] == 1 and stats["published"] == 0
        assert stats["effects"] == {"numeric_disagreement": visible - 1}
        assert stats["by_rule"]["add-zero"]["windows"]["numeric_disagreement"] == 1
        failure, = session.db.execute("SELECT data FROM comparison_log").fetchone()
        assert unpack(failure)["scope"] == "visible"


def test_lost_sibling_match_cannot_hide_behind_an_unchanged_recipient(catalog, tmp_path, monkeypatch):
    from oeis_learn import attribution
    from oeis_learn.evaluation import FittedReplay

    entry, sibling = "A000001", "A000002"
    root = catalog({entry: [(i, i) for i in range(42)], sibling: [(i, i) for i in range(100, 142)]})
    source = "(program (return (add $index (int 0))))"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if "add-zero" in rules:
            result["structure"] = "(program (return (select (lt $index (param.get p0)) $index (int 0))))"
            result["assignment"] = ["100"]
        return json.dumps(result)

    monkeypatch.setattr(_native, "normalize", faulty)
    with FittedReplay(root, tmp_path / "run", slice_limit=5) as session:
        # A cached survivor list omits the probe which excluded the sibling.
        previous = json.loads(faulty(source, ["add-zero"], []))
        warm = session.index.start(previous["structure"], previous["assignment"],
            _native.frozen_package(previous["structure"], previous["assignment"]), [entry],
            policy=json.dumps([session.snapshot["snapshot"], session.configuration["policy"],
                               session.rules, session.snapshot["split"]], separators=(",", ":")))
        assert json.loads(warm.advance(100))["survivors"] == [entry]
        session.enqueue([dict(run="live", cursor=0, entry=entry, origin=attribution.origin("model"),
                              model_version=1, solver="fast", policy="sample", rng_ref="seed/0",
                              structure=source, assignment=[])])
        while not session.stats()["original_successors"]:
            assert session.step()
        assert session.stats()["pending_audits"] == 1
        assert not session.stats()["comparison_positions"]
        assert not list(session.deliveries())
        session.drain()
        (_, feedback), = session.deliveries()
        assert feedback["survivors"] == [entry, sibling]
        assert session.publisher.training().entry_ids == [entry, sibling]
        assert "add-zero" not in session.rules
        assert session.rewrite_report()["training"]["effects"]["numeric_disagreement"] >= 1


def test_late_audit_counterexample_quarantines_without_a_second_fallback(catalog, tmp_path, monkeypatch):
    from fixtures.catalog import CatalogEntry
    from oeis_learn import attribution
    from oeis_learn.evaluation import FittedReplay, unpack

    origin, late = "A000001", "A000002"
    root = catalog({origin: CatalogEntry([(i, 1) for i in range(20)], source="main"),
                    late: [(i, 1) for i in range(130)]})
    source = "(program (return (add (int 1) (int 0))))"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if "add-zero" in rules and structure == source:
            result["structure"] = "(program (return (select (lt $index (param.get p0)) (int 1) (int 0))))"
            result["assignment"] = ["128"]
        return json.dumps(result)

    monkeypatch.setattr(_native, "normalize", faulty)
    with FittedReplay(root, tmp_path / "state", rules=["add-zero"], slice_limit=24) as live:
        live.enqueue([dict(run="late", cursor=1, entry=origin, origin=attribution.origin("model"),
                           model_version=0, solver="fast", policy="sample", rng_ref="seed",
                           structure=source, assignment=[])])
        while not live.stats()["original_successors"]:
            assert live.step()
        assert live.stats()["pending_audits"] == 1 and live.rules == ("add-zero",)
        live.drain()
        assert not live.rules and live.compare_rewrites
        assert live.stats()["original_successors"] == live.stats()["audits_finished"] == 1
        assert list(live.publisher.training().examples[late]) == [source]
        failure, = [unpack(row) for row, in live.db.execute("SELECT data FROM comparison_log")
                    if unpack(row)["entry"] == late]
        assert failure["evidence"]["published"] == 130
        assert failure["evidence"]["effects"]["numeric_disagreement"]["count"] == 2
        assert live.db.execute("SELECT disposition FROM rewrite_decisions").fetchone() == ("rejected",)
        assert len(list(live.deliveries())) == 1
