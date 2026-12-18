"""Apply only the T234 list approved against the verified HIP return."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import traceback
import zipfile
import zlib
from contextlib import ExitStack, closing
from pathlib import Path

if __package__:
    from . import maintain_004 as maintenance, review_004 as review, switch_004 as switch
else:
    import maintain_004 as maintenance
    import review_004 as review
    import switch_004 as switch

APPROVED = "ff6d87ae0526570a8d2d2d0675b5c4cf15e749b71dcd4fba21949122b85aad55"
OPERATOR = "3cd881831e55e39c5d672542eda60309abe9946f"
IMAGE = "sha256:76b2e5e7afdfebe73c3a257b7c513958bc7538774a85351ae9cf1b1b32fe6fc2"
TAG = "localhost/oeis-learn:requalification-7d121e229c7c"
WORKTREES = {"oeis-004-code-" + rev[:12]: rev for rev in (
    "3382cf1a1c0f03cb98c9f386f5bd3fd1d3e47973", "51a22885dd262819c53ca50b81016934bddc0bdb",
    "53d698f03cd6ce2779b3074f902540a13fe6d88e", "7d121e229c7ccf4ea667000979852caf0438233e")}
ALL = "oeis-004-review-all-3382cf1a1c0f"
FIRST = "oeis-004-review-7d121e229c7c"
G84 = "oeis-state/rollback/g84"
OLD = "oeis-state/rollback/oeis-state.old"
CLEAN = "oeis-state/rollback/oeis-clean-105"
REHEARSALS = {
    "oeis-004-rehearsal-0a91af5618fb-JSOgrO": "15f8f397f029263c7d7d5f3fdf5155c960c0060971eb12638514aa46ebb6deae",
    "oeis-004-rehearsal-de88eabf0cd0-gQHi1O": "a4467c9f0543970aed5e972e29a537cc982c75bcf77d004dd472cf3f10f177fc"}
MODEL = "6507766d3f30853d4d0e02c48632c8b4ea0e58e21c2a2d5b0c0b6736ce1cde4d"
ALL_ZIP = "fbac1552576ad2c5434653c5e5b6dfab2c90c3981771f2141719c37edb2d4584"
FAILURES = "2b539498dfc219fe74ae75b92c8477653c0256e42754f3888378f0bba57015e4"
# Keys are literal approved names, values map raw files to authenticated cold blocks.
DATA = {
    FIRST: {}, ALL: {}, **{name: {} for name in REHEARSALS},
    OLD: {"archive.sqlite": "origin/original/archive.sqlite"},
    CLEAN: {"history/lineage.sqlite": "origin/lineage.sqlite",
            "oeis-state.history/lineage.sqlite": "earlier-0/lineage.sqlite",
            **{"history/" + sub + "/" + name: "origin/" + sub + "/" + name
               for sub in ("original", "qualified") for name in ("archive.sqlite", "snapshot.json")}},
    G84: {"archive.sqlite": "source/archive.sqlite", "history/lineage.sqlite": "source.history/lineage.sqlite"}}
KEEP = (".json", ".jsonl", ".log", ".zip")
GIB = switch.GIB
BLOCK = 16 << 20


def approved(work):
    path = switch.directory(work / "retirement") / "review.zip"
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing approved T234 review")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != APPROVED:
        raise ValueError("T234 approval does not match this review.zip")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        summary, listing = (json.loads(archive.read(k + ".json")) for k in ("summary", "inventory"))
    if (summary["operator"] != OPERATOR or summary["stage"] != "verified" or summary["removed_bytes"]
            or summary["approval"] != switch.REVIEW or summary["selection"] != review.RECEIPT
            or not listing["review_only"] or summary["reopen"]["replay"] != "pass"):
        raise ValueError("inconsistent retirement verification")
    rows = {row["path"]: row for row in listing["items"]}
    for name in (*DATA, *WORKTREES):
        row = rows[str(work.parent / name)]
        if row["shared"] or not row["identity"] or not row["allocated"]:
            raise ValueError(f"unverified retirement path {name}")
    return summary, rows


def idle(path, pin):
    """Check live container dependencies, bind mounts and local readers."""
    def overlaps(root):
        return root == path or path in root.parents or root in path.parents

    for c in review.resources(pin)["containers"]:
        if any(overlaps(Path(m).resolve()) for m in c["mounts"]):
            raise ValueError(f"container {c['id']} depends on {path}")
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))
        if mount == path or path in mount.parents:
            raise ValueError(f"mount on or inside {path}")
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.name == str(os.getpid()) or proc.stat().st_uid != os.getuid():
                continue
            for link in (proc / "cwd", *(proc / "fd").iterdir()):
                try:
                    target = os.readlink(link)
                except FileNotFoundError:
                    continue
                if target == str(path) or target.startswith(str(path) + "/"):
                    raise ValueError(f"process {proc.name} is using {path}")
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue


def remove_worktree(path, row, revision):
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], text=True).strip()
    maintenance.checked_tree(path, row)
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if (not (path / ".git").is_file()
            or git("-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir") != common
            or git("-C", path, "rev-parse", "HEAD") != revision
            or git("-C", path, "rev-parse", "--abbrev-ref", "HEAD") != "HEAD"
            or git("-C", path, "status", "--porcelain", "--untracked-files=all")):
        raise ValueError(f"worktree is dirty or not the expected detached checkout: {path}")
    maintenance.checked_tree(path, row)
    git("worktree", "remove", "--", path)


def remove_image(pin):
    def images():
        return {i["id"]: i for i in review.resources(pin)["images"]}
    target = images().get(IMAGE)
    if (not target or target["names"] != [TAG] or IMAGE == pin or target["pinned"]
            or target["used"] or not target["propose"]):
        raise ValueError("test image missing, used or retagged")
    subprocess.run(["podman", "image", "rm", "--no-prune", IMAGE[7:]], check=True)
    if IMAGE in images():
        raise ValueError("test image still present")


def compare_file(path, keys, cold, *, sqlite_backup=False):
    """Compare to the entire T232 block list. No decompressed database copy."""
    began = last = time.monotonic()
    with path.open("rb") as source:
        for n, key in enumerate(keys, 1):
            data = source.read(BLOCK)
            if hashlib.sha256(data).hexdigest() != key:
                if n != 1 or not sqlite_backup:
                    raise ValueError(f"unmatched cold block {n} in {path}")
                # SQLite backup and WAL -> DELETE change the journal modes,
                # change counter, schema cookie and version-valid/library fields.
                # Require every other byte, including all data pages, to match.
                expected = zlib.decompress((cold / (key + ".z")).read_bytes())
                if hashlib.sha256(expected).hexdigest() != key or not data.startswith(b"SQLite format 3\0"):
                    raise ValueError(f"damaged SQLite evidence for {path}")
                actual = bytearray(data)
                for start, stop in ((18, 20), (24, 28), (40, 44), (92, 100)):
                    actual[start:stop] = expected[start:stop]
                if actual != expected:
                    raise ValueError(f"SQLite backup differs from {path}")
            now = time.monotonic()
            if now - last >= 25:
                eta = (now - began) * (len(keys) - n) / n
                switch.log(f"{path} {n:,}/{len(keys):,} blocks, file ETA {eta/60:.1f} min")
                last = now
        if source.read(1):
            raise ValueError(f"longer than preserved evidence: {path}")


def expect_file(path, expected):
    if path.resolve() != path or not path.is_file() or review.digest(path) != expected:
        raise ValueError(f"unverified contents: {path}")


def verify_data(path, name, row, state, report, blocks):
    """Require a retained publication or separate proof for every weight file."""
    maintenance.checked_tree(path, row)
    published = {(m["generation"], k, m[v]) for m in report["copies"]
                 for k, v in (("model", "sha256"), ("generation", "checkpoint_digest"))}
    if name in REHEARSALS:
        expect_file(path / "review.zip", REHEARSALS[name])
        expect_file(path / "model.pt", MODEL)
    if name in (ALL, FIRST):
        if switch.head(path / "pin") != report["source"]:
            raise ValueError("different test publication")
    if name == ALL:
        expect_file(path / "review.zip", ALL_ZIP)
        expect_file(path / "history.failures.zip", FAILURES)
        with zipfile.ZipFile(path / "review.zip") as archive:
            expected = json.loads(archive.read("summary.json"))["identity"]["archive"]
        # Same tree seal as the all-rules validation. Includes the G84 bundle.
        seal = hashlib.sha256()
        for file in sorted((path / "pin").iterdir()):
            seal.update(json.dumps([file.name, review.digest(file)]).encode())
        if seal.hexdigest() != expected:
            raise ValueError("changed all-rules test copy")
    for member in row["members"]:
        file = path / member["name"]
        if file.suffix.lower() not in (".pt", ".pth", ".ckpt", ".safetensors"):
            continue
        if name in REHEARSALS and member["name"] == "model.pt":
            continue
        match = re.fullmatch(r"(model|generation)-(\d{8})\.pt", file.name)
        expected = member.get("sha256")
        if name == ALL:
            expected = report["source"]["checkpoint_digest"]
        if not match or (int(match[2]), match[1], expected) not in published:
            raise ValueError(f"no verified preserved model for {file}")
        expect_file(file, expected)
    for filename, label in DATA[name].items():
        file = path / filename
        switch.log(f"Comparing {file} ({file.stat().st_size/GIB:.2f} GiB) to retained evidence")
        compare_file(file, blocks[label], state / "cold", sqlite_backup=name == OLD)
    maintenance.checked_tree(path, row)


def directory(parent, relative):
    """Create only real directories below the checked records or work root."""
    for part in Path(relative).parts:
        if part in ("..", "/"):
            raise ValueError("unexpected evidence path")
        parent = parent / part
        if not os.path.lexists(parent):
            parent.mkdir(mode=0o700)
            switch.sync(parent.parent)
        switch.directory(parent)
    return parent


def preserve(home, records, name, row):
    """Durably keep the listed logs, receipts, diagnostics and ZIPs before removal."""
    files = {}
    for member in row["members"]:
        if not member["name"].endswith(KEEP):
            continue
        rel = Path(name) / member["name"]
        src = home / rel
        dest = directory(records, rel.parent) / rel.name
        if src.resolve() != src or not src.is_file() or dest.is_symlink():
            raise ValueError(f"redirected evidence {rel}")
        if not dest.exists():
            with tempfile.NamedTemporaryFile(dir=dest.parent) as temp:
                with src.open("rb") as source:
                    shutil.copyfileobj(source, temp, 4 << 20)
                temp.flush()
                os.fsync(temp.fileno())
                os.link(temp.name, dest)
            switch.sync(dest.parent)
        key = review.digest(src)
        if dest.stat().st_nlink != 1 or dest.stat().st_size != member["size"]:
            raise ValueError(f"changed or shared retained record {dest}")
        expect_file(dest, key)
        files[str(rel)] = key
    manifest = records / (row["identity"] + ".json")
    data = dict(approval=APPROVED, root=row["path"], identity=row["identity"], sha256=files)
    if not os.path.lexists(manifest):
        switch.write(manifest, data)
    if manifest.is_symlink() or switch.read(manifest) != data:
        raise ValueError(f"conflicting retention manifest {manifest}")
    return files


def check_alias(link, target):
    st = link.lstat()
    if (not link.is_symlink() or os.readlink(link) != str(target)
            or st.st_uid != os.getuid() or st.st_nlink != 1):
        raise ValueError(f"changed alias {link}")
    return st


def retire_alias(link, target, original):
    if os.path.lexists(target) or not os.path.samestat(original, check_alias(link, target)):
        raise ValueError(f"alias or destination changed: {link}")
    stage = Path(tempfile.mkdtemp(prefix=".retiring-link-", dir=link.parent))
    moved = link.rename(stage / link.name)
    if not os.path.samestat(original, check_alias(moved, target)) or os.path.lexists(target):
        raise ValueError(f"keep changed alias {moved}")
    moved.unlink()
    stage.rmdir()


def verify_copy(phase, state, work, catalog, report, live):
    """Re-open only an isolated copy, made afresh on each side of cleanup."""
    with tempfile.TemporaryDirectory(dir=work) as temp:
        root = Path(temp)
        paths = dict(candidate=root / "state", history=root / "history", out=work,
                     catalog=catalog, models=state / "models", cold=state / "cold")
        review.copy_active(state, paths, review.active_inputs(state, live["generation"]))
        if phase == "retained":
            switch.log("Checking SQLite integrity on the private G3 copy")
            with closing(switch.open_reader(paths["candidate"], immutable=True)) as db:
                if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise ValueError("active archive failed SQLite quick_check")
        else:
            saved = switch.read(state / "records/switch.json")["reopen"]
            if saved["publication"] != live:
                raise ValueError("not the approved T233 save")
            intent = {k: saved[k] for k in ("parent", "model_version", "device", "pages", "auto_workers")}
            switch.write(work / "intent.json", intent)
            report = dict(report, training=dict(publication=intent["parent"]))
        return switch.invoke(phase, paths, report)


def package(output, run, result):
    switch.write(run / "summary.json", result)
    with tempfile.NamedTemporaryFile(dir=output, delete=False) as stream:
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(run / "summary.json", "summary.json")
            for path in run.glob("*.log"):
                with path.open("rb") as log:
                    log.seek(max(0, path.stat().st_size - 65536))
                    archive.writestr(path.name, log.read())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, output / "cleanup.zip")
    switch.sync(output)
    switch.log(f"{result['stage']}. Return {output}/cleanup.zip")


def operate(state, work, out, run, result, stack):
    home = state.parent
    switch.directory(state)
    switch.lock(stack, home / "oeis-state.launch.lock")
    switch.lock(stack, state / "writer.lock", shared=True)
    summary, rows = approved(work)
    report, prior, blocks, catalog = review.inputs(state, switch.REVIEW, review.RECEIPT)
    live = report["training"]["publication"]
    if (live != summary["publication"] or live != report["activated"] or str(work) != prior["work"]
            or report["image"] != summary["image"] or state.stat().st_dev != work.stat().st_dev):
        raise ValueError("active publication, image or workstation layout changed")
    for name in ("history", "models", "cold", "records", "rollback", "operations"):
        switch.directory(state / name)
    files = list(review.active_inputs(state, live["generation"]))
    files.extend(review.retained_inputs(state, report, blocks))
    files.extend([catalog / "snapshot.json", work / "retirement/review.zip",
                  state / "operations/scripts/run-hip.sh", home / "oeis-state.launch.lock"])
    before = review.identities(state, files)

    def stable():
        switch.verify_image(report)
        if review.identities(state, files) != before or switch.head(state) != live:
            raise ValueError("protected installation changed")

    stable()
    result.update(publication=live, image=report["image"], free_before=shutil.disk_usage(state).free)
    if result["free_before"] < summary["required_bytes"]:
        raise ValueError(f"need {summary['required_bytes']/GIB:.1f} GiB including reserve")
    switch.log("1/4 Verifying G3, models and cold history, allow roughly 20–35 min total")
    retained = verify_copy("retained", state, run, catalog, report, live)
    if retained != summary["retained"]:
        raise ValueError("retained verification differs from the approved T234 result")
    result["retained"] = retained
    stable()
    switch.log("2/4 Checking retirement candidates and saving logs and diagnostics")
    records = directory(state, "records/retired-004")
    actions = result["actions"]
    aliases = {}
    pin = report["image"]
    journal = out / "actions.json"

    def save():
        switch.write(journal, result)

    def verify_records(action):
        for rel, key in action["records"].items():
            expect_file(records / rel, key)
        manifest = records / (action["identity"] + ".json")
        if switch.read(manifest) != dict(approval=APPROVED, root=action["path"], identity=action["identity"],
                                         sha256=action["records"]):
            raise ValueError("retained manifest changed")

    for i, name in enumerate((*DATA, *WORKTREES), 1):
        path = home / name
        row = rows[str(path)]
        action = dict(path=str(path), identity=row["identity"], allocated=row["allocated"], status="checking")
        actions.append(action)
        switch.log(f"{i}/{len(DATA)+len(WORKTREES)} {path}, {row['allocated']/GIB:.2f} GiB")
        try:
            maintenance.checked_tree(path, row)
            idle(path, pin)
            if name in (CLEAN, OLD):
                link = home / path.name
                if rows[str(link)]["alias"] != str(path):
                    raise ValueError("unexpected alias in review")
                aliases[name] = check_alias(link, path)
            if name in DATA:
                verify_data(path, name, row, state, report, blocks)
                action["records"] = preserve(home, records, name, row)
            action.update(status="ready")
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            action.update(status="kept", reason=str(exc))
            switch.log(f"Keeping {path}: {exc}")
    result["free_after_records"] = shutil.disk_usage(state).free
    stable()
    switch.log("3/4 Rechecking each identity and removing only approved, inactive items")
    result["stage"] = "partial"
    save()
    for action in actions:
        if action["status"] != "ready":
            continue
        stable()
        path = Path(action["path"])
        name = str(path.relative_to(home))
        row = rows[str(path)]
        free = shutil.disk_usage(state).free
        action["status"] = "started"
        save()
        try:
            if name in WORKTREES:
                idle(path, pin)
                remove_worktree(path, row, WORKTREES[name])
            else:
                verify_records(action)
                if name in aliases:
                    link = home / path.name
                    if not os.path.samestat(aliases[name], check_alias(link, path)):
                        raise ValueError("changed alias")
                maintenance.retire_tree(path, row, guard=lambda p: idle(p, pin))
            if os.path.lexists(path):
                raise ValueError("path still present")
            switch.sync(path.parent)
            action["status"] = "removed"
            if name in aliases:
                retire_alias(link, path, aliases[name])
                action["unlinked"] = str(link)
                switch.sync(home)
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            action.update(status="kept" if os.path.lexists(path) else "inspect", reason=str(exc))
        action["free_delta"] = shutil.disk_usage(state).free - free
        save()
        switch.log(f"{action['status']} {path}, free change {action['free_delta']/GIB:+.2f} GiB "
                   f"{action.get('reason', '')}")
    stable()
    result["free_after_paths"] = shutil.disk_usage(state).free
    image = result["test_image"] = dict(id=IMAGE, tag=TAG, status="started")
    save()
    try:
        remove_image(pin)
        image.update(status="removed")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        image.update(status="inspect", reason=str(exc))
        switch.log(f"Test image exception: {exc}")
    result["free_after_image"] = shutil.disk_usage(state).free
    save()
    switch.log("4/4 Reopening the surviving G3 on a fresh read-only copy and replaying a current audit")
    stable()
    for action in actions:
        if action["status"] == "removed" and "records" in action:
            verify_records(action)
    reopened = verify_copy("reopen", state, run, catalog, report, live)
    if (reopened["publication"] != live or reopened["replay"] != "pass"
            or reopened["model"] != retained["active"][-1]):
        raise ValueError("surviving G3 failed recovery, scoring or replay")
    stable()
    result["reopen"] = reopened
    result["exceptions"] = [a["path"] for a in actions if a["status"] != "removed"]
    if image["status"] != "removed":
        result["exceptions"].append(IMAGE)
    result["stage"] = "verified_with_exceptions" if result["exceptions"] else "verified"


def execute(state, work):
    switch.directory(work)
    if work.parent != state.parent or work.stat().st_mode & 0o077:
        raise ValueError("expected the private maintenance directory beside the installation")
    with ExitStack() as command:
        switch.lock(command, work / "command.lock")
        out = directory(work, "cleanup")
        journal = out / "actions.json"
        if os.path.lexists(journal):
            # Never automatically repeat destructive actions, including after interruption.
            previous = switch.read(journal)
            if previous["approval"] != APPROVED:
                raise ValueError("different retirement journal")
            if previous["stage"] not in ("verified", "verified_with_exceptions"):
                raise RuntimeError(f"cleanup already started, inspect {journal} before continuing")
            switch.log(f"Already completed. Return {out}/cleanup.zip")
            return previous
        started = time.monotonic()
        run = Path(tempfile.mkdtemp(prefix="run-", dir=out))
        result = dict(stage="blocked", approval=APPROVED, operator=os.environ.get("OEIS_004_REVISION"),
                      actions=[])
        try:
            operate(state, work, out, run, result, command)
        except BaseException as exc:
            result.update(error=str(exc), traceback=traceback.format_exc())
            raise
        finally:
            result["elapsed_seconds"] = round(time.monotonic()-started, 2)
            result["free_after"] = shutil.disk_usage(work).free
            if "free_before" in result:
                result["free_delta"] = result["free_after"] - result["free_before"]
                switch.log(f"Observed net free space change {result['free_delta']/GIB:+.2f} GiB")
            package(out, run, result)
            if journal.exists():
                switch.write(journal, result)
        return result


if __name__ == "__main__":
    execute(Path.home() / "oeis-state", switch.WORK)
