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


def estimated_observer(period):
    """Construct an empty estimated period using the normal checkpoint reader."""
    from oeis_learn import _native, novelty

    return novelty.Novelty(dict(policy="observe", version=novelty.POLICY_VERSION,
                                template_period=period, template_method=novelty.ESTIMATOR,
                                template_variety=_native.TemplateVariety(period).snapshot()))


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


def accuracy_run(seed, *, sizes=SIZES):
    """Exercise the installed observer on every draw, including all duplicate calls."""
    from oeis_learn import _native, novelty
    from oeis_learn.tested import encode

    period = hashlib.sha256(struct.pack(">I", seed)).hexdigest()[:32]
    live = {name: _native.TemplateVariety(period) for name in mixes if name != "shuffled"}
    keys, state, rows = [], bytearray(M), []
    for size in sizes:
        for ordinal in range(len(keys), size):
            key = hashlib.sha256(struct.pack(">II", seed, ordinal)).hexdigest()
            keys.append(key)
            word = int(key[:16], 16)
            index, rest = divmod(word, 1 << 49)
            state[index] = max(state[index], 50 - rest.bit_length())
            live["unique"].observe(key)
            for _ in range(4):
                live["copies"].observe(key)
            live["skew"].observe(key)
            for _ in range(9):
                live["skew"].observe(keys[0])
        if len(set(keys)) != size:
            raise ValueError("wrong distinct input count")
        shuffled = _native.TemplateVariety(period)
        random_order = keys.copy()
        random.Random(seed).shuffle(random_order)
        for key in random_order:
            shuffled.observe(key)
        del random_order
        expected = estimate(state)
        for mode, observer in (*live.items(), ("shuffled", shuffled)):
            blob = observer.snapshot()
            metadata = dict(template_method=novelty.ESTIMATOR, template_period=period,
                            variety=novelty.estimate_metadata(period), estimated_canonical_submissions=expected)
            restored = _native.TemplateVariety(period, blob)
            if (observer.estimate() != expected or restored.estimate() != expected
                    or blob[-32-M:-32] != state or restored.snapshot() != blob):
                raise ValueError("wrong estimated variety or serialized state")
            rows.append(dict(seed=seed, count=size, mode=mode, estimate=expected,
                             bytes=len(blob)+len(encode(metadata)), observations=size*mixes[mode]))
    return rows


def confirm_stream(destination):
    """Generate independent submissions once with a fresh seed, then replay their keys."""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from fixtures.storage_replay import variety_trial
    from oeis_learn import _native

    capture = destination / "observer-inputs.json"
    with TemporaryDirectory(dir=destination) as tmp:
        result = variety_trial(Path(tmp), "exact", 96, 0, seed=48023, recording=capture)
    frozen = json.loads(capture.read_bytes())
    period = frozen["period"]
    keys = frozen["keys"]
    if len(keys) != result["submitted"] or not 0 < len(set(keys)) < len(keys):
        raise ValueError("missing or unrepeated draw")
    observer = _native.TemplateVariety(period)
    members = set(frozen["initial"])
    for key in frozen["initial"]:
        observer.observe(key)
    for i, key in enumerate(keys, 1):
        observer.observe(key)
        members.add(key)
        if i in (len(keys) // 2, len(keys)):
            blob = observer.snapshot()
            observer = _native.TemplateVariety(period, blob)
            expected = registers(members)
            if blob[-32-M:-32] != expected or observer.estimate() != estimate(expected):
                raise ValueError("recorded stream observer differs after restart")
    if len(members) != result["distinct"]:
        raise ValueError("recording differs from saved exact membership")
    return dict(seed=48023, submitted=len(keys), initial=len(frozen["initial"]), unique_draws=len(set(keys)),
                failures=result["failures"], steps=result["steps"], retained=len(members),
                estimate=observer.estimate(), revision=_native.build_revision())


if __name__ == "__main__":
    import argparse
    from concurrent.futures import ProcessPoolExecutor
    from pathlib import Path
    from scripts.compare_storage import variety_accuracy

    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--confirm", action="store_true", help="record and check actual independent draws")
    args = parser.parse_args()
    destination = args.destination
    destination.mkdir(mode=0o700)
    if args.confirm:
        print(json.dumps(confirm_stream(destination)))
        raise SystemExit
    raw = destination / "variety-seeds.jsonl"
    with raw.open("x") as stream, ProcessPoolExecutor(max_workers=3) as executor:
        for observations in executor.map(accuracy_run, SEEDS):
            for item in observations:
                print(json.dumps(item), file=stream)
            stream.flush()
    print(json.dumps(variety_accuracy(raw), indent=2))
