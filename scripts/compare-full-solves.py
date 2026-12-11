#!/usr/bin/env python3
"""Compare full OEIS IDs against one starting checkpoint on a continuing run."""

import argparse
import json
import sqlite3
from contextlib import closing
from itertools import pairwise
from pathlib import Path


# Scan one generation. Use the archive's (revision, entry, structure) key to
# check earlier evidence once per distinct full ID, rather than per structure.
FULL_IDS = """
    WITH touched AS (
        SELECT DISTINCT entry FROM discoveries INDEXED BY discovery_generation
        WHERE generation=:generation AND revision=:revision AND kind='full'
    )
    SELECT entry, EXISTS (
        SELECT 1 FROM discoveries d WHERE d.revision=:revision AND d.entry=touched.entry
        AND d.generation<=:baseline AND d.kind='full'
    ) FROM touched
"""


def compare(db, baseline, end):
    db.execute("BEGIN")
    info = dict(db.execute("SELECT key,value FROM info"))
    latest, = db.execute("SELECT max(id) FROM generations WHERE id<=? AND summary IS NOT NULL",
                         (int(info["head"]),)).fetchone()
    end = latest if end is None else end
    if latest is None or not 0 < baseline < end <= latest:
        raise ValueError(f"expected 0 < baseline < end <= latest completed generation ({latest})")
    rows = db.execute("""SELECT id,summary FROM generations WHERE id BETWEEN ? AND ?
                         AND summary IS NOT NULL ORDER BY id""", (baseline, end))
    checkpoints = [(generation, json.loads(summary)) for generation, summary in rows]
    if len(checkpoints) != end - baseline + 1:
        raise ValueError("missing completed checkpoint in the requested range")
    query = FULL_IDS
    if checkpoints[0][1].get("qualification_policy"):
        version, = db.execute("PRAGMA user_version").fetchone()
        if version == 6:
            query = """SELECT e.entry, EXISTS (SELECT 1 FROM clean_events prior
                      JOIN clean_results old ON old.id=prior.result WHERE prior.entry=e.entry
                      AND prior.generation<=:baseline AND prior.representative=1 AND old.band IN ('100-999','1000-10001'))
                      FROM clean_events e JOIN clean_results r ON r.id=e.result
                      WHERE e.generation=:generation AND e.representative=1
                      AND r.band IN ('100-999','1000-10001') GROUP BY e.entry"""
        else:
            query = FULL_IDS.replace("kind='full'", "kind IN ('100-999','1000-10001')")
    seen = set()
    windows = []
    for (start, before), (generation, after) in pairwise(checkpoints):
        touched = dict(db.execute(query, dict(generation=generation, revision=info["revision"],
                                                  baseline=baseline)))
        eligible = {entry for entry, solved_at_baseline in touched.items() if not solved_at_baseline}
        new_full = len(eligible - seen)
        if new_full != after["solved_full"] - before["solved_full"]:
            raise ValueError(f"full IDs in the archive disagree with checkpoint {generation}")
        seconds = after["elapsed_seconds"] - before["elapsed_seconds"]
        if seconds <= 0:
            raise ValueError(f"elapsed time did not advance at checkpoint {generation}")
        search_settings = {key: after[key] for key in ("solver_workers", "check_workers",
                           "proposal_batch_size", "independent_draw_rate", "archive_transfer",
                           "cross_target_matching") if key in after}
        search_settings["fast_workers"] = after.get("fast_workers", 1)
        windows.append(dict(start_generation=start, end_generation=generation,
                            training_batch_size=after.get("training_batch_size", 8),
                            search_settings=search_settings, minutes=round(seconds / 60, 2),
                            new_full=new_full, full_per_hour=round(3600 * new_full / seconds, 2),
                            full_ids_with_new_structures=len(touched),
                            full_ids_unsolved_at_baseline=len(eligible),
                            repeat_ids_from_prior_windows=sorted(eligible & seen)))
        seen.update(eligible)
    return dict(baseline_generation=baseline, windows=windows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path, help="directory containing archive.sqlite")
    parser.add_argument("baseline", type=int, help="completed generation before the first window")
    parser.add_argument("end", type=int, nargs="?", help="last generation (default: latest completed)")
    args = parser.parse_args()
    path = (args.state / "archive.sqlite").resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            report = compare(db, args.baseline, args.end)
    except (sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
