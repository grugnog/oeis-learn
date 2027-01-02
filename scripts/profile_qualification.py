"""Two matched intervals. Only the private process may change qualification policy."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic
from zipfile import ZipFile, ZIP_DEFLATED

import profile_capture as host
from profile_recovery import qualification_result, read
import profile_review as review

RUN = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from profile_report import trace_evaluations
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.cli import main
arm = sys.argv.pop(1)
path = Path(sys.argv.pop(1))
root = Path(sys.argv[sys.argv.index("--state")+1])
if not (root / ".profile-clone").is_file() or arm not in ("direct", "integrated"):
    raise ValueError("qualification study requires a private clone")
CurrentArchive.share_screens = arm == "integrated"
if arm == "integrated":
    CurrentArchive.grant_policy = "prefix-fuel/v2"
with trace_evaluations(path, attempts=8):
    sys.exit(main(sys.argv[1:]))
"""

ARMS = {"direct": dict(new_screens="per_request", new_grants="direct/v1"),
        "integrated": dict(new_screens="shared", new_grants="direct/v2")}
SCHEMA = "qualification-study/v1"


def collect(profile, args):
    state, out = args.state.expanduser().absolute(), args.output
    selected = profile.source_catalog(state)
    catalog = (args.catalog or selected).expanduser().absolute()
    if (state / "launch.json").exists() and selected != catalog:
        raise ValueError("Managed catalog differs from requested catalog")
    with host.locked(state, catalog, out):
        revision = profile.output("git", "-C", profile.TOOLS.parent, "rev-parse", "HEAD")
        hip = args.device == "hip"
        if hip and profile.output("git", "-C", profile.TOOLS.parent, "status", "--porcelain"):
            raise ValueError("qualification comparison requires a clean checkout")
        # Preserve application settings in both arms. Fix capacity to the observed split.
        settings = profile.learner_options("/state", "/catalog", args.device,
                                           (2, 12, 16) if hip else (1, 1, 1))
        if "--guard-rewrites" in settings or "--compare-rewrites" in settings:
            raise ValueError("use OEIS_COMPARE_REWRITES=0 for the direct contrast")
        plan = dict(schema=SCHEMA, revision=revision, device=args.device,
                    seconds=args.seconds, warmup=args.warmup_seconds, settings=settings,
                    render=args.render_node, arms=ARMS)
        manifest = out / "manifest.json"
        if manifest.exists():
            old = read(manifest)
            if plan != old.get("plan"):
                raise ValueError("qualification settings or revision changed")
        else:
            host.write(manifest, dict(plan=plan, completed={}, attempts=[]))
        if not hip:
            return exercise(profile, state, catalog, out, revision, None)
        prior = read(manifest).get("image")
        if prior and not os.getenv("OEIS_HIP_IMAGE"):
            os.environ["OEIS_HIP_IMAGE"] = prior
        image = profile.image_id(revision)
        command = ["podman", "--runtime=crun", "run", "--rm", "--init", "--userns=keep-id",
                   "--group-add=keep-groups", "--network=none", "--device", "/dev/kfd",
                   "--device", args.render_node, "-e", f"OEIS_CODE_REVISION={revision}",
                   "-e", f"OEIS_IMAGE_DIGEST=sha256:{image}", "-e", "TMPDIR=/report",
                   "-e", "SQLITE_TMPDIR=/report"]
        for path, mount in ((state, "source"), (catalog, "catalog"), (out, "report"), (profile.TOOLS, "tools")):
            if any(ch in str(path) for ch in ",\r\n"):
                raise ValueError(f"unsupported bind path {path}")
            command += ["--mount", f"type=bind,src={path},dst=/{mount}" + ("" if mount == "report" else ",readonly")]
        subprocess.run([*command, "--entrypoint", "python3", image, "-u",
                        "/tools/profile_qualification.py", revision, image], check=True)


def partial_interval(directory):
    """Only export numeric endpoints. A torn final report is not an empty queue."""
    path = directory / "progress.jsonl"
    counts = dict(reports=0, unreadable=0)
    if not path.is_file() or path.is_symlink():
        return counts
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError
                endpoint = {k: row[k] for k in ("elapsed_seconds", "model_version", "source_errors",
                                                "worker_failures", "save_generation") if k in row}
                verification = row.get("verification", {})
                if not isinstance(verification, dict):
                    raise ValueError
                endpoint.update({k: verification[k] for k in ("pending", "pending_visible", "parked",
                                                               "guest_calls", "pairs") if k in verification})
                if ("elapsed_seconds" not in endpoint or any(type(v) not in (int, float)
                        or not math.isfinite(v) for v in endpoint.values())):
                    raise ValueError
            except (OverflowError, ValueError):
                counts["unreadable"] += 1
                continue
            counts.setdefault("first", endpoint)
            counts["last"] = endpoint
            counts["reports"] += 1
    return counts


