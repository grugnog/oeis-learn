"""Read-only T234 review. Only private, disposable copies may train or save."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import traceback
import zipfile
from contextlib import ExitStack
from pathlib import Path

if __package__:
    from . import maintain_004, switch_004 as switch
else:
    import maintain_004
    import switch_004 as switch

RECEIPT = "2fcbf70ac43828cbad3c77d1a58953651401201d88fef9835b0052ac7701921c"
# A361374, G46 in the predecessor archive.
FAILURE = "a2d6beb79bba4dceb9d136f94d83fc2d7e7e715d460e192cd42f0c5a6c9c1551"
LOST = dict(run_id="675b6cdf05d24ece99805c8a45003da6", first=1, last=80)
GIB = switch.GIB


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def resources(image):
    """Keep only image identifiers, references and mount sources. Never collect environment data."""
    def podman(*args):
        return json.loads(subprocess.check_output(["podman", *args], text=True))

    images = podman("images", "--all", "--no-trunc", "--format", "json")
    containers = []
    for row in podman("ps", "--all", "--no-trunc", "--format", "json") or []:
        key = row.get("Id") or row["ID"]
        mounts = podman("container", "inspect", "--format", "{{json .Mounts}}", key)
        ref = row.get("ImageID") or podman("container", "inspect", "--format", "{{json .Image}}", key)
        containers.append(dict(id=key, ImageID=ref, state=row.get("State"),
                               mounts=[m["Source"] for m in mounts or [] if m.get("Source")]))
    return dict(images=image_inventory(images, containers, image), containers=containers)


def image_inventory(images, containers, pin):
    used = {c["ImageID"].removeprefix("sha256:") for c in containers}
    unique = {}
    for row in images:
        key = (row.get("Id") or row["ID"]).removeprefix("sha256:")
        item = unique.setdefault(key, dict(id="sha256:" + key, names=[], used=key in used,
                                           size=row.get("Size"), pinned="sha256:" + key == pin))
        item["names"] = sorted(set(item["names"]).union(row.get("Names") or ()))
        item["used"] |= row.get("Containers") != 0
    result = []
    for item in unique.values():
        names = item["names"]
        if not item["pinned"] and not any("oeis" in n for n in names):
            continue
        stale = len(names) == 1 and re.fullmatch(r"localhost/oeis-learn:requalification-[a-f0-9]{12}", names[0])
        item["propose"] = bool(stale and not item["used"] and not item["pinned"]
                               and re.fullmatch("sha256:[0-9a-f]{64}", item["id"]))
        result.append(item)
    return sorted(result, key=lambda i: i["id"])


def rollback_match(path, prior, earlier, allocated):
    # A rename changes the root's ctime and pathname. Pin G84 by its four
    # T233 file identities and the two earlier roots by their recorded move
    # and T232 allocation. All still require review of the new member list.
    if path.name != "g84":
        return (prior.get("moved", {}).get(path.name) == str(path)
                and earlier.get(str(path.parents[2] / path.name), {}).get("allocated") == allocated)
    if prior.get("predecessor") != str(path):
        return False
    try:
        names = ("writer.lock", "archive.sqlite", f"generation-{prior['source_generation']:08d}.pt",
                 "history/lineage.sqlite")
        return [switch.identity(path / name) for name in names] == prior["source_files"]
    except (OSError, ValueError):
        return False


def inventory(state, prior, runtime, preserved):
    """Proposals for human review only. Never issue removal instructions or follow aliases."""
    home, rollback = state.parent, state / "rollback"
    known = {i["path"]: i for i in prior["items"]}
    roots = {p for pattern in ("oeis-004-*", "oeis-state*", "oeis-clean-*") for p in home.glob(pattern)}
    if not rollback.is_symlink() and rollback.is_dir():
        roots.update(rollback.iterdir())
    containers, mounts = [], set()
    for container in runtime["containers"]:
        relevant = [p for p in (Path(m).resolve() for m in container["mounts"])
                    if any(p == r or p in r.parents or r in p.parents for r in roots)]
        if relevant:
            mounts.update(relevant)
            containers.append(dict(container, mounts=list(map(str, relevant))))
    items, proposals = [], []
    for path in sorted(roots):
        row = dict(path=str(path), proposed_bytes=0)
        items.append(row)
        if path.is_symlink():
            row.update(alias=os.readlink(path), protected=["link, keep until its target is reviewed"])
            continue
        if (path == state or str(path) == prior.get("work") or str(path) in prior.get("required", ())
                or not path.is_dir()):
            row.update(protected=["active installation, operator records or non-directory"])
            continue
        if path.parent != rollback and str(path) not in known:
            row.update(protected=["outside reviewed roots"])
            continue
        members = []
        item = maintain_004.inspect_item(path, [], members=members, exclusive=True)
        reasons = set(item["protected"]) - {"outside disposable roots", "potential evidence"}
        if path.parent == rollback and path.name in ("g84", "oeis-clean-105", "oeis-state.old"):
            role = "superseded installation including full rollback checkpoints"
            if reasons or not rollback_match(path, prior, known, item["allocated"]):
                reasons.add("unconfirmed T233 relocation or changed rollback")
        elif path.name.startswith(("oeis-004-review-", "oeis-004-rehearsal-", "oeis-004-code-")):
            role = "workstation test or code copy"
            if known.get(str(path), {}).get("identity") != item["identity"]:
                reasons.add("new or changed since T232")
        else:
            role = "unidentified"
            reasons.add("outside reviewed roots")
        if any(m == path or m in path.parents or path in m.parents for m in mounts):
            reasons.add("container dependency")
        if runtime.get("unavailable"):
            reasons.add("unverified container dependencies")
        if os.path.ismount(path):
            reasons.add("mount point")
        for member in members:
            name = Path(member["name"]).name
            if re.fullmatch(r"tested(-v2)?\.sqlite([.-].*)?", name):
                member["role"] = "disposable search cache"
            elif name.endswith(("-wal", "-journal")) and member["size"]:
                reasons.add("uncheckpointed database")
            elif name.endswith((".tar", ".tar.gz", ".tgz", ".zip")) and name != "review.zip":
                reasons.add("unclassified archive")
        if not reasons:
            switch.log(f"Checking {path}, {item['allocated']/GIB:.2f} GiB allocated")
            for member in members:
                if member["name"].lower().endswith((".pt", ".pth", ".ckpt", ".safetensors")):
                    member["sha256"] = digest(path / member["name"])
                    if member["sha256"] not in preserved:
                        reasons.add("unverified model or checkpoint")
            if maintain_004.inspect_item(path, [], exclusive=True) != item:
                reasons.add("changed during inventory")
        row.update(role=role, identity=item["identity"], allocated=item["allocated"],
                   shared=item["shared"], protected=sorted(reasons), members=members)
        if not reasons and item["allocated"]:
            row["proposed_bytes"] = item["allocated"]
            proposals.append(dict(path=str(path), identity=item["identity"], bytes=item["allocated"]))
    dependencies = [str(state / name) for name in ("archive.sqlite", "history", "launch.json",
                    "models", "models.json", "cold", "records", "operations")]
    dependencies.extend(prior.get("required", []))
    return dict(review_only=True, items=items, proposals=proposals, dependencies=dependencies,
                expected_bytes=sum(p["bytes"] for p in proposals), images=runtime["images"],
                containers=containers)


def inputs(state, approval, receipt):
    records = switch.directory(state / "records")
    review = records / "review.zip"
    selected = records / "switch.json"
    if digest(review) != approval or digest(selected) != receipt:
        raise ValueError("changed T232 review or T233 selection")
    with zipfile.ZipFile(review) as archive:
        build, pin, copies, prior = [json.loads(archive.read(k + ".json"))
                                     for k in ("summary", "pin", "models", "inventory")]
    installed = switch.read(selected)
    launch = switch.read(state / "launch.json")
    if (installed["stage"] != "verified" or build["stage"] != "verified"
            or launch != installed["launch"] or launch["approval"] != approval
            or launch["state"] != str(state) or launch["history"] != str(state / "history")
            or launch["history_roots"] or launch["target"] != build["training"]["publication"]
            or any(launch[k] != build[k] for k in ("image", "revision", "source"))
            or copies != switch.read(state / "models.json")):
        raise ValueError("wrong active installation or preserved model list")
    current = switch.head(state)
    activated = installed["reopen"]["publication"]
    if (current["generation"] < activated["generation"] or
            any(current[k] != activated[k] for k in ("run_id", "catalog_revision", "source_revision"))):
        raise ValueError("unexpected active publication")
    manifest = state / "cold/manifest.json"
    if digest(manifest) != build["history"]["manifest_sha256"]:
        raise ValueError("changed cold manifest")
    blocks = switch.read(manifest)
    if sorted(blocks) != sorted(build["history"]["files"]):
        raise ValueError("unexpected cold file list")
    prior.update(moved=installed["moved"], predecessor=installed["predecessor"],
                 source_files=installed["rollback"]["source_files"], source_generation=build["source"]["generation"],
                 required=[launch["catalog"], prior["work"], launch["image"]])
    report = dict(image=build["image"], revision=build["revision"], source=build["source"], pin=pin,
                  manifest=build["history"]["manifest_sha256"], activated=activated,
                  entry=installed["reopen"]["entry"], copies=copies, training=dict(publication=current),
                  audit=FAILURE)
    catalog = switch.directory(Path(launch["catalog"]), owned=False)
    if catalog == state or catalog in state.parents or state in catalog.parents:
        raise ValueError("catalog and state overlap")
    return report, prior, blocks, catalog


def active_inputs(state, n):
    yield state / "archive.sqlite"
    yield state / "history/lineage.sqlite"
    for i in (n-1, n):
        yield state / f"generation-{i:08d}.pt"
    for i in range(1, n+1):
        yield state / f"model-{i:08d}.pt"


def retained_inputs(state, report, blocks):
    retained = [state / name for name in ("writer.lock", "launch.json", "records/switch.json",
                "records/review.zip", "models.json", "cold/manifest.json")]
    retained.extend(state / "models" / row["file"] for row in report["copies"])
    retained.extend(state / "cold" / (key + ".z") for keys in blocks.values() for key in keys)
    return retained


def copy_active(state, paths, files):
    paths["candidate"].mkdir()
    paths["history"].mkdir()
    for path in files:
        dest = paths["candidate" if path.parent == state else "history"] / path.name
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", path, dest], check=True)
    (paths["candidate"] / "writer.lock").touch()


def identities(state, files):
    if os.path.lexists(state / "switch.pending"):
        raise ValueError("incomplete selection")
    for name in ("archive.sqlite", "history/lineage.sqlite"):
        for suffix in ("-wal", "-journal"):
            path = state / (name + suffix)
            if path.is_symlink() or path.exists() and path.stat().st_size:
                raise ValueError("stop training and checkpoint the databases first")
    result = {}
    for path in files:
        if path.resolve() != path:
            raise ValueError(f"missing or redirected input {path}")
        result[path] = switch.identity(path)
    return result


def package(out, summary, listing, logs):
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as target:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in (("summary", summary), ("inventory", listing)):
                archive.writestr(name + ".json", json.dumps(data, sort_keys=True))
            for path in logs.glob("*.log"):
                if path.is_file() and not path.is_symlink():
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 65536))
                        archive.writestr(path.name, stream.read())
    os.replace(target.name, out / "review.zip")
    switch.log(f"Return {out}/review.zip for review. No installation or test data removed.")


def review(state, out, approval, receipt):
    switch.directory(out)
    if state == out or state in out.parents:
        raise ValueError("review output inside active state")
    started = time.monotonic()
    result = dict(stage="blocked", removed_bytes=0, operator=os.environ.get("OEIS_004_REVISION"),
                  approval=approval, selection=receipt)
    listing = dict(review_only=True, proposals=[], expected_bytes=0)
    with tempfile.TemporaryDirectory(dir=out) as temp, ExitStack() as stack:
        scratch = Path(temp)
        logs = scratch / "report"
        logs.mkdir()
        try:
            switch.directory(state)
            switch.lock(stack, state.with_name("oeis-state.launch.lock"))
            switch.lock(stack, state / "writer.lock", shared=True)
            switch.log("Checking stopped installation, image and the T232 and T233 receipts")
            for name in ("history", "cold", "models"):
                switch.directory(state / name)
            report, prior, blocks, catalog = inputs(state, approval, receipt)
            switch.verify_image(report)
            live = report["training"]["publication"]
            result.update(publication=live, revision=report["revision"], image=report["image"])
            if receipt == RECEIPT:
                result["accepted_lost"] = LOST
            copy = list(active_inputs(state, live["generation"]))
            paths = dict(candidate=scratch / "state", history=scratch / "history", out=logs,
                         catalog=catalog, models=state / "models", cold=state / "cold")
            retained = retained_inputs(state, report, blocks)
            before = identities(state, copy + retained)
            size = sum(p.stat().st_size for p in copy)
            restore = sum(len(blocks[k]) for k in ("source/archive.sqlite", "source.history/lineage.sqlite")) * (16 << 20)
            reserve = 16 * GIB if receipt == RECEIPT else 0
            required = size + max(restore, 6 * copy[2].stat().st_size) + reserve
            free = shutil.disk_usage(out).free
            result.update(copy_bytes=size, required_bytes=required, free_bytes=free)
            if free < required:
                raise ValueError(f"need {required/GIB:.1f} GiB of scratch and reserve, {free/GIB:.1f} GiB free")
            switch.log(f"Copying {size/GIB:.1f} GiB, {free/GIB:.1f} GiB free, allow roughly 25–35 min total")
            copy_active(state, paths, copy)
            result["seconds"] = {}
            for phase in ("retained", "learn", "reopen"):
                began = time.monotonic()
                result[phase] = switch.invoke(phase, paths, report)
                result["seconds"][phase] = round(time.monotonic()-began, 2)
            learned, reopened = result["learn"], result["reopen"]
            if (learned["parent"] != live or learned["pages"] < 1
                    or learned["publication"] != reopened["publication"] or reopened["replay"] != "pass"
                    or reopened["publication"] != switch.head(paths["candidate"])
                    or reopened["publication"]["generation"] != live["generation"] + 1
                    or reopened["publication"]["model_version"] <= live["model_version"]):
                raise ValueError("disposable update or fresh restart did not match")
            switch.log("Inventorying installations, test copies, model hashes and Podman dependencies")
            preserved = {row[k] for row in report["copies"] for k in ("sha256", "checkpoint_digest")}
            try:
                runtime = resources(report["image"])
            except Exception:
                # Return the member list even if Podman cannot establish liveness.
                listing = inventory(state, prior, dict(containers=[], images=[], unavailable=True), preserved)
                raise
            listing = inventory(state, prior, runtime, preserved)
            listing["dependencies"].extend(map(str, copy[2:]))
            switch.verify_image(report)
            if identities(state, copy + retained) != before or switch.head(state) != live:
                raise ValueError("active files changed during review")
            result.update(stage="verified", proposed_paths=len(listing["proposals"]),
                          expected_bytes=listing["expected_bytes"])
            switch.log(f"Verified unchanged G{live['generation']}. "
                       f"{listing['expected_bytes']/GIB:.1f} GiB in paths for review only")
        except Exception as exc:
            listing.update(proposals=[], expected_bytes=0, images=[])
            for item in listing.get("items", ()):
                item.update(proposed_bytes=0)
                if not item["protected"]:
                    item["protected"] = ["incomplete review"]
            result.update(error=str(exc), traceback=traceback.format_exc())
            raise
        finally:
            result["elapsed_seconds"] = round(time.monotonic()-started, 2)
            package(out, result, listing, logs)
    return result


if __name__ == "__main__":
    work = switch.directory(switch.WORK)
    if work.stat().st_mode & 0o077:
        raise ValueError("expected private operator work directory")
    with ExitStack() as command:
        switch.lock(command, work / "command.lock")
        output = work / "retirement"
        output.mkdir(exist_ok=True, mode=0o700)
        review(Path.home() / "oeis-state", output, switch.REVIEW, RECEIPT)
