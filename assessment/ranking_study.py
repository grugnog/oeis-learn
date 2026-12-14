"""CPU-only extract study. Descriptive scores never count as forecasts."""
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import math
import sqlite3
import statistics

from oeis_learn import _native, catalog_build, listing, qualification
from oeis_learn.listing import index_hash, magnitude
from . import study


def aligned(audit, record):
    n = audit["matched"]
    if (not n or (audit["entry"], n, audit["index_hash"]) !=
            (record["entry"], record["matched_target"], record["matched_index_hash"])):
        return None
    for key in ("long_", ""):
        indices = record.get(key + "indices", [])[:n]
        values = record.get(key + "values", [])[:n]
        if len(indices) == n and index_hash(indices) != audit["index_hash"]:
            return None
        if len(values) == len(indices) == n:
            return dict(source="recomputed", magnitude_bits=magnitude(values), array=key+"values")
    bits = record.get("magnitude_bits")
    if bits is not None and math.isfinite(bits) and bits >= n:
        return dict(source="supplied", magnitude_bits=bits)
    return None


def reference_keywords(records):
    """Independent metadata parser for the SQL selection."""
    sets = []
    for words in records:
        if (isinstance(words, list) and words and
                all(isinstance(w, str) and w.strip().isascii() and w.strip().isalpha() for w in words)):
            sets.append({w.strip().lower() for w in words})
    if sets and any(s != sets[0] for s in sets):
        return "conflicting", None
    if not sets or len(sets) != len(records):
        return "unknown", None
    return "known", sets[0]


def pinned_inventory(path, revision):
    reader = _native.CatalogReader(str(path))
    if reader.revision != revision:
        raise ValueError("catalog revision mismatch")
    totals = Counter(known=0, unknown=0, conflicting=0)
    with closing(sqlite3.connect((path / "inventory.sqlite").resolve().as_uri()+"?mode=ro", uri=True)) as db:
        for aid, raw, processed in db.execute("""
                SELECT aid,metadata,result FROM entries LEFT JOIN processed USING(aid)"""):
            def meta(text):
                try:
                    return json.loads(text or "null")
                except ValueError:
                    return None
            source, extra = meta(raw), meta(processed)
            records = [source.get("keywords") if isinstance(source, dict) else None]
            if isinstance(extra, dict) and isinstance(extra.get("metadata"), dict) and "keywords" in extra["metadata"]:
                records.append(extra["metadata"]["keywords"])
            status, words = reference_keywords(records)
            if (status, words) != catalog_build.pinned_keywords(reader, aid):
                raise ValueError(f"keyword mismatch for {aid}")
            totals[status] += 1
    return reader, totals


def audit_stream(root):
    for part in range(1, 16):
        for row in study.records(root / f"04-programs-{part:03}.zip"):
            yield row["data"]


def compare_selection(db, choices, scope):
    # Independently rejoin by the full alignment key and reduce with SQL windows.
    reports = {}
    for kind, partition in [("programs", "aid,pid"), ("sequences", "aid")]:
        rows = db.execute(f"""
            WITH candidates AS (
                SELECT aid,pid,audit,m.bits/a.cost ratio,
                       row_number() over (partition by {partition}
                           order by m.bits/a.cost desc,pid,audit) pos
                FROM audits a JOIN metadata m USING(aid,n,digest)
                WHERE m.{scope}=0 AND m.bits>=a.cost)
            SELECT aid,pid,audit FROM candidates WHERE pos=1 ORDER BY ratio DESC,aid,pid,audit""").fetchall()
        selected = sorted(choices[kind].values(), key=lambda r: listing.rank_key(r, "ratio"))
        keys = [(r["entry"], r["program_id"], r["audit_id"]) for r in selected]
        if keys != rows:
            raise ValueError(f"{kind} support differs from independent {scope} selection")
        reports[kind] = dict(count=len(keys), first_ten=keys[:10],
                             ordered_sha256=hashlib.sha256(json.dumps(keys).encode()).hexdigest())
    return reports


