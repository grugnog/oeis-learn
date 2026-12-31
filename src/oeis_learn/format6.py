"""Read-only format-6 support for migration.

These checks authenticate the old receipts. Historical membership, including
a match at the former cap, does not establish current eligibility.
"""

from collections import Counter
import hashlib
import json
import re
import struct
import tempfile
from decimal import Decimal
from functools import lru_cache

import torch

from ._native import EVIDENCE_BYTES, migration_indices_increase as increasing_indices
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
    # Reject impossible values inside SQLite before copying them through
    # the Python boundary. The guest is one complete evidence object.
    rule = db.execute("""SELECT guest,CASE WHEN length(CAST(payload AS BLOB))<=? THEN payload END
                         FROM rules WHERE id=? AND typeof(guest)='text' AND typeof(payload)='text'
                         AND length(CAST(guest AS BLOB))=64""", (EVIDENCE_BYTES, key)).fetchone()
    if rule is None:
        raise ValueError("missing or invalid archived rule")
    guest_id, payload = rule
    if payload is None:
        raise ValueError("archived rule exceeds evidence budget")
    if hashlib.sha256((guest_id + payload).encode()).hexdigest() != key:
        raise ValueError("archived rule digest mismatch")
    if guest_id not in guests:
        guest = db.execute("""SELECT CASE WHEN length(bytes)<=? THEN bytes END
                              FROM guests WHERE id=? AND typeof(bytes)='blob'""",
                           (EVIDENCE_BYTES, guest_id)).fetchone()
        if guest is None:
            raise ValueError("missing or invalid archived guest")
        if guest[0] is None:
            raise ValueError("archived guest exceeds evidence budget")
        if hashlib.sha256(guest[0]).hexdigest() != guest_id:
            raise ValueError("changed archived guest")
        guests[guest_id] = guest[0]
    return json.loads(payload), guests[guest_id], guest_id


def _summary(raw, generation):
    try:
        value = json.loads(raw) if isinstance(raw, str) else None
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise ValueError(f"invalid format-6 publication summary at generation {generation}")
    return value


def publication(db, generation=None):
    """Check the producing publication identity before loading its scoring material."""
    if generation is None:
        check_format(db)
        generation = int(db.execute("SELECT value FROM info WHERE key='head'").fetchone()[0])
    row = db.execute("""SELECT id,bundle,digest,summary,counts FROM generations
        WHERE summary IS NOT NULL AND id=?""", (generation,)).fetchone()
    if row is None:
        raise ValueError(f"no completed publication to migrate at generation {generation}")
    generation, bundle, digest, raw, counts = row
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise ValueError(f"generation {generation} has no completed publication")
    status, counts = _summary(raw, generation), _summary(counts, generation)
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


