"""List saved solutions directly from the indexed compact archive."""

import hashlib
import heapq
import json
import math
from decimal import Decimal
import os
import re
import sqlite3
import sys
from collections import Counter, namedtuple
from contextlib import closing, nullcontext
from functools import lru_cache
from itertools import chain, groupby
from operator import itemgetter
from pathlib import Path

from . import compact, qualification
from .archive_reader import latest, open_reader, publication


CATEGORIES = ("qualified", "full-match", "possible-extension")
Verdict = namedtuple("Verdict", "tier matched stop_reason prediction")
Match = namedtuple("Match", "program result event verdict key audit events")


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


def witness_query(detailed, ranked):
    columns = "e.rowid,e.id,count(*) OVER ()" if detailed else "e.rowid"
    order = "e.id" if ranked else "e.rowid"
    return f"""SELECT {columns} FROM clean_events e JOIN generations g ON g.id=e.generation
        WHERE e.result=? AND e.generation<=? AND g.summary IS NOT NULL ORDER BY {order} LIMIT 1"""


WITNESS = witness_query(False, False)


def result_query(entries, tiers):
    # The unique result index is ordered by (entry, program, prompt, verdict).
    stops = qualification.FULL_MATCH_STOPS
    sql = f"""SELECT r.entry,r.program,r.id,r.verdict,r.band,r.held_out,r.stop_reason FROM clean_results r
        WHERE r.stop_reason IN ({','.join('?' for _ in stops)})"""
    args = list(stops)
    if entries is not None:
        sql += " AND r.entry IN (SELECT value FROM json_each(?))"
        args.append(json.dumps(entries))
    if tiers:
        sql += f" AND r.band IN ({','.join('?' for _ in tiers)})"
        args.extend(tiers)
    return sql + " ORDER BY r.entry,r.program", args


def matching_groups(db, generation, category, entries, tiers, group_key, *, detailed=False, ranked=False, unscored=None):
    broken = set()
    for entry in ([None] if entries is None else entries):
        if unscored is None:
            compact.require_links(db, generation, entry)
        else:
            for _, _, result in compact.missing_links(db, generation, entry):
                unscored["missing_reference"] += 1
                broken.add(result)
    query = witness_query(True, ranked) if detailed else WITNESS

    @lru_cache(maxsize=256)
    def verdict(key):
        # Thousands of programs can share a verdict with 10,001 checked indices.
        # Decode it once while nearby results use it, retaining only display fields.
        row = db.execute("SELECT value FROM clean_objects WHERE id=?", (key,)).fetchone()
        if not row:
            return None, None
        q = json.loads(row[0])
        if qualification.full_match(q):
            tier = q["band"] if qualification.active_eligible(q) else None
            return Verdict(tier, q["matched"], q["stop_reason"], q.get("possible_extension")), (
                q["band"], q["held_out"], q["stop_reason"])
        return None, None

    def matches(candidates):
        for entry, program, result, key, band, held, stop in candidates:
            if result in broken:
                continue
            q, index = verdict(key)
            if index != (band, held, stop) or q is None or band != qualification.band_for(q.matched):
                witness = db.execute(query, (result, generation)).fetchone()
                if witness and unscored is None:
                    raise ValueError(f"inconsistent result index for {entry} result {result}")
                if witness:
                    unscored["inconsistent_index"] += witness[2]
                continue
            if (tiers and q.tier not in tiers) or (category == "qualified" and q.tier is None):
                continue
            if category == "possible-extension" and q.prediction is None:
                continue
            # Sparse extension searches only touch the event index for actual predictions.
            witness = db.execute(query, (result, generation)).fetchone()
            if witness:
                yield Match(program, result, witness[0], q, key, *(witness[1:] if detailed else (None, 1)))

    # Form groups before evaluating verdicts. A limited export can finish its
    # last group without looking for another qualifying program in later entries.
    results = db.execute(*result_query(entries, tiers))
    for identity, candidates in groupby(results, group_key):
        yield identity, matches(candidates)


