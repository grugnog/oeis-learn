"""Operator scopes, linked proofs, durable review progress and withdrawal races."""

import json
from types import SimpleNamespace

import pytest

from oeis_learn import _native, attribution, matching, migration, publication, review
from oeis_learn.evaluation import CurrentArchive, unpack

INDEX = "(program (return $index))"
ADD = "(program (return (add $index (int 0))))"
FIRST = "A000001"
SECOND = "A000002"


def add(session, identity, entry=FIRST, *, structure=INDEX, missing=False, model_version=12):
    if not review.exists(session.db, "historical_audits"):
        migration.create_history(session.db)
    binding = dict(structure=structure, assignment=[], executable=json.loads(_native.frozen_package(structure, [])))
    data = dict(binding=binding, history=None if missing else dict(original=binding),
                origin=attribution.origin("independent"), model_version=model_version)
    session.db.execute("INSERT INTO historical_audits VALUES(?,1,?,1,'pending','cap',0,10001,?,NULL)",
                       (identity, entry, json.dumps(data)))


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
    group, = batch.start()
    while not group.advance(128)["complete"]:
        pass
    group.recipients = entries
    checks = session.worker.verifier.start(group, escalating=True).advance(500)["checks"]
    return session.publisher.publish(publication.prepare(group, checks, epoch=session.publisher.epoch))


def test_every_original_and_its_provenance_survive_reattestation(catalog, tmp_path):
    root = catalog({FIRST: [(n, n) for n in range(41)]})
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(root, tmp_path / "new", epoch=2) as new:
        fill(old, [(8, ADD), (12, INDEX)], rules=["add-zero"])
        source = SimpleNamespace(db=old.db, publisher=old.publisher, receipt={"model_version": 71})
        report = migration._rebuild(source, new, new.worker.verifier.reader)
        assert report["events"] == 2
        rows = [json.loads(raw) for raw, in new.db.execute("SELECT data FROM historical_audits")]
        assert {(a["history"]["original"]["structure"], a["attempt"]["model_version"]) for a in rows} == {
            (ADD, 8), (INDEX, 12)}
        assert len(new.publisher.training().support) == 1
        assert len(list(migration._active_events(SimpleNamespace(db=new.db, publisher=new.publisher)))) == 2
        service = review.Service(new)
        new.rules = ()
        review_request(service, workers=2)
        service.tick()
        new.drain()
        service.tick()
        assert service.report("test")["completed"] == 2
        assert len(new.publisher.training().support) == 2
        proposals = [json.loads(data) for data, in new.db.execute("SELECT data FROM fitted_proposals")]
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
        late = session.execute(lease)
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
        session.drain()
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
        assert session.step()
        save(session)
    with CurrentArchive(root, state) as session:
        service = review.Service(session)
        review.command("cancel", state, identity="once")
        service.tick()
        session.drain()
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
        session.receive(first, session.execute(first))
        used, = session.db.execute("SELECT reserved FROM review_items WHERE work=?", (first.work_id,)).fetchone()
        assert used == sum(map(len, session.ledger.get(first.work_id).results))
        review.command("resume", state, identity="test", budget=1)
        assert session.claim() is None
        assert service.report("test")["waiting"] == "space"
        review.command("resume", state, identity="test", budget=used - 1)
        other = session.claim()
        assert other and other.work_id != first.work_id
        session.receive(other, session.execute(other))
        review.command("resume", state, identity="test", budget=1 << 20)
        session.drain()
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
        session.drain()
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
    counts = dict(current=True, fast_workers=1, solver_workers=1, check_workers=1)
    with Run(old, source, "cpu", seed=400, **counts) as run:
        fill(run.archive, [(1, INDEX)], entries=(a, b, c, d))
        run.archive.refresh()
        score = dict(exact=1, match_mask=[True] + 19 * [False], errors=[0.] + 19 * [1.],
                     mean_error=19/20, error_ratio=["19", "20"])
        for entry in (same, changed):
            retained.remember(run.parents, entry, dict(structure=INDEX, assignment=[]),
                              score, attribution.origin("model"))
            run.counts.update([(entry, 1)])
    preview = migration.migrate(source, new, dest, previous_catalog=old)
    assert preview["historical"]["compatible_prefix_pairs"] == 60 + 35 + 55
    assert preview["historical"]["extensions"] == 1
    assert preview["pending"]["dropped_parents"] == 1
    assert not preview["pending"]["blockers"]
    with pytest.raises(ValueError, match="predecessor"):
        migration.migrate(source, new, dest, previous_catalog=new)
    migration.migrate(source, new, dest, preview["digest"], previous_catalog=old)
    with CurrentArchive(new, dest) as run:
        assert run.saved["bundle"]["best_visible"] == {same: 1}
        assert dict(run.db.execute("SELECT entry,prefix FROM historical_audits")) == {a: 60, b: 35, c: 0, d: 55}
        service = review.Service(run)
        review_request(service, operation="qualify", workers=4)
        assert service.tick() == 4
        assert run.step()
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
        session.drain()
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
            resumed.drain()
            service.tick()
            assert service.report("test")["completed"] == 1
            assert resumed.publisher.training().entry_ids == [FIRST, SECOND]
            receipts, = resumed.db.execute("SELECT data FROM review_history").fetchone()
            assert sorted(unpack(receipts)) == [FIRST, SECOND]
        assert resumed.ledger.pending() == 0
        assert resumed.db.execute("SELECT count(*) FROM membership_events WHERE kind='repeat'").fetchone() == (0,)


