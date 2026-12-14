"""List saved solutions directly from the indexed compact archive."""

import json
import math
from decimal import Decimal
import os
import re
import sqlite3
import sys
from collections import namedtuple
from contextlib import closing, nullcontext
from functools import lru_cache
from itertools import groupby
from operator import itemgetter

from . import compact, qualification
from .archive_reader import latest, open_reader, publication


CATEGORIES = ("qualified", "full-match", "possible-extension")
Verdict = namedtuple("Verdict", "tier matched stop_reason prediction")
Match = namedtuple("Match", "program result event verdict")


def magnitude(values):
    # Decimal parses canonical integer strings beyond Python's decimal digit limit.
    # log2 accepts arbitrary-size Python integers without narrowing them first.
    return math.fsum(math.log2(abs(int(Decimal(value))) + 2) for value in values)


def entry_filter(entries, filename):
    if not entries and filename is None:
        return None
    selected = set()

    def add(value, origin):
        if not re.fullmatch(r"A[0-9]{6}", value):
            raise ValueError(f"{origin}: invalid OEIS ID {value!r} (expected A followed by six digits)")
        selected.add(value)

    for entry in entries:
        add(entry, "--entry")
    if filename is not None:
        with (nullcontext(sys.stdin) if filename == "-" else open(filename, encoding="utf-8")) as stream:
            for number, line in enumerate(stream, 1):
                if value := line.strip():
                    add(value, f"{filename}:{number}")
    return sorted(selected)


WITNESS = """SELECT e.rowid FROM clean_events e JOIN generations g ON g.id=e.generation
    WHERE e.result=? AND e.generation<=? AND g.summary IS NOT NULL ORDER BY e.rowid LIMIT 1"""


def result_query(entries, tiers):
    # The unique result index is ordered by (entry, program, prompt, verdict).
    stops = qualification.FULL_MATCH_STOPS
    sql = f"""SELECT r.entry,r.program,r.id,r.verdict FROM clean_results r
        WHERE r.stop_reason IN ({','.join('?' for _ in stops)})"""
    args = list(stops)
    if entries is not None:
        sql += " AND r.entry IN (SELECT value FROM json_each(?))"
        args.append(json.dumps(entries))
    if tiers:
        sql += f" AND r.band IN ({','.join('?' for _ in tiers)})"
        args.extend(tiers)
    return sql + " ORDER BY r.entry,r.program", args


def matching_groups(db, generation, category, entries, tiers, group_key):
    @lru_cache(maxsize=256)
    def verdict(key):
        # Thousands of programs can share a verdict with 10,001 checked indices.
        # Decode it once while nearby results use it, retaining only display fields.
        encoded, = db.execute("SELECT value FROM clean_objects WHERE id=?", (key,)).fetchone()
        q = json.loads(encoded)
        if qualification.full_match(q):
            tier = q["band"] if qualification.active_eligible(q) else None
            return Verdict(tier, q["matched"], q["stop_reason"], q.get("possible_extension"))
        return None

    def matches(candidates):
        for _, program, result, key in candidates:
            q = verdict(key)
            if q is None or ((tiers or category == "qualified") and q.tier is None):
                continue
            if category == "possible-extension" and q.prediction is None:
                continue
            # Sparse extension searches only touch the event index for actual predictions.
            witness = db.execute(WITNESS, (result, generation)).fetchone()
            if witness:
                yield Match(program, result, witness[0], q)

    # Form groups before evaluating verdicts. A limited export can finish its
    # last group without looking for another qualifying program in later entries.
    results = db.execute(*result_query(entries, tiers))
    for identity, candidates in groupby(results, group_key):
        yield identity, matches(candidates)


def sequence_rows(groups, generation):
    for entry, group in groups:
        programs = matched = qualified = 0
        previous = None
        extension = False
        for row in group:
            if row.program != previous:
                programs += 1
                previous = row.program
            q = row.verdict
            matched = max(matched, q.matched)
            if q.tier is not None:
                qualified = max(qualified, q.matched)
            extension |= q.prediction is not None
        if programs:
            yield dict(generation=generation, entry=entry, tier=qualification.band_for(qualified), matched=matched,
                       program_count=programs, full_match=True, possible_extension=extension)


