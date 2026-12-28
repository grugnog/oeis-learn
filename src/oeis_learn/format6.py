"""Read-only format-6 support for migration.

These checks authenticate the old receipts. Historical membership, including
a match at the former cap, does not establish current eligibility.
"""

import hashlib
import json
import re
import struct
import tempfile
from decimal import Decimal

import torch

from ._native import migration_indices_increase as increasing_indices
from .qualification import encode, integer_key

MAGIC = b"OEISLEARN\0"
TRAINING_VERSION = "ordered-training/v1"
FORMAT = 1
ARCHIVE_FORMAT = 6
FORMAT_GUIDANCE = "Use Git revision 535462c4 for formats 1–5 or the writing revision. Keep the original intact."


def check_format(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != ARCHIVE_FORMAT:
        raise ValueError(f"unsupported archive format {version}, expected {ARCHIVE_FORMAT}. {FORMAT_GUIDANCE}")
    if db.execute(
        "SELECT 1 FROM generations WHERE format!=? LIMIT 1", (FORMAT,)
    ).fetchone():
        raise ValueError(f"unsupported checkpoint generation format. {FORMAT_GUIDANCE}")


def read_assets(db, key, guests):
    rule = db.execute("SELECT guest,payload FROM rules WHERE id=?", (key,)).fetchone()
    if rule is None:
        raise ValueError("missing archived rule")
    guest_id, payload = rule
    if hashlib.sha256((guest_id + payload).encode()).hexdigest() != key:
        raise ValueError("archived rule digest mismatch")
    if guest_id not in guests:
        guest = db.execute("SELECT bytes FROM guests WHERE id=?", (guest_id,)).fetchone()
        if guest is None or hashlib.sha256(guest[0]).hexdigest() != guest_id:
            raise ValueError("missing or changed archived guest")
        guests[guest_id] = guest[0]
    return json.loads(payload), guests[guest_id], guest_id


def publication(db):
    """Authenticate the head. Earlier saves stay with the producing revision."""
    check_format(db)
    row = db.execute("""SELECT id,bundle,digest,summary,counts FROM generations
        WHERE summary IS NOT NULL AND id=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)""").fetchone()
    if row is None:
        raise ValueError("no completed publication to migrate")
    generation, bundle, digest, raw, counts = row
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise ValueError(f"generation {generation} has no completed publication")
    status, counts = json.loads(raw), json.loads(counts)
    elapsed = status["elapsed_seconds"]
    rate = counts["solved_full"] * 3600 / elapsed if elapsed else 0.
    if status != dict(counts, elapsed_seconds=elapsed, new_full_solves_per_hour=rate):
        raise ValueError("incompatible format-6 summary")
    revision, = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
    if (status.get("save_generation") != generation or status.get("catalog_revision") != revision
            or not status.get("run_id") or type(status.get("model_version")) is not int):
        raise ValueError("invalid publication identity")
    receipt = dict(generation=generation, checkpoint_digest=digest, catalog_revision=revision,
                   run_id=status["run_id"], model_version=status["model_version"],
                   source_revision=status.get("source_revision"))
    return receipt, status, bundle


def load_checkpoint(path, digest):
    """Hash the envelope and snapshot its payload. Decode only those same bytes."""
    if path.is_symlink():
        raise ValueError(f"redirected source asset {path.name}")
    with tempfile.SpooledTemporaryFile(max_size=8 << 20, prefix="oeis-checkpoint-") as snapshot:
        with path.open("rb") as stream:
            header = stream.read(len(MAGIC) + 4)
            if not header.startswith(MAGIC):
                raise ValueError("damaged supported bundle header")
            if len(header) != len(MAGIC) + 4:
                raise ValueError("truncated bundle header")
            version, = struct.unpack(">I", header[-4:])
            if version != FORMAT:
                raise ValueError(f"unsupported bundle format {version}")
            checksum = hashlib.sha256(header)
            while block := stream.read(1 << 20):
                checksum.update(block)
                snapshot.write(block)
        if checksum.hexdigest() != digest:
            raise ValueError(f"bundle digest mismatch for {path.name}")
        snapshot.seek(0)
        return torch.load(snapshot, map_location="cpu", weights_only=True)


BANDS = ("20-99", "100-999", "1000-10001")
POLICY = "oeis-indexed-prefix/v2"


def band_for(count):
    if count < 20:
        return None
    if count < 100:
        return BANDS[0]
    return BANDS[1] if count < 1000 else BANDS[2]


def identifier_from_digest(entry, structure, rule, wasm_digest, payload):
    fields = [entry, structure, rule, wasm_digest, payload]
    return hashlib.sha256(encode(fields).encode()).hexdigest()


def audit_digest(previous, generation, identities):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for identity, representative in identities:
        digest.update(f"{identity}/{int(representative)}\n".encode())
    return digest.hexdigest()


def validate_order(db, generation, bundle):
    """Incremental commitment to admission order, independent of SQLite rowid gaps."""
    result = ""
    for number, identity, representative in db.execute("""SELECT generation,id,representative FROM clean_events
            WHERE generation<=? ORDER BY generation,rowid""", (generation,)):
        result = hashlib.sha256(f"{result}/{number}/{identity}/{representative}".encode()).hexdigest()
    if bundle.get("admission_order") != result:
        raise ValueError("changed qualification admission order")


def check_manifests(db, generation):
    previous = ""
    for number, recorded in db.execute(
        "SELECT generation,digest FROM qualification_manifests WHERE generation<=? ORDER BY generation",
        (generation,),
    ):
        keys = db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id",
                          (number,))
        previous = audit_digest(previous, number, keys)
        if previous != recorded:
            raise ValueError(f"qualification membership digest mismatch at generation {number}")
    if db.execute("""SELECT 1 FROM clean_events a LEFT JOIN qualification_manifests m USING(generation)
                     WHERE a.generation<=? AND m.generation IS NULL LIMIT 1""", (generation,)).fetchone():
        raise ValueError("missing qualification generation receipt")


