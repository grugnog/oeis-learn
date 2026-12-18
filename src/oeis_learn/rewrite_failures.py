"""Export published simplifier failures and replay their first differences on CPU."""

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

from . import compact, qualification
from .archive_reader import latest, open_reader, publication, read_assets
from .rewrite_metrics import FAILURES, failure_reason

FORMAT = "oeis-rewrite-failures/v1"


def encoded(record):
    return (qualification.encode(record) + "\n").encode()


def case_identity(rewrite):
    """Deduplicate the bound reproducer, including its observed outcomes and limits."""
    comparison = rewrite.get("comparison") or {}
    pair = comparison.get("first_difference")
    disposition = rewrite["disposition"]
    if disposition not in FAILURES:
        raise ValueError("expected a failed rewrite")
    if pair:
        if len(pair) != 2 or pair[0]["index"] != pair[1]["index"] or not rewrite.get("proposed"):
            raise ValueError("invalid first difference")
        qualification.integer_key(pair[0]["index"])
    elif disposition == "rejected" or comparison.get("stop_reason") == "dual_exhaustion":
        raise ValueError("missing first difference")
    # The original comparison policy recorded both outcomes without a stop_reason.
    replayable = bool(pair and comparison["disposition"] == disposition
                      and all(side["outcome"] != "worker_failure" for side in pair))
    key = [rewrite["original"], rewrite.get("proposed"), rewrite["guest_sha256"], rewrite["policy"],
           disposition, pair]
    if not replayable:
        key.extend([rewrite.get("detail"), comparison, rewrite.get("inputs")])
    return hashlib.sha256(encoded(key)).hexdigest(), replayable


def resolve_history(rewrite, roots, *, readers=None):
    """Resolve only the referenced origin. Never match a later visit by entry."""
    seen = set()
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        problems = []
        for root in dict.fromkeys(roots):
            try:
                record = compact.expand(rewrite, [root], timeout=0.25, readers=readers)
                if any(k in rewrite and rewrite[k] != record.get(k) for k in ("version", "disposition")):
                    raise ValueError("inconsistent comparison metadata")
            except compact.HistoryUnavailable:
                continue
            except sqlite3.OperationalError as exc:
                cause = "busy" if getattr(exc, "sqlite_errorcode", None) in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "unreadable"
                problems.append(f"{cause} {root}: {exc}")
            except (ValueError, sqlite3.DatabaseError, TypeError, KeyError) as exc:
                problems.append(f"corrupt {root}: {exc}")
            else:
                rewrite = record
                break
        else:
            raise ValueError(f"rewrite history {key}: " + (" / ".join(problems) or "missing key"))
    return rewrite


def failure_rows(db, since, head):
    # Filter the small event headers before reading any interned program or qualification arrays.
    query = """SELECT id,generation FROM clean_events WHERE generation>? AND generation<=?
        AND json_extract(extra,'$.rewrite.disposition') IN (?,?) ORDER BY generation,rowid"""
    for identity, generation in db.execute(query, (since, head, *FAILURES)):
        row = db.execute("SELECT * FROM qualification_audits WHERE id=?", (identity,)).fetchone()
        if row is None or row[1] != generation:
            raise ValueError(f"missing qualification for audit {identity}")
        yield qualification.AuditRow(*row)


