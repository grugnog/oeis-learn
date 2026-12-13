#!/usr/bin/env python3
"""Offline scoping evidence from OEIS Learn format 6. Python 3.9+, no dependencies.

Run on the host, including during training. No network, CLI, learner import, database
copies, live integrity checks, or write statements. Uses short read-only queries.
Each ZIP is independently readable. The default is 30 MiB per ZIP for a 32 MiB
upload limit. Start with 00-summary.json. Timings are soft limits, including
phases, since kernel I/O and final ZIP writes can overrun.

To resize an existing export without accessing the training state, run
  python3 collect-oeis-evidence.py --repack-programs OLD_EXPORT --output NEW_DIR
Upload the new summary and program ZIPs alongside the original non-program ZIPs.
"""
import argparse
import hashlib
import json
import math
import os
import platform
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
import zlib
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

M = 1 << 20
DEFAULT_PART_MIB = 30
MAX_PART_MIB = 32
HOME = Path.home()
FOCUS = ["A083462", "A275611", "A055642", "A004925"] + ["A%06d" % n for n in range(4947, 4975)]
STOPS = {"source_end", "source_limited", "cap"}
BANDS = ("20-99", "100-999", "1000-10001")
CLOCK = time.monotonic


def enc(x, sort=False):
    return json.dumps(x, separators=(",", ":"), sort_keys=sort, allow_nan=False).encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(M), b""):
            digest.update(block)
    return digest.hexdigest()