class SequenceSummary:
    def __init__(self):
        self.programs = self.matched = self.qualified = 0
        self.extension = False
        self.previous = None

    def add(self, row):
        # Result rows arrive grouped by program, including after filtering.
        if row.program != self.previous:
            self.programs += 1
            self.previous = row.program
        q = row.verdict
        self.matched = max(self.matched, q.matched)
        if q.tier is not None:
            self.qualified = max(self.qualified, q.matched)
        self.extension |= q.prediction is not None

    def row(self, entry, generation):
        return dict(generation=generation, entry=entry, tier=qualification.band_for(self.qualified),
                    matched=self.matched, program_count=self.programs, full_match=True,
                    possible_extension=self.extension)


def sequence_rows(groups, generation):
    for entry, group in groups:
        summary = SequenceSummary()
        for row in group:
            summary.add(row)
        if summary.programs:
            yield summary.row(entry, generation)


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


def index_hash(indices):
    return hashlib.sha256(json.dumps(indices, separators=(",", ":")).encode()).hexdigest()


def keywords_pass(words, include, exclude):
    return not (include or exclude) or (words is not None and include <= words and not exclude & words)


def metrics(bits, cost):
    return dict(magnitude_bits=bits, program_bits=cost, savings=bits - cost, ratio=bits / cost)


def rank_key(row, metric):
    witness = row.get("best_program", row)
    return -witness[metric], row["entry"], witness["program_id"], witness["audit_id"]


def ordered_witnesses(db, groups):
    """Spill only keys, group totals and references. Keep the archive snapshot open."""
    with closing(sqlite3.connect("")) as ranks:
        ranks.execute("PRAGMA cache_size=-2048")
        ranks.execute("""CREATE TABLE ranks(metric REAL,entry TEXT,program INTEGER,audit TEXT,
            event INTEGER,result INTEGER,verdict INTEGER,summary TEXT,score TEXT,
            PRIMARY KEY(metric,entry,program,audit)) WITHOUT ROWID""")
        ranks.executemany("INSERT INTO ranks VALUES(?,?,?,?,?,?,?,?,?)",
            ((*key, match.event, match.result, match.key, json.dumps(summary), json.dumps(score))
             for key, match, score, summary in groups))
        for metric, entry, program, audit, event, result, key, summary, score in ranks.execute(
                "SELECT * FROM ranks ORDER BY metric,entry,program,audit"):
            raw, = db.execute("SELECT value FROM clean_objects WHERE id=?", (key,)).fetchone()
            q = json.loads(raw)
            verdict = Verdict(q["band"] if qualification.active_eligible(q) else None,
                              q["matched"], q["stop_reason"], q.get("possible_extension"))
            match = Match(program, result, event, verdict, key, audit, 1)
            yield (metric, entry, program, audit), match, json.loads(score), json.loads(summary)