EXECUTION_STOPS = {"mismatch", "invalid_operation", "fuel_exhausted", "memory_exhausted", "worker_failure"}
SOURCE_STOPS = {"source_end", "cap", "source_conflict", "source_unavailable", "source_limited"}
FULL_MATCH_STOPS = ("source_end", "source_limited", "cap")
TERM_CAP = 10_001


def full_match(q):
    return q["matched"] > 0 and q["stop_reason"] in FULL_MATCH_STOPS


class _CheckedIndices(tuple):
    """Immutable internal proof of ordering. JSON input can only supply a list."""

    __slots__ = ()


def validate(qualification, entry, revision, prompt):
    q = qualification
    n, executed, held = q["matched"], q["executed"], q["held_out"]
    indices = q["checked_indices"]
    if (q["policy"] != POLICY or q["entry"] != entry or q["revision"] != revision
            or any(type(v) is not int for v in (n, executed, held))
            or not 0 <= n <= executed <= TERM_CAP or executed - n > 1
            or type(indices) not in (list, _CheckedIndices) or len(indices) != executed or q["band"] != band_for(n)
            or held != max(0, n - len(prompt))
            or list(indices[:min(executed, len(prompt))]) != [i for i, _ in prompt[:executed]]):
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
    if type(indices) is not _CheckedIndices and not increasing_indices(indices):
        raise ValueError("incompatible qualification failure position")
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


def membership_digest(previous, generation, keys):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for entry, structure in keys:
        digest.update(json.dumps((entry, structure), separators=(",", ":")).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def validate_members(db, generation):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_seals'").fetchone():
        raise ValueError("missing archived evidence digest table")
    previous = ""
    for gen, expected in db.execute("SELECT id,membership FROM generations WHERE id<=? ORDER BY id", (generation,)):
        keys = db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY entry,structure",
                          (gen,))
        previous = membership_digest(previous, gen, keys)
        if previous != expected:
            raise ValueError(f"discovery membership digest mismatch at generation {gen}")
    check_manifests(db, generation)


FIELDS = ("assignment", "literals", "target", "prompt", "qualification")

# Read the actual IDs in event order. LEFT JOIN keeps a broken reference visible.
DIRECT_EVENTS = """SELECT e.id,e.generation,e.entry,e.representative,e.extra,p.rule,
    p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict,
    r.entry,r.band,r.held_out,r.stop_reason,m.generation,m.entry,m.structure,s.digest
    FROM clean_events e INDEXED BY clean_event_order
    LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
    LEFT JOIN discovery_members m ON e.representative=1 AND m.audit_id=e.id AND m.generation<=?
    LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?,m.entry,m.structure)
    WHERE e.generation<=? ORDER BY e.generation,e.rowid"""


