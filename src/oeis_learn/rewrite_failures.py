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
    if pair:
        if len(pair) != 2 or pair[0]["index"] != pair[1]["index"] or not rewrite.get("proposed"):
            raise ValueError("invalid first difference")
        qualification.integer_key(pair[0]["index"])
    elif disposition == "rejected" or comparison.get("stop_reason") == "dual_exhaustion":
        raise ValueError("missing first difference")
    if disposition not in FAILURES and not (
        disposition == "improvement" and pair and pair[1]["outcome"] == "value"
        and pair[0]["outcome"] in ("fuel_exhausted", "memory_exhausted")
    ):
        raise ValueError("expected a rewrite failure or recovery")
    # The original comparison policy recorded both outcomes without a stop_reason.
    replayable = bool(pair and comparison["disposition"] == disposition
                      and all(side["outcome"] != "worker_failure" for side in pair))
    key = [rewrite["original"], rewrite.get("proposed"), rewrite["guest_sha256"], rewrite["policy"],
           disposition, pair]
    if not replayable:
        key.extend([rewrite.get("detail"), comparison, rewrite.get("inputs")])
    return hashlib.sha256(encoded(key)).hexdigest(), replayable


def failure_rows(db, since, head):
    # Filter the small event headers before reading any interned program or qualification arrays.
    query = """SELECT id,generation FROM clean_events WHERE generation>? AND generation<=?
        AND json_extract(extra,'$.rewrite.disposition') IN (?,?) ORDER BY generation,rowid"""
    for identity, generation in db.execute(query, (since, head, *FAILURES)):
        row = db.execute("SELECT * FROM qualification_audits WHERE id=?", (identity,)).fetchone()
        if row is None or row[1] != generation:
            raise ValueError(f"missing qualification for audit {identity}")
        yield qualification.AuditRow(*row)


def read_failure(db, audit, revision, history, guests):
    payload = qualification.read_record(audit, revision)
    header = payload["rewrite"]
    rewrite = compact.expand(header, history)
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
    """Stream published comparisons into the CPU replay format."""
    seen, reasons = set(), Counter()
    diagnostics = occurrences = 0
    with tempfile.TemporaryFile() as events:
        with archive.open("cases.jsonl", "w", force_zip64=True) as cases:
            for event, rewrite, replayable in rows:
                key = event["case_id"]
                occurrences += 1
                if key not in seen:
                    seen.add(key)
                    reason = event.get("effect") or failure_reason(rewrite)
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


def export_failures(state, since, stream):
    if (Path(state) / "recovery").is_dir():
        return _export_current(Path(state), since, stream)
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
        history = stack.enter_context(compact.history_reader(state))
        guests, totals = {}, Counter()
        archive = stack.enter_context(zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED))

        def rows():
            last = time.monotonic()
            for audit in failure_rows(db, since, head):
                try:
                    event, rewrite, replayable = read_failure(db, audit, pin["catalog_revision"], history, guests)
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
                if rewrite["policy"] not in ("frozen-comparison/v1", "frozen-comparison/v2",
                                             "full-comparison/v1", "full-comparison/v2"):
                    raise ValueError(f"unsupported comparison policy at {key}")
                expected = rewrite["comparison"]
                index = expected["first_difference"][0]["index"]
                result = replay_pair(rewrite, guests[digest], index)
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
            report = export_failures(args.state, args.since_generation, temp)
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


def replay_pair(saved, guest, index):
    from . import _native

    programs = [frozen_program(saved[key]) for key in ("original", "proposed")]
    result = json.loads(_native.compare_frozen(*programs, guest, [index]))
    if result["disposition"] == "improvement":
        # The short comparison API stores only the recovered value. Recheck
        # both sides so the original kind of exhaustion is authenticated too.
        result["first_difference"] = [
            json.loads(_native.execute_frozen(p, guest, [index]))[0] for p in programs]
    return result


