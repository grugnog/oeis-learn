"""Check chronological exclusions using only published membership and frozen split metadata."""

from collections import Counter, defaultdict
import json
from pathlib import Path

from inputs import Export, MANIFEST, check
from panels import INSPECTED


PANEL = "9f2da370543f5dad58e44f170592169b3c08b9dd592253b8bb19ce3f5be01250"


def eligibility(memberships, frozen):
    """Two passes keep large historical program strings out of the donor index.

    Later memberships supply *only* exclusion keys. Family components are
    dependency labels on a sample, never a source of true positive relatives.
    """
    if frozen["manifest"] != MANIFEST or set(frozen["cuts"]) != {"1", "18"}:
        raise ValueError("wrong historical panel")
    cuts = {int(g): set(entries) for g, entries in frozen["cuts"].items()}
    families = frozen["families"]
    targets = set.union(*cuts.values())
    inspected = {families[e] for e in INSPECTED if e in families}
    first, hidden = {}, defaultdict(set)
    for generation, entry, structure in memberships():
        first[entry] = min(generation, first.get(entry, generation))
        if entry in targets:
            hidden[structure].add(entry)

    early, exposed = {}, {}
    for g, queries in cuts.items():
        early[g] = {e for e, when in first.items() if when <= g}
        if frozen["cuts"][str(g)] != sorted(first.keys() - early[g] - INSPECTED):
            raise ValueError("stale or contaminated chronological panel")
        exposed[g] = {families[e] for e in early[g] if e in families}

    matched = {g: set() for g in cuts}
    repeated = {g: set() for g in cuts}
    counts, excluded = Counter(), Counter()
    # Only the earlier memberships are tested. Do not treat missing family
    # labels as a shared component, or assume a missing alias is independent.
    for generation, entry, structure in memberships():
        for g, queries in cuts.items():
            if generation <= g:
                counts[g] += 1
                if structure in hidden and (shared := hidden[structure] & queries):
                    excluded[g] += 1
                    matched[g].update(shared)
                    repeated[g].add(structure)
    report = {}
    for g, queries in cuts.items():
        known = queries & families.keys()
        siblings = {e for e in known if families[e] in exposed[g]}
        demonstrations = {e for e in known if families[e] in inspected}
        flagged = matched[g] | siblings | demonstrations
        report[str(g)] = dict(
            queries=len(queries), earlier_entries=len(early[g]), earlier_memberships=counts[g],
            earlier_entries_without_label=len(early[g] - families.keys()),
            repeated_structures=len(repeated[g]), excluded_memberships=excluded[g],
            with_exact_predecessor=len(matched[g]), with_earlier_component=len(siblings),
            with_inspected_component=len(demonstrations),
            missing_component=len(queries - known), flagged=len(flagged),
            labeled_without_observed_overlap=len(known - flagged),
        )
    return dict(cuts=report, overlap_queries=len(set.intersection(*cuts.values())),
                unique_queries=len(targets), training_exposure_verified=False)


def audit(folder, path):
    frozen = json.loads(check(path, PANEL).read_bytes())
    data = Export(folder)
    return dict(panel=PANEL, manifest=MANIFEST, **eligibility(data.memberships, frozen))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export")
    parser.add_argument("panel", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.export, args.panel), sort_keys=True))
