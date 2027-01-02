"""Exercise rewrite comparisons and rollback with real resource regressions."""

import io
import json
import sqlite3
import zipfile
from contextlib import closing

import pytest

from fixtures.receipts import comparisons
from fixtures.review import add_audit
from fixtures.drivers import advance_check, drain_checks, open_groups
from fixtures.receipts import affected_records
from oeis_learn import _native
from oeis_learn.rewrite_failures import export_failures, replay_failures

pytestmark = pytest.mark.usefixtures("review_occurrences")


# A015936, G52 audit 6ab8d8 with its original v4 policy.
HISTORICAL_RULES = (
    "compare", "branch", "select", "add-zero", "multiply", "cancel", "commute",
    "cast-round-trip", "dead-store", "identity-store", "dead-loop", "compact",
)
HISTORICAL = (
    "(program (local $b0 bigint) (local $c0 control) (set $b0 (to_bigint (select "
    "(le (to_bigint (to_control (get $b0))) (int 1)) (control 1) (to_control (select "
    "(le (int 1) (select (false) (select (eq (int 1) (int 1)) $index (to_bigint (control 0))) "
    "(select (true) (add $index $index) (int 1)))) (int 0) (int 1)))))) "
    "(loop $c0 (to_control $index) (set $b0 (add (mul (sub $index (int 1)) (sub (int 0) "
    "(get $b0))) (to_bigint (control 1))))) (return (int 1)))"
)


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
        group, = open_groups(batch)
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
        from oeis_learn import rewrite_metrics
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE rewrite_counts(channel,rule,metric,n,PRIMARY KEY(channel,rule,metric))")
            rewrite_metrics.record(db, "training", [left, cached["comparisons"][1]])
            report = rewrite_metrics.report(db)
            assert not report["maintenance"]["comparisons"]
            summary = report["training"]
            assert summary["by_rule"]["add-zero"]["comparisons"] == 2
        assert summary["agreement"] == 2 and summary["fresh"] == summary["reused"] == 1
        assert summary["published"] == 71 and summary.get("supplemental", 0) == 0


@pytest.mark.parametrize("effect", ["numeric_disagreement", "invalid_change"])
def test_semantic_error_withdraws_dependent_records_and_reviews_original(catalog, tmp_path, monkeypatch, effect):
    from oeis_learn import attribution, review as maintenance, rewrite_failures
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
    with FittedReplay(root, state, rules=list(HISTORICAL_RULES)) as session:
        proposal = dict(run="historic", cursor=2, entry=entry, origin=attribution.origin("model"),
                        model_version=0, solver="fast", policy="sample", rng_ref="seed/22",
                        structure=source, assignment=[], executable=original)
        session.enqueue([proposal])
        while advance_check(session):
            pass
        assert session.publisher.training().entry_ids == [entry, late]
        independent = dict(proposal, cursor=3, structure="(program (return (to_bigint (control 1))))")
        del independent["executable"]
        session.enqueue([independent])
        while advance_check(session):
            pass
        assert len(session.publisher.training().support) == 4
        independent_ids = {key: verdict for key, verdict in session.publisher.training().support.items()
                           if any(p["cursor"] == 3 for p in session.publisher.verdict(verdict)["proposals"])}
        assert {key[0] for key in independent_ids} == {entry, late}
        # Only the next occurrence changes a return, at the very last input.
        monkeypatch.setattr(_native, "normalize", faulty)
        session.enqueue([dict(proposal, cursor=4)])
        while advance_check(session):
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
        affected = list(affected_records(session.db))
        assert len(affected) == 1 and affected[0]["entry"] == entry
        assert session.publisher.training().entry_ids == [entry, late]
        assert not set(affected[0]["verdicts"]) & set(session.publisher.training().support.values())
        assert session.db.execute("SELECT count(*) FROM membership_events WHERE kind='withdrawal'").fetchone() == (2,)
        assert rewrite_failures.revoke_on_difference(session, failure) == 0
        assert independent_ids.items() <= session.publisher.training().support.items()
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "retry", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        lease = session.claim()
        request = unpack(lease.results[0])
        assert request["review"]["universal"]
        assert request["proposals"][0]["rewrite"]["selected"]["executable"] == original
        session.receive(lease, session.worker.advance(lease))
        while advance_check(session):
            pass
        service.tick()
        # A yielded seat now admits the two surviving current links as
        # well. The independently supported bindings retain their proofs.
        assert independent_ids.items() <= session.publisher.training().support.items()
        # Only one of the three completions is an original repair.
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
    with FittedReplay(root, state, restore=True, rules=list(HISTORICAL_RULES)) as restored:
        assert restored.compare_rewrites
        assert set(failure["replay"]["trace"]).isdisjoint(restored.rules)
        assert restored.publisher.training().entry_ids == [entry, late]
        assert independent_ids.items() <= restored.publisher.training().support.items()


