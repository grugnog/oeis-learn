"""List current proofs from a complete, sealed generation."""

import json
import os
import re
import sqlite3
import sys
from contextlib import nullcontext
from functools import lru_cache
from itertools import groupby
from operator import itemgetter

from . import qualification
from .state import RecoveryPoints


CATEGORIES = ("qualified", "full-match", "possible-extension")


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


def keywords_pass(words, include, exclude):
    return not (include or exclude) or (words is not None and include <= words and not exclude & words)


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
            label = row["tier"] or "-"
            if not row["qualified"]:
                label = "main-only" if row["stop_reason"] == "source_limited" else "short-end"
            fields = row["generation"], row["entry"], label, row["matched"]
            if kind == "sequences":
                print(SEQUENCE_TABLE.format(*fields, row["program_count"], "yes" if row["full_match"] else "no",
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
        with RecoveryPoints(args.state).publication(args.generation, metadata=True) as (record, owner):
            rows = program_rows(owner.db, record["generation"], args, entries)
            if args.kind == "sequences":
                rows = sequence_rows(rows)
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


def program_rows(db, generation, args, entries):
    """Stream only live proofs. A limited or short end remains reportable."""
    from . import _native, catalog_build
    from .evidence import ORIGINAL_POLICY

    extensions = qualification.has_extensions(db)
    if args.category == "possible-extension" and not extensions:
        return
    reader = _native.CatalogReader(args.catalog) if args.catalog else None
    if (args.include_keyword or args.exclude_keyword) and not reader:
        raise ValueError("enriched listings require --catalog")
    include, exclude = [catalog_build.keyword_set(tokens) if tokens else frozenset()
                        for tokens in (args.include_keyword, args.exclude_keyword)]
    if include is None or exclude is None or include & exclude:
        raise ValueError("invalid or contradictory keyword filters")

    @lru_cache(maxsize=1)
    def allowed(entry, revision):
        if not reader:
            return True
        if reader.revision != revision:
            raise ValueError("catalog revision mismatch")
        return keywords_pass(catalog_build.pinned_keywords(reader, entry)[1], include, exclude)

    # Resolve a narrow page on the (entry,evaluation) tree. The native
    # store freezes the entire result of execute(), even for fetchone().
    # Keep large observations, bindings and programs out of that cursor.
    programs = getattr(args, "kind", "programs") == "programs"
    detail = programs and getattr(args, "format", None) != "ids"
    # Sequence groups and Python-side filters can consume more candidates
    # than the requested output. Keep their normal seek window.
    page_size = 64
    limit = getattr(args, "limit", None)
    if programs and not (args.tier or include or exclude) and type(limit) is int and 0 < limit < page_size:
        page_size = limit
    if extensions:
        observed = "EXISTS(SELECT 1 FROM extension_observations x WHERE x.verdict=v.id)"
        verdicts = db.publication_tables()[2]
    else:
        observed = "0"
    query = f"""SELECT v.entry,v.evaluation,v.id,e.revision,
            json_extract(v.result,'$.matched'),json_extract(v.result,'$.eligible'),
            json_extract(v.result,'$.stop_reason'),{observed}
        FROM recipient_verdicts v CROSS JOIN fitted_evaluations e ON e.id=v.evaluation
        WHERE json_extract(v.result,'$.stop_reason') IN ('source_end','source_limited')
        AND {qualification.ACTIVE_VERDICTS}"""
    if args.category == "possible-extension":
        query += " AND " + observed
    if args.category == "qualified" or args.tier:
        query += " AND json_extract(v.result,'$.eligible')"

    def candidates():
        if entries is None:
            seek = "(v.entry,v.evaluation)>(?,?)"
            selected = ("",)
        else:
            seek = "v.entry=? AND v.evaluation>?"
            selected = sorted(set(entries))
        for key in selected:
            after = key, ""
            sql = query + f" AND {seek} ORDER BY v.entry,v.evaluation LIMIT ?"
            while page := db.execute(sql, (*after, page_size)).fetchall():
                yield from page
                if len(page) != page_size:
                    break
                after = page[-1][:2]

    for entry, evaluation, verdict, revision, matched, eligible, stop, extended in candidates():
        tier = qualification.current_band(matched) if eligible else None
        if (args.tier and tier not in args.tier) or not allowed(entry, revision):
            continue
        prediction = None
        if extended:
            result, observation = db.execute(f"""SELECT v.result,x.observation FROM {verdicts} v
                JOIN extension_observations x ON x.verdict=v.id WHERE v.id=+?""", (verdict,)).fetchone()
            prediction = qualification.extension_projection(evaluation, entry, json.loads(result),
                                                               json.loads(observation))
        row = dict(generation=generation, entry=entry, tier=tier, matched=matched,
                   qualification_policy=ORIGINAL_POLICY, full_match=stop == "source_end",
                   qualified=bool(eligible), stop_reason=stop, possible_extension=prediction)
        if detail:
            structure, raw, rules, held, source = db.execute("""SELECT e.structure,e.assignment,e.rules,
                    json_extract(v.result,'$.held_out'),json_extract(v.result,'$.source_id')
                FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation WHERE v.id=+?""",
                (verdict,)).fetchone()
            assignment = json.loads(raw)
            row.update(held_out=held, audit_id=verdict, source_id=source, assignment=assignment,
                       rule=json.loads(rules)[0], program=_native.validate_assignment(structure, assignment))
        yield row


def sequence_rows(rows):
    for entry, group in groupby(rows, itemgetter("entry")):
        best, count, extension = None, 0, False
        for row in group:
            count += 1
            extension |= row["possible_extension"] is not None
            if best is None or (bool(row["tier"]), row["matched"]) > (bool(best["tier"]), best["matched"]):
                best = row
        yield dict(generation=best["generation"], entry=entry, tier=best["tier"], matched=best["matched"],
                   qualification_policy=best["qualification_policy"], program_count=count,
                   full_match=best["full_match"], stop_reason=best["stop_reason"],
                   qualified=best["qualified"], possible_extension=extension)


def related_text(report):
    """Render the same ranked witnesses as JSON, followed by separate evidence."""
    def show(value):
        return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)

    yield f"Related programs · generation {report['generation']} · {report['format']}"
    for field in ("query", "catalog", "model", "feature_policy", "rank_policy", "available_signals", "scope"):
        yield f"{field.replace('_', ' ').title()}  {show(report[field])}"
    for omission in report["omissions"]:
        yield f"Unavailable  {omission}"
    if report["scope"]["fewer_than_requested"]:
        yield f"Found {len(report['results'])} of {report['scope']['limit']} requested donors"
    for row in report["results"]:
        tie = " (tie)" if row["tied"] else ""
        yield f"#{row['rank']}  {row['id']}  {row['score']}{tie}"
        yield f"  Structure  {row['structure']}"
        yield f"  Constants  {show(row['constants'])}"
        yield f"  Ground  {row['ground']}"
        yield f"  Scores  {show(row['scores'])}  Ranks  {show(row['ranks'])}"
        yield f"  Contributions  {show(row['contributions'])}"
        if "query_structure" in row["witness"]:
            yield f"  Matched query  {row['witness']['query_structure']}"
        for field in ("shared", "differences"):
            for item in row["witness"][field]:
                key = item["key"]
                yield (f"  {field.title()}  {key['view']} {key['field']}  {key['value']}  "
                       f"query {show(item['query'])}  donor {show(item['donor'])}")
    yield "Qualification evidence"
    for key, evidence in report["evidence"].items():
        yield f"  {key}  {show(evidence)}"


def run_related(args):
    import pickle
    from .related import saved_search

    try:
        report = saved_search(args)
        if args.format == "json":
            print(json.dumps(report, sort_keys=True, allow_nan=False))
        else:
            print(*related_text(report), sep="\n")
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error, KeyError, AttributeError,
            TypeError, EOFError, pickle.UnpicklingError) as exc:
        print(f"Related search failed. {exc}", file=sys.stderr)
        return 2
