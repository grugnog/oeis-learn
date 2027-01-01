"""Review requests belong to the publisher and cannot own training state."""

import json

from fixtures.drivers import drain_checks, drain_run
from oeis_learn import _native, attribution, review
from fixtures.publication import create_history
from oeis_learn.evaluation import CurrentArchive


PROGRAM = "(program (return $index))"


def add_history(session, count=1, missing=False):
    create_history(session.db)
    original = dict(structure=PROGRAM, assignment=[],
                    executable=json.loads(_native.frozen_package(PROGRAM, [])))
    for i in range(count):
        data = dict(binding=original, history=dict(original=original), origin=attribution.origin("model"))
        session.db.execute("INSERT INTO historical_audits VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                           (f"p{i}", 1, f"A{i+1:06}", 1, "pending", "cap", 0, 10001, json.dumps(data)))
    if missing:
        session.db.execute("INSERT INTO historical_audits VALUES('missing',1,'A999999',0,'unavailable',"
                           "'missing',0,0,'{}',NULL)")


def save(session):
    session.publish(dict(model_version=0), {}, lambda: 0)


def test_disabled_review_offline_finite_and_repeat(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(j, j) for j in range(60)] for i in (1, 2)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add_history(session, 2, missing=True)
        service = review.Service(session)
        assert service.tick() == 0 and not session.ledger.pending()
        save(session)
    head = sorted((state / "recovery").glob("*.commit"))
    preview = review.preview(state, root, "qualify")
    assert preview["eligible"] == 0 and preview["stale"] == 2 and preview["unavailable"] == 1
    assert head == sorted((state / "recovery").glob("*.commit"))
    first = review.command("start", state, catalog=root, operation="qualify", scope="once")
    assert first["state"] == "complete" and first["unavailable"] == 1
    with CurrentArchive(root, state) as session:
        assert session.entry_ids == ["A000001", "A000002"]
        roots = session.publisher.verify()
        calls = session.stats()["guest_calls"]
    assert review.preview(state, root, "qualify")["stale"] == 0
    again = review.command("start", state, catalog=root, operation="qualify", scope="once")
    assert again["state"] == "complete" and again["completed"] == 0
    with CurrentArchive(root, state) as session:
        assert session.publisher.verify() == roots
        assert session.stats()["guest_calls"] == calls


def test_live_limits_pause_cancel_and_superseded_lease(catalog, tmp_path):
    state = tmp_path / "state"
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    with CurrentArchive(root, state) as session:
        add_history(session)
        service = review.Service(session)
        save(session)
        msg = review.command("start", state, catalog=root, operation="both", scope="follow", workers=1, budget=1)
        ident = msg["id"]
        assert msg["requested"] == "running"
        assert not session.ledger.pending()
        assert service.tick() == 0
        assert service.report(ident)["waiting"] == "space"
        review.command("pause", state, identity=ident)
        service.tick()
        assert service.report(ident)["state"] == "paused"
        review.command("resume", state, identity=ident, budget=1 << 20)
        assert service.tick() == 1
        lease = session.claim()
        assert lease.queue == "maintenance"
        frames = session.worker.advance(lease)
        review.command("cancel", state, identity=ident)
        service.tick()
        session.receive(lease, frames)
        assert session.publisher.training().entry_ids == []
        assert not session.ledger.pending()
        save(session)
    assert review.command("status", state, identity=ident)["state"] == "canceled"


def test_simplify_only_stages_unverified_change(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as session:
        add_history(session)
        save(session)
    done = review.command("start", state, catalog=root, operation="simplify", scope="once")
    assert done["state"] == "complete"
    with CurrentArchive(root, state) as session:
        assert not session.entry_ids
        assert not session.stats()["guest_calls"]
        assert session.db.execute("SELECT count(*) FROM review_history").fetchone()[0] == 1


def test_live_review_settings_and_controls_survive_exit(catalog, tmp_path, capsys):
    from oeis_learn.cli import main
    from oeis_learn.run import Run

    state = tmp_path / "state"
    root = catalog({"A000001": [(n, n) for n in range(40)]})
    counts = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with Run(root, state, "cpu", seed=1, maintenance="follow", review_workers=1, review_bytes=8800,
             **counts) as run:
        assert run.progress()["maintenance"]["mode"] == "follow"
    with Run(root, state, "cpu", **counts) as resumed:
        assert resumed.maintenance == dict(mode="follow", workers=1, budget=8800)
        assert not resumed.archive.ledger.pending()
    capsys.readouterr()
    assert main(["review", "preview", "--state", str(state), "--catalog", str(root), "--operation", "both"]) == 0
    assert json.loads(capsys.readouterr().out)["stale"] == 0
    assert main(["status", "--state", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["maintenance"]["mode"] == "follow"


def test_activation_preserves_scoring_and_training_advances(stopped_publication, tmp_path, capsys):
    from oeis_learn.cli import main
    from oeis_learn.run import Run

    old = stopped_publication
    new = tmp_path / "active"
    args = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog),
            "--destination", str(new), "--stage", str(tmp_path/"stage")]
    capsys.readouterr()
    assert main([*args, "--preview"]) == 0
    digest = json.loads(capsys.readouterr().out)["digest"]
    assert main([*args, "--apply", digest]) == 0

    def score(state, generation):
        capsys.readouterr()
        assert main(["score-model", "--state", str(state), "--generation", str(generation)]) == 0
        return json.loads(capsys.readouterr().out)

    before, after = score(old.state, 1), score(new, 1)
    assert before["score"] == after["score"]
    assert before["compact_weights_sha256"] == after["compact_weights_sha256"]
    assert after["generation"] == 1 and after["model_version"] == before["model_version"]
    with Run(old.catalog, new, "cpu", fast_workers=1, solver_workers=1, check_workers=1,
             training_batch_size=8) as run:
        version = run.writer.version
        drain_run(run)
        run.batch()
        drain_run(run)
        assert run.writer.version > version
    with Run(old.catalog, new, "cpu", fast_workers=1, solver_workers=1, check_workers=1) as resumed:
        assert resumed.writer.version > version
        assert resumed.archive.publisher.verify()


def test_follow_watermark_and_reduced_limit_preserve_ready_cursor(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(n,n) for n in range(70)] for i in (1, 2)})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as run:
        add_history(run)
        service = review.Service(run)
        save(run)
        ident = review.command("start", state, catalog=root, operation="qualify", scope="follow")["id"]
        service.tick()
        drain_checks(run)
        service.tick()
        assert service.report(ident)["state"] == "following"
        run.db.execute("""INSERT INTO historical_audits SELECT 'p2',2,'A000002',representative,status,
                       reason,prefix,matched,data,NULL FROM historical_audits WHERE id='p0'""")
        assert service.tick() == 1
        key, = run.db.execute("SELECT id FROM work_items").fetchone()
        review.command("resume", state, identity=ident, budget=1)
        service.tick()
        assert run.claim() is None and run.ledger.pending() == 1
        review.command("resume", state, identity=ident, budget=1 << 20)
        service.tick()
        lease = run.claim()
        assert lease.work_id == key
        run.receive(lease, run.worker.advance(lease))
        drain_checks(run)
        service.tick()
        assert service.report(ident)["completed"] == 2