def enriched(db, args, generation, revision, entries):
    from . import _native, catalog_build

    def tokens(values):
        words = catalog_build.keyword_set(values) if values else frozenset()
        if words is None:
            raise ValueError("invalid keyword")
        return words

    include, exclude = tokens(args.include_keyword), tokens(args.exclude_keyword)
    if include & exclude:
        raise ValueError("contradictory keyword filters")
    if not args.catalog:
        raise ValueError("enriched listings require --catalog")
    if (any(x is not None and not math.isfinite(x) for x in (args.min_ratio, args.min_savings))
            or args.min_ratio is not None and args.min_ratio < 0):
        raise ValueError("expected finite thresholds and nonnegative ratio")
    scoring = args.rank or args.min_ratio is not None or args.min_savings is not None
    if scoring and getattr(_native, "COST_VERSION", None) != "oeis-writer-bits/v1":
        raise ValueError("unsupported cost version")
    reader = _native.CatalogReader(args.catalog)
    if reader.revision != revision:
        raise ValueError("catalog revision mismatch")
    counts = dict(examined=0, unknown=0, conflicting=0, aligned=0, unscored=Counter(),
                  keyword_excluded=0, selected=0)

    @lru_cache(maxsize=256)
    def window(entry, key):
        raw, = db.execute("SELECT value FROM clean_objects WHERE id=?", (key,)).fetchone()
        values = reader.matched_values(entry, raw)
        return magnitude(values), index_hash(json.loads(raw)["checked_indices"])

    @lru_cache(maxsize=4096)
    def cost(program):
        structure, encoded = db.execute("""
            SELECT s.value,a.value FROM clean_programs p
            JOIN clean_objects s ON s.id=p.structure JOIN clean_objects a ON a.id=p.assignment
            WHERE p.id=?""", (program,)).fetchone()
        return _native.program_bits(structure, json.loads(encoded))

    def survivors(entry, group):
        for match in group:
            if not scoring:
                yield match, {"entry": entry}
                continue
            try:
                bits, digest = window(entry, match.key)
                row = db.execute("""SELECT a.* FROM qualification_audits a
                        JOIN clean_events e ON e.id=a.id JOIN clean_results r ON r.id=e.result
                        WHERE e.rowid=? AND a.id=? AND e.result=? AND r.program=? AND a.entry=?""",
                        (match.event, match.audit, match.result, match.program, entry)).fetchone()
                if not row:
                    raise ValueError("missing_reference")
                audit = qualification.AuditRow(*row)
                payload = qualification.read_record(audit, revision)
                if json.loads(_native.tokens(audit.structure)) != payload["target"]:
                    raise ValueError("misaligned_binding")
                _native.validate_frozen(audit.structure, payload["assignment"], audit.wasm, payload["literals"])
                score = metrics(bits, cost(match.program))
            except ValueError as exc:
                counts["unscored"][str(exc)] += match.events
                continue
            counts["aligned"] += match.events
            if ((args.min_savings is None or score["savings"] >= args.min_savings)
                    and (args.min_ratio is None or score["ratio"] >= args.min_ratio)):
                yield match, dict(score, index_hash=digest, program_id=match.program,
                                  cost_version=_native.COST_VERSION, audit_id=match.audit, entry=entry)

    def rows():
        groups = matching_groups(db, generation, args.category, entries, sorted(set(args.tier)),
                                 itemgetter(0), detailed=True, ranked=bool(args.rank),
                                 unscored=counts["unscored"] if scoring else None)
        for entry, group in groups:
            first = next(group, None)
            if first is None:
                continue
            counts["examined"] += 1
            status, words = catalog_build.pinned_keywords(reader, entry)
            if status != "known":
                counts[status] += 1
            if not keywords_pass(words, include, exclude):
                counts["keyword_excluded"] += 1
                continue
            passing = survivors(entry, chain([first], group))
            sequences = args.kind == "sequences"
            for _, candidates in groupby(passing, lambda pair: None if sequences else pair[0].program):
                winner = None
                summary = SequenceSummary() if sequences else None
                for match, score in candidates:
                    if sequences:
                        summary.add(match)
                    key = (rank_key(score, args.rank) if args.rank else
                           tuple(-v for v in evidence_rank(match)))
                    if winner is None or key < winner[0]:
                        winner = key, match, score
                counts["selected"] += 1
                yield *winner, summary.row(entry, generation) if sequences else None

    def render(groups):
        for _, best, score, summary in groups:
            if summary is not None and not scoring:
                yield summary
                continue
            entry = score["entry"]
            witness = next(program_rows(db, [((entry, best.program), [best])], generation))
            witness.update(score)
            yield dict(summary, best_program=witness) if summary is not None else witness

    if args.rank:
        selected = (heapq.nsmallest(args.limit, rows(), key=itemgetter(0)) if args.limit
                    else ordered_witnesses(db, rows()))
    else:
        selected = (row for i, row in enumerate(rows()) if not args.limit or i < args.limit)
    print_rows(args.kind, render(selected), args.format, None, scoring)
    print(json.dumps(counts), file=sys.stderr)


SEQUENCE_TABLE = "{:>5}  {:7}  {:<10}  {:>7}  {:>8}  {:>4}  {:>9}"
PROGRAM_TABLE = "{:>5}  {:7}  {:<10}  {:>7}  {:>10}  {:>15}  {:64}  {}"


