"""Full-source verification, current coverage and optional observations."""

import json
import re
from contextlib import contextmanager

from .discovery_windows import CURRENT_BANDS


# A cooperative target between calls. The process watchdog is independent.
TURN_NS = 500_000_000


def probe_ordinals(policy, confirmed, count):
    """Study-only schedules. Ordinals start at zero. Unknown ends are skipped."""
    if policy not in {"ordered", "reuse", "thousand", "last", "both", "geometric"}:
        raise ValueError("unknown verification study policy")
    if policy == "ordered" or confirmed < 100 or count is None:
        return ()
    targets = []
    if policy in {"thousand", "both", "reuse"}:
        targets.append(999)
    if policy == "geometric":
        ordinal = 999
        while ordinal < count:
            targets.append(ordinal)
            ordinal = 10 * ordinal + 9
    if policy in {"last", "both", "reuse"}:
        targets.append(count - 1)
    return tuple(i for i in dict.fromkeys(targets) if confirmed < i < count)


def turn_limit(positions, elapsed, previous, maximum, target_ns):
    """Adapt by observed service. Bound growth and preserve forward progress."""
    if not positions or not target_ns:
        return maximum
    estimate = positions * target_ns // max(1, elapsed)
    return min(maximum, previous * 2, max(1, estimate))


_canonical = json.JSONEncoder(sort_keys=True, separators=(",", ":"))


def encode(value):
    return _canonical.encode(value)


DECIMAL = re.compile(r"(?:0|-?[1-9][0-9]*)")


def integer_key(value):
    # Decimal comparison also supports indices beyond Python's int conversion limit.
    if not isinstance(value, str) or not DECIMAL.fullmatch(value):
        raise ValueError("invalid qualification integer")
    if value.startswith("-"):
        return -len(value), value[1:]
    return len(value), value


def increasing_indices(indices):
    previous = None
    for index in indices:
        current = integer_key(index)
        if previous is not None:
            size, digits = current
            if size < previous[0] or (size == previous[0] and
                    (digits >= previous[1] if size < 0 else digits <= previous[1])):
                return False
        previous = current
    return True


class OriginalVerifier:
    """Bind verifier-only reads to the inventory used for a visible snapshot."""

    def __init__(self, catalog, snapshot, store):
        from pathlib import Path
        from . import _native, matching

        self.root = Path(catalog)
        self.inputs = matching._inputs(self.root)
        self.reader = _native.CatalogReader(str(self.root))
        self.snapshot = snapshot["snapshot"]
        self.store = store
        receipt = self.root / "result.json"
        if (self.snapshot != matching._manifest_digest(snapshot)
                or self.reader.revision != snapshot["revision"]
                or matching._digest(self.root / "inventory.sqlite") != snapshot["inventory"]
                or (matching._digest(receipt) if receipt.exists() else None) != snapshot["objects"]):
            raise ValueError("wrong original source snapshot")
        self.validate()

    def validate(self):
        from . import matching

        if matching._inputs(self.root) != self.inputs:
            raise ValueError("changed verifier snapshot")

    def stale(self, stamps):
        """Revalidate only this handoff's settled sources at publication."""
        self.validate()
        return self.reader.stale_entries(stamps) if stamps else set()

    def start(self, group, *, checkpoint=None, escalating=False, exclusive=False, allowance=0, probes=(),
              committed=None, direct=False, priority=None, replay=None):
        """Ordered by default. Explicit probes consume the same slice allowance."""
        from . import _native, evidence, matching, tested

        self.validate()
        if group.snapshot != self.snapshot or group.recipients is None:
            raise ValueError("missing or incompatible visible evaluation")
        if type(allowance) is not int or not 0 <= allowance <= 3:
            raise ValueError("invalid verifier allowance")
        lineage = group.proposals[0]["rewrite"]
        mode = json.loads(group.policy)[1]
        if mode == _native.PREFIX_FUEL_V2:
            direct = True
        if direct and (not escalating or mode not in (_native.PREFIX_FUEL, _native.PREFIX_FUEL_V2)):
            raise ValueError("incompatible direct grant policy")
        policy = [group.policy, mode if escalating else "ordinary/v1", allowance]
        if direct:
            policy.append("sparse-grants/v1")
        evaluation = evidence.identity_digest(group.identity)

        def validate(entry, check):
            prompt = group.index.prompt(entry)
            evidence.verdict_receipt(evaluation, [lineage["version"], lineage["rules"]], entry,
                                     prompt, check, policy=group.policy, revision=self.reader.revision,
                                     fuel=group.binding["executable"]["rules"]["fuel"])
            # Reopen the authenticated directory rather than trusting a
            # detached count, a plausible digest or the cache's own checksum.
            source, _, _ = json.loads(self.reader.source_prefix(
                entry, prompt, "", 0, group.work.identity, "[]"))
            if source != check["coverage"]:
                raise ValueError("substituted ordered source coverage")

        probes = tuple(probes)
        resolved = tested.RecipientResults(
            self.store, self.reader, self.reader.revision, group.recipients,
            split=matching.SPLIT, rules=[lineage["version"], *lineage["rules"]],
            policy=policy, binding=group.work.identity, lookup=checkpoint is None and not probes and replay is None,
            validate=validate, committed=committed,
        )
        pending = group.work.check(str(self.root), self.reader.revision, resolved.missing,
                                   checkpoint=checkpoint, escalating=escalating,
                                   release_completed=exclusive, allowance=allowance,
                                   grant_policy=mode if direct else None, priority=priority,
                                   replay=encode(replay) if replay is not None else None)
        for entry, ordinal in probes:
            if entry not in resolved.missing:
                raise ValueError("probe outside current recipients")
            if resolved._stamps[entry]:
                pending.probe(entry, ordinal)
        self.validate()
        return RecipientCheck(self, resolved, pending, group, allowance, checkpoint)