class DirectReader:
    """Short-lived cache of canonical values from one SQLite read transaction."""

    MAX_VERDICTS = 65_536

    def __init__(self, db, revision):
        self.db = db
        self.revision = revision
        self.raw = {}
        self.decoded = {}
        self.wasm_digests = {}
        self.checked_indices = {}
        self.size = 0
        self.validated = {}
        self.rules = {}
        self.guests = {}

    def assets(self, key):
        if key not in self.rules:
            self.rules[key] = read_assets(self.db, key, self.guests)
        return self.rules[key]

    def prefetch(self, rows, *, resolved=None):
        # Bound retained payload, even for workloads with no sharing. At most
        # 7 * 128 parameters fit within SQLite's original 999-variable limit.
        # An evicted payload loses its checked tuple. Bound the prompt
        # associations separately and revalidate each newly decoded payload.
        if len(self.validated) >= self.MAX_VERDICTS:
            self.validated.clear()
        if self.size > 16 << 20 or len(self.raw) > 8192:
            self.raw.clear()
            self.decoded.clear()
            self.wasm_digests.clear()
            self.checked_indices.clear()
            self.size = 0
        missing = {key for row in rows for key in row[6:13] if key not in self.raw}
        if not missing:
            return
        if resolved is None:
            query = "SELECT id,value FROM clean_objects WHERE id IN (" + ",".join("?" * len(missing)) + ")"
            resolved = self.db.execute(query, tuple(missing))
        for key, raw in resolved:
            if key not in missing:
                continue
            if type(raw) not in (str, bytes):
                raise ValueError("invalid compact object")
            self.raw[key] = raw
            self.size += len(raw)
        if not missing.issubset(self.raw):
            raise ValueError("missing compact program, result or object")

    def value(self, key):
        if key not in self.decoded:
            raw = self.raw[key]
            value = json.loads(raw)
            if encode(value) != raw:
                raise ValueError("noncanonical archived qualification object")
            self.decoded[key] = value
        return self.decoded[key]

    def read(self, row):
        identity, generation, entry, representative, extra, rule, structure_id, wasm_id = row[:8]
        structure, wasm = self.raw[structure_id], self.raw[wasm_id]
        if not isinstance(structure, str) or not isinstance(wasm, bytes):
            raise ValueError("invalid compact executable")
        fields = row[8:13]
        verdict = fields[-1]
        payload = json.loads(extra)
        if payload.get("storage_format") != ARCHIVE_FORMAT or any(name in payload for name in FIELDS):
            raise ValueError("invalid compact qualification fields")
        # Keep the historical sorted JSON digest. Splice in the authenticated
        # canonical fields instead of expanding json_set and re-encoding arrays.
        parts = {k: encode(v) for k, v in payload.items()}
        for name, key in zip(FIELDS, fields):
            parts[name] = self.raw[key]
            payload[name] = self.value(key)
        encoded = "{" + ",".join(json.encoder.encode_basestring_ascii(k) + ":" + parts[k]
                                 for k in sorted(parts)) + "}"
        if wasm_id not in self.wasm_digests:
            self.wasm_digests[wasm_id] = hashlib.sha256(wasm).hexdigest()
        wasm_digest = self.wasm_digests[wasm_id]
        if identifier_from_digest(entry, structure, rule, wasm_digest, encoded) != identity:
            raise ValueError("archived qualification digest mismatch")
        q = payload["qualification"]
        # Semantic validation also binds the prompt. A different prompt must
        # still match the indices and the visible failure value of this verdict.
        prompt_id = fields[-2]
        previous = self.validated.get(verdict)
        if previous != prompt_id or type(q["checked_indices"]) is not _CheckedIndices:
            validate(q, entry, self.revision, payload["prompt"])
            # Keep only the checked immutable positions across reassessment.
            # Entry, prompt, revision, source bytes and all other fields are
            # checked again. A decoded payload after eviction starts untrusted.
            q["checked_indices"] = _CheckedIndices(q["checked_indices"])
            self.validated[verdict] = prompt_id
        if entry != q["entry"] or row[13:17] != (entry, q["band"], q["held_out"], q["stop_reason"]):
            raise ValueError("incompatible indexed qualification")
        if representative:
            if not q["eligible"] or row[17:20] != (generation, entry, structure):
                raise ValueError("incompatible compact discovery membership")
            if verdict not in self.checked_indices:
                self.checked_indices[verdict] = encode(q["checked_indices"])
            fields = [self.revision, entry, structure, generation, wasm_digest, parts["literals"],
                      rule, self.checked_indices[verdict], q["band"], q["held_out"], parts["prompt"], parts["target"]]
            if row[20] != hashlib.sha256(encode(fields).encode()).hexdigest():
                raise ValueError("missing or changed archived evidence digest")
        return structure, payload


class HistoryUnavailable(ValueError):
    pass


def expand(rewrite, history):
    """Follow only content-addressed references from this archive's history."""
    seen = set()
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        row = history.execute("SELECT data FROM rewrites WHERE id=?", (key,)).fetchone() if history else None
        if row is None:
            raise HistoryUnavailable(f"rewrite history {key}: missing key")
        if hashlib.sha256(row[0]).hexdigest() != key:
            raise ValueError(f"changed rewrite history {key}")
        record = json.loads(row[0])
        if any(k in rewrite and rewrite[k] != record.get(k) for k in ("version", "disposition")):
            raise ValueError("inconsistent comparison metadata")
        rewrite = record
    return rewrite


def inline_batch(search):
    # Format 6 also permits inline dictionaries for small saves. Restore the
    # same row references as the block decoder, preserving distinct equal values.
    parents, ties = search["parents"], search.get("tied_parents", {})
    if ties.keys() - parents.keys():
        raise ValueError("orphaned tied parents")
    batch = {}
    for entry, (winner, witnesses) in parents.items():
        tied = ties.get(entry, ())
        candidates = {id(p): p for p in (winner, *witnesses.values(), *tied)}
        refs = {key: i for i, key in enumerate(candidates)}
        batch[entry] = (list(candidates.values()), [(i, refs[id(p)]) for i, p in witnesses.items()],
                        [refs[id(p)] for p in tied])
    return batch
