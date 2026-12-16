"""Validate a disposable candidate or run the Spec 003 stopped-source handoff."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import runpy
import zipfile
import sys
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from assessment import recipient_study
from assessment.rewrite_validation import ALL_RULES
from assessment.validation_progress import Progress, duration
ENTRIES = ("A055642", "A004925")
# Bump when committed per-original decisions cease to be interchangeable.
EVALUATOR_VERSION = "qualified-history/v2"
PROBE = """import json, os, torch, hashlib
from oeis_learn import _native
if _native.build_revision() != os.environ['OEIS_CODE_REVISION']:
    raise SystemExit('Installed wheel revision does not match this checkout')
if not torch.version.hip or not torch.cuda.is_available():
    raise SystemExit('ROCm device unavailable: check /dev/kfd, render node and group access')
assert (torch.ones(1, device='cuda') + 1).item() == 2
print(json.dumps({'guest': hashlib.sha256(_native.guest_bytes()).hexdigest(), 'rocm': torch.version.hip, 'device': torch.cuda.get_device_name(0)}))
"""
EVIDENCE = """import json, sys
from oeis_learn.state import replay, saved_status
catalog,state,generation,*entries=sys.argv[1:]
from collections import Counter
rows={}
for entry in entries:
    try:
        records=replay(catalog,state,entry,generation=int(generation))
        rows[entry]={'outcomes': dict(Counter(r['outcome'] for r in records)),
                     'bands': dict(Counter(r.get('band') or r.get('kind') or 'unbanded' for r in records)),
                     'stop_reasons': dict(Counter(r.get('stop_reason') or r['outcome'] for r in records))}
    except ValueError as exc:
        if str(exc) != 'no saved discovery for '+entry:
            raise
        rows[entry]={'outcome':'absent'}
        records=[]
    if state == '/output/rebuilt':
        status=saved_status(state,entry)
        if status['save_generation'] != int(generation):
            raise ValueError('rebuilt generation advanced during replay')
        actual={r['audit_id']:r for r in records if 'audit_id' in r}
        representatives={}
        for item in status['qualifications']:
            if not item['representative']:
                continue
            identity=item['audit_id']
            q=item['qualification']
            fresh=actual.get(identity,{})
            representatives[item['rebuild_input']]=dict(
                audit_id=identity, outcome=fresh.get('outcome','missing'),
                matched=fresh.get('matched'), stop_reason=fresh.get('stop_reason'),
                agrees=all(fresh.get(k)==v for k,v in q.items()) and fresh.get('eligible') is True,
                detail=fresh.get('detail'))
        rows[entry]['representatives']=representatives
