"""Durable evidence for tiered audits, including unsuccessful frozen programs."""

import hashlib
import json
import re
from collections import namedtuple
from contextlib import contextmanager
from decimal import Decimal
from functools import lru_cache

from .archive_reader import ARCHIVE_FORMAT
from .discovery_windows import CURRENT_BANDS

BANDS = ("20-99", "100-999", "1000-10001")
POLICY = "oeis-indexed-prefix/v2"
AuditRow = namedtuple("AuditRow", "id generation entry structure rule wasm payload representative")


def band_for(count):
    if count < 20:
        return None
    if count < 100:
        return BANDS[0]
    return BANDS[1] if count < 1000 else BANDS[2]


_canonical = json.JSONEncoder(sort_keys=True, separators=(",", ":"))


def encode(value):
    return _canonical.encode(value)


def identifier(entry, structure, rule, wasm, payload):
    return identifier_from_digest(entry, structure, rule, hashlib.sha256(wasm).hexdigest(), payload)


def identifier_from_digest(entry, structure, rule, wasm_digest, payload):
    fields = [entry, structure, rule, wasm_digest, payload]
    return hashlib.sha256(encode(fields).encode()).hexdigest()


def membership_digest(previous, generation, identities):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for identity, representative in identities:
        digest.update(f"{identity}/{int(representative)}\n".encode())
    return digest.hexdigest()


def extend_order(previous, events):
    """Incremental commitment to admission order, independent of SQLite rowid gaps."""
    result = previous
    for generation, identity, representative in events:
        result = hashlib.sha256(f"{result}/{generation}/{identity}/{representative}".encode()).hexdigest()
    return result


def admission_order(db, generation, bundle=None):
    actual = extend_order("", db.execute("""SELECT generation,id,representative FROM clean_events
        WHERE generation<=? ORDER BY generation,rowid""", (generation,)))
    if bundle is not None and bundle.get("admission_order") != actual:
        raise ValueError("changed qualification admission order")
    return actual


def check_manifests(db, generation):
    previous = ""
    for number, recorded in db.execute(
        "SELECT generation,digest FROM qualification_manifests WHERE generation<=? ORDER BY generation",
        (generation,),
    ):
        keys = db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id",
                          (number,))
        previous = membership_digest(previous, number, keys)
        if previous != recorded:
            raise ValueError(f"qualification membership digest mismatch at generation {number}")
    if db.execute("""SELECT 1 FROM clean_events a LEFT JOIN qualification_manifests m USING(generation)
                     WHERE a.generation<=? AND m.generation IS NULL LIMIT 1""", (generation,)).fetchone():
        raise ValueError("missing qualification generation receipt")
    return previous


DECIMAL = re.compile(r"(?:0|-?[1-9][0-9]*)")
EXECUTION_STOPS = {"mismatch", "invalid_operation", "fuel_exhausted", "memory_exhausted", "worker_failure"}
SOURCE_STOPS = {"source_end", "cap", "source_conflict", "source_unavailable", "source_limited"}
FULL_MATCH_STOPS = ("source_end", "source_limited", "cap")
TERM_CAP = 10_001


def unresolved(q):
    return q["stop_reason"] in {
        "source_unavailable", "source_conflict", "worker_interrupted", "worker_failure",
    }


def moving_source(q):
    """A diagnostic observation on changing bytes cannot settle even a rejection."""
    if unresolved(q):
        return q
    # Preserve the full failed execution separately. A source stop has no failed index.
    return dict(q, stop_reason="source_conflict", eligible=False, source_end=False,
                executed=q["matched"], checked_indices=q["checked_indices"][:q["matched"]],
                first_failure=None, observation=q, detail="catalog changed during evaluation")


def check_selected(reader, prompt, executable, guest, guest_id, policy, report, cache, source):
    """Check only the selected package on published pairs, starting at position zero."""
    entry, revision = prompt["entry"], prompt["revision"]
    key = next_index = None
    if cache and source:
        try:
            source_id, indices, end, limited, next_index = json.loads(
                reader.qualification_window(entry, revision))
            key = [policy, prompt, source, guest_id, executable, TERM_CAP, source_id, indices, end, limited]
        except (ValueError, OSError):
            # Do not turn an unavailable window into a negative qualification.
            pass

    def compatible(q):
        try:
            validate(q, entry, revision, prompt["terms"])
            return (q["policy"] == policy and not unresolved(q)
                    and q["source_id"] == source_id and "possible_extension" not in q
                    and q["checked_indices"] == indices[:q["executed"]]
                    and (not full_match(q) or (q["executed"] == len(indices)
                         and q["source_end"] == end and (q["stop_reason"] == "source_limited") == limited)))
        except (ValueError, IndexError, KeyError, TypeError):
            return False

    result = cache.get("qualification", key) if key else None
    if result is not None and not compatible(result):
        cache.reject("qualification", key, result)
        result = None
    # Own the final freshness check here. A hit has no intervening work
    # before return, but a fresh result can block on another writer below.
    if result is not None and source == reader.reuse_identity(entry, revision):
        cache.stats["qualification.avoided_calls"] += result["executed"]
        return result, key, next_index

    result = json.loads(reader.qualify(
        entry, revision, json.dumps(executable), guest, report, policy=policy, prompt=prompt["terms"]
    ))
    if not unresolved(result) and source != reader.reuse_identity(entry, revision):
        result = moving_source(result)
    if unresolved(result):
        if cache:
            cache.stats["qualification.transient"] += 1
        return result, None, None
    if key and source and compatible(result):
        cache.put("qualification", key, result)
        if source != reader.reuse_identity(entry, revision):
            return moving_source(result), None, None
        return result, key, next_index
    return result, None, None