def attest(group, entry, check):
    """Seal an authenticated native delta or a reassessed complete source."""
    from . import evidence

    check["coverage_seal"] = evidence.coverage_seal(
        evidence.identity_digest(group.identity), group.policy, entry, group.index.prompt(entry), check,
        group.binding["executable"]["rules"]["fuel"])


class RecipientCheck:
    """Yield each reused or freshly settled recipient once per dispatch."""

    def __init__(self, verifier, resolved, pending, group, allowance, checkpoint):
        self.previous = checkpoint
        self.group = group
        self.allowance = allowance
        self.verifier = verifier
        self.resolved = resolved
        self.pending = pending
        self.reused = resolved.reused
        self._staged = None

    def advance(self, positions, *, target_ns=None):
        self.verifier.validate()
        # The native cursor has advanced. Keep this delta until the entire
        # write succeeds so retry never loses or re-executes its last pair.
        if self._staged is None:
            self._staged = self.pending.advance(positions, target_ns=target_ns)
        result = json.loads(self._staged)
        self.verifier.validate()
        stamps = {e: self.resolved._stamps[e] for e, check in self.reused.items()
                  if self.resolved.authenticate(e, check)}
        for entry, check in result["checks"].items():
            if entry in result["receipts"]:
                check["coverage"] = result["receipts"][entry]
                check["retries"] = result["retries"].get(entry, [])
            if entry in result["grants"]:
                check["grants"] = result["grants"][entry]
            if entry in result["inherited"]:
                check["inherited"] = result["inherited"][entry]
            if entry in result["sparse"]:
                check["sparse"] = result["sparse"][entry]
            if self.allowance:
                check["allowance"] = self.allowance
            if check["first_unresolved"] is None:
                if not self.resolved._stamps[entry]:
                    self.resolved.changed[entry] = "source_unavailable"
                    continue
                if not self.resolved._settled(check):
                    raise ValueError("incomplete recipient coverage")
                attest(self.group, entry, check)
                stamps[entry] = self.resolved._stamps[entry]
        self.resolved.record(result["checks"])
        # A source can move between opening, cache lookup, native work and
        # writing the cache. Never throw away the other recipients' proof.
        result["checks"].update(self.reused)
        for entry in stamps:
            self.resolved.current(entry)
        for entry, reason in self.resolved.changed.items():
            stamps.pop(entry, None)
            prefix = 0
            if self.previous:
                cursor, prefix = self.pending.suspend_from(self.previous, entry)
                result["suspended"][entry] = cursor
            result["checks"][entry] = dict(stop_reason=reason, first_unresolved=prefix, matched=prefix,
                                           first_failure=None, eligible=False, weight=0., source_end=False)
        result["stamps"] = stamps
        result["reused"] = [e for e in self.reused if e in stamps]
        self.resolved.changed.clear()
        self.previous = self.pending.checkpoint() if result["pending"] else None
        self.reused = {}
        self._staged = None
        return result


def current_band(matched):
    """Report an original-source count. Eligibility is decided separately."""
    from . import _native

    return _native.current_band(matched)


_CURRENT_LENGTHS = """SELECT c.entry, max(json_extract(v.result,'$.matched')) AS n
    FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict"""


