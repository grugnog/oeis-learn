"""Operator scopes, linked proofs, durable review progress and withdrawal races."""

import json
from types import SimpleNamespace

import pytest

from fixtures.review import add_audit
from fixtures.drivers import advance_check, drain_checks, open_groups
from fixtures.receipts import affected_records, membership_events
from oeis_learn import migration_source
from oeis_learn import historical_audit, _native, attribution, matching, migration, publication, review, rewrite_failures
from fixtures.publication import create_history
from oeis_learn.evaluation import CurrentArchive, unpack

pytestmark = pytest.mark.usefixtures("review_occurrences")


INDEX = "(program (return $index))"
ADD = "(program (return (add $index (int 0))))"
FIRST = "A000001"
SECOND = "A000002"


def add(session, identity, entry=FIRST, *, structure=INDEX, missing=False, model_version=12):
    if not review.exists(session.db, "historical_audits"):
        create_history(session.db)
    binding = dict(structure=structure, assignment=[], executable=json.loads(_native.frozen_package(structure, [])))
    data = dict(binding=binding, history=None if missing else dict(original=binding),
                origin=attribution.origin("independent"), model_version=model_version)
    add_audit(session.db, identity, entry, data)


def save(session):
    session.refresh()
    session.publish(dict(model_version=0), {}, lambda: 0)


def review_request(service, job="test", operation="both", scope="once", workers=1, budget=1 << 20):
    review.request(service.inbox, job, service.session.catalog, service.session.snapshot["snapshot"],
                   operation, scope, workers, budget)


def fill(session, pairs, *, rules=(), entries=(FIRST,)):
    """Install an independently checked group under a predecessor inventory."""
    batch = matching.FittedBatch(session.index, session.snapshot, rules=rules,
                                 policy=session.configuration["policy"])
    for i, structure in pairs:
        batch.register(run="old", cursor=i, entry=FIRST, origin=attribution.origin("independent"),
                       model_version=i, solver="fast", policy="fit", rng_ref=f"fit/{i}",
                       structure=structure, assignment=[])
    group, = open_groups(batch)
    while not group.advance(128)["complete"]:
        pass
    group.recipients = entries
    checks = session.worker.verifier.start(group, escalating=True).advance(500)["checks"]
    return session.publisher.publish(publication.prepare(group, checks, epoch=session.publisher.epoch))


def activate(before, after, version, *, previous=None):
    """Exercise the installed writer and reader without a learner or operator stage."""
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from oeis_learn import (compact, evidence_store, migration_evidence, migration_finish,
                            migration_source, migration_stage)
    from oeis_learn.migration_io import Progress

    source = migration_source.Source(before.root, before.db,
                                     dict(model_version=version, generation=before.generation),
                                     {}, {}, {}, before.publisher, previous=previous,
                                     evidence=before.points.evidence)
    progress = Progress()
    with compact.publication_transaction(after.db):
        rewrite_failures.inherit_quarantine(source, after)
    with TemporaryDirectory(dir=after.root.parent) as temp, ExitStack() as stack:
        stage = Path(temp)/"stage"
        context = dict(destination=str(after.root))
        settings = migration_stage.storage_settings(2, 1)
        history, inventory, root, stamp = migration_evidence.build(
            source, after, stage, context, settings, progress, 1, False, lambda _: None, stack)
        migration_finish.finish(source, after, root, inventory, progress, lambda _: None, stamp)
    after.points.evidence = after._resources.enter_context(
        evidence_store.Reader.embedded(after.db, after.root/"shards", inventory, None))
    after.points.evidence.verify()
    return history


def test_every_original_and_its_provenance_survive_reattestation(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(41)]})
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(root, tmp_path / "new", epoch=2) as new:
        fill(old, [(8, ADD), (12, INDEX)], rules=["add-zero"])
        report = activate(old, new, 71)
        assert report["events"] == 2
        rows = [historical_audit.read(new.db, raw, identity=key, reader=new.points.evidence)
                for key, raw in new.db.execute("SELECT id,data FROM historical_audits")]
        assert {(a["history"]["original"]["structure"], a["attempt"]["model_version"]) for a in rows} == {
            (ADD, 8), (INDEX, 12)}
        assert len(new.publisher.training().support) == 1
        assert len(list(migration._active_events(SimpleNamespace(
            db=new.db, publisher=new.publisher, evidence=new.points.evidence)))) == 2
        service = review.Service(new)
        new.rules = ()
        review_request(service, workers=2)
        service.tick()
        drain_checks(new)
        service.tick()
        assert service.report("test")["completed"] == 2
        assert len(new.publisher.training().support) == 2
        proposals = [proposal for verdict in new.publisher.training().support.values()
                     for proposal in new.publisher.verdict(verdict)["proposals"]]
        assert {(p["model_version"], p["origin"]["operation"]) for p in proposals} == {
            (8, "independent"), (12, "independent")}


def test_missing_original_is_unresolved_not_silently_selected(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(41)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "missing", missing=True)
        save(session)
    for operation in ("simplify", "both"):
        assert review.preview(state, root, operation)["unavailable"] == 1
        result = review.command("start", state, catalog=root, operation=operation)
        assert result["unavailable"] == 1 and not result["completed"]
    with CurrentArchive(root, state) as session:
        assert not session.publisher.training().entry_ids