class _Statistics:
    """Read event projections once in generation and admission order.

    Repeated results share a compact scalar projection. No position arrays,
    encoded programs or assignment strings accumulate in the winner map.
    """

    def __init__(self, db, ordered):
        self.stops, self.bands = Counter(), Counter()
        self.matches, self.extensions = set(), set()
        self.db = db
        self.first_bands = {}
        self.winners = {} if ordered else None

        def value(ref):
            row = db.execute("""SELECT value FROM clean_objects WHERE id=?
                                AND length(CAST(value AS BLOB))<=?""", (ref, EVIDENCE_BYTES)).fetchone()
            if not row or not isinstance(row[0], str):
                raise ValueError("missing compact object or evidence budget exceeded")
            return row[0]

        @lru_cache(maxsize=8192)
        def qualification(ref):
            q = json.loads(value(ref))
            return q["matched"], q["eligible"], "possible_extension" in q, q["band"], q["stop_reason"], q["held_out"]

        @lru_cache(maxsize=8192)
        def program(ref):
            row = db.execute("SELECT structure,target,assignment FROM clean_programs WHERE id=?", (ref,)).fetchone()
            if not row:
                raise ValueError("missing compact program")
            shape, target, assignment = row
            return hashlib.sha256(value(shape).encode()).digest(), len(json.loads(value(target))), assignment, target

        self.qualification, self.program, self.value = qualification, program, value

    def observe(self, db, generation):
        # This replaces the old generation-volume scan. Only full matches
        # require a verdict lookup. Never rescan earlier generations.
        stops, bands = SOURCE_STOPS | EXECUTION_STOPS | {"worker_interrupted"}, (*BANDS, None)
        for entry, identity, band, stop, verdict, program, rowid, prompt in db.execute(self.scan, (generation,)):
            if stop not in stops or band not in bands:
                raise ValueError(f"invalid qualification counters at generation {generation}")
            self.stops[stop] += 1
            self.bands[band or "below-20"] += 1
            if stop not in FULL_MATCH_STOPS:
                continue
            matched, eligible, extended, q_band, q_stop, held = self.qualification(verdict)
            if (band, stop) != (q_band, q_stop) or type(matched) is not int:
                raise ValueError(f"inconsistent qualification counters at generation {generation}")
            if matched > 0:
                self.matches.add(entry)
                if extended:
                    self.extensions.add(entry)
            if eligible and self.winners is not None:
                self.first_bands.setdefault(entry, band)
                shape, size, assignment, target = self.program(program)
                key = entry, shape
                old = self.winners.get(key)
                # The producer keeps the first receipt on an exact rank tie.
                if (not old or (-matched, size) < old[:2]
                        or (-matched, size) == old[:2] and old[2] != assignment
                        and self.value(assignment) < self.value(old[2])):
                    self.winners[key] = -matched, size, assignment, identity, target, prompt, held, rowid

    scan = """SELECT e.entry,e.id,r.band,r.stop_reason,r.verdict,r.program,e.rowid,r.prompt
              FROM clean_events e LEFT JOIN clean_results r ON r.id=e.result AND r.entry=e.entry
              WHERE e.generation=? ORDER BY e.rowid"""

    def visits(self, generations):
        plan = list(self.db.execute("EXPLAIN QUERY PLAN " + self.scan, (1,)))
        return dict(events=sum(self.stops.values()), generation_queries=generations,
                    verdict_misses=self.qualification.cache_info().misses,
                    program_misses=self.program.cache_info().misses,
                    winner_seeks=len(self.winners or ()),
                    temporary_sort_planned=any("TEMP B-TREE" in q[-1] for q in plan))

    def check_winners(self, snapshot):
        from .training_snapshot import unpack
        from .attribution import historical, reference
        winners = iter(self.winners.items())
        first = {}
        for row in unpack(snapshot["rows"]):
            if (not isinstance(row, list) or len(row) != 8 or not isinstance(row[1], str)
                    or not isinstance(row[2], list) or len(row[2]) != 4):
                raise ValueError("invalid training snapshot winner")
            entry, structure, rank, prompt, target, held, band, tags = row
            key, saved = next(winners, (None, None))
            if (key != (entry, hashlib.sha256(structure.encode()).digest()) or not isinstance(target, list)
                    or len(target) != saved[1] or any(type(n) is not int for n in rank[:2])
                    or rank != [saved[0], saved[1], self.value(saved[2]), saved[3]]):
                raise ValueError("inconsistent ordered training snapshot winner")
            if prompt is None:
                prompt = first.get(entry)
            if (prompt is None or encode(prompt) != self.value(saved[5])
                    or encode(target) != self.value(saved[4]) or type(held) is not int
                    or held != saved[6] or band != self.first_bands[entry]):
                raise ValueError("inconsistent training snapshot winner inputs")
            first.setdefault(entry, prompt)
            # Only selected events need their provenance decoded. Retain a
            # rowid during the ordered pass instead of copying every payload.
            raw = self.db.execute("""SELECT extra FROM clean_events WHERE rowid=?
                                  AND length(CAST(extra AS BLOB))<=?""", (saved[7], EVIDENCE_BYTES)).fetchone()
            if raw is None:
                raise ValueError("missing winner origin or evidence budget exceeded")
            origin = json.loads(raw[0]).get("origin") or historical()
            if "reference" not in origin:
                origin["reference"] = reference(entry, structure, json.loads(rank[2]))
            if tags != json.dumps(origin, sort_keys=True):
                raise ValueError("inconsistent training snapshot winner origin")
        if next(winners, None) is not None:
            raise ValueError("incomplete training snapshot winner membership")


def ordered_winners(snapshot):
    """A verified empty list is evidence. Histograms alone have no ordering."""
    if snapshot is None:
        return False
    if not isinstance(snapshot, dict) or ("rows" in snapshot and not isinstance(snapshot["rows"], list)):
        raise ValueError("invalid training snapshot winner rows")
    return "rows" in snapshot