def full_replay(row, witness=None):
    """Reproduce one full-window witness independently of current catalog data."""
    from . import _native, rewrite

    evidence, saved = row["evidence"], row["replay"]
    guest = _native.guest_bytes()
    if (saved["policy"] != rewrite.FULL_COMPARISON
            or hashlib.sha256(guest).hexdigest() != saved["guest_sha256"]):
        raise ValueError("incompatible comparison policy or guest")
    witness = witness or evidence.get("first_difference") or evidence.get("first_inconclusive")
    if witness is None:
        if evidence.get("disposition") == "rejected":
            raise ValueError("missing comparison difference")
        return None
    left, right = witness["original"], witness["replacement"]
    if left["index"] != right["index"]:
        raise ValueError("inconsistent comparison inputs")
    qualification.integer_key(left["index"])
    observed = replay_pair(saved, guest, left["index"])
    expected = evidence["disposition"]
    if not evidence.get("complete", True) and witness == evidence.get("first_difference"):
        expected = "rejected"
    if any(item["first"] == witness for kind, item in evidence.get("effects", {}).items()
           if kind in ("invalid_change", "numeric_disagreement")):
        expected = "rejected"
    if observed["disposition"] != expected or observed["first_difference"] != [left, right]:
        raise ValueError("could not reproduce archived comparison")
    return observed


def restore_revocations(session):
    """Refresh the enabled switches from the same work image as membership."""
    from . import rewrite

    db = session.db
    db.execute("""CREATE TABLE IF NOT EXISTS comparison_links(
        key TEXT PRIMARY KEY REFERENCES comparison_log(key), proposal TEXT NOT NULL,
        entry TEXT NOT NULL, digest TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS comparisons_by_proposal
        ON comparison_links(proposal,entry)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rewrite_revocations(
        version TEXT, rule TEXT, witness TEXT NOT NULL, PRIMARY KEY (version,rule))""")
    db.execute("""CREATE TABLE IF NOT EXISTS revoked_proposals(
        proposal TEXT PRIMARY KEY REFERENCES fitted_proposals(id), witness TEXT NOT NULL)""")
    # A re-attestation or qualification-only review has an empty execution
    # trace. Keep the archived selection that justified it as a dependency.
    db.execute("""CREATE TABLE IF NOT EXISTS selection_history(
        proposal TEXT PRIMARY KEY, history TEXT)""")
    # A required safety repair is independent of optional maintenance and of
    # the epoch containing the withdrawn evidence. Retain its input and the
    # comparison witness even after the old publisher has been retired.
    db.execute("""CREATE TABLE IF NOT EXISTS original_rechecks(
        proposal TEXT PRIMARY KEY, witness TEXT NOT NULL, data TEXT NOT NULL, completed INTEGER DEFAULT 0)""")
    db.execute("""CREATE INDEX IF NOT EXISTS pending_originals ON original_rechecks(completed)
                  WHERE NOT completed""")
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='fitted_proposals'").fetchone():
        db.execute("""INSERT OR IGNORE INTO original_rechecks(proposal,witness,data)
            SELECT p.id,r.witness,json_set(p.data,'$.rewrite',
                json(coalesce(s.history,json_extract(p.data,'$.rewrite'))))
            FROM revoked_proposals r JOIN fitted_proposals p ON p.id=r.proposal
            LEFT JOIN selection_history s ON s.proposal=p.id""")
    # Removing the last structural rule can select the v4 inventory.
    # Respect earlier revocations in that inventory before activating it.
    session.rules = tuple(session.configuration["rules"])
    session.revoked = set(db.execute("SELECT version,rule FROM rewrite_revocations"))
    if session.revoked:
        session.compare_rewrites = True
    while session.rules:
        version = rewrite.rule_version(session.rules)
        disabled = {name for name, in db.execute(
            "SELECT rule FROM rewrite_revocations WHERE version=?", (version,))}
        enabled = tuple(rule for rule in session.rules if rule not in disabled)
        if enabled == session.rules:
            break
        session.rules = enabled
        session.compare_rewrites = True


def inherit_quarantine(source, target):
    """Copy the block list, reproducible witnesses and targeted repair queue."""
    from .evaluation import unpack
    from .tested import encode

    old, db = source.db, target.db
    if not old.execute("SELECT 1 FROM sqlite_schema WHERE name='rewrite_revocations'").fetchone():
        return
    db.executemany("INSERT INTO rewrite_revocations VALUES(?,?,?)",
                   old.execute("SELECT * FROM rewrite_revocations ORDER BY version,rule"))
    if old.execute("SELECT 1 FROM sqlite_schema WHERE name='original_rechecks'").fetchone():
        db.executemany("INSERT INTO original_rechecks VALUES(?,?,?,?)",
                       old.execute("SELECT * FROM original_rechecks ORDER BY rowid"))
    else:
        db.executemany("INSERT INTO original_rechecks VALUES(?,?,?,0)", old.execute("""
            SELECT r.proposal,r.witness,p.data FROM revoked_proposals r
            JOIN fitted_proposals p ON p.id=r.proposal ORDER BY r.rowid"""))
    for key, in db.execute("SELECT witness FROM rewrite_revocations UNION SELECT witness FROM original_rechecks"):
        row = old.execute("""SELECT l.data,c.proposal,c.entry,c.digest FROM comparison_log l
            JOIN comparison_links c ON c.key=l.key WHERE l.key=?""", (key,)).fetchone()
        if not row:
            raise ValueError("missing revocation witness")
        evidence = unpack(row[0])
        if ((evidence["key"], evidence["proposal"], evidence["entry"]) != (key, row[1], row[2])
                or hashlib.sha256(encode(evidence)).hexdigest() != row[3]):
            raise ValueError("damaged revocation witness")
        db.execute("INSERT INTO comparison_log VALUES(?,?)", (key, row[0]))
        db.execute("INSERT INTO comparison_links VALUES(?,?,?,?)", (key, *row[1:]))
    restore_revocations(target)