def current_lengths(db, entries):
    """Read both maxima independently across all live supports on this writer.

    Populate on first use. An admission can raise either maximum, even if
    another binding wins. Discard an entry on withdrawal and rebuild it just
    once after all changes in the publication, including any replacement.
    """
    if not entries:
        return
    if db.execute("""SELECT count(*) FROM sqlite_temp_schema WHERE name IN
            ('qualification_lengths','qualification_add','qualification_withdraw')""").fetchone() != (3,):
        db.executescript("""
            CREATE TEMP TABLE IF NOT EXISTS qualification_lengths(
                entry TEXT PRIMARY KEY, matched INTEGER, held INTEGER, version INTEGER
            ) WITHOUT ROWID;
            CREATE TEMP TRIGGER IF NOT EXISTS qualification_add AFTER INSERT ON main.recipient_verdicts
            BEGIN
                UPDATE qualification_lengths SET
                    matched=max(matched,json_extract(new.result,'$.matched')),
                    held=max(held,json_extract(new.result,'$.held_out'))
                WHERE entry=new.entry AND json_extract(new.result,'$.eligible')
                    AND (matched<json_extract(new.result,'$.matched') OR held<json_extract(new.result,'$.held_out'));
            END;
            CREATE TEMP TRIGGER IF NOT EXISTS qualification_withdraw AFTER INSERT ON main.membership_events
            WHEN new.kind='withdrawal' BEGIN
                DELETE FROM qualification_lengths WHERE entry=(
                    SELECT entry FROM recipient_verdicts WHERE id=new.verdict);
            END;
        """)
    # SQLite backup can replace main without dropping TEMP objects. Its
    # schema cookie changes even when the incoming generation is identical.
    # Use the winner index only to skip empty entries. A cold entry must
    # count every surviving alternative, including those that never won.
    missing = []
    for entry, matched, held in db.execute("""
            SELECT k.value,q.matched,q.held FROM json_each(?) k
            LEFT JOIN qualification_lengths q ON q.entry=k.value
                AND q.version=(SELECT schema_version FROM pragma_schema_version)
            WHERE q.entry IS NOT NULL OR EXISTS(
                SELECT 1 FROM current_examples c WHERE c.entry=k.value)""", (json.dumps(entries),)):
        if matched is None:
            missing.append(entry)
        else:
            yield entry, matched, held
    if missing:
        yield from db.execute("""
            INSERT OR REPLACE INTO qualification_lengths
            SELECT c.entry,max(json_extract(v.result,'$.matched')),max(json_extract(v.result,'$.held_out')),
                   (SELECT schema_version FROM pragma_schema_version)
            FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
            WHERE c.entry IN (SELECT value FROM json_each(?)) GROUP BY c.entry
            RETURNING entry,matched,held""", (json.dumps(missing),))


@contextmanager
def track_bands(db, entries):
    """Compare only entries touched by one atomic publication.

    A withdrawn alternative can leave eligibility unchanged. Derive losses
    and reclassifications from entry transitions, never from net totals.
    """
    keys = sorted(set(entries))
    before = {e: n for e, n, _ in current_lengths(db, keys)}
    yield
    if before:
        after = {e: n for e, n, _ in current_lengths(db, list(before))}
        losses = len(before.keys() - after.keys())
        moves = sum(current_band(before[k]) != current_band(after[k])
                    for k in before.keys() & after.keys() if before[k] != after[k])
        db.executemany("""INSERT INTO qualification_changes VALUES(?,?)
            ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""",
            ((key, n) for key, n in (("losses", losses), ("reclassifications", moves)) if n))


