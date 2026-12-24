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


def test_rejected_window_revokes_only_dependent_membership_and_reviews_original(catalog, tmp_path):
    from oeis_learn import attribution, review as maintenance, rewrite_failures
    from oeis_learn.evaluation import FittedReplay, unpack

    entry, late = "A015936", "A015937"
    root = catalog({entry: [(i, 1) for i in range(24)], late: [*[(i, 1) for i in range(24)], (1226, 1)]})
    original = json.loads(_native.frozen_package(HISTORICAL, []))
    original["rules"]["fuel"] = 10_000_000
    state = tmp_path / "state"
    with FittedReplay(root, state, rules=list(_native.DEFAULT_REWRITE_RULES)) as session:
        proposal = dict(run="historic", cursor=2, entry=entry, origin=attribution.origin("model"),
                        model_version=0, solver="fast", policy="sample", rng_ref="seed/22",
                        structure=HISTORICAL, assignment=[], executable=original)
        session.enqueue([proposal])
        while session.step():
            pass
        assert session.publisher.training().entry_ids == [entry, late]
        independent = dict(proposal, cursor=3, structure="(program (return (int 1)))")
        del independent["executable"]
        session.enqueue([independent])
        while session.step():
            pass
        assert len(session.publisher.training().support) == 4
        session.compare_rewrites = True
        session.enqueue([dict(proposal, cursor=4)])
        while session.step():
            pass
        failures = [unpack(blob) for blob, in session.db.execute("SELECT data FROM comparison_log")
                    if unpack(blob)["evidence"]["disposition"] == "rejected"]
        failure, = failures
        assert failure["entry"] == late
        witness = rewrite_failures.full_replay(failure)
        assert witness["first_difference"][1]["index"] == "1226"
        metrics = RewriteMetrics()
        metrics.observe_full(failure)
        assert metrics.snapshot(1)["alerts"]["resource_exhaustion"] == 1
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
        assert service.report("retry")["completed"] == 1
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
        session.db.execute("""CREATE TABLE historical_audits(
            id TEXT PRIMARY KEY, entry, representative, status, reason, data TEXT)""")
        body = dict(binding=original, history=dict(original=original))
        session.db.execute("INSERT INTO historical_audits VALUES(?,?,1,'pending','cap',?)",
                           ("h", short, json.dumps(body)))
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "both", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        while not session.stats()["checked"]:
            assert session.step()
        assert session.stats()["checked"] == 1
        assert session.publisher.training().entry_ids == []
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
        assert resumed.publisher.generation == 1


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
    with FittedReplay(root, tmp_path / "state", rules=rules, compare_rewrites=True) as session:
        session.db.execute("""CREATE TABLE historical_audits(
            id TEXT PRIMARY KEY, entry, representative, status, reason, data TEXT)""")
        data = json.dumps(dict(binding=selected, history=history))
        session.db.execute("INSERT INTO historical_audits VALUES('h',?,1,'pending','cap',?)", (entry, data))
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
            pair, = session.publisher.comparisons(identity)
            assert pair["entry"] == entry
            assert pair["evidence"]["disposition"] == "rejected"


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