def print_rows(kind, rows, output, limit, scoring=False):
    if output == "table":
        if scoring:
            print("# Witness program ID, audit ID, magnitude proxy (bits), program bits, savings, ratio, "
                  "matched, stop, next index, predicted value")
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
            if "qualified" in row and not row["qualified"]:
                label = "main-only" if row["stop_reason"] == "source_limited" else "short-end"
            fields = row["generation"], row["entry"], label, row["matched"]
            if kind == "sequences":
                print(SEQUENCE_TABLE.format(*fields, row["program_count"], "yes" if row["full_match"] else "no",
                                            "yes" if row["possible_extension"] else "no"))
            else:
                prediction = row["possible_extension"] or {}
                print(PROGRAM_TABLE.format(*fields, prediction.get("index", "-"), prediction.get("value", "-"),
                                           row["audit_id"], row["program"]))
            if scoring:
                w = row.get("best_program", row)
                prediction = w["possible_extension"] or {}
                print("  ", *(w[k] for k in ("program_id", "audit_id", "magnitude_bits",
                                             "program_bits", "savings", "ratio", "matched", "stop_reason")),
                      prediction.get("index", "-"), prediction.get("value", "-"))
        if number == limit:
            break


def run_listing(args):
    try:
        entries = entry_filter(args.entry, args.ids_file)
        if (Path(args.state) / "recovery").is_dir():
            _original_listing(args, entries)
            sys.stdout.flush()
            return 0
        if set(args.tier) - set(qualification.BANDS):
            raise ValueError("tier does not belong to capped evidence")
        with closing(open_reader(args.state)) as db:
            db.execute("BEGIN")
            head = latest(db)
            if head is None:
                raise ValueError("archive has no completed publication")
            generation = args.generation or head[0]
            if generation > head[0]:
                raise ValueError(f"generation {generation} has no completed publication")
            pin, _, _ = publication(db, generation)
            if (args.catalog or args.include_keyword or args.exclude_keyword or args.rank
                    or args.min_savings is not None or args.min_ratio is not None):
                enriched(db, args, generation, pin["catalog_revision"], entries)
                sys.stdout.flush()
                return 0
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


def _original_programs(db, generation, args, entries):
    """Stream only live proofs. A limited or short end remains reportable."""
    from . import _native, catalog_build
    from .evidence import ORIGINAL_POLICY

    if args.rank or args.min_savings is not None or args.min_ratio is not None:
        raise ValueError("current listings do not support --rank, --min-savings or --min-ratio, even with --catalog")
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

    observation, link = "NULL", ""
    if extensions:
        observation = "x.observation"
        how = "JOIN" if args.category == "possible-extension" else "LEFT JOIN"
        link = f"{how} extension_observations x ON x.verdict=v.id"
    query = f"""SELECT v.entry,v.id,v.result,e.binding,e.revision,e.rules,e.id,{observation}
        FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation {link}
        WHERE json_extract(v.result,'$.stop_reason') IN ('source_end','source_limited')
        AND {qualification.ACTIVE_VERDICTS}"""
    values = []
    if entries is not None:
        query += " AND v.entry IN (SELECT value FROM json_each(?))"
        values.append(json.dumps(entries))
    for row in db.execute(query + " ORDER BY v.entry,v.evaluation", values):
        entry, verdict, raw, encoded, revision, rules, evaluation, observed = row
        check = json.loads(raw)
        prediction = qualification.extension_projection(evaluation, entry, check, json.loads(observed) if observed else None)
        tier = qualification.current_band(check["matched"]) if check["eligible"] else None
        if ((args.category == "qualified" and tier is None) or (args.tier and tier not in args.tier)
                or not allowed(entry, revision)):
            continue
        binding = json.loads(encoded)
        assignment = binding["assignment"]
        yield dict(generation=generation, entry=entry, tier=tier, matched=check["matched"],
                   held_out=check["held_out"], qualification_policy=ORIGINAL_POLICY,
                   full_match=check["stop_reason"] == "source_end", qualified=check["eligible"],
                   stop_reason=check["stop_reason"], possible_extension=prediction, audit_id=verdict,
                   source_id=check["source_id"], assignment=assignment, rule=json.loads(rules)[0],
                   program=_native.validate_assignment(binding["structure"], assignment))


def _original_sequences(rows):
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


def _original_listing(args, entries):
    from .state import RecoveryPoints

    if set(args.tier) - set(qualification.CURRENT_BANDS):
        raise ValueError("tier does not belong to original-source evidence")
    with RecoveryPoints(args.state).publication(args.generation) as (record, owner):
        rows = _original_programs(owner.db, record["generation"], args, entries)
        if args.kind == "sequences":
            rows = _original_sequences(rows)
        print_rows(args.kind, rows, args.format, args.limit)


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
