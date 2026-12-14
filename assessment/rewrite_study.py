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
