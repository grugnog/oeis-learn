"""Score a supplied frozen target panel at both publications, outside live search."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .collector import exact_publication, extract_legacy, fixed_score, load_weights, pinned_archive
from oeis_learn.state import publication, validate_model_publication


def compare(panel_file, endpoints):
    raw = panel_file.read_bytes()
    panel = json.loads(raw)
    groups = {k: panel[k] for k in ("held_out", "older") if panel.get(k)}
    if not groups or any(len({r["entry"] for r in rows}) != len(rows) for rows in groups.values()):
        raise ValueError("expected distinct entries in each frozen target group")
    result = dict(panel_sha256=hashlib.sha256(raw).hexdigest(), endpoints={})
    for label, state, status in endpoints:
        with pinned_archive(state) as db:
            receipt, bundle_name = exact_publication(db, status)
            base = panel["publication"]
            if base["generation"] > receipt["generation"] or publication(db, base["generation"])[0] != base:
                raise ValueError("target panel belongs to a different publication history")
            with TemporaryDirectory() as work:
                path = state / f"model-{receipt['generation']:08d}.pt"
                extracted = not path.is_file()
                if extracted:
                    path = Path(work) / "model.pt"
                    extract_legacy(state / bundle_name, path, state, status)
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
    print(json.dumps(compare(Path("/panel.json"), [
        ("opening", Path("/opening"), Path("/report/before.json")),
        ("ending", Path("/ending"), Path("/report/after.json"))]), allow_nan=False))
