"""Exercise the latest and fallback recovery paths on isolated, disposable copies."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time

if __package__:
    from . import checkpoint_overlap as audit, verify_migrated_run as base
else:
    import checkpoint_overlap as audit
    import verify_migrated_run as base


def replay(catalog, points, record, publisher):
    from oeis_learn import checkpoint_reports, evidence

    # Exercise an entire small entry with an empty cache. This is a reproducible
    # probe in addition to the reviewed prefix, not an all-entry replay.
    entry, = publisher.db.execute(
        "SELECT entry FROM recipient_verdicts GROUP BY entry ORDER BY count(*),entry LIMIT 1").fetchone()
    rows = checkpoint_reports.replay(catalog, points.root.parent/"prompts", entry, record, publisher)
    if not rows or any(row["outcome"] != "pass" for row in rows):
        raise ValueError("generation-one replay failed")
    score = evidence._score_pinned(points, record)
    # Retirement replaces a bundle with a compact scoring model.
    for field in ("file", "sha256"):
        del score[field]
    return dict(generation=record["generation"], entry=entry, rows=len(rows),
                receipts=base.digest(rows), score=score)


def cut(run):
    points = run.archive.points
    row = points.head
    step = row["summary"]["verification"]["learning_step"]
    learner = base.learner_snapshot(run)
    if (run.execution_full or row["generation"] != run.archive.generation
            or row["compact_weights_sha256"] != learner["weights"]
            or row["summary"]["model_version"] != learner["model_version"]
            or row["step_history"]["last"] != step):
        raise ValueError("incomplete learner or missing history")
    return dict(generation=row["generation"], parent=row["parent"], work=row["work"],
                record=base.digest(row), slot=row["evidence"]["slot"], learning_step=step,
                rng=base.digest(run.learning_rng.getstate()), **learner)


def advance(run, root, space, parent, generation):
    print(f"Continuing from {parent['generation']} to {generation}", flush=True)
    # Repeat the lost update on the fallback before doing the same next work.
    steps = generation - parent["generation"]
    for _ in range(steps):
        run.update_learner(8, 8)
    base.before_write(root, space, parent["generation"], 1, state=run.archive.points.root.parent)
    run.save()
    saved = cut(run)
    if (saved["parent"] != [parent["generation"], parent["work"]] or saved["slot"] == parent["slot"]
            or saved["generation"] != generation or run.archive.points._watermark() != generation
            or any(saved[k]-parent[k] != steps for k in ("optimizer_steps", "learning_step", "model_version"))
            or saved["examples"] <= parent["examples"] or saved["weights"] == parent["weights"]):
        raise ValueError("unexpected recovery publication or learner progress")
    return saved


def seed(root, catalog, device, space, proof):
    with closing(base.open_run(root, catalog, device, generation=1)) as run:
        initial = base.snapshot(run)
        audit.check_initial(initial, proof)
        points = run.archive.points
        audit.check_prefix(points.evidence, initial)
        inventory = base.inventory_facts(points)
        print("Checking generation-one replay and score", flush=True)
        probe = replay(catalog, points, points.head, run.archive.publisher)
        previous = dict(initial, work=points.head["work"])
        saves = []
        for generation in (2, 3):
            previous = advance(run, root, space, previous, generation)
            saves.append(previous)
    return dict(initial=initial, inventory=inventory, replay=probe, saves=saves)


def landed(root):
    return root/"home"/"oeis-state"


def relocate(root, target, start, generation, space):
    """Copy only portable inputs. Withhold the entire peer, keeping its marker and watermark."""
    source = root/"state"
    recovery = source/"recovery"
    missing, = (s for s in start["saves"] if s["generation"] != generation)
    marker, = recovery.glob(f"{missing['generation']:016d}-*.commit")
    row = json.loads(base.read(marker, 8 << 20))
    if base.digest(row) != missing["record"] or "ranges" in row:
        raise ValueError("changed or non-standalone recovery pair")
    omit = {recovery/(row[k] + (".replica" if row.get(k+"_replica") else "")) for k in ("work", "learner")}
    shards = set(recovery.glob(f"*.{missing['slot']}.parquet"))
    if (len(shards) != start["inventory"]["shards"] or not shards or len(omit) != 2
            or not all(path.is_file() and path.parent == recovery for path in omit)):
        raise ValueError("incomplete pair before relocation")
    omit.update(shards)
    tree = base.inventory(source)
    include = {"prompts", "recovery", "recovery-generation", "migration.json", "installation.json", "requests.sqlite"}
    paths = [p for p in tree if p.relative_to(source).parts[0] in include and p not in omit and p.is_file()]
    remaining = sum(tree[p][2] for p in paths)
    guard = space["reserve_bytes"] + 6 * space["image_bytes"]
    landed(target).parent.mkdir()
    for i, path in enumerate(paths):
        base.check_space(target, remaining, guard, len(paths)-i+256)
        dest = target/"state"/path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        remaining -= tree[path][2]
    (target/"state").rename(landed(target))
    return dict(missing=missing["generation"], shards=len(shards), files=len(paths),
                bytes=sum(tree[p][2] for p in paths))


def survive(root, catalog, device, space, start, generation):
    from oeis_learn.run import Run

    expected, = (s for s in start["saves"] if s["generation"] == generation)
    rejected = [(3, "missing work segment")] if generation == 2 else []
    # The ordinary restart guard must continue to reject any fallback.
    with closing(Run(catalog, landed(root), device, fast_workers=1, solver_workers=1, check_workers=1,
                     proposal_batch_size=64, training_batch_size=32, maintenance="off", attempt_sample_hours=0)) as run:
        points = run.archive.points
        if run.archive.rejected != rejected or points._watermark() != 3 or cut(run) != expected:
            raise ValueError("unexpected survivor or rejection reason")
        audit.check_prefix(points.evidence, start["initial"])
        saved = advance(run, root, space, expected, 4)
        if points.head.get("rejected", []) != [list(reason) for reason in rejected]:
            raise ValueError("lost rejection record")
        return saved


def reopen(root, catalog, device, start, continued):
    from oeis_learn import state, training_snapshot

    with closing(base.open_run(root, catalog, device, generation=4, state=landed(root))) as run:
        snapshot = base.snapshot(run)
        if (cut(run) != continued or any(snapshot[k] != start["initial"][k] for k in ("history", "events", "identity"))):
            raise ValueError("different recovery after fresh restart")
        audit.check_prefix(run.archive.points.evidence, start["initial"])
        first = start["initial"]["learning_step"]
        steps = [training_snapshot.learning_step(run.archive.db, n) for n in range(first+1, first+4)]
        if any(not step or step["step"] != first+i for i, step in enumerate(steps, 1)):
            raise ValueError("missing ordered support receipts")
    print("Checking offline generation-one replay and scoring after rotation", flush=True)
    points = state.RecoveryPoints(landed(root))
    with points.publication(1) as (record, owner):
        probe = replay(catalog, points, record, owner)
    if probe != start["replay"]:
        raise ValueError("changed historical replay or score")
    return dict(checkpoint=continued, replay=probe, support=base.digest(steps))


def compare(branches):
    latest, fallback = branches
    fields = ("weights", "model_version", "examples", "optimizer_steps", "learning_step", "rng")
    if (latest["support"] != fallback["support"] or latest["replay"] != fallback["replay"]
            or any(latest["checkpoint"][k] != fallback["checkpoint"][k] for k in fields)):
        raise ValueError("recovered learning diverged")


def guest(action, root=base.TRIAL, catalog=base.CATALOG):
    pins = json.loads(base.read(root/"inputs.json", 8 << 20))
    base.candidate_build(pins)
    proof = audit.audit_mode(pins)
    if not proof:
        raise ValueError("missing reviewed initial audit")
    space = json.loads(base.read(root/"space.json"))
    device = pins["device"]
    if action == "seed":
        result = seed(root, catalog, device, space, proof)
    else:
        start = pins["start"]
        audit.check_initial(start["initial"], proof)
        if action == "survive":
            result = survive(root, catalog, device, space, start, pins["generation"])
        elif action == "reopen":
            continued = json.loads(base.read(root/"survive.json"))
            result = reopen(root, catalog, device, start, continued)
        else:
            raise ValueError("unknown recovery action")
    base.write(root/(action+".json"), result)


def local_image(revision, parent, candidate):
    """Rebuild a missing trial image without changing the training image tags."""
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected a full reader revision")
    if not re.fullmatch("[0-9a-f]{64}", candidate):
        raise ValueError("expected a full trial image ID")
    status = subprocess.run(["podman", "image", "exists", candidate])
    if status.returncode not in (0, 1):
        status.check_returncode()
    image = candidate if status.returncode == 0 else None
    if not image:
        print(f"Building missing reader at {revision}", flush=True)
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            directory = Path(tmp)
            context = directory/"context"
            context.mkdir()
            archive = directory/"source.tar"
            subprocess.run(["git", "-C", str(audit.REPO), "archive", "-o", str(archive), revision], check=True)
            subprocess.run(["tar", "-xf", str(archive), "-C", str(context)], check=True)
            iid = directory/"image.id"
            subprocess.run(["podman", "build", "--layers", "--iidfile", str(iid), "--build-arg",
                            "OEIS_CODE_REVISION="+revision, "--target", "storage-comparison", str(context)], check=True)
            image = base.read(iid).decode().strip().removeprefix("sha256:")
    base.inspect_image(image, revision)
    return [revision, image]


def invoke(action, result, root, catalog, build, *, installed=None):
    if action in ("prepare", "survive"):
        (root/"tmp").mkdir()
    print(f"Starting {result['phase']}", flush=True)
    started = time.monotonic_ns()
    device = "cpu" if action == "prepare" else result["device"]
    cmd = base.container(root, catalog, *build, Path(base.__file__).resolve(), device=device,
                         installed=installed, recovery=None if installed else action)
    try:
        subprocess.run(cmd, check=True)
        name = "space" if installed else action
        return json.loads(base.read(root/(name+".json")))
    finally:
        result["seconds"][result["phase"]] = round((time.monotonic_ns()-started)/1e9, 3)


def exercise(out, result, approved, new, catalog, request, reserve, approval):
    build = request["build"]
    installer = [build["build"]["revision"], build["image"].removeprefix("sha256:")]
    marker = json.loads(base.read(new/"installation.json"))["marker"]
    device = result["device"]
    proof = audit.approved(*installer, device, Path(marker).stem[17:], approved["candidate"])
    base.inspect_image(installer[1], installer[0])
    candidate = local_image(approved["candidate"], out, candidate=approved["image"])
    result.update(installer=installer, candidate=candidate, approval=approval, audit=proof)
    pins = dict(approval=approval, build=build, drivers=request["drivers"], reserve=reserve,
                device=device, candidate=candidate, overlap="reviewed", review=proof)
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        root = Path(scratch)
        result["phase"] = "authenticate installation and copy"
        base.write(root/"inputs.json", pins)
        space = invoke("prepare", result, root, catalog, installer, installed=new)
        result["space"] = space
        if space["reserve_bytes"] < reserve:
            raise ValueError("recovery reserve was reduced")
        result["phase"] = "original probe and two saves"
        start = invoke("seed", result, root, catalog, candidate)
        audit.check_initial(start["initial"], proof)
        base.check_facts(start["inventory"], new, start["initial"])
        if (start["initial"]["weights"] != start["replay"]["score"]["compact_weights_sha256"]
                or [s["generation"] for s in start["saves"]] != [2, 3]):
            raise ValueError("unexpected initial model or rotation")
        result.update(start=start, branches=[])
        for generation in (3, 2):
            with tempfile.TemporaryDirectory(dir=out) as directory:
                case = Path(directory)
                result["phase"] = f"relocate generation {generation}"
                damage = relocate(root, case, start, generation, space)
                base.write(case/"inputs.json", dict(pins, start=start, generation=generation))
                base.write(case/"space.json", space)
                result["phase"] = f"continue from generation {generation}"
                saved = invoke("survive", result, case, catalog, candidate)
                result["phase"] = f"restart and replay from generation {generation}"
                fresh = invoke("reopen", result, case, catalog, candidate)
                parent = start["saves"][generation-2]
                if (fresh["checkpoint"] != saved or saved["generation"] != 4
                        or saved["parent"] != [generation, parent["work"]] or fresh["replay"] != start["replay"]):
                    raise ValueError("wrong recovery branch or historical replay")
                result["branches"].append(dict(fresh, relocation=damage))
        compare(result["branches"])


def verify(work, parent):
    approved = json.loads(base.read(audit.REPO/"specs/010-reduce-discovery-storage/recovery-inputs.json"))
    result = dict(format="private-recovery/v1", device="hip", status="failed", phase="check images", seconds={})
    out = None
    try:
        exchanged = (work/"new/archive.sqlite").is_file()
        with base.protected(work, parent, exchanged=exchanged) as inputs:
            result["default_location"] = exchanged
            out = Path(tempfile.mkdtemp(prefix="oeis-recovery.", dir=parent))
            print(f"Private recovery report in {out/'recovery.json'}", flush=True)
            with base.monitor(out, result):
                exercise(out, result, approved, *inputs)
            if result["minimum_free_bytes"] < result["space"]["reserve_bytes"]:
                raise ValueError("private recovery crossed the reserve")
            result["phase"] = "recheck protected inputs"
        result.update(status="complete", phase="verified")
    except BaseException as error:
        result["error"] = type(error).__name__
        raise
    finally:
        if out is not None:
            base.write(out/"recovery.json", result)
    print(f"Both survivors verified. Report in {out/'recovery.json'}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--approved-copy", required=True, type=Path, metavar="MIGRATION_WORKSPACE",
                        help="authorize learning, simulated loss and recovery on detached copies only")
    work = parser.parse_args(argv).approved_copy
    if not work.is_absolute():
        parser.error("expected an absolute migration workspace")
    if subprocess.check_output(["git", "-C", str(audit.REPO), "status", "--porcelain"]):
        parser.error("use a clean checkout for the recovery trial")
    os.umask(0o077)
    verify(work, Path(os.environ.get("OEIS_STORAGE_ROOT", work.parent)))


if __name__ == "__main__":
    def cancel(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    main()
