"""Bind the compact review index to the immutable evidence it selects."""

import json


# Store the immutable fitted original once, on the proposal's first audit.
# Verification, qualification and revocation always belong to the recipient.
ORIGINAL = ("attempt", "binding", "history", "origin", "model_version", "rule",
             "guest_sha256", "decision", "comparisons")


def selection(history, ordinal, binding=None):
    # These fields are the SQL predicates for review and rewrite quarantine.
    if history is None:
        return None
    original = history.get("original")
    saved = dict(evidence_ordinal=ordinal, version=history.get("version"), trace=history.get("trace"),
                 original=True if original is not None else None)
    # An empty trace alone cannot prove which fitted program was selected.
    # Persist the same premise as retained.with_lineage for donor reads only.
    if binding and original and saved["trace"] == [] and all(
            original[k] == binding[k] for k in ("structure", "assignment")):
        saved["refit"] = False
    return saved


def projection(data, ordinal):
    result = dict(evidence_ordinal=ordinal, revoked=data["revoked"],
                  history=selection(data.get("history"), ordinal),
                  coverage=dict(count=(data["coverage"] or {}).get("count")))
    if "original_ref" in data:
        # Review and quarantine resolve the original selection through
        # this link even when the recipient itself is still supported.
        result["original_ref"] = data["original_ref"]
    return result


def read(db, raw, *, reader, identity, occurrence=None):
    """Validate the projection for a point read or an ordered activation."""
    if reader is None:
        raise ValueError("missing installed evidence reader")
    data = json.loads(raw)
    ordinal = data.get("evidence_ordinal") if isinstance(data, dict) else None
    if type(ordinal) is not int or ordinal < 1:
        raise ValueError("missing or invalid installed audit ordinal")
    if occurrence is not None:
        position, record = occurrence
    else:
        position, record = ordinal, reader.audit(ordinal)
    if position != ordinal or record is None or record[0][0] != identity:
        raise ValueError("wrong installed audit identity")
    _, original, result = record[:3]
    prior = original.get("qualification") or {}
    if "grants" in prior or "inherited" in prior:
        from .evidence import _coverage

        # Check the immutable source and budget before the dependent audit
        # can inherit an original binding from its comparison owner.
        _coverage(prior, record[0][2], prior["coverage"]["revision"], len(original["prompt"]),
                  original["binding"]["executable"]["rules"]["fuel"])
    restored = dict(original, checkpoint=result.get("checkpoint"), coverage=result["coverage"])
    owner = restored.get("comparison_owner", identity)
    indexed = restored if identity == owner else dict(restored, history=None, original_ref=owner)
    if data != projection(indexed, ordinal):
        raise ValueError("changed installed audit projection")
    if identity != owner and occurrence is None:
        # Point review needs the owner's comparisons. An ordered activation
        # already emits them with the owner, once per origin.
        saved = db.execute("SELECT ordinal FROM evidence_occurrences WHERE identity=unhex(?)",
                           (owner,)).fetchone()
        if not saved:
            raise ValueError("missing historical original")
        original = reader.audit(saved[0])
        if original is None or original[0][0] != owner or original[1].get("comparison_owner") != owner:
            raise ValueError("invalid historical original")
        restored.update({key: original[1][key] for key in ORIGINAL if key in original[1]})
    return restored


def for_review(db, reader, identity):
    # Seek the binary key, then check the public spelling independently.
    row = db.execute("""SELECT data,verdict,reason FROM historical_audits
            WHERE id=?1 AND rowid=(SELECT ordinal FROM evidence_occurrences WHERE identity=unhex(?1))""",
                     (identity,)).fetchone()
    if not row or row[2] == "revoked_proof":
        return None
    return read(db, row[0], identity=identity, reader=reader), row[1]
