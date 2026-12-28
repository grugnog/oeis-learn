"""Exercise old sampling state inside a sealed generation, never the training source."""

import base64
import hashlib
import json
import zipfile
import zlib

import pytest

from fixtures.format6 import stopped, digest, encode
from oeis_learn import migration
from scripts import migrate_storage as operator


def waiting(db, bundle):
    policy = "visible-loop/v2"
    winners = {}
    for entry, structure, audit, rule, assignment, prompt, target, verdict in db.execute("""
        SELECT e.entry,s.value,e.id,p.rule,a.value,q.value,t.value,v.value
        FROM clean_events e JOIN clean_results r ON r.id=e.result
        JOIN clean_programs p ON p.id=r.program JOIN clean_objects s ON s.id=p.structure
        JOIN clean_objects a ON a.id=p.assignment JOIN clean_objects q ON q.id=r.prompt
        JOIN clean_objects t ON t.id=p.target JOIN clean_objects v ON v.id=r.verdict
        ORDER BY e.generation,e.rowid"""):
        q, terms, tokens = json.loads(verdict), json.loads(prompt), json.loads(target)
        if not q["eligible"]:
            continue
        key = entry, structure
        rank = [-q["matched"], len(tokens), assignment, audit]
        if key not in winners or rank[:3] < winners[key][0][2][:3]:
            signature = digest(encode([entry, structure, rule, json.loads(assignment), terms, q["policy"]]))
            row = [entry, structure, rank, terms, tokens, q["held_out"], q["band"], "{}"]
            winners[key] = row, signature
    block = [row for row, _ in winners.values()]
    records = [[row[0], row[1], row[2][-1], signature, None, 0, False]
               for row, signature in winners.values() if "(loop " in row[1]]
    bundle["training_snapshot"] = dict(policy=["ordered-training/v1", q["policy"], policy],
                                       generation=bundle["generation"], revision=bundle["revision"],
                                       rows=[base64.b64encode(zlib.compress(encode(block).encode())).decode()])
    bundle["loop_pool"] = dict(policy=policy, records=records)


