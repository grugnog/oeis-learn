"""Historical diagnostics. No promotion, qualification or trust decisions."""
from collections import Counter
import hashlib
import json

from oeis_learn import _native
from . import study


def guest_bytes(path):
    guest = path.read_bytes()
    if hashlib.sha256(guest).hexdigest() != study.GUEST:
        raise ValueError("guest digest differs from the path-matched G52 build")
    return guest


def package(side):
    """Only return freshly lowered code. The archived bytes are comparison data."""
    rebuilt = _native.frozen_package(side["structure"], side["assignment"])
    package = json.loads(rebuilt)
    if package != side["executable"]:
        raise ValueError("frozen package mismatch, including literals or execution limits")
    # The inverse also checks the canonical writer grammar and shared slot uses.
    recovered = _native.recover_assignment(
        side["structure"], bytes(package["wasm"]), package["literals"]
    )
    if recovered != side["assignment"]:
        raise ValueError("noncanonical frozen package assignment")
    return rebuilt


def identity(*sides):
    data = [[s["structure"], s["assignment"], s["executable"]["rules"]] for s in sides]
    return hashlib.sha256(json.dumps(data, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def reproduce(events, records, guest):
    for event in events:
        disposition = event["disposition"]
        if disposition not in ("rejected", "inconclusive"):
            continue
        key = event["history_ref"]
        if not key or key not in records:
            raise ValueError(f"missing comparison history for {event['audit_id']}")
        record = records[key]
        original, proposal = record["original"], record["proposed"]
        if record["policy"] != "frozen-comparison/v1":
            raise ValueError(f"unsupported comparison policy at {key}")
        first = record["comparison"]["first_difference"]
        if not first or len(first) != 2:
            raise ValueError(f"missing recorded difference at {key}")
        index = first[0]["index"]
        result = json.loads(_native.compare_frozen(
            package(original), package(proposal), guest, [index]
        ))
        if result["disposition"] != disposition or result["first_difference"] != first:
            raise ValueError(f"unreproduced first difference at {key} ({index})")
        yield dict(event, pair=identity(original, proposal), index=index,
                   outcomes=[x["outcome"] for x in first], executed=result["executed"],
                   tokens_with_eos=[len(json.loads(_native.tokens(s["structure"])))
                                    for s in (original, proposal)],
                   **{k: record[k] for k in ("version", "rules", "policy", "trace", "slot_map")})


def summarize(rows):
    def counts(group):
        return dict(events=len(group), pairs=len({r["pair"] for r in group}),
                    ids=len({r["entry"] for r in group}),
                    outcomes=Counter(" -> ".join(r["outcomes"]) for r in group),
                    qualification_stops=Counter(r.get("qualification_stop", "unknown") for r in group))

    return dict(scope="recorded first differences", all=counts(rows),
                converted=counts([r for r in rows if int(r["generation"]) == 1]),
                live=counts([r for r in rows if int(r["generation"]) > 1]))


def trial(row, record, guest, rules, *, same_input=None):
    """Probe the same input with fresh guards. Agreement here cannot admit a rewrite."""
    original = record["original"]
    norm = json.loads(_native.normalize(original["structure"], rules, original["assignment"]))
    proposed = _native.frozen_package(norm["structure"], norm["assignment"])
    # A memo is shared only across arms of this one original at this one index.
    rebuilt, memo = (package(original), {}) if same_input is None else same_input
    if proposed not in memo:
        memo[proposed] = json.loads(_native.compare_frozen(rebuilt, proposed, guest, [row["index"]]))
    result = memo[proposed]
    return dict(audit_id=row["audit_id"], history_ref=row["history_ref"], index=row["index"],
                **{k: norm[k] for k in ("version", "rules", "trace", "slot_map")},
                structure=norm["structure"], assignment=norm["assignment"],
                comparison=result)


def isolate(rows, records, guest, output, rules):
    """Describe residual risks on historical first indices, without catalog credit."""
    arms = {"all": rules}
    for name in rules:
        arms["only-" + name] = [name]
        arms["without-" + name] = [r for r in rules if r != name]
    counts = {name: Counter() for name in arms}
    ids = {name: {} for name in arms}
    with (output / "isolation.jsonl").open("w") as stream:
        for row in rows:
            record = records[row["history_ref"]]
            rebuilt = package(record["original"])
            memo = {rebuilt: dict(disposition="identical", executed=0)}
            for name, switches in arms.items():
                probe = trial(row, record, guest, switches, same_input=(rebuilt, memo))
                verdict = probe["comparison"]["disposition"]
                counts[name][verdict] += 1
                ids[name].setdefault(verdict, set()).add(row["entry"])
                print(json.dumps(dict(probe, arm=name, entry=row["entry"])), file=stream)
    return {name: dict(events=counts[name], ids={k: len(v) for k, v in ids[name].items()})
            for name in arms}


def replay(root, path, output, rules=None, *, isolation=False):
    guest = guest_bytes(path)
    events, records = study.history(root)
    # Finish the historical pass before exposing even one case to a new rule set.
    rows = list(reproduce(events, records, guest))
    rejected = [r for r in rows if r["disposition"] == "rejected"]
    if not rejected:
        raise ValueError("missing G52 rejection sample")
    summary = summarize(rejected)
    summary.update(
        question=1, guest_sha256=study.GUEST,
        limits=records[rejected[0]["history_ref"]]["original"]["executable"]["rules"],
        inconclusive=summarize([r for r in rows if r["disposition"] == "inconclusive"]),
        baseline="G52 selected audit sample", guards=dict(_native.REWRITE_GUARDS),
        guard_version=_native.REWRITE_VERSION, guard_scope="one frozen assignment",
        audit_dispositions=Counter(e["disposition"] or "no disposition" for e in events),
        audit_stops=Counter(e["qualification_stop"] for e in events),
        missing_history=Counter(e["qualification_stop"] for e in events if not e["history_ref"]),
        decision="open", reason="Selected first indices cannot establish prevalence or full qualification.",
    )
    with (output / "cases.jsonl").open("w") as cases:
        for row in rows:
            print(json.dumps(row), file=cases)
    if isolation:
        defaults = json.loads(_native.normalize("(program (return $index))", rules, []))["rules"]
        summary["isolation"] = isolate(rejected, records, guest, output, defaults)
    elif rules is not None:
        counts = Counter()
        switches = [name for name in _native.REWRITE_RULES if name in rules]
        if len(switches) != len(rules):
            raise ValueError("unknown or repeated rewrite switch")
        with (output / "trials.jsonl").open("w") as trials:
            for row in rejected:
                probe = trial(row, records[row["history_ref"]], guest, rules)
                counts[probe["comparison"]["disposition"]] += 1
                print(json.dumps(probe), file=trials)
        summary["trial"] = dict(rules=switches, outcomes=counts, scope="historical rejections")
    return summary


def round_tokens(candidates, draws):
    """Count post-merge draws supplied by a sampler, including writer EOS."""
    from oeis_learn.qualification import preference, preferred

    winners = {}
    eligible = 0
    for row in candidates:
        if not row["qualification"]["eligible"]:
            continue
        eligible += 1
        key = (row["entry"], row["structure"])
        old = winners.get(key)
        if preferred(preference(row, row["id"]), preference(old, old["id"]) if old else None):
            winners[key] = row
    tokens = count = 0
    for key in draws:
        if key not in winners:
            raise ValueError("draw outside eligible representatives")
        tokens += len(winners[key]["target"])
        count += 1
    return dict(tokens=tokens, draws=count, merged=eligible - len(winners),
                winners=[row["id"] for row in winners.values()])


def stop_rounds(rounds):
    """Only consecutive advances of the accepted baseline can justify stopping."""
    previous, streak = None, 0
    for row in rounds:
        base, candidate = row["baseline"], row["candidate"]
        if not row.get("accepted", True) or base == candidate:
            continue
        if base != previous:
            streak = 0
        before, after = row["baseline_tokens"], row["candidate_tokens"]
        if before > 0 and (before - after) * 100 < before and row["material_runtime_gain"] is False:
            streak += 1
        else:
            streak = 0
        previous = candidate
    return streak >= 2


def load_panel(root, panel, reader, revision):
    """Resolve audit keys against the sealed sample, never trust panel code."""
    _, history = study.history(root)
    audits = [r["data"] for r in study.records(root / "02-rewrites-001.zip")]
    rows = {}
    for item in study.panel(panel):
        matches = [a for a in audits if a["audit_id"] == item.get("origin")
                   or ("origin" not in item and a["entry"] == item["entry"])]
        if not matches:
            raise ValueError(f"unknown panel origin {item}")
        for a in matches:
            key, entry = a["audit_id"], a["entry"]
            if key in rows or not a["history_ref"] or entry != item.get("entry", entry):
                raise ValueError(f"duplicate, conflicting or missing history for {key}")
            prompt = json.loads(reader.prompt(entry))
            inputs = json.loads(reader.comparison_inputs(entry, revision))
            if (prompt["terms"] != a["prompt"] or prompt["revision"] != revision
                    or inputs["source_id"] != a["qualification"]["source_id"]):
                raise ValueError(f"panel source mismatch {key}")
            lineage = history[a["history_ref"]]
            original = lineage["original"]
            package(original)
            rows[key] = dict(id=key, prompt=prompt, split=item.get("split"),
                             draws=item.get("draws"), stateful=item.get("stateful", False),
                             prior=item.get("prior", False), original=original, history=lineage)
    return list(rows.values())


def _measure(reader, panel, guest, rules, seed):
    from oeis_learn.rewrite import review
    from oeis_learn.state import Archive
    from types import SimpleNamespace
    import time
    import random

    _native.clear_indexed()
    start = time.monotonic()
    rows, observed, costs = [], [], {}
    for case in panel:
        timing = Counter()
        r = review(reader, case["prompt"], **case["original"], guest=guest, rules=rules, timings=timing)
        costs[case["id"]] = timing["comparison"] + (time.monotonic() - timing["qualification_start"])
        if r["rewrite"]["retry"] or r["qualification"]["stop_reason"] in (
                "source_conflict", "source_unavailable", "worker_failure", "worker_interrupted"):
            raise ValueError(f"incomplete measurement {case['id']}")
        r.update(id=case["id"], stateful=case.get("stateful"))
        rows.append(r)
        observed.extend((n, r["entry"], r["structure"]) for n in case.get("draws") or [])
    winners = set(round_tokens(rows, [])["winners"])
    pools, live = {}, {}
    for row in rows:
        if row["id"] in winners:
            entry = row["entry"]
            pools.setdefault(entry, []).append(row["structure"])
            if row["stateful"]:
                live.setdefault(entry, []).append(row["structure"])
    if observed:
        if len({n for n, _, _ in observed}) != len(observed):
            raise ValueError("duplicate draw ordinal")
        draws = [(e, s) for _, e, s in sorted(observed)]
    else:
        archive = SimpleNamespace(entry_ids=list(pools), training_rows=pools, stateful_examples=live,
                                  stateful_candidates={})
        rng = random.Random(seed)
        draws = [x for _ in range(256) for x in Archive.sample_examples(archive, rng, 1)]
    missing = sum(s not in pools.get(e, ()) for e, s in draws)
    counts = round_tokens(rows, [(e, s) for e, s in draws if s in pools.get(e, ())])
    return dict(**counts, missing_draws=missing, seconds=time.monotonic() - start,
                weights="observed" if observed else "proxy", costs=costs,
                eligible=[r["id"] for r in rows if r["qualification"]["eligible"]],
                fallback=[r["id"] for r in rows if r["rewrite"]["disposition"] in ("rejected","inconclusive")],
                targets={r["id"]: len(r["target"]) for r in rows})


# Identify candidate forms on the surviving normalized program. A form alone
# never licenses a rewrite. The native trace decides actual applicability.
FORMS = {"typed-default": ("(get ",), "control-literal": ("(to_bigint ",),
         "loop-liveness": ("(loop ", "(set "), "empty-loop": ("(loop ",),
         "empty-branch": ("(if ",)}


def opportunity_key(row):
    return -row["removable"], -row["seconds"], -row["frequency"], row["rule"]


def opportunity(rule, base, cases, costs, fallbacks):
    hits, guarded, missing = [], [], []
    removable = 0
    for case in cases:
        original = case["original"]
        def norm(arm):
            return json.loads(_native.normalize(original["structure"], arm, original["assignment"]))
        old, new = norm(base), norm(base + [rule])
        identity = case["id"]
        if rule in new["trace"]:
            hits.append(identity)
            removable += len(json.loads(_native.tokens(old["structure"]))) - len(
                json.loads(_native.tokens(new["structure"])))
        elif all(form in old["structure"] for form in FORMS[rule]):
            guarded.append(identity)
        else:
            missing.append(identity)
    affected = set(hits + guarded)
    fallback = sorted(affected.intersection(fallbacks))
    return dict(rule=rule, frequency=len(hits), origins=hits, removable=removable,
                guard=dict(_native.REWRITE_GUARDS)[rule], age="experimental",
                guarded=guarded, absent=len(missing), missing_forms=missing,
                seconds=sum(costs[k] for k in hits), guarded_seconds=sum(costs[k] for k in guarded),
                fallback=len(fallback), fallback_origins=fallback)


def rounds(reader, panel, guest, seed, rules=None):
    groups = {"evaluation": [], "held_back": []}
    seen = {}
    for r in panel:
        split = r["split"]
        source = r["original"]["structure"]
        if split not in groups or seen.setdefault(source, split) != split:
            raise ValueError("invalid structure split")
        groups[split].append(r)
    if not all(groups.values()):
        raise ValueError("both splits required")
    base = list(_native.DEFAULT_REWRITE_RULES if rules is None else rules)
    pending = [r for r in _native.REWRITE_RULES if r not in _native.DEFAULT_REWRITE_RULES and r not in base]
    records = []
    while pending and not stop_rounds(records):
        # Rank only on evaluation inputs. Recompute after each accepted change.
        from statistics import median
        probes = [_measure(reader, groups["evaluation"], guest, base, seed) for _ in range(3)]
        costs = {k: median(run["costs"][k] for run in probes) for k in probes[0]["costs"]}
        ranked = sorted((opportunity(rule, base, groups["evaluation"], costs, probes[0]["fallback"])
                         for rule in pending), key=opportunity_key)
        rule = ranked[0]["rule"]
        pending.remove(rule)
        candidate = base + [rule]
        step = dict(baseline=base, candidate=candidate, ranking=ranked, accepted=True)
        for name, rows in groups.items():
            runs = [[], []]
            for i in range(3):
                for arm in (i % 2, 1 - i % 2):
                    runs[arm].append(_measure(reader, rows, guest, (base, candidate)[arm], seed))
            a, b = (run[0] for run in runs)
            for run in runs:
                if any(any(x[k] != run[0][k] for k in x if k not in ("seconds", "costs")) for x in run):
                    raise ValueError("unstable round")
            timing = study.paired(*[[x["seconds"] for x in run] for run in runs], lower=True)
            lost = sorted(set(a["eligible"]) - set(b["eligible"]))
            gained = sorted(set(b["eligible"]) - set(a["eligible"]))
            safe = (not lost and not a["missing_draws"] and not b["missing_draws"]
                    and a["draws"] == b["draws"] > 0 and not set(b["fallback"])-set(a["fallback"]))
            step[name] = dict(baseline=a, candidate=b, lost=lost, gained=gained, timing=timing)
            step["accepted"] &= safe and b["tokens"] <= a["tokens"] and (
                b["tokens"] < a["tokens"] or timing["material"])
            if name == "held_back":
                step.update(baseline_tokens=a["tokens"], candidate_tokens=b["tokens"],
                            material_runtime_gain=timing["material"])
        records.append(step)
        if step["accepted"]:
            base = candidate
    return dict(question=2, rounds=records, stopped=stop_rounds(records), retained=base,
                decision="defer", reason="Selected panel only. Confirm gains on representative pools.")
