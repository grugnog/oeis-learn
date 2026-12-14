"""Copy-only whole-pair sampling. No training state or shared cache writes."""
from collections import Counter
import hashlib
import time

from oeis_learn import _native, rewrite
from oeis_learn.tested import encode
from . import study

RATES = (0, 10, 25, 50, 100)


def sample(key, rate):
    fingerprint = hashlib.sha256(encode(["oeis-comparison-sample/v1", key])).digest()
    return int.from_bytes(fingerprint, "big") * 100 < rate * 2**256


class PrivatePairs:
    def __init__(self):
        self.values, self.stats = {}, Counter()

    def get(self, stage, key):
        return self.values.get(encode(key))

    def put(self, stage, key, result):
        self.values[encode(key)] = result


def arm(reader, panel, guest, rules, rate, *, hypothetical=False):
    if rate not in RATES:
        raise ValueError("unsupported rate")
    cache = PrivatePairs()
    rows = []
    _native.clear_indexed()
    for case in panel:
        if case.get("prior"):
            rewrite.review(reader, case["prompt"], **case["original"], guest=guest, rules=rules, cache=cache)
    _native.clear_indexed()
    start = time.monotonic()
    for case in panel:
        pair = {}
        def compare(reader, entry, revision, lineage, guest, unused, execute):
            def select(key, reused):
                mandatory = []
                if not hypothetical:
                    mandatory.append("untrusted")
                if set(lineage["rules"]) - set(_native.DEFAULT_REWRITE_RULES):
                    mandatory.append("new")
                if lineage["original"]["assignment"]:
                    mandatory.append("binding")
                if case.get("history", {}).get("disposition") == "rejected":
                    mandatory.append("regression")
                if set(lineage["trace"]) & {"compact", "commute"}:
                    mandatory.append("resource")
                check = reused or bool(mandatory) or sample(key, rate)
                lineage["coverage"].update(rate=rate, reasons=mandatory or ["sample"],
                                           mode="fresh" if check else "unchecked")
                pair.update(key=hashlib.sha256(encode(key)).hexdigest(), mandatory=mandatory)
                return check

            stamp = time.monotonic()
            outcome = rewrite.compare_bound(reader, entry, revision, lineage, guest, cache, execute,
                                            select=select)
            pair["seconds"] = time.monotonic() - stamp
            return outcome

        result = rewrite._review(compare, reader, case["prompt"], **case["original"], guest=guest, rules=rules)
        line, q = result["rewrite"], result["qualification"]
        if line["retry"] or q["stop_reason"] in ("worker_interrupted","worker_failure","source_unavailable","source_conflict"):
            raise ValueError(f"incomplete rate trial {case['id']}")
        rows.append(dict(id=case["id"], entry=result["entry"], outcome=line["disposition"],
                         mode=line["coverage"]["mode"], version=line["version"], trace=line["trace"],
                         rules=line["rules"], structure=result["structure"], assignment=result["assignment"],
                         eligible=q["eligible"], matched=q["matched"], stop=q["stop_reason"],
                         elapsed=time.monotonic()-start, **pair))
    return dict(rate=rate, rows=rows, wall=time.monotonic()-start, prewindow=len([r for r in panel if r.get("prior")]),
                coverage=Counter(r["mode"] for r in rows), mandatory=sum(bool(r.get("mandatory")) for r in rows),
                costs={mode: sum(r.get("seconds", 0) for r in rows if r["mode"] == mode)
                       for mode in ("fresh", "reused", "unchecked")})


def decisions(run):
    return {r["id"]: {k: v for k, v in r.items() if k not in ("seconds", "elapsed")} for r in run["rows"]}


def risk(run, reference):
    truth = decisions(reference)
    missed, exposures, detected = [], [], {}
    for i, r in enumerate(run["rows"], 1):
        actual = truth[r["id"]]
        if actual["outcome"] != "rejected":
            continue
        defect = tuple(actual["trace"])
        detected.setdefault(defect, None)
        if r["mode"] == "unchecked":
            missed.append(r)
            if r["eligible"] or actual["eligible"]:
                exposures.append(r["id"])
        elif not detected[defect]:
            detected[defect] = dict(work=i, seconds=r["elapsed"])
    return dict(missed_events=len(missed), distinct_pairs=len({r["key"] for r in missed}),
                affected_ids=sorted({r["entry"] for r in missed}), eligible_exposures=exposures,
                first_detection=[dict(trace=t, first=d or "never") for t, d in detected.items()])


def historical(root):
    # Compressed records contain a digest of ordered positions only. Preserve
    # the old context as a distinct proxy. Never backfill today's regressions.
    def identity(record):
        return hashlib.sha256(encode([record["original"], record["proposed"]])).digest()

    events, records = study.history(root)
    report = []
    for rate in RATES:
        known, misses, seen, first = set(), [], set(), {}
        for position, e in enumerate(sorted(events, key=lambda x: int(x["generation"])), 1):
            if not e["history_ref"]:
                continue
            old = records[e["history_ref"]]
            key = [old.get(k) for k in ("policy","version","rules","original","proposed","inputs")]
            digest = hashlib.sha256(encode(key)).digest()
            check = digest in seen or bool(known.intersection(old["trace"])) or sample(key, rate)
            if check:
                seen.add(digest)
            if e["disposition"] == "rejected":
                trace = tuple(old["trace"])
                first.setdefault(trace, None)
                if check:
                    if first[trace] is None:
                        first[trace] = position
                    known.update(trace)
                else:
                    misses.append(e)
        report.append(dict(rate=rate, missed=len(misses), ids=len({e["entry"] for e in misses}),
                           distinct_pairs=len({identity(records[e["history_ref"]]) for e in misses}),
                           first_detection=[dict(trace=t, work=p or "never", elapsed=None)
                                            for t, p in first.items()],
                           source_end=[e["audit_id"] for e in misses if e["qualification_stop"]=="source_end"]))
    return dict(scope="historical proxy by generation and export order, legacy position digests", rows=report)


def trials(reader, panel, guest, rules, root):
    result = dict(question=4, decision="keep", production_rate=100,
                  reason="FR-013 requires exact authorization, safety evidence and material end-to-end benefit.")
    # Prime compilation equally before measuring. Each timed arm clears indexed answers.
    arm(reader, panel, guest, rules, 100)
    for hypothetical in (False, True):
        runs = {rate: [] for rate in RATES}
        for i in range(3):
            for rate in (RATES if i % 2 == 0 else RATES[::-1]):
                run = arm(reader, panel, guest, rules, rate, hypothetical=hypothetical)
                if runs[rate] and decisions(run) != decisions(runs[rate][0]):
                    raise ValueError("order-dependent rate decisions")
                runs[rate].append(run)
        reference = runs[100][0]
        summary = []
        for rate, repeats in runs.items():
            if not hypothetical and decisions(repeats[0]) != decisions(reference):
                raise ValueError("mandatory comparison bypass")
            losses = risk(repeats[0], reference)
            timing = study.paired([r["wall"] for r in runs[100]], [r["wall"] for r in repeats],
                                  lower=True, guards_ok=not losses["missed_events"])
            summary.append(dict(first=repeats[0], timing=timing, risk=losses,
                                comparison_costs=[r["costs"] for r in repeats]))
        result["hypothetical" if hypothetical else "mandatory"] = summary
    result["historical"] = historical(root)
    return result