def validate_counters(db, summary, snapshot):
    """Reconcile each available publication against its authenticated event range.

    A diagnostic subset can have empty generation placeholders. A partial
    export can lack event statistics. Neither implies a zero counter.
    """
    from . import attribution

    if snapshot is not None and not isinstance(snapshot, dict):
        raise ValueError("invalid format-6 training snapshot")
    snapshot = snapshot or {}
    stats_keys = {"qualification_stop_reasons", "qualification_bands", "full_matches", "possible_extensions"}
    full = bool(stats_keys & summary.keys() or {"stops", "bands", "matches", "extensions"} & snapshot.keys())
    has_winners = ordered_winners(snapshot)
    stats = _Statistics(db, has_winners) if full or has_winners else None
    diagnostic = summary.get("source_revision") == "diagnostic"
    first_bands = Counter({b: 0 for b in BANDS})
    seen = set()
    programs = reserved = verified = earlier = histograms = 0
    ordered = False
    for n, raw, bundle, digest, counts in db.execute(
            "SELECT id,summary,bundle,digest,counts FROM generations ORDER BY id"):
        if stats:
            stats.observe(db, n)
        for entry, first, record, band, held, representative, extra, shape, actual, assignment in db.execute("""
                SELECT m.entry,t.first_solution,t.record,r.band,r.held_out,e.representative,
                       e.extra,m.structure,s.value,a.value
                FROM discovery_members m LEFT JOIN solution_tags t
                  ON (t.revision,t.entry,t.structure)=(?,m.entry,m.structure)
                LEFT JOIN clean_events e ON e.id=m.audit_id AND e.entry=m.entry AND e.generation=m.generation
                LEFT JOIN clean_results r ON r.id=e.result AND r.entry=m.entry
                LEFT JOIN clean_programs p ON p.id=r.program
                LEFT JOIN clean_objects s ON s.id=p.structure
                LEFT JOIN clean_objects a ON a.id=p.assignment
                WHERE m.generation=? ORDER BY m.rowid""", (summary["catalog_revision"], n)):
            if (first not in (0, 1) or not diagnostic and first != int(entry not in seen)
                    or band not in BANDS or type(held) is not int or representative != 1):
                raise ValueError(f"inconsistent first solution marker or missing compact result at generation {n}")
            tags = json.loads(record)
            # The first accepted representative owns the tag, even if
            # a later assignment won the ordered training slot.
            origin = json.loads(extra).get("origin")
            if origin is None:
                origin = attribution.historical()
                if "reference" in tags:
                    origin["reference"] = attribution.reference(entry, shape, json.loads(assignment))
            if (shape != actual or assignment is None or encode(origin) != encode(tags)
                    or "reference" in tags and tags["reference"] != attribution.reference(
                        entry, shape, json.loads(assignment))):
                raise ValueError(f"inconsistent solution attribution at generation {n}")
            attribution.validate(tags)
            if "audit_lane" in tags and (tags["route"] != attribution.CROSS
                                         or tags["audit_lane"] not in ("general", "reserved")):
                raise ValueError("invalid legacy solution audit lane")
            if entry not in seen:
                first_bands[band] += 1
                reserved += held
                seen.add(entry)
            programs += 1
        if diagnostic and n < summary["save_generation"] and (raw, bundle, digest, counts) == (None,)*4:
            continue
        fields = _summary(raw, n)
        ordered |= ("training_seal" in fields or full and fields.get("source_revision") == summary.get("source_revision"))
        seal = fields.get("training_seal")
        if ordered and (not isinstance(seal, str) or not re.fullmatch(r"[0-9a-f]{64}", seal)):
            raise ValueError(f"missing format-6 training seal at generation {n}")
        earlier += int(seal is not None and n < summary["save_generation"])
        verified += 1
        short = first_bands[BANDS[0]]
        expected = dict(verified_structures=programs, sequences_solved=len(seen), solved_short=short,
                        solved_full=len(seen)-short)
        if "reserved_terms_verified" in fields:
            expected["reserved_terms_verified"] = reserved
        if "qualified_entries_by_band" in fields or not diagnostic:
            expected["qualified_entries_by_band"] = dict(first_bands)
        if full or stats_keys & fields.keys():
            if not full:
                raise ValueError(f"incomplete format-6 counters at generation {n}")
            histograms += 1
            expected.update(qualification_stop_reasons=dict(stats.stops), qualification_bands=dict(stats.bands),
                            full_matches=len(stats.matches), possible_extensions=len(stats.extensions))
        if any(encode(fields.get(key)) != encode(value) for key, value in expected.items()):
            raise ValueError(f"inconsistent format-6 solution or qualification counters at generation {n}")
    if full:
        expected = dict(stops=dict(stats.stops), bands=dict(stats.bands),
                        matches=sorted(stats.matches), extensions=sorted(stats.extensions))
        if any(encode(snapshot.get(key)) != encode(value) for key, value in expected.items()):
            raise ValueError("inconsistent training snapshot counters")
    if has_winners:
        stats.check_winners(snapshot)
    return dict(membership=verified, qualification_histograms=histograms, ordered_winners=has_winners,
                statistics_pass=stats.visits(summary["save_generation"]) if stats else None,
                training_seal="head", earlier_seals_syntax_only=earlier,
                earlier_seals_unavailable=summary["save_generation"]-1-earlier)


