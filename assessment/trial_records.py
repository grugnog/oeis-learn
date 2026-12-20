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
            if not re.fullmatch("[a-f0-9]{64}" if name == "binary" else "[a-f0-9]{40}", build[name]):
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


def measured_status(row):
    """Classify guards known before a partner runs, independently of pair parity."""
    status = row.get("status")
    m = row.get("metrics")
    if (
        status == "ok"
        and row.get("role") in ("r", "c")
        and m
        and (
            m["errors"]
            or m["pending"]
            or m["replacements"]
            or not m["off_match"]
            or not m["hooks"]
            or any(u["errors"] for u in m["audits"].values())
        )
    ):
        return "guard"
    return status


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