def scan(root, db, catalog=None, revision=None):
    pinned, inventory = pinned_inventory(catalog, revision) if catalog else (None, None)
    records = {r["data"]["entry"]: r["data"] for r in study.records(root / "03-catalog-001.zip")}
    windows, keywords, statuses = {}, {}, Counter()
    db.executescript("""
        CREATE TABLE metadata(aid TEXT PRIMARY KEY,n,digest,bits REAL,extract,pinned);
        CREATE TABLE audits(aid,n,digest,pid,audit,cost);
    """)
    for aid, rec in records.items():
        n, digest = rec["matched_target"], rec["matched_index_hash"]
        info = aligned(dict(entry=aid, matched=n, index_hash=digest), rec)
        if info:
            windows[aid, n, digest] = info
        words = catalog_build.keyword_set(rec.get("keywords"))
        status, ref = reference_keywords([rec.get("keywords")])
        if words != ref:
            raise ValueError("extract keyword disagreement")
        statuses[status] += 1
        keywords[aid] = dict(extract=words)
        if pinned:
            keywords[aid]["pinned"] = catalog_build.pinned_keywords(pinned, aid)[1]
        pinned_words = keywords[aid].get("pinned")
        db.execute("INSERT INTO metadata VALUES(?,?,?,?,?,?)",
                   (aid, n, digest, info and info["magnitude_bits"],
                    None if ref is None else int("easy" in ref),
                    None if pinned_words is None else int("easy" in pinned_words)))

    @lru_cache(maxsize=32768)
    def cost(structure, assignment):
        return _native.program_bits(structure, list(assignment))

    full, extensions, tiers, long_ids = set(), set(), {}, set()
    best, coverage, missing = {}, Counter(), Counter()
    choices = {k: dict(programs={}, sequences={}) for k in (["extract", "pinned"] if pinned else ["extract"])}
    for a in audit_stream(root):
        aid, n, digest = a["entry"], a["matched"], a["index_hash"]
        full.add(aid)
        if a.get("possible_extension") is not None:
            extensions.add(aid)
        if a["qualified"]:
            if qualification.band_for(n) != a["tier"]:
                raise ValueError("inconsistent qualified tier")
            tiers[aid] = max(n, tiers.get(aid, 0))
        info = windows.get((aid, n, digest))
        long = a["qualified"] and n >= 1000
        bits = cost(a["structure"], tuple(a["assignment"])) if info else None
        if long:
            db.execute("INSERT INTO audits VALUES(?,?,?,?,?,?)",
                       (aid, n, digest, a["program_id"], a["audit_id"], bits))
        if not info:
            coverage["unscored"] += 1
            record = records.get(aid, {})
            if record.get("matched_target") != n:
                missing["missing_or_different_count"] += 1
            elif record.get("matched_index_hash") != digest:
                missing["different_indices"] += 1
            else:
                missing["missing_or_unverifiable_magnitude"] += 1
            continue
        coverage[info["source"]] += 1
        pid, audit = a["program_id"], a["audit_id"]
        row = dict(entry=aid, program_id=pid, audit_id=audit, matched=n, source=info["source"],
                   index_hash=digest, **listing.metrics(info["magnitude_bits"], bits))
        if aid not in best or listing.rank_key(row, "ratio") < listing.rank_key(best[aid], "ratio"):
            best[aid] = row
        if not long:
            continue
        long_ids.add(aid)
        for scope, selections in choices.items():
            if row["ratio"] < 1 or not listing.keywords_pass(keywords[aid][scope], set(), {"easy"}):
                continue
            for kind, key in (("programs", (aid, pid)), ("sequences", aid)):
                group = selections[kind]
                if key not in group or listing.rank_key(row, "ratio") < listing.rank_key(group[key], "ratio"):
                    group[key] = row

    totals = dict(full_match=len(full), possible_extension=len(extensions), qualified=len(tiers),
                  tiers=Counter(map(qualification.band_for, tiers.values())))
    non_easy = sorted(k for k in long_ids if keywords[k]["extract"] is not None
                      and "easy" not in keywords[k]["extract"])
    arrays = sum("long_values" in records[k] for k in long_ids)
    if (totals != dict(full_match=7014, possible_extension=6325, qualified=5086,
                       tiers=dict(zip(qualification.BANDS, [72, 1233, 3781])))
            or len(long_ids) != 140 or arrays != 46 or non_easy != ["A184628", "A265081"]):
        raise ValueError(f"G52 mismatch: {totals}, {len(long_ids)}, {arrays}, {non_easy}")
    result = dict(categories=totals, cost_version=_native.COST_VERSION, audit_coverage=coverage,
                  unscored_reasons=missing, aligned_ids=Counter(r["source"] for r in best.values()),
                  query=dict(qualified=True, tier="1000-10001", exclude_keyword="easy",
                             min_ratio=1, rank="ratio", limit=10),
                  extract_keywords={k: statuses[k] for k in ("known", "unknown", "conflicting")},
                  pinned_inventory=inventory, aligned_long=len(long_ids), long_arrays=arrays,
                  long_non_easy=non_easy, long_unknown=sum(keywords[k]["extract"] is None for k in long_ids),
                  selection={scope: compare_selection(db, query, scope) for scope, query in choices.items()})
    return result, records, full, best, long_ids


