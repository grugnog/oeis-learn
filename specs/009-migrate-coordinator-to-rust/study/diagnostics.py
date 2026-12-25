"""Separate observations outside adoption timing. Never persist row payloads."""
import argparse
from contextlib import contextmanager
from collections import defaultdict
from collections import Counter
import json
import os
from pathlib import Path
import tempfile
from time import monotonic_ns
from oeis_learn import workers
from oeis_learn.run import Run
from oeis_learn.evaluation import FittedReplay
from oeis_learn.publication import Publisher
from oeis_learn.training_snapshot import CurrentTraining
from workload import execute
from scripts.profile_workload import offer_cohort


def diagnostic(opts):
    offers,uses,withdrawals={},[],{}
    metrics=Counter()
    profiles={}
    started=[None]
    totals={}
    if opts.detail:
        os.environ.update(OEIS_PHASE_TIMING="1",OEIS_HANDOFF_METRICS="1")
    if opts.wire is not None:
        workers._EVALUATION_WIRE=opts.wire
    if opts.serial:
        workers._OVERLAP=False
    if opts.slice:
        original=FittedReplay.__init__
        def init(self,*args,**kwargs):
            if opts.slice=="adaptive":
                original(self,*args,**kwargs)
                self.ledger._adaptive=True
            else:
                kwargs["slice_limit"]=int(opts.slice)
                original(self,*args,**kwargs)
        FittedReplay.__init__=init
    if opts.live:
        fit=Run._fit_result
        def observe(self,stage,job,reply):
            metrics[stage+"."+reply["outcome"]]+=1
            metrics[job["origin"]["operation"]]+=1
            return fit(self,stage,job,reply)
        Run._fit_result=observe
    if opts.measure:
        # Time the last successful outer release, never a savepoint.
        observed=[]
        def pressure(owner, event):
            state=owner.ledger.stats()
            remaining=owner.db.execute("SELECT coalesce(sum(recipients),0) FROM work_load").fetchone()[0]
            point={key:state[key] for key in ("pending","oldest_age","parked","work_added","work_removed")}
            observed.append(dict(event=event,recipients=remaining,**point))
        admitting=FittedReplay.enqueue
        def intake(self,*args,**kwargs):
            accepted=admitting(self,*args,**kwargs)
            pressure(self,"enqueue")
            return accepted
        FittedReplay.enqueue=intake
        finish=FittedReplay._batch
        latencies=[]
        first_seen={}
        by_class=defaultdict(list)
        @contextmanager
        def commit(self,kind,items):
            t=monotonic_ns()
            with finish(self,kind,items):
                yield
            if kind!="reply":
                return
            now=monotonic_ns()
            pressure(self,"release")
            if started[0] is None:
                started[0]=t
            for job, payload in items:
                queue=job["lease"].queue
                by_class[queue].append(now)
                if job.get("sent_ns") is not None:
                    _,wait,work=payload
                    latencies.append(now-job["sent_ns"]-wait-work)
            for row,entry in self.db.execute(
                    """SELECT u.verdict,v.entry FROM learning_use u JOIN recipient_verdicts v
                       ON v.id=u.verdict WHERE u.rowid>? ORDER BY u.rowid""",(len(offers),)):
                offers.setdefault(row,now)
                first_seen[row]=entry
            for row, in self.db.execute("SELECT verdict FROM membership_events WHERE kind='withdrawal'"):
                withdrawals.setdefault(row,now)
            metrics["reply_ns"]+=now-t
            profiles.update(self.profile)
            metrics["polls"]+=1
            metrics["replies"]+=len(items)
            metrics["max_group"]=max(len(items),metrics["max_group"])
            if self.sql_profile is not None:
                for k,v in self.sql_profile.items():
                    metrics[k]=v
        FittedReplay._batch=commit
        applied=CurrentTraining.apply
        def update(self,*a,**kw):
            result=applied(self,*a,**kw)
            if result:
                now=monotonic_ns()
                # One ordered usage per charged occurrence, including repeats.
                previous=Counter(v for v,_ in uses)
                for vid,count in self._db.execute("SELECT verdict,used FROM learning_use WHERE used>0"):
                    uses.extend([(vid,now)]*(count-previous[vid]))
            return result
        CurrentTraining.apply=update
        pub=Publisher.publish
        def publish(self,*a,**kw):
            t=monotonic_ns()
            result=pub(self,*a,**kw)
            metrics["publication_ns"]+=monotonic_ns()-t
            return result
        Publisher.publish=publish
        save=Run.save
        def seen(self,*a,**kw):
            pressure(self.archive,"save")
            s=self.archive.stats()
            for k in ("audits_deferred","audits_finished","pending_audits","new_verdicts","new_eligible","slices",
                      "reused","pairs","used_entries","offered_entries","sampled_entries","comparison_guest_calls"):
                metrics[k]=s[k]
            totals.update(self.timing.snapshot() if self.timing.enabled else {})
            return save(self,*a,**kw)
        Run.save=seen
    with tempfile.TemporaryDirectory() as path:
        result=execute(Path(path),"live" if opts.live else "mixed")
    if opts.measure:
        start=started[0]
        result["cohort"]=offer_cohort(offers,uses,withdrawals,start_ns=start,end_ns=start+opts.horizon*10**9)
        result["measured"]=metrics
        result["samples"]={key:(value["count"],value["total"]) for key,value in profiles.items()}
        result["boundary"]=[v for v in observed if v["event"]!="release"]
        result["peaks"]={k:max(v[k] for v in observed) for k in ("pending","oldest_age","recipients")}
        assert all(v["pending"]==v["work_added"]-v["work_removed"] for v in observed)
        result["phases"]=totals.get("phase_ns")
        result["latency_ns"]=latencies
        result["service"]={k:[len(times),max((b-a for a,b in zip(times,times[1:])),default=None)]
                           for k,times in by_class.items()}
        result["first_entry_uses"]=len({first_seen[vid] for vid,now in uses if now<=start+opts.horizon*10**9})
        assert len(uses)==result["usage"][-1] and len(offers)==result["usage"][0]
    if opts.live:
        result["fits"]=metrics
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--serial",action="store_true")
    p.add_argument("--wire",type=int)
    p.add_argument("--measure",action="store_true")
    p.add_argument("--detail",action="store_true")
    p.add_argument("--slice",choices=["512","adaptive"])
    p.add_argument("--live",action="store_true")
    p.add_argument("--horizon",type=int,default=10)
    diagnostic(p.parse_args())
