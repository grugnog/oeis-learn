"""Stable comparison identities and durable attempts shared with Spec 006."""

import json
import math
import re
from collections import deque
from hashlib import sha256

from scripts import profile_capture

from .sampler_files import write_json

BUILD = {
    "commit",
    "binary",
    "dependencies",
    "flags",
    "solver",
    "writer",
    "device",
    "runtime",
    "controller",
    "reader",
}
CONTROL = "f44cd6b86818a9b5d16122113c5531be424a2a7a"


def _encode(value):
    t = type(value)
    if t in (bool, str, type(None)):
        return value
    if t is int:
        return ["i", hex(value)]
    if t is float:
        if not math.isfinite(value):
            raise ValueError("nonfinite observation")
        return ["f", value.hex()]
    if t is bytes:
        return ["b", value.hex()]
    if t in (tuple, list, deque):
        return [t.__name__, [_encode(v) for v in value]]
    if isinstance(value, dict):
        rows = [(_encode(k), _encode(v)) for k, v in value.items()]
        return ["map", sorted(rows, key=lambda row: json.dumps(row[0]))]
    if t.__module__.startswith("torch"):
        import torch

        a = value.detach().cpu().contiguous()
        return [
            "tensor",
            str(value.device),
            str(a.dtype),
            list(a.shape),
            bytes(a.reshape(-1).view(torch.uint8).tolist()).hex(),
        ]
    raise TypeError(f"unsupported replay value {t}")


def canonical(value):
    return json.dumps([1, _encode(value)], allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def validate_builds(reference, candidate, allowed):
    for build in (reference, candidate):
        if set(build) != BUILD or any(v is None or v == "" for v in build.values()):
            raise ValueError("missing build identity")
        for name in ("commit", "controller", "reader", "binary"):
            size = 64 if name in ("binary", "reader") else 40
            if not re.fullmatch(f"[a-f0-9]{{{size}}}", build[name]):
                raise ValueError("invalid build pin")
    if not set(allowed) <= BUILD - {"controller", "reader"} or any(
        digest(reference[k]) != digest(candidate[k]) for k in BUILD - set(allowed)
    ):
        raise ValueError("undeclared factor")


def freeze(path, inputs):
    manifest = profile_capture.manifest(inputs)
    if path.exists():
        existing = json.loads(path.read_bytes())
        if "plan" in inputs and existing == {"pending": inputs["plan"]["mode"]}:
            write_json(path, manifest)
            return manifest
        if existing["id"] != manifest["id"] or digest(existing["inputs"]) != digest(inputs):
            raise ValueError("incompatible trial, use a fresh output directory")
        return existing
    write_json(path, manifest)
    return manifest


def guard_reasons(row):
    """Guards a single arm can fail before its partner has run."""
    m = row.get("metrics")
    if row.get("status") != "ok" or row.get("role") not in ("r", "c") or not m:
        return []
    failures = [
        f"{mode} {key} {p[key]}"
        for mode, p in (("summary", m), *m["passes"].items())
        for key in ("errors", "pending", "replacements")
        if p[key]
    ]
    failures.extend(f"{k} errors {u['errors']}" for k, u in m["audits"].items() if u["errors"])
    if not m["off_match"]:
        failures.append("timing modes disagree on results")
    if not m["hooks"]:
        failures.append("missing worker diagnostics")
    return failures


def measured_status(row):
    return "guard" if guard_reasons(row) else row.get("status")


class Attempt(profile_capture.Attempt):
    def __init__(self, root, kind, key):
        from datetime import datetime, timezone

        super().__init__(root, kind, key)
        self.record["utc"] = datetime.now(timezone.utc).isoformat()

    def finish(self, status, result, reason=None):
        verdict = measured_status(result) if status == "completed" else status
        write_json(
            self.path / "verdict.json",
            dict(status=verdict, result=digest(result), key=self.record["key"], number=self.number),
        )
        return super().finish(status, result, reason)


def reusable(root, kind, key):
    receipt = profile_capture.reusable(root, kind, key)
    if receipt:
        stages = receipt["stages"]
        expected = [k for k in profile_capture.STAGES if k in stages]
        if (
            "prepare" not in stages
            or "seal" not in stages
            or set(stages) != set(expected)
            or [stages[k] for k in expected] != sorted(stages.values())
            or receipt["end_ns"] < stages["seal"]
            or not receipt["result"]
        ):
            return None
    return receipt


def outcome(path):
    """Read the durable classification even when an artifact no longer verifies."""
    try:
        verdict = json.loads((path / "verdict.json").read_bytes())
        receipt = json.loads((path / "receipt.json").read_bytes())
        result = receipt["result"]
        status = measured_status(result) if receipt["status"] == "completed" else receipt["status"]
        if (
            verdict
            != dict(status=status, result=digest(result), key=receipt["key"], number=int(path.name))
            or receipt["number"] != int(path.name)
            or receipt["kind"] != path.parent.name
        ):
            return "ambiguous"
        return status
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "ambiguous"
