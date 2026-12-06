"""Compare recipient reservations at equal check capacity on an ordered, frozen stream."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from assessment.collector import candidate_worker, json_lines, read
from oeis_learn import _native
from oeis_learn.run import Run


def freeze(core, catalog, *, solutions=None):
    """Use independently passing candidates from repeated real visible prefixes as a contention workload."""
    groups = defaultdict(list)
    for row in json_lines(solutions or core / "evidence/first-solutions.jsonl"):
        if row["kind"] == "full":
            groups[tuple(map(tuple, row["visible_pairs"]))].append(row)
    groups = sorted(groups.values(), key=lambda g: (-len(g), g[0]["entry"]))[:8]
    reader = _native.CatalogReader(str(catalog))
    endpoint = read(core / "trial-model.json")
    if reader.revision != endpoint["catalog_revision"]:
        raise ValueError("catalog and endpoint disagree")
    skipped = Counter(hit["entry"] for row in json_lines(core / "capture/hits.jsonl") for hit in row["matches"]
                      if hit["visible"] == 20 and not hit["archived"] and hit["disposition"] == "capacity_skips")
    population = {r["entry"] for group in groups for r in group}
    population.update(entry for entry, _ in skipped.most_common(64))
    by_prefix = defaultdict(list)
    for entry in sorted(population):
        terms = json.loads(reader.prompt(entry))["terms"]
        by_prefix[tuple(map(tuple, terms))].append(entry)
    candidates = []
    with candidate_worker(catalog, 30) as check:
        for group in groups:
            seen = set()
            for row in group:
                if row["structure"] in seen:
                    continue
                prompt = json.loads(reader.prompt(row["entry"]))
                if prompt["terms"] != row["visible_pairs"]:
                    raise ValueError(f"changed source prompt for {row['entry']}")
                job = dict(cursor=len(candidates) + 1, prompt=prompt, structure=row["structure"])
                fit, error = check("fit", job)
                if error:
                    raise ValueError(f"incomplete frozen fit: {error}")
                if fit["ground"] is None:
                    continue
                audit, error = check("audit", dict(job, fit=fit))
                if error:
                    raise ValueError(f"incomplete source audit: {error}")
                if audit["solution_kind"] == "full":
                    candidates.append((prompt, fit))
                    seen.add(row["structure"])
                if len(seen) == 4:
                    break
    for repeat in range(8):
        for i, (prompt, fit) in enumerate(candidates):
            cursor = 1 + repeat * len(candidates) + i
            # Freeze same-layout visible hits locally. Both admission policies receive exactly this order.
            members = by_prefix[tuple(map(tuple, prompt["terms"]))]
            offset = cursor % len(members)
            examined = (members[offset:] + members[:offset])[:16]
            yield dict(cursor=cursor, run_id=endpoint["run_id"], complete=True,
                       unexamined=len(members) - len(examined), replay=dict(revision=reader.revision,
                           source_entry=prompt["entry"], structure=fit["structure"], assignment=fit["assignment"],
                           entries=[entry for entry in examined if entry != prompt["entry"]]))


def opening_examples(db, revision, generation, wanted, run_id):
    row = db.execute("""SELECT summary FROM generations WHERE id=? AND summary IS NOT NULL
        AND id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)""", (generation,)).fetchone()
    if not row:
        raise ValueError("opening generation is unavailable")
    status = json.loads(row[0])
    if status["catalog_revision"] != revision or (run_id is not None and run_id != status["run_id"]):
        raise ValueError("opening archive and frozen stream disagree")
    fields = "SELECT structure,prompt,target,reserved FROM discoveries WHERE revision=? AND entry=? AND generation<=?"
    for entry, structures in sorted(wanted.items()):
        args = revision, entry, generation
        first = db.execute(fields + " ORDER BY generation,rowid LIMIT 1", args).fetchone()
        if first:
            yield entry, first
            for source in sorted(structures - {first[0]}):
                row = db.execute(fields + " AND structure=?", (*args, source)).fetchone()
                if row:
                    yield entry, row


def compare(catalog, rows, wave, db=None, generation=None):
    reader = _native.CatalogReader(str(catalog))
    cases, wanted, prompts = [], defaultdict(set), {}
    seen = set()
    identities = {(row.get("run_id"), row.get("capture_id")) for row in rows if isinstance(row, dict)}
    if len(identities) != 1 or any(not isinstance(row, dict) for row in rows):
        raise ValueError("incomplete or mixed capture records")
    run_id, _ = identities.pop()
    checked_groups = set()
    for row in rows:
        if not row["complete"]:
            continue
        if "replay" not in row:
            raise ValueError("this capture predates frozen candidate bindings")
        item, cursor = row["replay"], row["cursor"]
        if cursor in seen or item["revision"] != reader.revision:
            raise ValueError("repeated cursor or catalog mismatch")
        seen.add(cursor)
        source, binding = item["structure"], item["assignment"]
        ground = _native.validate_assignment(source, binding)
        hits = []
        for entry in item["entries"]:
            if entry == item["source_entry"]:
                raise ValueError("expected a distinct recipient")
            if entry not in prompts:
                prompts[entry] = json.loads(reader.prompt(entry))["terms"]
            key = ground, tuple(map(tuple, prompts[entry]))
            if key not in checked_groups:
                (_, score), = json.loads(_native.visible_batch([(ground, prompts[entry])], perfect_only=True))
                if score["exact"] != len(prompts[entry]):
                    raise ValueError("frozen candidate does not match the recipient's visible prompt")
                checked_groups.add(key)
            hits.append((prompts[entry], [entry]))
            wanted[entry].add(source)
        fit = dict(structure=source, assignment=binding, ground=ground, outcome="fitted")
        prompt = json.loads(reader.prompt(item["source_entry"]))
        (exe, _), = json.loads(_native.visible_batch([(ground, prompt["terms"])]))
        cases.append((dict(cursor=cursor, prompt=prompt, fit=fit), exe, hits))
    if not cases:
        raise ValueError("no complete frozen probes")
    opening = list(opening_examples(db, reader.revision, generation, wanted, run_id)) if db is not None else []
    arms, submitted = {}, {}
    for policy in ("baseline", "trial"):
        with TemporaryDirectory() as root, closing(Run(catalog, root, "cpu", seed=0, fast_workers=1,
                solver_workers=1, check_workers=1, discovery_policy=policy)) as run:
            for entry, (source, prompt, target, reserved) in opening:
                run.archive.add_example(entry, source, json.loads(prompt), json.loads(target), reserved)
            run.ordinal = max(seen)
            checks = {}
            for start in range(0, len(cases), wave):
                for job, exe, hits in cases[start:start + wave]:
                    run.accept_hits(job, exe, dict(hits=hits, layouts={}), [])
                for job in run.workers.queues["cross_admit"]:
                    key = job["origin"]["source_cursor"], job["prompt"]["entry"]
                    checks[key] = "reserved" if job.get("reserved") else "general"
                run.drain(learn=False)
            if run.worker_failures or run.writer.version or sum(v["completed"] for k, v in
                    run.recipient_audits.items() if k != "from_generation") != len(checks):
                raise ValueError("incomplete checks or unexpected training")
            first = [d for d in run.archive.pending.values() if d["first_solution"] and d["kind"] == "full"]
            arms[policy] = dict(lanes=run.recipient_audits, checks=len(checks),
                                first_full_ids=sorted(d["entry"] for d in first),
                                capacity_skips=run.match_metrics["capacity_skips"])
            submitted[policy] = checks
    old, new = submitted["baseline"], submitted["trial"]
    return dict(probes=len(cases), incomplete_probes=len(rows) - len(cases), unexamined=sum(r.get("unexamined", 0) for r in rows),
                probes_per_wave=wave, capacity=8, opening_generation=generation, opening_ids=len({e for e, _ in opening}),
                arms=arms, baseline_checks_displaced=len(old.keys() - new.keys()),
                trial_checks_added=len(new.keys() - old.keys()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--freeze-from", type=Path, metavar="CORE")
    modes.add_argument("--stream", type=Path)
    parser.add_argument("--opening-archive", type=Path)
    parser.add_argument("--generation", type=int)
    parser.add_argument("--wave", type=int, default=4)
    args = parser.parse_args()
    if args.wave < 1 or (args.generation is None) != (args.opening_archive is None):
        parser.error("supply a positive wave and pair the opening archive with a generation")
    if args.freeze_from:
        for row in freeze(args.freeze_from, args.catalog):
            print(json.dumps(row), flush=True)
    else:
        rows = list(json_lines(args.stream))
        if args.opening_archive:
            with closing(sqlite3.connect(args.opening_archive.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("BEGIN")
                result = compare(args.catalog, rows, args.wave, db, args.generation)
        else:
            result = compare(args.catalog, rows, args.wave)
        print(json.dumps(result))