def test_verified_sampling_retirement(catalog, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow")
    src = stopped(catalog, tmp_path, customize=waiting, loop=True)
    work = tmp_path/"work"
    work.mkdir()
    monkeypatch.setattr(operator, "_build", lambda: {"build": "local"})
    old = src.state/"generation-00000002.pt"
    original = hashlib.sha256(old.read_bytes()).digest()
    blocked = tmp_path/"blocked"
    blocked.mkdir()
    first = operator.run("preflight", src.state, src.catalog, blocked)
    assert first["capacity"]["blockers"] == {"drain_loop_probes": 1}
    assert not (blocked/"preflight-pins.json").exists()
    result = operator.run("prepare-if-ready", src.state, src.catalog, work,
                          rehearsal=first["rehearsal"], retire_loop_probes=True)
    assert result["operation"] == "prepared"
    with zipfile.ZipFile(work/"review.zip") as evidence:
        report = json.loads(evidence.read("preflight.json"))
    assert report["automatic_preparation"]["allowed"] and report["rehearsal"] == first["rehearsal"]
    loops = report["capacity"]["loop_probes"]
    assert not report["capacity"]["blockers"] and loops["waiting"] == 1 and not loops["dispatched"]
    assert loops["retired"] and len(loops["digest"]) == 64
    assert operator.run("prepare", src.state, src.catalog, work)["digest"] == result["digest"]
    stage = json.loads((work/"stage"/"preview.json").read_bytes())
    assert stage["pending"]["loop_probes"] == loops and not stage["pending"]["blockers"]
    assert hashlib.sha256(old.read_bytes()).digest() == original
    assert not (work/"new").exists()


@pytest.mark.parametrize("index,wrong", [(1,"bad"),(2,"a"*64),(3,"b"*64),(4,0),(5,1),(6,1)])
def test_corrupt_probe_cannot_be_retired(catalog, tmp_path, index, wrong):
    def damage(db, bundle):
        waiting(db, bundle)
        bundle["loop_pool"]["records"][0][index] = wrong
    src = stopped(catalog, tmp_path, customize=damage, loop=True)
    with pytest.raises(ValueError, match="loop"):
        migration.migrate(src.state, src.catalog, tmp_path/"new", retire_loop_probes=True, estimate=True)


@pytest.mark.parametrize("bad_stage", [False, True])
def test_blocked_before_target(catalog, tmp_path, monkeypatch, bad_stage):
    def job(db, bundle):
        waiting(db, bundle)
        if bad_stage:
            bundle["pending_search"]["jobs"][0] = ("untranslatable", {})
            bundle["loop_pool"]["records"][0][-2:] = [None, True]
    src = stopped(catalog, tmp_path, customize=job, loop=True)
    monkeypatch.setattr(migration, "CurrentArchive", lambda *a, **kw: pytest.fail("created target"))
    stage = tmp_path/"stage"
    result = migration.migrate(src.state, src.catalog, tmp_path/"new", stage=stage,
                               layout="sqlite", retire_loop_probes=bad_stage)
    reason = "drain_untranslatable" if bad_stage else "drain_loop_probes"
    assert result["pending"]["blockers"] == {reason: 1}
    assert "digest" not in result and not stage.exists()


@pytest.mark.parametrize("status", ["dispatched", "live", "consumed"])
def test_legacy_sampler_inventory_and_approval(catalog, tmp_path, status):
    def customize(db, bundle):
        waiting(db, bundle)
        row, = bundle["loop_pool"]["records"]
        row[4:] = [0 if status == "live" else None, None, status == "dispatched"]
    old = stopped(catalog, tmp_path, customize=customize, loop=True)
    args = old.state, old.catalog, tmp_path/"new"
    stage = tmp_path/"stage"
    result = migration.migrate(*args, stage=stage, retire_loop_probes=True)
    loops = result["pending"]["loop_probes"]
    assert loops[status] == 1 and not result["pending"]["blockers"]
    assert loops["waiting"] == 0 and loops["dispatched"] == (status == "dispatched")
    with pytest.raises(ValueError, match="retirement decision"):
        migration.migrate(*args, result["digest"], stage=stage)


@pytest.mark.parametrize("field", ["compare_rewrites", "rewrite_fallback"])
def test_sampler_retirement_cannot_drop_comparisons(catalog, tmp_path, field):
    def customize(db, bundle):
        waiting(db, bundle)
        bundle["pending_search"]["jobs"][0][1][field] = True
    src = stopped(catalog, tmp_path, customize=customize, loop=True)
    result = migration.migrate(src.state, src.catalog, tmp_path/"dest", stage=tmp_path/"stage", retire_loop_probes=True)
    assert result["pending"]["blockers"] == {"drain_rewrite_comparisons": 1}
    assert "digest" not in result and not (tmp_path/"stage").exists()


@pytest.mark.parametrize("damage", ["missing_pool", "missing_loop", "missing_other", "duplicate", "wrong_rank",
                                     "incomplete", "swapped"])
def test_complete_ordered_membership_required_before_retirement(catalog, tmp_path, damage):
    def change(db, bundle):
        waiting(db, bundle)
        snapshot = bundle["training_snapshot"]
        rows = json.loads(zlib.decompress(base64.b64decode(snapshot["rows"][0])))
        if damage == "missing_pool":
            bundle.pop("loop_pool")
        elif damage == "missing_loop":
            bundle.pop("loop_pool")
            rows.pop()
        elif damage == "missing_other":
            rows.pop(1)
        elif damage == "swapped":
            rows.reverse()
        elif damage == "duplicate":
            rows[0] = rows[1]
        elif damage == "incomplete":
            bundle["loop_pool"]["records"].clear()
        else:
            rows[0][2][-1] = "a"*64
        snapshot["rows"] = [base64.b64encode(zlib.compress(encode(rows).encode())).decode()]

    old = stopped(catalog, tmp_path, customize=change, loop=True)
    with pytest.raises(ValueError, match="loop|winner|membership"):
        migration.migrate(old.state, old.catalog, tmp_path/"dest", estimate=True, retire_loop_probes=True)


def test_retired_mixed_queue_installs_saves_and_rolls_back(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    from unittest.mock import patch
    from fixtures import format6 as producer
    from fixtures.storage_oracle import inventory
    from oeis_learn.run import Run
    from oeis_learn.workers import Workers

    # Slot zero gets a better binding in generation two. A second loop
    # is dispatched. The independent mandatory fast fit is still pending.
    shape = producer.BRANCH.replace("(program ", "(program (local $c0 control) (loop $c0 (control 0) ) ")
    monkeypatch.setattr(producer, "BRANCH", shape)

    def mixed(db, bundle):
        waiting(db, bundle)
        first, dispatched = bundle["loop_pool"]["records"]
        assert first[2] != db.execute("SELECT audit_id FROM discovery_members WHERE structure=?", (shape,)).fetchone()[0]
        dispatched[-2:] = [None, True]

    old = stopped(catalog, tmp_path, customize=mixed, loop=True)
    before = inventory(old.state)
    args = old.state, old.catalog, tmp_path/"installed"
    stage = tmp_path/"cut"
    assert migration.migrate(*args, stage=stage)["pending"]["blockers"] == {"drain_loop_probes": 2}
    opts = dict(stage=stage, layout="sqlite", rows=1, shard_groups=1, retire_loop_probes=True)

    def interrupt(point):
        if point == "committed":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, **opts, fault=interrupt)
    preview = migration.migrate(*args, **opts, resume=True)
    loops = preview["pending"]["loop_probes"]
    assert (loops["waiting"], loops["dispatched"], loops["live"], loops["consumed"]) == (1, 1, 0, 0)
    migration.migrate(*args, preview["digest"], **opts)
    with migration._read(args[-1]) as saved:
        jobs = saved.bundle["pending_search"]["jobs"]
        assert [kind for kind, _ in jobs] == ["fast"]
        assert "loop_pool" not in saved.bundle
        submitted = saved.bundle["pending_search"]["submitted"]
        counts = migration._counts(saved.db)

    sent = []
    submit = Workers.submit

    def observe(self, stage, job):
        sent.append(stage)
        return submit(self, stage, job)

    with patch.object(Workers, "submit", observe), closing(
            Run(old.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
        version = run.learner.writer.version
        with patch.object(run, "collect_results", return_value=0):
            run.update_learner(8)
            run.save()
        assert run.learner.writer.version == version + 1
    assert sent == ["fast"]
    with migration._read(args[-1]) as saved:
        assert saved.receipt["generation"] == 2
        assert saved.bundle["pending_search"]["submitted"] == submitted
        assert migration._counts(saved.db) == counts
    rollback = args[-1]/"history/epoch-0"
    with migration._read(rollback) as retained:
        assert retained.bundle["loop_pool"]["records"][0][5] == 0
        assert retained.loop_probes["digest"] == loops["digest"]
    assert inventory(old.state) == before
