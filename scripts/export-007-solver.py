#!/usr/bin/env python3
"""Opt-in visible-only export. Run from the checkout containing the Phase 16 tools."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

# Also support git show ...:scripts/export-007-solver.py | python3 -
sys.path.insert(0, str(Path.cwd()))
from assessment.sampler_files import (
    atomic_output,
    checkpoint,
    file_digest,
    stopped_source,
)
from assessment.sampler_workstation import inspect_image, mount
from assessment.solver.cases import capture_cases
from assessment.trial_records import digest
from assessment.trial_replay import publication_identity
from scripts import profile_capture

# Reuse the already installed, revision-pinned solver image. Only the two
# immutable databases are mounted. Its existing oracle checks saved bindings.
EXTRACT = """
import contextlib, json, sys
from pathlib import Path
from assessment.solver.cases import archive_cases
with contextlib.redirect_stdout(sys.stderr):
    panels = [archive_cases(Path('/source'), n)[0] for n in (2048, 8192)]
json.dump(panels, sys.stdout, separators=(',', ':'))
"""


def load_capture(root, publication, revision):
    base = root / "attempts/capture"
    if not (base / "selected.json").is_file():
        raise ValueError(f"no completed HIP capture yet in {base}")
    selected = json.loads((base / "selected.json").read_bytes())
    folder = base / f"{int(selected['number']):04}"
    receipt = json.loads((folder / "receipt.json").read_bytes())
    source = folder / "result/cases.json"
    if (
        (root / "invalid.json").exists()
        or selected["sha256"] != profile_capture.digest(receipt)
        or receipt["number"] != selected["number"]
        or receipt["kind"] != "capture"
        or receipt["status"] != "completed"
        or source.is_symlink()
        or file_digest(source) != receipt["result"]["signature"]
    ):
        raise ValueError("invalid HIP capture")
    data = json.loads(source.read_bytes())
    if data["opening"] != publication or data["revision"] != revision:
        raise ValueError("HIP capture and stopped publication differ")
    return data


def pack(path, data, primary, extended):
    # Construct a new allowlist. Never include jobs, bound examples, outcomes
    # or the wider case record, even if the producer later adds fields.
    entries = {}

    def project(case):
        return dict(
            id=case["id"],
            group=entries.setdefault(case["entry"], len(entries)),
            structure=case["structure"],
            terms=case["prompt"]["terms"],
            subset=case["subset"],
        )

    seen = {c["id"] for c in primary}
    fitting = data["fitting"]
    requests = fitting["requests"]
    cases, population = capture_cases(data, len(requests))
    params = (r for r in requests if "(param.get " in r["structure"])
    assigned = set(fitting["assignment_ids"])
    payload = dict(
        format="visible-007-v1",
        population=population,
        archive=[project(c) for c in primary],
        extra=[project(c) for c in extended if c["id"] not in seen],
        requests=[
            dict(
                project(c),
                assigned=r["id"] in assigned,
                retry=r["parent"] is not None,
                skipped=bool(r["skipped"]),
            )
            for c, r in zip(cases, params, strict=True)
        ],
    )
    if not primary or not cases:
        raise ValueError("need both archived and incoming parameterized cases")
    with atomic_output(path) as stream:
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("visible.json", json.dumps(payload, separators=(",", ":")).encode())
        if stream.tell() > 31 << 20:
            raise ValueError("visible export exceeds the upload limit")
    print(
        "Parameterized problems |",
        " | ".join(f"{k} {len(payload[k])}" for k in ("archive", "extra", "requests")),
    )
    print(
        f"Visible templates, terms and routing flags | {path} ({path.stat().st_size / 1048576:.2f} MiB)"
    )


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--state", default=os.environ.get("OEIS_RUN") or "~/oeis-state")
    arg.add_argument("--hip", default="~/oeis-007-short")
    arg.add_argument("--solver", default="~/oeis-007-solver")
    arg.add_argument("--output", default="~/solver-007-visible.zip")
    args = arg.parse_args()
    state, hip, solver, output = (
        Path(x).expanduser().resolve() for x in (args.state, args.hip, args.solver, args.output)
    )
    if output.exists() or any(output.is_relative_to(x) for x in (state, hip, solver)):
        raise ValueError("choose an unused output path outside the studies and state")
    manifest = json.loads((solver / "manifest.json").read_bytes())
    inputs = manifest["inputs"]
    if inputs["plan"]["mode"] != "solver" or profile_capture.digest(inputs) != manifest["id"]:
        raise ValueError("invalid solver manifest")
    image = inspect_image(inputs["image"], inputs["revision"])
    cmd = [
        "podman",
        "--runtime=crun",
        "run",
        "--rm",
        "--network=none",
        "--userns=keep-id",
        "-e",
        "PYTHONPATH=/trial:/trial/scripts",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
    ]
    with stopped_source(state):
        proof = publication_identity(checkpoint(state))
        print("Checking selected HIP capture", flush=True)
        data = load_capture(hip, digest(proof), proof["catalog"])
        for rel in ("archive.sqlite", "history/lineage.sqlite"):
            db = state / rel
            if not db.is_file() or db.resolve() != db:
                raise ValueError(f"missing or redirected {rel}")
            for suffix in ("-wal", "-journal"):
                side = Path(str(db) + suffix)
                if side.exists() and side.stat().st_size:
                    raise ValueError("close the databases first")
            cmd.extend(mount(db, f"/source/{rel}"))
        print("Rechecking original and additional archived successes", flush=True)
        panels = json.loads(
            subprocess.check_output([*cmd, "--entrypoint", "python3", image, "-c", EXTRACT])
        )
    pack(output, data, *panels)


if __name__ == "__main__":
    main()