def signed_bits(x):
    # Sign followed by gamma(abs(x)+1).
    return 2 * (abs(x) + 1).bit_length()


def differences(values):
    return [b - a for a, b in zip(values, values[1:])]


def controls(values):
    """Two selector bits. Predict in observation order on the shared schedule."""
    if len(values) < 2:
        raise ValueError("need at least two terms")
    start, slope = values[0], values[1]-values[0]
    constant = 2 + signed_bits(start) + sum(signed_bits(v-start) for v in values[1:])
    affine = 2 + signed_bits(start) + signed_bits(slope) + sum(
        signed_bits(v-start-i*slope) for i, v in enumerate(values[2:], 2))
    # Two order bits select orders 1..3. Initial differences and subsequent
    # innovations reconstruct every term by repeated summation.
    initial, costs, delta = 4, [], values
    for order in range(1, min(4, len(values))):
        initial += signed_bits(delta[0])
        delta = differences(delta)
        costs.append((initial + sum(map(signed_bits, delta)), order))
    difference, order = min(costs)
    return dict(constant=constant, affine=affine, difference=difference, order=order,
                growth=(math.log2(abs(values[-1])+2)-math.log2(abs(start)+2))/(len(values)-1),
                repetition=1-len(set(values))/len(values))


BASELINES = ("constant", "affine", "difference")


def comparison(records, full, best, long_ids):
    named = {"A083462", "A275611", *(f"A{i:06}" for i in range(4947, 4975))}
    examples, strata = {}, defaultdict(list)
    for aid in sorted(set(best) | named | long_ids):
        rec, witness = records.get(aid, {}), best.get(aid)
        raw = rec.get("long_values") or rec.get("values", [])
        if witness:
            raw = raw[:witness["matched"]]
        values = [int(Decimal(x)) for x in raw]
        if aid in named or aid in long_ids:
            example = examples[aid] = dict(audit="missing" if aid not in full else
                                           "unaligned" if not witness else "aligned",
                                           terms=len(values), best=witness)
            if len(values) >= 2:
                example["controls"] = controls(values)
        if not witness or len(values) != witness["matched"] or witness["source"] != "recomputed":
            continue
        for length in (4, 9, 20, 34, 100, 1000, 10000):
            if length > len(values):
                break
            c = controls(values[:length])
            growth = "fast" if c["growth"] >= 0.25 else "slow"
            repeats = "repeated" if c["repetition"] >= 0.5 else "distinct"
            cost = witness["program_bits"]
            strata[f"{length}/{growth}/{repeats}"].append(
                dict(proxy_savings=magnitude(values[:length])-cost,
                     **{b: c[b]-cost for b in BASELINES}))
    examples["A004947"]["limit"] = "34 terms supplied. The reported 322n divergence at index 161 is unobserved."
    return dict(examples=examples, missing_named=sorted(named-full),
                median_bit_gains={key: dict(ids=len(rows), **{
                    col: statistics.median(r[col] for r in rows) for col in rows[0]})
                    for key, rows in sorted(strata.items())})


def forecasts(prefix, horizon):
    order = controls(prefix)["order"]
    delta, last = prefix, []
    for _ in range(order):
        last.append(delta[-1])
        delta = differences(delta)
    extrapolated = []
    for _ in range(horizon):
        for i in reversed(range(order-1)):
            last[i] += last[i+1]
        extrapolated.append(last[0])
    return dict(constant=[prefix[0]]*horizon,
                affine=[prefix[0]+i*(prefix[1]-prefix[0]) for i in range(len(prefix), len(prefix)+horizon)],
                difference=extrapolated)


def exact_terms(values):
    if not isinstance(values, (tuple, list)):
        raise ValueError("expected a list of integer terms")
    result = []
    for v in values:
        if type(v) is int:
            result.append(v)
        elif isinstance(v, str) and qualification.DECIMAL.fullmatch(v):
            result.append(int(Decimal(v)))
        else:
            raise ValueError("expected exact integer terms")
    return result


