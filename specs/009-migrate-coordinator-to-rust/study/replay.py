"""Private streams contain authentic replies. Export only aggregate observations."""
import base64
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace

from fixtures.evaluation import coordinator_inputs, evaluate
from oeis_learn.evaluation import FittedReplay, worker_slice
from oeis_learn import _native


def digest(value):
    def blob(b):
        return hashlib.sha256(b).hexdigest()
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=blob).encode()).hexdigest()


def boundary(session):
    out = dict(roots=session.publisher.verify())
    for table in ("work_items","work_pages","work_gaps","work_load","work_flow","work_clock",
                  "membership_events","origin_summary","recipient_verdicts","current_examples","visible_queue"):
        if session.db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone():
            out[table]=digest(session.db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall())
    return out


def same(i, expected, actual):
    if actual != expected:
        for k in sorted(set(actual).union(expected)):
            if expected.get(k)!=actual.get(k):
                raise ValueError((i,k,expected.get(k),actual.get(k)))


def verify(db,catalog):
    for evaluation, raw in db.execute("SELECT id,binding FROM fitted_evaluations"):
        ref=evaluate(catalog,json.loads(raw)["executable"])
        actual=dict(db.execute("SELECT entry,result FROM recipient_verdicts WHERE evaluation=?",(evaluation,)))
        assert set(actual)==set(ref["checks"])
        for k, check in ref["checks"].items():
            result=json.loads(actual[k])
            same(k,check,{key:result[key] for key in check})


def replay(root,case,mode,size=256,group=8):
    file=root/"frames"
    capture=mode=="capture"
    stream=[] if capture else json.loads(file.read_text())
    folder=root/"inputs"
    if capture:
        folder.mkdir(parents=True)
        catalog,props=coordinator_inputs(folder,case)
        (root/"proposals").write_text(json.dumps(props))
    else:
        catalog,props=folder/"catalog",json.loads((root/"proposals").read_text())
    times=[]
    x=Counter()
    with tempfile.TemporaryDirectory() as d, FittedReplay(
        catalog,Path(d)/"state",timing=SimpleNamespace(enabled=mode!="off"),slice_limit=size,
    ) as s:
        assert s.enqueue(props)==len(props)
        index=0
        while True:
            leases=[]
            with s._batch("claim",leases):
                s._claim_into(leases,8)
            if not leases:
                break
            jobs=[s.job(l) for l in leases]
            if capture:
                start=time.process_time_ns()
                frames=[worker_slice(s.worker,j) for j in jobs]
                x["worker"]+=time.process_time_ns()-start
                item=dict(claims=[digest(asdict(l)) for l in leases],
                          frames=[[base64.b64encode(v).decode() for v in row] for row in frames])
                stream.append(item)
            else:
                item=stream[index]
                same(index,dict(enumerate(item["claims"])),{i:digest(asdict(l)) for i,l in enumerate(leases)})
                frames=[[base64.b64decode(v) for v in row] for row in item["frames"]]
            batch=list(zip(jobs,frames))
            x["wire"]+=sum(sum(map(len,row)) for row in frames)
            x["replies"]+=len(batch)
            for pos in range(0,len(batch),group):
                b=batch[pos:pos+group]
                begin,cpu=time.monotonic_ns(),time.process_time_ns()
                s.complete_batch(b)
                x["cpu"]+=time.process_time_ns()-cpu
                elapsed=time.monotonic_ns()-begin
                times.extend([elapsed]*len(b))
                x["wall"]+=elapsed
            if capture:
                item["boundary"]=boundary(s)
            elif mode in ("check","oracle"):
                same(index,item["boundary"],boundary(s))
            index+=1
        assert index==len(stream) and s.ledger.pending()==0
        if capture:
            file.write_text(json.dumps(stream))
        if mode=="oracle":
            verify(s.db,catalog)
        result=s.stats()
        for k in ("programs","pairs","guest_calls","checked","reused","slices","sql_reply_commit_ns"):
            x[k]=result.get(k)
        x["roots"]=digest(s.publisher.verify())
        assert x["roots"]==digest(stream[-1]["boundary"]["roots"])
        x["resolved"]=s.db.execute("SELECT count(*) FROM recipient_verdicts").fetchone()[0]
        x["commit"]=times
        x["batches"]=index
        print(json.dumps(dict(x,case=case,size=size,group=group,mode=mode,revision=_native.build_revision())),flush=True)


if __name__=="__main__":
    replay(Path(sys.argv[1]),sys.argv[2],sys.argv[3],*map(int,sys.argv[4:]))