def full_match(q):
    return q["matched"] > 0 and q["stop_reason"] in FULL_MATCH_STOPS


def probe_extension(reader, q, package, guest):
    return json.loads(reader.probe_extension(q["entry"], q["revision"], q["source_id"],
                                             q["matched"], q["checked_indices"][-1], package, guest))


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


def index_validator():
    """Share only the order check, for identical vectors in one loop pool."""
    cached = lru_cache(maxsize=16)(increasing_indices)

    def check(indices):
        try:
            return cached(tuple(indices))
        except TypeError:
            # Malformed JSON may contain an unhashable index. Diagnose it normally.
            return increasing_indices(indices)

    return check


def validate(qualification, entry, revision, prompt, *, timer=None, indices_validated=False, index_check=None):
    q = qualification
    n, executed, held = q["matched"], q["executed"], q["held_out"]
    indices = q["checked_indices"]
    if (q["policy"] != POLICY or q["entry"] != entry or q["revision"] != revision
            or any(type(v) is not int for v in (n, executed, held))
            or not 0 <= n <= executed <= TERM_CAP or executed - n > 1
            or len(indices) != executed or q["band"] != band_for(n)
            or held != max(0, n - len(prompt))
            or indices[:min(executed, len(prompt))] != [i for i, _ in prompt[:executed]]):
        raise ValueError("incompatible qualification evidence")
    stop = q["stop_reason"]
    eligible = bool(q["band"] and held and stop in ("source_end", "cap"))
    source_id = q["source_id"]
    if (type(q["eligible"]) is not bool or type(q["source_end"]) is not bool
            or not isinstance(source_id, str) or (eligible and not source_id)
            or eligible != q["eligible"] or (stop == "source_end") != q["source_end"]
            or (stop in ("source_end", "cap") and not source_id.startswith("sha256:"))
            or (stop == "cap" and n != TERM_CAP)):
        raise ValueError("incompatible qualification eligibility")
    failure = q["first_failure"]
    if timer is not None:
        timer.finish("metadata_checks")
    if not indices_validated:
        if not (index_check or increasing_indices)(indices):
            raise ValueError("incompatible qualification failure position")
        if timer is not None:
            timer.finish("index_validation")
    if (stop not in EXECUTION_STOPS | SOURCE_STOPS | {"worker_interrupted"}
            or (stop in EXECUTION_STOPS) != (executed == n + 1)
            or (executed > n) != isinstance(failure, dict)
            or (failure is not None and (not isinstance(failure, dict) or failure.get("index") != indices[-1]))):
        raise ValueError("incompatible qualification failure position")

    if failure is not None:
        if not {"expected", "actual", "error"} <= failure.keys():
            raise ValueError("incomplete qualification failure")
        expected = failure["expected"]
        integer_key(expected)
        if executed <= len(prompt) and expected != prompt[executed - 1][1]:
            raise ValueError("incompatible visible failure value")
        if stop == "mismatch":
            integer_key(failure.get("actual"))
            if failure["actual"] == expected or failure.get("error") is not None:
                raise ValueError("incompatible numerical mismatch")
        elif failure.get("error") != stop or failure.get("actual") is not None:
            raise ValueError("incompatible execution failure")

    if "possible_extension" in q:
        prediction = q["possible_extension"]
        if (not full_match(q) or n >= TERM_CAP or not isinstance(prediction, dict)
                or prediction.keys() != {"index", "value"}):
            raise ValueError("incompatible possible extension")
        integer_key(prediction["index"])
        integer_key(prediction["value"])
        # Parse through Decimal for exact indices beyond Python's decimal string limit.
        if int(Decimal(prediction["index"])) != int(Decimal(indices[-1])) + 1:
            raise ValueError("possible extension is not at the next index")


def interrupted(entry, revision, prompt, policy, indices, source, receipt, detail):
    matched = len(indices)
    result = dict(policy=policy, entry=entry, revision=revision, checked_indices=list(indices),
                  matched=matched, executed=matched, held_out=max(0, matched - len(prompt)),
                  band=band_for(matched), stop_reason="worker_interrupted", eligible=False,
                  source_end=False, first_failure=None, source_id=source, detail=str(detail))
    if receipt:
        result["projection_receipt"] = receipt
    return result


def active_eligible(q):
    return q["eligible"] and q["source_id"].startswith("sha256:")


