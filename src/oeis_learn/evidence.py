"""Evidence identities, independent model checks and predecessor recovery."""

import hashlib
import json
import math
import pickle
import re
import tempfile
import zlib
from contextlib import closing
from pathlib import Path

import torch

from . import _native
from .archive_reader import open_reader, publication
from .learning import Learner, targets
from .state import check_model_receipt


def binding_identity(structure, assignment, executable, guest):
    """Return canonical binding bytes only after checking the supplied artifact."""
    if isinstance(executable, dict):
        executable = json.dumps(executable)
    return _native.binding_identity(structure, assignment, executable, guest)


def evaluation_identity(selected, snapshot, policy):
    """Share a selection across origins within one visible snapshot and policy."""
    return _native.evaluation_identity(selected, snapshot, policy)


def identity_digest(content, *, stored=None):
    """Address immutable bytes. Supply the stored bytes on every digest hit."""
    return _native.identity_digest(content, stored)


@torch.no_grad()
def score_model(state, generation, checkpoint):
    """Run the fixed A001477 probe used in the retained model receipts."""
    try:
        return _score_model(state, generation, checkpoint)
    except (AttributeError, KeyError, TypeError, EOFError, pickle.UnpicklingError) as exc:
        raise ValueError("invalid compact model or publication receipt") from exc


def _score_model(state, generation, checkpoint):
    if checkpoint is None:
        with closing(open_reader(state)) as db:
            db.execute("BEGIN")
            expected, summary, _ = publication(db, generation)
        path = state / f"model-{generation:08d}.pt"
        weight_digest = summary["compact_weights_sha256"]
    else:
        if not re.fullmatch("[0-9a-f]{64}", checkpoint):
            raise ValueError("expected a full checkpoint digest")
        path = state / "models" / (checkpoint + ".pt")
        rows = json.loads((state / "models.json").read_bytes())
        matches = [r for r in rows if r["checkpoint_digest"] == checkpoint]
        if len(matches) != 1 or matches[0]["file"] != path.name:
            raise ValueError("expected one preserved model receipt for this checkpoint")
        expected = matches[0].copy()
        for field in ("score", "file", "sha256"):
            expected.pop(field)
        weight_digest = expected.pop("compact_weights_sha256")
    if path.is_symlink():
        raise ValueError("refusing a redirected model")
    torch.set_num_threads(1)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if checkpoint and digest != matches[0]["sha256"]:
            raise ValueError("preserved model file digest mismatch")
        stream.seek(0)
        model = torch.load(stream, weights_only=True, map_location="cpu")
    check_model_receipt(model, expected, weight_digest)
    learner = Learner(torch.device("cpu"))
    learner.load_compact(model)
    prompt = dict(entry="A001477", revision=expected["catalog_revision"],
                  terms=[[str(i), str(i)] for i in range(20)])
    memory, padding = learner.encode([prompt])
    inputs, labels = targets([json.loads(_native.tokens("(program (return $index))"))], "cpu")
    logits = learner.writer(inputs, memory, padding)
    loss = torch.nn.functional.cross_entropy(logits.flatten(0, 1), labels.flatten()).item()
    if not math.isfinite(loss):
        raise ValueError("non-finite model score")
    score = dict(entry=prompt["entry"], tokens=labels.numel(), loss=loss,
                 correct=logits.argmax(-1).eq(labels).sum().item())
    return dict(expected, compact_weights_sha256=weight_digest, file=path.name, sha256=digest, score=score)


def restore_evidence(state, destination, digest):
    """Restore only the predecessor archive and lineage, without opening either."""
    directory = state / "cold"
    data = (directory / "manifest.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("cold evidence manifest digest mismatch")
    manifest = json.loads(data)
    if destination.exists() or destination.is_symlink():
        raise ValueError("evidence destination must be new")
    files = {"source/archive.sqlite": "archive.sqlite",
             "source.history/lineage.sqlite": "history/lineage.sqlite"}
    size = 0
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        (root / "history").mkdir()
        for source, name in files.items():
            blocks = manifest.get(source)
            if not isinstance(blocks, list) or not blocks:
                raise ValueError(f"missing evidence for {source}")
            with (root / name).open("xb") as output:
                for key in blocks:
                    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
                        raise ValueError("invalid evidence block digest")
                    try:
                        block = zlib.decompress((directory / (key + ".z")).read_bytes())
                    except zlib.error as exc:
                        raise ValueError(f"corrupt cold evidence {key}") from exc
                    if hashlib.sha256(block).hexdigest() != key:
                        raise ValueError(f"cold evidence digest mismatch for {key}")
                    size += output.write(block)
        root.rename(destination)
    return dict(destination=str(destination), restored_bytes=size, manifest_sha256=digest)
