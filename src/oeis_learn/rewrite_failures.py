"""Export published simplifier failures and replay their first differences on CPU."""

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

from . import compact, qualification
from .rewrite_metrics import FAILURES, IMPACTS, failure_reason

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


def frozen_program(side):
    from . import _native

    rebuilt = json.loads(_native.frozen_package(side["structure"], side["assignment"]))
    # The archive may use historical fuel and memory limits. Never substitute today's defaults.
    rebuilt["rules"] = side["executable"]["rules"]
    if rebuilt != side["executable"]:
        raise ValueError("frozen program differs from the recorded source and binding")
    return qualification.encode(rebuilt)


def replay_failures(path):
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
           if kind in IMPACTS["semantic"]):
        expected = "rejected"
    if observed["disposition"] != expected or observed["first_difference"] != [left, right]:
        raise ValueError("could not reproduce archived comparison")
    return observed


def _missing_repairs(db, reader):
    """Seek missing IDs first. An existing repair must never reopen its offer."""
    from .retained import selection_history

    offers = db.publication_tables()[1]
    cursor = 0
    while rows := db.execute("""SELECT r.rowid,r.proposal,r.witness FROM revoked_proposals r
            WHERE r.rowid>? AND NOT EXISTS(
                SELECT 1 FROM original_rechecks q WHERE q.proposal=r.proposal)
            ORDER BY r.rowid LIMIT 64""", (cursor,)).fetchall():
        for cursor, proposal, witness in rows:
            result = db.execute(f"""SELECT json_set(p.data,'$.rewrite',
                json(coalesce((SELECT history FROM selection_history WHERE proposal=p.id),
                              json_extract(p.data,'$.rewrite'))))
                FROM {offers} p WHERE p.id=+?""", (proposal,)).fetchone()
            if not result:
                raise ValueError("missing revoked proposal")
            data, = result
            if reader is not None:
                # Carry the original, not a pointer into a previous epoch.
                attempt = json.loads(data)
                if "evidence_ordinal" in attempt["rewrite"]:
                    attempt["rewrite"] = selection_history(json.dumps(attempt["rewrite"]), proposal, reader)
                    data = json.dumps(attempt)
            db.execute("INSERT INTO original_rechecks VALUES(?,?,?,0)", (proposal, witness, data))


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
        reader = getattr(getattr(session, "points", None), "evidence", None)
        with compact.publication_transaction(db):
            _missing_repairs(db, reader)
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
    repairs = bool(old.execute("SELECT 1 FROM sqlite_schema WHERE name='original_rechecks'").fetchone())
    source_table = "original_rechecks" if repairs else "revoked_proposals"
    cursor = 0
    # The work-image cursor is materialized at execute(). Keep full repair
    # inputs out of the page and copy one potentially large original at a time.
    while rows := old.execute(f"""SELECT rowid,proposal,witness FROM {source_table}
            WHERE rowid>? ORDER BY rowid LIMIT 64""", (cursor,)).fetchall():
        for cursor, proposal, witness in rows:
            if repairs:
                item = old.execute("SELECT data,completed FROM original_rechecks WHERE rowid=?",
                                   (cursor,)).fetchone()
            else:
                item = old.execute(f"SELECT data,0 FROM {old.publication_tables()[1]} WHERE id=+?",
                                   (proposal,)).fetchone()
            if item is None:
                raise ValueError("missing original repair")
            db.execute("INSERT INTO original_rechecks VALUES(?,?,?,?)", (proposal, witness, *item))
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


def _affected(db, version, trace, witness):
    # The normalized reader stores one trace per profile. Classify these
    # small projections once, before referencing any offers or their WASM.
    depends = """json_extract({history},'$.version')=?2
        AND EXISTS(SELECT 1 FROM json_each({history},'$.trace') t
                   WHERE t.value IN (SELECT value FROM json_each(?3)))"""
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='proposal_profiles'").fetchone():
        imported = depends.format(history="coalesce(selection,json_extract(data,'$.rewrite'))")
        live = depends.format(history="coalesce(s.history,json_extract(a.data,'$.rewrite'))")
        select = f"""SELECT k.id,?1 FROM proposal_keys k
            WHERE k.owner IS NOT NULL AND k.profile IN (SELECT id FROM proposal_profiles WHERE {imported})
            UNION ALL SELECT k.id,?1 FROM proposal_keys k
            JOIN proposal_profiles a ON a.id=k.profile LEFT JOIN review_selections s ON s.proposal=k.id
            WHERE k.owner IS NULL AND {live}"""
    else:
        dependent = depends.format(history="coalesce(s.history,json_extract(p.data,'$.rewrite'))")
        select = f"""SELECT p.id,?1 FROM fitted_proposals p
            LEFT JOIN selection_history s ON s.proposal=p.id WHERE {dependent}"""
    return db.execute("INSERT OR IGNORE INTO revoked_proposals " + select, (witness, version, json.dumps(trace)))