def write_summary(out, report):
    with (out / "00-summary.json").open("x") as f:
        json.dump(report, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")


def select(d, fields):
    return {k: d[k] for k in fields.split() if k in d}


def read_json(p, limit=8*M):
    with p.open("rb") as f:
        data = f.read(limit+1)
    if len(data) > limit:
        raise ValueError("JSON larger than metadata limit")
    return json.loads(data)


def read_db(p):
    # Never use immutable=1 or copy a live WAL database. Readers see committed data.
    c = sqlite3.connect(p.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.35, isolation_level=None)
    c.execute("PRAGMA query_only=ON")
    c.execute("PRAGMA cache_size=-16384")
    return c


def query(c, sql, args=(), seconds=2.0):
    # Always release the read cursor before encoding, compression or file I/O.
    until = CLOCK() + seconds
    c.set_progress_handler(lambda: int(CLOCK() >= until), 10000)
    try:
        with closing(c.execute(sql, args)) as cur:
            return cur.fetchall()
    finally:
        c.set_progress_handler(None, 0)


def one(c, sql, args=(), default=None):
    rows = query(c, sql, args)
    return rows[0][0] if rows else default


def stamp(p):
    s = p.stat()
    return {"bytes": s.st_size, "allocated_bytes": getattr(s, "st_blocks", 0)*512,
            "mtime_utc": datetime.fromtimestamp(s.st_mtime, timezone.utc).isoformat()}


def pin(c):
    rows = query(c, """SELECT g.id,g.digest,g.summary,i.value,g.bundle FROM generations g
        JOIN info i ON i.key='revision'
        WHERE g.summary IS NOT NULL AND g.id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)
        ORDER BY g.id DESC LIMIT 1""")
    if not rows:
        raise ValueError("no completed published generation")
    g, digest, raw, rev, bundle = rows[0]
    s = json.loads(raw)
    if (s.get("save_generation") != g or s.get("catalog_revision") != rev or
            not re.fullmatch("[0-9a-f]{64}", digest or "") or not s.get("run_id")):
        raise ValueError("inconsistent save identity")
    return dict(generation=g, checkpoint_digest=digest, catalog_revision=rev,
                bundle=bundle, **select(s, "run_id model_version source_revision compact_weights_sha256")), s


class Limit(Exception):
    pass


class Parts:
    """One JSONL member per independent ZIP, cut between rows, with size headroom."""
    def __init__(self, run, name, cap):
        self.r, self.name, self.cap = run, name, cap
        self.n = self.size = self.rows = 0
        self.z = None

    def add(self, kind, data):
        self.write_row(enc(dict(kind=kind, data=data)) + b"\n")

    def write_row(self, b):
        if len(b) > self.r.part - 262144:
            raise Limit(self.name+" single record too large")
        # Allow for buffered deflate output, worst-case expansion and central directory.
        needed = len(b) + len(b)//100 + 131072
        if self.z and self.z.fp.tell()+needed >= self.r.part:
            self.close()
        if self.cap is not None and self.size + (self.z.fp.tell() if self.z else 0) + needed > self.cap:
            raise Limit(self.name+" output budget")
        if not self.z:
            self.r.space()
            self.n += 1
            self.path = self.r.out / ("%s-%03d.zip" % (self.name, self.n))
            self.z = zipfile.ZipFile(self.path, "x", zipfile.ZIP_DEFLATED, compresslevel=2)
            self.f = self.z.open(self.path.stem+".jsonl", "w")
            self.rows = 0
        self.f.write(b)
        self.rows += 1

    def close(self):
        if self.z:
            self.f.close()
            self.z.close()
            self.z = None
            self.size += self.path.stat().st_size
            self.r.register(self.path, self.rows)


METRICS = """save_generation run_id source_revision catalog_revision model_version elapsed_seconds
sequences_solved full_matches possible_extensions qualified_entries_by_band verified_structures
visible_terms_matched proposal_sources worker_failures worker_failure_causes pending_by_stage
fast_workers solver_workers check_workers solver_fit_seconds discovery_policy proposal_batch_size
training_batch_size independent_draw_rate proposal_deferrals proposal_deferral_seconds
qualification_bands qualification_stop_reasons strategy_metrics
proposal_deferrals_from_generation proposal_deferral_depths source_errors solver_capacity_skips
training_metrics tested_signatures matching_metrics recipient_audits transfer_metrics
recovery_seconds archive_recovery_seconds archive_index_checks execution_failures decoded_tokens
decoder_steps proposal_model_version qualification_policy compact_weights_sha256"""


def metrics(s):
    m = select(s, METRICS)
    if "active_workers" in s:
        m["assigned_by_stage"] = dict(Counter(w.get("stage", "?") for w in s["active_workers"]))
    if s.get("coordinator_timing"):
        m["timing"] = select(s["coordinator_timing"],
                             "phase_ns counters input_gaps archive_query_plan monotonic_ns session_start_ns")
    if s.get("worker_handoffs"):
        m["handoffs"] = select(s["worker_handoffs"], "counts histograms queued distinct_recipients")
    if s.get("random_proposals"):
        m["random"] = select(s["random_proposals"], "active_seconds policy completed_fits aborted_fits started_fits")
    if s.get("proposal_sources"):
        m["proposals"] = sum(v.get("submitted", 0) for v in s["proposal_sources"].values())
    return m


def progress_delta(a, b):
    keys = ("elapsed_seconds", "proposals", "sequences_solved", "full_matches",
            "possible_extensions", "worker_failures", "proposal_deferral_seconds")
    d = {k: b[k]-a[k] for k in keys if all(isinstance(v.get(k), (int,float)) for v in (a,b))}
    if any(v < 0 for v in d.values()) or d.get("elapsed_seconds",0) <= 0:
        return {"reset_or_invalid": True}
    t = d["elapsed_seconds"]
    if d.get("proposals"):
        d["proposals_per_s"] = d["proposals"]/t
        if "sequences_solved" in d:
            d["net_solved_per_million"] = d["sequences_solved"]*1e6/d["proposals"]
    if "sequences_solved" in d:
        d["net_solved_per_hour"] = d["sequences_solved"]*3600/t
    return d


class Collector:
    def __init__(self, opt, out):
        self.a, self.out = opt, out
        self.started = CLOCK()
        self.end = self.started + opt.seconds
        self.part = opt.part_mib*M
        self.notes = []
        self.files = []
        self.report = dict(collector=1, started_utc=datetime.now(timezone.utc).isoformat(),
            seconds_budget=opt.seconds, part_mib=opt.part_mib, files=self.files, notes=self.notes,
            program_budget_mib=opt.program_mib, model_requested=opt.include_model,
            host=dict(architecture=platform.machine(), logical_cpus=os.cpu_count(),
                      python=platform.python_version(), sqlite=sqlite3.sqlite_version),
            scope="No active validation, integrity scan, model loading or training actions. "
                  "Program rows are saved full-match audit events, including unqualified full matches. "
                  "Deduplicate by entry and program_id after filtering the same receipt. "
                  "Progress logs may extend beyond the pinned save. Gaps around saves are not publication times.")
        self.ctx = Parts(self, "01-context", 48*M)
        self.cases = Parts(self, "02-rewrites", 32*M)
        self.cat = Parts(self, "03-catalog", 48*M)
        self.prog = Parts(self, "04-programs", opt.program_mib*M)
        self.audit = None
        self.errors = Counter()
        self.samples = defaultdict(list)
        self.seen = Counter()
        self.wanted = {}
        self.eligible_ids = set()
        self.prediction_ids = set()
        self.rng = random.Random(4003)
        self.next_message = self.started
        self.histories = []

    def log(self, s):
        print("[%4ds] %s" % (CLOCK()-self.started, s), flush=True)

    def note(self, label, msg):
        s = str(msg).replace(str(HOME), "~")[:240]
        if len(self.notes) < 80:
            self.notes.append(label+" — "+s)
        self.log(label+" — "+s)

    def attempt(self, name, fn):
        try:
            return fn()
        except (OSError, sqlite3.Error, KeyError, ValueError, TypeError, Limit, IndexError,
                OverflowError, AttributeError, RuntimeError) as e:
            self.note(name, e)
            return None

    def space(self):
        if shutil.disk_usage(self.out).free < max(self.part*2, 128*M):
            raise Limit("low disk space, preserving collected evidence")

    def register(self, path, rows=None):
        size = path.stat().st_size
        if size > self.part:
            raise Limit(f"{path.name} exceeds the ZIP size limit after closing")
        self.files.append(dict(file=path.name, bytes=size, sha256=file_sha256(path), rows=rows))

    def mark(self):
        return self.started + self.a.seconds*0.10

    def check_pin(self):
        s = self.path.stat()
        if (s.st_dev,s.st_ino) != self.inode:
            raise RuntimeError("archive file replaced during collection")
        x = query(self.audit, """SELECT digest,(SELECT value FROM info WHERE key='revision')
            FROM generations WHERE id=? AND summary IS NOT NULL AND
            id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)""", (self.g,))
        if x != [(self.identity["checkpoint_digest"], self.identity["catalog_revision"])]:
            raise RuntimeError("pinned generation disappeared or changed")

    def open(self):
        self.path = self.a.state/"archive.sqlite"
        st = self.path.stat()
        self.inode = (st.st_dev,st.st_ino)
        self.audit = read_db(self.path)
        if one(self.audit,"PRAGMA user_version") != 6:
            raise RuntimeError("requires clean archive format 6, check --state")
        self.identity, saved = pin(self.audit)
        self.g = self.identity["generation"]
        self.report.update(pinned=self.identity, latest=metrics(saved))
        self.log("Pinned completed G%d. Training may continue." % self.g)
        if one(self.audit,"SELECT count(*) FROM generations WHERE id<=? AND summary IS NOT NULL",
               (self.g,)) != self.g:
            raise RuntimeError("missing completed generations before selected save")
        self.high = one(self.audit,"SELECT max(rowid) FROM clean_events") or 0
        self.check_pin()

    def inventory(self):
        a = self.a
        roots = {"state":a.state, "lineage":a.history, "pre_conversion":a.old,
            "conversion":a.cold.parent, "cold":a.cold, "cold_original":a.cold/"original",
            "cold_qualified":a.cold/"qualified", "migration":a.rebuild,
            "staging":a.rebuild/".rebuilt.requalify", "rebuilt":a.rebuild/"rebuilt",
            "observe":a.rebuild/"observe", "redraw":a.rebuild/"redraw",
            "saved_reports":a.reports}
        totals = {}
        for label, root in roots.items():
            if not root.is_dir():
                totals[label] = None
                continue
            files = {}
            for p in root.iterdir():
                if re.fullmatch(r"(?:[\w-]+\.sqlite(?:-wal|-shm|-journal)?|(?:generation|model)-\d+\.pt(?:\.pending)?|checkpoint\.pt|[\w.-]+\.receipt\.json|summary\.json|snapshot\.json|clean-pin\.json)",p.name) and not p.is_symlink():
                    try:
                        files[p.name] = stamp(p)
                    except FileNotFoundError:
                        pass
            totals[label] = sum(x["bytes"] for x in files.values())
            self.ctx.add("file_inventory", dict(location=label, files=files))
        self.report["selected_file_bytes_nonrecursive"] = totals
        for label, root in [("state", a.state),("history",a.history)]:
            if root.exists():
                fs=shutil.disk_usage(root)
                self.ctx.add("volume", dict(label=label, capacity=fs.total, free=fs.free))

        for label, path in [("conversion",a.state/"conversion.receipt.json"),
                            ("canary",a.cold.parent/"canary.receipt.json"),
                            ("migration",a.rebuild/"summary.json"),("saved_reports",a.reports/"summary.json"),
                            ("cleaning",a.cold.parent/".oeis-state.cleaning"/"progress.json")]:
            if path.is_file():
                self.attempt(label, lambda: self.receipt(label,path))

    def receipt(self, label, path):
        s = read_json(path)
        obj = select(s, """status stage converter_revision active_bytes history_bytes peak_workspace_bytes
            peak_extra_bytes checkpoint_digest original_rows comparison_retries eligible_representatives
            distinct_evaluations bound_programs events dispositions recovery_seconds invocation_seconds
            changed_rebuild_winners by_entry rebuild_workers elapsed_seconds""")
        if isinstance(s.get("rebuild"),dict):
            obj["rebuild"] = select(s["rebuild"], "original_rows canonical_templates distinct_fitted_programs "
                "eligible_representatives dispositions bands stop_reasons comparison_retries unresolved")
        if isinstance(s.get("stages"),dict):
            obj["stages"] = {k: select(v, "status seconds duration_seconds elapsed_seconds") for k,v in s["stages"].items() if isinstance(v,dict)}
        self.ctx.add("receipt",dict(location=label, metrics=obj))
        if label=="conversion":
            self.report["conversion"]=select(obj,"status active_bytes history_bytes peak_workspace_bytes original_rows comparison_retries invocation_seconds")

    def dbstats(self, label, c):
        meta = {k: one(c, "PRAGMA "+k) for k in
                ("user_version","page_count","page_size","freelist_count","journal_mode")}
        meta["location"] = label
        meta["schema"] = query(c, "SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 180")
        self.ctx.add("sqlite",meta)
        if label=="state":
            # These are recorded publication seals. Do not hash multi-GB bundles here.
            self.ctx.add("published_seals", query(c, """SELECT g.id,g.digest,g.membership,m.digest
                FROM generations g LEFT JOIN qualification_manifests m ON g.id=m.generation
                WHERE g.id<=? AND g.summary IS NOT NULL ORDER BY g.id DESC LIMIT 72""",(self.g,)))
            for name, sql in [
              ("recovery", """SELECT a.*,s.digest,t.record,r.verdict,r.band,r.held_out,r.stop_reason
                FROM clean_events e INDEXED BY clean_event_order CROSS JOIN qualification_audits a ON a.id=e.id
                JOIN clean_results r ON r.id=e.result LEFT JOIN discovery_members m ON m.audit_id=e.id
                LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?,m.entry,m.structure)
                LEFT JOIN solution_tags t ON (t.revision,t.entry,t.structure)=(?,m.entry,m.structure)
                WHERE e.generation<=? ORDER BY e.generation,e.rowid"""),
              ("membership", """SELECT m.entry FROM discovery_members m LEFT JOIN clean_events e ON e.id=m.audit_id
                LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
                LEFT JOIN clean_objects s ON s.id=p.structure WHERE m.generation<=?
                AND (e.id IS NULL OR e.representative!=1 OR e.entry!=m.entry OR s.value IS NOT m.structure) LIMIT 1""")]:
                args = [self.identity["catalog_revision"]]*(sql.count("?")-1)+[self.g]
                self.attempt("plan "+name, lambda: self.ctx.add("plan",dict(name=name, sql=sql, plan=query(c,"EXPLAIN QUERY PLAN "+sql,args))))
            self.ctx.add("execution_rules", query(c,"SELECT id,guest,payload FROM rules LIMIT 64"))
        if label=="tested":
            # Key-space probes, not a scan of the WITHOUT ROWID cache.
            previous = None
            for i in range(96):
                if CLOCK() > self.mark():
                    break
                fp = (i * (1<<128)//96).to_bytes(16,"big")
                rows = query(c,"SELECT fingerprint,identity,value FROM completed WHERE fingerprint>=? ORDER BY fingerprint,identity LIMIT 1",(fp,))
                if not rows:
                    break
                marker,key,v=map(bytes,rows[0])
                if marker==previous:
                    continue
                previous=marker
                obj=json.loads(key[:240].split(b",",2)[1]) if key.startswith(b'["tested/v1",') else "unknown"
                self.ctx.add("cache_probe",dict(stage=obj, key_bytes=len(key), value_bytes=len(v),
                        compressed_bytes=len(zlib.compress(key+v,1))))
        if label=="history":
            previous = None
            for i in range(64):
                if CLOCK()>self.mark():
                    break
                result=query(c,"SELECT id,data FROM rewrites WHERE id>=? ORDER BY id LIMIT 1",
                         ("%064x"%(i*(1<<256)//64),))
                if not result:
                    break
                marker,data=result[0]
                if marker==previous:
                    continue
                previous=marker
                self.ctx.add("lineage_probe",dict(bytes=len(data),compressed_bytes=len(zlib.compress(data,1))))

    def generations(self, label, c, g):
        for n,digest,s in query(c,"""SELECT id,digest,summary FROM generations
              WHERE id<=? AND summary IS NOT NULL ORDER BY id DESC LIMIT 72""",(g,)):
            if CLOCK()>self.mark():
                break
            self.ctx.add("saved_generation",dict(location=label,generation=n,digest=digest,metrics=metrics(json.loads(s))))

    def context(self):
        self.attempt("inventory", self.inventory)
        self.attempt("current saved history",lambda:self.generations("state",self.audit,self.g))
        self.attempt("current schema",lambda:self.dbstats("state",self.audit))
        for label,path in [("old",self.a.old/"archive.sqlite"),("history",self.a.history/"lineage.sqlite"),
                           ("tested",self.a.history/"tested.sqlite")]:
            if not path.is_file() or CLOCK()>self.mark():
                continue
            def inspect():
                with closing(read_db(path)) as db:
                    if label=="old":
                        n=one(db,"SELECT max(id) FROM generations WHERE summary IS NOT NULL")
                        self.generations("old",db,n)
                    else:
                        self.dbstats(label,db)
            self.attempt(label,inspect)
        for label, state, cap in [("current",self.a.state,100*M),("old",self.a.old,24*M)]:
            self.attempt("progress "+label,lambda:self.progress(label,state,cap))
        self.ctx.close()

    def progress(self,label,state,cap):
        stats=self.report.setdefault("log_windows",[])
        # Prefer newest files. Bound bytes independently of the number of sessions.
        for p in sorted((state/"progress").glob("*.jsonl"),reverse=True)[:5]:
            if cap<=0 or CLOCK()>=self.mark():
                return
            size=p.stat().st_size
            start=max(0,size-cap)
            bad=n=0
            first=last=None
            max_gap=0
            gaps=[]
            tag=label+"-"+str(len(stats)+1)
            with p.open("rb") as f:
                f.seek(start)
                if start:
                    f.readline(4*M)
                while f.tell()<size and CLOCK()<self.mark():
                    b=f.readline(4*M)
                    cap-=len(b)
                    if cap<0 or not b:
                        break
                    try:
                        r=json.loads(b)
                    except (ValueError,UnicodeError):
                        bad+=1
                        continue
                    if not isinstance(r,dict) or "elapsed_seconds" not in r:
                        continue
                    m=metrics(r)
                    if last:
                        gap=m["elapsed_seconds"]-last["elapsed_seconds"]
                        max_gap=max(max_gap,gap)
                        if last.get("save_generation") != m.get("save_generation"):
                            gaps.append([last.get("save_generation"),m.get("save_generation"),round(gap,3)])
                    if first is None:
                        first=m
                    last=m
                    if n%12==0 or m.get("timing") or m.get("handoffs"):
                        self.ctx.add("progress",dict(log=tag, row=n, metrics=m))
                    else:
                        self.ctx.add("queue_sample",dict(log=tag,row=n, metrics=select(m,
                             "elapsed_seconds save_generation pending_by_stage assigned_by_stage proposal_deferral_seconds proposals sequences_solved worker_failures")))
                    n+=1
            if first:
                self.ctx.add("last_progress",dict(log=tag, row=n-1, metrics=last))
                stats.append(dict(log=tag,rows=n,invalid_lines=bad,tail_offset=start,run=last.get("run_id"),
                     start_generation=first.get("save_generation"), end_generation=last.get("save_generation"),
                     has_coordinator_timing="timing" in last, has_handoffs="handoffs" in last,
                     largest_report_gap_s=round(max_gap,2), generation_transition_gaps_s=gaps[:40],
                     delta=progress_delta(first,last) if first.get("run_id")==last.get("run_id") else None))

    def sample(self, rec, extra):
        rw=extra.get("rewrite") or {}
        disp=rw.get("disposition","unknown")
        ver=rw.get("version","unknown")
        key="%s/%s"%(ver,disp)
        cap={"rejected":512,"inconclusive":128,"agreement":96,"improvement":64,"identical":24}.get(disp,12)
        group=("g1" if rec[2]==1 else "later")+"/"+key
        self.seen[group]+=1
        bucket=self.samples[group]
        i=len(bucket) if len(bucket)<cap else self.rng.randrange(self.seen[group])
        if i<cap:
            value=(rec, rw)
            if i==len(bucket):
                bucket.append(value)
            else:
                bucket[i]=value
        return key

    def verdict(self, vid):
        if vid not in self.verdicts:
            raw=one(self.audit,"SELECT value FROM clean_objects WHERE id=?",(vid,))
            q=json.loads(raw)
            n=q["matched"]
            if q["revision"] != self.identity["catalog_revision"]:
                raise ValueError("verdict revision differs from save")
            indices=q["checked_indices"]
            if n!=len(indices):
                raise ValueError("invalid full-match index length")
            eligible=q["eligible"] and q["source_id"].startswith("sha256:")
            v=dict(matched=n,tier=q["band"] if eligible else None,qualified=eligible,
                   stop_reason=q["stop_reason"],held_out=q["held_out"],policy=q.get("policy"),
                   index_hash=sha(enc(indices)),index_start=indices[0] if indices else None,
                   index_end=indices[-1] if indices else None, entry=q["entry"])
            if "possible_extension" in q:
                v["possible_extension"]=q["possible_extension"]
            if len(self.verdicts)>32000:
                self.verdicts.clear()
            self.verdicts[vid]=v
        return self.verdicts[vid]

    def page(self, lo, hi):
        # Rowid ranges bound both work and the life of each WAL snapshot.
        return query(self.audit,"""SELECT e.rowid,e.id,e.generation,e.entry,e.representative,e.result,
                    r.program,r.verdict,r.stop_reason,e.extra
             FROM clean_events e LEFT JOIN clean_results r ON r.id=e.result AND r.entry=e.entry
             WHERE e.rowid BETWEEN ? AND ? AND e.generation<=? ORDER BY e.rowid""",(lo,hi,self.g))

    def export_page(self, rows, counts):
        wanted={r[6] for r in rows if r[8] in STOPS}
        codes={}
        if wanted:
            sql="""SELECT p.id,s.value,a.value,p.rule FROM clean_programs p
                 JOIN clean_objects s ON s.id=p.structure JOIN clean_objects a ON a.id=p.assignment
                 WHERE p.id IN ("""+",".join("?" for _ in wanted)+")"
            for pid,structure,assign,rule in query(self.audit,sql,list(wanted)):
                codes[pid]=dict(structure=structure,assignment=json.loads(assign),rule=rule)
        for data in rows:
            rec=data[:-1]
            _,aid,g,entry,rep,result,program,vid,stop=rec
            if stop is None:
                raise ValueError("audit has no matching result")
            extra=json.loads(data[-1])
            version=self.sample(rec,extra)
            self.gencounts[g][version]+=1
            counts["events_examined"]+=1
            if stop not in STOPS:
                continue
            v=self.verdict(vid)
            if v["stop_reason"]!=stop or v["entry"]!=entry:
                raise ValueError("inconsistent verdict identity")
            if not v["matched"]:
                continue
            rw=extra.get("rewrite") or {}
            record=dict(**v,**codes[program],generation=g,audit_id=aid,representative=bool(rep),
                program_id=program,result_id=result,rewrite=rw.get("disposition"),
                history_ref=rw.get("history_ref"))
            self.prog.add("full_match",record)
            if entry not in self.wanted or self.wanted[entry][0]<v["matched"]:
                self.wanted[entry]=(v["matched"],v["index_hash"])
            if v["qualified"]:
                self.eligible_ids.add(entry)
            if v.get("possible_extension"):
                self.prediction_ids.add(entry)
            counts["exported_events"]+=1
            counts["eligible_events"]+=int(bool(v["qualified"]))
            counts["prediction_events"]+=int(bool(v.get("possible_extension")))
            counts["representative_events"]+=int(bool(rep))
            counts[v["tier"] or "no_eligible_tier"]+=1

    def scan(self):
        self.log("Scanning saved audits and exporting full-match programs")
        self.verdicts={}
        self.gencounts=defaultdict(Counter)
        counts=Counter()
        blocks=16384
        number=(self.high+blocks-1)//blocks
        order=list(range(max(0,number-1)))
        self.rng.shuffle(order)
        if number:
            order.insert(0,number-1)
        info=self.report["scan"]=dict(high_rowid=self.high, block_size=blocks, blocks=number,
            order="newest block first, then fixed shuffled rowid blocks",completed_blocks=[],
            counts=counts, complete=False)
        deadline=self.started+0.76*self.a.seconds
        try:
            for k,j in enumerate(order):
                self.check_pin()
                end=min(self.high,(j+1)*blocks)
                for x in range(j*blocks+1,end+1,512):
                    if CLOCK()>=deadline:
                        raise Limit("audit scan time budget reached")
                    info["current_page_start"]=x
                    self.export_page(self.page(x,min(x+511,end)),counts)
                    if CLOCK()>=self.next_message:
                        self.log("Read {:,} events, {:,} full-match rows, {}/{} blocks".format(
                              counts["events_examined"],counts["exported_events"],k,number))
                        self.next_message=CLOCK()+15
                info["completed_blocks"].append(j)
            info.pop("current_page_start",None)
            info["complete"]=True
        finally:
            self.prog.close()
            info["entry_count_seen"]=len(self.wanted)
            totals=dict(sequences_solved=len(self.eligible_ids), full_matches=len(self.wanted),
                        possible_extensions=len(self.prediction_ids))
            info["distinct_ids_exported"]=totals
            if info["complete"]:
                diffs={k:n-self.report["latest"][k] for k,n in totals.items()
                       if isinstance(self.report["latest"].get(k), int)}
                info["export_minus_saved_counts"]=diffs
                if any(diffs.values()):
                    self.note("coverage","Distinct ID counts differ from saved totals. Investigate before using as a census.")
            self.report["rewrite_counts_seen"]=self.seen
            self.report["rewrite_counts_per_generation"]={str(k):v for k,v in self.gencounts.items()}

    def resolve(self, rw):
        ref=rw.get("history_ref")
        if not ref:
            return ("inline",rw) if rw.get("original") else ("missing_history_ref",None)
        for loc,db,cold in self.histories:
            b=one(db,"SELECT data FROM rewrites WHERE id=?",(ref,))
            if b is not None:
                if sha(b)!=ref:
                    return "lineage_digest_mismatch",None
                return loc,json.loads(b)
            if cold is not None:
                ident=one(db,"SELECT audit FROM archive_refs WHERE id=?",(ref,))
                if ident:
                    val=one(cold,"SELECT payload FROM qualification_audits WHERE id=?",(ident,))
                    if val:
                        r=json.loads(val)["rewrite"]
                        if sha(enc(r,True))!=ref:
                            return "historical_digest_mismatch",None
                        return loc+"-archived",r
        return "missing_lineage",None

    def case(self, rec, rw, focus=False):
        _,aid,g,entry,rep,result,program,vid,stop=rec
        a,=query(self.audit,"SELECT structure,rule,wasm,payload FROM qualification_audits WHERE id=?",(aid,))
        struct,rule,wasm,data=a
        p=json.loads(data)
        q=p["qualification"]
        key=sha(enc([entry,struct,rule,sha(wasm),enc(p,True).decode()],True))
        status,r=self.resolve(rw)
        item=dict(entry=entry,audit_id=aid,generation=g,program_id=program,result_id=result,
              representative=bool(rep),rule=rule,structure=struct,assignment=p["assignment"],
              prompt=p["prompt"],target_length=len(p["target"]),history_ref=rw.get("history_ref"),
              disposition=rw.get("disposition"),version=rw.get("version"),
              resolution=status, audit_hash_matches=key==aid, focus=focus,
              qualification=select(q,"eligible matched band held_out policy source_id stop_reason first_failure possible_extension"),
              origin=select(p.get("origin") or {}, "operation route source"))
        if r:
            details=select(r,"version policy rules trace slot_map disposition inputs comparison")
            for part in ("original","proposed"):
                if r.get(part):
                    v=r[part]
                    details[part]=select(v,"structure assignment")
                    exe=v.get("executable") or {}
                    if "wasm" in exe:
                        details[part]["wasm_sha256"]=sha(bytes(exe["wasm"]))
                    if "rules" in exe:
                        details[part]["limits"]=exe["rules"]
            if r.get("detail"):
                details["detail"]=str(r["detail"]).replace(str(HOME),"~")[:280]
            item["lineage"]=details
        self.cases.add("focus" if focus else "rewrite",item)
        if key!=aid:
            self.errors["sample_audit_hash_mismatch"]+=1
        return status

    def cases_for_id(self,entry):
        # Separate from bulk counts. Explicit examples remain available on partial scans.
        sql="""SELECT e.rowid,e.id,e.generation,e.entry,e.representative,e.result,
                      r.program,r.verdict,r.stop_reason,e.extra
               FROM clean_results r CROSS JOIN clean_events e ON e.result=r.id
               WHERE r.entry=? AND e.generation<=? AND r.stop_reason IN ('cap','source_end','source_limited')
               LIMIT 8"""
        return query(self.audit,sql,(entry,self.g),seconds=0.6)

    def collect_cases(self):
        self.log("Resolving sampled original programs and first differences")
        deadline=min(self.end-6, max(CLOCK()+6,self.started+0.88*self.a.seconds))
        for label,path in [("live",self.a.history),("conversion",self.a.cold)]:
            if (path/"lineage.sqlite").is_file():
                db=self.attempt(label+" lineage",lambda:read_db(path/"lineage.sqlite"))
                if db is None:
                    continue
                q=path/"qualified"/"archive.sqlite"
                cold=self.attempt("archived audits",lambda:read_db(q)) if q.is_file() else None
                self.histories.append((label,db,cold))
        stats=self.report["rewrite_examples"]=dict(sources=[label for label,_,_ in self.histories],
            resolution=Counter(),sample_counts=Counter(),focus_ids={},complete=False)
        def capture(rec,rw,label,focus=False):
            if CLOCK()>=deadline:
                raise Limit("lineage sample time budget reached")
            try:
                status=self.case(rec,rw,focus)
                stats["resolution"][status]+=1
                stats["sample_counts"][label]+=1
            except (sqlite3.Error,TypeError,ValueError,KeyError,IndexError,OSError) as e:
                self.errors["lineage_read_"+type(e).__name__]+=1
                if self.errors["lineage_read_"+type(e).__name__]==1:
                    self.note("first lineage error",e)

        priority=["rejected","inconclusive","improvement","agreement","identical"]
        def order(key):
            disp=key.split("/")[-1]
            return (priority.index(disp) if disp in priority else 9,0 if key.startswith("later") else 1)
        groups=sorted(self.samples,key=order)
        # Preserve actual counterexamples first even if the cold archive is slow.
        for group in groups:
            if group.endswith("/rejected"):
                for rec,rw in self.samples[group]:
                    capture(rec,rw,group)
        for entry in FOCUS:
            if CLOCK()>=deadline:
                break
            rows=self.attempt("example "+entry,lambda:self.cases_for_id(entry))
            stats["focus_ids"][entry]=len(rows) if rows is not None else None
            for row in rows or ():
                capture(row[:-1],json.loads(row[-1]).get("rewrite") or {},"focus",True)
        for group in groups:
            if group.endswith("/rejected"):
                continue
            for rec,rw in self.samples[group]:
                capture(rec,rw,group)
        stats["complete"]=True

    @staticmethod
    def magnitude(values):
        # Handle decimal integers far larger than Python's decimal conversion limit.
        def bits(s):
            s=str(s).lstrip("+-").lstrip("0") or "0"
            if not re.fullmatch(r"[0-9]+",s):
                raise ValueError("unexpected non-integer projected value")
            if len(s)<17:
                return math.log2(int(s)+2)
            return math.log2(int(s[:16]))+(len(s)-16)*math.log2(10)
        return math.fsum(bits(v) for v in values)

    def longer_terms(self,p,meta,n,index_hash):
        # Bounded sample only. Do not follow arbitrary paths outside the pinned corpus.
        path=p.get("raw_path")
        oid=(p.get("bfile") or {}).get("oid")
        if not path or not oid or meta.get("offset") is None:
            return None
        root=self.a.catalog.resolve()
        file=(root/path).resolve()
        if root not in file.parents or not file.is_file() or file.stat().st_size>2*M:
            return None
        with file.open("rb") as f:
            raw=f.read(2*M+1)
        if len(raw)>2*M or sha(raw)!=oid:
            self.errors["skipped_bfile_hash_or_size"]+=1
            return None
        offset=int(meta["offset"])
        idx,vals=[],[]
        for line in raw.splitlines():
            fields=line.split(b"#",1)[0].split()
            if fields:
                if len(fields)!=2:
                    return None
                i=int(fields[0])
                if i>=offset:
                    idx.append(str(i))
                    vals.append(fields[1].decode("ascii"))
                    if len(vals)==n:
                        break
        if len(idx)==n and sha(enc(idx))==index_hash:
            return idx,vals
        return None

    def catalog(self):
        path=self.a.catalog
        snapshot=read_json(path/"snapshot.json")
        if snapshot.get("commit")!=self.identity["catalog_revision"]:
            raise ValueError("catalog revision differs from pinned generation, skipping join")
        wanted=list(sorted(set(self.wanted)-set(FOCUS)))
        random.Random(41).shuffle(wanted)
        todo=FOCUS + wanted
        summary=self.report["catalog"] = dict(requested=len(todo),observed=0,missing=0,
            unknown_keywords=0,keywords=Counter(),index_aligned_magnitudes=0,complete=False)
        self.log("Gathering pinned keywords, decimal prefixes and a bounded long-sequence sample")
        attempts=0
        with closing(read_db(path/"inventory.sqlite")) as c:
            if one(c,"SELECT name FROM sqlite_master WHERE name='identity' AND type='table'"):
                digest="sha256:"+sha(json.dumps(snapshot,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())
                if one(c,"SELECT value FROM identity LIMIT 1")!=digest:
                    raise ValueError("inventory snapshot hash differs, skipping join")
            for start in range(0,len(todo),64):
                if CLOCK()>self.end-2:
                    raise Limit("catalog time budget reached")
                group=todo[start:start+64]
                sql="""SELECT e.aid,e.metadata,p.result FROM entries e
                       LEFT JOIN processed p ON p.aid=e.aid WHERE e.aid IN ("""+",".join("?" for _ in group)+")"
                rows=query(c,sql,group)
                summary["missing"]+=len(group)-len(rows)
                for aid,metadata,processed in rows:
                    if CLOCK()>self.end-2:
                        raise Limit("catalog time budget reached")
                    try:
                        meta=json.loads(metadata or "{}") or {}
                        p=json.loads(processed or "{}") or {}
                        kw=meta.get("keywords")
                        if not isinstance(kw,list) or not all(isinstance(k,str) for k in kw):
                            kw=None
                            summary["unknown_keywords"]+=1
                        else:
                            summary["keywords"].update(set(kw))
                        obj=dict(entry=aid,keywords=kw,offset=meta.get("offset"),status=p.get("status"),
                            available_terms=p.get("available_terms"),has_bfile=bool(p.get("bfile") or p.get("raw_path")))
                        idx=p.get("indices") or []
                        vals=p.get("values") or []
                        n,key=self.wanted.get(aid,(0,None))
                        if len(idx)!=len(vals):
                            raise ValueError("unpaired projection")
                        cap=min(len(vals),120)
                        if sum(len(str(v)) for v in vals[:cap]) > 131072:
                            cap=0
                        obj.update(indices=idx[:cap],values=vals[:cap],projection_length=len(vals),
                                   matched_target=n,matched_index_hash=key)
                        if n and len(vals)>=n and sha(enc(idx[:n]))==key:
                            obj.update(magnitude_bits=self.magnitude(vals[:n]),magnitude_source="projection")
                        elif n and attempts<192:
                            attempts+=1
                            ext=self.longer_terms(p,meta,n,key)
                            if ext:
                                obj.update(magnitude_bits=self.magnitude(ext[1]),magnitude_source="sha256_bfile")
                                if len(enc(ext)) < 384*1024 and summary.get("long_term_samples",0)<64:
                                    obj.update(long_indices=ext[0],long_values=ext[1])
                                    summary["long_term_samples"]=summary.get("long_term_samples",0)+1
                        if "magnitude_bits" in obj:
                            summary["index_aligned_magnitudes"]+=1
                        self.cat.add("catalog",obj)
                        summary["observed"]+=1
                    except (ValueError,OSError,TypeError,KeyError,AttributeError) as e:
                        self.errors["catalog_"+type(e).__name__]+=1
        summary["complete"]=summary["observed"]==len(todo)

    def model(self):
        p=self.a.state/("model-%08d.pt"%self.g)
        if p.is_symlink() or not p.is_file() or not self.identity.get("compact_weights_sha256"):
            raise ValueError("no published compact weights metadata and file for the pinned save")
        size=p.stat().st_size
        if size>1024*M or not size or shutil.disk_usage(self.out).free<size+128*M:
            raise Limit("model larger than 1 GiB or insufficient free space")
        self.log("Copying optional compact weights, without loading them")
        h=hashlib.sha256()
        info=self.report["model"]=dict(name=p.name,bytes=size,complete=False,
            instructions="Concatenate the ZIP members in part-number order. Verify file hash and repository publication/weights digest before offline use.")
        with p.open("rb") as f:
            chunk=self.part-65536
            for n in range((size+chunk-1)//chunk):
                if CLOCK()>self.end-2:
                    raise Limit("model time budget reached")
                b=f.read(min(size-n*chunk,chunk))
                if len(b)!=min(size-n*chunk,chunk):
                    raise ValueError("short model read")
                h.update(b)
                target=self.out/("05-model-%03d.zip"%(n+1))
                with zipfile.ZipFile(target,"x",zipfile.ZIP_STORED) as z:
                    z.writestr(p.name+".part%04d"%(n+1),b)
                self.register(target)
        info.update(sha256=h.hexdigest(),complete=True)

    def collect(self):
        self.open()
        self.attempt("context",self.context)
        if self.a.include_model:
            self.attempt("optional compact model",self.model)
        self.attempt("programs", self.scan)
        self.check_pin()
        self.attempt("rewrite cases", self.collect_cases)
        resolutions=self.report.get("rewrite_examples",{}).get("resolution",{})
        if any(k.startswith("missing") or k.endswith("mismatch") for k in resolutions):
            self.note("lineage","Some sampled rewrites could not be verified. See rewrite_examples.resolution.")
        self.cases.close()
        self.attempt("catalog", self.catalog)
        self.cat.close()

    def finish(self):
        for parts in (self.ctx,self.cases,self.cat,self.prog):
            parts.close()
        for _,db,cold in self.histories:
            db.close()
            if cold is not None:
                cold.close()
        if self.audit:
            try:
                self.check_pin()
                self.report["pin_rechecked"]=True
            except (OSError,sqlite3.Error,AttributeError,RuntimeError) as e:
                self.note("pin could not be verified",e)
                self.report["pin_rechecked"]=False
            finally:
                self.audit.close()
        self.files.sort(key=lambda f:f["file"])
        self.report["sample_errors"]=self.errors
        self.report["wall_seconds"]=round(CLOCK()-self.started,2)
        if not self.report.get("pin_rechecked"):
            self.report["status"]="DO NOT USE for conclusions. Save identity unavailable."
        elif not self.report.get("scan",{}).get("complete"):
            self.report["status"]="partial program export"
        else:
            self.report["status"]="full-match event scan complete"
        write_summary(self.out, self.report)
        self.log(self.report["status"])
        self.log("Output: %s (%d ZIP files). Start with 00-summary.json."%(self.out,len(self.files)))
        if self.notes or self.errors:
            self.log("Review notes and sample_errors in the summary.")


def copy_program_part(path, item, dest):
    if path.stat().st_size != item["bytes"] or file_sha256(path) != item["sha256"]:
        raise ValueError(f"{path.name} differs from 00-summary.json")
    with zipfile.ZipFile(path) as z:
        member = path.stem + ".jsonl"
        if z.namelist() != [member]:
            raise ValueError(f"unexpected ZIP contents in {path.name}")
        rows = 0
        with z.open(member) as f:
            while row := f.readline(dest.r.part):
                if not row.endswith(b"\n"):
                    raise ValueError(f"oversized or incomplete row in {path.name}")
                dest.write_row(row)
                rows += 1
        if rows != item["rows"]:
            raise ValueError(f"row count mismatch in {path.name}")


def repack_programs(opt, out):
    """Stream the original JSONL bytes in part order, preserving the pinned export."""
    source = opt.repack_programs.expanduser().resolve()
    report = read_json(source / "00-summary.json")
    programs = []
    unchanged = []
    for item in report["files"]:
        if item["file"].startswith("04-programs-"):
            programs.append(item)
        else:
            unchanged.append(item)
    if not programs:
        raise ValueError("00-summary.json lists no program ZIPs")
    programs.sort(key=lambda item: int(Path(item["file"]).stem.split("-")[-1]))

    # Publish the whole directory only when every input has been verified.
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "upload"
        stage.mkdir(mode=0o700)
        run = Collector(opt, stage)
        # A repack must preserve every row, regardless of the fresh scan budget.
        run.prog.cap = None
        with closing(run.prog) as dest:
            for number, item in enumerate(programs, 1):
                path = source / f"04-programs-{number:03d}.zip"
                if item["file"] != path.name:
                    raise ValueError(f"expected {path.name} in 00-summary.json")
                run.log(f"Checking and repacking {path.name}")
                copy_program_part(path, item, dest)

        total = sum(item["rows"] for item in run.files)
        if total != report["scan"]["counts"]["exported_events"]:
            raise ValueError("program row total differs from the recorded export")
        report["program_repack"] = dict(original_part_mib=report["part_mib"],
                                         reuse_files=[item["file"] for item in unchanged])
        report["part_mib"] = opt.part_mib
        report["files"] = sorted(unchanged + run.files, key=lambda item: item["file"])
        write_summary(stage, report)
        out.mkdir(mode=0o700, exist_ok=False)
        stage.replace(out)
        run.log(f"Repacked {total:,} rows into {len(run.files)} program ZIPs in {out}")
        run.log("Upload these ZIPs and the new 00-summary.json. Reuse the other original ZIPs.")


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag,name in [("state","oeis-state"),("old","oeis-state.old"),("catalog","oeis-corpus-001"),
                      ("cold","oeis-clean-105/history"),("rebuild","oeis-requalification-003-gen-105"),
                      ("reports","oeis-requalification-003-reports")]:
        p.add_argument("--"+flag,type=Path,default=HOME/name,help="default ~/{}".format(name))
    p.add_argument("--history",type=Path,help="default <state>.history")
    p.add_argument("--output",type=Path,help="new output directory, default ~/oeis-evidence-UTCtime")
    p.add_argument("--repack-programs", type=Path, metavar="OLD_EXPORT",
                   help="resize the program ZIPs listed in OLD_EXPORT/00-summary.json without collecting again")
    p.add_argument("--seconds",type=int,default=300,help="total soft wall budget, default 300")
    p.add_argument("--part-mib", type=int, default=DEFAULT_PART_MIB,
                   help=f"maximum ZIP size in MiB, 1–{MAX_PART_MIB} (default %(default)s)")
    p.add_argument("--program-mib",type=int,default=512,help="combined budget for program ZIP files, default 512")
    p.add_argument("--include-model",action="store_true",help="also copy the matching compact model as chunked data")
    a=p.parse_args()
    if not 1 <= a.part_mib <= MAX_PART_MIB:
        p.error(f"--part-mib must be between 1 and {MAX_PART_MIB} for uploads")
    if not 15<=a.seconds<=3600 or not 1<=a.program_mib<=4096:
        p.error("use 15–3600 seconds and 1–4096 MiB of programs")
    a.history=a.history or Path(str(a.state)+".history")
    for k in ("state","old","catalog","cold","history","reports","rebuild"):
        setattr(a,k,getattr(a,k).expanduser().resolve())
    path=a.state/"archive.sqlite"
    if not a.repack_programs and not path.is_file():
        p.error("no archive.sqlite at %s. Set --state to your clean state directory."%a.state)
    out=(a.output or HOME/("oeis-evidence-"+time.strftime("%Y%m%dT%H%M%SZ",time.gmtime()))).expanduser().resolve()
    if any(out==k or k in out.parents for k in [a.state,a.history,a.cold,a.catalog,a.old,a.rebuild,a.reports]):
        p.error("output must be outside the source directories")
    os.umask(0o077)
    try:
        if a.repack_programs:
            if out.exists():
                p.error(f"choose a new output directory: {out} already exists")
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        else:
            out.mkdir(mode=0o700,parents=True,exist_ok=False)
    except OSError as e:
        p.error("cannot create a new directory: "+str(e))
    if hasattr(os,"nice"):
        try:
            os.nice(8)
        except OSError:
            pass
    if a.repack_programs:
        try:
            repack_programs(a, out)
        except (OSError, ValueError, KeyError, TypeError, Limit, RuntimeError, zipfile.BadZipFile, zlib.error) as e:
            p.error(f"cannot repack programs: {e}")
        return 0
    r=Collector(a,out)
    rc=0
    try:
        r.space()
        r.collect()
    except KeyboardInterrupt:
        r.note("interrupted","finalizing collected parts")
        rc=130
    except (OSError,ValueError,RuntimeError,sqlite3.Error,Limit,TypeError,KeyError,IndexError) as e:
        r.note("collection stopped",e)
        rc=1
    finally:
        r.finish()
    return rc if r.report.get("pin_rechecked") else 1


if __name__=="__main__":
    sys.exit(main())