def evidence_rank(row):
    q = row.verdict
    return q.matched, q.tier is not None, q.prediction is not None, -row.result


def program_rows(db, groups, generation):
    from . import _native

    for (entry, program), group in groups:
        best = max(group, key=evidence_rank, default=None)
        if best is None:
            continue
        q = best.verdict
        structure, encoded, rule, audit, saved = db.execute("""
            SELECT s.value,a.value,p.rule,e.id,e.generation FROM clean_programs p
            JOIN clean_objects s ON s.id=p.structure JOIN clean_objects a ON a.id=p.assignment
            JOIN clean_events e ON e.rowid=? WHERE p.id=?""", (best.event, program)).fetchone()
        assignment = json.loads(encoded)
        yield dict(generation=generation, entry=entry, tier=q.tier, matched=q.matched,
                   full_match=True, possible_extension=q.prediction, stop_reason=q.stop_reason,
                   program=_native.validate_assignment(structure, assignment), assignment=assignment,
                   rule=rule, audit_id=audit, audit_generation=saved)


SEQUENCE_TABLE = "{:>5}  {:7}  {:<10}  {:>7}  {:>8}  {:>4}  {:>9}"
PROGRAM_TABLE = "{:>5}  {:7}  {:<10}  {:>7}  {:>10}  {:>15}  {:64}  {}"


def print_rows(kind, rows, output, limit):
    if output == "table":
        if kind == "sequences":
            print(SEQUENCE_TABLE.format("GEN", "ENTRY", "TIER", "MATCHED", "PROGRAMS", "FULL", "EXTENSION"))
        else:
            print(PROGRAM_TABLE.format("GEN", "ENTRY", "TIER", "MATCHED", "NEXT INDEX", "PREDICTED VALUE",
                                       "AUDIT ID", "PROGRAM"))
    for number, row in enumerate(rows, 1):
        if output == "jsonl":
            print(json.dumps(row, ensure_ascii=False))
        elif output == "ids":
            print(row["entry"])
        else:
            fields = row["generation"], row["entry"], row["tier"] or "-", row["matched"]
            if kind == "sequences":
                print(SEQUENCE_TABLE.format(*fields, row["program_count"], "yes",
                                            "yes" if row["possible_extension"] else "no"))
            else:
                prediction = row["possible_extension"] or {}
                print(PROGRAM_TABLE.format(*fields, prediction.get("index", "-"), prediction.get("value", "-"),
                                           row["audit_id"], row["program"]))
        if number == limit:
            break


def run_listing(args):
    try:
        entries = entry_filter(args.entry, args.ids_file)
        with closing(open_reader(args.state)) as db:
            db.execute("BEGIN")
            version, = db.execute("PRAGMA user_version").fetchone()
            if version != compact.VERSION:
                raise ValueError(f"listing requires clean archive format {compact.VERSION}, found {version}")
            head = latest(db)
            if head is None:
                raise ValueError("archive has no completed publication")
            generation = args.generation or head[0]
            if generation > head[0]:
                raise ValueError(f"generation {generation} has no completed publication")
            publication(db, generation)
            sequences = args.kind == "sequences"
            key = itemgetter(0) if sequences else itemgetter(0, 1)
            groups = matching_groups(db, generation, args.category, entries, sorted(set(args.tier)), key)
            if args.format == "ids":
                rows = ({"entry": entry} for entry, group in groups if next(group, None) is not None)
            elif sequences:
                rows = sequence_rows(groups, generation)
            else:
                rows = program_rows(db, groups, generation)
            print_rows(args.kind, rows, args.format, args.limit)
        sys.stdout.flush()
        return 0
    except BrokenPipeError:
        # A downstream reader such as head can close the pipe before Python flushes.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
