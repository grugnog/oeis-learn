"""Verified representatives and generation-scoped archive reads."""
import hashlib
import json
import sqlite3
from pathlib import Path
from . import _native

FORMAT = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS generations(id INTEGER PRIMARY KEY,format INTEGER NOT NULL,bundle TEXT,digest TEXT,summary TEXT);
CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY,bytes BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,guest TEXT NOT NULL REFERENCES guests(id),payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS discoveries(
 revision TEXT NOT NULL,entry TEXT NOT NULL,structure TEXT NOT NULL,
 generation INTEGER NOT NULL REFERENCES generations(id),wasm BLOB NOT NULL,literals TEXT NOT NULL,
 rule TEXT NOT NULL REFERENCES rules(id),checked TEXT NOT NULL,kind TEXT NOT NULL,
 reserved INTEGER NOT NULL,prompt TEXT NOT NULL,target TEXT NOT NULL,
 PRIMARY KEY(revision,entry,structure));
CREATE INDEX IF NOT EXISTS discovery_generation ON discoveries(generation);
"""


def open_reader(state):
    path = Path(state) / "archive.sqlite"
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def latest(db):
    return db.execute("SELECT id,summary FROM generations WHERE summary IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()


def saved_status(state):
    if not (Path(state) / "archive.sqlite").exists():
        return {"save_generation": None}
    with open_reader(state) as db:
        db.execute("BEGIN")
        row = latest(db)
        return json.loads(row[1]) if row else {"save_generation": None}


def replay(catalog, state, entry):
    reader = _native.CatalogReader(str(catalog))
    with open_reader(state) as db:
        db.execute("BEGIN")
        gen = latest(db)
        if not gen:
            raise ValueError("no saved generation")
        rows = db.execute("""SELECT revision,structure,wasm,literals,r.payload,g.bytes,checked,kind
            FROM discoveries d JOIN rules r ON r.id=d.rule JOIN guests g ON r.guest=g.id
            WHERE entry=? AND generation<=? ORDER BY structure""", (entry,gen[0]))
        results = []
        for revision, structure, wasm, literals, rules, guest, checked, kind in rows:
            package = dict(wasm=list(wasm), literals=json.loads(literals), rules=json.loads(rules))
            try:
                result = json.loads(reader.replay(entry,revision,json.dumps(package),guest))
                if result["checked_indices"] != json.loads(checked) or result["kind"] != kind:
                    result["outcome"] = "mismatch"
            except ValueError as exc:
                result = dict(outcome="unavailable", detail=str(exc), checked_indices=json.loads(checked), kind=kind)
            results.append(dict(structure=structure, **result))
        if not results:
            raise ValueError("no saved discovery for " + entry)
        return results


class Archive:
    def __init__(self, state, revision):
        self.root = Path(state)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "archive.sqlite")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO info VALUES ('revision',?)", (revision,))
        if self.db.execute("SELECT value FROM info WHERE key='revision'").fetchone()[0] != revision:
            raise ValueError("catalog revision mismatch")
        self.revision = revision
        self.examples = {}
        self.pending = {}
        row = latest(self.db)
        self.generation = row[0] if row else 0
        for entry, structure, prompt, target, reserved in self.db.execute(
                "SELECT entry,structure,prompt,target,reserved FROM discoveries WHERE generation<=?", (self.generation,)):
            self.examples.setdefault(entry, {})[structure] = (json.loads(prompt),json.loads(target),reserved)

    def accept(self, d):
        examples = self.examples.setdefault(d["entry"], {})
        if d["structure"] in examples:
            return False
        examples[d["structure"]] = (d["prompt"],d["target"],d["reserved_count"])
        self.pending[d["entry"],d["structure"]] = d
        return True

    def insert_pending(self, generation):
        if not self.pending:
            return
        guest = _native.guest_bytes()
        guest_id = hashlib.sha256(guest).hexdigest()
        self.db.execute("INSERT OR IGNORE INTO guests VALUES (?,?)", (guest_id,guest))
        records = []
        for d in self.pending.values():
            exe = d["executable"]
            rule = json.dumps(exe["rules"],sort_keys=True)
            key = hashlib.sha256((guest_id+rule).encode()).hexdigest()
            self.db.execute("INSERT OR IGNORE INTO rules VALUES (?,?,?)",(key,guest_id,rule))
            records.append((d["revision"],d["entry"],d["structure"],generation,bytes(exe["wasm"]),
                            json.dumps(exe["literals"]),key,json.dumps(d["checked_indices"]),d["kind"],
                            d["reserved_count"],json.dumps(d["prompt"]),json.dumps(d["target"])))
        self.db.executemany("INSERT INTO discoveries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",records)

    def publish(self, summary):
        n = self.generation + 1
        with self.db:
            self.db.execute("INSERT INTO generations VALUES (?,?,NULL,NULL,?)",(n,FORMAT,json.dumps(dict(summary,save_generation=n))))
            self.insert_pending(n)
        self.pending.clear()
        self.generation = n

    def close(self):
        self.db.close()
