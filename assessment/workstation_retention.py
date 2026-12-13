"""Score a supplied frozen target panel at both publications, outside live search."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .collector import exact_publication, extract_legacy, fixed_score, load_weights, pinned_archive
from oeis_learn.state import publication, validate_model_publication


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
