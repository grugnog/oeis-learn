"""Cross-boundary checks for proposals, evidence, migration and saved training state."""

from contextlib import closing
import json
import random

import pytest

from fixtures.admission import proposal
from fixtures.drivers import FittedReplay, advance_check, drain_checks, open_groups
from fixtures.receipts import learning_summary, membership_events
from oeis_learn import _native, attribution, checkpoint_reports, matching, rewrite, state
from oeis_learn.evaluation import CurrentArchive, unpack
from oeis_learn.obligations import WorkLedger, WorkPressure


ENTRY = "A000001"
IDENTITY = "(program (return $index))"
PADDED = "(program (return (add $index (int 0))))"


def test_visible_choice_precedes_guard_even_on_reversed_delivery(catalog, tmp_path, monkeypatch):
    results = []
    for i in range(2):
        root = catalog({ENTRY: [(n, n + int(i and n == 29)) for n in range(40)]}, f"catalog{i}")
        with CurrentArchive(root, tmp_path / f"state{i}") as session:
            session.enqueue([proposal(1, PADDED), proposal(2, "(program (return (int 1)))")])
            a, b = session.claim(), session.claim()
            for lease in ((b, a) if i else (a, b)):
                session.receive(lease, session.worker.advance(lease))
                if i and lease == b:
                    assert not list(session.deliveries())
            deliveries = list(session.deliveries())
            assert [p["cursor"] for rows, _ in deliveries for p in rows] == [1, 2]
            rng = random.Random(711)
            jobs = [(p["rewrite"]["selected"]["structure"], len(p["prompt"]["terms"]),
                     rng.getrandbits(64), False) for rows, _ in deliveries for p in rows]
            results.append(([delta["origins"] for _, delta in deliveries], _native.edits(jobs), rng.getstate()))
            if i:
                compare = rewrite.advance_comparison
                def reject(*args, **kwargs):
                    return dict(compare(*args, **kwargs), accepted=False)
                monkeypatch.setattr(rewrite, "advance_comparison", reject)
            drain_checks(session)
            assert not list(session.deliveries())
            assert session.publisher.training().entry_ids == ([] if i else [ENTRY])
    assert results[0] == results[1]


@pytest.mark.parametrize("shared", [True, False], ids=["screen", "worker"])
def test_duplicate_mid_slice_and_after_cache_eviction(catalog, tmp_path, shared):
    root = catalog({ENTRY: [(n, n) for n in range(50)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as live:
        live.guard_rewrites = False
        live.share_screens = shared
        live.ledger.slice_limit = 6
        live.enqueue([proposal()])
        assert advance_check(live)
        live.enqueue([proposal(2)])
        drain_checks(live)
        assert live.stats()["guest_calls"] == 50
        # Without sharing, fair turns let both checks start before either
        # publishes a verdict. The second walk still reuses every execution.
        assert live.stats()["screen_attachments"] == int(shared)
        assert live.stats()["checked"] == (1 if shared else 2)
        assert live.stats()["pairs"] == (50 if shared else 100)
        assert live.stats()["reused"] == 0
        live.publish({}, {}, lambda: 0)
    for name in ("executions.sqlite", "cache.sqlite"):
        (path / name).unlink(missing_ok=True)
    with CurrentArchive(root, path) as resumed:
        resumed.guard_rewrites = False
        resumed.share_screens = shared
        resumed.enqueue([proposal(3)])
        drain_checks(resumed)
        if shared:
            assert resumed.stats()["guest_calls"] == 50
        else:
            assert resumed.stats()["guest_calls"] <= 70
        assert resumed.stats()["screen_attachments"] == 2 * int(shared)
        assert resumed.stats()["reused"] == int(not shared)
        assert [p["cursor"] for rows, _ in resumed.deliveries() for p in rows] == [1, 2, 3]
        assert sum(e["kind"] == "repeat" for e in membership_events(resumed.publisher.db)) == 2


def test_cold_screen_keeps_zero_hits_gaps_origin_scores_and_hidden_failures(catalog, tmp_path):
    from fixtures.evaluation import evaluate

    hidden, exact, shifted = "A000002", "A000003", "A000004"
    root = catalog({
        ENTRY: [(n, n + (n == 3)) for n in range(40)],
        hidden: [(n, n + (n == 27)) for n in range(40)],
        exact: [(n, n) for n in range(40)],
        shifted: [(n, n+1) for n in range(40)],
    })
    path = tmp_path / "state"

    def check(session, cursor, program, origin, assignment=()):
        package = json.loads(_native.frozen_package(program, list(assignment)))
        expected = evaluate(root, package, [origin])
        drain_checks(session)
        (proposals, visible), = session.deliveries()
        assert [p["cursor"] for p in proposals] == [cursor]
        assert visible["origins"] == expected["origins"]
        assert visible["survivors"] == expected["survivors"]
        assert not session.ledger.pending()
        return visible

    with CurrentArchive(root, path) as session:
        miss = "(program (return (int 0)))"
        session.enqueue([proposal(1, miss)])
        empty = check(session, 1, miss, ENTRY)
        assert empty["survivors"] == []
        assert session.stats()["empty_screens"] == 1 and not session.stats()["failed_fits"]
        assert not session.stats()["new_verdicts"]
        session.ledger.slice_limit = 1
        session.enqueue([proposal(2)])
        assert advance_check(session)
        assert session.ledger.pending() and not list(session.deliveries())
        session.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as resumed:
        assert check(resumed, 2, IDENTITY, ENTRY)["survivors"] == [hidden, exact]
        assert resumed.publisher.training().entry_ids == [exact]
        assert resumed.stats()["new_verdicts"] == 2
        resumed.publish({}, {}, lambda: 0)
    for name in ("executions.sqlite", "cache.sqlite"):
        (path / name).unlink(missing_ok=True)
    with CurrentArchive(root, path) as cold:
        # The earlier survivors do not contain this new origin's score.
        cold.enqueue([proposal(3, entry=shifted)])
        again = check(cold, 3, IDENTITY, shifted)
        assert again["origins"][shifted]["exact"] == 0
        assert again["survivors"] == [hidden, exact] and cold.stats()["new_verdicts"] == 2
        changed = "(program (return (add $index (param.get p0))))"
        for i, offset in enumerate(("1", "2"), 4):
            cold.enqueue([proposal(i, changed, [offset])])
            result = check(cold, i, changed, ENTRY, [offset])
            assert result["survivors"] == ([shifted] if offset == "1" else [])
        assert cold.publisher.training().entry_ids == [exact, shifted]
        # The source proposal is durable. The old ledger retired the visible
        # delivery. Reconstruct the answer from the saved binding and pinned
        # prompt domain. A missing recipient verdict cannot answer this query.
        binding, original = cold.db.execute("""SELECT e.binding,p.data FROM fitted_evaluations e
            JOIN fitted_proposals p ON p.evaluation=e.id WHERE json_extract(p.data,'$.cursor')=1""").fetchone()
        archived = json.loads(binding)
        assert json.loads(original)["structure"] == miss
        restored = evaluate(root, archived["executable"], [ENTRY])
        assert not restored["unresolved"] and restored["survivors"] == []
        assert restored["origins"] == empty["origins"]
        before = cold.stats()["new_verdicts"]
        for cursor, origin, limit in ((6, ENTRY, 256), (7, shifted, 256), (8, ENTRY, 1)):
            cold.ledger.slice_limit = limit
            cold.enqueue([proposal(cursor, miss, entry=origin)])
            result = check(cold, cursor, miss, origin)
            assert not result["survivors"]
            if origin == ENTRY:
                assert result["origins"] == empty["origins"]
            assert cold.stats()["new_verdicts"] == before
        assert not cold.db.execute("SELECT 1 FROM work_gaps LIMIT 1").fetchone()
    other = catalog({ENTRY: [(n, 0) for n in range(40)]}, name="changed", revision="different")
    with CurrentArchive(other, tmp_path / "changed-state") as session:
        session.enqueue([proposal(1, miss)])
        drain_checks(session)
        (_, visible), = session.deliveries()
        assert visible["survivors"] == [ENTRY]


def test_blocked_reserve_and_bounded_failure_retry(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(31)]})
    path = tmp_path / "state"
    with FittedReplay(root, path, max_pending=1, slice_limit=4) as session:
        session.enqueue([proposal()])
        for size in (4, 2, 1):
            lease = session.claim()
            assert lease.limit == size
            session.complete(session.job(lease), None, dict(cause="transport_timeout"))
        assert not session.claim() and not session.ledger.draining()
        session.enqueue([proposal(2, "(program (return (int 1)))")])
        drain_checks(session)
        assert session.stats()["pending_interrupted"] == 1
        session.save({})
    with FittedReplay(root, path, max_pending=1, slice_limit=4, restore=True) as session:
        assert session.retry() == 1
        drain_checks(session)
        assert not session.ledger.pending() and session.publisher.generation == 1
    with closing(_native.Store(":memory:")) as db:
        ledger = WorkLedger(db, max_pending=1, max_bytes=4096)
        for label in ("park", "fresh"):
            ledger.submit(label, b"v1", [(0, 1)], results=(b"x" * 3200 + label.encode(),))
            ledger.yield_work(ledger.claim("worker"), cursor=1, reason="paused")
        assert ledger.stats()["bytes"] <= 2 * ledger.max_bytes
        assert ledger.submit("more", b"v1", [(0, 1)])
        assert ledger.stats()["bytes"] > ledger.max_bytes


def test_growing_successor_rolls_back_to_acknowledged_cursor(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(n, n) for n in range(40)]})
    with FittedReplay(root, tmp_path / "work", slice_limit=4) as session:
        session.enqueue([proposal()])
        assert advance_check(session)
        lease = session.claim()
        with monkeypatch.context() as m:
            def fail(*args, **kwargs):
                raise WorkPressure("full")
            m.setattr(session.ledger, "yield_work", fail)
            session.receive(lease, session.worker.advance(lease))
        after = session.ledger.get(lease.work_id)
        assert after.cursor == lease.cursor and after.results == lease.results and after.limit == 2
        drain_checks(session)
        assert session.publisher.generation == 1


