"""Opt-in evidence for offline evaluation studies. Host packaging uses the standard library only."""

import collections
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
import traceback
import zipfile
import zlib
from contextlib import closing


COSTS = ("guest_calls", "fuel", "retries", "comparison_guest_calls", "comparison_fuel",
         "positions", "pairs", "checked", "reused", "recipient_opens", "visible_recipients",
         "page_decodes", "resident_hits", "page_write_bytes", "tier_16000000", "tier_64000000",
         "tier_256000000", "tier_1024000000")
COLUMNS = ("observed_ns", "work", "lane", "cursor", "age_ticks", "limit", "service_ns",
           "status", "open_entries", *COSTS)
EFFECTS = ("fuel_triggered", "fuel_to_invalid", "invalid_to_fuel", "numeric_disagreement", "invalid_change")


def write(path, obj):
    path.write_text(json.dumps(obj, separators=(",", ":")) + "\n")


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def coverage(db):
    return dict(structures=dict(db.execute("SELECT entry,count(*) FROM current_examples GROUP BY entry")),
                feedback=list(db.execute("SELECT entry,sampled,used FROM learning_entries")))


def program(binding):
    return [binding["structure"], binding["assignment"], binding["executable"]["rules"]]


class Study:
    """Use the normal native worker envelope and its existing service stamps."""

    def __init__(self, out, stream, outcomes):
        self.out = out
        self.csv = csv.writer(stream)
        self.csv.writerow(COLUMNS)
        self.jobs = {}
        self.cost = collections.Counter()
        self.outcomes = csv.writer(outcomes)
        self.outcomes.writerow(("observed_ns", "work", "entry", "matched", "stop_reason", "eligible"))
        self.sources = collections.Counter()
        self.observer_ns = 0
        self.admission_costs = collections.defaultdict(collections.Counter)

    def start(self, archive):
        self.before = coverage(archive.db)
        self.snapshot = archive.snapshot["snapshot"]
        self.visible = archive.snapshot["visible"]
        self.policy = archive.rewrite_settings()
        self.begin = time.monotonic_ns()
        for work_id, in archive.db.execute("SELECT id FROM work_items ORDER BY id").fetchall():
            self.register(archive.ledger.get(work_id), inherited=True)
        self.open_ns = time.monotonic_ns() - self.begin

    def admission(self, start, count, action):
        end = time.monotonic_ns()
        stats = self.admission_costs[end // 1_000_000_000, action]
        stats.update(attempts=1, total_items=count, elapsed_ns=end-start)
        self.observer_ns += time.monotonic_ns() - end

    def register(self, lease, inherited=False):
        from oeis_learn.evaluation import unpack

        request = unpack(lease.results[0])
        progress = unpack(lease.results[1]) if inherited and len(lease.results) > 1 else {}
        proposals = request["proposals"]
        kind = ("maintenance" if request.get("review") else "direct" if request.get("direct")
                else "fallback" if request.get("fallback") else "guarded")
        row = dict(id=len(self.jobs), inherited=inherited, mode=kind, queue=lease.queue,
                   execution=request["identity"], state=lease.state, age=lease.age, cursor=lease.cursor,
                   audit=bool(progress.get("audit")), remaining=progress.get("remaining"),
                   active=progress.get("active", []), selected=program(proposals[0]["rewrite"]["selected"]),
                   origins=[[p["prompt"]["entry"], p["origin"]["operation"], p["solver"],
                             program(p["rewrite"]["original"])] for p in proposals])
        self.jobs[lease.work_id] = row
        return row

    def observe(self, lease, reply, service_ns):
        # Called only after a valid reply has been applied at the publication boundary.
        stamp = time.monotonic_ns()
        job = self.jobs.get(lease.work_id) or self.register(lease)
        work = job["id"]
        counts = reply["counts"]
        status = reply.get("status") or ("audit_done" if reply.get("audit_done") else "fallback")
        active = (reply.get("progress") or {}).get("active", ())
        self.csv.writerow((stamp, work, lease.queue, lease.cursor, lease.age, lease.limit, service_ns,
                           status, len(active), *(counts.get(k, 0) for k in COSTS)))
        self.cost[work] += service_ns or 0
        if active:
            self.sources[active[0]] += service_ns or 0
        for entry, check in (reply.get("publication") or {}).get("checks", {}).items():
            matched = check["matched"]
            # Keep the slice join for coverage-priority replay without a database read per recipient.
            self.outcomes.writerow((stamp, work, entry, matched, check["stop_reason"], int(check["eligible"])))
            # One short and one deep example can be revisited without exporting every verdict.
            case = [matched, entry, check["stop_reason"]]
            job["short"] = min(job.get("short", case), case)
            job["deep"] = max(job.get("deep", case), case)
        self.observer_ns += time.monotonic_ns() - stamp

    def save(self):
        # Keep all service totals. Bound only the code sample, mixing high-cost and ordinary work.
        if not hasattr(self, "before"):
            return
        ids = {k for k, _ in self.cost.most_common(512)}
        for mode in ("direct", "guarded", "fallback", "maintenance"):
            candidates = [j["id"] for _, j in sorted(self.jobs.items()) if j["mode"] == mode]
            ids.update(candidates[:1024])
        jobs = list(self.jobs.values())
        for job in jobs:
            if job["id"] not in ids:
                job.pop("selected")
                for origin in job["origins"]:
                    origin.pop()
        write(self.out / "jobs.json", jobs)
        write(self.out / "admission.json", [[*k, v] for k, v in self.admission_costs.items()])
        write(self.out / "opening.json", self.before)
        write(self.out / "sampling.json", dict(snapshot=self.snapshot, visible=self.visible, policy=self.policy,
              startup_ns=self.open_ns, observer_ns=self.observer_ns, programs=len(ids),
              long_slices=[entry for entry, _ in self.sources.most_common(128)]))


def run(out, args):
    from oeis_learn.cli import main
    from oeis_learn.evaluation import CurrentArchive

    with (
        (out / "slices.csv").open("x", newline="", buffering=1 << 20) as stream,
        (out / "outcomes.csv").open("x", newline="", buffering=1 << 20) as outcomes,
    ):
        study = Study(out, stream, outcomes)
        CurrentArchive.study = study
        try:
            status = main(args)
        finally:
            del CurrentArchive.study
        if not status:
            study.save()
        return status


def replay_witnesses(db):
    """Rebuild from source and compare both sides at the same allowance. No evidence writes."""
    from oeis_learn import _native
    from oeis_learn.rewrite_failures import frozen_program

    guest = _native.guest_bytes()
    digest = hashlib.sha256(guest).hexdigest()
    rows = collections.Counter()
    cache = {}
    for data, in db.execute("SELECT data FROM comparison_log"):
        raw = zlib.decompress(data)
        if not any(k.encode() in raw for k in EFFECTS):
            continue
        row = json.loads(raw)
        saved = row["replay"]
        for kind, event in row["evidence"].get("effects", {}).items():
            if kind not in EFFECTS:
                continue
            rows[kind] += 1
            witness = event["first"]
            idx = witness["original"]["index"]
            key = hashlib.sha256(json.dumps([saved["original"], saved["proposed"], saved["guest_sha256"],
                                             witness], sort_keys=True).encode()).hexdigest()
            if key in cache:
                continue
            result = cache[key] = dict(kind=kind, entry=row["entry"], index=idx, status="different_guest")
            if saved["guest_sha256"] != digest:
                continue
            programs = [json.loads(frozen_program(saved[k])) for k in ("original", "proposed")]
            if programs[0]["rules"] != programs[1]["rules"] or idx != witness["replacement"]["index"]:
                result.update(status="incompatible")
                continue
            expected = [witness["original"], witness["replacement"]]
            base = programs[0]["rules"]["fuel"]
            for factor in (1, 4, 16, 64):
                for p in programs:
                    p["rules"]["fuel"] = base * factor
                actual = [json.loads(_native.execute_frozen(json.dumps(p), guest, [idx]))[0] for p in programs]
                result.update(factor=factor, outcomes=[v["outcome"] for v in actual])
                if factor == 1 and actual != expected:
                    result.update(status="not_reproduced")
                    break
                if all(v["outcome"] in ("invalid_operation", "value") for v in actual):
                    result.update(status="agree" if actual[0] == actual[1] else "mismatch")
                    break
                result.update(status="resource_limited")
    return dict(guest=digest, windows=rows, cases=list(cache.values()))


def sample_sources(out, catalog):
    """Copy a diagnostic panel from the public catalog after the learner has exited."""
    import re

    jobs = json.loads((out / "jobs.json").read_text())
    meta = json.loads((out / "sampling.json").read_text())
    wanted = dict.fromkeys(meta["long_slices"])
    selected = [job for job in jobs if "selected" in job]
    for field in ("active", "deep", "short", "origins"):
        for job in selected:
            if item := job.get(field):
                wanted[item[0] if field == "active" else item[0][0] if field == "origins" else item[1]] = None
    root = catalog.resolve()
    volume = 0
    inventory = {}
    skipped = collections.Counter()
    with readonly(root / "inventory.sqlite") as db, zipfile.ZipFile(
            out / "sources.zip", "w", compression=zipfile.ZIP_DEFLATED) as target:
        for entry in list(wanted)[:768]:
            if not re.fullmatch("A[0-9]{6}", entry):
                raise ValueError("Invalid recipient ID")
            row = db.execute("SELECT result FROM processed WHERE aid=?", (entry,)).fetchone()
            detail = json.loads(row[0]) if row and row[0] else {}
            if not detail.get("raw_path") or not detail.get("bfile"):
                skipped["no_bfile"] += 1
                continue
            path = (root / detail["raw_path"]).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                skipped["unavailable"] += 1
                continue
            size = path.stat().st_size
            if size > 4 << 20 or volume + size > 12 << 20:
                skipped["sample_bytes"] += 1
                continue
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != detail["bfile"]["oid"]:
                skipped["digest"] += 1
                continue
            target.writestr(entry + ".txt", data)
            volume += size
            inventory[entry] = detail["bfile"]["oid"]
        target.writestr("panel.json", json.dumps(dict(files=inventory, skipped=skipped, requested=len(wanted),
            attribution="The On-Line Encyclopedia of Integer Sequences, https://oeis.org/, CC BY-SA 4.0. "
                        "Unmodified b-file samples.")))


def replay_panel(out, state, catalog):
    """Short single-owner replay. No restored scheduler, trainer, durable cache or evidence writer."""
    from oeis_learn import _native, matching

    jobs = json.loads((out / "jobs.json").read_text())
    cases = [row for row in jobs if "selected" in row]
    # Include recently admitted work as well as long-running inherited cursors.
    order = sorted(cases, key=lambda j: hashlib.sha256(j["execution"].encode()).digest())
    strata = [[j for j in order if (j["mode"] == "direct", bool(j.get("deep") or j["active"])) == (direct, hit)]
              for hit in (True, False) for direct in (True, False)]
    prompts = state / "prompts"
    snapshot = matching.read_projection(prompts)
    receipt = matching.cached_ranges(prompts, snapshot)
    rows = []
    seen = set()
    with matching.open_ranges(prompts, receipt, indexed=True) as index:
        start = time.monotonic()
        while any(strata) and len(rows) < 48 and time.monotonic() - start < 45:
            for bucket in strata:
                if not bucket or time.monotonic() - start >= 45:
                    continue
                job = bucket.pop()
                if job["execution"] in seen:
                    continue
                seen.add(job["execution"])
                structure, assignment, rules = job["selected"]
                raw = json.loads(_native.frozen_package(structure, assignment))
                raw["rules"] = rules
                entries = sorted({origin[0] for origin in job["origins"]})
                row = dict(work=job["id"], runs=[])
                rows.append(row)
                for repeat in (False, True):
                    # Scope visible hits to this pair, even for two jobs with the same executable.
                    wall = time.monotonic_ns()
                    work = index.start(structure, assignment, json.dumps(raw), entries, policy=str(job["id"]))
                    visible = json.loads(work.advance(256))
                    first = time.monotonic_ns()
                    recipients = visible["survivors"][:64]
                    record = dict(repeat=repeat, visible_ns=first-wall, reused=visible["reused_set"],
                                  complete=visible["complete"], matches=len(visible["survivors"]),
                                  visible_calls=visible["new_calls"], visible_stats=json.loads(work.stats()))
                    row["runs"].append(record)
                    if recipients:
                        check = work.check(str(catalog), snapshot["revision"], recipients, escalating=True,
                                           release_completed=True)
                        tick = time.monotonic_ns()
                        reply = json.loads(check.advance(256))
                        record.update(open_ns=tick-first, check_ns=time.monotonic_ns()-tick,
                                      recipients=recipients, checks=len(reply["checks"]), pairs=reply["pairs"],
                                      calls=reply["calls"], total_stats=json.loads(work.stats()))
    write(out / "direct.json", dict(rows=rows, seconds=time.monotonic()-start))


def ready_cost(db):
    """Charge the real schedule query and a threshold-only variant on the stopped clone."""
    query = """SELECT DISTINCT execution FROM work_items w
               WHERE state='ready' AND queue!='maintenance' AND NOT EXISTS(
                 SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased')"""
    exact = query.replace("DISTINCT execution", "count(DISTINCT execution)")
    limited = f"SELECT count(*) FROM ({query} LIMIT 97)"
    times = {q: [] for q in (exact, limited)}
    counts = {}
    for i in range(13):
        for q in ((exact, limited) if i % 2 else (limited, exact)):
            start = time.monotonic_ns()
            counts[q] = db.execute(q).fetchone()[0]
            if i:
                times[q].append(time.monotonic_ns() - start)
    return dict(ready=counts[exact], bounded=counts[limited], exact_ns=times[exact], bounded_ns=times[limited],
                sqlite=sqlite3.sqlite_version)


def finish(out, state, catalog, result):
    # A failed diagnostic must not invalidate an otherwise usable interval.
    errors = {}
    selected = next(s for s in result["training"]["segments"] if s["selected"])
    def collect(name, fn):
        try:
            fn()
        except Exception as error:
            traceback.print_exc()
            errors[name] = type(error).__name__

    def close_state():
        with readonly(state / "current.sqlite") as db:
            write(out / "closing.json", coverage(db))
            write(out / "ready.json", ready_cost(db))
            evidence = replay_witnesses(db)
            write(out / "witnesses.json", evidence)
            counts = collections.Counter(c["status"] for c in evidence["cases"])
            print(f"Archived rewrite witness results {dict(counts)}", flush=True)

    collect("state", close_state)
    collect("catalog", lambda: sample_sources(out, catalog))
    collect("direct", lambda: replay_panel(out, state, catalog))
    with (out / "slices.csv").open() as f:
        jobs = json.loads((out / "jobs.json").read_text())
        costs = collections.defaultdict(collections.Counter)
        for row in csv.DictReader(f):
            if selected["start_ns"] < int(row["observed_ns"]) <= selected["end_ns"]:
                job = jobs[int(row["work"])]
                key = ("inherited_" if job["inherited"] else "new_") + job["mode"]
                costs[key].update(slices=1, missing=int(not row["service_ns"]), service_ns=int(row["service_ns"] or 0),
                                  **{name: int(row[name]) for name in COSTS})
    write(out / "study.json", dict(interval=selected, costs=costs, errors=errors))
    for k, v in sorted(costs.items()):
        print(f"{k} | {v['slices']:,} replies, {v['service_ns']/1e9:,.1f} worker seconds", flush=True)


def bundle(root):
    """Publish only the explicit study payload. Never include stderr or raw progress logs."""
    base = root / "attempts/system"
    attempt = json.loads((base / "selected.json").read_text())["number"]
    source = base / f"{attempt:04}" / "system"
    path = root / "evaluation.zip"
    with zipfile.ZipFile(path.with_suffix(".tmp"), "w", compression=zipfile.ZIP_DEFLATED) as target:
        target.write(root / "review.zip", "review.zip")
        for name in ("sampling.json", "admission.json", "opening.json", "jobs.json", "outcomes.csv", "slices.csv",
                     "closing.json", "ready.json", "witnesses.json", "sources.zip", "study.json", "direct.json"):
            if (source / name).is_file():
                target.write(source / name, name)
    path.with_suffix(".tmp").replace(path)
    print(f"Evaluation study including programs, sequence IDs and sampled public b-files in {path}", flush=True)


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]), sys.argv[2:]))