def load_checkpoint(path, digest):
    """Hash the envelope and snapshot its payload. Decode only those same bytes."""
    if path.is_symlink():
        raise ValueError(f"redirected source asset {path.name}")
    with tempfile.SpooledTemporaryFile(max_size=8 << 20, prefix="oeis-checkpoint-",
                                      dir=tempfile.gettempdir()) as snapshot:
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
    # Membership hashes in identity order are verified by legacy_seals
    # on the same immutable file as admission order and the table digests.
    if db.execute("SELECT count(*) FROM qualification_manifests").fetchone() != (generation,):
        raise ValueError("missing qualification generation receipt")


FIELDS = ("assignment", "literals", "target", "prompt", "qualification")

# Read the actual IDs in event order. LEFT JOIN keeps a broken reference visible.
_EVENT = """SELECT e.id,e.generation,e.entry,e.representative,e.extra,p.rule,
    p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict,
    r.entry,r.band,r.held_out,r.stop_reason,m.generation,m.entry,m.structure,s.digest
    FROM clean_events e{index}
    LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
    LEFT JOIN discovery_members m ON e.representative=1 AND m.audit_id=e.id AND m.generation<=?
    LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?,m.entry,m.structure)
    WHERE e.generation<=?"""
DIRECT_EVENTS = _EVENT.format(index=" INDEXED BY clean_event_order") + " ORDER BY e.generation,e.rowid"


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
        self.asset_bytes = 0

    def assets(self, key):
        if key in self.rules:
            return self.rules[key]
        assets = read_assets(self.db, key, self.guests)
        rules, guest, guest_id = assets
        # Both caches hold references to guest bytes. Evict them together,
        # charging a shared guest conservatively to each distinct rule.
        cost = len(encode(rules)) + len(guest)
        if self.asset_bytes + cost > EVIDENCE_BYTES or len(self.rules) >= 128:
            self.rules.clear()
            self.guests.clear()
            self.asset_bytes = 0
        if cost <= EVIDENCE_BYTES:
            self.asset_bytes += cost
            self.rules[key] = assets
            self.guests[guest_id] = guest
        return assets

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
            query = ("SELECT id,value FROM clean_objects WHERE length(CAST(value AS BLOB))<=? AND id IN ("
                     + ",".join("?" * len(missing)) + ")")
            resolved = self.db.execute(query, (EVIDENCE_BYTES, *missing))
        for key, raw in resolved:
            if key not in missing:
                continue
            if type(raw) not in (str, bytes):
                raise ValueError("invalid compact object")
            self.raw[key] = raw
            self.size += len(raw)
        if not missing.issubset(self.raw):
            raise ValueError("missing compact program, result or object, or evidence budget exceeded")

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


LOOP_POLICY = "visible-loop/v2"


def training_policy():
    # Frozen producer order. Current simplification switches are independent.
    return [TRAINING_VERSION, POLICY, LOOP_POLICY, "typed-rewrite/v5", [
        "compare", "branch", "select", "add-zero", "multiply",
        "cancel", "commute", "cast-round-trip", "dead-store", "identity-store",
        "dead-loop", "compact", "loop-liveness", "empty-branch", "empty-loop",
        "typed-default", "control-literal", "control-small", "range-proof", "literal-neutral",
        "cancel-pair", "factor-product", "bounded-terms", "copy-leaf", "redundant-set",
        "sink-once", "strict-cost",
    ], 16_000_000]