def test_residuals_repair_after_save_and_source_recheck(catalog, tmp_path):
    other = "A000002"
    root = catalog({ENTRY: [(i, i) for i in range(24)], other: [(i, i) for i in range(30)]})
    path = tmp_path / "out"
    source = next(p for p in (root / "git-bfiles").iterdir() if len(p.read_bytes().splitlines()) == 30)
    original = source.read_bytes()
    with FittedReplay(root, path) as session:
        session.enqueue([proposal()])
        advance_check(session)
        lease = session.claim()
        frames = session.worker.advance(lease)
        source.unlink()
        session.receive(lease, frames)
        assert not session.publisher.generation
        drain_checks(session)
        assert session.publisher.training().entry_ids == [ENTRY]
        assert session.stats()["pending_checks"] == session.stats()["pending_unavailable"] == 1
        session.save({})
    source.write_bytes(original)
    with FittedReplay(root, path, restore=True) as resumed:
        assert resumed.retry() == 1
        drain_checks(resumed)
        assert resumed.stats()["pending_checks"] == 0
        assert resumed.publisher.training().entry_ids == [ENTRY, other]


def test_visible_scope_and_numeric_probe_order(catalog, tmp_path):
    wide = "9" * 5000
    values = ["-" + wide, "-19", "-11", "-2", "0", "91", wide]
    assert rewrite.visible_probes(None, {}, [dict(index=i, outcome="value") for i in reversed(values)],
                                  False)["indices"] == values
    root = catalog({ENTRY: [(n, n + 1) for n in range(21)]})
    with FittedReplay(root, tmp_path / "work", slice_limit=6) as session:
        session.enqueue([proposal(1, PADDED)])
        while advance_check(session):
            pass
        log, = session.db.execute("SELECT data FROM comparison_log").fetchone()
        report = unpack(log)
        assert report["scope"] == "visible" and report["evidence"]["disposition"] == "agreement"
        assert session.rewrite_report()["training"]["visible_agreement"] == 1


def test_reconcile_before_restore():
    assert state.reconcile_draws([8, 4, 3], 1) == [1, 1, 1]
    assert state.reconcile_draws([8, 4, 3], 0) == []
    with pytest.raises(ValueError):
        state.reconcile_draws([999], 1)


def test_settled_origin_and_repaired_visible_layout(catalog, tmp_path):
    count = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
             "(return (get $b0)))")
    root = catalog({ENTRY: [(n, n) for n in range(24)], "A000002": [(n, n) for n in range(50000, 50004)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        session.enqueue([proposal(1, count)])
        drain_checks(session)
        assert session.stats()["parked"] == session.stats()["pending_layouts"] == 1
        assert session.db.execute("SELECT count(*) FROM visible_behaviors").fetchone()[0] == 1
        first, = session.deliveries()
        assert first[1]["survivors"] == [ENTRY]
        session.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as resumed:
        assert resumed.retry(extra_tiers=1) == 1
        drain_checks(resumed)
        assert not resumed.ledger.pending()
        delta, = resumed.deliveries()
        assert not delta[1]["origins"] and delta[1]["survivors"] == ["A000002"]
        assert resumed.publisher.generation == 1


def test_source_limits_status_and_withdrawn_replay(catalog, tmp_path, capsys):
    from fixtures.catalog import CatalogEntry
    from oeis_learn import cli
    root = catalog({ENTRY: [(n, n) for n in range(25)],
                    "A000002": CatalogEntry([(n, n) for n in range(25)], source="main"),
                    "A000003": [(n, n) for n in range(10)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as archive:
        archive.enqueue([proposal(1, PADDED)])
        drain_checks(archive)
        archive.refresh()
        archive.publish({}, {}, lambda: 0)
        assert state.saved_status(path, ENTRY)["first_solution"]["origin"]["operation"] == "model"
        args = ["list", "sequences", "--state", str(path), "--category", "full-match"]
        assert cli.main([*args, "--format", "jsonl"]) == 0
        a, b, c = map(json.loads, capsys.readouterr().out.splitlines())
        assert a["qualified"] and a["full_match"]
        assert b["stop_reason"] == "source_limited" and not b["full_match"] and not b["qualified"]
        assert c["stop_reason"] == "source_end" and c["full_match"] and not c["qualified"]
        assert cli.main(args) == 0
        text = capsys.readouterr().out
        assert "main-only" in text and "short-end" in text
        verdict, = archive.view.support.values()
        archive.publisher.publish(withdraw=[verdict])
        archive.refresh()
        archive.publish({}, {}, lambda: 0)
    report = state.saved_status(path, ENTRY)
    assert not report["first_solution"] and not report["audits"]
    assert report["qualifications"][0]["membership"] == "withdrawn"
    replay, = state.replay(root, path, ENTRY)
    assert replay["membership"] == "withdrawn" and replay["outcome"] == "pass"


def test_old_images_and_changed_saves_share_ranges(catalog, tmp_path):
    from oeis_learn.tested import TestedStore
    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as arc:
        arc.db.execute("CREATE TABLE retained(id INTEGER PRIMARY KEY,data BLOB)")
        arc.db.execute("INSERT INTO retained VALUES(1,randomblob(300000))")
        for i in range(5):
            arc.db.execute("INSERT INTO retained VALUES(?,?)", (i+2, b"x"))
            arc.publish({}, {}, lambda: 0)
        for i in range(1, 6):
            with arc.points.publication(i) as (_, reader):
                assert reader.db.execute("SELECT count(*) FROM retained").fetchone()[0] == i+1
        assert sum(p.stat().st_size for p in (arc.points.root/"pages").iterdir()) < 750000
    with closing(TestedStore(tmp_path / "disposable", durable_bytes=1024)) as store:
        for i in range(100):
            store.put("case", i, "data" * 30)
        assert store.db.execute("SELECT bytes FROM cache_size").fetchone()[0] <= 1024


def test_semantic_fallback_and_elapsed_clock(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.run import Run
    from oeis_learn import cli

    now = [100.]
    def clock():
        return now[0]
    import torch
    save = torch.save
    def delayed(*args, **kwargs):
        save(*args, **kwargs)
        now[0] += 11

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    dest = tmp_path / "state"
    options = dict(clock=clock, fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, dest, "cpu", seed=3, **options)) as run:
        now[0] += 7
        with monkeypatch.context() as patch:
            patch.setattr(torch, "save", delayed)
            run.save()
        published = state.saved_status(dest)["discovery_clock"]
        assert published == run.progress()["discovery_clock"]
        assert published["save_stalls"] == 11 and published["active_seconds"] == 18
        # Make a valid commit with an inconsistent cursor. Then one whose
        # learner is unreadable despite matching its new content address.
        saved = run.capture()
        from fixtures.drivers import corrupt_publication
        saved["catalog_order_cursor"] = ("bad", 0, 0)
        corrupt_publication(run, saved, monkeypatch)
        marker = run.archive.points._records()[0]
        record = json.loads(marker.read_bytes())
        record.update(generation=3)
        import hashlib
        data = b"unreadable learner"
        record["learner"] = hashlib.sha256(data).hexdigest()
        (marker.parent / record["learner"]).write_bytes(data)
        raw = json.dumps(record).encode()
        (marker.parent / f"{3:016}-{hashlib.sha256(raw).hexdigest()}.commit").write_bytes(raw)
    from oeis_learn import migration
    with pytest.raises(ValueError, match="recover the damaged"):
        migration.migrate(dest, root, tmp_path / "epoch", stage=tmp_path/"stage")
    with closing(Run(root, dest, "cpu", **options)) as run:
        assert run.archive.generation == 1
        assert len(run.archive.rejected) == 2
        assert run.progress()["discovery_clock"] == published
        assert "Rejected recovery" in capsys.readouterr().err
    # The actual public command starts a fresh run on the universal path.
    import signal
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    path = tmp_path / "fresh"
    assert cli.main(["run", "--catalog", str(root), "--state", str(path), "--drain", "--device", "cpu",
                     "--fast-workers", "1", "--check-workers", "1", "--solver-workers", "1"]) == 0
    assert (path / "recovery").is_dir()
    assert state.saved_status(path)["maintenance"]["mode"] == "off"


def test_stable_support_compact_repeats_and_learning(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(n, n) for n in range(22)] for i in range(1, 10)})
    for grouped in (True, False):
        with CurrentArchive(root, tmp_path / str(grouped)) as arc:
            rows = [proposal(2), proposal(3)]
            for batch in ([rows] if grouped else [[r] for r in rows]):
                arc.enqueue(batch)
                drain_checks(arc)
            arc.refresh()
            before = arc.donor_parent("A000009", IDENTITY)
            arc.enqueue([proposal(1, entry="A000009")])
            drain_checks(arc)
            assert arc.donor_parent("A000009", IDENTITY) == before
            assert before["origin"]["route"] == attribution.CROSS
            assert not arc.db.execute("SELECT 1 FROM membership_events WHERE kind='repeat'").fetchone()
            assert sum(e["kind"] == "repeat" for e in membership_events(arc.publisher.db)) == 18
            monitor = attribution.CurrentDiscovery(arc.db)
            assert monitor.report()["repeat"] == 18
            assert monitor.report()["first_current"] == 9
            assert monitor.report()["by_route"][attribution.CROSS] == 8
            draws, _ = arc.view.sample_batch(random.Random(91), (3,), 0)
            assert arc.view.apply(draws, 0, lambda: None)
            usage = learning_summary(arc.publisher.db)
            for key in ("offered", "sampled", "used"):
                assert arc.stats()[key + "_entries"] == len(usage[key])


def test_review_catchup_is_never_fresh_credit(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(21)]})
    with CurrentArchive(root, tmp_path / "state") as session:
        session.enqueue([proposal(solver="review")])
        drain_checks(session)
        report = attribution.CurrentDiscovery(session.db).report()
        assert report["catch_up"] == 1 and report["first_current"] == 0
        assert not report["by_strategy"] and not report["by_route"]


def test_partial_comparison_replays_semantic_counterexample(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(n, n) for n in range(35)]})
    normalize = _native.normalize

    def faulty(source, rules, assignment):
        n = json.loads(normalize(source, rules, assignment))
        if "add-zero" in rules:
            n["structure"] = "(program (return (select (lt $index (param.get p0)) $index (int 0))))"
            n["assignment"] = ["21"]
        return json.dumps(n)

    monkeypatch.setattr(_native, "normalize", faulty)
    path = tmp_path / "state"
    with FittedReplay(root, path, slice_limit=6) as session:
        session.enqueue([proposal(1, PADDED)])
        while session.stats()["comparison_positions"] < 24:
            assert advance_check(session)
        session.save({})
    with FittedReplay(root, path, restore=True, slice_limit=6) as resumed:
        def fail(*args, **kwargs):
            raise OSError("source moved")
        monkeypatch.setattr(rewrite, "_compare_slice", fail)
        drain_checks(resumed)
        proof, = [receipt for data, in resumed.db.execute("SELECT data FROM comparison_log")
                  if (receipt := unpack(data))["scope"] == "published"]
        assert proof["status"] == "unavailable" and not proof["evidence"]["complete"]
        assert proof["evidence"]["effects"]["numeric_disagreement"]["first"]["ordinal"] == 21
        assert "add-zero" not in resumed.rules
        assert resumed.publisher.training().entry_ids == [ENTRY]