def read_failure(db, audit, revision, roots, readers, guests):
    payload = qualification.read_record(audit, revision)
    header = payload["rewrite"]
    rewrite = resolve_history(header, roots, readers=readers)
    # Conversions can carry older, retired attempts. Only the new decision belongs to this event.
    rewrite = {k: v for k, v in rewrite.items() if k not in ("prior_attempts", "incoming_audit")}
    rules, guest = read_assets(db, audit.rule, guests)
    digest = hashlib.sha256(guest).hexdigest()
    if rewrite.setdefault("guest_sha256", digest) != digest:  # v1 stored the guest only on the audit.
        raise ValueError("rewrite guest differs from archived execution rule")
    original = rewrite["original"]
    if (original["structure"] != audit.structure or original["assignment"] != payload["assignment"]
            or original["executable"] != dict(wasm=list(audit.wasm), literals=payload["literals"], rules=rules)
            or (rewrite.get("proposed") and rewrite["proposed"]["executable"]["rules"] != rules)):
        raise ValueError("failure does not match the archived fallback or execution limits")
    identity, replayable = case_identity(rewrite)
    occurrence = dict(case_id=identity, entry=audit.entry, generation=audit.generation, audit_id=audit.id,
                      history_ref=header.get("history_ref"), representative=bool(audit.representative),
                      attempt=payload.get("attempt"), origin=payload.get("origin"),
                      qualification_stop=payload["qualification"]["stop_reason"])
    if not replayable:
        occurrence.update(prompt=payload["prompt"], source_id=payload["qualification"]["source_id"],
                          qualification_detail=payload["qualification"].get("detail"))
    return occurrence, rewrite, replayable


def write_cases(archive, rows, guests):
    """Stream both published and disposable comparisons into the CPU replay format."""
    seen, reasons = set(), Counter()
    diagnostics = occurrences = 0
    with tempfile.TemporaryFile() as events:
        with archive.open("cases.jsonl", "w", force_zip64=True) as cases:
            for event, rewrite, replayable in rows:
                key = event["case_id"]
                occurrences += 1
                if key not in seen:
                    seen.add(key)
                    reason = failure_reason(rewrite)
                    reasons[reason] += 1
                    diagnostics += int(not replayable)
                    cases.write(encoded(dict(event, reason=reason, replayable=replayable, rewrite=rewrite)))
                # Keep every trace and source even when multiple entries share one reproducer.
                evidence = {k: v for k, v in rewrite.items() if k not in ("original", "proposed", "comparison")}
                events.write(encoded(dict(event, rewrite=evidence)))
        events.seek(0)
        with archive.open("occurrences.jsonl", "w", force_zip64=True) as out:
            shutil.copyfileobj(events, out)
    for digest, guest in guests.items():
        archive.writestr(f"guests/{digest}.wasm", guest)
    return dict(format=FORMAT, occurrences=occurrences, cases=len(seen), by_reason=dict(reasons),
                replayable=len(seen) - diagnostics, diagnostic_only=diagnostics)


def export_failures(state, since, stream, history_roots=()):
    with ExitStack() as stack:
        db = stack.enter_context(closing(open_reader(state)))
        db.execute("BEGIN")
        row = latest(db)
        if row is None:
            raise ValueError("no completed generation")
        head = row[0]
        if not 0 <= since <= head:
            raise ValueError(f"--since-generation must be between 0 and {head}")
        pin, _, _ = publication(db, head)
        print(f"Reading published rewrite failures after G{since} through G{head}", file=sys.stderr, flush=True)
        roots = tuple(dict.fromkeys([compact.history_directory(state), *(Path(p).resolve() for p in history_roots)]))
        readers = compact.history_readers(stack, roots)
        guests, totals = {}, Counter()
        archive = stack.enter_context(zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED))

        def rows():
            last = time.monotonic()
            for audit in failure_rows(db, since, head):
                try:
                    event, rewrite, replayable = read_failure(db, audit, pin["catalog_revision"], roots, readers, guests)
                except (ValueError, TypeError, KeyError) as exc:
                    raise ValueError(f"G{audit.generation} audit {audit.id}: {exc}") from exc
                totals[audit.generation, rewrite["disposition"]] += 1
                yield event, rewrite, replayable
                if time.monotonic() - last >= 15:
                    print(f"G{audit.generation}/{head}, {sum(totals.values())} occurrences", file=sys.stderr, flush=True)
                    last = time.monotonic()

        manifest = write_cases(archive, rows(), guests)
        with archive.open("generations.jsonl", "w") as generations:
            query = "SELECT id,digest,summary FROM generations WHERE id>? AND id<=? ORDER BY id"
            for number, digest, summary in db.execute(query, (since, head)):
                status = json.loads(summary)
                metrics = status.get("rewrite_metrics")
                if metrics and any(metrics[k] != totals[number, k] for k in FAILURES):
                    raise ValueError(f"failure counts disagree with publication G{number}")
                generations.write(encoded(dict(generation=number, checkpoint_digest=digest,
                    source_revision=status.get("source_revision"), rewrite_metrics=metrics,
                    occurrences={k: totals[number, k] for k in FAILURES})))
        db.rollback()
        manifest.update(since_generation=since, through_generation=head, publication=pin)
        archive.writestr("manifest.json", encoded(manifest))
        return manifest


