"""Independent serial reference for fixture catalogs. Share only the WASM runtime."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from oeis_learn import _native


class _Conflict(ValueError):
    """An original or projection disagrees with its receipt."""


def _integer(text):
    if not re.fullmatch(r"[+-]?[0-9]+", text):
        raise _Conflict("malformed integer")
    # A catalog integer may exceed Python's decimal string conversion limit.
    return int(Decimal(text))


def _text(n):
    return str(Decimal(n))


def _pairs(stream):
    for line in stream:
        fields = line.decode("utf-8").partition("#")[0].split()
        if fields:
            if len(fields) != 2:
                raise _Conflict("unpaired b-file term")
            yield _integer(fields[0]), _integer(fields[1])


def _split(terms):
    # The historical split uses positions at or after the main entry's offset.
    return terms[:min(20, len(terms) // 2)]


@dataclass
class _Source:
    offset: int
    count: int
    projection: list[tuple[int, int]]
    path: Path | None
    source_id: str
    main: list[tuple[int, int]]

    @classmethod
    def load(cls, root, row):
        record = json.loads(row["result"])
        if (row["error"] or record["aid"] != row["aid"] or record["status"] != "PROCESSED"
                or record.get("conflict") is not None):
            raise _Conflict("unusable inventory row")
        offset = json.loads(row["metadata"])["offset"]
        projected = [
            (_integer(i), _integer(v))
            for i, v in zip(record["indices"], record["values"], strict=True)
        ]
        digest = hashlib.sha256()
        previous = offset - 1
        for i, v in projected:
            if i <= previous:
                raise _Conflict("unordered projection")
            digest.update(f"{_text(i)} {_text(v)}\n".encode())
            previous = i
        if "sha256:" + digest.hexdigest() != record["projections"]["terms"]["sha256"]:
            raise _Conflict("invalid projection receipt")
        count = record["available_terms"]
        if count < len(projected):
            raise _Conflict("inconsistent pair count")
        if record["bfile"] is None:
            if record["raw_path"] or "no_bfile_main_terms_only" not in record["reasons"]:
                raise _Conflict("unproven main-only source")
            main = [(offset + k, _integer(v)) for k, v in enumerate(json.loads(row["main_terms"]))]
            return cls(offset, count, projected, None, "git:" + row["entry_oid"], main)
        path = (root / record["raw_path"]).resolve()
        if not path.is_relative_to(root):
            raise _Conflict("original outside catalog")
        return cls(offset, count, projected, path, "sha256:" + record["bfile"]["oid"], [])

    def _validate(self, pairs):
        # Check the whole file before trusting even the first failure. Retain
        # only the projection and enough post-offset terms to recover the split.
        needed = dict(self.projection)
        head = []
        previous = None
        size = 0
        for size, (index, value) in enumerate(pairs, 1):
            if previous is not None and index <= previous:
                raise _Conflict("unordered original")
            previous = index
            if index in needed and needed.pop(index) != value:
                raise _Conflict("conflicting value")
            if index >= self.offset and len(head) < 40:
                head.append((index, value))
        if needed or size != self.count:
            raise _Conflict("missing projected positions or incorrect source count")
        return _split(head)

    @contextmanager
    def authenticated(self):
        if self.path is None:
            yield self._validate(self.main), self.main
        else:
            with self.path.open("rb") as original:
                if "sha256:" + hashlib.file_digest(original, "sha256").hexdigest() != self.source_id:
                    raise _Conflict("changed original")
                original.seek(0)
                visible = self._validate(_pairs(original))
                original.seek(0)
                yield visible, _pairs(original)

    def prompt(self):
        # Short, sparse projections can omit terms needed to fix the prompt.
        if self.path is None or len(self.projection) < 100 and self.count > len(self.projection):
            with self.authenticated() as (visible, _):
                return visible
        return _split(self.projection)


def _score(pairs, answers):
    outcomes, mask, errors = [], [], []
    for (_, expected), answer in zip(pairs, answers, strict=True):
        status = answer["outcome"]
        actual = _integer(answer["value"]) if status == "value" else None
        outcomes.append(status)
        mask.append(expected == actual)
        error = Fraction(1) if actual is None else Fraction(abs(expected - actual), max(1, abs(expected)))
        errors.append(min(error, Fraction(1)))
    mean = sum(errors) / len(errors)
    return dict(
        match_mask=mask, exact=sum(mask), errors=list(map(float, errors)), mean_error=float(mean),
        error_ratio=[format(mean.numerator, "x"), format(mean.denominator, "x")],
        failures=dict(Counter(outcome for outcome in outcomes if outcome != "value")),
        outcomes=outcomes,
    )


def _check(source, prompt, execute):
    matched = held_out = executed = 0
    failure = unresolved = None
    visible = {i for i, _ in prompt}
    reason = "source_limited" if source.path is None else "source_end"
    try:
        with source.authenticated() as (confirmed, pairs):
            if confirmed != prompt:
                raise _Conflict("original disagrees with fixed split")
            for ordinal, (index, expected) in enumerate(pairs):
                answer, = execute([_text(index)])
                executed += 1
                status = answer["outcome"]
                if status == "value" and answer["value"] == _text(expected):
                    matched += 1
                    held_out += index not in visible
                    continue
                reason = "mismatch" if status == "value" else status
                if status in {"value", "invalid_operation"}:
                    failure = dict(
                        ordinal=ordinal, index=_text(index), expected=_text(expected),
                        actual=answer["value"], error=None if status == "value" else status,
                    )
                else:
                    unresolved = ordinal
                break
    except OSError:
        reason, unresolved = "source_unavailable", matched
    except (_Conflict, UnicodeDecodeError):
        reason, unresolved = "source_conflict", matched
    eligible = reason == "source_end" and matched == source.count and matched >= 20 and held_out >= 1
    return dict(
        source_id=source.source_id, matched=matched, held_out=held_out, executed=executed,
        stop_reason=reason, source_end=reason == "source_end", first_failure=failure,
        first_unresolved=unresolved, eligible=eligible, weight=held_out / (held_out + 80) if eligible else 0,
    )


def evaluate(root, executable, origins=(), *, guest=None):
    """Evaluate every prompt, then replay each survivor independently from ordinal zero.

    Accept the exact frozen package as JSON or a decoded object. Origin scores
    are keyed by entry, so repeated proposals share the same expected score.
    No source-only observation is exposed outside the checks mapping.
    """
    root = Path(root).resolve()
    package = executable if isinstance(executable, str) else json.dumps(executable)
    guest = _native.guest_bytes() if guest is None else guest
    origins = set(origins)

    def execute(indices):
        answers = json.loads(_native.execute_frozen(package, guest, indices))
        if [answer["index"] for answer in answers] != indices:
            raise AssertionError("missing or misaligned guest result")
        return answers

    result = dict(origins={}, excluded=[], unresolved=[], unavailable=[], survivors=[], checks={})
    sources = {}
    with closing(sqlite3.connect((root / "inventory.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for row in db.execute("SELECT e.*, p.result FROM entries e LEFT JOIN processed p USING(aid) ORDER BY aid"):
            aid = row["aid"]
            try:
                source = _Source.load(root, row)
                prompt = source.prompt()
                if not prompt:
                    raise _Conflict("insufficient terms")
            except (OSError, TypeError, ValueError, KeyError):
                result["unavailable"].append(aid)
                continue
            answers = execute([_text(i) for i, _ in prompt])
            score = _score(prompt, answers)
            if aid in origins:
                result["origins"][aid] = score
            if score["exact"] == len(prompt):
                result["survivors"].append(aid)
                sources[aid] = source, prompt
            elif any(not hit and outcome in {"value", "invalid_operation"}
                     for hit, outcome in zip(score["match_mask"], score["outcomes"])):
                result["excluded"].append(aid)
            else:
                result["unresolved"].append(aid)

    for aid, (source, prompt) in sources.items():
        result["checks"][aid] = _check(source, prompt, execute)
    return result


def coordinator_inputs(directory, case):
    """Pinned successful fits, including an origin miss and a decisive late sibling."""
    from fixtures.catalog import fixture_catalog
    from fixtures.admission import proposal

    sizes = {"wide": (1000, 24), "small": (96, 24), "tail": (8, 1024), "mixed": (96, 24)}
    n, length = sizes[case]
    rows = {"A000001": [(k, k + (k == 3)) for k in range(24)]}
    requests = []
    for i in range(1, n + 1):
        shift = 0 if case == "wide" else i
        count = 1024 if case == "mixed" and i > 88 else length
        rows[f"A{i+1:06}"] = [(k, k + shift + (k == count - 1 and i % 4 == 0))
                               for k in range(count)]
        if shift:
            requests.append(proposal(i, "(program (return (add $index (param.get p0))))", [str(i)]))
    if case == "mixed":
        rows.update({f"A{1000+i:06}": [(k, k + (k == 23 and i % 4 == 0)) for k in range(24)]
                     for i in range(1000)})
        rows["A003000"] = [(k, k + (k == 11361)) for k in range(11362)]
        rows["A003001"] = [(k, k) for k in range(-50, 100, 3)]
        requests += [proposal(97), proposal(98), proposal(99, "(program (return (add $index (int 0))))")]
    if case == "wide":
        requests.append(proposal())
    for req in requests:
        req.update(run="replay", model_version=12, policy="standard", rng_ref="seed/8/" + str(req["cursor"]))
    return fixture_catalog(directory)(rows), requests