def test_per_binding_guard_failure_and_group_fallback(catalog, tmp_path, monkeypatch):
    other = "A000002"
    root = catalog({ENTRY: [(n, n) for n in range(25)], other: [(n, n+1) for n in range(30)]})
    advance = rewrite._compare_slice
    def fail(reader, group, request, entry, *args, **kwargs):
        if entry == other:
            raise OSError("unavailable original")
        return advance(reader, group, request, entry, *args, **kwargs)
    monkeypatch.setattr(rewrite, "_compare_slice", fail)
    with FittedReplay(root, tmp_path / "state", max_pending=1) as session:
        session.enqueue([proposal(1, PADDED), proposal(2, "(program (return (sub $index (int 0))))", entry=other)])
        drain_checks(session)
        decisions = dict(session.db.execute("SELECT disposition,scopes FROM rewrite_decisions"))
        assert set(decisions) == {"group_fallback", "inconclusive"}
        assert "published_unavailable" in json.loads(decisions["inconclusive"])
        assert not session.ledger.pending()
        assert len(session.publisher.training().examples[ENTRY]) == 2


def test_draining_recovered_work_before_migration(catalog, tmp_path, monkeypatch):
    import signal
    from oeis_learn import cli, migration
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(n, n) for n in range(28)]})
    path, target = tmp_path / "source", tmp_path / "target"
    workers = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", seed=27, **workers)) as run:
        session = run.archive
        session.ledger.slice_limit = 1
        session.enqueue([proposal()])
        for _ in range(2):
            first = session.claim()
            session.complete(session.job(first), None, dict(cause="transport_timeout"))
        assert session.stats()["parked"] == 1
        session.ledger.slice_limit = 40
        session.enqueue([proposal(2, "(program (return (int 1)))"), proposal(3, "(program (return (int 0)))")])
        assert session.claim()
        assert session.ledger.pending() == 3
        run.save()
    blocked = migration.migrate(path, root, target, stage=tmp_path/"stage")
    assert blocked["pending"]["blockers"]["drain_work_items"] == 3
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    args = ["run", "--catalog", str(root), "--state", str(path), "--device", "cpu",
            "--drain", "--fast-workers", "1", "--solver-workers", "1", "--check-workers", "1"]
    assert cli.main(args) == 0
    assert migration.migrate(path, root, target, stage=tmp_path/"stage")["pending"]["blockers"]["drain_work_items"] == 1
    assert cli.main([*args, "--retry-verification"]) == 0
    preview = migration.migrate(path, root, target, stage=tmp_path/"stage")
    assert not preview["pending"]["blockers"]
    migration.migrate(path, root, target, preview["digest"], stage=tmp_path/"stage")
    for folder in (target, path):
        with closing(Run(root, folder, "cpu", **workers)) as run:
            assert not run.archive.ledger.pending() and not run.submitted
            assert run.archive.entry_ids == [ENTRY]


def test_pending_draws_shrink_with_live_and_offline_withdrawals(catalog, tmp_path):
    from oeis_learn import review
    from oeis_learn.run import Run

    root = catalog({f"A{n:06}": [(j, j) for j in range(25)] for n in range(1, 4)})
    path = tmp_path / "train"
    workers = dict(fast_workers=1, solver_workers=1, check_workers=1, training_batch_size=32)
    with closing(Run(root, path, "cpu", seed=98, **workers)) as run:
        arc = run.archive
        arc.enqueue([proposal()])
        drain_checks(arc)
        list(arc.deliveries())
        arc.refresh()
        assert len(arc.entry_ids) == 3
        run.learn_due = True
        run.train_pending()
        run.pending_training_draws = [3, 2, 3]
        rng = run.learning_rng.getstate()
        version = run.writer.version
        assert version > 0
        keys = list(arc.view.support.values())
        arc.publisher.publish(withdraw=keys[:2])
        arc.refresh()
        assert run.capture()["pending_search"]["pending_training_examples"] == [1, 1, 1]
        run.train_pending()
        assert run.pending_training_draws == [1, 1, 1]
        run.save()
    with CurrentArchive(root, path) as session:
        assert session.saved["bundle"]["pending_search"]["pending_training_examples"] == [1, 1, 1]
        session.publisher.publish(withdraw=keys[2:])
        review.checkpoint(session)
    with closing(Run(root, path, "cpu", **workers)) as run:
        assert not run.archive.entry_ids and not run.pending_training_draws
        assert run.writer.version == version and run.learning_rng.getstate() == rng


def test_replay_regenerates_instructions_and_preserves_bound_limits(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(25)]})
    path = tmp_path / "current"
    executable = json.loads(_native.frozen_package(PADDED, []))
    executable["rules"]["fuel"] = 10_000_000
    with CurrentArchive(root, path) as session:
        session.enqueue([dict(proposal(1, PADDED), executable=executable)])
        drain_checks(session)
        session.refresh()
        session.publish({}, {}, lambda: 0)
        verdict, = session.view.support.values()
        proof = session.publisher.verdict(verdict)
        checkpoint_reports._rebuild_selection(proof)
        proof["proposals"][0]["rewrite"]["original"]["executable"]["wasm"] = "wrong"
        with pytest.raises(ValueError, match="rebuilt original"):
            checkpoint_reports._rebuild_selection(proof)
    report, = state.replay(root, path, ENTRY)
    assert report["outcome"] == "pass" and report["membership"] == "active"


