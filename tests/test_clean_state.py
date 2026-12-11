import json
import sqlite3
from contextlib import closing

import pytest

from oeis_learn import compact, qualification


def test_compact_objects_resolve_collisions_and_share_selected_programs(monkeypatch):
    monkeypatch.setattr(compact, "fingerprint", lambda value: b"collision")
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("CREATE TABLE generations(id INTEGER PRIMARY KEY); CREATE TABLE info(key,value);"
                         "CREATE TABLE rules(id TEXT PRIMARY KEY);"+compact.SCHEMA)
        core = dict(assignment=["3"], literals=["3"], target=[4,5], prompt=[["0","3"]],
                    qualification={"eligible":False,"band":None,"held_out":0,"stop_reason":"mismatch","checked_indices":["0"]},
                    storage_format=6)
        for i in range(3):
            payload = qualification.encode(dict(core,attempt=i))
            key = qualification.identifier("A000001", "program", "rules", b"wasm",payload)
            compact.put(db,qualification.AuditRow(key,1,"A000001","program","rules",b"wasm",payload,0))
        assert db.execute("SELECT count(*) FROM clean_results").fetchone()==(1,)
        assert db.execute("SELECT count(*) FROM clean_programs").fetchone()==(1,)
        assert db.execute("SELECT count(*) FROM clean_events").fetchone()==(3,)
        for row in db.execute("SELECT * FROM qualification_audits"):
            audit = qualification.AuditRow(*row)
            assert qualification.identifier(audit.entry,audit.structure,audit.rule,audit.wasm,
                                            qualification.encode(json.loads(audit.payload)))==audit.id


def test_lineage_is_separate_immutable_and_replayable(tmp_path):
    original=dict(disposition="equivalent",version="typed/v1",original={"structure":"raw"},proposed={"structure":"selected"})
    with closing(compact.Lineage(tmp_path)) as history:
        first=history.store(original)
        assert history.store(original)==first
        history.flush()
    assert "raw" not in json.dumps(first)
    assert compact.expand(first,(tmp_path,))==original
    with closing(sqlite3.connect(tmp_path / "lineage.sqlite")) as db:
        with db:
            db.execute("UPDATE rewrites SET data=X'00'")
    with pytest.raises(ValueError,match="changed rewrite"):
        compact.expand(first,(tmp_path,))


def test_conversion_continues_checkpoint_and_reopens_without_history(catalog,tmp_path,monkeypatch):
    import torch
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run
    from oeis_learn.state import load_checkpoint, replay, saved_status

    root = catalog({"A000001":[(i,i) for i in range(24)],"A000002":[(i,i+1) for i in range(24)]})
    source, dest, history = (tmp_path / p for p in ("source","clean","cold"))
    with Run(root,source,"cpu",seed=11,forensic=True) as run:
        prompts=run.page()
        for expr in ("$index","(add $index (int 0))","(int 0)"):
            run.submit(prompts[0],f"(program (return {expr}))")
        run.drain()
    args=(root,source,dest,history)
    before=cleaner.selected(source,1)
    src_bundle=load_checkpoint(source/before[2],before[0]["checkpoint_digest"])
    assert src_bundle["learner"]["optimizer"]["state"]
    assert cleaner.clean_state(*args,dry_run=True)["pin"]["learner"]=="continue"
    assert not dest.exists() and not history.exists()
    monkeypatch.setattr(cleaner,"BATCH",1)
    def stop(n):
        raise InterruptedError(n)
    with pytest.raises(InterruptedError):
        cleaner.clean_state(*args,after_batch=stop)
    assert not dest.exists()
    result=cleaner.clean_state(*args)
    assert cleaner.clean_state(*args,verify_only=True)==result
    assert cleaner.selected(source,1)==before
    clean_bundle=load_checkpoint(dest/"generation-00000001.pt",result["checkpoint_digest"])
    for key in ("search","learning"):
        assert clean_bundle["rng"][key]==src_bundle["rng"][key]
    assert torch.equal(clean_bundle["rng"]["torch"],src_bundle["rng"]["torch"])
    assert clean_bundle["catalog_order_cursor"]==src_bundle["catalog_order_cursor"]
    assert clean_bundle["pending_search"]==src_bundle["pending_search"]
    for k in ("encoder","writer"):
        assert all(torch.equal(v,clean_bundle["learner"][k][name]) for name,v in src_bundle["learner"][k].items())
    for k,values in src_bundle["learner"]["optimizer"]["state"].items():
        for name,tensor in values.items():
            assert torch.equal(tensor,clean_bundle["learner"]["optimizer"]["state"][k][name])
    assert result["eligible_representatives"]==1
    assert result["events"]>result["distinct_evaluations"]
    assert any(r["rewrite"]["original"]["structure"].find("(add ")>=0 for r in saved_status(dest,"A000001")["qualifications"])
    history.rename(tmp_path/"offline")
    assert saved_status(dest,"A000001")["first_solution"]
    assert any(row["outcome"]=="pass" for row in replay(root,dest,"A000001"))
    with Run(root,dest,"cpu") as run:
        start=run.writer.version
        run.update_learner(1)
        assert run.writer.version==start+1
    assert saved_status(dest)["clean_source"]==before[0]
