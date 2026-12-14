"""Score a supplied frozen target panel at both publications, outside live search."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .collector import exact_publication, extract_legacy, fixed_score, load_weights, pinned_archive
from oeis_learn.state import publication, validate_model_publication


def saved_pin(root, later, generation):
    """Use only the same run's saved receipts from the verified context archive."""
    from .study import records

    if not 0 < generation < later["generation"]:
        raise ValueError("expected an earlier generation")
    matches = []
    for row in records(root / "01-context-001.zip"):
        data = row["data"]
        if (row["kind"] != "saved_generation" or data.get("location") != "state"
                or data["generation"] != generation):
            continue
        metrics = data["metrics"]
        if (metrics["run_id"] != later["run_id"] or metrics["catalog_revision"] != later["catalog_revision"]
                or metrics["save_generation"] != generation or metrics["model_version"] > later["model_version"]):
            raise ValueError("incompatible earlier publication")
        matches.append(dict(generation=generation, checkpoint_digest=data["digest"], **{
            k: metrics[k] for k in ("run_id", "catalog_revision", "source_revision",
                                    "model_version", "compact_weights_sha256")}))
    if len(matches) != 1:
        raise ValueError("missing or ambiguous earlier publication receipt")
    return matches[0]


def classify(families, trained, preconversion_complete, through, earlier, later):
    """Use positive membership even across gaps. Never infer absence from a sample."""
    first = {}
    for generation, aid in trained:
        if aid in families and generation <= later:
            first[aid] = min(first.get(aid, later), generation)
    exposed = {families[aid] for aid in first}
    result = {}
    for aid, family in families.items():
        complete = family in preconversion_complete and through.get(family, 0) >= later
        if aid in first:
            if first[aid] <= earlier:
                label = "retention"
            else:
                label = "acquisition" if complete else "unknown"
        elif family in exposed:
            label = "exposed-relative"
        else:
            label = "unseen" if complete else "unknown"
        result[aid] = label
    return result


def panel_history(rows, pin, trained):
    """Family records include off-panel relatives. Reject contradictory membership claims."""
    families, histories, through, complete = {}, {}, {}, set()
    receipts = set(trained)
    for row in rows:
        family = row["family"]
        if not isinstance(family, str) or not family.strip():
            raise ValueError("missing family")
        if families.setdefault(row["entry"], family) != family:
            raise ValueError("conflicting family")
        history = row.get("history")
        if history is None:
            continue
        if (histories.setdefault(family, history) != history or history["run_id"] != pin["run_id"]
                or not history["reference"] or type(history["through"]) is not int
                or not 0 <= history["through"] <= pin["generation"]):
            raise ValueError("conflicting or unreferenced exposure history")
        through[family] = history["through"]
        if history["preconversion_complete"] is True:
            complete.add(family)
        for aid in history["members"]:
            if families.setdefault(aid, family) != family:
                raise ValueError("conflicting family membership")
        for generation, aid in history["trained"]:
            # Generation zero records training before conversion.
            if (type(generation) is not int or not 0 <= generation <= history["through"]
                    or aid not in history["members"]):
                raise ValueError("invalid training receipt")
            receipts.add((generation, aid))
    for aid, family in families.items():
        if family in histories and aid not in histories[family]["members"]:
            raise ValueError("family history omits panel member")
    return families, receipts, complete, through


def match_controls(cases):
    """One-to-one greedy matching using only visible and pre-rewrite attributes."""
    controls = [c for c in cases if c["change"] == "unchanged"]
    for case in sorted(cases, key=lambda c: c["entry"]):
        if case["change"] != "shortened":
            continue
        def distance(other):
            return (other["family"] != case["family"], abs(other["scale"] - case["scale"]),
                    abs(other["difficulty"] - case["difficulty"]), other["entry"])
        eligible = (other for other in controls
                    if other["visible"] == case["visible"] and other["exposure"] == case["exposure"]
                    and other["budgets"] == case["budgets"]
                    and abs(other["scale"] - case["scale"]) <= 3
                    and abs(other["difficulty"] - case["difficulty"]) <= 8)
        chosen = min(eligible, key=distance, default=None)
        if chosen:
            case["pair"] = chosen["pair"] = case["entry"] + "/" + chosen["entry"]
            controls.remove(chosen)


def prompt_digest(prompt):
    from oeis_learn.qualification import encode
    return hashlib.sha256(encode(prompt).encode()).hexdigest()


