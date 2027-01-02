"""Inspect recipient evidence on a publication selected and pinned by the caller."""

import json
import tempfile
from contextlib import closing
from pathlib import Path

from . import _native, qualification


def entry_status(publisher, entry):
    qualifications, audits, active = [], [], []
    for identity, membership in _entry_receipts(publisher.db, entry):
        proof = publisher.status_verdict(identity)
        candidate = dict(structure=proof["binding"]["structure"], audit_id=identity,
                         assignment=proof["binding"]["assignment"],
                         origin=proof["supporting_proposal"]["origin"],
                         qualification=proof["check"], membership=membership,
                         representative=membership == "active")
        qualifications.append(candidate)
        if membership in ("active", "support"):
            audits.append(proof["check"])
        if membership == "active":
            active.append(candidate)
    return dict(entry=entry, first_solution=next(iter(active), None), alternatives=active[1:],
                qualifications=qualifications, audits=audits)


def _entry_receipts(db, entry):
    # Keep insertion order, including withdrawn and superseded receipts.
    # The (entry,evaluation) tree cannot seek in rowid order. Sort once
    # and stream the native cursor, which spills above its 1 MiB window.
    yield from db.execute("""SELECT v.id, CASE
            WHEN EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
                THEN 'withdrawn'
            WHEN NOT json_extract(v.result,'$.eligible') THEN 'failed'
            WHEN EXISTS(SELECT 1 FROM current_examples e WHERE e.verdict=v.id) THEN 'active'
            ELSE 'support' END
        FROM recipient_verdicts v WHERE v.entry=? ORDER BY v.rowid""", (entry,))


def _rebuild_selection(proof):
    """Redo binding, lowering and rule selection before admitting any saved WASM."""
    from . import rewrite

    entries, first, probe = set(), None, False
    for proposal in proof["proposals"]:
        source, assignment = proposal["structure"], proposal["assignment"]
        package = json.loads(_native.frozen_package(source, assignment))
        history = proposal["rewrite"]
        # Binding limits are part of the signed input. Preserve them across
        # changes to defaults, while deriving the instructions independently.
        package["rules"] = history["preconditions"]["rules"]
        selected, trace = rewrite.select_bound(
            source, assignment, package, _native.guest_bytes(), rules=proof["rules"][1])
        if (trace["original"] != history["original"] or trace["version"] != history["version"]
                or trace["trace"] != history["trace"] or selected != proof["binding"]
                or history["selected"] != selected):
            raise ValueError("saved selection differs from rebuilt original")
        proposal["rewrite"]["selected"] = selected
        entries.add(proposal["prompt"]["entry"])
        probe |= rewrite.changed(proposal)
        key = proposal["run"], proposal["cursor"], proposal["id"]
        if first is None or key < first[0]:
            first = key, proposal
    if first is None:
        raise ValueError("missing saved selection")
    return first[1], sorted(entries), probe


def _replay_check(verifier, group, entry, check):
    sparse = check.get("sparse", ())
    probes = [] if "grants" in check else [(entry, s["ordinal"]) for s in sparse]
    issued = [(s.get("issue", {}).get("prefix", 0), s) for s in reversed(sparse)] if "grants" in check else []
    prefix = 0
    escalating = json.loads(group.policy)[1] in (_native.PREFIX_FUEL, _native.PREFIX_FUEL_V2)
    cursor = verifier.start(group, escalating=escalating, exclusive=True,
                            allowance=check.get("allowance", 0), probes=probes,
                            direct="grants" in check, replay=check.get("grants"))
    while True:
        while issued and issued[-1][0] == prefix:
            cursor.pending.replay_probe(entry, json.dumps(issued.pop()[1]))
        count = min(256, issued[-1][0] - prefix) if issued else 256
        if count <= 0:
            raise ValueError("out-of-order probe in replay")
        delta = cursor.advance(count)
        prefix = delta["pending"].get(entry)
        if entry in delta["checks"]:
            return delta["checks"][entry]
        if not delta["pending"] or not (delta["positions"] or delta["new_calls"]):
            raise ValueError("recipient replay made no progress")


def replay(catalog, directory, entry, record, publisher):
    """Replay one entry using only the committed prompts and an empty execution cache."""
    from . import evaluation, matching

    rows = []
    inputs = record["inputs"]["configuration"]
    if inputs["guest"] != evaluation.address(_native.guest_bytes()):
        raise ValueError("use the original guest to replay this generation")
    snapshot = matching.read_projection(directory, expected=inputs["snapshot"])
    with matching.open_ranges(directory, inputs["visible"]) as mapping, tempfile.TemporaryDirectory() as scratch:
        index = _native.CatalogIndex(mapping, inputs["visible"]["digest"])
        for identity, membership in _entry_receipts(publisher.db, entry):
            proof = publisher.verdict(identity, surviving_only=membership in ("active", "support"), replay=True)
            first, entries, probe = _rebuild_selection(proof)
            check = proof["check"]
            row = dict(audit_id=identity, generation=record["generation"], recorded=check, membership=membership,
                       structure=proof["binding"]["structure"], assignment=proof["binding"]["assignment"],
                       ordinals=proof["ordinals"])
            payload = dict(identity=proof["evaluation"], proposals=[first], policy=proof["policy"])
            group = matching.reopen_group(index, snapshot, payload, origins=(entries, probe))
            if group.binding != proof["binding"] or list(map(list, index.prompt(entry))) != proof["prompt"]:
                raise ValueError("wrong frozen selection or visible prompt")
            if proof["conflicts"]:
                rows.append(dict(row, outcome="conflict"))
                continue
            # Authenticate the visible match again before entering the
            # verifier. Recheck the entire original from ordinal zero.
            allowance = check.get("allowance", 0)
            group.work.allowance(allowance)
            while entry not in (group.recipients or ()):
                visible = group.advance(256)
                if visible["complete"] or not visible["new_calls"]:
                    break
            if entry not in group.recipients:
                rows.append(dict(row, outcome="different", detail="visible membership changed"))
                continue
            group.recipients = (entry,)
            with closing(evaluation.TestedStore(Path(scratch) / identity)) as empty:
                verifier = qualification.OriginalVerifier(catalog, snapshot, empty)
                actual = _replay_check(verifier, group, entry, check)
                extra = [_replay_check(verifier, group, entry, report) for report in proof["supplements"]]
            row.update(executed=actual["executed"], outcome="pass" if actual == check else "different")
            if actual != check:
                row["actual"] = actual
            if proof["supplements"]:
                row["supplements"] = proof["supplements"]
                if extra != proof["supplements"]:
                    row.update(outcome="different", actual_supplements=extra)
            rows.append(row)
    return rows