def test_late_repair_preserves_feedback_behind_earlier_lease(catalog, tmp_path):
    other = "A000002"
    count = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
             "(return (get $b0)))")
    root = catalog({ENTRY: [(n, n) for n in range(24)], other: [(n, n) for n in range(50000, 50004)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as arc:
        arc.enqueue([proposal(1, "(program (return (int 1)))"), proposal(2, count)])
        assert arc.claim() is not None
        drain_checks(arc)
        assert arc.retry(extra_tiers=1) == 1
        drain_checks(arc)
        assert not list(arc.deliveries())
        arc.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as arc:
        drain_checks(arc)
        deliveries = list(arc.deliveries())
        assert [p["cursor"] for proposals, _ in deliveries for p in proposals] == [1, 2]
        assert deliveries[1][1]["origins"][ENTRY]["exact"] == 12
        assert deliveries[1][1]["survivors"] == [ENTRY, other]
        arc.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as arc:
        assert not list(arc.deliveries())


def test_visible_queue_reserves_budget_until_consumed(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path / "state") as arc:
        arc.ledger.max_pending = 2
        arc.enqueue([proposal(), proposal(2, "(program (return (int 0)))")])
        head = arc.claim()
        drain_checks(arc)
        for i in range(3, 22):
            with pytest.raises(WorkPressure):
                arc.enqueue([proposal(i)])
        assert arc.stats()["pending_visible"] == 2 and not list(arc.deliveries())
        before = arc.stats()["visible_bytes"]
        arc.publish({}, {}, lambda: 0)
    with CurrentArchive(root, tmp_path / "state") as arc:
        arc.ledger.max_pending = 2
        assert arc.stats()["pending_visible"] == 2 and arc.stats()["visible_bytes"] == before
        assert arc.stats()["visible_age"] > 0 and not arc.feedback_ready()
        with pytest.raises(WorkPressure):
            arc.enqueue([proposal(3)])
        head = arc.claim()
        arc.receive(head, arc.worker.advance(head))
        drain_checks(arc)
        assert arc.stats()["visible_bytes"] > 0
        assert len(list(arc.deliveries(limit=1))) == 1
        assert arc.enqueue([proposal(3)]) == 1
        drain_checks(arc)
        assert len(list(arc.deliveries())) == 2
        assert arc.stats()["visible_bytes"] == 0


def test_split_fallback_parked_sibling_does_not_block_survivors(catalog, tmp_path):
    other = "A000002"
    root = catalog({ENTRY: [(n, n) for n in range(28)], other: [(n, n) for n in range(32)]})
    path = tmp_path / "state"
    src = next(p for p in (root / "git-bfiles").iterdir() if len(p.read_bytes().splitlines()) == 28)
    saved = src.read_bytes()
    with FittedReplay(root, path, max_pending=1) as arc:
        assert arc.enqueue([proposal(1, PADDED), proposal(2)]) == 1
        advance_check(arc)
        src.unlink()
        drain_checks(arc)
        assert arc.stats()["pending_checks"] == 2
        assert len(arc.publisher.training().examples[other]) == 2
        arc.save({})
    src.write_bytes(saved)
    with FittedReplay(root, path, restore=True, max_pending=1) as arc:
        assert arc.retry() == 2
        drain_checks(arc)
        assert not arc.ledger.pending()
        assert arc.db.execute("SELECT count(*) FROM current_support").fetchone() == (4,)


@pytest.mark.parametrize("target", [0, 1])
def test_bad_visible_rewrite_cannot_change_origin_or_other_hits(catalog, tmp_path, monkeypatch, target):
    root = catalog({ENTRY: [(n, n if target else 0) for n in range(26)],
                    "A000002": [(n, 0 if target else n) for n in range(26)]})
    original = _native.normalize
    def corrupt(source, rules, assignment):
        norm = json.loads(original(source, rules, assignment))
        if "add-zero" in norm.get("trace", []):
            norm["structure"] = "(program (return (int 0)))"
        return json.dumps(norm)
    monkeypatch.setattr(_native, "normalize", corrupt)
    with CurrentArchive(root, tmp_path / "state") as arc:
        arc.ledger.slice_limit = 3
        arc.enqueue([proposal(1, PADDED), proposal(2, "(program (return (int 1)))")])
        drain_checks(arc)
        first, second = arc.deliveries()
        assert first[0][0]["cursor"] == 1 and second[0][0]["cursor"] == 2
        assert first[0][0]["rewrite"]["selected"]["structure"] == PADDED
        assert first[1]["survivors"] == ([ENTRY] if target else ["A000002"])
        assert first[1]["origins"][ENTRY]["exact"] == (13 if target else 1)
        assert "add-zero" not in arc.rules


def test_one_unit_over_budget_suspends_and_restores_the_same_owner(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(64)]})
    path = tmp_path / "state"
    with FittedReplay(root, path, slice_limit=8) as arc:
        arc.enqueue([proposal()])
        work, = arc.db.execute("SELECT id FROM work_items").fetchone()
        initial = arc.ledger.get(work)
        # Retain exactly enough for the original request, too little for
        # even one new position and its execution checkpoint.
        arc.ledger.max_bytes = arc.ledger.stats()["bytes"]
        drain_checks(arc)
        suspended = arc.ledger.get(work)
        assert suspended.state == "parked" and suspended.reason == "storage_pressure"
        assert suspended.limit == 1 and suspended.results == initial.results
        assert not arc.db.execute("SELECT 1 FROM work_pages").fetchone()
        assert not arc.publisher.training().entry_ids
        arc.save({})
    with FittedReplay(root, path, restore=True) as resumed:
        assert resumed.retry() == 1
        drain_checks(resumed)
        assert resumed.publisher.training().entry_ids == [ENTRY] and not resumed.ledger.pending()
        assert len(list(resumed.deliveries())) == 1


def test_small_budget_many_missing_sources_still_reaches_last(catalog, tmp_path):
    entries = [f"A{i:06}" for i in range(1, 131)]
    root = catalog({e: [(n, n) for n in range(25 if e == entries[-1] else 24)] for e in entries})
    opts = dict(max_bytes=7000, slice_limit=24)
    path = tmp_path / "resume"
    with FittedReplay(root, path, **opts) as arc:
        arc.enqueue([proposal()])
        advance_check(arc)
        for source in (root / "git-bfiles").iterdir():
            if len(source.read_bytes().splitlines()) == 24:
                source.unlink()
        advance_check(arc)
        arc.save({})
    with FittedReplay(root, path, restore=True, **opts) as arc:
        drain_checks(arc)
        assert arc.publisher.training().entry_ids == [entries[-1]]
        assert arc.stats()["pending_checks"] == 129 and arc.stats()["pending_unavailable"] == 129
        assert arc.stats()["bytes"] <= 7000


def test_retry_comparison_resumes_only_new_survivors(catalog, tmp_path, monkeypatch):
    other = "A000002"
    root = catalog({ENTRY: [(i, i) for i in range(42)], other: [(i, i) for i in range(70, 111)]})
    path = tmp_path / "resume"
    advance = matching.FittedGroup.advance

    def interrupted(group, calls, *, origins_only=False):
        assert not origins_only
        delta = advance(group, calls, origins_only=origins_only)
        delta.update(complete=False, worker_failure=True, survivors=[ENTRY], unresolved=1)
        for answer in delta["answers"]:
            if int(answer["index"]) >= 70:
                answer["outcome"] = "worker_failure"
        group.recipients = (ENTRY,)
        return delta

    with CurrentArchive(root, path) as arc:
        arc.enqueue([proposal(1, PADDED)])
        with monkeypatch.context() as m:
            m.setattr(matching.FittedGroup, "advance", interrupted)
            drain_checks(arc)
        assert arc.stats()["parked"] == 1
        arc.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as arc:
        assert arc.retry() == 1
        drain_checks(arc)
        rows = [unpack(data) for data, in arc.db.execute("SELECT data FROM comparison_log")]
        assert [r["entry"] for r in rows if r["scope"] == "published"] == [ENTRY, other]
        assert arc.stats()["checked"] == 2 and arc.stats()["comparison_positions"] == 83
        assert arc.rewrite_report()["training"]["fresh"] == 2
        assert len(arc.publisher.training().entry_ids) == 2


def test_current_counters_across_first_window_reuse_and_withdrawal(catalog, tmp_path, profile_cli):
    from oeis_learn import discovery_windows, qualification, review

    root = catalog({ENTRY: [(n, n) for n in range(100)]})
    path = tmp_path / "state"

    def report(arc, elapsed):
        arc.refresh()
        events = attribution.CurrentDiscovery(arc.db).report()
        return state.timed_summary(dict(
            qualification.current_progress(arc.db, arc.stats()),
            solved_full=arc.full, first_verified_entry=arc.entry_ids[0] if arc.entry_ids else None,
            current_discovery=events, discovery_clock=dict(active_seconds=elapsed),
            proposal_sources={"model": {"submitted": 1}}), elapsed)

    with CurrentArchive(root, path) as arc:
        before = report(arc, 0)
        arc.enqueue([proposal()], probes=[(ENTRY, 32)])
        drain_checks(arc)
        first = report(arc, 600)
        assert discovery_windows.verification_window(before, first)["pairs"] == 101
        assert discovery_windows.verification_window(first, first)["pairs"] == 0
        assert first["new_full_solves_per_hour"] == 6
        assert first["proposal_sources"]["model"]["first_full_solves"] == 1
        arc.enqueue([proposal(2)])
        drain_checks(arc)
        after = report(arc, 1200)
        assert after["verification"]["repeat"] == after["current_discovery"]["repeat"] == 1
        import profile_workload
        summary = profile_workload.verification_summary(profile_workload.verification([first, after]), 600)
        assert summary["counters"]["reused"] == 1 and summary["rates"]["sparse_per_check"] == 0
        assert after["verification"]["sparse"] == 1
        arc.publish({}, after, lambda: 1200)
    with CurrentArchive(root, path) as arc:
        arc.publisher.publish(withdraw=list(arc.view.support.values()))
        review.checkpoint(arc)
    summary = state.saved_status(path)
    assert summary["first_verified_entry"] is None and summary["solved_full"] == 0
    assert summary["new_full_solves_per_hour"] == 3
    assert discovery_windows.verification_window(after, summary)["repeat"] == 0
    with CurrentArchive(root, tmp_path / "inherited") as arc:
        arc.enqueue([proposal(solver="reattest")])
        drain_checks(arc)
        inherited = report(arc, 60)
        assert inherited["solved_full"] == 1
        assert inherited["new_full_solves_per_hour"] == 0
        assert inherited["proposal_sources"]["model"]["first_full_solves"] == 0


def test_drain_admits_new_fit_beside_parked_work_before_repair(catalog, tmp_path, monkeypatch, capsys):
    import signal
    from oeis_learn import cli
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(n, n) for n in range(40)]})
    path = tmp_path / "train"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    init = WorkLedger.__init__

    def one_slot(ledger, *args, **kwargs):
        init(ledger, *args, **kwargs)
        ledger.max_pending = 1

    monkeypatch.setattr(WorkLedger, "__init__", one_slot)
    with closing(Run(root, path, "cpu", seed=5, **options)) as run:
        arc = run.archive
        arc.ledger.slice_limit = 1
        # The queued identity needs its own screen beside both parked
        # bindings. Joining a parked founder is tested independently.
        for n, program in enumerate(["(program (return (int 1)))", "(program (return (int 0)))"], 1):
            arc.enqueue([proposal(n, program)])
            for _ in range(2):
                arc.complete(arc.job(arc.claim()), None, "worker_failure")
        assert arc.stats()["parked"] == 2
        run.ordinal = run.submitted = 1
        run.ready_fits = [dict(proposal(), run=run.run_id, rng_ref=f"{run.run_id}/1", model_version=0,
                               policy="converted-fit/v1", solver="visible")]
        run.save()
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    args = ["run", "--catalog", str(root), "--state", str(path), "--device", "cpu",
            "--drain", "--fast-workers", "1", "--solver-workers", "1", "--check-workers", "1"]
    assert cli.main(args) == 0
    assert "2 obligations and completed fits awaiting admission=0" in capsys.readouterr().err
    with closing(Run(root, path, "cpu", **options)) as run:
        assert run.archive.generation == 2 and not run.ready_fits
        assert run.archive.ledger.stats()["parked"] == 2
        assert run.archive.stats()["work_removed"] == 1
    assert cli.main([*args, "--retry-verification"]) == 0
    with closing(Run(root, path, "cpu", **options)) as run:
        assert not run.ready_fits and not run.archive.ledger.pending()
        assert run.archive.db.execute("SELECT count(*) FROM proposals_seen").fetchone() == (3,)