def blocked(db, history):
    if not history or not history.get("trace"):
        return False
    return bool(db.execute("""SELECT 1 FROM rewrite_revocations
        WHERE version=? AND rule IN (SELECT value FROM json_each(?)) LIMIT 1""",
        (history["version"], json.dumps(history["trace"]))).fetchone())


def affected_selection(db, proposals):
    """An in-flight selection cannot outlive a revocation."""
    disabled = set(db.execute("SELECT version,rule FROM rewrite_revocations"))
    return any((p["rewrite"]["version"], rule) in disabled
               for p in proposals for rule in p["rewrite"]["trace"]) if disabled else False


def affected_records(db):
    """Enumerate each original once, preserving every recipient and prior verdict."""
    from .publication import linked_proposal

    query = f"""SELECT r.proposal,r.data,r.witness, json_group_array(v.id) FILTER(WHERE v.id IS NOT NULL)
        FROM original_rechecks r LEFT JOIN fitted_proposals p ON p.id=r.proposal
        LEFT JOIN recipient_verdicts v ON v.evaluation=p.evaluation AND {linked_proposal(db)}
        GROUP BY r.proposal ORDER BY r.proposal"""
    for proposal, data, witness, verdicts in db.execute(query):
        saved = json.loads(data)
        yield dict(proposal=proposal, witness=witness, entry=saved["prompt"]["entry"],
                   original=saved["rewrite"]["original"], verdicts=sorted(json.loads(verdicts)))


def revoke_on_difference(session, row):
    """Quarantine observed rule dependencies, leaving unrelated support intact.

    Only a replayed counterexample can disable a rule. An inconclusive window
    still requires original fallback for its own binding.
    """
    from .tested import encode

    # A failed selection may be replaced by the original before any verdict
    # exists. Link by proposal, independently of the eventual recipient set.
    db = session.db
    link = row["proposal"], row["entry"], hashlib.sha256(encode(row)).hexdigest()
    if not db.execute("INSERT OR IGNORE INTO comparison_links VALUES(?,?,?,?)",
                      (row["key"], *link)).rowcount:
        if db.execute("SELECT proposal,entry,digest FROM comparison_links WHERE key=?",
                      (row["key"],)).fetchone() != link:
            raise ValueError("conflicting comparison receipt")
    # A partial window can still contain a reproducible counterexample.
    # Only a definite semantic change warrants revoking other bindings.
    # A resource loss still rejects this selection. A later wrong integer
    # takes precedence even if the first difference was an exhausted call.
    effects = row["evidence"].get("effects", {})
    for kind in ("numeric_disagreement", "invalid_change"):
        if kind in effects:
            witness = effects[kind]["first"]
            observed = full_replay(row, witness)
            left, right = (s["outcome"] for s in observed["first_difference"])
            if {left, right} not in ({"value"}, {"value", "invalid_operation"}):
                raise ValueError("invalid semantic difference")
            break
    else:
        return 0
    version = row["replay"]["version"]
    trace = sorted(set(row["replay"]["trace"]))
    if not trace or not set(trace) <= set(row["rules"]):
        raise ValueError("invalid rejection trace")
    with compact.publication_transaction(db):
        changed = db.executemany("INSERT OR IGNORE INTO rewrite_revocations VALUES(?,?,?)",
                                 ((version, rule, row["key"]) for rule in trace))
        if not changed.rowcount:
            return 0
        db.execute("""INSERT OR IGNORE INTO revoked_proposals
            SELECT p.id,? FROM fitted_proposals p LEFT JOIN selection_history s ON s.proposal=p.id
            WHERE json_extract(coalesce(s.history,json_extract(p.data,'$.rewrite')),'$.version')=?
                AND EXISTS(SELECT 1 FROM json_each(
                            coalesce(s.history,json_extract(p.data,'$.rewrite')),'$.trace') t
                            WHERE t.value IN (SELECT value FROM json_each(?)))""",
                   (row["key"], version, json.dumps(trace)))
        # Another proposal can support exactly the same selected executable
        # independently. In that case retain its independently verified claim.
        from .publication import linked_proposal

        withdrawn = [verdict for verdict, in db.execute(f"""
            SELECT c.verdict FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
            WHERE NOT EXISTS(SELECT 1 FROM fitted_proposals p LEFT JOIN revoked_proposals r
                ON p.id=r.proposal WHERE p.evaluation=v.evaluation AND r.proposal IS NULL
                AND {linked_proposal(db)})""")]
        if withdrawn:
            session.publisher.publish(withdraw=withdrawn)
        restore_revocations(session)
        return len(withdrawn)