def prediction(cases, predict=None, seed=4052):
    """Each prefix callback reruns selection, generation, fitting and ranking.

    A callback may return {forecast, selection, candidates, fits, ranking} to
    include the full selection trace in the hidden-suffix invariance check.
    """
    import random

    def trial(series, n):
        return predict(tuple(series[:n]))

    import re
    paired, counts = defaultdict(list), Counter()
    windows, ids = {}, set()
    for case in sorted(cases, key=lambda c: len(c["prefix"])):
        prefix, suffix = exact_terms(case["prefix"]), exact_terms(case["suffix"])
        if not case.get("family") or len(prefix) < 2 or not suffix:
            counts["excluded"] += 1
            continue
        if (case["source"] == "prefix" and case.get("training_unexposed") is True
                and case.get("selection_unexposed") is True and predict is not None):
            first = trial(prefix+suffix, len(prefix))
            changed = trial(prefix+[v+1 for v in suffix], len(prefix))
            if first != changed:
                raise ValueError("unstable selection under hidden suffix substitution")
            guess = first["forecast"] if isinstance(first, dict) else first
        elif (case["source"] == "frozen" and case.get("new_terms_only") is True
              and all(type(case.get(k)) is int for k in ("frozen_at", "published_at"))
              and case["frozen_at"] < case["published_at"] and "forecast" in case):
            guess = case["forecast"]
        else:
            counts["excluded"] += 1
            continue
        entry = case.get("entry")
        prior = windows.get(entry)
        identity = case.get("forecast_id", case.get("id", (entry, len(prefix))))
        if (not isinstance(entry, str) or not re.fullmatch(r"A[0-9]{6}", entry)
                or identity in ids or (prior and (
                    prior["family"] != case["family"] or prior["source"] != case["source"]
                    or prefix[:len(prior["known"])] != prior["known"]
                    or (case["source"] == "frozen" and case["frozen_at"] < prior["published_at"])))):
            counts["identity_errors"] += 1
            counts["excluded"] += 1
            continue
        ids.add(identity)
        windows[entry] = dict(family=case["family"], source=case["source"],
                              known=prefix+suffix, published_at=case.get("published_at"))
        hit = guess is not None and exact_terms(guess) == suffix
        counts["abstentions" if guess is None else "successes" if hit else "failures"] += 1
        base = forecasts(prefix, len(suffix))
        paired[case["family"]].append([int(hit)-int(base[b] == suffix) for b in BASELINES])
    effects = {}
    if len(paired) >= 2 and not counts["identity_errors"]:
        family_means = [[statistics.mean(col) for col in zip(*paired[f])] for f in sorted(paired)]
        rng = random.Random(seed)
        samples = [list(map(statistics.mean, zip(*rng.choices(family_means, k=len(paired)))))
                   for _ in range(2000)]
        for b, values, draws in zip(BASELINES, zip(*family_means), zip(*samples)):
            ordered = sorted(draws)
            effects[b] = dict(mean=statistics.mean(values), interval95=[ordered[49], ordered[1949]])
    # With fewer than six families even unanimous wins cannot pass a
    # two-sided 5% sign test. A degenerate bootstrap is misleading here.
    supported = bool(effects) and len(paired) >= 6 and all(v["interval95"][0] > 0 for v in effects.values())
    return dict(observations=sum(map(len, paired.values())), families=len(paired),
                lift=True if supported else None, identity_errors=counts["identity_errors"],
                paired=effects, **{k: counts[k] for k in ("excluded","successes","abstentions","failures")})


def run(root, catalog, revision, seed, panel=None):
    cases = study.panel(panel) if panel else []
    forecasts = prediction(cases, seed=seed)
    with closing(sqlite3.connect(":memory:")) as db:
        result, records, full, best, long_ids = scan(root, db, catalog, revision)
    result.update(comparison(records, full, best, long_ids))
    result.update(prediction=forecasts, retrospective_observations=0,
                  panel_sha256=study.digest(panel) if panel else None,
                  decisions={"10": "keep" if forecasts["lift"] else "open",
                             "12": "keep" if catalog else "open"},
                  metric="Magnitude proxy minus round-tripped bits, descriptive only")
    gaps = []
    if not catalog:
        gaps.append("Full pinned keyword inventory unavailable.")
    if not forecasts["lift"]:
        gaps.append("No independent predictive advantage established.")
    result.update(decision="open" if gaps else "keep",
                  reason=" ".join(gaps) or "Independent forecast and keyword checks passed.")
    return result