def historical_candidate(session, entry, binding, history):
    from fixtures.publication import create_history

    create_history(session.db)
    add_audit(session.db, "h", entry, dict(binding=binding, history=history))


def test_universal_review_keeps_earlier_recipients_across_restart(catalog, tmp_path):
    from oeis_learn import review as maintenance
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
            assert advance_check(session)
        assert session.stats()["checked"] == 1
        assert session.publisher.training().entry_ids == [short]
        session.save(dict(model_version=1))
    with FittedReplay(root, state, restore=True, **options) as resumed:
        service = maintenance.Service(resumed)
        while advance_check(resumed):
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
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
                    assert advance_check(session)
                service.inbox.execute("UPDATE requests SET requested='canceled' WHERE id=?", (job,))
            else:
                drain_checks(session)
            service.tick()
        assert service.report("second")["completed"] == 1
        assert not session.publisher.training().entry_ids
        assert session.rewrite_report()["maintenance"]["reused"] == 1
        rows = [unpack(raw) for raw, in session.db.execute("SELECT data FROM comparison_log ORDER BY rowid")]
        assert [(row["job"], row["entry"]) for row in rows] == [
            ("first", entry), ("second", entry), ("second", "A000002")]


def test_rejected_review_restarts_universally_under_the_original_binding(catalog, tmp_path):
    from oeis_learn import review as maintenance, rewrite
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

    entry, sibling = "A015936", "A015937"
    root = catalog({entry: [*[(i, 1) for i in range(24)], (1226, 1)], sibling: [(i, 1) for i in range(24)]})
    executable = json.loads(_native.frozen_package(HISTORICAL, []))
    executable["rules"]["fuel"] = 10_000_000
    rules = list(HISTORICAL_RULES)
    selected, history = rewrite.select_bound(HISTORICAL, [], executable, _native.guest_bytes(), rules=rules)
    assert selected != history["original"]
    with FittedReplay(root, tmp_path / "state", rules=rules) as session:
        historical_candidate(session, entry, selected, history)
        service = maintenance.Service(session)
        maintenance.request(service.inbox, "both", root, session.snapshot["snapshot"], "both", "once", 1, 1 << 20)
        assert service.tick() == 1
        while advance_check(session):
            pass
        service.tick()
        assert service.report("both")["completed"] == 1
        assert session.publisher.training().entry_ids == [entry, sibling]
        evidence, = session.db.execute("SELECT data FROM review_history").fetchone()
        for identity in unpack(evidence).values():
            assert session.publisher.verdict(identity)["binding"] == history["original"]
            # Restrict the qualification only after comparing all applicable
            # survivors. Fallback carries both the veto and the agreement.
            pair, other = comparisons(session.publisher, identity)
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
    group, = open_groups(batch)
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
        session = SimpleNamespace(configuration={"rules": ["add-zero", "control-small", "bound-conversion"]},
                                  db=db, compare_rewrites=False)
        rewrite_failures.restore_revocations(session)
        assert session.rules == ("add-zero", "control-small", "bound-conversion") and not session.compare_rewrites
        db.executemany("INSERT INTO rewrite_revocations VALUES(?,?,?)", [
            ("typed-rewrite/v6", "bound-conversion", "current"),
            ("typed-rewrite/v5", "control-small", "first"),
            ("typed-rewrite/v4", "add-zero", "later")])
        rewrite_failures.restore_revocations(session)
        assert not session.rules and session.compare_rewrites