def test_long_rewrite_seeks_by_page_across_checkpoint(catalog, tmp_path):
    entries = [f"A{i:06}" for i in range(1, 131)]
    root = catalog(dict.fromkeys(entries, [(i, i) for i in range(25)]))
    target = tmp_path / "checked"
    with FittedReplay(root, target, slice_limit=127) as arc:
        arc.enqueue([proposal(1, PADDED, entry=entries[-1])])
        while arc.stats()["comparison_positions"] < 1700:
            assert advance_check(arc)
        key, = arc.db.execute("SELECT id FROM work_items").fetchone()
        progress = unpack(arc.ledger.get(key).results[1])
        assert progress["pair"]["cursor"][1] >= 64
        assert progress["comparing"]["window"][:2] == [0, 130]
        assert "survivors" not in progress["comparing"]
        assert arc.db.execute("SELECT count(*) FROM work_pages").fetchone() == (3,)
        arc.save({})
    with FittedReplay(root, target, slice_limit=127, restore=True) as arc:
        drain_checks(arc)
        assert arc.stats()["comparison_positions"] == 25 * 130
        assert arc.stats()["recipient_pages"] > 3 and arc.stats()["recipient_opens"] >= 130
        assert arc.publisher.training().entry_ids == entries
        assert arc.db.execute("SELECT count(*) FROM work_pages").fetchone() == (0,)


def test_execution_full_parks_once_without_shrinking_the_slice(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(300)]})
    path = tmp_path / "state"
    with FittedReplay(root, path, slice_limit=25) as live:
        live.enqueue([proposal()])
        assert advance_check(live)
        original = live.worker._advance

        def full(*args, **kwargs):
            raise BufferError("execution page storage pressure")

        monkeypatch.setattr(live.worker, "_advance", full)
        drain_checks(live)
        assert live.stats()["pressure_events"] == 1
        assert live.stats()["pending_storage_pressure"] == 1
        item, = live.db.execute("SELECT id FROM work_items").fetchone()
        assert live.ledger.get(item).limit == 25 and live.defer_intake(0, 2)
        assert live.storage_blocked
        assert not live.publisher.training().entry_ids
        monkeypatch.setattr(live.worker, "_advance", original)
        live.save({})
    with FittedReplay(root, path, restore=True, slice_limit=25) as resumed:
        assert resumed.storage_blocked
        assert resumed.retry() == 1
        assert not resumed.storage_blocked
        drain_checks(resumed)
        assert resumed.stats()["programs"] == 1
        assert resumed.publisher.training().entry_ids == [ENTRY]


def test_claim_and_reply_batches_do_not_expose_uncommitted_work(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    state = tmp_path / "run"
    jobs = []

    class Pool:
        def depth(self, stage):
            return len(jobs)

        def submit(self, stage, job):
            assert not live.db.in_transaction
            assert reader.execute("SELECT count(*) FROM work_items WHERE state='leased'").fetchone() == (3,)
            if len(jobs) == 1:
                raise OSError("broken queue")
            jobs.append(job)

        def dispatch_checks(self):
            assert not live.db.in_transaction

    incoming = [dict(proposal(i, "(program (return (param.get p0)))"), assignment=[str(i)]) for i in (1, 2, 3)]
    with FittedReplay(root, state, detailed=True) as live, closing(_native.Store(state / "current.sqlite", readonly=True)) as reader:
        assert live.enqueue(incoming) == 3
        live.save({})
        with pytest.raises(OSError, match="broken queue"):
            live.dispatch(Pool(), 3)
        assert live.stats()["leased"] == 1 and live.stats()["ready"] == 2
        monkeypatch.setattr(Pool, "submit", lambda _, stage, job: jobs.append(job))
        live.dispatch(Pool(), 3)
        answers = [(job, (live.worker.advance(job["lease"]), 1, 1)) for job in jobs]
        complete = live.complete

        def fail_second(job, *args):
            assert reader.execute("SELECT count(*) FROM work_items WHERE state='leased'").fetchone() == (3,)
            if job is jobs[1]:
                raise RuntimeError("interrupt commit")
            complete(job, *args)

        monkeypatch.setattr(live, "complete", fail_second)
        with pytest.raises(RuntimeError, match="interrupt commit"):
            live.complete_batch(answers)
        assert live.stats()["ready"] == 3 and not live.stats()["slices"]
        assert live.stats()["work_added"] == 3 and not live.stats()["work_removed"]
        assert not live.feedback_ready()
        assert live.stats()["sql_claim_batches"] == 2
        assert live.db.execute("PRAGMA synchronous").fetchone() == (1,)
    with FittedReplay(root, state, restore=True, detailed=True) as live:
        jobs.clear()
        live.dispatch(Pool(), 3)
        live.complete_batch([(job, (live.worker.advance(job["lease"]), 1, 1)) for job in jobs])
        assert live.stats()["sql_reply_batches"] == 1
        assert live.stats()["sql_reply_items"] == live.stats()["slices"] == 3
        assert 0 < live.stats()["sql_reply_commit_ns"] <= live.stats()["sql_reply_ns"]
        drain_checks(live)
        assert live.stats()["programs"] == 3 and not live.ledger.pending()
        assert live.stats()["work_removed"] == 3 and live.stats()["work_added"] == 3
    with FittedReplay(root, state, restore=True) as live:
        assert "sql_reply_batches" not in live.stats()
        assert live.stats()["ready"] == 3  # Ignore an unsealed working tail.


def test_volume_full_stops_training_until_explicit_repair(catalog, tmp_path, monkeypatch, capsys):
    import signal
    from oeis_learn import cli
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "train"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", **options)) as run:
        run.archive.enqueue([proposal()])
        run.archive._failed(run.archive.claim(), "execution_full")
        run.save()
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    args = ["run", "--catalog", str(root), "--state", str(path), "--device", "cpu",
            "--fast-workers", "1", "--solver-workers", "1", "--check-workers", "1"]
    with monkeypatch.context() as guard:
        guard.setattr(Run, "batch", lambda *_: pytest.fail("intake while out of space"))
        assert cli.main(args) == 1
        assert "--retry-verification" in capsys.readouterr().err
    assert cli.main([*args, "--drain", "--retry-verification"]) == 0
    with CurrentArchive(root, path) as restored:
        assert not restored.ledger.pending() and restored.entry_ids == [ENTRY]


def test_intake_counts_executable_bindings_and_refills_during_long_checks(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(400)]})
    with FittedReplay(root, tmp_path / "state", rules=[], execution_bytes=1024, slice_limit=32) as arc:
        arc.enqueue([proposal()])
        assert advance_check(arc)
        owner = arc.claim()
        assert owner.queue == "check" and arc.stats()["execution_overage_bytes"] > 0
        for i in range(2, 102):
            arc.enqueue([proposal(i)])
        assert arc.ledger.ready_training() == 0  # No second worker can take this binding.
        assert not arc.defer_intake(0, 1)
        arc.ledger.interrupt(owner)
        assert arc.ledger.ready_training() == 1
        assert arc.defer_intake(1, 1)
        arc.enqueue([proposal(102, "(program (return (int 1)))")])
        assert arc.ledger.ready_training() == 2
        arc.ledger.max_pending = 102
        assert arc.defer_intake(0, 1)