def loop_inventory(db, bundle):
    """Authenticate optional sampling state against the sealed, ordered winner snapshot.

    The first discovery establishes membership. A later qualifying binding
    can win the training slot without being the first discovery's audit.
    """
    from .training_snapshot import unpack

    pool = bundle.get("loop_pool")
    snapshot = bundle.get("training_snapshot")
    if snapshot is not None and not isinstance(snapshot, dict):
        raise ValueError("invalid format-6 loop snapshot")
    if pool is None and (not snapshot or not ({"policy", "rows"} & snapshot.keys())):
        # Older and diagnostic exports can lack ordered sampling entirely.
        return None
    if (pool is not None and (not isinstance(pool, dict) or set(pool) != {"policy", "records"}
            or pool["policy"] != LOOP_POLICY or not isinstance(pool["records"], list))
            or not isinstance(snapshot, dict) or snapshot.get("generation") != bundle["generation"]
            or not ordered_winners(snapshot) or not isinstance(snapshot.get("policy"), list)
            or snapshot.get("revision") != bundle["revision"]
            or encode(snapshot["policy"]) != encode(training_policy())):
        raise ValueError("unknown or unbound format-6 loop policy")
    records = pool["records"] if pool is not None else []
    by_key, positions = {}, {}
    counts = dict(live=0, waiting=0, dispatched=0, consumed=0)
    digest = hashlib.sha256(LOOP_POLICY.encode())
    for row in records:
        if not isinstance(row, list) or len(row) != 7:
            raise ValueError("invalid loop record")
        entry, structure, audit, signature, live, waiting, probe = row
        if (not all(isinstance(v, str) for v in row[:4]) or "(loop " not in structure
                or (entry, structure) in by_key or type(probe) is not bool
                or any(x is not None and (type(x) is not int or x < 0) for x in (live, waiting))
                or sum((live is not None, waiting is not None, probe)) > 1):
            raise ValueError("invalid loop winner or position")
        by_key[entry, structure] = row
        for label, pos in (("live", live), ("waiting", waiting)):
            if pos is not None:
                positions.setdefault((entry, label), []).append(pos)
                counts[label] += 1
        counts["dispatched"] += probe
        counts["consumed"] += not probe and live is None and waiting is None
        digest.update(encode(row).encode() + b"\n")
    if any(sorted(values) != list(range(len(values))) for values in positions.values()):
        raise ValueError("invalid loop order")
    # Seek by primary key. Never scan the admission log for every sampler row.
    query = _EVENT.format(index="") + " AND e.id=? AND length(CAST(e.extra AS BLOB))<=?"
    check = DirectReader(db, bundle["revision"])
    ordered, first = {}, {}
    generation = bundle["generation"]
    members = db.execute("""SELECT entry,structure FROM discovery_members WHERE generation<=?
                            ORDER BY generation,rowid""", (generation,))
    for item in unpack(snapshot["rows"]):
        if (not isinstance(item, list) or len(item) != 8 or not isinstance(item[1], str)
                or not isinstance(item[2], list) or len(item[2]) != 4
                or tuple(item[:2]) != next(members, None)):
            raise ValueError("incompatible loop snapshot winner membership")
        entry, structure, rank, prompt, target, held, *_ = item
        if prompt is None:
            if entry not in first:
                raise ValueError("missing first loop snapshot prompt")
            prompt = first[entry]
        first.setdefault(entry, prompt)
        order = ordered.setdefault(entry, [])
        if "(loop " not in structure:
            continue
        record = by_key.pop((entry, structure), None)
        if not record or record[2] != rank[-1]:
            raise ValueError("unmatched loop snapshot winner or missing loop pool")
        order.append(record)
        row = db.execute(query, (generation, bundle["revision"], generation, record[2], EVIDENCE_BYTES)).fetchone()
        if not row or row[2] != entry:
            raise ValueError("missing loop winner membership or evidence budget exceeded")
        check.prefetch([row])
        original, data = check.read(row)
        q = data["qualification"]
        sig = [entry, structure, row[5], data["assignment"], data["prompt"], q["policy"]]
        if (structure != original or not q["eligible"] or held != q["held_out"] or target != data["target"]
                or prompt != data["prompt"]
                or rank != [-q["matched"], len(data["target"]), encode(data["assignment"]), row[0]]
                or hashlib.sha256(encode(sig).encode()).hexdigest() != record[3]):
            raise ValueError("incompatible loop witness binding")
    if next(members, None) is not None:
        raise ValueError("incomplete loop snapshot winner membership")
    if by_key or any(a != b for a, b in zip(records, (r for group in ordered.values() for r in group), strict=True)):
        raise ValueError("changed loop record order")
    return dict(policy=LOOP_POLICY, digest=digest.hexdigest(), **counts) if pool is not None else None


class HistoryUnavailable(ValueError):
    pass


def expand(rewrite, history):
    """Follow only content-addressed references from this archive's history."""
    seen = set()
    remaining = EVIDENCE_BYTES
    while rewrite and "history_ref" in rewrite:
        key = rewrite["history_ref"]
        if not isinstance(key, str):
            raise ValueError("invalid rewrite history reference")
        if key in seen:
            raise ValueError(f"cycle in rewrite history {key}")
        seen.add(key)
        row = history.execute("""SELECT CASE WHEN length(CAST(data AS BLOB))<=? THEN data END
                                 FROM rewrites WHERE id=?""", (remaining, key)).fetchone() if history else None
        if row is None:
            raise HistoryUnavailable(f"rewrite history {key}: missing key")
        if row[0] is None:
            raise ValueError("rewrite history exceeds cumulative evidence budget")
        remaining -= len(row[0])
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
