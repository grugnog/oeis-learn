"""Frozen visible fitting problems. The archive and the incoming stream stay separate."""

import json
from contextlib import closing
from random import Random

from assessment.trial_fitting import _positions, fit_identity, verify
from assessment.trial_records import digest
from assessment.trial_workstation import milestone


def _case(source, index, entry, revision, structure, terms, subset):
    prompt = dict(entry=entry, revision=revision, terms=terms)
    fit_identity(dict(prompt=prompt, cursor=index, structure=structure))
    _positions(subset, len(terms))
    if "(param.get " not in structure:
        return None
    if "(local " in structure or "(if " in structure or "(loop " in structure:
        family = "control"
    else:
        family = "multiple" if "(param.get p1)" in structure else "single"
    return dict(
        id=digest([source, index, prompt, structure, subset]),
        entry=entry,
        structure=structure,
        prompt=prompt,
        subset=subset,
        family=family,
    )


# proposal_templates contains digests only. Start at the selected discovery,
# not every audit, and retrieve only the published visible prompt.
_QUERY = """
    SELECT m.entry,m.structure,e.extra,terms.value,binding.value
    FROM discovery_members m
    JOIN clean_events e ON e.id=m.audit_id AND e.entry=m.entry
    JOIN clean_results r ON r.id=e.result AND r.entry=e.entry
    JOIN clean_objects terms ON terms.id=r.prompt
    JOIN clean_programs p ON p.id=r.program
    JOIN clean_objects binding ON binding.id=p.assignment
    WHERE m.rowid=? AND e.generation<=?
"""


def archive_cases(state, count):
    """Sample published entry/template pairs before looking at fit outcomes."""
    from oeis_learn.archive_reader import latest, open_reader
    from oeis_learn.compact import expand, history_reader

    cases = []
    with closing(open_reader(state, immutable=True)) as db, history_reader(state) as history:
        head = latest(db)
        if not head or count < 1:
            raise ValueError("need a completed generation and a positive sample size")
        generation = head[0]
        (revision,) = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
        # Stable scan on the selected generation index. Do not materialize
        # millions of structures, or assume adjacent rowids after recovery.
        scan = " FROM discovery_members WHERE generation<=?"
        (n,) = db.execute("SELECT count(*)" + scan, (generation,)).fetchone()
        positions = set(Random(731).sample(range(n), min(n, count)))
        rows = db.execute("SELECT rowid" + scan + " ORDER BY generation,rowid", (generation,))
        originals = 0
        for i, (rowid,) in enumerate(rows):
            if i not in positions:
                continue
            row = db.execute(_QUERY, (rowid, generation)).fetchone()
            if row is None:
                raise ValueError("incomplete selected discovery")
            entry, structure, extra, prompt, binding = row
            terms = json.loads(prompt)
            rewrite = expand(json.loads(extra).get("rewrite"), history)
            # The simplified form may have folded all the parameters away.
            if rewrite:
                original = rewrite["original"]
                structure, assignment = original["structure"], original["assignment"]
                originals += 1
            else:
                assignment = json.loads(binding)
            case = _case("archive", i, entry, revision, structure, terms, list(range(len(terms))))
            if case:
                known = verify(dict(case, terms=terms), assignment)
                if known["status"] != "verified":
                    raise ValueError("saved binding did not reproduce the visible prompt")
                # Do not supply even the known witness to any solver worker.
                case["known"] = True
                cases.append(case)
            if case and len(cases) % 500 == 0:
                milestone(f"verified {len(cases)} archived templates")
    return cases, dict(
        published=n,
        sampled=len(positions),
        pre_rewrite=originals,
        without_parameters=len(positions) - len(cases),
        distinct_templates=len({c["structure"] for c in cases}),
    )


def capture_cases(data, count):
    """A separate chronological prefix, including retries, repeats and failed fits."""
    requests = data["fitting"]["requests"]
    sample = requests[:count]
    cases = []
    for index, request in enumerate(sample):
        if request["revision"] != data["revision"]:
            raise ValueError("incompatible capture revision")
        case = _case(
            "requests",
            index,
            request["entry"],
            request["revision"],
            request["structure"],
            request["terms"],
            request["subset"],
        )
        if case:
            cases.append(case)
    return cases, dict(
        incoming=len(requests),
        sampled=len(sample),
        without_parameters=len(sample) - len(cases),
        capacity_skips=sum(bool(r["skipped"]) for r in sample),
        distinct_templates=len({c["structure"] for c in cases}),
    )