def test_refill_one_fresh_page_while_independent_audits_continue(catalog, tmp_path, monkeypatch):
    from oeis_learn.run import Run

    root = catalog({ENTRY: [(i, i) for i in range(400)]})
    with Run(root, tmp_path / "state", "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
        live = run.archive
        live.enqueue([proposal()])
        assert advance_check(live)
        live.execution_target = 1
        assert live.ledger.ready_training() == 1
        assert not live.defer_intake(1, 1)
        released = []
        monkeypatch.setattr(run, "poll_results", lambda *args: None)
        monkeypatch.setattr(run, "decode_pages", lambda: released.append(True))
        depths = {"evaluation": 110, "fast": 0}
        monkeypatch.setattr(run.workers, "depth", lambda *stages: sum(depths.get(k, 0) for k in stages))
        run.batch()
        depths["fast"] = 1
        run.batch()
        depths["fast"] = 0
        live.enqueue([proposal(2, "(program (return (int 1)))")])
        run.batch()
        assert released == [True]
        live.storage_blocked = True
        assert live.defer_intake(0, 1)
        live.storage_blocked = False


def test_original_is_useful_before_background_audit_finishes(catalog, tmp_path):
    from fixtures.catalog import CatalogEntry

    short, long = "A000002", "A000003"
    root = catalog({ENTRY: CatalogEntry([(i, i) for i in range(20)], source="main"),
                    short: [(i, i) for i in range(25)],
                    long: [(i, i + int(i == 20)) for i in range(1001)]})
    state = tmp_path / "state"
    opts = dict(rules=["add-zero"], slice_limit=32, max_pending=1)
    with FittedReplay(root, state, **opts) as live:
        live.enqueue([proposal(1, PADDED)])
        while not live.publisher.training().entry_ids:
            assert advance_check(live)
        stats = live.stats()
        assert stats["pending_audits"] == stats["original_successors"] == 1
        assert stats["comparison_positions"] < 1046
        assert live.publisher.training().entry_ids == [short]
        assert list(live.publisher.training().examples[short]) == [PADDED]
        assert len(list(live.deliveries())) == 1
        # Lose an in-flight reply with both membership and cursor already sealed.
        lease = live.claim()
        assert lease.queue == "rare"
        live.worker.advance(lease)
        live.save({})
    with FittedReplay(root, state, restore=True, **opts) as live:
        assert live.stats()["pending_audits"] == 1
        drain_checks(live)
        stats = live.stats()
        assert stats["comparison_positions"] == 1046
        assert stats["programs"] == stats["replaced_groups"] == stats["original_successors"] == 1
        assert not stats["pending_audits"] and not stats["pending_checks"]
        assert stats["checked"] == 3 and stats["offered"] == 1
        assert not list(live.deliveries())
        assert [x for x, in live.db.execute("SELECT disposition FROM rewrite_decisions")] == ["inconclusive"]
        assert live.db.execute("SELECT count(*) FROM comparison_log").fetchone() == (3,)
        live.enqueue([proposal(2, PADDED)])
        drain_checks(live)
        # A fully compared main entry remains a veto even when its diagnostic
        # can be reused. No repeated guest calls or fresh training example.
        assert live.stats()["comparison_positions"] == 1046
        assert live.stats()["offered"] == 1
        assert live.stats()["rewrite.training.reused"] == 3
        assert live.stats()["original_successors"] == 2


def test_ordinary_partial_agreement_never_releases_original(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(70)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=21) as live:
        live.enqueue([proposal(1, PADDED)])
        while live.stats()["comparison_positions"] < 42:
            assert advance_check(live)
            assert not live.stats()["original_successors"] and not live.stats()["offered"]
        drain_checks(live)
        assert list(live.publisher.training().examples[ENTRY]) == [IDENTITY]
        assert not live.stats()["original_successors"]


def test_audit_split_rolls_back_original_on_interrupted_transition(catalog, tmp_path, monkeypatch):
    from fixtures.catalog import CatalogEntry

    root = catalog({ENTRY: CatalogEntry([(i, i) for i in range(20)], source="main"),
                    "A000002": [(i, i) for i in range(100)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=32) as live:
        live.enqueue([proposal(1, PADDED)])
        put = live.ledger.yield_work

        def fail(lease, **kw):
            put(lease, **kw)
            if kw["queue"] == "rare":
                assert live.stats()["original_successors"] == 1
                raise RuntimeError("lost split")

        with monkeypatch.context() as patch:
            patch.setattr(live.ledger, "yield_work", fail)
            with pytest.raises(RuntimeError, match="lost split"):
                drain_checks(live)
        assert live.stats()["pending"] == 1 and not live.stats()["original_successors"]
        assert not live.stats()["pending_audits"]
        drain_checks(live)
        assert live.stats()["original_successors"] == live.stats()["audits_finished"] == 1
        assert live.stats()["offered"] == 1


def test_reply_releases_replacement_leases_once_after_commit(catalog, tmp_path, monkeypatch):
    from types import SimpleNamespace

    root = catalog({ENTRY: [(i, i) for i in range(110)]})
    state = tmp_path / "state"
    sent = []
    pool = SimpleNamespace(slots=[], scheduler=SimpleNamespace(depth=lambda _: 0),
                           dispatch_checks=lambda: None)

    def submit(stage, job):
        assert not live.db.in_transaction
        lease = job["lease"]
        assert reader.execute("SELECT epoch,state FROM work_items WHERE id=?",
                              (lease.work_id,)).fetchone() == (lease.epoch, "leased")
        sent.append(job)

    pool.submit = submit
    with FittedReplay(root, state, detailed=True, slice_limit=32) as live, closing(
            _native.Store(state / "current.sqlite", readonly=True)) as reader:
        live.enqueue([proposal()])
        lease = live.claim()
        replies = [(live.job(lease), (live.worker.advance(lease), 1, 1))]
        claim = live.claim

        def interrupted(*args):
            claim(*args)
            raise RuntimeError("claim failed")

        with monkeypatch.context() as patch:
            patch.setattr(live, "claim", interrupted)
            with pytest.raises(RuntimeError, match="claim failed"):
                live.complete_batch(replies, refill=(pool, 1))
        assert not sent and not live.stats()["slices"]
        assert live.ledger.get(lease.work_id).state == "ready"
        lease = live.claim()
        live.complete_batch([(live.job(lease), (live.worker.advance(lease), 1, 1))], refill=(pool, 1))
        assert len(sent) == 1 and sent[0]["lease"].cursor == 1
        assert live.stats()["sql_reply_batches"] == live.stats()["sql_refill_items"] == 1
        assert not live.stats()["sql_claim_batches"]
        # An unsent replacement must be interruptible without undoing
        # the already visible response or leaking a lease.
        def fail_submit(stage, job):
            assert not live.db.in_transaction
            raise OSError("send failed")

        pool.submit = fail_submit
        with pytest.raises(OSError, match="send failed"):
            live.complete_batch([(sent[0], (live.worker.advance(sent[0]["lease"]), 1, 1))], refill=(pool, 1))
        assert live.stats()["slices"] == 2 and live.stats()["ready"] == 1
        drain_checks(live)
        assert live.stats()["checked"] == live.stats()["offered"] == 1


def test_first_optimizer_use_matches_the_offer_window_across_resume(catalog, tmp_path, profile_cli):
    from oeis_learn import qualification, training_snapshot
    import profile_workload

    def snapshot():
        return qualification.current_progress(live.db, live.stats())

    root = catalog({ENTRY: [(i, i) for i in range(32)]})
    state = tmp_path / "state"
    with FittedReplay(root, state, rules=[]) as live:
        live.enqueue([proposal()])
        drain_checks(live)
        opening = snapshot()
        old = live.publisher.training().support[ENTRY, IDENTITY]
        live.enqueue([proposal(2, PADDED)])
        drain_checks(live)
        view = live.publisher.training()
        new = view.support[ENTRY, PADDED]
        def sample(view, version, *wanted):
            # Select a reproducible CPython stream for this exact grouped draw.
            for seed in range(1000):
                rng = random.Random(seed)
                choices = []
                for _ in wanted:
                    entry, = rng.sample(view.entry_ids, 1)
                    choices.append(view.support[entry, rng.choice(list(view.examples[entry]))])
                if tuple(choices) == wanted:
                    batch, rows = view.sample_batch(random.Random(seed), (1,) * len(wanted), version)
                    assert [view.support[entry, key] for entry, row in rows
                            for key, example in view.examples[entry].items() if row is example] == choices
                    return batch
            pytest.fail("no reproducible draw")

        canceled = sample(view, 0, new)
        assert _native.authorize_update(live.db, canceled, 0)
        _native.finish_update(live.db, canceled, False)
        with pytest.raises(ValueError, match="consumed"):
            _native.finish_update(live.db, canceled, True)
        assert view.apply(sample(view, 0, old), 0, lambda: None)
        before = snapshot()
        assert view.apply(sample(view, 1, old, old, new, new), 1, lambda: None)
        closing = snapshot()
        live.save({})
    with FittedReplay(root, state, rules=[], restore=True) as live:
        view = live.publisher.training()
        assert view.apply(sample(view, 2, new), 2, lambda: None)
        pending = sample(view, 3, new)
        live.publisher.publish(withdraw=[new])
        assert not view.apply(pending, 3, lambda: None)
        end = snapshot()

        def measure(a, b):
            work = profile_workload.verification([a, b])
            work["counters"].update(training_snapshot.offer_usage(live.db, work))
            profile_workload.validate_verification(work)
            return work["counters"]

        first = measure(opening, before)
        assert first["offers_first_used"] == 1 and first["new_offers_used"] == 0
        assert first["new_alternatives_offered"] == 1 and first["new_alternatives_used"] == 0
        second = measure(before, closing)
        assert second["offers_first_used"] == 1 and second["new_offers_used"] == 0
        both = measure(opening, closing)
        assert both["offers_first_used"] == 2 and both["new_offers_used"] == 1
        assert both["new_alternatives_used"] == both["new_alternatives_offered"] == 1
        assert both["used"] == 5
        corrupt = profile_workload.verification([opening, closing])
        corrupt["counters"] = dict(both, new_alternatives_used=2)
        with pytest.raises(ValueError, match="first optimizer use"):
            profile_workload.validate_verification(corrupt)
        resumed = measure(closing, end)
        assert resumed["offers_first_used"] == 0
        assert resumed["used"] == 1
        assert "empty_claims" not in resumed and "empty_claim_ns" not in resumed
        assert first["empty_claims"] > 0 and first["empty_claim_ns"] >= 0
        with pytest.raises(ValueError, match="counter reset"):
            profile_workload.counters_between(
                dict(claim_session=1, empty_claims=2), dict(claim_session=1, empty_claims=1))
        assert learning_summary(live.publisher.db)["by_verdict"][new]["first_step"] == 2


def test_legacy_learning_use_keeps_unknown_first_step_after_new_draw(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    with FittedReplay(root, state) as live:
        live.enqueue([proposal()])
        drain_checks(live)
        view = live.publisher.training()
        support = view.support[ENTRY, IDENTITY]
        # Reconstruct the aggregate-only predecessor, which recorded neither
        # draw order nor the first successful step for this support.
        view.sample_batch(random.Random(1), (1,), 0)
        live.db.execute("UPDATE learning_state SET step=1,version=1,used=1")
        live.db.execute("UPDATE learning_entries SET used=1")
        live.db.execute("UPDATE discovery_totals SET uses=1")
        live.db.execute("UPDATE learning_use SET used=1,applied_generation=?,step=1,model_version=1",
                        (view.generation,))
        live.db.execute("ALTER TABLE learning_use DROP COLUMN first_step")
        live.save({})
    with FittedReplay(root, state, restore=True) as live:
        from oeis_learn import training_snapshot

        view = live.publisher.training()
        batch, _ = view.sample_batch(random.Random(2), (1,), 1)
        assert view.apply(batch, 1, lambda: None)
        assert training_snapshot.learning_step(live.db, 1) is None
        assert training_snapshot.step_coverage(live.db)["first"] == 2
        used = learning_summary(live.publisher.db)["by_verdict"][support]
        assert used["used"] == used["step"] == 2 and used["first_step"] is None


def test_repair_pass_survives_save_and_never_spins_on_repeated_fuel_gaps(catalog, tmp_path):
    count = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
             "(return (get $b0)))")
    root = catalog({ENTRY: [(n, n) for n in range(24)], "A000002": [(n, n) for n in range(50000, 50004)]})
    path = tmp_path / "state"
    with FittedReplay(root, path, max_pending=1) as arc:
        for i in range(5):
            arc.enqueue([proposal(i+1, count)])
            drain_checks(arc)
            list(arc.deliveries())
        assert arc.stats()["parked"] == 5 and not arc.defer_intake(0, 1)
        assert arc.retry() == 5 and arc.stats()["runnable"] == 1
        assert advance_check(arc)
        arc.save({})
    with FittedReplay(root, path, max_pending=1, restore=True) as arc:
        for _ in range(50):
            assert arc.stats()["runnable"] <= 1
            if not advance_check(arc):
                break
            list(arc.deliveries())
        else:
            pytest.fail("unchanged gaps were retried indefinitely")
        stats = arc.stats()
        assert stats["work_parked"] == 10 and stats["work_reactivated"] == 5
        assert stats["pending_repairs"] == 0 and stats["parked"] == 5
        assert arc.retry(extra_tiers=1) == 5
        while advance_check(arc):
            list(arc.deliveries())
        assert arc.stats()["work_reactivated"] == 10
        assert not arc.ledger.pending()
        assert arc.publisher.training().entry_ids == [ENTRY]


def test_repair_is_transactional_and_ignores_new_parked_work(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(32)]})
    with FittedReplay(root, tmp_path / "state", max_pending=1, slice_limit=1) as arc:
        def suspend(n):
            arc.enqueue([proposal(n)])
            for _ in range(2):
                arc._failed(arc.claim(), "worker_failure")
        suspend(1)
        suspend(2)
        arc.db.execute("SAVEPOINT interrupt_repair")
        assert arc.retry() == 2
        assert arc.stats()["pending_repairs"] == 1
        arc.db.execute("ROLLBACK TO interrupt_repair")
        arc.db.execute("RELEASE interrupt_repair")
        assert arc.stats()["pending_repairs"] == arc.stats()["work_reactivated"] == 0
        assert arc.retry() == 2
        for _ in range(2):
            arc._failed(arc.claim(), "worker_failure")
        assert arc.stats()["work_reactivated"] == 2
        assert not arc.claim() and arc.stats()["pending_repairs"] == 0
        assert arc.stats()["parked"] == 2


def test_busy_intake_waits_for_replacement_or_another_service_round(catalog, tmp_path):
    root = catalog({ENTRY: [(i, i) for i in range(2000)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=32) as arc:
        for cursor in range(1, 6):
            arc.enqueue([proposal(cursor)])
            while arc.ledger.fresh_pending():
                assert advance_check(arc)
        # No fresh fits remain but all five long bindings still need work.
        assert arc.defer_intake(1, 1, backlog=True) == "service"
        assert arc.defer_intake(1, 1, backlog=True, fitting=1) == "fitting"
        for _ in range(4):
            assert advance_check(arc)
        assert not arc.defer_intake(1, 1, backlog=True)
        assert arc.stats()["pending"] == 5
        arc.enqueue([proposal(6, "(program (return (int 1)))")])
        assert arc.defer_intake(1, 1, backlog=True) == "fresh"
        while arc.stats()["pending"] > 5:
            assert advance_check(arc)
        assert not arc.defer_intake(1, 1, backlog=True)


@pytest.mark.serial
def test_parked_owners_repair_under_active_pressure_across_restarts(catalog, tmp_path):
    """Survive more parked cursors than the ordinary live work count."""
    from hashlib import sha256
    from itertools import batched

    from oeis_learn import publication

    n = 8193
    loop = ("(program (local $b0 bigint) (local $c0 control) "
            "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
            "(return (get $b0)))")
    constants = {i: proposal(n + i, "(program (return (int 1)))") for i in range(1024, n + 1, 1024)}
    padded = proposal(2 * n + 1, PADDED)

    def observe(arc):
        d = arc.stats()
        assert d['pending'] == d['work_added'] - d['work_removed']
        assert d['parked'] == d['work_parked'] - d['work_reactivated']
        assert d['active_bytes'] <= arc.ledger.max_bytes
        assert (d['active_bytes'], d['runnable']) == arc.db.execute("""
            SELECT coalesce(sum(bytes+extra),0),count(*) FROM work_items JOIN work_load USING(id)
            WHERE state!='parked'""").fetchone()

    root = catalog({ENTRY: [(i, i) for i in range(24)],
                    "A000002": [(i, i) for i in range(50000, 50004)]})
    options = dict(max_bytes=128 << 10, rules=['add-zero'])
    state = tmp_path / "state"
    feedback = sha256()
    def consume(arc):
        for rows, delta in arc.deliveries():
            # Verify the new permission separately. Keep the historical
            # digest for the exact same occurrences, scores and matches.
            if "A000002" in delta["survivors"] and rows[0]["cursor"] <= n:
                assert delta.pop("base_survivors") == []
            feedback.update(json.dumps(([r['cursor'] for r in rows], delta), sort_keys=True).encode())

    with FittedReplay(root, state, **options) as arc:
        for i in range(1, n + 1):
            assert not arc.defer_intake(0, 1)
            arc.enqueue([proposal(i, loop)])
            drain_checks(arc)
            consume(arc)
            if i in constants:
                observe(arc)
                arc.enqueue([constants[i]])
                drain_checks(arc)
                consume(arc)
        observe(arc)
        assert arc.stats()['parked'] == n and not arc.ledger.draining()
        assert arc.stats()['bytes'] > 2 * arc.ledger.max_bytes
        arc.enqueue([padded])
        assert arc.claim()  # In flight at the checkpoint.
        arc.save({})
    with FittedReplay(root, state, restore=True, **options) as arc:
        drain_checks(arc)
        consume(arc)
        assert arc.publisher.training().entry_ids == [ENTRY]
        observe(arc)
        assert arc.retry(extra_tiers=1) == n
        for _ in range(n // 2):
            assert advance_check(arc)
            consume(arc)
        observe(arc)
        arc.save({})
    with FittedReplay(root, state, restore=True, **options) as arc:
        while advance_check(arc):
            consume(arc)
        observe(arc)
        assert not arc.ledger.pending() and arc.stats()['work_reactivated'] == n
        assert arc.stats()['work_parked'] == n and not arc.stats()['pending_visible']
        assert arc.db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert not arc.db.execute("SELECT 1 FROM work_objects").fetchone()
        stats = arc.stats()
        assert stats["work_added"] == stats["work_removed"] == 8202
        assert (stats["checked"], stats["reused"], stats["offered"]) == (16388, 16384, 2)
        assert feedback.hexdigest() == "81a49d88d4c1bf7948edf48fa09a612c10c1e3217b7ae15fef1b5c9d03b53c43"
        recovered = arc.publisher.verify()
        assert recovered["generation"] == 2
        assert arc.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (8202,)
        assert arc.db.execute("""
            SELECT v.entry, e.structure, json_extract(v.result, '$.matched'), json_extract(v.result, '$.eligible')
            FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id = v.evaluation
            ORDER BY v.entry, e.structure""").fetchall() == [
                (ENTRY, loop, 24, 1), (ENTRY, IDENTITY, 24, 1),
                ("A000002", loop, 4, 0), ("A000002", IDENTITY, 4, 0),
            ]

    # All three roots bind the exact guest and SQLite inventory bytes. Build
    # the reference with the same wheel and catalog, without either restart.
    with FittedReplay(root, tmp_path / "uninterrupted", **options) as control:
        for fits in ([proposal(1, loop)], list(constants.values()), [padded]):
            control.enqueue(fits)
            drain_checks(control)
        assert control.retry(extra_tiers=1) == 1
        drain_checks(control)

        # One loop owner suffices for the verdicts. Attach every other origin
        # directly in batches so the reference need not park 8,192 more jobs.
        for cursors in batched(range(2, n + 1), 256):
            batch = matching.FittedBatch(control.index, control.snapshot, rules=control.rules,
                                         policy=control.configuration["policy"])
            for cursor in cursors:
                batch.register(**proposal(cursor, loop))
            group, = open_groups(batch)
            control.publisher.publish(publication.prepare(group, {}))
        assert recovered == control.publisher.verify()


def test_settled_failures_sample_only_after_commit_and_never_consume_retry_credit(catalog, tmp_path, monkeypatch):
    from oeis_learn import attempt_samples

    root = catalog({ENTRY: [(i, i) for i in range(40)]})
    with CurrentArchive(root, tmp_path/"state") as session:
        db = session.db
        store = session.attempt_samples = attempt_samples.Examples(tmp_path)
        fail = dict(proposal(1), assignment=None, terminal_reason="inconsistent")
        with monkeypatch.context() as m:
            m.setattr(session, "count", lambda **kw: (_ for _ in ()).throw(WorkPressure("busy")))
            with pytest.raises(WorkPressure):
                session.enqueue([fail, proposal(2)])
        assert not list(db.execute("SELECT * FROM proposals_seen")) and not store.rows()
        assert session.enqueue([fail, proposal(2)]) == 1
        assert session.enqueue([fail, proposal(2)]) == 0
        assert len(store.rows()) == 1
        assert dict(db.execute("SELECT * FROM evaluation_counts"))["failed_fits"] == 1
        assert list(db.execute("SELECT failed IS NOT NULL FROM proposals_seen ORDER BY rowid")) == [(1,), (0,)]
        for malformed in (dict(fail, terminal_reason="needs_solver"), dict(fail, executable={})):
            with pytest.raises(ValueError):
                session.enqueue([malformed])
        drain_checks(session)
        session.refresh()
        assert session.entry_ids == [ENTRY]

def test_private_consolidation_resumes_after_chunk_without_touching_source(catalog, tmp_path, monkeypatch):
    from oeis_learn import consolidate
    from oeis_learn.evaluation import CurrentArchive
    from fixtures.qualification_cases import entries, proposal
    from fixtures.drivers import advance_check
    import hashlib

    root = catalog(entries())
    source = tmp_path / "source"
    dest = tmp_path / "prepared"
    def tree():
        return {p.relative_to(source): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in source.rglob("*") if p.is_file()}

    with CurrentArchive(root, source) as live:
        live.guard_rewrites = False
        live.enqueue([proposal(1)])
        live.publish({}, {}, lambda: 0)
        assert advance_check(live)
        live.enqueue([proposal(2)])
        live.publish({}, {}, lambda: 0)
        with pytest.raises(ValueError, match="stopped"):
            consolidate.study(source, root)
    before = tree()
    report = consolidate.study(source, root)
    assert report["operation"] == "inspected" and not report["blockers"]
    assert [r["generation"] for r in report["generations"]] == [2, 1]
    assert before == tree()
    with pytest.raises(ValueError, match="digest"):
        consolidate.study(source, root, dest, "f"*64)
    with pytest.raises(ValueError, match="overlap"):
        consolidate.study(source, root, source / "bad", report["digest"])
    alt = tmp_path / "link"
    alt.symlink_to(source, target_is_directory=True)
    with pytest.raises(ValueError, match="alias"):
        consolidate.study(source, root, alt, report["digest"])
    real = consolidate._copy
    calls = 0
    def cut(*args):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("disk full")
        real(*args)
    with monkeypatch.context() as patch:
        patch.setattr(consolidate, "_copy", cut)
        with pytest.raises(OSError, match="full"):
            consolidate.study(source, root, dest, report["digest"])
    assert not dest.exists() and before == tree()
    ready = consolidate.study(source, root, dest, report["digest"])
    assert ready["operation"] == "prepared" and not ready["unaccounted"]
    assert ready == consolidate.study(source, root, dest, report["digest"])
    from qualification_replay import verify_routes
    verify_routes(source, dest, ready)
    private = dest / "job.json"
    intact = private.read_bytes()
    private.write_bytes(b"{}")
    with pytest.raises(ValueError, match="unrelated destination"):
        consolidate.study(source, root, dest, report["digest"])
    private.write_bytes(intact)
    with CurrentArchive(root, dest) as live:
        assert live.generation == 2
        while advance_check(live):
            pass
        assert len(list(live.deliveries())) == 2
        live.publish({}, {}, lambda: 0)
    assert before == tree()
    with CurrentArchive(root, dest) as live:
        assert live.generation == 3 and not live.ledger.pending()