@pytest.mark.parametrize("mode", ["training", "simplify", "both"])
def test_default_rewrite_guard_records_recovered_fuel_without_awarding_staged_work(catalog, tmp_path, mode):
    from oeis_learn import attribution, review as maintenance
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
        drain_checks(session)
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
        broken = io.BytesIO()
        with zipfile.ZipFile(broken, "w") as modified:
            for name in archive.namelist():
                modified.writestr(name, b"bad guest" if name.startswith("guests/") else archive.read(name))
        with pytest.raises(ValueError, match="changed guest"):
            replay_failures(broken)


def test_late_wrong_value_in_a_mixed_review_still_quarantines_the_trace(catalog, tmp_path, monkeypatch):
    from oeis_learn import review as maintenance
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
        drain_checks(session)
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
    from fixtures.drivers import FittedReplay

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
            drain_checks(session)
        verdict, = session.publisher.training().support.values()
        result = session.publisher.verdict(verdict)
        assert "$c1" not in result["binding"]["structure"]
        assert result["rules"][0] == "typed-rewrite/v6"
        stats = session.rewrite_report()["training"]
        assert stats["fresh"] == stats["reused"] == 1
        assert stats["by_rule"]["dominated-store"]["comparisons"] == 2
        assert stats["by_rule"]["unused-local"]["comparisons"] == 2
        assert stats["effects"] == {}


def test_visible_miss_detects_lost_match_and_rematches_original(catalog, tmp_path, monkeypatch):
    from oeis_learn import attribution
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
            assert advance_check(session)
        # Probes consume only the unused part of the final visible slice.
        assert 0 < session.stats()["visible_comparison_positions"] <= 6
        assert "add-zero" in session.rules
        session.save({})
    with FittedReplay(root, tmp_path / "run", restore=True, slice_limit=6) as session:
        drain_checks(session)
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
    from fixtures.drivers import FittedReplay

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
            assert advance_check(session)
        assert session.stats()["pending_audits"] == 1
        assert not session.stats()["comparison_positions"]
        assert not list(session.deliveries())
        drain_checks(session)
        (_, feedback), = session.deliveries()
        assert feedback["survivors"] == [entry, sibling]
        assert session.publisher.training().entry_ids == [entry, sibling]
        assert "add-zero" not in session.rules
        assert session.rewrite_report()["training"]["effects"]["numeric_disagreement"] >= 1


def test_late_audit_counterexample_quarantines_without_a_second_fallback(catalog, tmp_path, monkeypatch):
    from fixtures.catalog import CatalogEntry
    from oeis_learn import attribution
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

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
            assert advance_check(live)
        assert live.stats()["pending_audits"] == 1 and live.rules == ("add-zero",)
        drain_checks(live)
        assert not live.rules and live.compare_rewrites
        assert live.stats()["original_successors"] == live.stats()["audits_finished"] == 1
        assert list(live.publisher.training().examples[late]) == [source]
        failure, = [unpack(row) for row, in live.db.execute("SELECT data FROM comparison_log")
                    if unpack(row)["entry"] == late]
        assert failure["evidence"]["published"] == 130
        assert failure["evidence"]["effects"]["numeric_disagreement"]["count"] == 2
        assert live.db.execute("SELECT disposition FROM rewrite_decisions").fetchone() == ("rejected",)
        assert len(list(live.deliveries())) == 1


def test_ordered_trace_is_part_of_exact_reuse(catalog, tmp_path):
    from oeis_learn import attribution, matching, rewrite
    from oeis_learn.tested import TestedStore
    from fixtures.admission import indexed

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    index, snapshot = indexed(root, tmp_path / "projection")
    batch = matching.FittedBatch(index, snapshot, rules=["add-zero", "multiply"])
    batch.register(run="trace", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/1",
                   structure="(program (return (mul (int 1) (add $index (int 0)))))", assignment=[])
    group, = open_groups(batch)
    delta = group.advance(100)
    history = group.proposals[0]["rewrite"]
    assert history["trace"] == ["add-zero", "multiply"]
    with closing(TestedStore(tmp_path / "cache")) as cache:
        def advance():
            return rewrite.advance_comparison(reader, group, delta, None, 50, cache=cache)

        assert advance()["positions"] == 24
        assert advance()["reused"] == 1
        history["trace"].reverse()
        assert advance()["positions"] == 24
        history["trace"].append("unregistered")
        with pytest.raises(ValueError, match="lineage"):
            advance()


