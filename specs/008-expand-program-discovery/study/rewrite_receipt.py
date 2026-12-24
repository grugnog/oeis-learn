"""Check the private full-window logs before releasing aggregate counts."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from inputs import Export
from rewrites import cohort, digest, normalize, registration, require_freeze

DISPOSITIONS = ("agreement", "improvement", "rejected", "inconclusive")


def audit(lines, counts, expected=None, *, positions=None):
    """Require each declared case, including unavailable recipients, exactly once."""
    seen = set()
    found = defaultdict(Counter)
    totals = Counter()
    active = None
    origin = None
    entries = set()
    for line in lines:
        row = json.loads(line)
        key = "+".join(row["rules"])
        case = (row["row"], key)
        if key not in counts:
            raise ValueError("undeclared comparison trial")
        if "original" in row:
            if active is not None and origin not in entries:
                raise ValueError("missing origin comparison")
            if case in seen or len(set(row["missing"])) != len(row["missing"]):
                raise ValueError("repeated comparison binding or recipient")
            if expected is not None:
                require_freeze(expected.get(case), digest([row["origin"], row["original"]["structure"],
                    row["original"]["assignment"], row["proposed"]["structure"],
                    row["proposed"]["assignment"], row["trace"]]))
            active = case
            origin = row["origin"]
            seen.add(case)
            entries = set(row["missing"])
            found[key].update(changed=1, missing=len(entries), recipient_pairs=len(entries))
            continue
        entry, record = row["recipient"], row["evidence"]
        if active != case or entry in entries:
            raise ValueError("wrong binding or repeated recipient")
        entries.add(entry)
        n, disposition = record["published"], record["disposition"]
        source = record["source"]
        if (not record["complete"] or not source["verified_end"] or source["entry"] != entry
                or n != source["count"] or record["supplemental"] or disposition not in DISPOSITIONS
                or bool(record["first_difference"]) != (disposition == "rejected")
                or disposition == "inconclusive" and not record["first_inconclusive"]
                or disposition == "improvement" and not record["first_recovery"]):
            raise ValueError("incomplete or inconsistent paired outcome")
        for side in ("original", "replacement"):
            detail = record[side]
            if (detail["numeric"] + detail["invalid"] + detail["exhausted"] != n
                    or not 0 <= detail["held_out"] <= detail["matched"] <= n):
                raise ValueError("inconsistent side coverage")
            totals[side + "_invalid"] += detail["invalid"]
            totals[side + "_exhausted"] += detail["exhausted"]
        if disposition == "rejected":
            # A first difference cannot establish any later recovery count.
            found[key]["positions_in_rejected_windows"] += n
        else:
            # Successful windows have only equal values, equal invalid operations,
            # exhaustion on both sides, or a replacement value after exhaustion.
            before, after = record["original"], record["replacement"]
            recovered = after["numeric"] - before["numeric"]
            if (recovered < 0 or recovered != before["exhausted"] - after["exhausted"]
                    or bool(recovered) != bool(record["first_recovery"])
                    or bool(after["exhausted"]) != (disposition == "inconclusive")
                    or bool(after["exhausted"]) != bool(record["first_inconclusive"])
                    or disposition == "agreement" and recovered):
                raise ValueError("inconsistent recovery or dual exhaustion")
            found[key].update(recovered_positions=recovered, dual_exhausted_positions=after["exhausted"])
        found[key].update(recipient_pairs=1, published=n)
        found[key][disposition] += 1
    if active is not None and origin not in entries:
        raise ValueError("missing origin comparison")
    if expected is not None and seen != expected.keys():
        raise ValueError("missing changed binding")
    for name, reported in counts.items():
        summary = found[name]
        for field in ("changed", "missing", "recipient_pairs", "published", *DISPOSITIONS):
            if summary[field] != reported.get(field, 0):
                raise ValueError(f"inconsistent {field} count for {name}")
        if (reported.get("kept_original", 0) + reported.get("complete_agreement_or_recovery", 0)
                != summary["changed"]):
            raise ValueError("missing binding decision")
        if positions is not None:
            positions[name] = {k: summary[k] for k in (
                "recovered_positions", "dual_exhausted_positions", "positions_in_rejected_windows")}
        totals.update(summary)
    return dict(totals)


def expected_bindings(records, trials):
    """Re-enumerate the declared candidates independently of the confirmation log."""
    expected = {}
    work = {"+".join(t): dict(calls=0, trace=Counter(), declined=Counter(), dropped_slots=0)
            for t in trials}
    for i, row in records:
        for trial in trials:
            label = "+".join(trial)
            stats = work[label]
            after = normalize(row, trial)
            stats["calls"] += 1
            stats["trace"].update(after["trace"])
            stats["dropped_slots"] += len(row["assignment"]) - len(after["assignment"])
            if "declined" in after:
                stats["declined"][after["declined"]] += 1
            if (row["structure"], row["assignment"]) != (after["structure"], after["assignment"]):
                expected[i, label] = digest(
                    [row["entry"], row["structure"], row["assignment"], after["structure"],
                     after["assignment"], after["trace"]])
    return expected, work


def receipt(args):
    frozen = json.loads(args.freeze.read_bytes())
    require_freeze(frozen, registration())
    split = json.loads(args.panel.read_bytes())
    data = Export(args.export)
    report = dict(registration=digest(frozen), survey=json.loads(args.survey.read_bytes()))
    for cohort_name, size in (("representative", 128), ("reserved", 410)):
        counts = json.loads((args.private / (cohort_name + ".json")).read_bytes())
        require_freeze({"+".join(trial) for trial in frozen["trials"]}, counts.keys())
        require_freeze({size}, {row["rows"] for row in counts.values()})
        records = cohort(data, split, cohort_name)
        expected, work = expected_bindings(records, frozen["trials"])
        require_freeze({size}, {row["calls"] for row in work.values()})
        positions = {}
        with (args.private / (cohort_name + ".jsonl")).open() as log:
            totals = audit(log, counts, expected, positions=positions)
        report[cohort_name] = dict(rows=size, totals=totals, normalization=work, trials=counts,
                                   positions=positions)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("freeze", "panel", "export", "survey", "private", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    raw = (json.dumps(receipt(args), indent=2, sort_keys=True) + "\n").encode()
    with args.output.open("xb") as f:
        f.write(raw)
    print(sha256(raw).hexdigest())
