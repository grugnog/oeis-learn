"""T233 checks run inside the exact T232 image, once per process."""
import hashlib
import json
import sqlite3
import time
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path

from assessment import collector
from oeis_learn import _native, clean_state, compact, maintenance, qualification
from oeis_learn.archive_reader import open_reader, publication
from oeis_learn.learning import compact_weights_digest
from oeis_learn.state import ArchivedEvidence


def match_chunks(path, expected):
    """Compare raw bytes against the reviewed T232 chunk list, without unpacking a copy."""
    compact.require_checkpointed(path)
    with path.open("rb") as stream:
        for i, key in enumerate(expected):
            if hashlib.sha256(stream.read(16 << 20)).hexdigest() != key:
                raise ValueError(f"changed rollback file {path}, block {i}")
            if (i + 1) % 512 == 0:
                print(f"{path} checked {i+1}/{len(expected)} blocks", flush=True)
        if stream.read(1):
            raise ValueError(f"extended rollback file {path}")
    return path.stat().st_size


def inspect_model(root, db, number, checksums):
    """Keep file, publication, tensor and load evidence distinct for pre-digest writers."""
    row = dict(generation=number)
    try:
        if db is None:
            raise ValueError("no readable archive")
        pin, summary, _ = publication(db, number)
        row.update(publication=pin, published_tensor=summary.get("compact_weights_sha256"))
    except (ValueError, TypeError, sqlite3.Error) as exc:
        pin = None
        row["publication_error"] = str(exc)
    for kind in ("generation", "model"):
        path = root / f"{kind}-{number:08d}.pt"
        expected = checksums.get(path.name)
        item = row[kind + "_file"] = dict(present=path.is_file(), snapshot_sha256=expected)
        if not item["present"]:
            continue
        if path.is_symlink():
            raise ValueError(f"redirected model file {path}")
        digest = collector.file_digest(path)
        item.update(sha256=digest, snapshot_match=digest == expected if expected else None)
        if kind == "generation":
            item["checkpoint_match"] = digest == pin["checkpoint_digest"] if pin else None
            continue
        try:
            learner, model, actual = collector.load_weights(path)
            if actual != digest:
                raise ValueError("model changed during inventory")
            tensor = compact_weights_digest(model)
            stored = row.get("published_tensor")
            item.update(tensor_sha256=tensor, tensor_match=tensor == stored if stored else None,
                        publication_match=model.get("publication") == pin if pin else None)
            revision = (pin or model.get("publication") or {}).get("catalog_revision")
            if revision:
                item["score"] = collector.fixed_score(learner, revision, dict(
                    entry="A001477", visible=[[str(i), str(i)] for i in range(20)],
                    tokens=json.loads(_native.tokens("(program (return $index))"))))
        except Exception as exc:
            item["load_error"] = f"{type(exc).__name__}: {exc}"[:500]
    model = row["model_file"]
    if not model["present"]:
        outcome = "no compact file"
    elif model.get("load_error"):
        outcome = "load or score failed"
    elif any(model.get(k) is False for k in ("snapshot_match", "tensor_match", "publication_match")):
        outcome = "mismatch"
    elif model.get("tensor_match") and model.get("publication_match"):
        outcome = "published tensors"
    elif model.get("snapshot_match"):
        outcome = "snapshot only"
    else:
        outcome = "unconfirmed"
    return dict(row, outcome=outcome)


def legacy_inventory(root, manifest):
    snapshot = root / "snapshot.json"
    checksums = {}
    if snapshot.exists():
        if manifest:
            match_chunks(snapshot, manifest)
        checksums = clean_state.read_json(snapshot).get("sha256", {})
    numbers = set()
    for path in root.glob("*-????????.pt"):
        if path.stem.startswith(("model-", "generation-")) and path.stem[-8:].isdigit():
            numbers.add(int(path.stem[-8:]))
    archive_error = None
    with ExitStack() as stack:
        try:
            compact.require_checkpointed(root / "archive.sqlite")
            db = stack.enter_context(closing(open_reader(root, immutable=True)))
            numbers.update(r[0] for r in db.execute("SELECT id FROM generations"))
        except (sqlite3.Error, ValueError) as exc:
            db, archive_error = None, str(exc)
        rows = [inspect_model(root, db, n, checksums) for n in sorted(numbers)]
    return dict(snapshot_anchored=bool(manifest and checksums), rows=rows, archive_error=archive_error,
                outcomes=dict(Counter(r["outcome"] for r in rows)))


def score_current(state, pin, status, learner):
    digest = compact_weights_digest(learner)
    if digest != status.get("compact_weights_sha256"):
        raise ValueError("checkpoint weights differ from the published tensor digest")
    path = state / f"model-{pin['generation']:08d}.pt"
    # Exports are best-effort. Keep the full checkpoint and report a missing companion.
    if not path.is_file():
        return dict(pin, missing=path.name, compact_weights_sha256=digest)
    if path.is_symlink():
        raise ValueError(f"redirected model file {path}")
    return collector.preserved_score(path, dict(pin, compact_weights_sha256=digest))