def freeze_panel(rows, reader, pin, earlier, trained=()):
    """Resolve all prompts, coverage and cohorts before evaluating either model."""
    from decimal import Decimal
    from oeis_learn import _native

    revision, later = pin["catalog_revision"], pin["generation"]
    if not rows or len({r["entry"] for r in rows}) != len(rows) or reader.revision != revision:
        raise ValueError("expected distinct entries at the model catalog revision")
    if not 0 < earlier < later:
        raise ValueError("invalid exposure interval")
    families, receipts, complete, through = panel_history(rows, pin, trained)
    labels = classify(families, receipts, complete, through, earlier, later)
    cases = []
    for row in rows:
        aid = row["entry"]
        prompt = json.loads(reader.prompt(aid))
        source, indices, end, limited, _ = json.loads(reader.qualification_window(aid, revision, False))
        budgets = row["budgets"]
        if (not isinstance(budgets, list) or not budgets or
                any(type(b) is not int or not 4 <= b <= 128 for b in budgets)):
            raise ValueError("invalid proposal budgets")
        if (prompt["entry"] != aid or prompt["revision"] != revision
                or row["prompt_digest"] != prompt_digest(prompt) or source != row["source_id"]
                or not source.startswith("sha256:") or limited or (not end and len(indices) != 10001)
                or [i for i, _ in prompt["terms"]] != indices[:len(prompt["terms"])]):
            raise ValueError(f"mismatched prompt or unauthenticated source for {aid}")
        if row.get("exposure", labels[aid]) != labels[aid]:
            raise ValueError("unsupported exposure claim")
        tokens = json.loads(_native.tokens(row["structure"])) if row.get("structure") else None
        change, difficulty = "unknown", None
        if tokens and row.get("original_structure"):
            original = json.loads(_native.tokens(row["original_structure"]))
            difficulty = len(original)
            if original == tokens:
                change = "unchanged"
            elif difficulty > len(tokens):
                change = "shortened"
            else:
                change = "other"
        cases.append(dict(entry=aid, family=row["family"], exposure=labels[aid], change=change,
                          pair=None, source_id=source, prompt=prompt, prompt_digest=row["prompt_digest"],
                          visible=len(prompt["terms"]), window=len(indices), budgets=list(budgets),
                          scale=max(abs(int(Decimal(v))).bit_length() for _, v in prompt["terms"]),
                          difficulty=difficulty, tokens=tokens, audit_id=row.get("audit_id")))
    match_controls(cases)
    return cases


def older_panel(history, opening_status, limit=32):
    """Select the first target for each of the oldest distinct verified IDs at the opening publication."""
    rows = {}
    with pinned_archive(history) as db:
        receipt, _ = exact_publication(db, opening_status)
        if db.execute("PRAGMA user_version").fetchone()[0] == 6:
            query = """SELECT d.entry,d.prompt,d.target FROM discovery_members m
                JOIN discoveries d USING(entry,structure,generation)
                WHERE m.generation<=? ORDER BY m.generation,m.rowid"""
        else:
            query = "SELECT entry,prompt,target FROM discoveries WHERE generation<=? ORDER BY generation,rowid"
        for entry, prompt, target in db.execute(query, (receipt["generation"],)):
            if entry not in rows:
                rows[entry] = dict(entry=entry, visible=json.loads(prompt), tokens=json.loads(target))
                if len(rows) == limit:
                    break
    return dict(publication=receipt, older=list(rows.values()))


def compare(panel_file, endpoints, *, history=None):
    raw = panel_file.read_bytes()
    panel = json.loads(raw)
    groups = {k: panel[k] for k in ("held_out", "older") if panel.get(k)}
    if not groups or any(len({r["entry"] for r in rows}) != len(rows) for rows in groups.values()):
        raise ValueError("expected distinct entries in each frozen target group")
    result = dict(panel_sha256=hashlib.sha256(raw).hexdigest(), endpoints={})
    for label, state, status in endpoints:
        with pinned_archive(history or state) as db:
            receipt, bundle_name = exact_publication(db, status)
            base = panel["publication"]
            if base["generation"] > receipt["generation"] or publication(db, base["generation"])[0] != base:
                raise ValueError("target panel belongs to a different publication history")
            with TemporaryDirectory() as work:
                path = state / f"model-{receipt['generation']:08d}.pt"
                extracted = not path.is_file()
                if extracted:
                    path = Path(work) / "model.pt"
                    extract_legacy(state / bundle_name, path, history or state, status)
                learner, model, digest = load_weights(path)
                if model["publication"] != receipt:
                    raise ValueError("compact model disagrees with endpoint")
                if not extracted:
                    validate_model_publication(db, model)
            scores = {}
            for name, rows in groups.items():
                if name == "held_out" and any(db.execute(
                    "SELECT 1 FROM discoveries WHERE entry=? AND generation<=? LIMIT 1", (r["entry"], receipt["generation"])
                ).fetchone() for r in rows):
                    raise ValueError("a held-out target is present in the endpoint training archive")
                items = [fixed_score(learner, receipt["catalog_revision"], r) for r in rows]
                n = sum(r["tokens"] for r in items)
                scores[name] = dict(ids=len(items), tokens=n, token_accuracy=sum(r["correct"] for r in items) / n,
                                    mean_token_loss=sum(r["tokens"] * r["loss"] for r in items) / n)
            result["endpoints"][label] = dict(publication=receipt, model_sha256=digest, scores=scores)
    result["change"] = {group: {key: result["endpoints"]["ending"]["scores"][group][key]
                                - result["endpoints"]["opening"]["scores"][group][key]
                                for key in ("token_accuracy", "mean_token_loss")} for group in groups}
    return result


if __name__ == "__main__":
    report, history = Path("/report"), Path("/ending")
    panel_file = report / "retention-panel.json"
    if sys.argv[1:] == ["--older"]:
        panel = older_panel(history, report / "before.json")
        panel_file.write_text(json.dumps(panel, indent=2) + "\n")
        if not panel["older"]:
            print(json.dumps(dict(unavailable="No archived IDs at the opening publication.")))
            sys.exit(0)
    print(json.dumps(compare(panel_file, [
        ("opening", Path("/opening"), report / "before.json"),
        ("ending", history, report / "after.json")], history=history), allow_nan=False))