def test_guarded_saved_work_keeps_its_obligation_after_direct_restart(catalog, tmp_path):
    from fixtures.drivers import FittedReplay
    from oeis_learn import attribution

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(25)]})
    state = tmp_path / "state"
    proposal = dict(run="switch", cursor=0, entry=entry, origin=attribution.origin("model"),
                    model_version=0, solver="fast", policy="sample", rng_ref="seed/0",
                    structure="(program (return (add $index (int 0))))", assignment=[])
    options = dict(rules=["add-zero"], slice_limit=5)
    with FittedReplay(root, state, **options) as session:
        session.guard_rewrites = True
        session.enqueue([proposal])
        assert advance_check(session)
        session.save({"model_version": 0})
    with FittedReplay(root, state, restore=True, **options) as session:
        session.guard_rewrites = False
        drain_checks(session)
        assert session.rewrite_report()["training"]["published"] == 25
        session.enqueue([dict(proposal, cursor=1)])
        drain_checks(session)
        decisions = dict(session.db.execute("SELECT disposition,count(*) FROM rewrite_decisions GROUP BY 1"))
        assert decisions == {"accepted": 1, "unchecked": 1}
        assert session.rewrite_report()["training"]["unchecked"] == 1
        session.compare_rewrites = True
        session.enqueue([dict(proposal, cursor=2, structure="(program (return (add (int 1) (int 0))))")])
        drain_checks(session)
        assert session.rewrite_report()["training"]["published"] == 50
        assert session.publisher.training().entry_ids == [entry]


def test_trial_rule_fault_fences_pending_draw_and_repairs_original_after_restart(catalog, tmp_path, monkeypatch):
    from random import Random
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import review

    root = catalog({"A000001": [(i, i) for i in range(25)]})
    state = tmp_path / "state"
    rules = [*_native.DISCOVERY_REWRITE_RULES, "loop-counter"]
    source = ("(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) "
              "(set $b0 (add (get $b0) (to_bigint (increment (get $c0)))))) (return $index))")
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        out = json.loads(normalize(structure, rules, assignment))
        if "loop-counter" in out["trace"]:
            out.update(structure="(program (return (select (eq $index (param.get p0)) (int 0) $index)))",
                       assignment=["24"])
        return json.dumps(out)

    with FittedReplay(root, state, rules=rules, compare_rewrites=True) as session:
        session.enqueue([proposal(1, source)])
        drain_checks(session)
        training = session.publisher.training()
        ticket, rows = training.sample_batch(Random(3), (1, 1), 0)
        assert rows
        with monkeypatch.context() as patch:
            patch.setattr(_native, "normalize", faulty)
            session.enqueue([proposal(2, source)])
            drain_checks(session)
        assert "loop-counter" not in session.rules
        assert not training.apply(ticket, 0, lambda: pytest.fail("used revoked support"))
        assert session.db.execute("SELECT completed FROM original_rechecks").fetchall() == [(0,)]
        counts = session.rewrite_report()["training"]["by_rule"]["loop-counter"]["impact"]
        assert counts["semantic"] == 1 and not counts["hidden"]
        session.save(dict(model_version=0))
    with FittedReplay(root, state, rules=rules, restore=True) as session:
        assert session.compare_rewrites and "loop-counter" not in session.rules
        service = review.Service(session)
        assert service.tick() == 1
        drain_checks(session)
        service.tick()
        assert session.db.execute("SELECT completed FROM original_rechecks").fetchall() == [(1,)]
        assert list(session.publisher.training().examples["A000001"]) == [source]
        assert service.tick() == 0