def compact(root, manifest, inventory):
    """No paths, request bodies, checkpoint payloads, or raw attempt records."""
    plan = manifest["plan"]
    report = {k: plan[k] for k in ("schema", "revision", "device", "seconds", "warmup", "arms")}
    report.update(image=manifest.get("image"), id=manifest.get("id"), inventory=inventory,
                  settings=plan["settings"][4:], preparation_seconds=manifest.get("preparation_seconds"),
                  attempts=manifest["attempts"], completed=[], omissions=[
                      "Short intervals cannot establish sustained yield.",
                      "Both arms keep the prepared backlog, comparison duties and recipient scheduler.",
                      "New direct screens and grants vary together. No live installation.",
                      "Attempt samples are bounded. Raw progress and exception text remain local."])
    for arm, entry in manifest["completed"].items():
        data = qualification_result(root, arm, entry, manifest["id"])
        report["completed"].append(dict(
            arm=arm, before=data["before"]["generation"], after=data["after"]["generation"],
            model=[data[k]["model_version"] for k in ("before", "after")],
            split=data["split"], limitations=data["limitations"],
            versions=data["versions"], hardware=data.get("hardware"),
            state_bytes=[data[k]["state_bytes"] for k in ("initial_files", "final_files")],
            shutdown=review.numbers(data.get("shutdown", {}), ("drain_seconds", "publication_seconds")),
            storage={stage: {name: stats[name] for name in
                             ("state_bytes", "free_bytes", "wal_bytes", "recovery_bytes", "current.sqlite_bytes")
                             if name in stats} for stage, stats in data["resources"].items()},
            elapsed={k: data[k] for k in ("first_live_s", "warmup_s", "stop_to_exit_s")},
            window=review.window_record(arm, data["training"]), resources=data["resources"].get("measure")))
    report["matched"] = (len(report["completed"]) == 2 and
                         len({(r["before"], r["model"][0], tuple(r["split"])) for r in report["completed"]}) == 1)
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("study.json", json.dumps(report, sort_keys=True, allow_nan=False))
    os.replace(stream.name, root / "review.zip")


def exercise(profile, state, catalog, root, revision, image):
    from oeis_learn import archive_reader, consolidate
    manifest = root / "manifest.json"
    record = read(manifest)
    plan = record["plan"]
    if (plan["revision"] != revision or plan["schema"] != SCHEMA or plan["arms"] != ARMS or
            record.get("image", image) != image):
        raise ValueError("qualification study build changed")
    record["image"] = image
    host.write(manifest, record)
    prepared = root / "prepared"
    inventory = None
    start = monotonic()
    with archive_reader.stopped(state) as lock:
        profile.note("Verifying stopped inventory and both private restart pairs")
        try:
            inventory = consolidate.study(state, catalog, prepared, record.get("source", consolidate._PRIVATE_STUDY))
            identity = host.digest([plan, inventory["digest"], inventory["map"], image])
            if record.get("id", identity) != identity:
                raise ValueError("changed qualification input")
            record.update(id=identity, source=inventory["digest"])
            record.setdefault("preparation_seconds", monotonic() - start)
            for attempt in record["attempts"]:
                if attempt["state"] in ("preparing", "capturing"):
                    dest = root / "attempts" / attempt["arm"] / str(attempt["number"])
                    attempt.update(state="interrupted", partial=partial_interval(dest))
            host.write(manifest, record)
            profile.note(f"Verified inventory and ownership in {monotonic()-start:.0f}s")
            for arm in ARMS:
                if arm in record["completed"]:
                    qualification_result(root, arm, record["completed"][arm], identity)
                    profile.note(f"Reusing verified {arm} interval")
                    continue
                if (root/"STOP").exists():
                    raise InterruptedError("remove STOP to resume the comparison")
                attempt = dict(arm=arm, number=len(record["attempts"])+1, state="preparing")
                record["attempts"].append(attempt)
                host.write(manifest, record)
                dest = root / "attempts" / arm / str(attempt["number"])
                dest.parent.mkdir(exist_ok=True, parents=True)
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    clone = Path(tmp)
                    profile.note(f"{arm} | cloning pristine preparation")
                    paths = [p for p in prepared.rglob("*") if p.is_file()]
                    attempt["copy_seconds"] = profile.prepare(prepared, paths, tmp, ownership=True)
                    args = argparse.Namespace(mode="system", qualification_arm=arm, study_identity=identity,
                                              stop_file=root / "STOP",
                                              output=dest, echo=False, render_node=plan["render"],
                                              seconds=plan["seconds"], warmup_seconds=plan["warmup"])
                    options = list(plan["settings"])
                    options[options.index("--state")+1] = str(clone)
                    options[options.index("--catalog")+1] = str(catalog)
                    attempt["state"] = "capturing"
                    host.write(manifest, record)
                    try:
                        profile.capture(args, options)
                        if (root / "STOP").exists():
                            raise InterruptedError("remove STOP to resume the comparison")
                    except BaseException as error:
                        attempt.update(state="incomplete", error=type(error).__name__)
                        attempt["partial"] = partial_interval(dest)
                        host.write(manifest, record)
                        raise
                    receipt = dict(identity=identity, path=str(dest.relative_to(root)),
                                   generation=max(r["generation"] for r in inventory["generations"]),
                                   result=host.file_digest(dest / "result.json"))
                    qualification_result(root, arm, receipt, identity)
                    archive_reader.check_stopped(state, lock=lock)
                    attempt["state"] = "complete"
                    record["completed"][arm] = receipt
                    host.write(manifest, record)
                    compact(root, record, inventory)
        finally:
            # Refusing a different source must leave the previous archive intact.
            if inventory is not None and record.get("source") == inventory["digest"]:
                compact(root, record, inventory)
            elif not (root / "review.zip").exists() and not record.get("completed"):
                compact(root, record, None)
    profile.note(f"Inspect {root/'review.zip'} before sharing")


if __name__ == "__main__":
    import runpy
    from types import SimpleNamespace
    exercise(SimpleNamespace(**runpy.run_path("/tools/profile-hip.py")),
             Path("/source"), Path("/catalog"), Path("/report"), *sys.argv[1:])