def read_record(row, revision, *, timer=None, indices_validated=False, index_check=None):
    payload = json.loads(row.payload)
    if timer is not None:
        timer.finish("json_decode")
    if payload.get("storage_format") != ARCHIVE_FORMAT:
        raise ValueError("unsupported qualification record format")
    encoded = encode(payload)
    if identifier(row.entry, row.structure, row.rule, row.wasm, encoded) != row.id:
        raise ValueError("archived qualification digest mismatch")
    if timer is not None:
        timer.finish("digests")
    validate(payload["qualification"], row.entry, revision, payload["prompt"], timer=timer,
             indices_validated=indices_validated, index_check=index_check)
    if row.representative and not payload["qualification"]["eligible"]:
        raise ValueError("ineligible qualification representative")
    return payload


def rows(db, generation, entry=None, *, after=0):
    where = ["generation<=?", "generation>?"]
    args = [generation, after]
    if entry is not None:
        where.append("entry=?")
        args.append(entry)
    from .compact import require_links
    require_links(db, generation, entry, after)
    filters = " AND ".join("e." + clause for clause in where)
    index = "clean_event_entry" if entry is not None else "clean_event_order"
    query = (f"SELECT a.* FROM clean_events e INDEXED BY {index} CROSS JOIN qualification_audits a ON a.id=e.id WHERE "
             + filters + " ORDER BY e.generation,e.rowid")
    return (AuditRow(*record) for record in db.execute(query, args))


def preference(payload, identity):
    """Rank distinct eligible bindings and keep the identity of their first receipt."""
    return (-payload["qualification"]["matched"], len(payload["target"]),
            encode(payload["assignment"]), identity)


def preferred(candidate, incumbent):
    # On an identical binding, generation order preserves the first provenance.
    return incumbent is None or candidate[:-1] < incumbent[:-1]


def report(payload, entry, structure, representative):
    return dict(entry=entry, structure=structure, assignment=payload["assignment"],
                threshold_observations=payload.get("threshold_observations", []),
                qualification=payload["qualification"],
                representative=bool(representative), **{k: payload[k] for k in ("rewrite", "rebuild_input") if k in payload})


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
        return {entry for entry, stamp in stamps.items()
                if not stamp or self.reader.reuse_identity(entry, self.reader.revision) != stamp}

    def start(self, group, *, checkpoint=None, escalating=False, exclusive=False, allowance=0, probes=(), committed=None):
        """Ordered by default. Explicit probes consume the same slice allowance."""
        from . import evidence, matching, tested

        self.validate()
        if group.snapshot != self.snapshot or group.recipients is None:
            raise ValueError("missing or incompatible visible evaluation")
        if type(allowance) is not int or not 0 <= allowance <= 3:
            raise ValueError("invalid verifier allowance")
        lineage = group.proposals[0]["rewrite"]
        policy = [group.policy, "prefix-fuel/v1" if escalating else "ordinary/v1", allowance]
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
            policy=policy, binding=group.work.identity, lookup=checkpoint is None and not probes,
            validate=validate, committed=committed,
        )
        pending = group.work.check(str(self.root), self.reader.revision, resolved.missing,
                                   checkpoint=checkpoint, escalating=escalating,
                                   release_completed=exclusive, allowance=allowance)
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

    def advance(self, positions):
        self.verifier.validate()
        # The native cursor has advanced. Keep this delta until the entire
        # write succeeds so retry never loses or re-executes its last pair.
        if self._staged is None:
            self._staged = self.pending.advance(positions)
        result = json.loads(self._staged)
        self.verifier.validate()
        stamps = {e: self.resolved._stamps[e] for e, check in self.reused.items()
                  if self.resolved.authenticate(e, check)}
        for entry, check in result["checks"].items():
            if entry in result["receipts"]:
                check["coverage"] = result["receipts"][entry]
                check["retries"] = result["retries"].get(entry, [])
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


@contextmanager
def track_bands(db, entries):
    """Compare only entries touched by one atomic publication.

    A withdrawn alternative can leave eligibility unchanged. Derive losses
    and reclassifications from entry transitions, never from net totals.
    """
    keys = json.dumps(sorted(set(entries)))
    query = _CURRENT_LENGTHS + " WHERE c.entry IN (SELECT value FROM json_each(?)) GROUP BY c.entry"
    before = dict(db.execute(query, (keys,)))
    yield
    if before:
        after = dict(db.execute(query, (keys,)))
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
    source, count, checkpoint = json.loads(reader.source_prefix(
        entry, prompt, previous["source_id"], previous["matched"],
        binding_id, json.dumps(previous.get("retries", [])), previous.get("checked_indices"), old_reader))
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
    row = db.execute(f"""SELECT v.evaluation,v.entry,v.result FROM recipient_verdicts v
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
        row = db.execute(f"""SELECT v.evaluation,v.entry,v.result,x.observation FROM recipient_verdicts v
            JOIN extension_observations x ON x.verdict=v.id WHERE v.id=? AND {ACTIVE_VERDICTS}""",
            (verdict,)).fetchone()
        if row is not None:
            return extension_projection(row[0], row[1], json.loads(row[2]), json.loads(row[3]))
    return None
