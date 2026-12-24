"""Review requests belong to the publisher and cannot own training state."""

import json

from oeis_learn import _native, attribution, review
from oeis_learn.evaluation import CurrentArchive

PROGRAM = "(program (return $index))"


def add_history(session, count=1, missing=False):
    session.db.execute("""CREATE TABLE historical_audits(
        id TEXT PRIMARY KEY, generation, entry, representative, status, reason, prefix, matched, data TEXT, verdict TEXT)""")
    original = dict(structure=PROGRAM, assignment=[],
                    executable=json.loads(_native.frozen_package(PROGRAM, [])))
    for i in range(count):
        data = dict(binding=original, history=None, origin=attribution.origin("model"))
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
        frames = session.execute(lease)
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
    counts = dict(current=True, fast_workers=1, solver_workers=1, check_workers=1)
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


def test_migrated_fit_drains_and_training_advances(stopped_publication, tmp_path, capsys):
    from oeis_learn.cli import main
    from oeis_learn.run import Run

    old = stopped_publication
    new = tmp_path / "active"
    args = ["migrate", "--state", str(old.state), "--catalog", str(old.catalog), "--destination", str(new)]
    capsys.readouterr()
    assert main([*args, "--preview"]) == 0
    digest = json.loads(capsys.readouterr().out)["digest"]
    assert main([*args, "--apply", digest]) == 0
    with Run(old.catalog, new, "cpu", current=True, fast_workers=1, solver_workers=1, check_workers=1,
             training_batch_size=8) as run:
        version = run.writer.version
        run.drain()
        run.batch()
        run.drain()
        assert run.writer.version > version
    with Run(old.catalog, new, "cpu", current=True, fast_workers=1, solver_workers=1, check_workers=1) as resumed:
        assert resumed.writer.version > version
        assert resumed.archive.publisher.verify()
