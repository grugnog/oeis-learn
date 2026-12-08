"""Run the Spec 003 workstation handoff and write one shareable summary."""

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
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENTRIES = ("A055642", "A004925")
ARM_POLICIES = ("observe", "redraw")
PROBE = """import json, os, torch
from oeis_learn import _native
if _native.build_revision() != os.environ['OEIS_CODE_REVISION']:
    raise SystemExit('Installed wheel revision does not match this checkout')
if not torch.version.hip or not torch.cuda.is_available():
    raise SystemExit('ROCm device unavailable: check /dev/kfd, render node and group access')
assert (torch.ones(1, device='cuda') + 1).item() == 2
print(json.dumps({'rocm': torch.version.hip, 'device': torch.cuda.get_device_name(0)}))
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


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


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


def settings(seconds):
    return {
        "--run-seconds": str(seconds),
        "--fast-workers": os.getenv("OEIS_FAST_WORKERS", "2"),
        "--solver-workers": os.getenv("OEIS_SOLVER_WORKERS", "16"),
        "--check-workers": os.getenv("OEIS_CHECK_WORKERS", "8"),
        "--proposal-batch-size": os.getenv("OEIS_PROPOSAL_BATCH_SIZE", "64"),
        "--training-batch-size": os.getenv("OEIS_TRAINING_BATCH_SIZE", "32"),
        "--independent-draw-rate": os.getenv("OEIS_INDEPENDENT_DRAW_RATE", "1.0"),
        "--solver-fit-seconds": os.getenv("OEIS_SOLVER_FIT_SECONDS", "30.0"),
        "--discovery-policy": os.getenv("OEIS_DISCOVERY_POLICY", "trial"),
    }


class Handoff:
    def __init__(self, output, summary):
        self.output = output
        self.summary = summary

    def command(self, *argv, hip=False, python=False):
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
            f"type=bind,src={REPO / 'scripts'},dst=/validation,readonly",
        ]
        if hip:
            common += ["--device", "/dev/kfd", "--device", self.render]
        if python:
            common += ["--entrypoint", "python3"]
        return [*common, self.image, *map(str, argv)]

    def stage(self, name, action, *, validate=None, log=None, reusable=True, reusable_result=None):
        receipt = self.output / f"{name}.receipt.json"
        record = self.summary["stages"][name] = {"status": "running"}
        if log:
            record.update(stdout=f"{name}.jsonl", stderr=f"{name}.stderr.log")
        try:
            if reusable and receipt.exists():
                saved = json.loads(receipt.read_text())
                try:
                    valid = validate is None or validate() == saved.get("postcondition")
                except (OSError, ValueError, sqlite3.Error):
                    valid = False
                if valid and (reusable_result is None or reusable_result(saved.get("result"))) and (not log or (self.output / record["stdout"]).is_file()):
                    record.update(saved, reused=True)
                    return saved.get("result")
            receipt.unlink(missing_ok=True)
            result = action()
            record.update(status="passed", exit_code=0, result=result)
            if validate:
                record["postcondition"] = validate()
            if reusable:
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
        self.render = os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")
        image = os.getenv("OEIS_HIP_IMAGE")
        persisted = self.output / "identity.json"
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
                        str(REPO),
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
            "options": settings(args.run_seconds),
        }
        self.summary["identity"] = identity
        if persisted.exists() and json.loads(persisted.read_text()) != identity:
            raise ValueError("workstation input identity changed; use a fresh output directory")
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
                             any(r["disposition"] == "unresolved" for r in old["inputs"]))
            self.run(
                "source_replay",
                self.command("-c", EVIDENCE, "/catalog", "/source", args.generation, *ENTRIES, python=True),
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
                ),
                validate=lambda: checkpoint(rebuilt, verify_bytes=True)["digest"],
                reusable_result=lambda _: not retry,
            )
        start = checkpoint(rebuilt)
        report = self.summary["stages"]["rebuild"]["result"]
        def replay_errors(result):
            errors = []
            for entry in ENTRIES:
                row = result.get(entry, {})
                actual = row.get("representatives")
                expected = {item["input"]: item for item in report["inputs"] if item["entry"] == entry
                            and item.get("representative") == item["input"]}
                if not isinstance(actual, dict) or actual.keys() != expected.keys():
                    errors.append(f"{entry} representative IDs differ: expected {sorted(expected)}, got {sorted(actual or {})}")
                    continue
                for identity, item in expected.items():
                    fresh = actual[identity]
                    if (not fresh.get("audit_id") or fresh.get("outcome") != "pass" or not fresh.get("agrees")
                            or fresh.get("matched") != item["matched"] or fresh.get("stop_reason") != item["stop_reason"]):
                        errors.append(f"{entry} {identity} replay differs: {fresh}")
            return errors

        def require_replay(result):
            errors = replay_errors(result)
            if errors:
                raise ValueError("; ".join(errors))

        self.run(
            "rebuilt_replay",
            self.command(
                "-c", EVIDENCE, "/catalog", "/output/rebuilt", start["generation"], *ENTRIES, python=True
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
        for policy in ARM_POLICIES:
            target = self.output / policy

            def prepare():
                # Move a partial arm aside so failed evidence is retained.
                if target.exists():
                    preserved = Path(tempfile.mkdtemp(dir=self.output, prefix=f"{policy}-interrupted-"))
                    target.rename(preserved / "state")
                shutil.copytree(rebuilt, target, symlinks=False)

            options = [arg for pair in settings(args.run_seconds).items() for arg in pair]

            def completed(_):
                metrics = checkpoint(target)["status"].get("random_proposals", {})
                if metrics.get("policy") != policy or metrics.get("active_seconds", 0) < args.run_seconds:
                    raise ValueError(f"{policy} did not finish the requested active interval")

            self.run(
                policy,
                self.command(
                    "run",
                    "--catalog",
                    "/catalog",
                    "--state",
                    f"/output/{policy}",
                    "--device",
                    "hip",
                    "--archive-transfer",
                    "--cross-target-matching",
                    "--log-progress",
                    "--trial-generation", str(start["generation"]),
                    "--random-proposal-policy",
                    policy,
                    *options,
                    hip=True,
                ),
                action=prepare,
                validate=lambda: {
                    "start": start["digest"],
                    "end": checkpoint(target, verify_bytes=True)["digest"],
                },
                json_output=False,
                check=completed,
            )
        comparison = self.run(
            "comparison",
            self.command(
                "/validation/compare-random-proposals.py",
                "/output/observe",
                "/output/redraw",
                "--start-generation",
                start["generation"],
                python=True,
            ),
            validate=lambda: [checkpoint(self.output / policy)["digest"] for policy in ARM_POLICIES],
        )
        if not any(arm["model_steps"] > 0 for arm in comparison["arms"].values()):
            self.run(
                "hip_training",
                self.command("/validation/requalification_hip_fixture.py", "/output", hip=True, python=True),
            )
        self.summary["comparison"] = comparison
        report = self.summary["stages"]["rebuild"]["result"]
        rows = report["inputs"]
        for entry in ENTRIES:
            entry_rows = [row for row in rows if row["entry"] == entry]
            self.summary.setdefault("entries", {})[entry] = {
                "original_rows": len(entry_rows),
                "outcome": "reconciled" if entry_rows else "absent",
                "dispositions": dict(Counter(row["disposition"] for row in entry_rows)),
                **report.get("by_entry", {}).get(entry, {}),
            }
        self.summary["rebuild"] = {
            key: value for key, value in report.items() if key not in ("inputs", "by_entry")
        }
        self.summary["rebuild"]["unresolved_inputs"] = [
            {key: row[key] for key in ("input", "entry", "detail")}
            for row in rows if row["disposition"] == "unresolved"
        ]
        self.summary["stages"]["rebuild"]["result"] = self.summary["rebuild"]


def positive(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--generation", type=positive, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-seconds", type=positive, required=True)
    args = parser.parse_args(argv)
    summary = {"status": "failed", "stages": {}}
    can_write = False
    lock = None

    def terminate(*_):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, terminate)
    try:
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
        print(json.dumps(summary, sort_keys=True))
    return summary["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