def test_review_survives_a_new_alternative_for_the_same_entry(catalog, tmp_path):
    root = catalog({"A000001": [(n,n) for n in range(34)]})
    state = tmp_path / "state"
    with CurrentArchive(root, state) as run:
        add_history(run)
        service = review.Service(run)
        save(run)
        ident = review.command("start", state, catalog=root, operation="both")["id"]
        service.tick()
        lease = run.claim()
        late = run.worker.advance(lease)
        run.enqueue([dict(run="new", cursor=1, entry="A000001", solver="fast", model_version=1,
                          policy="live", origin=attribution.origin("model"), rng_ref="new/1",
                          structure="(program (return (select (eq $index (param.get p0)) (int 0) $index)))", assignment=["40"])])
        drain_checks(run)
        assert run.publisher.training().entry_ids == ["A000001"]
        newer = run.publisher.verify()
        run.receive(lease, late)
        service.tick()
        assert service.report(ident)["stale"] == 0
        drain_checks(run)
        service.tick()
        assert service.report(ident)["completed"] == 1
        assert newer["generation"] + 1 == run.publisher.generation
        assert len(run.publisher.training().support) == 2


def test_live_simplification_returns_to_training_between_items(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(j, j) for j in range(25)] for i in range(1, 4)})
    state = tmp_path / "review"
    with CurrentArchive(root, state) as session:
        add_history(session, 3)
        service = review.Service(session)
        save(session)
        ident = review.command("start", state, catalog=root, operation="simplify", workers=1)["id"]
        assert service.tick() == 1
        assert service.report(ident)["remaining"] == 2
        save(session)
    result = review.command("resume", state, identity=ident)
    assert result["state"] == "complete" and result["completed"] == 3


def test_review_rotation_priority_and_per_job_cost(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(j, j) for j in range(27)] for i in range(1, 4)})
    state = tmp_path / "rotation"
    with CurrentArchive(root, state) as session:
        add_history(session, 3)
        db = session.db
        db.execute("UPDATE historical_audits SET reason='incomplete_coverage' WHERE entry='A000002'")
        db.execute("""UPDATE historical_audits SET data=json_set(data,'$.coverage.count',250000),
                    reason='legacy_cap' WHERE entry='A000003'""")
        db.execute("""INSERT INTO historical_audits SELECT 'p3',generation,entry,0,status,reason,
                      prefix,matched,data,NULL FROM historical_audits WHERE id='p2'""")
        assert [entry for _,entry,_ in review.sources(db, "qualify")] == [
            "A000003", "A000001", "A000002", "A000003"]
        service = review.Service(session)
        save(session)
        job = review.command("start", state, catalog=root, operation="qualify", workers=1)["id"]
        service.tick()
        lease = session.claim()
        session.receive(lease, session.worker.advance(lease))
        busy = service.report(job)
        assert busy["stage"] == "qualify"
        assert busy["cost"]["slices"] == 1 and busy["cost"]["guest_calls"] == len(session.index.prompt("A000003"))
        drain_checks(session)
        service.tick()
        save(session)
    done = review.command("resume", state, identity=job)
    assert done["completed"] == 4 and done["stage"] == "complete"
    assert done["cost"]["pairs"] == 3 * 27
    assert done["cost"]["fuel"] > 0 and done["cost"]["slices"] >= 8
    assert done["last_commit"] and done["reserved"] == 0