def _withdraw_affected(session, previous):
    """Keep one generation and the same ordered withdrawals across all pages."""
    from . import _native, publication

    db = session.db
    db.executescript("""
        CREATE TEMP TABLE pending_withdrawals(verdict TEXT PRIMARY KEY,entry TEXT) WITHOUT ROWID;
        CREATE TEMP TABLE prior_bands(entry TEXT PRIMARY KEY,matched INTEGER) WITHOUT ROWID;
    """)
    # An independent live fit supports every recipient of its evaluation.
    # Check it once per affected evaluation. Historical links are narrower.
    db.execute(f"""INSERT INTO pending_withdrawals
        WITH affected AS MATERIALIZED (
            SELECT DISTINCT p.evaluation FROM revoked_proposals r
            CROSS JOIN fitted_proposals p ON p.id=r.proposal WHERE r.rowid>?),
        unsupported AS MATERIALIZED (
            SELECT f.evaluation FROM affected f WHERE NOT EXISTS(
                SELECT 1 FROM {publication.live_origins(db)} l WHERE l.evaluation=f.evaluation
                  AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=l.id)))
        SELECT v.id,v.entry FROM unsupported u
            CROSS JOIN recipient_verdicts v ON v.evaluation=u.evaluation
        WHERE json_extract(v.result,'$.eligible')
            AND NOT EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
            AND NOT EXISTS(SELECT 1 FROM fitted_proposals p WHERE p.evaluation=v.evaluation
                AND NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)
                AND {db.proposal_link()})""", (previous,))
    db.execute("INSERT OR IGNORE INTO prior_bands(entry) SELECT entry FROM pending_withdrawals")

    def entry_pages():
        after = ""
        while rows := db.execute("""SELECT entry,matched FROM prior_bands WHERE entry>?
                ORDER BY entry LIMIT 64""", (after,)).fetchall():
            yield rows
            after = rows[-1][0]

    for rows in entry_pages():
        before = qualification.current_lengths(db, [entry for entry, _ in rows])
        db.executemany("UPDATE prior_bands SET matched=? WHERE entry=?", ((n, e) for e, n, _ in before))
    generation = session.publisher.generation + 1
    count, cursor = 0, ""
    while rows := db.execute("""SELECT verdict FROM pending_withdrawals WHERE verdict>?
            ORDER BY verdict LIMIT 64""", (cursor,)).fetchall():
        for cursor, in rows:
            if not _native.withdraw_verdict(db, cursor, generation):
                raise ValueError("changed pending withdrawal")
            count += 1
    if count:
        db.execute("UPDATE discovery_epoch SET generation=?", (generation,))
        losses = moves = 0
        for rows in entry_pages():
            after = {e: n for e, n, _ in qualification.current_lengths(db, [entry for entry, _ in rows])}
            for entry, matched in rows:
                if matched is None:
                    raise ValueError("missing prior qualification")
                if entry not in after:
                    losses += 1
                elif qualification.current_band(matched) != qualification.current_band(after[entry]):
                    moves += 1
        db.executemany("""INSERT INTO qualification_changes VALUES(?,?)
            ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""",
            ((key, n) for key, n in (("losses", losses), ("reclassifications", moves)) if n))
    db.executescript("DROP TABLE temp.prior_bands; DROP TABLE temp.pending_withdrawals;")
    return count


def revoke_on_difference(session, row):
    """Quarantine observed rule dependencies, leaving unrelated support intact.

    Only a replayed counterexample can disable a rule. An inconclusive window
    still requires original fallback for its own binding.
    """
    with compact.publication_transaction(session.db):
        return _revoke(session, row)


def _revoke(session, row):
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
    for kind in IMPACTS["semantic"]:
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
    from . import rewrite
    if version == rewrite.TRIAL_VERSION:
        # Do not let a malformed trial witness disable an unrelated version
        # or attribute its finding to a different binding.
        from . import _native, evidence
        replay = row["replay"]
        original = replay["original"]
        frozen = evidence.frozen_binding(original, _native.guest_bytes())
        if (rewrite.rule_version(row["rules"]) != version or replay.get("preconditions") != dict(
                assignment=original["assignment"], rules=original["executable"]["rules"],
                original=_native.identity_digest(frozen))):
            raise ValueError("incompatible rejection preconditions")
    with compact.publication_transaction(db):
        changed = db.executemany("INSERT OR IGNORE INTO rewrite_revocations VALUES(?,?,?)",
                                 ((version, rule, row["key"]) for rule in trace))
        if not changed.rowcount:
            return 0
        previous, = db.execute("SELECT coalesce(max(rowid),0) FROM revoked_proposals").fetchone()
        added = _affected(db, version, trace, row["key"])
        withdrawn = _withdraw_affected(session, previous) if added.rowcount else 0
        restore_revocations(session)
        return withdrawn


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


def export_failures(state, since, stream):
    """Subtract the saved comparison keys at the requested lower boundary."""
    from .checkpoint_pages import pin
    from .state import RecoveryPoints

    points = RecoveryPoints(state)
    with pin(points.root):
        return _export_pinned(points, since, stream)


def _export_pinned(points, since, stream):
    from . import _native
    from .evaluation import unpack
    from .rewrite import effect_disposition
    current, _ = points.record(require_learner=False)
    head = current["generation"]
    if not 0 <= since <= head:
        raise ValueError(f"--since-generation must be between 0 and {head}")

    from .checkpoint_pages import readable

    def uri(record):
        path = images.enter_context(readable(points.work_path(record), header=record.get("ranges")))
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