def preflight(paths, report):
    source, target = report["source"], report["training"]["publication"]
    pin = report["pin"]
    if (_native.CatalogReader(str(paths["catalog"])).revision != source["catalog_revision"]
            or pin["guest"] != hashlib.sha256(_native.guest_bytes()).hexdigest()
            or pin["limits"] != maintenance.LIMITS or pin["rules"] != list(_native.REWRITE_RULES)
            or pin["version"] != _native.STRUCTURAL_REWRITE_VERSION or pin["policy"] != qualification.POLICY):
        raise ValueError("different catalog, guest or qualification settings")
    manifest = clean_state.read_json(paths["cold"] / "manifest.json")
    print("Checking rollback archive, checkpoint and lineage", flush=True)
    rollback = {}
    for name, key in [("source/archive.sqlite", "source"), ("source.history/lineage.sqlite", "prior")]:
        rollback[name] = match_chunks(paths[key] / Path(name).name, manifest[name])
    clean_state.verified_head(paths["source"], source)
    print("Checking trained checkpoint and every rebuilt lineage reference", flush=True)
    state = paths["candidate"]
    status, bundle = clean_state.verified_head(state, target)
    block = bundle["training_block"]
    if (bundle["rebuild_source"] != pin or status["rebuild_source"] != pin
            or any(block[k] != report["training"][k] for k in ("plan", "steps", "before", "after"))):
        raise ValueError("trained continuation changed")
    with closing(open_reader(state, immutable=True)) as db:
        if ArchivedEvidence(db, None).validate_members(target["generation"]) != bundle["membership_digest"]:
            raise ValueError("candidate membership changed")
        clean_state.check_lineage(db, paths["history"], pin["inputs"])
    model = score_current(state, target, status, bundle["learner"])
    del bundle
    print("Scoring retained copies and inventorying both older roots", flush=True)
    collector.verify_preserved(paths["models"], report["copies"])
    legacy = {}
    for key in ("original", "old"):
        if key not in paths:
            legacy[key] = dict(skipped="unavailable or not in reviewed inventory")
            continue
        try:
            expected = manifest.get("origin/original/snapshot.json") if key == "original" else None
            legacy[key] = legacy_inventory(paths[key], expected)
        except Exception as exc:
            legacy[key] = dict(error=f"{type(exc).__name__}: {exc}"[:500])
    clean_state.write_json(paths["out"] / "legacy.json", legacy)
    return dict(rollback_bytes=rollback, inputs=pin["inputs"], model=model, copies=len(report["copies"]),
                legacy={k: v.get("outcomes", v) for k, v in legacy.items()})


def learn(paths, report, device):
    from oeis_learn.run import Run

    state = paths["candidate"]
    target = report["training"]["publication"]
    print("Starting ordinary discovery on the selected database", flush=True)
    with closing(Run(paths["catalog"], state, device, auto_workers=True, proposal_batch_size=64,
                     training_batch_size=32, archive_transfer=True, cross_target_matching=True)) as run:
        if (publication(run.archive.db, run.archive.generation)[0] != target
                or run.writer.version != target["model_version"] or run.withdrawal):
            raise ValueError("failed to recover the selected training publication exactly")
        print("Waiting for a released page and an optimizer update", flush=True)
        pages = run.training_metrics["released_pages"]
        deadline = time.monotonic() + 600
        while run.training_metrics["released_pages"] == pages or run.writer.version == target["model_version"]:
            if time.monotonic() >= deadline:
                raise TimeoutError("no ordinary discovery update within 600 s")
            run.batch()
        update = dict(parent=target, model_version=run.writer.version, device=device,
                      pages=run.training_metrics["released_pages"] - pages, auto_workers=True)
        print("Saving the discovery update", flush=True)
        clean_state.write_json(paths["out"] / "intent.json", update)
        run.save()
    return dict(update, publication=clean_state.selected(state, None)[0])


def reopen(paths, report, device):
    from oeis_learn.run import Run

    state = paths["candidate"]
    target = report["training"]["publication"]
    update = clean_state.read_json(paths["out"] / "intent.json")
    print("Recovering the saved update and replaying an audit", flush=True)
    with closing(Run(paths["catalog"], state, device, inspect_only=True)) as run:
        db = run.archive.db
        saved, status, _ = publication(db, run.archive.generation)
        if (update["parent"] != target or saved["generation"] != target["generation"] + 1
                or publication(db, target["generation"])[0] != target
                or saved["model_version"] != run.writer.version or saved["model_version"] != update["model_version"]
                or run.writer.version <= target["model_version"] or update["pages"] < 1):
            raise ValueError("failed to reopen the exact first live update")
        key = next(iter(run.archive.representatives.values()))[-1]
        row = db.execute("SELECT * FROM qualification_audits WHERE id=?", (key,)).fetchone()
        audit = qualification.AuditRow(*row)
        verdict = ArchivedEvidence(db, run.reader).replay_audit(audit, run.archive.revision)
        if verdict["outcome"] != "pass" or verdict.get("replay_changed"):
            raise ValueError(f"independent replay failed for {audit.entry}")
        model = score_current(state, saved, status, run.inspected_bundle["learner"])
    return dict(update, publication=saved, replay="pass", entry=audit.entry, model=model)


def run(phase, paths, report, *, device):
    if device == "hip":
        import torch
        if (not torch.version.hip or not torch.cuda.is_available()
                or _native.build_revision() != report["revision"] or _native.DEFAULT_FUEL != 16_000_000):
            raise ValueError("HIP, build or fuel check failed")
    with clean_state.private_history(paths["history"], paths["history"]):
        if phase == "preflight":
            return preflight(paths, report)
        if phase == "retained":
            if __package__:
                from .review_004_check import verify
            else:
                from review_004_check import verify
            return verify(paths, report)
        return {"learn": learn, "reopen": reopen}[phase](paths, report, device)


if __name__ == "__main__":
    import sys

    phase = sys.argv[1]
    request = clean_state.read_json(Path("/out/input.json"))
    result = run(phase, {k: Path(v) for k, v in request["paths"].items()}, request["report"], device="hip")
    clean_state.write_json(Path("/out") / (phase + ".json"), result)
