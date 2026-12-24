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

    def start(self, group, *, checkpoint=None, escalating=False, exclusive=False):
        from . import matching, tested

        self.validate()
        if group.snapshot != self.snapshot or group.recipients is None:
            raise ValueError("missing or incompatible visible evaluation")
        lineage = group.proposals[0]["rewrite"]
        resolved = tested.RecipientResults(
            self.store, self.reader, self.reader.revision, group.recipients,
            split=matching.SPLIT, rules=[lineage["version"], *lineage["rules"]],
            policy=[group.policy, "prefix-fuel/v1"] if escalating else group.policy,
            binding=group.work.identity, lookup=checkpoint is None,
        )
        options = {}
        if checkpoint is not None or escalating or exclusive:
            options.update(checkpoint=checkpoint, escalating=escalating, release_completed=exclusive)
        pending = group.work.check(str(self.root), self.reader.revision, resolved.missing, **options)
        self.validate()
        return RecipientCheck(self, resolved, pending, escalating)


class RecipientCheck:
    """Yield each reused or freshly settled recipient once per dispatch."""

    def __init__(self, verifier, resolved, pending, coverage):
        self.coverage = coverage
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
        self.resolved.check_stamps(self.reused)
        if self.coverage:
            for entry, check in result["checks"].items():
                if entry in result["receipts"]:
                    check["coverage"] = result["receipts"][entry]
                    check["retries"] = result["retries"].get(entry, [])
        self.resolved.record(result["checks"])
        result["reused"] = list(self.reused)
        result["checks"].update(self.reused)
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


def current_progress(db, stats):
    """Build one reporting projection without returning recipient data to search."""
    from .compact import publication_transaction
    from .evidence import ORIGINAL_POLICY

    with publication_transaction(db):
        snapshot, epoch, generation = db.execute("SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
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
        work.update(db.execute("SELECT kind,count(*) FROM membership_events GROUP BY kind"))
        work.update(db.execute("SELECT key,n FROM qualification_changes"))
        return dict(qualification_policy=ORIGINAL_POLICY, catalog_snapshot=snapshot, policy_epoch=epoch,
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
