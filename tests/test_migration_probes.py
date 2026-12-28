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
    entry, structure, audit, rule, prompt, target, verdict = db.execute("""
        SELECT m.entry,m.structure,m.audit_id,p.rule,q.value,t.value,v.value
        FROM discovery_members m JOIN clean_events e ON e.id=m.audit_id
        JOIN clean_results r ON r.id=e.result JOIN clean_programs p ON p.id=r.program
        JOIN clean_objects q ON q.id=r.prompt JOIN clean_objects t ON t.id=p.target
        JOIN clean_objects v ON v.id=r.verdict WHERE m.structure LIKE '%(loop %'""").fetchone()
    q, terms, tokens = json.loads(verdict), json.loads(prompt), json.loads(target)
    policy = "visible-loop/v2"
    signature = digest(encode([entry, structure, rule, [], terms, q["policy"]]))
    rank = [-q["matched"], len(tokens), "[]", audit]
    block = [[entry, structure, rank, terms, tokens, q["held_out"], q["band"], "{}"]]
    bundle["training_snapshot"] = dict(policy=["ordered-training/v1", q["policy"], policy],
                                       generation=bundle["generation"], revision=bundle["revision"],
                                       rows=[base64.b64encode(zlib.compress(encode(block).encode())).decode()])
    bundle["loop_pool"] = dict(policy=policy, records=[[entry, structure, audit, signature, None, 0, False]])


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
