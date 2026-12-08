"""Durable evidence for tiered audits, including unsuccessful frozen programs."""

import hashlib
import json
from collections import namedtuple

BANDS = ("20-99", "100-999", "1000-10001")
POLICY = "oeis-indexed-prefix/v1"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS qualification_audits(
       id TEXT PRIMARY KEY, generation INTEGER NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
       entry TEXT NOT NULL, structure TEXT NOT NULL, rule TEXT NOT NULL REFERENCES rules(id),
       wasm BLOB NOT NULL, payload TEXT NOT NULL, representative INTEGER NOT NULL CHECK(representative IN (0,1)))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS qualification_representatives
       ON qualification_audits(entry,structure) WHERE representative=1""",
    "CREATE INDEX IF NOT EXISTS qualification_generation ON qualification_audits(generation,entry)",
    "CREATE INDEX IF NOT EXISTS qualification_entry ON qualification_audits(entry,generation)",
    """CREATE TABLE IF NOT EXISTS qualification_manifests(
       generation INTEGER PRIMARY KEY REFERENCES generations(id) ON DELETE CASCADE, digest TEXT NOT NULL)""",
)

AuditRow = namedtuple("AuditRow", "id generation entry structure rule wasm payload representative")


def create(db):
    for statement in SCHEMA:
        db.execute(statement)


def band_for(count):
    if count < 20:
        return None
    if count < 100:
        return BANDS[0]
    return BANDS[1] if count < 1000 else BANDS[2]


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def identifier(entry, structure, rule, wasm, payload):
    fields = [entry, structure, rule, hashlib.sha256(wasm).hexdigest(), payload]
    return hashlib.sha256(encode(fields).encode()).hexdigest()


def membership_digest(previous, generation, identities):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for identity, representative in identities:
        digest.update(f"{identity}/{int(representative)}\n".encode())
    return digest.hexdigest()


def check_manifests(db, generation):
    previous = ""
    for number, recorded in db.execute(
        "SELECT generation,digest FROM qualification_manifests WHERE generation<=? ORDER BY generation",
        (generation,),
    ):
        keys = db.execute("SELECT id,representative FROM qualification_audits WHERE generation=? ORDER BY id",
                          (number,))
        previous = membership_digest(previous, number, keys)
        if previous != recorded:
            raise ValueError(f"qualification membership digest mismatch at generation {number}")
    if db.execute("""SELECT 1 FROM qualification_audits a LEFT JOIN qualification_manifests m USING(generation)
                     WHERE a.generation<=? AND m.generation IS NULL LIMIT 1""", (generation,)).fetchone():
        raise ValueError("missing qualification generation receipt")
    return previous


def validate(qualification, entry, revision, prompt):
    q = qualification
    n, executed, held = q["matched"], q["executed"], q["held_out"]
    indices = q["checked_indices"]
    if (q["policy"] != POLICY or q["entry"] != entry or q["revision"] != revision
            or any(type(v) is not int for v in (n, executed, held))
            or not 0 <= n <= executed <= 10001 or executed - n > 1
            or len(indices) != executed or q["band"] != band_for(n)
            or held != max(0, n - len(prompt))
            or indices[:min(executed, len(prompt))] != [i for i, _ in prompt[:executed]]):
        raise ValueError("incompatible qualification evidence")
    stop = q["stop_reason"]
    eligible = bool(q["band"] and held and stop in ("source_end", "cap"))
    if (type(q["eligible"]) is not bool or type(q["source_end"]) is not bool
            or eligible != q["eligible"] or (stop == "source_end") != q["source_end"]
            or (eligible and not q["source_id"]) or (stop == "cap" and n != 10001)):
        raise ValueError("incompatible qualification eligibility")
    failure = q["first_failure"]
    if (executed > n) != (failure is not None) or (failure is not None and failure["index"] != indices[-1]):
        raise ValueError("incompatible qualification failure position")


def read_record(row, revision):
    if identifier(row.entry, row.structure, row.rule, row.wasm, row.payload) != row.id:
        raise ValueError("archived qualification digest mismatch")
    payload = json.loads(row.payload)
    validate(payload["qualification"], row.entry, revision, payload["prompt"])
    if row.representative and not payload["qualification"]["eligible"]:
        raise ValueError("ineligible qualification representative")
    return payload


def rows(db, generation, entry=None):
    where = ["generation<=?"]
    args = [generation]
    if entry is not None:
        where.append("entry=?")
        args.append(entry)
    query = "SELECT * FROM qualification_audits WHERE " + " AND ".join(where) + " ORDER BY generation,rowid"
    return (AuditRow(*record) for record in db.execute(query, args))


def preference(payload, identity):
    """Rank distinct eligible bindings and keep the identity of their first receipt."""
    return (-payload["qualification"]["matched"], len(payload["target"]),
            tuple(payload["assignment"]), identity)


def report(payload, entry, structure, representative):
    return dict(entry=entry, structure=structure, assignment=payload["assignment"],
                threshold_observations=payload.get("threshold_observations", []),
                qualification=payload["qualification"],
                representative=bool(representative))