print(json.dumps(rows))
"""


def digest(path, progress=None):
    with path.open("rb") as stream:
        if progress is None or (size := path.stat().st_size) < 1 << 30:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        sha = hashlib.sha256()
        start = last = time.monotonic()
        while chunk := stream.read(8 << 20):
            sha.update(chunk)
            now = time.monotonic()
            if now - last >= 15:
                done = stream.tell()
                progress.note(progress.stage, f"Hashing {path.parent.name}/{path.name} "
                              f"{done/(1<<30):.1f}/{size/(1<<30):.1f} GiB",
                              eta_s=(now-start)*(size-done)/done)
                last = now
        return sha.hexdigest()


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(value, file, sort_keys=True, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def checkpoint(state, generation=None, *, verify_bytes=False, immutable=False):
    uri = (state / "archive.sqlite").as_uri() + "?mode=ro"
    if immutable:
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        row = db.execute(
            """SELECT id,bundle,digest,summary FROM generations
            WHERE summary IS NOT NULL AND id<=CAST((SELECT value FROM info WHERE key='head') AS INTEGER)
            AND (? IS NULL OR id=?) ORDER BY id DESC LIMIT 1""",
            (generation, generation),
        ).fetchone()
    if row is None:
        raise ValueError(f"no completed generation {generation or 'at head'} in {state}")
    number, name, expected, summary = row
    if name != f"generation-{number:08d}.pt" or not (state / name).is_file():
        raise ValueError(f"checkpoint for generation {number} is unavailable in {state}")
    if verify_bytes and digest(state / name) != expected:
        raise ValueError(f"checkpoint digest differs at generation {number} in {state}")
    return dict(generation=number, digest=expected, status=json.loads(summary))


@contextmanager
def stopped_source(path):
    lockfile = path / "writer.lock"
    if not lockfile.exists():
        raise ValueError("source writer.lock is missing; supply a closed discovery state")
    with lockfile.open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("source trainer is active; supply a stopped source snapshot") from exc
        wal = path / "archive.sqlite-wal"
        if wal.exists() and wal.stat().st_size:
            raise ValueError("source has a live SQLite WAL; close its archive connections before validation")
        yield


def capture(argv):
    return subprocess.check_output(argv, text=True).strip()


def journal_connection(output, *, recover=False):
    path = output / ".rebuilt.requalify" / "journal.sqlite"
    # After SIGTERM SQLite may need write access to roll back the last batch.
    mode = "rw" if recover else "ro"
    return sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)


def stop_rebuild(output):
    """Stop exactly the writer container for this output, including older images."""
    directory = output / ".rebuilt.requalify"
    ids = capture(["podman", "ps", "-q", "--no-trunc"]).split()
    containers = json.loads(capture(["podman", "container", "inspect", *ids])) if ids else []
    matches = []
    for container in containers:
        argv = container.get("Args") or []
        if ("requalify" in argv and "/output/rebuilt" in argv and
                any(m.get("Destination") == "/output" and Path(m["Source"]).resolve() == output
                    for m in container.get("Mounts", []))):
            matches.append(container["Id"])
    if len(matches) > 1:
        raise ValueError("multiple rebuild containers matched this output")
    if matches:
        subprocess.run(["podman", "stop", "--time", "30", matches[0]], check=True)
    with (output / "handoff.lock").open("rb") as handoff, (directory / "lock").open("rb") as writer:
        deadline = time.monotonic() + 30
        for lock in (handoff, writer):
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not matches or time.monotonic() >= deadline:
                        raise ValueError("this output is still active; stop its foreground handoff and retry")
                    time.sleep(0.2)
        with closing(journal_connection(output, recover=True)) as db:
            committed, = db.execute("SELECT count(*) FROM inputs").fetchone()
        print(f"{output}: writer stopped, {committed:,} committed originals in the journal")


def adopt_journal(output, old, identity):
    """Check the compatibility of a staging pin before using a different image."""
    if old.get("evaluator") != EVALUATOR_VERSION:
        raise ValueError("unrecognized previous evaluator; resume with its original checkout")
    directory = output / ".rebuilt.requalify"
    if (output / "rebuilt" / "archive.sqlite").exists() or not (directory / "source.sqlite").is_file():
        raise ValueError("cross-revision resume requires an unpublished, pinned rebuild journal")
    with (directory / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(journal_connection(output, recover=True)) as db:
            receipt_row = db.execute("SELECT value FROM receipt").fetchone()
            if not receipt_row or db.execute("SELECT status FROM publication_state").fetchone() != ("staging",):
                raise ValueError("journal has no staging checkpoint receipt")
            receipt = json.loads(receipt_row[0])
            if (receipt.get("source") != "/source" or receipt.get("generation") != identity["source_generation"]
                    or receipt.get("checkpoint_digest") != identity["source_digest"]
                    or db.execute("SELECT path FROM destination").fetchone() != ("/output/rebuilt",)
                    or digest(directory / "checkpoint.pt") != identity["source_digest"]):
                raise ValueError("staging journal differs from the recorded checkpoint or destination")
            pin = (directory / "source.sqlite").as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(pin, uri=True)) as snapshot:
                recorded = snapshot.execute("""SELECT digest,(SELECT value FROM info WHERE key='revision')
                    FROM generations WHERE id=? AND summary IS NOT NULL""", (receipt["generation"],)).fetchone()
                if recorded != (receipt["checkpoint_digest"], receipt["catalog_revision"]):
                    raise ValueError("pinned archive differs from the staging receipt")
            return db.execute("SELECT count(*) FROM inputs").fetchone()[0]


def representatives(output, report, entry):
    if "inputs" in report:
        for item in report["inputs"]:
            if item["entry"] == entry and item["representative"] == item["input"]:
                yield item["input"], item["matched"], item["stop_reason"]
        return
    with closing(journal_connection(output)) as db:
        yield from db.execute("""SELECT id,json_extract(data,'$.evidence.qualification.matched'),
            json_extract(data,'$.evidence.qualification.stop_reason') FROM inputs
            WHERE entry=? AND id=representative""", (entry,))


def unresolved_inventory(output, report):
    if "inputs" in report:
        return {"unresolved_inputs": [
            {k: r[k] for k in ("input", "entry", "detail")} for r in report["inputs"]
            if r["disposition"] == "unresolved"]}
    count = report["dispositions"].get("unresolved", 0)
    if not count:
        return {"unresolved_inputs": []}
    with closing(journal_connection(output)) as db:
        rows = (dict(input=key, entry=aid, detail=detail) for key, aid, detail in db.execute("""
            SELECT id,entry,coalesce(json_extract(data,'$.detail'),nullif(json_extract(data,'$.evidence.qualification.detail'),''),
                                     json_extract(data,'$.evidence.qualification.stop_reason'))
            FROM inputs WHERE decision='unresolved' ORDER BY id"""))
        if count <= 1024:
            return {"unresolved_inputs": list(rows)}
        path = output / "unresolved-inputs.jsonl"
        with tempfile.NamedTemporaryFile(mode="w", dir=output, delete=False) as stream:
            pending = Path(stream.name)
            try:
                for row in rows:
                    print(json.dumps(row, sort_keys=True), file=stream)
                stream.flush()
                os.fsync(stream.fileno())
                pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)
        return {"unresolved_inputs_file": path.name, "unresolved_count": count}


def settings(seconds):
    return {
        "--run-seconds": str(seconds),
        "--fast-workers": os.getenv("OEIS_FAST_WORKERS", "2"),
        "--solver-workers": os.getenv("OEIS_SOLVER_WORKERS", "16"),
        "--check-workers": os.getenv("OEIS_CHECK_WORKERS") or "12",
        "--proposal-batch-size": os.getenv("OEIS_PROPOSAL_BATCH_SIZE", "64"),
        "--training-batch-size": os.getenv("OEIS_TRAINING_BATCH_SIZE", "32"),
        "--solver-fit-seconds": os.getenv("OEIS_SOLVER_FIT_SECONDS", "30.0"),
    }


class Handoff:
    def __init__(self, output, summary):
        self.engine_code = REPO
        self.output = output
        self.summary = summary

    def command(self, *argv, hip=False, python=False, code=REPO):
        common = [
            "podman",
            "--runtime=crun",
            "run",
            "--rm",
            "--init",
            "--userns=keep-id",
            "--group-add=keep-groups",
            "-e",
            f"OEIS_CODE_REVISION={self.revision}",
            "-e",
            f"OEIS_IMAGE_DIGEST={self.image}",
            "-e",
            "OEIS_IMMUTABLE_SOURCE=/source",
            "--mount",
            f"type=bind,src={self.catalog},dst=/catalog,readonly",
            "--mount",
            f"type=bind,src={self.source},dst=/source,readonly",
            "--mount",
            f"type=bind,src={self.output},dst=/output",
            "--mount",
            f"type=bind,src={code / 'scripts'},dst=/validation,readonly",
        ]
        if argv[0] == "requalify" or ("/source" in argv and not isinstance(self, Candidate)):
            for variable, fallback, inside in (
                ("OEIS_HISTORY_DIR", self.source.with_name(self.source.name + ".history"), "/source-history"),
                ("OEIS_CONVERSION_HISTORY", self.source.parent / "history", "/source-origin"),
            ):
                directory = Path(os.environ.get(variable, fallback)).resolve()
                if directory.is_dir():
                    common.extend(["--mount", f"type=bind,src={directory},dst={inside},readonly",
                                   "-e", f"{variable}={inside}"])
        if argv[0] == "requalify":
            common += ["-e", "SQLITE_TMPDIR=/output/.rebuilt.requalify"]
        if hip:
            common += ["--device", "/dev/kfd", "--device", self.render]
        if python:
            common += ["--entrypoint", "python3"]
        return [*common, self.image, *map(str, argv)]

    def stage(self, name, action, *, validate=None, log=None, reusable=True, reusable_result=None):
        receipt = self.output / f"{name}.receipt.json"
        record = self.summary["stages"][name] = {"status": "running"}
        build = (getattr(self, "revision", None), getattr(self, "image", None))
        if reusable:
            record.update(revision=build[0], image=build[1])
        if log:
            record.update(stdout=f"{name}.jsonl", stderr=f"{name}.stderr.log")
        try:
            if reusable and receipt.exists():
                try:
                    saved = json.loads(receipt.read_text())
                    if not isinstance(saved, dict):
                        saved = {}
                except ValueError:
                    saved = {}
                try:
                    valid = validate is None or validate() == saved.get("postcondition")
                except (OSError, ValueError, sqlite3.Error):
                    valid = False
                if (isinstance(self, Candidate) or "result_sha256" in saved) and saved.get("result_sha256") != result_hash(saved.get("result")):
                    valid = False
                if valid and (saved.get("revision"), saved.get("image")) == build and (reusable_result is None or reusable_result(saved.get("result"))) and (not log or (self.output / record["stdout"]).is_file()):
                    record.update(saved, reused=True)
                    return saved.get("result")
            if reusable and receipt.exists():
                record["invalidated"] = True
            receipt.unlink(missing_ok=True)
            result = action()
            record.update(status="passed", exit_code=0, result=result, reused=False)
            if validate:
                record["postcondition"] = validate()
            if reusable:
                record["result_sha256"] = result_hash(result)
                write_json(receipt, record)
            return result
        except BaseException as exc:
            record.update(status="failed", exit_code=getattr(exc, "returncode", 1), detail=str(exc))
            if log and (error_log := self.output / record["stderr"]).is_file():
                with error_log.open("rb") as stream:
                    stream.seek(max(0, error_log.stat().st_size - 4096))
                    record["stderr_tail"] = stream.read().decode(errors="replace").strip()
            raise

    def run(self, name, command, *, action=None, validate=None, json_output=True, reusable=True, check=None, reusable_result=None):
        def execute():
            if action:
                action()
            stdout = self.output / f"{name}.jsonl"
            stderr = self.output / f"{name}.stderr.log"
            with stdout.open("w") as out, stderr.open("w") as err:
                subprocess.run(command, stdout=out, stderr=err, check=True)
            result = json.loads(stdout.read_text()) if json_output else None
            if check:
                check(result)
            return result

        return self.stage(name, execute, validate=validate, log=True, reusable=reusable, reusable_result=reusable_result)

    def preflight(self, args):
        self.revision = capture(["git", "-C", str(REPO), "rev-parse", "HEAD"])
        self.catalog, self.source = args.catalog, args.source
        restored = args.resume_identity
        self.rules = restored.get("rules") if restored else args.rules
        self.entries = tuple(restored.get("entries", ENTRIES) if restored else args.watch_entry or ENTRIES)
        self.render = restored["render_node"] if restored else os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")
        self.options = restored["options"] if restored else settings(args.run_seconds)
        self.resolve_image()
        self.legacy_identity(args)

    def resolve_image(self):
        image = os.getenv("OEIS_HIP_IMAGE")
        if image is None:
            image = "oeis-learn:requalification-" + self.revision[:12]
            try:
                capture(["podman", "image", "inspect", "--format", "{{.Id}}", image])
            except subprocess.CalledProcessError:
                self.run(
                    "build",
                    [
                        "podman",
                        "build",
                        "--build-arg",
                        f"OEIS_CODE_REVISION={self.revision}",
                        "-t",
                        image,
                        str(self.engine_code),
                    ],
                    json_output=False,
                    reusable=False,
                )
        self.image = capture(["podman", "image", "inspect", "--format", "{{.Id}}", image])
        revision = capture(
            [
                "podman",
                "image",
                "inspect",
                "--format",
                '{{ index .Config.Labels "org.opencontainers.image.revision" }}',
                self.image,
            ]
        )
        if revision != self.revision:
            raise ValueError(
                f"image revision {revision} differs from checkout {self.revision}; rebuild the image"
            )

    def legacy_identity(self, args):
        restored = args.resume_identity
        persisted = self.output / "identity.json"
        start = checkpoint(self.source, args.generation, verify_bytes=True, immutable=True)
        identity = {
            "revision": self.revision,
            "image": self.image,
            "catalog": str(self.catalog),
            "catalog_snapshot": digest(self.catalog / "snapshot.json"),
            "source": str(self.source),
            "source_generation": args.generation,
            "source_digest": start["digest"],
            "render_node": self.render,
            "options": self.options,
            "evaluator": EVALUATOR_VERSION,
            "entries": list(self.entries),
            "rules": self.rules,
        }
        if persisted.exists():
            old = json.loads(persisted.read_text())
            if restored is not None and old != restored:
                raise ValueError("output identity changed while acquiring the handoff lock")
            if "journal_origin" in old:
                identity["journal_origin"] = old["journal_origin"]
            if old != identity:
                build_keys = {"revision", "image", "evaluator"}
                if restored is None or ({k:v for k,v in old.items() if k not in build_keys} !=
                                        {k:v for k,v in identity.items() if k not in build_keys}):
                    raise ValueError("workstation input identity changed; use --resume-from for a compatible staging journal")
                count = adopt_journal(self.output, old, identity)
                identity.setdefault("journal_origin", {k: old[k] for k in ("revision", "image")})
                self.summary["resume"] = dict(previous_revision=old["revision"], committed_inputs=count)
        self.summary["identity"] = identity
        self.summary["rebuild_workers"] = args.rebuild_workers
        write_json(persisted, identity)
        self.run("rocm", self.command("-c", PROBE, hip=True, python=True), reusable=False)

    def execute(self, args):
        def replay_complete(result):
            transient = {"unavailable", "source_unavailable", "source_conflict", "worker_interrupted", "worker_failure"}
            return all(not transient.intersection(row.get("outcomes", {}))
                       for row in result.values() if isinstance(row, dict))

        with stopped_source(args.source):
            self.stage("preflight", lambda: self.preflight(args), reusable=False)
            previous_rebuild = self.output / "rebuild.receipt.json"
            retry = False
            if previous_rebuild.is_file():
                old = json.loads(previous_rebuild.read_text())["result"]
                retry = bool(old.get("comparison_retries") or
                             old.get("dispositions", {}).get("unresolved") or
                             any(r["disposition"] == "unresolved" for r in old.get("inputs", ())))
            self.run(
                "source_replay",
                self.command("-c", EVIDENCE, "/catalog", "/source", args.generation, *self.entries, python=True),
                reusable_result=lambda result: not retry and replay_complete(result),
            )
            rebuilt = self.output / "rebuilt"
            self.run(
                "rebuild",
                self.command(
                    "requalify",
                    "--catalog",
                    "/catalog",
                    "--state",
                    "/source",
                    "--generation",
                    args.generation,
                    "--destination",
                    "/output/rebuilt",
                    "--rebuild-workers", args.rebuild_workers,
                    *(("--rules", self.rules) if self.rules is not None else ()),
                    *(arg for entry in self.entries for arg in ("--watch-entry", entry)),
                ),
                validate=lambda: checkpoint(rebuilt, verify_bytes=True)["digest"],
                reusable_result=lambda _: not retry,
            )
        start = checkpoint(rebuilt)
        report = self.summary["stages"]["rebuild"]["result"]
        def replay_errors(result):
            errors = []
            for entry in self.entries:
                row = result.get(entry, {})
                actual = row.get("representatives")
                if not isinstance(actual, dict):
                    errors.append(f"{entry} missing representative IDs")
                    continue
                unexpected = set(actual)
                for identity, matched, stop_reason in representatives(self.output, report, entry):
                    unexpected.discard(identity)
                    fresh = actual.get(identity, {})
                    if (not fresh.get("audit_id") or fresh.get("outcome") != "pass" or not fresh.get("agrees")
                            or fresh.get("matched") != matched or fresh.get("stop_reason") != stop_reason):
                        errors.append(f"{entry} {identity} replay differs: {fresh}")
                if unexpected:
                    errors.append(f"{entry} has unexpected replayed representative {min(unexpected)}")
            return errors

        def require_replay(result):
            errors = replay_errors(result)
            if errors:
                raise ValueError("; ".join(errors))

        self.run(
            "rebuilt_replay",
            self.command(
                "-c", EVIDENCE, "/catalog", "/output/rebuilt", start["generation"], *self.entries, python=True
            ),
            validate=lambda: start["digest"], check=require_replay,
            reusable_result=lambda result: not replay_errors(result) and replay_complete(result),
        )
        def rng_checked(result):
            if result.get("first_draw_parity") != {"cpu": True, "hip": True}:
                raise ValueError("first-draw parity failed for CPU- or HIP-origin checkpoint")
        self.run("device_rng", self.command("/validation/requalification_hip_fixture.py", "/output", "--rng",
                                             hip=True, python=True), check=rng_checked,
                 reusable_result=lambda result: result.get("first_draw_parity") == {"cpu": True, "hip": True})
        target = self.output / "continuation"

        def prepare():
            if target.exists():
                preserved = Path(tempfile.mkdtemp(dir=self.output, prefix="continuation-interrupted-"))
                target.rename(preserved / "state")
            shutil.copytree(rebuilt, target)

        def completed(_):
            if checkpoint(target, verify_bytes=True)["generation"] <= start["generation"]:
                raise ValueError("HIP continuation did not publish a new checkpoint")

        options = [arg for pair in self.options.items() for arg in pair]
        self.run("continuation", self.command("run", "--catalog", "/catalog", "--state",
                 "/output/continuation", "--device", "hip", "--archive-transfer",
                 "--cross-target-matching", "--log-progress", *options, hip=True),
                 action=prepare, validate=lambda: [start["digest"], checkpoint(target, verify_bytes=True)["digest"]],
                 json_output=False, check=completed)
        self.run("hip_training", self.command("/validation/requalification_hip_fixture.py", "/output",
                                              hip=True, python=True))
        report = self.summary["stages"]["rebuild"]["result"]
        for entry in self.entries:
            totals = report.get("by_entry", {}).get(entry, {})
            if "original_rows" in totals:
                count, dispositions = totals["original_rows"], totals["dispositions"]
            else:
                dispositions = Counter(row["disposition"] for row in report.get("inputs", ()) if row["entry"] == entry)
                count = sum(dispositions.values())
            self.summary.setdefault("entries", {})[entry] = dict(
                totals, original_rows=count, dispositions=dispositions, outcome="reconciled" if count else "absent")
        self.summary["rebuild"] = {
            key: value for key, value in report.items() if key not in ("inputs", "by_entry")
        }
        self.summary["rebuild"].update(unresolved_inventory(self.output, report))
        self.summary["stages"]["rebuild"]["result"] = self.summary["rebuild"]



def result_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def package(output, summary):
    """Keep stage evidence local and include a bounded summary on failure too."""
    failures = []
    remaining = 27 << 20
    reports = []
    if mismatch := summary.get("worker_mismatch"):
        for arm in (mismatch["reference"], mismatch["actual"]):
            path = output / f"{arm}.jsonl"
            if (path.parent == output and not path.is_symlink() and path.is_file()
                    and path.stat().st_size <= min(remaining, 1 << 20)):
                remaining -= path.stat().st_size
                reports.append(path)
        mismatch["reports"] = [p.name for p in reports]
    for name, row in summary["stages"].items():
        result = row.get("result")
        if summary.get("all_rules") and row["status"] == "passed" and isinstance(result, dict):
            for arm in result.get("arms", [result]):
                evidence = arm.get("measured_rewrites", {}).get("evidence")
                if not evidence:
                    continue
                filename = evidence["name"]
                if not filename.endswith(".failures.zip") or Path(filename).name != filename:
                    raise ValueError("unexpected validation evidence path")
                path = output / filename
                if (not path.is_symlink() and path.is_file() and path.stat().st_size <= remaining
                        and digest(path) == evidence["sha256"]):
                    remaining -= path.stat().st_size
                    failures.append(path)
                else:
                    summary.setdefault("failures_kept_local", []).append(filename)
        if len(json.dumps(result)) > 256 << 10:
            receipt = output / f"{name}.receipt.json"
            row["result"] = {k: v for k, v in result.items()
                             if k in ("status", "medians_ms", "repeat", "decision", "checked",
                                      "measured_rewrites", "rule_checks", "saved_rewrites")}
            if "arms" in result:
                arms = row["result"]["arms"] = []
                for arm in result["arms"]:
                    counts = arm.get("handoffs", {}).get("counts", {})
                    arms.append(dict(workers=arm.get("workers"), submitted=arm.get("submitted"),
                                     measured_rewrites=arm.get("measured_rewrites"),
                                     pending=arm.get("pending"), elapsed=arm.get("elapsed"),
                                     handoffs={"counts": counts}, recipients=arm.get("recipients"),
                                     restored=arm.get("restored"),
                                     streams=[{k: v for k, v in stream.items() if k not in ("windows", "counts")}
                                              for stream in arm.get("streams", [])]))
            row["omitted"] = dict(local=receipt.name, sha256=digest(receipt))
    if summary.get("all_rules"):
        summary["failure_archives"] = [path.name for path in failures]
    write_json(output / "summary.json", summary)
    with tempfile.TemporaryDirectory(dir=output) as directory:
        target = Path(directory) / "review.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as review:
            review.write(output / "summary.json", "summary.json")
            for path in reports:
                review.write(path, path.name)
            for path in failures:
                review.write(path, path.name, compress_type=zipfile.ZIP_STORED)
        if target.stat().st_size > 30 << 20:
            raise ValueError("summary exceeds review limit, retain detailed evidence locally")
        target.replace(output / "review.zip")


def tree_digest(root, progress=None, *, files=None):
    seal = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"unexpected link in sealed tree: {path}")
        if path.is_file():
            value = digest(path, progress)
            if files is not None:
                files[path] = value
            seal.update(json.dumps([str(path.relative_to(root)), value]).encode())
    return seal.hexdigest()


def catalog_identity(root, progress):
    """Seal the mounted object tree and index, including committed WAL pages.

    The read-only mount confines all external terms to this tree. SQLite's
    shared-memory lock table is ephemeral and carries no committed data.
    """
    seal = hashlib.sha256()
    objects = 0
    def unreadable(exc):
        raise exc

    for base, dirs, files in os.walk(root, onerror=unreadable):
        dirs.sort()
        if any((Path(base) / name).is_symlink() for name in dirs):
            raise ValueError("unexpected directory link in catalog")
        for name in sorted(files):
            path = Path(base) / name
            relative = str(path.relative_to(root))
            if relative == "inventory.sqlite-shm":
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"unexpected catalog object {relative}")
            seal.update(json.dumps([relative, digest(path, progress)]).encode())
            objects += 1
    return dict(objects=objects, sha256=seal.hexdigest())


def recovery_target(result):
    """Keep missing cache verification separate from a measured slow startup."""
    medians = result.get("medians_ms", {})
    direct = {cache: medians.get("direct-" + cache, {}).get("launch_to_update") for cache in ("cold", "warm")}
    import statistics
    from assessment.recovery_study import ROUTINE
    routine = result.get("device") == "hip" and result.get("fixture") is False and not result.get("reduced")
    for cache in direct:
        rows = [r for r in result.get("trials", ()) if r.get("reader") == "direct"
                and r["cache"]["requested"] == cache]
        if len(rows) != 3 or not all(
                r["cache"]["verified"] and r.get("index_reused") and r.get("pending_dispatched")
                and r.get("settings") == ROUTINE and r.get("examples") == ROUTINE["training_batch_size"]
                for r in rows):
            routine = False
        elif statistics.median(r["timing"]["launch_to_update_ns"] for r in rows) / 1e6 != direct[cache]:
            routine = False
    status = "unmeasured" if not routine or None in direct.values() else "met" if max(direct.values()) < 300000 else "missed"
    return dict(status=status, direct_ms=direct, routine_verified=routine, settings=ROUTINE, target_below_ms=300000)


def check_worker_update(repo, engine, engine_checkout=None):
    """Only the host wrapper and worker study may differ from the tested engine."""
    if len(engine) != 40 or any(c not in "0123456789abcdef" for c in engine):
        raise ValueError("expected a full engine commit for the worker repair")
    git = ["git", "-C", str(repo)]
    if capture([*git, "status", "--porcelain"]):
        raise ValueError("worker repair requires a clean validation checkout")
    # The wheel, canary and every input to the completed trials must match.
    # The worker study is mounted separately and hashed in each pair's receipt.
    exclusions = []
    if engine_checkout is not None:
        # Only the worker arm runs the updated canary. The upstream checks
        # and continuation still execute the original file, byte for byte.
        base = ["git", "-C", str(engine_checkout)]
        if (capture([*base, "rev-parse", "HEAD"]) != engine or capture([*base, "status", "--porcelain"])
                or Path(capture([*base, "rev-parse", "--show-toplevel"])).resolve() != engine_checkout
                or "," in str(engine_checkout)):
            raise ValueError("expected a clean checkout of the original engine for validation")
        exclusions.append(":!scripts/clean-state-canary.py")
    changes = capture([*git, "diff", "--name-only", "--no-renames", engine, "HEAD", "--", ".", *exclusions,
                       ":!assessment/recipient_study.py", ":!scripts/validate_requalification_hip.py",
                       ":!scripts/validate-004-all-hip.sh", ":!tests", ":!specs", ":!README.md"])
    if changes:
        raise ValueError(f"worker repair changes files outside the benchmark: {changes}")


class Candidate(Handoff):
    """Host-side, standard-library only. The installed wheel runs in the image."""

    def __init__(self, args, summary, progress):
        super().__init__(args.output, summary)
        self.progress = progress
        self.args = args
        self.catalog = args.catalog
        self.source = self.output / "pin"
        self.render = os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")
        self.start = time.monotonic()
        self.reader = runpy.run_path(str(REPO / "src/oeis_learn/archive_reader.py"))
        self.revision = capture(["git", "-C", str(REPO), "rev-parse", "HEAD"])
        if args.engine_checkout:
            self.engine_code = args.engine_checkout.resolve()
        if args.worker_fix_for:
            check_worker_update(REPO, args.worker_fix_for, self.engine_code if args.engine_checkout else None)
            summary["worker_study_revision"] = self.revision
            self.revision = args.worker_fix_for
        self.image = None

    def stage(self, name, action, **options):
        start = time.monotonic()

        phase = "image" if name == "build" else name
        description = {
            "image": "Checking Podman image for " + self.revision[:12],
            "build": "Building revision-matched image. See build.jsonl and build.stderr.log",
            "capture": "Checking or copying the SQLite archive and checkpoint",
            "device": "Checking installed wheel and ROCm device",
            "parity": "Comparing direct and exhaustive CPU recovery",
            "history": "Checking sealed files and all audit origins",
            "recovery": "12 recovery trials, 2/16/12 with visible index, donors, 32-example update and save",
            "storage": "Comparing cache layouts on a disposable 100,000-row sample",
            "continuation": "Training, saving and reopening a fresh disposable copy",
        }.get(name, "Comparing 2/16/12 and 2/12/16 on matched work")
        self.progress.note(phase, description, status="started")
        self.summary.pop("current_arm", None)
        save_attempt(self.output, self.summary, phase, running=True)
        try:
            result = super().stage(name, action, **options)
            self.check_budget()
        except BaseException as exc:
            row = self.summary["stages"][name]
            row.update(status="failed", detail=str(exc) or "interrupted", exit_code=getattr(exc, "returncode", 1))
            raise
        finally:
            row = self.summary["stages"][name]
            row["elapsed_s"] = time.monotonic()-start
            self.progress.note(phase, f"{name} took {duration(row['elapsed_s'])}",
                               status="reused" if row.get("reused") else row["status"])
        return result

    def check_budget(self, needed=0):
        used = 0
        seen = set()
        for path in self.output.rglob("*"):
            try:
                st = path.lstat()
            except FileNotFoundError:
                continue
            key = st.st_dev, st.st_ino
            if key not in seen:
                used += st.st_blocks * 512
                seen.add(key)
        free = shutil.disk_usage(self.output).free
        self.summary.setdefault("free_before", free)
        self.summary.update(peak_bytes=max(used, self.summary.get("peak_bytes", 0)),
                            free_min=min(free, self.summary.get("free_min", free)), free_after=free)
        if used + needed > self.args.max_extra_bytes or free < needed:
            raise ValueError(f"space budget exceeded: allocated {used}, next {needed}")
        if time.monotonic() - self.start >= self.args.max_seconds:
            raise TimeoutError("wall time budget expired")

    def command(self, *argv, worker=False, **options):
        code = REPO if worker else self.engine_code
        cmd = super().command(*argv, code=code, **options)
        # No live input mounts. The host SQLite backup is the only source.
        mounts = ["--mount", f"type=bind,src={code / 'assessment'},dst=/assessment,readonly",
                  "-e", "PYTHONPATH=/", "-e", "TMPDIR=/output/tmp", "-e", "SQLITE_TMPDIR=/output/tmp",
                  "-e", "OEIS_TESTED_SEED=", "-e", "PYTHONDONTWRITEBYTECODE=1",
                  "-e", "OEIS_VALIDATION_PROGRESS=/output/tmp/updates.jsonl"]
        for i, root in enumerate(self.args.history_root):
            mounts.extend(["--mount", f"type=bind,src={root},dst=/history-{i},readonly"])
        cmd[cmd.index(self.image):cmd.index(self.image)] = mounts
        return cmd

    def invoke(self, name, command, *, timed=False):
        self.check_budget()
        out = self.output / f"{name}.jsonl"
        err = self.output / f"{name}.stderr.log"
        timer = self.output / "tmp" / "arm.running"
        if timed:
            timer.unlink(missing_ok=True)
        updates = self.output / "tmp" / "updates.jsonl"
        updates.write_text("")
        phase = self.progress.stage

        def forward(stream):
            while True:
                offset = stream.tell()
                line = stream.readline()
                if not line.endswith("\n"):
                    stream.seek(offset)
                    return
                event = json.loads(line)
                prefix = f"{name} | " if name != phase else ""
                self.progress.note(phase, prefix + event["message"], eta_s=event.get("eta_s"))

        with out.open("w") as stdout, err.open("w") as stderr, updates.open() as stream:
            process = subprocess.Popen(command, stdout=stdout, stderr=stderr)
            try:
                while process.poll() is None:
                    forward(stream)
                    self.check_budget()
                    if timed:
                        try:
                            if time.time() - timer.stat().st_mtime > self.args.run_seconds:
                                raise TimeoutError(f"{name} arm time budget expired")
                        except FileNotFoundError:
                            pass
                    time.sleep(0.1)
                forward(stream)
            except BaseException:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise
        self.check_budget()
        if process.returncode:
            if timed:
                try:
                    failure = json.loads(out.read_text())
                    if isinstance(failure, dict) and failure.get("status") == "failed":
                        self.summary["failed_worker_arm"] = dict(failure, arm=name)
                except ValueError:
                    pass  # A killed arm need not have delivered a final frame.
            with err.open("rb") as stream:
                stream.seek(max(0, err.stat().st_size - 2048))
                detail = stream.read().decode(errors="replace")
            raise ValueError(f"{name} exited {process.returncode}, see {err.name}: {detail}")
        return json.loads(out.read_text())

    def capture_pin(self, db, pin):
        size = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
        generation = pin["generation"]
        name = f"generation-{generation:08d}.pt"
        self.check_budget(size + (self.args.source / name).stat().st_size)
        with tempfile.TemporaryDirectory(dir=self.output) as directory:
            stage = Path(directory)
            receipt = self.reader["capture"](db, self.args.source, stage, generation)
            if receipt != pin or digest(stage / "checkpoint.pt") != pin["checkpoint_digest"]:
                raise ValueError("source publication changed or checkpoint digest failed")
            (stage / "checkpoint.pt").rename(stage / name)
            (stage / "source.sqlite").rename(stage / "archive.sqlite")
            (stage / "writer.lock").touch()
            with closing(sqlite3.connect(stage / "archive.sqlite")) as copy, copy:
                if copy.execute("PRAGMA user_version").fetchone()[0] != self.reader["ARCHIVE_FORMAT"]:
                    raise ValueError("candidate requires a compact archive")
                copy.execute("PRAGMA foreign_keys=ON")
                for table in ("solution_tags", "evidence_seals"):
                    copy.execute(f"""DELETE FROM {table} WHERE (entry,structure) IN
                        (SELECT entry,structure FROM discovery_members WHERE generation>?)""", (generation,))
                copy.execute("DELETE FROM generations WHERE id>?", (generation,))
                copy.execute("UPDATE info SET value=? WHERE key='head'", (str(generation),))
            if self.source.exists():
                # Replacing an invalid pin must not retain its journals or bundles.
                old = Path(tempfile.mkdtemp(dir=self.output / "tmp"))
                self.source.rename(old / "old-pin")
                shutil.rmtree(old)
            self.source.mkdir()
            for path in stage.iterdir():
                path.replace(self.source / path.name)
        return pin

    def execute(self, args):
        self.check_budget()
        (self.output / "tmp").mkdir(exist_ok=True)
        self.stage("image", self.resolve_image, reusable=False)
        with (args.source / "writer.lock").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                active = False
            except BlockingIOError:
                active = True
            self.summary["writer_active"] = active
            self.progress.note('capture', 'Checking source and hashing publication' +
                               (' (writer active, timing deferred)' if active else ' (writer idle)'))
            wal = args.source / "archive.sqlite-wal"
            if active or (wal.exists() and wal.stat().st_size):
                self.private_snapshot(wal)
            else:
                with closing(self.reader["open_reader"](args.source, immutable=True)) as db:
                    self.pin(db)
            self.stage("device", lambda: self.invoke("device", self.command("-c", PROBE, hip=True, python=True)),
                       reusable=False)
            self.validate(active)

    def private_snapshot(self, wal):
        # Even mode=ro can update reader marks in the live -shm. Rebuild that
        # index privately. SQLite checks WAL salts and committed frame checksums.
        archive = self.args.source / "archive.sqlite"

        def stamp(path):
            try:
                info = path.stat()
                return info.st_ino, info.st_size, info.st_ctime_ns
            except FileNotFoundError:
                return None

        for _ in range(3):
            with tempfile.TemporaryDirectory(dir=self.output) as scratch:
                before = {path: stamp(path) for path in (archive, wal)}
                self.check_budget(sum(item[1] for item in before.values() if item))
                try:
                    for path, item in before.items():
                        if item:
                            shutil.copyfile(path, Path(scratch) / path.name)
                except FileNotFoundError:
                    continue
                if any(stamp(path) != item for path, item in before.items()):
                    continue
                with closing(sqlite3.connect(Path(scratch) / archive.name)) as db:
                    self.pin(db)
                    return
        raise ValueError("archive or WAL changed during three captures, retry in an idle interval")

    def pin(self, db):
        head = self.reader["latest"](db)
        if not head:
            raise ValueError("no completed generation")
        pin, _, filename = self.reader["publication"](db, self.args.generation or head[0])
        self.progress.note('capture', f"G{pin['generation']} model {pin['model_version']:,}, hashing input files")
        bundle = self.args.source / filename
        if (filename != f"generation-{pin['generation']:08d}.pt" or bundle.is_symlink()
                or not bundle.is_file() or digest(bundle, self.progress) != pin["checkpoint_digest"]):
            raise ValueError(f"source checkpoint missing or changed at generation {pin['generation']}")
        # Bind reuse to the actual source archive too. A previously good pin
        # cannot vouch for changed input bytes with the same publication row.
        source = Path(db.execute("PRAGMA database_list").fetchone()[2])
        seals = [digest(source, self.progress)]
        wal = Path(str(source) + "-wal")
        if wal.exists() and wal.stat().st_size:
            seals.append(digest(wal, self.progress))
        self.summary["identity"] = dict(pin, image=self.image, revision=self.revision,
            source=str(self.args.source), catalog=digest(self.catalog / "snapshot.json"),
            rules=ALL_RULES if self.args.all_rules else self.args.rules,
            render=self.render, arm_seconds=self.args.run_seconds)
        self.stage("capture", lambda: self.capture_pin(db, pin),
                   validate=lambda: [pin, seals, tree_digest(self.source, self.progress)])


    def checked(self, name, action, *, dependencies=(), inputs=None):
        """A receipt binds its log bytes and the exact upstream attempts."""
        def postcondition():
            return dict(identity=self.summary["identity"], inputs=inputs,
                        upstream={k: digest(self.output / f"{k}.receipt.json") for k in dependencies},
                        outputs={p.name: digest(p) for suffix in ("*.jsonl", "*.failures.zip")
                                 for p in self.output.glob(name + suffix)})

        def perform():
            result = action()
            if not isinstance(result, dict) or result.get("status", "passed") != "passed":
                raise ValueError(f"{name} validation failed")
            if self.args.all_rules and name == "recovery":
                trials = result.get("trials", [])
                if len(trials) != 12 or any(t.get("rewrite_rules") != ALL_RULES["rules"] for t in trials):
                    raise ValueError("inconsistent all-rules recovery trials")
            return dict(result, completed_ns=time.time_ns())

        return self.stage(name, perform, validate=postcondition)

    def canary(self, name, stage, *extra, hip=False):
        options = []
        if self.args.all_rules:
            options.append("--all-rules")
            if stage in ("history", "workers"):
                path = self.output / f"{name}.failures.zip"
                path.unlink(missing_ok=True)
                options.extend(["--failure-output", f"/output/{path.name}"])
        result = self.invoke(name, self.command("/validation/clean-state-canary.py", "--candidate-stage",
            stage, *extra, *options, "--device", "hip" if hip else "cpu", python=True, hip=hip,
            worker=stage == "workers"), timed=stage == "workers")
        if self.args.all_rules:
            if result.get("rewrite_policy") != ALL_RULES:
                raise ValueError(f"{name} did not use the complete rewrite policy")
            if stage == "parity" and result.get("rule_checks", {}).get("targeted") != ALL_RULES["rules"]:
                raise ValueError("incomplete directed rule checks")
            if stage in ("history", "workers"):
                metrics = result["measured_rewrites"]
                if not metrics["audits"] or metrics["unchecked"]:
                    raise ValueError(f"{name} has missing or unchecked rewrite decisions")
                failures = metrics["rejected"] + metrics["inconclusive"]
                if failures:
                    evidence = metrics["evidence"]
                    if evidence["name"] != path.name or digest(path) != evidence["sha256"]:
                        raise ValueError(f"{name} has inconsistent failure evidence")
                self.progress.note(name.split("-")[0], f"{name} checked {metrics['audits']} audits, "
                    f"{metrics['positions']:,} compared positions, {failures} fallbacks, "
                    f"{metrics['alerts']['numeric_disagreement']} numeric disagreements")
        return result

    def history(self):
        roots = []
        for i, root in enumerate(self.args.history_root):
            roots.extend(["--history-root", f"/history-{i}"])
            path = root / "lineage.sqlite"
            if path.is_file():
                try:
                    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
                        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                            raise ValueError(f"invalid lineage database at {root}")
                except sqlite3.Error as exc:
                    raise ValueError(f"unreadable lineage at {root}: {exc}") from exc
            for manifest in root.rglob("snapshot.json"):
                for filename, expected in json.loads(manifest.read_text()).get("sha256", {}).items():
                    path = (manifest.parent / filename).resolve()
                    if not path.is_relative_to(root) or self.history_digests.get(path) != expected:
                        raise ValueError(f"changed history seal for {filename}")
        return self.canary("history", "history", *roots)

    def on_clone(self, name, stage, *options):
        self.check_budget(sum(p.stat().st_size for p in self.source.iterdir()))
        with tempfile.TemporaryDirectory(dir=self.output / "tmp") as scratch:
            state = Path(scratch) / "state"
            shutil.copytree(self.source, state)
            if tree_digest(state, self.progress) != self.pin_digest:
                raise ValueError("clone differs from captured publication")
            (state.parent / "disposable").touch()
            return self.canary(name, stage, "--state", "/output/" + str(state.relative_to(self.output)),
                               *options, hip=True)

    def pair(self, name, repeat, reference):
        arms = [split[1:] for split in recipient_study.SPLITS]
        if repeat % 2:
            arms.reverse()
        results = []
        settings = self.summary["worker_settings"]
        start = time.monotonic()
        for i, (solver, check) in enumerate(arms):
            self.summary["current_arm"] = f"{name}-{solver}"
            save_attempt(self.output, self.summary, name, running=True)
            self.progress.note(name, f"Repeat {repeat+1}/3, worker arm {i+1}/2, split 2/{solver}/{check}, "
                               f"cloning then running up to {self.args.run_seconds}s of measured work",
                               eta_s=time.monotonic()-start if i else None)
            row = self.on_clone(f"{name}-{solver}", "workers", "--solver-workers", solver,
                                "--check-workers", check, "--run-seconds", self.args.run_seconds)
            if (row.get("settings") != settings or not row.get("streams")
                    or any(s["split"] != [2, solver, check] for s in row["streams"])):
                raise ValueError("unexpected worker settings or missing matched work")
            signature = recipient_study.arm_signature(row, settings)
            if reference is None:
                reference = row
            elif signature != recipient_study.arm_signature(reference, settings):
                differences = recipient_study.worker_difference(reference, row)
                self.summary["worker_mismatch"] = dict(
                    reference=f"pair1-{reference['streams'][0]['split'][1]}",
                    actual=self.summary["current_arm"], differences=differences)
                raise ValueError(f"{name} has unmatched work in {', '.join(differences)}. "
                                 "See worker_mismatch in review.zip.")
            self.progress.note(name, f"{name}-{solver} complete, work digest {signature[:12]}")
            results.append(row)
        return dict(arms=results, repeat=repeat+1, work_sha256=signature,
                    scope="frozen proposals through drain, one save per arm")

    def validate(self, active):
        self.progress.note("parity", "Checking capture and hashing catalog index, WAL and source files")
        self.pin_digest = tree_digest(self.source, self.progress)
        identity = self.summary["identity"]
        identity.update(archive=self.pin_digest, catalog_objects=catalog_identity(self.catalog, self.progress),
                        guest=self.summary["stages"]["device"]["result"].get("guest"),
                        canary=digest(self.engine_code / "scripts/clean-state-canary.py"))
        parity = self.checked("parity", lambda: self.canary("parity", "parity"), dependencies=["capture"])
        self.summary["rewrite_policy"] = parity.get("rewrite_policy")
        if self.args.all_rules:
            self.progress.note("parity", f"All {len(ALL_RULES['rules'])} directed checks passed. "
                               "Combined rule list active on disposable copies.")
        if active:
            self.summary.update(status="deferred", reason="defer device timing and mutable history until writer is idle")
            return
        history = {}
        self.history_digests = {}
        for root in self.args.history_root:
            self.progress.note("history", f"Computing input hashes for {root}")
            history[str(root)] = tree_digest(root, self.progress, files=self.history_digests)
        self.checked("history", self.history, dependencies=["parity"], inputs=history)
        benchmark = "/validation/benchmark-clean-state.py"
        result = self.checked("recovery", lambda: self.invoke("recovery", self.command(benchmark, "--recovery",
            *(["--all-rules"] if self.args.all_rules else []), "--catalog", "/catalog", "--state", "/source", "--device", "hip", "--repeats", 3,
            python=True, hip=True)), dependencies=["parity"])
        target = self.summary["recovery_target"] = recovery_target(result)
        self.progress.note("recovery", f"Direct recovery medians in ms {target['direct_ms']}, 300s target {target['status']}")
        for i, root in enumerate(self.args.history_root):
            if (root / "tested.sqlite").is_file():
                cache = self.summary["storage_cache"] = str(root / "tested.sqlite")
                self.checked("storage", lambda: self.invoke("storage", self.command(benchmark, "--storage",
                    "--catalog", "/catalog", "--state", "/source", "--cache", f"/history-{i}/tested.sqlite",
                    "--cache-sample", 100000, "--repeats", 3, python=True)), dependencies=["history"], inputs=dict(cache=cache))
                break
        else:
            self.summary["storage"] = "no closed tested cache supplied, measure growth in the continuation"
            self.progress.note("storage", self.summary["storage"], status="skipped")
        settings = self.summary["worker_settings"] = recipient_study.worker_settings(self.args.run_seconds)
        write_json(self.output / "worker-settings.json", settings)
        trial_inputs = dict(settings=settings, canary=digest(REPO / "scripts/clean-state-canary.py"),
                            implementation=digest(REPO / "assessment/recipient_study.py"),
                            pairing=digest(REPO / "assessment/study.py"))
        if self.args.worker_fix_for:
            trial_inputs["worker_study_revision"] = self.summary["worker_study_revision"]
        pairs = []
        for repeat in range(settings["repeats"]):
            name = f"pair{repeat+1}"
            expected = pairs[0]["work_sha256"] if pairs else None
            reference = pairs[0]["arms"][0] if pairs else None
            pairs.append(self.checked(name, lambda: self.pair(name, repeat, reference),
                                      dependencies=["history", "recovery"],
                                      inputs=dict(trial_inputs, work_sha256=expected)))
        comparison = recipient_study.compare_splits(pairs, settings)
        self.summary.pop("current_arm", None)
        self.summary["worker_comparisons"] = comparison["comparisons"]
        for key in ("allocation", "worker_failures_by_pool", "worker_decision"):
            self.summary[key] = comparison[key]
        self.checked("continuation", lambda: self.on_clone("continuation", "continue"),
                     dependencies=["history", "recovery"])
        self.progress.note("recheck", "Rechecking the catalog, capture and all history inputs")
        if catalog_identity(self.catalog, self.progress) != identity["catalog_objects"]:
            raise ValueError("catalog changed during validation")
        if tree_digest(self.source, self.progress) != self.pin_digest or any(
                tree_digest(Path(k), self.progress) != v for k, v in history.items()):
            raise ValueError("capture or history changed during validation")


def save_attempt(output, summary, stage, *, running=False):
    """Persist the last stage before invoking it, including across abrupt stops."""
    stages = summary["stages"]
    reason = summary.get("detail") or summary.get("reason") or ""
    attempt = dict(number=summary["manual_commands"], stage=stage, arm=summary.get("current_arm"),
                   status="interrupted" if running else summary["status"],
                   reason="no completion recorded" if running else reason[-2048:],
                   elapsed_s=summary.get("elapsed_s"), peak_bytes=summary.get("peak_bytes", 0),
                   free_min=summary.get("free_min"),
                   reused=[key for key, row in stages.items() if row.get("reused")],
                   invalidated=[key for key, row in stages.items() if row.get("invalidated") and not row.get("reused")])
    attempts = [*summary["attempts"][-15:], attempt]
    peak = max(attempt["peak_bytes"], summary.get("previous_peak_bytes", 0))
    write_json(output / "candidate.json", dict(mode="candidate", all_rules=summary.get("all_rules", False),
                                               commands=attempt["number"],
                                               attempts=attempts, peak_bytes=peak))
    if not running:
        summary.update(attempts=attempts, earlier_attempts_omitted=attempt["number"]-len(attempts),
                       peak_bytes=peak)


def candidate(args):
    args.output, args.catalog, args.source = (p.resolve() for p in (args.output, args.catalog, args.source))
    roots = [Path(os.getenv("OEIS_HISTORY_DIR") or args.source.with_name(args.source.name + ".history")),
             Path(os.getenv("OEIS_CONVERSION_HISTORY") or args.source.parent / "history")]
    earlier = [Path(p) for p in os.getenv("OEIS_HISTORY_ROOTS", "").split(os.pathsep) if p]
    args.history_root = list(dict.fromkeys(p.resolve() for p in args.history_root + earlier +
                                           [r for r in roots if r.is_dir()]))
    for path in [args.catalog, args.source, *args.history_root]:
        if path.is_relative_to(args.output) or args.output.is_relative_to(path) or "," in str(path) or "," in str(args.output):
            raise ValueError("candidate output must be separate from every input and mount paths must be comma-free")
    args.output.mkdir(parents=True, exist_ok=True)
    marker = args.output / "candidate.json"
    if any(args.output.iterdir()) and not marker.exists():
        raise ValueError("use a new directory or resume a candidate output")
    if any(p.is_symlink() or (p.is_file() and p.stat().st_nlink > 1) for p in args.output.rglob("*")):
        raise ValueError("unexpected link in candidate output")
    summary = dict(status="failed", stages={}, exit_code=1, cutover=False, uploads=0, all_rules=args.all_rules)

    def expired(signum, _frame):
        if signum == signal.SIGTERM:
            raise InterruptedError("received SIGTERM")
        raise TimeoutError("candidate wall time expired")

    with (args.output / "handoff.lock").open("a+b") as lock, Progress(args.output, args.max_seconds, summary) as log:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not marker.exists():
            write_json(marker, {"mode": "candidate", "all_rules": args.all_rules})
        elif json.loads(marker.read_bytes()).get("mode") != "candidate":
            raise ValueError("unexpected candidate marker")
        record = json.loads(marker.read_bytes())
        if record.get("all_rules", False) != args.all_rules:
            raise ValueError("different rewrite policy in this output, use a separate directory")
        previous = record.get("commands", 0)
        summary.update(attempts=record.get("attempts", []), previous_peak_bytes=record.get("peak_bytes", 0))
        summary.update(manual_commands=previous+1, retries=previous, setup_commands=0,
                       follow_up="repeat the same command after repairing the reported failure",
                       limits=dict(wall_s=args.max_seconds, arm_s=args.run_seconds, extra_bytes=args.max_extra_bytes))
        save_attempt(args.output, summary, "preflight", running=True)
        start = time.monotonic()
        signal.signal(signal.SIGALRM, expired)
        signal.signal(signal.SIGTERM, expired)
        signal.alarm(args.max_seconds)
        try:
            log.note("preflight", f"Attempt {previous+1}, output {args.output}, cap {args.max_extra_bytes/(1<<30):g} GiB, "
                     f"12 recovery trials and 6 matched arms (up to {args.run_seconds}s active each). "
                     "Heartbeat every 30s. Estimates apply to the current stage.", status="started")
            for path in [args.source, args.catalog, *args.history_root]:
                if not path.is_dir():
                    raise ValueError(f"missing input directory {path}")
            summary.update(host=dict(kernel=os.uname().release, architecture=os.uname().machine,
                                     logical_cpus=os.cpu_count(), python=sys.version.split()[0]),
                           history_roots=[str(path) for path in args.history_root])
            if args.rules is not None:
                raise ValueError("candidate mode accepts only defaults or --all-rules, omit --rules")
            study = Candidate(args, summary, log)
            study.execute(args)
            if summary["status"] != "deferred":
                summary.update(status="passed")
            summary["exit_code"] = 0
            summary["follow_up"] = ("repeat when the writer is idle" if summary["status"] == "deferred"
                                    else "return review.zip for assessment, leave the launch selection unchanged")
        except (KeyboardInterrupt, OSError, sqlite3.Error, ValueError, KeyError, subprocess.SubprocessError) as exc:
            summary["detail"] = str(exc) or "interrupted"
            summary["failed_stage"] = log.stage
            summary["last_passed"] = next((k for k, v in reversed(summary["stages"].items())
                                           if v["status"] == "passed"), None)
            log.note(log.stage, summary["detail"], status="failed")
        finally:
            signal.alarm(0)
            summary.update(elapsed_s=time.monotonic()-start,
                           recommendation="retain live settings, review validated evidence before maintenance")
            save_attempt(args.output, summary, log.stage)
            package(args.output, summary)
            hint = {"failed": "Repeat the same command after repair.",
                    "deferred": "Repeat when the writer is idle.",
                    "passed": "Validation only. No live switch."}[summary["status"]]
            log.note("review", f"{hint} Review {args.output / 'review.zip'}", status=summary["status"])
    print(json.dumps(summary))
    return summary["exit_code"]


def positive(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--rules", help="selected simplification rules for this rebuild")
    parser.add_argument("--all-rules", action="store_true",
                        help="experiment with the full registered simplifier on disposable candidates")
    parser.add_argument("--engine-checkout", type=Path,
                        help="use this verified original checkout for every stage except the worker comparison")
    parser.add_argument("--worker-fix-for", metavar="ENGINE_COMMIT",
                        help="run a corrected worker benchmark with the unchanged all-rules engine")
    parser.add_argument("--watch-entry", action="append", help="OEIS ID to reconcile and replay (repeatable)")
    parser.add_argument("--generation", type=positive)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--run-seconds", type=positive)
    parser.add_argument("--rebuild-workers", type=positive, default=1, metavar="N",
                        help="concurrent CPU evaluators during requalification")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--candidate", action="store_true", help="validate a completed publication on disposable copies")
    parser.add_argument("--history-root", type=Path, action="append", default=[])
    parser.add_argument("--max-seconds", type=positive)
    parser.add_argument("--max-extra-bytes", type=positive)
    mode.add_argument("--resume-from", type=Path, metavar="OUTPUT",
                      help="recover the original paths, generation and run settings from this output")
    mode.add_argument("--stop-rebuild", type=Path, metavar="OUTPUT",
                      help="stop the active rebuild for this output and print its committed input count")
    args = parser.parse_args(argv)
    if args.engine_checkout and not args.worker_fix_for:
        parser.error("--engine-checkout requires --worker-fix-for")
    if args.worker_fix_for and not (args.candidate and args.all_rules):
        parser.error("--worker-fix-for requires --candidate --all-rules")
    if args.candidate:
        if not all((args.catalog, args.source, args.output, args.run_seconds, args.max_seconds, args.max_extra_bytes)):
            parser.error("--candidate needs catalog, source, output, run-seconds, max-seconds and max-extra-bytes")
        try:
            return candidate(args)
        except (OSError, ValueError) as exc:
            print(f"Candidate validation failed: {exc}", file=sys.stderr)
            return 1
    if args.all_rules:
        parser.error("--all-rules requires --candidate")
    if args.history_root or args.max_seconds or args.max_extra_bytes:
        parser.error("history-root and budgets require --candidate")
    if args.resume_from and (args.watch_entry or args.rules is not None):
        parser.error("--resume-from uses the recorded rules and entries")
    original = (args.catalog, args.source, args.generation, args.output, args.run_seconds)
    if args.resume_from or args.stop_rebuild:
        if any(original):
            parser.error("use the existing output directory alone with --resume-from or --stop-rebuild")
    elif not all(original):
        parser.error("supply --catalog, --source, --generation, --output and --run-seconds")
    summary = {"status": "failed", "stages": {}}
    can_write = False
    lock = None

    def terminate(*_):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, terminate)
    try:
        if args.stop_rebuild:
            stop_rebuild(args.stop_rebuild.resolve())
            return 0
        args.resume_identity = None
        if args.resume_from:
            args.output = args.resume_from.resolve(strict=True)
            if not (args.output / ".rebuilt.requalify" / "journal.sqlite").is_file():
                raise ValueError("no existing rebuild journal in this output directory")
            args.resume_identity = saved = json.loads((args.output / "identity.json").read_text())
            args.catalog, args.source = Path(saved["catalog"]), Path(saved["source"])
            args.generation = saved["source_generation"]
            args.run_seconds = int(saved["options"]["--run-seconds"])
        args.catalog = args.catalog.resolve()
        args.source = args.source.resolve()
        args.output = args.output.resolve()
        for path in (args.source, args.catalog):
            if args.output == path or path in args.output.parents or args.output in path.parents:
                raise ValueError("output must be separate from the source and catalog")
        args.output.mkdir(parents=True, exist_ok=True)
        if any(path.is_symlink() for path in args.output.iterdir()):
            raise ValueError("handoff output contains a symbolic link")
        lock = (args.output / "handoff.lock").open("a+b")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("another handoff owns this output directory") from exc
        can_write = True
        Handoff(args.output, summary).execute(args)
        summary.update(status="passed", exit_code=0)
    except (
        KeyboardInterrupt,
        OSError,
        ValueError,
        KeyError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        summary.update(
            exit_code=130 if isinstance(exc, KeyboardInterrupt) else getattr(exc, "returncode", 1),
            detail=str(exc) or "interrupted",
        )
    finally:
        if can_write:
            write_json(args.output / "summary.json", summary)
        if lock is not None:
            lock.close()
        if not args.stop_rebuild or summary.get("detail"):
            print(json.dumps(summary, sort_keys=True))
    return summary["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