def comparison_events(evidence):
    effects = evidence.get("effects", {})
    yield from effects.items()
    if not effects and evidence["disposition"] in FAILURES:
        # Older saves have a single witness and no per-position counts.
        first = evidence["first_difference"] or evidence["first_inconclusive"]
        if first:
            yield None, dict(first=first, count=None)
        else:
            yield "comparison_unavailable", dict(first=None, count=0)


def _export_current(state, since, stream):
    """Subtract the saved comparison keys at the requested lower boundary."""
    from . import _native
    from .evaluation import unpack
    from .rewrite import effect_disposition
    from .state import RecoveryPoints

    points = RecoveryPoints(state)
    current, _ = points.record(require_learner=False)
    head = current["generation"]
    if not 0 <= since <= head:
        raise ValueError(f"--since-generation must be between 0 and {head}")

    from .checkpoint_pages import readable
    from contextlib import ExitStack

    def uri(record):
        path = images.enter_context(readable(points.root / record["work"]))
        return path.resolve().as_uri() + "?mode=ro&immutable=1"

    guests = {}
    with ExitStack() as images, closing(sqlite3.connect(uri(current), uri=True)) as db:
        query = "SELECT key,data FROM comparison_log"
        if since:
            previous, _ = points.record(since, require_learner=False)
            db.execute("ATTACH DATABASE ? AS prior", (uri(previous),))
            query += " WHERE key NOT IN (SELECT key FROM prior.comparison_log)"

        def rows():
            for key, raw in db.execute(query + " ORDER BY key"):
                row = unpack(raw)
                evidence = row["evidence"]
                disposition = evidence["disposition"]
                if disposition not in FAILURES and not evidence.get("effects"):
                    continue
                if row["key"] != key:
                    raise ValueError("changed comparison key")
                saved = row["replay"]
                guest = _native.guest_bytes()
                if hashlib.sha256(guest).hexdigest() != saved["guest_sha256"]:
                    raise ValueError("missing recorded guest")
                guests[saved["guest_sha256"]] = guest
                for kind, item in comparison_events(evidence):
                    first = item["first"]
                    pair = [first["original"], first["replacement"]] if first else None
                    disposition = effect_disposition(kind) if kind and pair else evidence["disposition"]
                    comparison = dict(disposition=disposition, first_difference=pair)
                    if kind == "worker_failure":
                        comparison["stop_reason"] = "worker_failure"
                    elif pair:
                        comparison["stop_reason"] = {"rejected": "difference", "improvement": "complete",
                                                     "inconclusive": "dual_exhaustion"}[disposition]
                    rewrite = dict(saved, rules=row["rules"], disposition=disposition,
                                   comparison=comparison, inputs=evidence)
                    case, replayable = case_identity(rewrite)
                    event = dict(case_id=case, entry=row["entry"], audit_id=key, proposal=row["proposal"],
                                 observed_through=head, channel=row.get("channel"), scope=row.get("scope"),
                                 status=row["status"], effect=kind, positions=item["count"], job=row.get("job"))
                    yield event, rewrite, replayable

        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            report = write_cases(archive, rows(), guests)
            report.update(since_generation=since, through_generation=head, publication=current["work"])
            archive.writestr("manifest.json", encoded(report))
            archive.writestr("generations.jsonl", encoded(dict(generation=head, work=current["work"])))
            return report
