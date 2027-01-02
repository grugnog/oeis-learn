"""Independent expected variety values and exact period fixtures."""

import hashlib
import json
import math
import re

LEGACY = ("", "A"*64, "a"*63, "a"*65, "Ω", "e\u0301", "é", '\n"\\', "\U0001f701")
M = 1 << 15


def estimated_observer(period):
    """Construct an empty estimated period using the normal checkpoint reader."""
    from oeis_learn import _native, novelty

    return novelty.Novelty(dict(policy="observe", version=novelty.POLICY_VERSION,
                                template_period=period, template_method=novelty.ESTIMATOR,
                                template_variety=_native.TemplateVariety(period).snapshot()))


def import_templates(db, rows):
    """Transfer a small exact period through the staged reader and writer."""
    from contextlib import closing
    from oeis_learn import _native
    from oeis_learn.compact import publication_transaction

    with closing(_native.Store(":memory:")) as source, publication_transaction(db):
        source.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        source.executemany("INSERT INTO proposal_templates VALUES(?,?,?)", rows)
        ranges = _native.TemplateRanges(source, max(row[2] for row in rows))
        while ranges.read(8192)[0]:
            ranges.write(db)
        _native.verify_template_ranges(db, ranges.summary())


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