def test_active_support_including_fallback_only_and_late_withdrawal(catalog, tmp_path):
    third = "A000003"
    root = catalog({FIRST: [(n, n) for n in range(50)], SECOND: [(n, n) for n in range(55)],
                    third: [(n, n) for n in range(41)] + [(41, 9)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        valid = fill(session, [(27, ADD)], entries=(FIRST, SECOND, third))
        session.publisher.publish(withdraw=[valid[SECOND]])
        save(session)
        assert review.preview(state, root, "both")["stale"] == 1
        service = review.Service(session)
        review_request(service)
        assert service.tick() == 1
        lease = session.claim()
        request = unpack(lease.results[0])
        proposal, = request["proposals"]
        assert proposal["origin"] == attribution.origin("independent") and proposal["model_version"] == 27
        late = session.worker.advance(lease)
        session.publisher.publish(withdraw=[valid[FIRST]])
        session.receive(lease, late)
        service.tick()
        assert not session.ledger.pending()
        assert not session.publisher.training().entry_ids
        assert service.report("test")["stale"] == 1


def test_once_pins_committed_scope_and_follow_cancellation_is_durable(catalog, tmp_path):
    root = catalog({k: [(n, n) for n in range(51)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one")
        save(session)
        job = review.command("start", state, catalog=root, operation="qualify")["id"]
        add(session, "two", SECOND)
        service = review.Service(session)
        service.tick()
        drain_checks(session)
        service.tick()
        save(session)
        result = review.command("status", state, identity=job)
        assert result["completed"] == 1 and result["input_generation"] == 1
        assert session.entry_ids == [FIRST]
        service, saved = review.configure(session, None, "follow", 1, 1 << 20)
        auto = "follow-" + session.snapshot["snapshot"]
        review.command("cancel", state, identity=auto)
        service.tick()
        save(session)
    with CurrentArchive(root, state) as resumed:
        service, settings = review.configure(resumed, {"maintenance": saved}, None, None, None)
        service.tick()
        assert settings["mode"] == "off" and not resumed.ledger.pending()
        service, enabled = review.configure(resumed, {"maintenance": saved}, "follow", None, None)
        assert enabled["mode"] == "follow" and service.tick() > 0


def test_two_jobs_share_one_receipt_and_survive_cancellation(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(63)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one")
        service = review.Service(session)
        review_request(service, "once", "qualify")
        review_request(service, "follow", "qualify", "follow")
        service.tick()
        assert session.ledger.pending() == 1
        assert advance_check(session)
        save(session)
    with CurrentArchive(root, state) as session:
        service = review.Service(session)
        review.command("cancel", state, identity="once")
        service.tick()
        drain_checks(session)
        service.tick()
        assert service.report("once")["state"] == "canceled"
        assert service.report("follow")["completed"] == 1
        for table in ("review_history", "fitted_proposals", "current_support"):
            assert session.db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
        assert session.db.execute("SELECT count(*) FROM membership_events WHERE kind='repeat'").fetchone() == (0,)


def test_limits_apply_at_dispatch_even_between_ticks(catalog, tmp_path):
    root = catalog({k: [(n, n) for n in range(400)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one")
        add(session, "two", SECOND, structure=ADD)
        service = review.Service(session)
        review_request(service, operation="qualify", workers=2)
        service.tick()
        first = session.claim()
        review.command("resume", state, identity="test", workers=1)
        assert session.claim() is None
        session.receive(first, session.worker.advance(first))
        used, = session.db.execute("SELECT reserved FROM review_items WHERE work=?", (first.work_id,)).fetchone()
        extra, = session.db.execute("SELECT extra FROM work_load WHERE id=?", (first.work_id,)).fetchone()
        assert used == sum(map(len, session.ledger.get(first.work_id).results)) + extra
        review.command("resume", state, identity="test", budget=1)
        assert session.claim() is None
        assert service.report("test")["waiting"] == "space"
        review.command("resume", state, identity="test", budget=used - 1)
        other = session.claim()
        assert other and other.work_id != first.work_id
        session.receive(other, session.worker.advance(other))
        review.command("resume", state, identity="test", budget=1 << 20)
        drain_checks(session)
        service.tick()
        assert service.report("test")["completed"] == 2


def test_status_never_outlives_its_checkpoint(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(52)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one")
        service = review.Service(session)
        review_request(service, operation="qualify")
        service.tick()
        save(session)
        drain_checks(session)
        service.tick()
        assert service.report("test")["completed"] == 1
        status = review.command("status", state, identity="test")
        assert not status["completed"] and not status["last_commit"]
    done = review.command("resume", state, identity="test")
    assert done["completed"] == 1 and done["last_commit"]
    assert review.command("status", state, identity="test")["last_commit"] == done["last_commit"]


def test_pinned_predecessor_guides_activation_and_resumed_review(catalog, tmp_path):
    from fixtures.catalog import CatalogEntry
    from oeis_learn import retained
    from oeis_learn.run import Run

    entries = [f"A{n:06}" for n in range(1, 7)]
    a, b, c, d, same, changed = entries
    ordinary = [(n, n) for n in range(60)]
    even = [(n * 2, n * 2) for n in range(60)]
    misses = [(n, 0) for n in range(60)]
    old = catalog({a: ordinary, b: even, c: ordinary, d: ordinary, same: misses, changed: misses}, revision="before")
    new = catalog({a: [*ordinary, (60, 60), (61, 61)],
                   b: [*even[:35], (69, 69), *even[35:]],
                   c: CatalogEntry([(-2, -2), *ordinary], offset=0),
                   d: [*ordinary[:55], (55, 0), *ordinary[56:]],
                   same: misses, changed: misses[1:]}, name="new", revision="after")
    source = tmp_path / "before"
    dest = tmp_path / "after"
    counts = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with Run(old, source, "cpu", seed=400, **counts) as run:
        fill(run.archive, [(1, INDEX)], entries=(a, b, c, d))
        run.archive.refresh()
        score = dict(exact=1, match_mask=[True] + 19 * [False], errors=[0.] + 19 * [1.],
                     mean_error=19/20, error_ratio=["19", "20"])
        for entry in (same, changed):
            retained.remember(run.parents, entry, dict(structure=INDEX, assignment=[]),
                              score, attribution.origin("model"))
            run.counts.update([(entry, 1)])
    preview = migration.migrate(source, new, dest, stage=tmp_path/"stage", previous_catalog=old)
    assert preview["historical"]["compatible_prefix_pairs"] == 60 + 35 + 55
    assert preview["historical"]["extensions"] == 1
    assert preview["pending"]["dropped_parents"] == 1
    assert not preview["pending"]["blockers"]
    with pytest.raises(ValueError, match="predecessor"):
        migration.migrate(source, new, dest, stage=tmp_path/"stage", previous_catalog=new)
    migration.migrate(source, new, dest, preview["digest"], stage=tmp_path/"stage", previous_catalog=old)
    earlier, = migration_source.history(dest)["retained"]
    assert earlier["epoch"] == 1 and not earlier["includes_predecessors"]
    with CurrentArchive(new, dest) as run:
        assert run.saved["bundle"]["best_visible"] == {same: 1}
        assert dict(run.db.execute("SELECT entry,prefix FROM historical_audits")) == {a: 60, b: 35, c: 0, d: 55}
        service = review.Service(run)
        review_request(service, operation="qualify", workers=4)
        assert service.tick() == 4
        assert advance_check(run)
        review.checkpoint(run)
    result = review.command("resume", dest, identity="test")
    assert result["completed"] == 4 and result["cost"]["pairs"] == 2 + 26 + 61 + 1
    with Run(new, dest, "cpu", **counts) as resumed:
        assert sorted(resumed.archive.entry_ids) == [a, b, c]
        assert set(resumed.parents) == {same}
        assert resumed.parents[same].choose(resumed.rng)["score"]["match_mask"] == score["match_mask"]


@pytest.mark.parametrize("cancel", [False, True])
def test_universal_review_commits_short_and_keeps_parked_remainder(catalog, tmp_path, cancel):
    from fixtures.catalog import CatalogEntry
    import sqlite3
    from contextlib import closing

    long = [(n, n) for n in range(490)]
    root = catalog({FIRST: [(n, n) for n in range(24)], SECOND: CatalogEntry(long, source="missing")})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one", structure=ADD)
        service = review.Service(session)
        review_request(service)
        service.tick()
        drain_checks(session)
        service.tick()
        assert session.publisher.training().entry_ids == [FIRST]
        assert service.report("test")["blocked"] == 1
        assert service.report("test")["failures"] == {"source_unavailable": 1}
        work, = session.db.execute("SELECT work FROM review_items WHERE state='sent'").fetchone()
        assert session.ledger.get(work).state == "parked"
        save(session)
    with CurrentArchive(root, state) as resumed:
        service = review.Service(resumed)
        if cancel:
            review.command("cancel", state, identity="test")
            service.tick()
            assert service.report("test")["state"] == "canceled"
            assert resumed.publisher.training().entry_ids == [FIRST]
        else:
            with closing(sqlite3.connect(root / "inventory.sqlite")) as db:
                raw, = db.execute("SELECT result FROM processed WHERE aid=?", (SECOND,)).fetchone()
            path = root / json.loads(raw)["raw_path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(f"{i} {v}\n" for i, v in long))
            assert resumed.retry() == 1
            drain_checks(resumed)
            service.tick()
            assert service.report("test")["completed"] == 1
            assert resumed.publisher.training().entry_ids == [FIRST, SECOND]
            receipts, = resumed.db.execute("SELECT data FROM review_history").fetchone()
            assert sorted(unpack(receipts)) == [FIRST, SECOND]
        assert resumed.ledger.pending() == 0
        assert resumed.db.execute("SELECT count(*) FROM membership_events WHERE kind='repeat'").fetchone() == (0,)


def test_quarantine_survives_reattestation_and_activation_without_opt_in(catalog, tmp_path, monkeypatch):
    root = catalog({FIRST: [(n, n) for n in range(49)]})
    earlier = tmp_path / "current"
    target = tmp_path / "activated"
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(root, earlier, epoch=2) as current:
        fill(old, [(8, ADD), (12, INDEX)], rules=current.rules)
        assert activate(old, current, 61)["classification"] == {"reusable": 2}
        independent, = current.publisher.training().support.values()
        normalize = _native.normalize

        def faulty(structure, rules, assignment):
            result = json.loads(normalize(structure, rules, assignment))
            if structure == ADD and "add-zero" in rules:
                result["structure"] = "(program (return (int 0)))"
            return json.dumps(result)

        monkeypatch.setattr(_native, "normalize", faulty)
        current.enqueue([dict(run="new", cursor=13, entry=FIRST, origin=attribution.origin("model"),
                              model_version=13, solver="fast", policy="fit", rng_ref="new/13",
                              structure=ADD, assignment=[])])
        drain_checks(current)
        assert "add-zero" not in current.rules
        assert independent in current.publisher.training().support.values()
        affected, = affected_records(current.db)
        assert affected["original"]["structure"] == ADD
        current.refresh()
        donor = current.donor_parent(FIRST, INDEX)
        assert donor["proposal"] != affected["proposal"] and not donor["refit"]
        save(current)
    with CurrentArchive(root, earlier) as current, CurrentArchive(root, target, epoch=3) as activated:
        assert "add-zero" not in current.rules
        assert activate(current, activated, 61)["quarantined"] == 1
        assert "add-zero" not in activated.rules
        assert list(review.sources(activated.db, "qualify"))[0][-1] == "unavailable"
        service = review.Service(activated)
        assert service.tick() == 1
        lease = activated.claim()
        request = unpack(lease.results[0])
        assert request["review"]["job"] == review.REPAIRS
        assert request["proposals"][0]["rewrite"]["selected"]["structure"] == ADD
        activated.receive(lease, activated.worker.advance(lease))
        drain_checks(activated)
        service.tick()
        assert service.report(review.REPAIRS)["completed"] == 1
        save(activated)
    with CurrentArchive(root, target) as resumed:
        assert "add-zero" not in resumed.rules and resumed.compare_rewrites
        receipt, = resumed.db.execute("""SELECT l.data FROM comparison_log l JOIN original_rechecks r
            ON l.key=r.witness WHERE r.completed""").fetchone()
        assert rewrite_failures.full_replay(unpack(receipt))["disposition"] == "rejected"
        service = review.Service(resumed)
        assert service.tick() == 0 and service.report(review.REPAIRS)["completed"] == 1


def test_offline_checkpoint_interrupt_resumes_from_reported_commit(catalog, tmp_path):
    import subprocess
    import sys

    # The child opens the same sharded history as a normal offline reviewer.
    # Extending both originals leaves two independent checks outstanding.
    entries = (FIRST, SECOND)
    old = catalog({k: [(n, n) for n in range(40)] for k in entries}, name="prior", revision="old")
    root = catalog({k: [(n, n) for n in range(41)] for k in entries})
    state = tmp_path / "state"
    with CurrentArchive(old, tmp_path / "source") as before, CurrentArchive(root, state, epoch=2) as current:
        fill(before, [(1, INDEX)], entries=entries)
        activate(before, current, 1, previous=before.worker.verifier.reader)
        review_request(review.Service(current), operation="qualify")
        save(current)
    # Exit the whole publisher without running any finally blocks. The
    # observer must see the same receipt before and after the restart.
    interrupted = """
import os, sys
from oeis_learn import review

save = review.checkpoint
def interrupt(session):
    save(session)
    report = review.command("status", sys.argv[1], identity="test")
    if report["completed"] == 1:
        print(report["last_commit"], flush=True)
        os._exit(93)
review.checkpoint = interrupt
review.CHECKPOINT_SLICES = 1
review.command("resume", sys.argv[1], identity="test")
"""
    crashed = subprocess.run([sys.executable, "-c", interrupted, str(state)],
                             stdout=subprocess.PIPE, text=True, timeout=240)
    assert crashed.returncode == 93
    status = review.command("status", state, identity="test")
    assert status["completed"] == 1 and status["remaining"] == 1
    assert status["last_commit"] == crashed.stdout.strip().splitlines()[-1]
    assert review.command("resume", state, identity="test")["completed"] == 2
    with CurrentArchive(root, state) as resumed:
        assert resumed.db.execute("SELECT count(*) FROM review_history").fetchone() == (2,)
        assert resumed.db.execute("SELECT count(*) FROM membership_events WHERE kind='repeat'").fetchone() == (0,)


def test_unrelated_publication_preserves_lease_changed_input_requeues(catalog, tmp_path):
    root = catalog({k: [(n, n) for n in range(49)] for k in (FIRST, SECOND)})
    with CurrentArchive(root, tmp_path / "state") as session:
        add(session, "one", structure=ADD)
        service = review.Service(session)
        review_request(service)
        service.tick()
        first = session.claim()
        reply = session.worker.advance(first)
        fill(session, [(51, INDEX)], entries=(SECOND,))
        target = unpack(first.results[0])["review"]
        assert target["universal"] and service.valid(target)
        session.db.execute("UPDATE test_occurrences SET data=json_set(data,'$.model_version',62)")
        assert not service.valid(target)
        session.receive(first, reply)
        assert not session.db.execute("SELECT 1 FROM review_history").fetchone()
        assert service.tick() == 1
        second = session.claim()
        proposal, = unpack(second.results[0])["proposals"]
        assert proposal["model_version"] == 62
        session.receive(second, session.worker.advance(second))
        drain_checks(session)
        service.tick()
        assert service.report("test")["completed"] == 1
        assert session.publisher.training().entry_ids == [FIRST, SECOND]


def test_paginated_follow_visits_late_origins_once_and_stops_on_fallback(catalog, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "ENROLL_PAGE", 1)
    root = catalog({k: [(n, n) for n in range(43)] for k in (FIRST, SECOND)})
    with CurrentArchive(root, tmp_path / "state") as session:
        fill(session, [(3, INDEX), (4, INDEX)], entries=(FIRST, SECOND))
        first = review.watermark(session.db)
        assert len(list(review.sources(session.db, "both"))) == 4
        fill(session, [(5, INDEX)], entries=(FIRST, SECOND))
        assert len(list(review.sources(session.db, "both", first))) == 2
        service = review.Service(session)
        review_request(service, scope="follow")
        # A fallback can keep the empty rule inventory in the active epoch.
        session.rules = ()
        for step in range(80):
            service.tick()
            if not step:
                assert session.db.execute("SELECT count(*) FROM review_items").fetchone() == (1,)
            drain_checks(session)
            if service.report("test")["state"] == "following":
                break
        else:
            pytest.fail("review enrollment recursively followed its own results")
        assert service.report("test")["completed"] == 6


def test_larger_input_waits_while_smaller_work_fits(catalog, tmp_path):
    import hashlib

    root = catalog({k: [(n, n) for n in range(25)] for k in (FIRST, SECOND)})
    with CurrentArchive(root, tmp_path / "state") as session:
        add(session, "one")
        add(session, "two", SECOND)
        large = hashlib.shake_256(b"large").hexdigest(24000)
        session.db.execute("UPDATE test_occurrences SET data=json_set(data,'$.origin.reference',?) WHERE id='one'",
                           (large,))
        service = review.Service(session)
        review_request(service, operation="qualify", budget=12000)
        assert service.tick() == 1
        lease = session.claim()
        assert unpack(lease.results[0])["review"]["source"] == "two"
        session.receive(lease, session.worker.advance(lease))
        drain_checks(session)
        service.tick()
        assert service.report("test")["waiting"] == "space" and service.report("test")["completed"] == 1
        review.command("resume", session.root, identity="test", budget=1 << 20)
        assert service.tick() == 1
        drain_checks(session)
        service.tick()
        assert service.report("test")["completed"] == 2


@pytest.mark.parametrize("cancel", ["once", "follow"])
def test_subscriber_takes_over_cancellation_between_claim_and_publication(catalog, tmp_path, cancel):
    root = catalog({FIRST: [(n, n) for n in range(35)]})
    with CurrentArchive(root, tmp_path / "state") as session:
        add(session, "one")
        service = review.Service(session)
        review_request(service, "once", "qualify")
        review_request(service, "follow", "qualify", "follow")
        service.tick()
        assert advance_check(session)
        lease = session.claim()
        reply = session.worker.advance(lease)
        review.command("cancel", session.root, identity=cancel)
        session.receive(lease, reply)
        service.tick()
        assert service.report("follow" if cancel == "once" else "once")["completed"] == 1
        assert service.report(cancel)["completed"] == 0
        assert not session.ledger.pending()
        assert session.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (1,)
        assert session.db.execute("SELECT repeats FROM discovery_totals").fetchone() == (0,)


def test_rejected_generation_cannot_change_a_finite_scope(catalog, tmp_path):
    root = catalog({k: [(n, n) for n in range(25)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as original:
        add(original, "one")
        save(original)
        add(original, "two", SECOND)
        save(original)
        request = review.command("start", state, catalog=root, operation="qualify")
        assert request["input_generation"] == 2
        last, _ = original.points.record()
    (state / "recovery" / last["work"]).write_bytes(b"damaged second generation")
    with CurrentArchive(root, state) as restored:
        assert restored.generation == 1
        service = review.Service(restored)
        assert not service.tick() and not restored.ledger.pending()
        status = service.report(request["id"])
        assert status["state"] == "unavailable" and status["waiting"] == "generation"
        assert status["input_digest"] == request["input_digest"]
        save(restored)
    with CurrentArchive(root, state) as restored:
        service = review.Service(restored)
        assert not service.tick() and not restored.ledger.pending()
        assert service.report(request["id"])["state"] == "unavailable"


@pytest.mark.parametrize("operation", ["both", "simplify"])
@pytest.mark.parametrize("historical,missing", [(False, False), (True, False), (True, True)])
def test_cross_target_review_compares_attempted_entry_and_recipient(
        catalog, tmp_path, monkeypatch, operation, historical, missing):
    from fixtures.catalog import CatalogEntry

    first = [(i, i + 1) for i in range(42)]
    root = catalog({FIRST: CatalogEntry(first, source="missing" if missing else "bfile"),
                    SECOND: [(i, i) for i in range(41)]})
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(root, tmp_path / "new", epoch=2) as new:
        fill(old, [(8, ADD)], entries=(SECOND,))
        session = old
        if historical:
            activate(old, new, 22)
            session = new
            verdict, = session.publisher.training().support.values()
            support = session.publisher.verdict(verdict)["supporting_proposal"]
            assert support["prompt"]["entry"] == FIRST
            assert support["origin"]["route"] == attribution.CROSS

        # Only the last position in the attempted entry sees the faulty rule.
        normalize = _native.normalize

        def faulty(structure, rules, assignment):
            result = json.loads(normalize(structure, rules, assignment))
            if structure == ADD and "add-zero" in rules:
                result["structure"] = "(program (return (select (eq $index (param.get p0)) (int 0) $index)))"
                result["assignment"] = ["41"]
            return json.dumps(result)

        monkeypatch.setattr(_native, "normalize", faulty)
        service = review.Service(session)
        review_request(service, operation=operation)
        assert service.tick() == 1
        lease = session.claim()
        payload = unpack(lease.results[0])
        assert payload["review"]["entry"] == SECOND
        assert payload["proposals"][0]["prompt"]["entry"] == FIRST
        session.receive(lease, session.worker.advance(lease))
        drain_checks(session)
        rows = {r["entry"]: r for data, in session.db.execute("SELECT data FROM comparison_log")
                if (r := unpack(data))["scope"] == "published"}
        assert rows[SECOND]["evidence"]["published"] == 41
        rejected = rows[FIRST]
        if missing:
            assert rejected["status"] == "unavailable"
            assert rejected["evidence"]["disposition"] == "inconclusive"
            assert rejected["evidence"]["detail"]
        else:
            assert rejected["evidence"]["published"] == 42
            assert rejected["evidence"]["first_difference"]["original"]["index"] == "41"
        if operation == "simplify":
            staged, = session.db.execute("SELECT data FROM review_history").fetchone()
            assert unpack(staged)["staged"]["structure"] == ADD
        else:
            assert session.db.execute("SELECT DISTINCT structure FROM current_support").fetchall() == [(ADD,)]


@pytest.mark.parametrize("suffix", [[(200001, 200001)], None])
def test_activated_prefix_does_not_spend_old_extra_fuel_on_new_positions(catalog, tmp_path, suffix):
    from fixtures.publication import EXPENSIVE

    # The base prefix schedule permits 64M at ordinal 40. Only an explicit
    # extra tier may cover index 200000 with 256M, both before and after import.
    expensive = EXPENSIVE.replace("(lt $index (param.get p0)) (int 0) $index",
                                  "(eq $index (param.get p0)) $index (int 0)").replace(
        "(lt $index (param.get p0)) $index (get $b0)", "(eq $index (param.get p0)) (get $b0) $index")
    rows = [(i, i) for i in range(40)] + [(200000, 200000)]
    old = catalog({FIRST: rows}, revision="old")
    new = catalog({FIRST: rows + suffix if suffix else rows[:-1]}, name="new", revision="new")
    target = tmp_path / "imported"
    with CurrentArchive(old, tmp_path / "old") as before, CurrentArchive(new, target, epoch=2) as after:
        batch = matching.FittedBatch(before.index, before.snapshot, rules=[], policy=before.configuration["policy"])
        batch.register(run="fuel", cursor=3, entry=FIRST, origin=attribution.origin("model"), model_version=0,
                       solver="fast", policy="fit", rng_ref="fuel", structure=expensive, assignment=["200000"])
        group, = open_groups(batch)
        assert group.advance(128)["complete"]
        checks = before.worker.verifier.start(group, escalating=True, allowance=1).advance(60)["checks"]
        assert checks[FIRST]["eligible"] and len(checks[FIRST]["retries"][0]["attempts"]) == 3
        before.publisher.publish(publication.prepare(group, checks))
        report = activate(before, after, 0, previous=before.worker.verifier.reader)
        assert report["compatible_prefix_pairs"] == 40
        service = review.Service(after)
        review_request(service, operation="qualify")
        assert service.tick() == 1
        drain_checks(after)
        assert service.report("test")["blocked"] == int(bool(suffix))
        save(after)
    with CurrentArchive(new, target) as resumed:
        service = review.Service(resumed)
        if suffix:
            assert not resumed.entry_ids
            assert resumed.retry(extra_tiers=1) == 1
            drain_checks(resumed)
        service.tick()
        verdict, = resumed.publisher.training().support.values()
        receipt = resumed.publisher.verdict(verdict)["check"]
        assert receipt["matched"] == (42 if suffix else 40)
        assert receipt.get("allowance", 0) == int(bool(suffix))
        assert receipt["retries"] == (checks[FIRST]["retries"] if suffix else [])
        assert service.report("test")["completed"] == 1


def test_activation_restores_unscheduled_original_repair_once(catalog, tmp_path, monkeypatch):
    from oeis_learn.run import Run

    root = catalog({FIRST: [(n, n) for n in range(49)]})
    source, destination = tmp_path / "source", tmp_path / "destination"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if structure == ADD and "add-zero" in rules:
            result["structure"] = "(program (return (int 0)))"
        return json.dumps(result)

    with Run(root, source, "cpu", seed=10, maintenance="off", guard_rewrites=True,
             fast_workers=1, solver_workers=1, check_workers=1) as run:
        session = run.archive
        fill(session, [(8, ADD)], rules=session.rules)
        with monkeypatch.context() as patch:
            patch.setattr(_native, "normalize", faulty)
            session.enqueue([dict(run="new", cursor=13, entry=FIRST, origin=attribution.origin("model"),
                                  model_version=0, solver="fast", policy="fit", rng_ref="new/13",
                                  structure=ADD, assignment=[])])
            drain_checks(session)
        list(session.deliveries())
        session.refresh()
        assert not session.ledger.pending()
        assert session.db.execute("SELECT completed FROM original_rechecks").fetchall() == [(0,)]
        # Prior completed repairs can occupy multiple enrollment pages.
        session.db.execute("UPDATE original_rechecks SET rowid=?", (review.ENROLL_PAGE + 1,))
        session.db.executemany("""INSERT INTO original_rechecks(rowid,proposal,witness,data,completed)
            SELECT ?,?,witness,data,1 FROM original_rechecks WHERE NOT completed""",
            ((n, f"prior-{n}") for n in range(1, review.ENROLL_PAGE + 1)))
    preview = migration.migrate(source, root, destination, stage=tmp_path/"stage")
    assert not preview["pending"]["blockers"]
    assert preview["expected"]["pending"] == 1
    applied = migration.migrate(source, root, destination, preview["digest"], stage=tmp_path/"stage")
    assert applied["reconciled"] == preview["expected"]
    with CurrentArchive(root, destination) as activated:
        assert activated.saved["summary"]["maintenance"]["mode"] == "off"
        service = review.Service(activated)
        service.tick()
        assert activated.ledger.pending() == 1
        drain_checks(activated)
        service.tick()
        assert service.report(review.REPAIRS)["completed"] == 1
        review.checkpoint(activated)
    with CurrentArchive(root, destination) as resumed:
        service = review.Service(resumed)
        assert service.tick() == 0 and not resumed.ledger.pending()
        assert resumed.db.execute("SELECT id FROM review_jobs").fetchall() == [(review.REPAIRS,)]
        assert not resumed.db.execute("SELECT 1 FROM original_rechecks WHERE NOT completed").fetchone()
        assert resumed.db.execute("SELECT count(*) FROM review_history").fetchone() == (1,)


@pytest.mark.parametrize("restore_damaged_file", [False, True])
def test_finite_scope_follows_ancestry_after_intervening_save(catalog, tmp_path, restore_damaged_file):
    root = catalog({k: [(n, n) for n in range(25)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as original:
        add(original, "one")
        save(original)
        add(original, "two", SECOND)
        save(original)
        request = review.command("start", state, catalog=root, operation="qualify")
        pin, _ = original.points.record()
    image = state / "recovery" / pin["work"]
    original_bytes = image.read_bytes()
    image.write_bytes(b"damaged second generation")
    with CurrentArchive(root, state) as restored:
        assert restored.generation == 1
        add(restored, "replacement", SECOND)
        save(restored)
        assert restored.generation == 3
    if restore_damaged_file:
        image.write_bytes(original_bytes)
    with CurrentArchive(root, state) as branched:
        service = review.Service(branched)
        assert not service.tick() and not branched.ledger.pending()
        report = service.report(request["id"])
        assert report["state"] == "unavailable" and report["waiting"] == "generation"
        assert report["input_generation"] == 2 and report["input_digest"] == request["input_digest"]
        assert not branched.db.execute("SELECT * FROM review_items").fetchone()


def test_partial_enrollment_validates_lineage_and_skips_new_rows(catalog, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "ENROLL_PAGE", 1)
    root = catalog({k: [(n, n) for n in range(25)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as original:
        add(original, "one")
        add(original, "two", SECOND)
        save(original)
        request = review.command("start", state, catalog=root, operation="qualify")
        service = review.Service(original)
        assert service.tick() == 1 and service.scanning
        add(original, "replacement", SECOND)
        save(original)
        save(original)
    with CurrentArchive(root, state) as resumed:
        service = review.Service(resumed)
        for _ in range(6):
            service.tick()
            drain_checks(resumed)
        report = service.report(request["id"])
        assert report["state"] == "complete" and report["completed"] == 2
        assert {s for s, in resumed.db.execute("SELECT source FROM review_items")} == {"one", "two"}


def test_attestations_share_originals_across_two_activations(catalog, tmp_path, monkeypatch):
    entries = [f"A{n:06}" for n in range(1, 70)]
    root = catalog({entry: [(n, n) for n in range(41)] for entry in entries})
    with (CurrentArchive(root, tmp_path / "old") as old,
          CurrentArchive(root, tmp_path / "current", epoch=2) as current,
          CurrentArchive(root, tmp_path / "new", epoch=3) as new):
        # These two historical evaluations have different policies and
        # origins, then converge to the same independently attested binding.
        fill(old, [(8, ADD), (12, INDEX)], rules=["add-zero"], entries=entries[:-1])
        fill(old, [(14, INDEX)], entries=entries[-1:])
        assert old.db.execute("SELECT repeats FROM discovery_totals").fetchone() == (len(entries)-1,)

        def no_execution(*args, **kwargs):
            pytest.fail("attestation prepared a new guest runtime")

        for before, after in ((old, current), (current, new)):
            if before is current:
                def no_reopen(*args, **kwargs):
                    pytest.fail("reopened all origins to read one attested receipt")

                monkeypatch.setattr(before.publisher, "verdict", no_reopen)
            with monkeypatch.context() as guard:
                guard.setattr(_native.CatalogIndex, "start", no_execution)
                report = activate(before, after, 22)
            assert report["events"] == 2 * len(entries) - 1
            assert after.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (3,)
            assert after.db.execute("SELECT count(*) FROM selection_history").fetchone() == (3,)
            assert after.db.execute("SELECT count(*) FROM proposal_keys").fetchone() == (3,)
            assert after.db.execute("SELECT repeats FROM discovery_totals").fetchone() == (0,)
            assert not [event for event in membership_events(after.publisher.db) if event["kind"] == "repeat"]
            for entry, verdict in after.db.execute("SELECT entry,verdict FROM current_support"):
                proof = after.publisher.verdict(verdict)
                expected = {14} if entry == entries[-1] else {8, 12}
                assert {p["model_version"] for p in proof["proposals"]} == expected
                assert proof["supporting_proposal"]["model_version"] in expected
                assert all(p["prompt"]["entry"] == FIRST for p in proof["proposals"])
            rows = list(review.sources(after.db, "both"))
            assert len(rows) == report["events"]
            assert all(state == "reusable" for _, _, state in rows)
        fill(new, [(18, INDEX)], entries=entries)
        assert new.db.execute("SELECT repeats FROM discovery_totals").fetchone() == (len(entries),)
        assert sum(event["kind"] == "repeat" for event in membership_events(new.publisher.db)) == len(entries)


def test_priority_and_residual_rotation_span_pages_and_restart(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(41)], SECOND: [(n, n) for n in range(1700)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        for number in range(review.ENROLL_PAGE):
            add(session, f"a{number:03}")
        add(session, "long", SECOND)
        session.db.execute("""UPDATE historical_audits SET reason='legacy_cap',matched=100,
            data=json_set(data,'$.coverage.count',1700) WHERE id='long'""")
        assert next(review.sources(session.db, "qualify")) == ("long", SECOND, "pending")
        service = review.Service(session)
        review_request(service, operation="qualify", workers=1)
        assert service.tick() == 1
        assert session.db.execute("SELECT count(*) FROM review_items").fetchone() == (review.ENROLL_PAGE,)
        lease = session.claim()
        assert unpack(lease.results[0])["review"]["entry"] == SECOND
        assert session.claim() is None
        session.receive(lease, session.worker.advance(lease))
        save(session)
    with CurrentArchive(root, state) as session:
        service = review.Service(session)
        seen = []
        for _ in range(7):
            service.tick()
            lease = session.claim()
            assert lease is not None and session.claim() is None
            assert session.ledger.pending() <= 2
            seen.append(unpack(lease.results[0])["review"]["source"])
            session.receive(lease, session.worker.advance(lease))
        assert seen[:2] == ["a000", "long"]
        assert seen.count("long") >= 2 and "a001" in seen
        assert service.report("test")["completed"] > 0
        assert service.report("test")["remaining"] > 0


def test_vanished_attempt_prompt_cannot_approve_rewrite(catalog, tmp_path):
    root = catalog({FIRST: [(n, n + 1) for n in range(42)], SECOND: [(n, n) for n in range(41)]})
    after = catalog({SECOND: [(n, n) for n in range(41)]}, name="after", revision="without-first")
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(after, tmp_path / "new", epoch=2) as new:
        fill(old, [(8, ADD)], entries=(SECOND,))
        activate(old, new, 8)
        verdict, = new.publisher.training().support.values()
        support = new.publisher.verdict(verdict)["supporting_proposal"]
        assert support["origin"]["attempted_entry"] == FIRST
        assert support["origin"]["route"] == attribution.CROSS
        service = review.Service(new)
        review_request(service)
        service.tick()
        drain_checks(new)
        row, = new.db.execute("SELECT data FROM comparison_log WHERE key IN "
                              "(SELECT key FROM comparison_links WHERE entry=?)", (FIRST,)).fetchone()
        assert unpack(row)["status"] == "unavailable"
        assert new.db.execute("SELECT DISTINCT structure FROM current_support").fetchall() == [(ADD,)]


def test_rotation_skips_current_alternatives_before_more_slices(catalog, tmp_path):
    root = catalog({entry: [(n, n) for n in range(43)] for entry in (FIRST, SECOND)})
    with CurrentArchive(root, tmp_path / "state") as session:
        fill(session, [(n, INDEX) for n in range(1, 4)], entries=(FIRST, SECOND))
        service = review.Service(session)
        review_request(service)
        assert service.tick() == 1
        first = session.claim()
        assert unpack(first.results[0])["review"]["entry"] == FIRST
        session.receive(first, session.worker.advance(first))
        second = session.claim()
        assert unpack(second.results[0])["review"]["entry"] == SECOND
        session.receive(second, session.worker.advance(second))
        third = session.claim()
        assert third.work_id == first.work_id


def test_partial_enrollment_stops_when_saved_input_is_lost(catalog, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "ENROLL_PAGE", 1)
    root = catalog({k: [(n, n) for n in range(25)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as original:
        add(original, "one")
        add(original, "two", SECOND)
        save(original)
        pin, _ = original.points.record()
        job = review.command("start", state, catalog=root, operation="qualify")["id"]
        service = review.Service(original)
        assert service.tick() == 1 and service.scanning
        save(original)
    (state / "recovery" / pin["work"]).write_bytes(b"unavailable scope")
    with CurrentArchive(root, state) as resumed:
        service = review.Service(resumed)
        assert not service.tick() and resumed.claim() is None
        assert service.report(job)["waiting"] == "generation"
        assert resumed.db.execute("SELECT source FROM review_items").fetchall() == [("one",)]
        review.command("cancel", state, identity=job)
        service.tick()
        assert not resumed.ledger.pending()


def test_cancel_prevents_claiming_another_batch_behind_busy_worker(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.workers import Workers

    entries = [FIRST, SECOND, "A000003"]
    root = catalog({e: [(n, n) for n in range(41)] for e in entries})
    with CurrentArchive(root, tmp_path / "state") as session, closing(
            Workers(str(root), fast_workers=1, solver_workers=1, check_workers=1)) as pool:
        for entry in entries:
            add(session, entry, entry)
        service = review.Service(session)
        review_request(service, operation="qualify", workers=3)
        assert service.tick() == 3
        session.dispatch_training(pool, 1)
        session.dispatch_training(pool, 1)
        assert session.stats()["leased"] == 1 and session.stats()["ready"] == 2
        review.command("cancel", session.root, identity="test")
        service.tick()
        assert session.ledger.pending() == 1
        while pool.depth():
            for stage, job, result, error in pool.poll(0.1):
                assert stage == "evaluation" and not error
                session.complete(job, result, error)
        assert not session.ledger.pending()
        assert not session.publisher.training().entry_ids


@pytest.mark.parametrize("limit", ["count", "bytes"])
def test_resumed_review_reacquires_global_capacity_before_dispatch(catalog, tmp_path, limit):
    root = catalog({FIRST: [(i, i) for i in range(27)]})
    with CurrentArchive(root, tmp_path / "state") as session:
        add(session, "one")
        service = review.Service(session)
        review_request(service, operation="qualify")
        service.tick()
        ledger = session.ledger
        charge = ledger.stats()["active_bytes"]
        assert charge > 0
        review.command("pause", session.root, identity="test")
        service.tick()
        assert ledger.stats()["active_bytes"] == 0
        if limit == "count":
            ledger.max_pending = 1
        else:
            ledger.max_bytes = charge
        ledger.submit("fresh", b"training", [(0, 1)])
        review.command("resume", session.root, identity="test")
        service.tick()
        assert ledger.stats()["runnable"] == 1
        assert service.report("test")["waiting"] == "queue"
        fresh = ledger.claim("training", review=True)
        assert fresh.work_id == "fresh"
        ledger.finish(fresh)
        check = session.claim("review")
        assert check and check.queue == "maintenance"
        assert ledger.stats()["active_bytes"] == charge


def test_review_rejects_mailbox_extending_a_committed_watermark(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(23)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "one")
        save(session)
        pin, _ = session.points.record()
        inputs = review.preview(state, root, "qualify")
        add(session, "later")
        # The separately writable mailbox is not authoritative. Even a
        # consistent digest must name the actual cut in the committed image.
        identity = review.review_identity(session.configuration, session.publisher.epoch, "qualify")
        inputs["through"] = review.watermark(session.db)
        inputs["digest"] = review.address(review.encode(
            [pin["work"], pin["generation"], identity, inputs["through"]]))
        service = review.Service(session)
        review.request(service.inbox, "invalid", root, inputs["snapshot"], "qualify", "once",
                       1, 1 << 20, inputs=inputs)
        assert service.tick() == 0
        assert service.report("invalid")["waiting"] == "generation"
        assert not session.db.execute("SELECT 1 FROM review_items").fetchone()
        assert not session.ledger.pending()


def test_cancel_shared_partial_fanout_after_restart(catalog, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "ENROLL_PAGE", 1)
    root = catalog({k: [(n, n) for n in range(41)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        fill(session, [(2, INDEX), (3, INDEX)], entries=(FIRST, SECOND))
        save(session)
        jobs = [review.command("start", state, catalog=root, operation="both")["id"] for _ in range(2)]
        service = review.Service(session)
        assert service.tick() == 1
        (cursor,) = session.db.execute("SELECT cursor FROM review_scans WHERE id=?", (jobs[1],)).fetchone()
        assert json.loads(cursor)[-1] > 0
        save(session)
    with CurrentArchive(root, state) as session:
        service = review.Service(session)
        review.command("cancel", state, identity=jobs[0])
        fill(session, [(4, INDEX)], entries=(FIRST, SECOND))
        for _ in range(15):
            service.tick()
            drain_checks(session)
            if service.report(jobs[1])["state"] == "complete":
                break
        assert service.report(jobs[0])["state"] == "canceled"
        assert service.report(jobs[1])["completed"] == 4
        assert session.db.execute("SELECT count(DISTINCT source) FROM review_history").fetchone() == (4,)
        assert not session.ledger.pending()


def test_interrupted_repair_excludes_later_suspensions_with_review_off(catalog, tmp_path):
    from fixtures.drivers import FittedReplay

    root = catalog({FIRST: [(i, i) for i in range(32)]})
    state = tmp_path / "state"
    with FittedReplay(root, state, max_pending=1, slice_limit=1) as session:
        service, settings = review.configure(session, None, "off", None, None)
        assert settings["mode"] == "off" and not service.tick()
        for cursor in (1, 2):
            session.enqueue([dict(run="check", cursor=cursor, entry=FIRST, origin=attribution.origin("model"),
                                  model_version=0, solver="fast", policy="fit", rng_ref=f"r/{cursor}",
                                  structure=INDEX, assignment=[])])
            for _ in range(2):
                session._failed(session.claim(), "worker_failure")
        assert session.retry(extra_tiers=1) == 2
        assert session.stats()["pending_repairs"] == 1
        session.save({})
    with FittedReplay(root, state, max_pending=1, slice_limit=1, restore=True) as session:
        for _ in range(2):
            session._failed(session.claim(), "worker_failure")
        assert session.stats()["work_reactivated"] == 2
        assert session.claim() is None and not session.stats()["pending_repairs"]
        assert session.stats()["parked"] == 2


def test_required_audit_survives_restart_with_maintenance_off(catalog, tmp_path, monkeypatch):
    from fixtures.drivers import FittedReplay

    root = catalog({FIRST: [(i, i) for i in range(42)], SECOND: [(i, i) for i in range(100, 142)]})
    state = tmp_path / "state"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if structure == ADD and "add-zero" in rules:
            result["structure"] = "(program (return (select (lt $index (param.get p0)) $index (int 0))))"
            result["assignment"] = ["100"]
        return json.dumps(result)

    monkeypatch.setattr(_native, "normalize", faulty)
    with FittedReplay(root, state, slice_limit=5) as session:
        _, settings = review.configure(session, None, "off", None, None)
        previous = json.loads(faulty(ADD, ["add-zero"], []))
        warm = session.index.start(previous["structure"], previous["assignment"],
            _native.frozen_package(previous["structure"], previous["assignment"]), [FIRST],
            policy=json.dumps([session.snapshot["snapshot"], session.configuration["policy"],
                               session.rules, session.snapshot["split"]], separators=(",", ":")))
        assert json.loads(warm.advance(100))["survivors"] == [FIRST]
        session.enqueue([dict(run="live", cursor=0, entry=FIRST, origin=attribution.origin("model"),
                              model_version=1, solver="fast", policy="sample", rng_ref="seed/0",
                              structure=ADD, assignment=[])])
        while not session.stats()["original_successors"]:
            assert advance_check(session)
        assert session.stats()["pending_audits"] == 1
        session.save(dict(maintenance=settings))
    with FittedReplay(root, state, slice_limit=5, restore=True) as session:
        service, settings = review.configure(session, session.saved, None, None, None)
        assert settings["mode"] == "off" and not service.tick()
        drain_checks(session)
        assert session.stats()["original_successors"] == session.stats()["audits_finished"] == 1
        assert not session.stats()["pending_audits"]
        assert "add-zero" not in session.rules
        assert len(list(session.deliveries())) == 1


def test_earlier_scan_resumes_ranked_audits_without_guessing_an_original(catalog, tmp_path):
    root = catalog({FIRST: [(i, i) for i in range(31)]})
    with CurrentArchive(root, tmp_path / "state") as session:
        for name in ("one", "two", "three"):
            add(session, name)
        service = review.Service(session)
        job = "prior-scan"
        review_request(service, job, operation="qualify")
        db = session.db
        assert service._input("current/verdict-only") is None
        row = service.inbox.execute("SELECT * FROM requests WHERE id=?", (job,)).fetchone()
        identity = review.review_identity(session.configuration, session.publisher.epoch, "qualify")
        db.execute("INSERT INTO review_jobs VALUES(?,?,'running')", (job, identity))
        db.execute("""INSERT INTO review_scans(id,generation,digest,through,cursor,previous,next_number)
                   VALUES(?,0,'scope','[3, 0, 0, 0]','[1, 0, 0, 0, 0]','[0, 0, 0, 0]',1)""", (job,))
        db.execute("INSERT INTO review_items VALUES(?,0,'one',?,?,'queued',NULL,0)",
                   (job, FIRST, review.address(review.encode([identity, "one"]))))
        with review.publication_transaction(db):
            service.enroll(row)
        assert db.execute("SELECT source FROM review_items WHERE id=? ORDER BY source", (job,)).fetchall() == [
            ("one",), ("three",), ("two",)]
        assert db.execute("SELECT cursor FROM review_scans WHERE id=?", (job,)).fetchone() == (None,)


def test_review_cursor_and_unicode_receipts_rollback_together(catalog, tmp_path):
    import sqlite3

    root = catalog({FIRST: [(i, i) for i in range(31)]})
    with CurrentArchive(root, tmp_path / "state") as session:
        source = 'input-🏔-"Ω"\x7f'
        add(session, source)
        service = review.Service(session)
        review_request(service, operation="qualify")
        session.db.execute("""CREATE TEMP TRIGGER stop_enrollment BEFORE INSERT ON review_scans BEGIN
                            SELECT raise(ABORT,'interrupt review cursor'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="interrupt review cursor"):
            service.tick()
        for table in ("review_jobs", "review_scans", "review_items", "review_totals"):
            assert session.db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        session.db.execute("DROP TRIGGER stop_enrollment")
        assert service.tick() == 1
        identity = review.review_identity(session.configuration, session.publisher.epoch, "qualify")
        assert session.db.execute("SELECT receipt FROM review_items").fetchone() == (
            review.address(review.encode([identity, source])),)
        # A changed operator envelope cannot repurpose a queued lease.
        service.inbox.execute("UPDATE requests SET operation='simplify' WHERE id='test'")
        with pytest.raises(ValueError, match="policy epoch"):
            session.claim()
        assert session.db.execute("SELECT state FROM work_items").fetchone() == ("ready",)


def test_native_review_cursor_counts_ineligible_links_in_each_direction(catalog, tmp_path):
    root = catalog({k: [(n, n) for n in range(41)] for k in (FIRST, SECOND)})
    with CurrentArchive(root, tmp_path / "state") as session:
        db = session.db
        fill(session, [(2, INDEX), (3, INDEX)], entries=(FIRST, SECOND))
        cut = review.watermark(db)
        origins = [p for p, in db.execute("SELECT id FROM fitted_proposals ORDER BY rowid")]
        verdicts = [v for v, in db.execute("SELECT id FROM recipient_verdicts ORDER BY rowid")]
        db.execute("INSERT INTO revoked_proposals VALUES(?,'withdrawn')", (origins[0],))
        page, cursor = _native.review_page(db, "both", review.EMPTY, cut, 1, None)
        assert page == [] and cursor[-1] > 0
        fill(session, [(4, INDEX)], entries=(FIRST, SECOND))
        # The old cut excludes the late proposal even when resuming inside
        # the fan-out. Only the reverse pass can visit that new origin.
        seen = []
        for _ in range(10):
            page, cursor = _native.review_page(db, "both", review.EMPTY, cut, 1, cursor)
            seen.extend(source for source, _, _ in page)
            if cursor is None:
                break
        assert cursor is None
        assert seen == [f"current/{v}/{origins[1]}" for v in verdicts]
        late, = db.execute("SELECT id FROM fitted_proposals ORDER BY rowid DESC LIMIT 1").fetchone()
        assert [s for s, _, _ in review.sources(db, "both", cut)] == [
            f"current/{v}/{late}" for v in verdicts]


@pytest.mark.parametrize("failure", [PermissionError, OSError, review.RecoveryUnavailable])
def test_review_scope_probe_can_retry_after_transient_failure(catalog, tmp_path, monkeypatch, failure):
    root = catalog({FIRST: [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add(session, "retry")
        save(session)
        job = review.command("start", state, catalog=root, operation="qualify")["id"]
        service = review.Service(session)

        def unavailable(*args, **kwargs):
            raise failure("temporary input failure")

        with monkeypatch.context() as patch:
            patch.setattr(session.points, "_select", unavailable)
            with pytest.raises(failure, match="temporary input failure"):
                service.tick()
        assert not session.db.execute("SELECT 1 FROM review_scans WHERE id=?", (job,)).fetchone()
        assert not session.ledger.pending()
        assert service.tick() == 1
        drain_checks(session)
        service.tick()
        assert service.report(job)["completed"] == 1

@pytest.mark.parametrize("operation", ["qualify", "both"])
def test_review_range_with_gaps_sorts_once_per_cut_and_resumes(tmp_path, operation):
    from contextlib import closing

    path = tmp_path / "audit.sqlite"
    with closing(_native.Store(path)) as db:
        publication.Publisher(db, "a"*64, epoch=4)
        create_history(db)
        rows = []
        for i in range(150):
            key = f"id{149-i:03d}"
            event = (i*2+1, key, f"A{i%3:06d}", int(i % 5 == 0),
                     "pending" if i % 4 else "reusable", "cap" if i % 2 else "extension")
            rows.append(event)
            db.execute("""INSERT INTO historical_audits(rowid,id,entry,representative,status,reason,matched,data)
                       VALUES(?,?,?,?,?,?,0,'{"history":{"original":1}}')""", event)
        review.index_history(db)

    def expected(start, end):
        from collections import defaultdict
        groups = defaultdict(list)
        for n, key, entry, first, status, _ in rows:
            if start < n <= end and (operation != "qualify" or status != "reusable"):
                groups[entry].append((-first, key))
        return [key for _, _, key in sorted((i, entry, key) for entry, group in groups.items()
                                            for i, (_, key) in enumerate(sorted(group)))]

    for start, end in [(0, 299), (5, 285)]:
        previous, through = [start, 0, 0, 0], [end, 0, 0, 0]
        result, cursor = [], None
        for steps in (1, 10, 100, 100):
            with closing(_native.Store(path, readonly=True, immutable=True)) as db:
                db.trace(True)
                for _ in range(steps):
                    page, cursor = _native.review_page(db, operation, previous, through, 1, cursor)
                    result.extend(key for key, *_ in page)
                    if cursor is None:
                        break
                queries = db.trace(False)
                sorts = sum("partition by entry" in q.lower() for q in queries)
                assert sorts <= (1 if start else 0)
                pages, = db.execute("PRAGMA temp.page_count").fetchone()
                assert pages < 100
            if cursor is None:
                break
        assert cursor is None and result == expected(start, end)
