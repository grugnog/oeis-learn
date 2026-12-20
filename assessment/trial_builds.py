"""Build observations shared by the HIP image probe, guest and offline reader."""

import os
import re
from hashlib import sha256
from pathlib import Path

from .sampler_files import file_digest
from .sampler_validation import digest as json_digest

# The probe has only the assessment mount. Keep host and trainer imports local.
PROBE = """
import json, os, sys
os.environ.update(MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
from assessment.trial_builds import installed
record = installed()
if record["commit"] != sys.argv[1]:
    raise ValueError("installed learner differs from the pinned checkout")
print(json.dumps(record))
"""


def package_id(root):
    return json_digest({str(p.relative_to(root)): file_digest(p) for p in root.rglob("*.py")})


def recipe_id(root):
    from .trial_records import digest

    files = (
        "Dockerfile",
        ".dockerignore",
        "pyproject.toml",
        "Cargo.toml",
        "Cargo.lock",
        "crates/oeis-core/Cargo.toml",
        "crates/oeis-core/build.rs",
        "crates/oeis-bigint-guest/Cargo.toml",
        "src/oeis_learn/writer.py",
        "src/oeis_learn/writer_variants.py",
    )
    return digest({k: file_digest(root / k) for k in files})


def expected_flags(plan, name):
    # The native supervisor adds a direct rustix dependency with event/time/process.
    # Both reviewed recipes use the same locked versions, flags and image bases.
    if "native_workers" in plan["factors"][name]:
        return "3c039ca8d915be553b448bb48432a94f2d1b47168ea460208c2dadc8dad00c14"
    return "7b948a8e717a1823c77111eb797b6919b8397610611a53723bd0ac7985eb62ef"


def installed():
    """Read the actual loaded extension and solver under the measurement environment."""
    import sys
    from importlib.metadata import version
    from inspect import signature

    import torch

    from oeis_learn import _native
    from oeis_learn.qualification import POLICY
    from oeis_learn.run import Run, discovery_settings

    if (
        not torch.version.hip
        or not torch.cuda.is_available()
        or torch.cuda.device_count() != 1
        or torch.cuda.current_device() != 0
        or torch.get_num_threads() != 1
        or any(os.getenv(k + "_NUM_THREADS") != "1" for k in ("OMP", "MKL", "OPENBLAS"))
    ):
        raise ValueError("wrong HIP device or thread settings")
    try:
        import triton

        triton_version = triton.__version__
    except ImportError:
        triton_version = None
    binary = Path(_native.__file__)
    libraries = {
        Path(line.split(maxsplit=5)[-1])
        for line in Path("/proc/self/maps").read_text().splitlines()
        if "/libz3.so" in line
    }
    if len(libraries) != 1:
        raise ValueError("ambiguous installed solver library")
    props = torch.cuda.get_device_properties(0)
    return dict(
        commit=_native.build_revision(),
        binary=file_digest(binary),
        runtime=dict(
            image=os.environ["OEIS_IMAGE_DIGEST"].removeprefix("sha256:"),
            package=package_id(binary.parent),
        ),
        dependencies=dict(
            libraries=json_digest(
                [
                    sys.version,
                    str(torch.__version__),
                    torch.version.hip,
                    triton_version,
                    torch.__config__.show(),
                    file_digest(Path(torch._C.__file__)),
                ]
            ),
            guest=sha256(_native.guest_bytes()).hexdigest(),
            policy=json_digest([_native.vocabulary(), discovery_settings(), POLICY]),
            z3=file_digest(libraries.pop()),
        ),
        device=json_digest([torch.cuda.get_device_name(0), props.gcnArchName]),
        solver=dict(
            name="z3",
            version=version("z3-solver"),
            seconds=signature(Run).parameters["solver_fit_seconds"].default,
            work=_native.solver_work_limit(),
        ),
        writer=signature(Run).parameters["writer_backend"].default,
    )


def _hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def check_record(record, plan, name):
    solver = dict(name="z3", version="5.4.1.0", seconds=plan["limit"], work=1_000_000)
    if (
        record["commit"] != plan["builds"][name]
        or record["reader"] != plan["reader"]
        or record["flags"] != expected_flags(plan, name)
        or record["solver"] != solver
        or plan["solver"] != solver["name"]
        or record["writer"] != "reference"
        or set(record["runtime"]) != {"image", "package"}
        or set(record["dependencies"]) != {"libraries", "guest", "policy", "z3"}
        or not all(
            map(
                _hash,
                [record["device"], *record["runtime"].values(), *record["dependencies"].values()],
            )
        )
    ):
        raise ValueError("unexpected installed build settings")


def verify_installed(record, plan, name):
    """Verify the image again in the actual process before any measurement."""
    from .trial_records import validate_builds

    check_record(record, plan, name)
    current = dict(installed(), **{k: record[k] for k in ("flags", "reader", "controller")})
    if current != record:
        raise ValueError("installed learner differs from image probe")
    validate_builds(record, current, set())


def check_records(plan, builds):
    from .trial_records import digest, validate_builds

    records = builds["records"]
    if (
        set(records) != set(plan["builds"])
        or builds["probe"] != digest(records)
        or len({builds[name] for name in records}) != len(records)
    ):
        raise ValueError("incomplete or inconsistent image probes")
    for name, record in records.items():
        allowed = {"commit", "binary", "runtime"}
        if "native_workers" in plan["factors"][name]:
            allowed.add("flags")
        validate_builds(records["R"], record, allowed)
        check_record(record, plan, name)
        if record["runtime"]["image"] != builds[name]:
            raise ValueError("wrong immutable image")


def check_archive_builds(plan, builds, rows, verified):
    from .trial_records import digest

    if plan["mode"] == "cpu":
        if builds:
            raise ValueError("unexpected workstation evidence")
        return
    if "controller" in builds and builds["controller"] != plan["reader"]:
        raise ValueError("unexpected controller digest")
    if "host" in builds and not _hash(builds["host"]):
        raise ValueError("invalid host digest")
    if not verified and not rows and set(builds) <= {"controller", "host"}:
        return
    if set(builds) != set(plan["builds"]) | {"controller", "host", "probe", "records"}:
        raise ValueError("incomplete build identities")
    check_records(plan, builds)
    for row in rows:
        if row["status"] == "ok":
            name = {"allocation": "R", "allocationKB": "KB"}.get(row["build"], row["build"])
            if row["identity"]["build"] != digest(builds["records"][name]):
                raise ValueError("measurement differs from image probe")