def frozen_program(side):
    from . import _native

    rebuilt = json.loads(_native.frozen_package(side["structure"], side["assignment"]))
    # The archive may use historical fuel and memory limits. Never substitute today's defaults.
    rebuilt["rules"] = side["executable"]["rules"]
    if rebuilt != side["executable"]:
        raise ValueError("frozen program differs from the recorded source and binding")
    return qualification.encode(rebuilt)


def replay_failures(path):
    from . import _native

    guests, seen, mismatches = {}, set(), []
    reproduced = diagnostics = 0
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["format"] != FORMAT:
            raise ValueError("unsupported rewrite failure archive")
        with archive.open("cases.jsonl") as cases:
            for case in map(json.loads, cases):
                rewrite = case["rewrite"]
                key, replayable = case_identity(rewrite)
                if key != case["case_id"] or key in seen or replayable != case["replayable"]:
                    raise ValueError(f"changed or duplicate rewrite case {key}")
                seen.add(key)
                digest = rewrite["guest_sha256"]
                if digest not in guests:
                    guest = archive.read(f"guests/{digest}.wasm")
                    if hashlib.sha256(guest).hexdigest() != digest:
                        raise ValueError(f"changed guest {digest}")
                    guests[digest] = guest
                if not replayable:
                    diagnostics += 1
                    continue
                if rewrite["policy"] not in ("frozen-comparison/v1", "frozen-comparison/v2"):
                    raise ValueError(f"unsupported comparison policy at {key}")
                expected = rewrite["comparison"]
                index = expected["first_difference"][0]["index"]
                result = json.loads(_native.compare_frozen(
                    frozen_program(rewrite["original"]), frozen_program(rewrite["proposed"]),
                    guests[digest], [index],
                ))
                if (result["disposition"] != expected["disposition"]
                        or result["first_difference"] != expected["first_difference"]
                        or ("stop_reason" in expected and result["stop_reason"] != expected["stop_reason"])):
                    mismatches.append(dict(case_id=key, audit_id=case["audit_id"], entry=case["entry"],
                                           index=index, observed=result))
                else:
                    reproduced += 1

        with archive.open("occurrences.jsonl") as events:
            occurrences = 0
            referenced = set()
            for event in map(json.loads, events):
                referenced.add(event["case_id"])
                occurrences += 1
        if (referenced != seen or len(seen) != manifest["cases"] or occurrences != manifest["occurrences"]
                or diagnostics != manifest["diagnostic_only"] or len(seen) - diagnostics != manifest["replayable"]):
            raise ValueError("incomplete rewrite failure archive")
    return dict(cases=len(seen), occurrences=occurrences, reproduced=reproduced,
                diagnostic_only=diagnostics, mismatches=mismatches)


def run_command(args):
    try:
        if args.command == "replay-rewrite-failures":
            result = replay_failures(args.input)
            print(json.dumps(result))
            return int(bool(result["mismatches"]))

        # Publish only after the complete ZIP, including its central directory, was written successfully.
        stdout = args.output == "-"
        directory = None if stdout else Path(args.output).parent
        with tempfile.NamedTemporaryFile(dir=directory) as temp:
            report = export_failures(args.state, args.since_generation, temp, args.history_root)
            temp.flush()
            if stdout:
                temp.seek(0)
                shutil.copyfileobj(temp, sys.stdout.buffer)
                sys.stdout.buffer.flush()
            else:
                os.link(temp.name, args.output)
        print(json.dumps(report), file=sys.stderr if stdout else sys.stdout)
        return 0
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, zipfile.BadZipFile, RuntimeError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
