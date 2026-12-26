"""Exact reference sets and synthetic streams, separate from production code."""

import hashlib
import json
import math
import random
import re
import struct

SEEDS = range(31000, 31100)
SIZES = (0, 1, 32, 100, 1000, 10000, 80000, 110000, 113500, 120000, 1000000)
LEGACY = ("", "A"*64, "a"*63, "a"*65, "Ω", "e\u0301", "é", '\n"\\', "\U0001f701")
mixes = {"unique": 1, "copies": 4, "skew": 10, "shuffled": 1}
M = 1 << 15


def draws(size, seed, mode):
    """The logical distinct set is fixed across all orders for each seed."""
    def key(ordinal):
        return hashlib.sha256(struct.pack(">II", seed, ordinal)).hexdigest()

    count = mixes[mode]
    order = range(size)
    if mode == "shuffled":
        order = list(order)
        random.Random(seed).shuffle(order)
    hot = key(0)
    for i in order:
        raw = key(i)
        yield raw
        for _ in range(count-1):
            yield hot if mode == "skew" else raw


def exact(stream):
    return len(set(stream))


def storage_key(text):
    if not isinstance(text, str):
        raise TypeError("expected template text")
    return bytes.fromhex(text) if re.fullmatch("[a-f0-9]{64}", text) else text


def compact_trial_schema(db):
    """Experiment only. Keep the exact writer's staging and committed reader contract."""
    if db.execute("SELECT 1 FROM proposal_templates LIMIT 1").fetchone():
        raise ValueError("need an empty trial archive")
    db.executescript("""
        DROP TABLE proposal_templates;
        CREATE TABLE trial_periods(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
        CREATE TABLE trial_members(
            period INTEGER REFERENCES trial_periods, key ANY NOT NULL,
            generation INTEGER NOT NULL, PRIMARY KEY(period,key)
        ) WITHOUT ROWID, STRICT;
        CREATE VIEW proposal_templates(period,digest,generation) AS
            SELECT p.name, CASE typeof(m.key) WHEN 'blob' THEN lower(hex(m.key)) ELSE m.key END, m.generation
              FROM trial_members m JOIN trial_periods p ON p.id=m.period;
        CREATE TRIGGER trial_promote INSTEAD OF INSERT ON proposal_templates BEGIN
            INSERT OR IGNORE INTO trial_periods(name) VALUES(NEW.period);
            INSERT OR IGNORE INTO trial_members
              SELECT id, CASE WHEN length(CAST(NEW.digest AS BLOB))=64 AND length(NEW.digest)=64
                              AND NEW.digest NOT GLOB '*[^0-9a-f]*'
                              THEN unhex(NEW.digest) ELSE NEW.digest END, NEW.generation
                FROM trial_periods WHERE name=NEW.period;
        END;
    """)


def bucket(text):
    """Independent mapping from the authenticated legacy key, including escaped text."""
    if not isinstance(text, str):
        raise TypeError("expected template text")
    if re.fullmatch("[a-f0-9]{64}", text):
        value = int(text[:16], 16)
    else:
        canonical = json.dumps(text, ensure_ascii=True).encode("ascii")
        value = int.from_bytes(hashlib.sha256(b"hll-v1/text\0" + canonical).digest()[:8], "big")
    high, low = divmod(value, 1 << 49)
    return high, 50-low.bit_length()


def registers(stream):
    state = bytearray(M)
    for key in stream:
        i, rank = bucket(key)
        state[i] = max(state[i], rank)
    return bytes(state)


def estimate(state):
    if len(state) != M or max(state) > 50:
        raise ValueError("invalid register array")
    empty = state.count(0)
    if empty >= 1024:
        return round(M * math.log(M/empty))
    # Sum in units of 2^-50 before the only conversion to binary64.
    denominator = sum(1 << (50-r) for r in state) / (1 << 50)
    return round((.7213 / (1 + 1.079/M)) * (M*M) / denominator)


def evaluate_cell(results, truth):
    """One (estimate, total encoded bytes) per frozen seed, including metadata."""
    if set(results) != set(SEEDS) or any(type(n) is not int or n < 0 or type(size) is not int or size <= 0
                                         for n, size in results.values()):
        return {"pass": False, "reason": "missing seed or invalid measurement"}
    errors = [abs(n-truth) for n, _ in results.values()]
    largest = max(n for _, n in results.values())
    within = sum(100*error <= 3*truth for error in errors)
    return {"pass": largest <= 65536 and within >= (95 if truth else 100),
            "within": within, "fraction": within / len(SEEDS), "largest_bytes": largest,
            "worst_absolute": max(errors), "worst_relative": max(errors)/truth if truth else None}
