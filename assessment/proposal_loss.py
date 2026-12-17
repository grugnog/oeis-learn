"""Offline paired checks for loss of variation. Never consume trainer state."""
import json
import random
import re
from collections import Counter, defaultdict
from functools import lru_cache
from time import perf_counter

from oeis_learn import _native, qualification
from oeis_learn.rewrite import review

LEAF = re.compile(r"\(program \(return (?:\$index|\(int -?\d+\)|\(param.get p\d+\))\)\)")
LOCAL = re.compile(r"\(local [^)]*\) ")


@lru_cache(65536)
def normalized(source, binding=None):
    row = json.loads(_native.normalize(source, _native.REWRITE_RULES, binding))
    return row["structure"], row["assignment"], tuple(row["slot_map"]), row["trace"]


def classify(parent, child, bindings=None):
    if child is None:
        return "invalid"
    left, right = (None, None) if bindings is None else map(tuple, bindings)
    if parent == child and left == right:
        return "unchanged"
    result, assignment, slots, trace = normalized(child, right)
    if parent is None:
        if LEAF.fullmatch(child):
            return "simple"
        if LEAF.fullmatch(LOCAL.sub("", child)):
            return "declarations"
        if LEAF.fullmatch(result):
            return "collapsed"
    else:
        old, prior, old_slots, _ = normalized(parent, left)
        if result == old:
            if bindings is not None and prior != assignment:
                return "different_fit"
            if bindings is None and slots != old_slots:
                return "remapped"
            return "reverted"
    return "partial" if trace else "retained"


def concentration(rows):
    outputs = defaultdict(set)
    for source in rows:
        outputs[normalized(source)[0]].add(source)
    raw = len(set(rows))
    extra = raw - len(outputs)
    counts = Counter(normalized(s)[0] for s in rows)
    return dict(attempts=len(rows), raw=raw, normalized=len(outputs), extra=extra,
                rate=extra / len(rows) if rows else None,
                top=[(key, n, len(outputs[key])) for key, n in counts.most_common(4)])


def edits(panel, seed):
    """Panel rows are entry, source, visible length. Transfer uses a rotated donor."""
    results = {}
    for mode in ("expression", "stateful", "refit", "transfer"):
        stream = random.Random(seed)
        eligible = [row for row in panel if mode != "refit" or "param.get" in row[1]]
        if mode == "transfer":
            eligible = [(a[0], b[1], a[2]) for a, b in zip(panel, panel[1:] + panel[:1])
                        if a[0] != b[0]]
        requests = [(s, n, stream.getrandbits(64), mode == "refit") for _, s, n in eligible]
        indices = list(range(len(requests))) if mode == "stateful" else []
        changes = _native.edits(requests, indices, [])
        counts = Counter(attempts=len(requests))
        for (source, n, _, _), edit in zip(requests, changes, strict=True):
            child, subset = edit or (None, None)
            outcome = classify(source, child)
            counts[outcome] += 1
            if child and source != child:
                counts["changed"] += 1
                if normalized(source)[0] == normalized(child)[0]:
                    counts["same_shape"] += 1
                    if subset == list(range(n)) and "param.get" not in source + child:
                        counts["same_ground_shape"] += 1
            if subset is not None and subset != list(range(n)):
                counts["subset"] += 1
        results[mode] = dict(counts)
    return results


def draw_requests(seed, count):
    rng = random.Random(seed)
    return [(min(128, 4 + int(rng.expovariate(1/16))), rng.getrandbits(64)) for _ in range(count)]


def paired(reader, entries, seed, draws=128):
    """Same candidate slots. One redraw for a repeated form within an exact opportunity."""
    jobs = [(entry, draw_requests(seed + i, draws)) for i, entry in enumerate(entries)]
    results = {}
    guest = bytes(_native.guest_bytes())
    for arm in (("ordinary", "redraw") if seed % 2 else ("redraw", "ordinary")):
        normalized.cache_clear()
        rng = random.Random(seed ^ 0xDF981)
        counts = Counter()
        entries_solved, programs, fits, variants = set(), set(), set(), defaultdict(set)
        begin = perf_counter()
        for entry, requests in jobs:
            prompt = json.loads(reader.prompt(entry))
            raw = _native.draws(requests)
            counts.update(attempts=len(raw), generated=len(raw))
            if arm == "redraw":
                seen = set()
                for i, ((budget, _), source) in enumerate(zip(requests, raw, strict=True)):
                    key = budget, normalized(source)[0]
                    if key in seen:
                        proposal, = _native.draws([(budget, rng.getrandbits(64))])
                        counts["generated"] += 1
                        other = budget, normalized(proposal)[0]
                        if other not in seen:
                            counts["replaced"] += 1
                            raw[i], key = proposal, other
                    seen.add(key)
            batch = [(s, prompt["terms"]) for s in raw]
            fitted = json.loads(_native.fit_batch(batch, False))
            for fit in fitted:
                counts[fit["outcome"]] += 1
                if fit["outcome"] != "fitted":
                    continue
                source, args = fit["structure"], fit["assignment"]
                key = entry, normalized(source)[0]
                variants[key].add(tuple(args))
                fits.add((entry, fit["ground"]))
                (_, visible), = json.loads(_native.visible_batch([(fit["ground"], prompt["terms"])],
                                                                 perfect_only=True))
                if not all(visible["match_mask"]):
                    continue
                counts["visible_exact"] += 1
                checked = review(reader, prompt, source, args,
                                 json.loads(_native.frozen_package(source, args)), guest)
                q = checked["qualification"]
                if qualification.active_eligible(q):
                    programs.add((entry, checked["structure"], tuple(checked["assignment"])))
                    entries_solved.add(entry)
                else:
                    counts["failed_verification"] += 1
        results[arm] = dict(counts, seconds=perf_counter() - begin, verified=len(programs),
                            entries=len(entries_solved), unique_fits=len(fits),
                            multiple_bindings=sum(len(v) > 1 for v in variants.values()))
    return results