def test_quarantine_survives_reattestation_and_activation_without_opt_in(catalog, tmp_path, monkeypatch):
    from oeis_learn import rewrite_failures

    def rebuild(old, new):
        source = SimpleNamespace(db=old.db, publisher=old.publisher, receipt={"model_version": 61})
        rewrite_failures.inherit_quarantine(source, new)
        return migration._rebuild(source, new, new.worker.verifier.reader)

    root = catalog({FIRST: [(n, n) for n in range(49)]})
    earlier = tmp_path / "current"
    target = tmp_path / "activated"
    with CurrentArchive(root, tmp_path / "old") as old, CurrentArchive(root, earlier, epoch=2) as current:
        fill(old, [(8, ADD), (12, INDEX)], rules=current.rules)
        assert rebuild(old, current)["classification"] == {"reusable": 2}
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
        current.drain()
        assert "add-zero" not in current.rules
        assert independent in current.publisher.training().support.values()
        affected, = rewrite_failures.affected_records(current.db)
        assert affected["original"]["structure"] == ADD
        current.refresh()
        donor = current.donor_parent(FIRST, INDEX)
        assert donor["proposal"] != affected["proposal"] and not donor["refit"]
        save(current)
    with CurrentArchive(root, earlier) as current, CurrentArchive(root, target, epoch=3) as activated:
        assert "add-zero" not in current.rules
        assert rebuild(current, activated)["quarantined"] == 1
        assert "add-zero" not in activated.rules
        assert list(review.sources(activated.db, "qualify"))[0][-1] == "unavailable"
        service = review.Service(activated)
        assert service.tick() == 1
        lease = activated.claim()
        request = unpack(lease.results[0])
        assert request["review"]["job"] == review.REPAIRS
        assert request["proposals"][0]["rewrite"]["selected"]["structure"] == ADD
        activated.receive(lease, activated.execute(lease))
        activated.drain()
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

    root = catalog({k: [(n, n) for n in range(41)] for k in (FIRST, SECOND)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as current:
        add(current, "one")
        add(current, "two", SECOND)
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
        reply = session.execute(first)
        fill(session, [(51, INDEX)], entries=(SECOND,))
        target = unpack(first.results[0])["review"]
        assert target["universal"] and service.valid(target)
        session.db.execute("UPDATE historical_audits SET data=json_set(data,'$.model_version',62)")
        assert not service.valid(target)
        session.receive(first, reply)
        assert not session.db.execute("SELECT 1 FROM review_history").fetchone()
        assert service.tick() == 1
        second = session.claim()
        proposal, = unpack(second.results[0])["proposals"]
        assert proposal["model_version"] == 62
        session.receive(second, session.execute(second))
        session.drain()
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
            session.drain()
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
        session.db.execute("UPDATE historical_audits SET data=json_set(data,'$.origin.reference',?) WHERE id='one'",
                           (large,))
        service = review.Service(session)
        review_request(service, operation="qualify", budget=12000)
        assert service.tick() == 1
        lease = session.claim()
        assert unpack(lease.results[0])["review"]["source"] == "two"
        session.receive(lease, session.execute(lease))
        session.drain()
        service.tick()
        assert service.report("test")["waiting"] == "space" and service.report("test")["completed"] == 1
        review.command("resume", session.root, identity="test", budget=1 << 20)
        assert service.tick() == 1
        session.drain()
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
        assert session.step()
        lease = session.claim()
        reply = session.execute(lease)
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
