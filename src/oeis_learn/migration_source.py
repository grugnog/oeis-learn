"""Stopped input assets and the format-6 reader used by both migration paths.

The coordinator owns the stopped lock and the lifetime of all open files.
The source records their identities so they can be checked again before publication.
"""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
from pathlib import Path

import torch

from . import _native, archive_reader, format6, matching, publication, state


@dataclass
class Source:
    root: Path
    db: sqlite3.Connection | _native.Store
    receipt: dict
    bundle: dict
    summary: dict
    assets: dict
    history: sqlite3.Connection | _native.Store | None = None
    publisher: publication.Publisher | None = None
    visible: object | None = None
    previous: object | None = None
    previous_root: Path | None = None
    evidence: object | None = None
    reporting: dict | None = None
    converted: dict | None = None
    loop_probes: dict | None = None
    stamps: dict | None = None
    configuration: dict | None = None
    lock: object | None = None
    restored_head: dict | None = None
    template_proof: tuple | None = None
    template_census: tuple | None = None

    @property
    def staged_source(self):
        return not self.publisher or self.evidence is not None or bool(self.receipt.get("initial_current"))


def _asset(source, relative, progress=None, *, verified=None):
    path = source.root / relative
    if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
            or not path.is_relative_to(source.root)):
        raise ValueError(f"redirected source asset {relative}")
    stamp = matching._stamp(path)
    if verified is not None:
        if stamp != verified[0]:
            raise ValueError("changed stopped source checkpoint after load")
        source.assets[str(relative)] = verified[1]
    elif progress and progress.enabled:
        total = path.stat().st_size
        progress.begin("authenticate_archive", total_bytes=total)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
                progress.update(stream.tell(), total, unit="bytes")
            progress.update(stream.tell(), total, unit="bytes", final=True)
        source.assets[str(relative)] = digest.hexdigest()
        progress.begin("validate_membership")
    else:
        source.assets[str(relative)] = state.RecoveryPoints.digest(path)
    if stamp != matching._stamp(path):
        raise ValueError("stopped source changed while hashing")
    if source.stamps is None:
        source.stamps = {}
    # A reused file identity must still refer to its original content pin.
    source.stamps[str(relative)] = (stamp, source.assets[str(relative)])
    return path


def _format6(root, stack, progress=None, *, approved=None):
    initial = matching._stamp(root/"archive.sqlite")
    db = stack.enter_context(closing(archive_reader.immutable_image(root / "archive.sqlite")))
    receipt, summary, filename = format6.publication(db)
    generation = receipt["generation"]
    count, maximum = db.execute("SELECT count(*),max(id) FROM generations").fetchone()
    if count != maximum or count != generation or filename != f"generation-{generation:08d}.pt":
        raise ValueError("incomplete format-6 save, restore it with its producing revision first")
    if progress and progress.guard:
        progress.guard.protect(python_temp=(root / filename).stat().st_size)
        progress.guard.check("source_load", {"python_temp": (root / filename).stat().st_size})
    verified = matching._stamp(root / filename), receipt["checkpoint_digest"]
    bundle = format6.load_checkpoint(root / filename, receipt["checkpoint_digest"])
    source = Source(root, db, dict(receipt, archive_format=6, epoch=0), bundle, summary, {})
    _asset(source, "archive.sqlite", progress)
    _asset(source, "writer.lock")
    _asset(source, filename, verified=verified)
    if source.stamps["archive.sqlite"][0] != initial:
        raise ValueError("changed stopped source archive during initial read")
    membership, = db.execute("SELECT membership FROM generations WHERE id=?", (generation,)).fetchone()
    if (bundle.get("format") != format6.FORMAT or bundle.get("archive_format") != 6
            or bundle.get("generation") != generation or bundle.get("revision") != receipt["catalog_revision"]
            or bundle.get("withdrawal") or bundle.get("rebuild_inventory") or summary.get("rebuild_inventory")
            or summary["qualification_policy"] != format6.POLICY
            or sum(bundle["best_visible"].values()) != summary["visible_terms_matched"]
            or any(bundle.get(key) != summary.get(key) for key in ("clean_source", "rebuild_source"))):
        raise ValueError("incompatible format-6 checkpoint or summary")
    # Apply never takes logical assertions from an arbitrary checkpoint.
    # The operator-approved digest binds the old bytes, the build, and the
    # results of the full native checks. A different byte voids this proof.
    if approved is not None:
        if (approved["source"]["archive_format"] != 6
                or approved["rollback"]["state"] != str(root)
                or approved["source"]["generation"] != generation
                or any(approved["rollback"]["assets"].get(k) != v for k, v in source.assets.items())):
            raise ValueError("stale approved source or checkpoint digest")
        if progress:
            progress.begin("authenticated_approved_cut")
    else:
        format6.validate_members(db, generation)
        manifest = db.execute("SELECT digest FROM qualification_manifests WHERE generation=?", (generation,)).fetchone()
        if membership != bundle["membership_digest"] or manifest != (bundle["qualification_membership"],):
            raise ValueError("incompatible saved discovery or qualification membership")
        if not summary.get("training_seal"):
            raise ValueError("missing format-6 training seal")
        if progress:
            progress.begin("validate_training")
        # Hand over the immutable archive while retaining the stopped writer lock.
        db.close()
        archive_reader.standalone(root/"archive.sqlite")
        rows, order = _native.legacy_seals(root/"archive.sqlite", generation, manifests=True)
        if order != bundle.get("admission_order"):
            raise ValueError("changed qualification admission order")
        seal = hashlib.sha256(f'{format6.TRAINING_VERSION}/{receipt["checkpoint_digest"]}/{rows}'.encode())
        if seal.hexdigest() != summary["training_seal"]:
            raise ValueError("changed training seal")
        source.db = db = stack.enter_context(closing(archive_reader.immutable_image(root/"archive.sqlite")))
        fields = format6.validate_counters(db, summary, bundle.get("training_snapshot"))
        if fields is not None:
            source.receipt["verified_fields"] = fields
    if approved is not None and "verified_fields" in approved["source"]:
        source.receipt["verified_fields"] = approved["source"]["verified_fields"]
    _scoring_assets(source, progress)
    lineage = Path("history/lineage.sqlite")
    source.stamps[str(lineage)] = None
    if (root / lineage).exists():
        source.history = stack.enter_context(closing(archive_reader.immutable_image(_asset(source, lineage))))
    if progress:
        progress.begin("validate_loop_winners")
    source.loop_probes = format6.loop_inventory(db, bundle)
    return source