def current_progress(db, stats, *, live=None, events=None):
    """Build one reporting projection without returning recipient data to search."""
    from .compact import publication_transaction
    from .evidence import ORIGINAL_POLICY

    # A surrounding write transaction could still roll back its rowids.
    monitor = None if db.in_transaction else live
    with publication_transaction(db):
        snapshot, epoch, generation = db.execute("SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
        if live is not None and live.view.generation == generation:
            bands = live.bands.copy()
            examples = live.verified_structures
        else:
            bands = dict.fromkeys(CURRENT_BANDS, 0)
            lengths = _CURRENT_LENGTHS + " GROUP BY c.entry"
            for matched, count in db.execute(f"SELECT n,count(*) FROM ({lengths}) GROUP BY n"):
                band = current_band(matched)
                if band is None:
                    raise ValueError("below-minimum current membership")
                bands[band] += count
            examples = db.execute("SELECT count(*) FROM current_examples").fetchone()[0]
        work = dict.fromkeys(("first_historical", "first_current", "restoration", "withdrawal", "improvement",
                              "alternative", "repeat", "losses", "reclassifications"), 0)
        work.update(stats)
        work.update(events if events is not None else
                    db.execute("SELECT kind,count(*) FROM membership_events GROUP BY kind"))
        # Repeats are compact associations, not individual membership rows.
        work["repeat"], = db.execute("SELECT repeats FROM discovery_totals").fetchone()
        work.update(db.execute("SELECT key,n FROM qualification_changes"))
        return dict(qualification_policy=ORIGINAL_POLICY, catalog_snapshot=snapshot, policy_epoch=epoch,
                    possible_extensions=_extension_total(db, monitor),
                    membership_generation=generation, qualified_entries_by_band=bands, verification=work,
                    sequences_solved=sum(bands.values()), verified_structures=examples)


def authenticated_prefix(reader, entry, prompt, previous, binding_id, old_reader=None):
    """Reconcile two source streams without scheduling any guest calls."""
    coverage = previous.get("coverage") or {}
    revision = previous.get("revision", coverage.get("revision"))
    if old_reader is not None and revision != old_reader.revision:
        raise ValueError("wrong historical catalog revision")
    attempts = previous.get("retries", [])
    if previous.get("grants"):
        attempts = dict(retries=attempts, grants=previous["grants"], inherited=previous.get("inherited"))
    source, count, checkpoint = json.loads(reader.source_prefix(
        entry, prompt, previous["source_id"], previous["matched"],
        binding_id, json.dumps(attempts), previous.get("checked_indices"), old_reader))
    if source["revision"] != reader.revision or source["entry"] != entry:
        raise ValueError("inconsistent published source identity")
    return source, count, checkpoint


# Observations happen after the verifier delta is cached. Neither an absent
# observation nor an unsuccessful guest call can change a source verdict.
def validation_only(check):
    if "extension_observation" not in check:
        return check
    result = check.copy()
    del result["extension_observation"]
    return result


def _successor(entry, check):
    source = check.get("coverage") or {}
    index = source.get("next_unpublished")
    if (index is None or check["stop_reason"] != "source_end" or not check["source_end"]
            or not source["verified_end"] or entry != source["entry"]
            or check["source_id"] != source["source_id"]
            or check["matched"] != source["count"] or check["executed"] != check["matched"]
            or check["first_unresolved"] is not None or check["first_failure"] is not None):
        return None
    integer_key(index)
    return index


def _observation(evaluation, entry, check, prediction):
    from .evidence import receipt_key

    if (not isinstance(prediction, dict) or prediction.keys() != {"index", "value"}
            or prediction["index"] != _successor(entry, check)):
        raise ValueError("invalid extension index or source")
    integer_key(prediction["index"])
    integer_key(prediction["value"])
    seal = receipt_key("possible-extension/v1", evaluation.encode(), entry.encode(),
                       encode(validation_only(check)).encode(), encode(prediction).encode())
    return dict(prediction=prediction, seal=seal)


def restore_extension(group, entry, check, prior):
    """Reuse a prediction only after a complete binding and source reattestation."""
    from . import _native

    if prior and prior["index"] == _successor(entry, check):
        check["extension_observation"] = _observation(_native.identity_digest(group.identity), entry, check, prior)


def observe_extensions(store, group, checks):
    """Use compatible base calls without adding a verifier ordinal or visible input."""
    from collections import defaultdict
    from itertools import batched
    import sqlite3
    from . import _native

    counts = dict(extension_calls=0, extension_reused=0, extension_failures=0)
    recipients = defaultdict(list)
    for entry, check in checks.items():
        index = _successor(entry, check)
        if index is not None:
            recipients[index].append(entry)
    if not recipients:
        return counts
    identity = bytes(group.identity).hex()
    evaluation = _native.identity_digest(group.identity)
    def attach(index, prediction):
        for entry in recipients[index]:
            check = checks[entry]
            check["extension_observation"] = _observation(evaluation, entry, check, prediction)

    for chunk in batched(recipients, 128):
        pending = []
        for index in chunk:
            try:
                value = store.get("successor/v1", [identity, index])
            except sqlite3.Error:
                value = None
            if isinstance(value, str) and DECIMAL.fullmatch(value):
                attach(index, dict(index=index, value=value))
                counts["extension_reused"] += len(recipients[index])
            else:
                pending.append(index)
        if not pending:
            continue
        try:
            answers = json.loads(group.work.predict(pending))
        except (RuntimeError, ValueError, OSError):
            counts["extension_failures"] += len(pending)
            continue
        if [answer["index"] for answer, _ in answers] != pending:
            counts["extension_failures"] += len(pending)
            continue
        for answer, called in answers:
            index, value = answer["index"], answer.get("value")
            counts["extension_calls"] += int(called)
            counts["extension_reused"] += len(recipients[index]) - int(called)
            if answer["outcome"] != "value" or not isinstance(value, str) or not DECIMAL.fullmatch(value):
                counts["extension_failures"] += 1
                continue
            attach(index, dict(index=index, value=value))
            try:
                store.put("successor/v1", [identity, index], value)
            except sqlite3.Error:
                pass  # The optional cache owns no qualification evidence.
    return counts


def extension_projection(evaluation, entry, check, observed):
    if observed is None:
        return None
    if (not isinstance(observed, dict)
            or observed != _observation(evaluation, entry, check, observed.get("prediction"))):
        raise ValueError("damaged extension observation")
    return observed["prediction"]


def has_extensions(db):
    return db.execute("""SELECT 1 FROM sqlite_schema WHERE type='table'
        AND name='extension_observations'""").fetchone() is not None


ACTIVE_VERDICTS = """
    NOT EXISTS (SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
    AND NOT EXISTS (SELECT 1 FROM verdict_conflicts c WHERE c.verdict=v.id)"""


def _extension_total(db, live):
    """Track distinct IDs independently of training, including unqualified short ends."""
    if not has_extensions(db):
        return 0
    active = f"""FROM extension_observations x JOIN recipient_verdicts v ON x.verdict=v.id
        WHERE {ACTIVE_VERDICTS}"""
    if live is None:
        return db.execute("SELECT count(DISTINCT v.entry) " + active).fetchone()[0]
    # The three logs only append. Membership generation alone cannot signal
    # an observation on an existing proof or a conflict on a short source.
    end = db.execute("""SELECT
        coalesce((SELECT max(rowid) FROM extension_observations),0),
        coalesce((SELECT max(rowid) FROM membership_events),0),
        coalesce((SELECT max(rowid) FROM verdict_conflicts),0)""").fetchone()
    previous, entries = getattr(live, "_extension_totals", (None, None))
    if previous is None or any(a > b for a, b in zip(previous, end)):
        entries = {entry for entry, in db.execute("SELECT DISTINCT v.entry " + active)}
    elif previous != end:
        changes = db.execute(f"""WITH affected AS (
            SELECT DISTINCT entry FROM recipient_verdicts WHERE id IN (
                SELECT verdict FROM extension_observations WHERE rowid>?
                UNION ALL SELECT verdict FROM membership_events WHERE rowid>? AND kind='withdrawal'
                UNION ALL SELECT verdict FROM verdict_conflicts WHERE rowid>?
            ))
            SELECT a.entry, EXISTS(SELECT 1 {active} AND v.entry=a.entry) FROM affected a""", previous)
        for entry, present in changes:
            (entries.add if present else entries.discard)(entry)
    live._extension_totals = end, entries
    return len(entries)


def publish_extension(db, verdict, check):
    """Publish inside the same transaction, independently of membership and usage."""
    observed = check.get("extension_observation")
    if observed is None:
        return
    row = db.execute(f"""SELECT v.evaluation,v.entry,v.result FROM {db.publication_tables()[2]} v
        WHERE v.id=? AND {ACTIVE_VERDICTS}""", (verdict,)).fetchone()
    if row is None:
        return
    evaluation, entry, raw = row
    # Validate the submitted observation against its own sealed check,
    # then bind the prediction to the immutable original verdict. A later
    # compatible report may include additional probes or a higher ceiling.
    prediction = extension_projection(evaluation, entry, validation_only(check), observed)
    observed = _observation(evaluation, entry, json.loads(raw), prediction)
    db.execute("""CREATE TABLE IF NOT EXISTS extension_observations(
        verdict TEXT PRIMARY KEY REFERENCES recipient_verdicts, observation TEXT NOT NULL)""")
    data = encode(observed)
    added = db.execute("INSERT OR IGNORE INTO extension_observations VALUES(?,?)", (verdict, data))
    if not added.rowcount and db.execute(
            "SELECT observation FROM extension_observations WHERE verdict=?", (verdict,)).fetchone() != (data,):
        raise ValueError("conflicting extension observation")


def read_extension(db, verdict):
    if has_extensions(db):
        row = db.execute(f"""SELECT v.evaluation,v.entry,v.result,x.observation FROM {db.publication_tables()[2]} v
            JOIN extension_observations x ON x.verdict=v.id WHERE v.id=? AND {ACTIVE_VERDICTS}""",
            (verdict,)).fetchone()
        if row is not None:
            return extension_projection(row[0], row[1], json.loads(row[2]), json.loads(row[3]))
    return None