def _scoring_assets(source, progress):
    """Keep a compact model per generation, or its authenticated bundle when export failed."""
    db, root, head = source.db, source.root, source.receipt["generation"]
    scoring = {}
    previous = -1
    for n in range(1, head+1):
        # A bounded rehearsal cut has only one learner. Empty earlier slots
        # represent movement of the admission clock, not published checkpoints.
        if (source.summary.get("source_revision") == "diagnostic"
                and db.execute("SELECT bundle,digest,summary,counts FROM generations WHERE id=?", (n,)).fetchone()
                == (None, None, None, None)):
            scoring[str(n)] = None
            continue
        receipt, status, filename = format6.publication(db, n)
        if (filename != f"generation-{n:08d}.pt" or receipt["run_id"] != source.receipt["run_id"]
                or receipt["model_version"] < previous or status["qualification_policy"] != format6.POLICY):
            raise ValueError(f"inconsistent format-6 publication {n}")
        previous = receipt["model_version"]
        model = f"model-{n:08d}.pt"
        source.stamps.setdefault(model, None)
        if (root/model).exists() or (root/model).is_symlink():
            archived = torch.load(_asset(source, model), weights_only=True, map_location="cpu")
            state.check_model_receipt(archived, receipt, status.get("compact_weights_sha256"))
            scoring[str(n)] = model
        elif n == head:
            scoring[str(n)] = filename
        elif (root/filename).exists() or (root/filename).is_symlink():
            _asset(source, filename)
            if source.assets[filename] != receipt["checkpoint_digest"]:
                raise ValueError(f"older scoring bundle digest mismatch at generation {n}")
            scoring[str(n)] = filename
        else:
            scoring[str(n)] = None
            source.stamps.setdefault(filename, None)
        if progress:
            progress.update(n, head, unit="generations")
    source.receipt["scoring"] = scoring


def _legacy_records(source, pages, batch_size, *, members=0):
    generation, revision = source.receipt["generation"], source.receipt["catalog_revision"]
    reader = format6.DirectReader(source.db, revision)
    # Identical fitted programs recur across recipients. Only a successful
    # reconstruction of these exact inputs can be reused within this pass.
    @lru_cache(maxsize=128)
    def validated(structure, assignment, wasm, literals):
        _native.validate_frozen(structure, assignment, wasm, literals)
        return json.loads(_native.tokens(structure))

    if pages is None:
        rows = source.db.execute(format6.DIRECT_EVENTS, (generation, revision, generation))
    while True:
        if pages is None:
            batch, objects = rows.fetchmany(batch_size), None
        else:
            batch, objects = pages.advance(batch_size, 16 << 20)
        if not batch:
            break
        reader.prefetch(batch, resolved=objects)
        for row in batch:
            identity, gen, entry, representative, _, rule, _, wasm_id = row[:8]
            structure, payload = reader.read(row)
            members += representative
            wasm, assignment = reader.raw[wasm_id], payload["assignment"]
            # The exported JSON array needs at least a digit and a
            # delimiter per byte, even if the whole module is zero.
            if len(wasm) > _native.EVIDENCE_BYTES // 2:
                raise ValueError("archived executable exceeds evidence budget")
            rules, guest, guest_id = reader.assets(rule)
            literals = payload["literals"]
            if (type(assignment) is not list or type(literals) is not list
                    or not all(type(x) is str for x in chain(assignment, literals))):
                raise ValueError("invalid archived assignment or literals")
            # Oversized programs still validate, without pinning their bytes
            # for the lifetime of the source cursor.
            if len(wasm) + len(structure) + sum(map(len, chain(assignment, literals))) <= 64 << 10:
                tokens = validated(structure, tuple(assignment), wasm, tuple(literals))
            else:
                _native.validate_frozen(structure, assignment, wasm, literals)
                tokens = json.loads(_native.tokens(structure))
            if tokens != payload["target"]:
                raise ValueError("incompatible archived target")
            binding = dict(structure=structure, assignment=assignment, executable=dict(
                wasm=list(wasm), rules=rules, literals=payload["literals"]))
            try:
                history = format6.expand(payload.get("rewrite"), source.history)
            except format6.HistoryUnavailable:
                history = None
            data = dict(binding=binding, history=history, prompt=payload["prompt"],
                        qualification=payload["qualification"], rule=rule,
                        attempt=payload.get("attempt"), origin=payload.get("origin"),
                        guest_sha256=guest_id)
            if "model_version" in payload:
                data["model_version"] = payload["model_version"]
            yield ((identity, gen, entry, representative), data, guest, False), row[4]
    if pages is not None and pages.finish()[1] != members:
        raise ValueError("inconsistent native representative count")
    if (members != source.summary["verified_structures"]
            or (members,) != source.db.execute("SELECT count(*) FROM discovery_members").fetchone()):
        raise ValueError("unreconciled archived representatives")
