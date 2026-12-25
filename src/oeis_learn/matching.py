"""Prepare the revision-scoped visible index while holding the run's writer lock."""

import filecmp
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from dataclasses import dataclass, field
import sqlite3
import sys
from contextlib import closing, contextmanager

from . import _native
from .state import fsync_directory


def index_metadata(path, revision, *, immutable=False):
    if not path.is_file():
        return None
    uri = path.resolve().as_uri() + "?mode=ro"
    if immutable:
        for suffix in ("-wal", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.is_file() and sidecar.stat().st_size:
                raise ValueError("the read-only visible index has pending SQLite changes")
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM metadata WHERE format=? AND revision=?",
                         (_native.VISIBLE_INDEX_FORMAT, revision)).fetchone()
        return dict(row, bytes=path.stat().st_size) if row else None


def prepare_index(catalog, root, revision, stopped):
    path = root / "visible-index.sqlite"
    try:
        metadata = index_metadata(path, revision)
    except sqlite3.DatabaseError:
        metadata = None
    if metadata is None:
        print(f"Building visible index for catalog {revision}", file=sys.stderr, flush=True)
        staging = path.with_suffix(".sqlite.pending")
        for suffix in ("", "-journal"):
            staging.with_name(staging.name + suffix).unlink(missing_ok=True)
        builder = _native.VisibleIndexBuilder(catalog, str(staging))
        try:
            while True:
                if stopped():
                    raise InterruptedError("visible index build interrupted")
                if builder.step():
                    break
        finally:
            del builder
        metadata = index_metadata(staging, revision)
        if metadata is None:
            raise ValueError("catalog revision changed during visible index construction")
        # The last SQLite transaction is durable before the directory entry switches.
        os.replace(staging, path)
        fsync_directory(root)
    return str(path), metadata


SPLIT = "visible-first-half-up-to-20/v1"
PARSER = "catalog-signed-decimal/v1"


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _stamp(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _inputs(root):
    # A digest of the main database cannot attest to outstanding WAL pages.
    paths = [root / "snapshot.json", root / "inventory.sqlite"]
    for suffix in ("-journal", "-wal"):
        sidecar = root / ("inventory.sqlite" + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("uncommitted catalog inventory")
    if (root / "result.json").exists():
        paths.append(root / "result.json")
    return {p.name: _stamp(p) for p in paths}


def _publish(staging, target):
    # Immutable segments. Compare contents on collision including when a
    # previous build has been damaged. Never replace an existing reader's data.
    try:
        os.link(staging, target)
    except FileExistsError:
        if target.is_symlink() or not filecmp.cmp(staging, target, shallow=False):
            raise ValueError("conflicting projection at content address")


def project_catalog(catalog, root, *, stopped=lambda: False):
    """Build under the publisher lock. Only pass the visible file to search."""
    catalog, root = Path(catalog), Path(root)
    root.mkdir(parents=True, exist_ok=True)
    before = _inputs(catalog)
    reader = _native.CatalogReader(str(catalog))
    inventory = _digest(catalog / "inventory.sqlite")
    objects = None
    if "result.json" in before:
        receipt = json.loads((catalog / "result.json").read_bytes())
        if (receipt["snapshot"]["commit"] != reader.revision or receipt["status"] != "COMPLETE"
                or receipt["objects_verified"] is not True
                or receipt["inventory"]["sha256"] != "sha256:" + inventory):
            raise ValueError("catalog inventory receipt mismatch")
        objects = _digest(catalog / "result.json")
    cursor = ""
    missing = {}
    seen = 0
    with tempfile.TemporaryDirectory(dir=root) as directory:
        stage = Path(directory)
        projection = stage / "visible"
        with projection.open("xb") as f:
            while True:
                if stopped():
                    raise InterruptedError("visible build interrupted")
                cursor, data, unavailable, count = reader.project_page(cursor)
                if not count:
                    break
                f.write(bytes(data))
                seen += count
                missing.update(unavailable)
            f.flush()
            os.fsync(f.fileno())
        if before != _inputs(catalog):
            raise ValueError("changed catalog during projection")
        name = _digest(projection)
        _publish(projection, root / name)
        manifest = dict(revision=reader.revision, parser=PARSER, split=SPLIT,
                        inventory=inventory, objects=objects, visible=name,
                        coverage=dict(available=seen - len(missing), unavailable=missing))
        manifest["snapshot"] = _manifest_digest(manifest)
        with (stage / "manifest").open("xb") as f:
            f.write(json.dumps(manifest, sort_keys=True).encode())
            f.flush()
            os.fsync(f.fileno())
        fsync_directory(root)
        os.replace(stage / "manifest", root / "projection.json")
        fsync_directory(root)
    return manifest


def _manifest_digest(manifest):
    fields = {k: v for k, v in manifest.items() if k != "snapshot"}
    payload = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(b"visible-projection/v1\x00" + payload).hexdigest()


def read_projection(root, *, expected=None):
    root = Path(root)
    manifest = json.loads((root / "projection.json").read_bytes())
    if (manifest.get("snapshot") != _manifest_digest(manifest)
            or expected is not None and expected != manifest["snapshot"]):
        raise ValueError("catalog snapshot mismatch")
    name = manifest["visible"]
    if (manifest["parser"] != PARSER or manifest["split"] != SPLIT
            or not re.fullmatch("[a-f0-9]{64}", name) or (root / name).is_symlink()
            or _digest(root / name) != name):
        raise ValueError("incompatible projection policy or digest")
    return manifest


def build_ranges(root, manifest):
    """Produce an immutable index. The caller pins the returned receipt."""
    root = Path(root)
    source = read_projection(root, expected=manifest["snapshot"])
    with tempfile.TemporaryDirectory(dir=root) as directory:
        staged = Path(directory) / "ranges"
        _native.build_ranges(str(root / source["visible"]), str(staged))
        digest = _digest(staged)
        _publish(staged, root / digest)
        fsync_directory(root)
    return dict(projection=source["visible"], digest=digest)


def cached_ranges(root, manifest):
    """The small pointer is disposable. Reconstruct it from the sealed projection."""
    path = root / "ranges.json"
    try:
        receipt = json.loads(path.read_bytes())
        digest = receipt["digest"]
        if (receipt["projection"] == manifest["visible"] and re.fullmatch("[a-f0-9]{64}", digest)
                and (root / digest).is_file()):
            return receipt
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    receipt = build_ranges(root, manifest)
    temp = root / "pending"
    with temp.open("wb") as handle:
        handle.write(json.dumps(receipt, sort_keys=True).encode())
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)
    fsync_directory(root)
    return receipt


@contextmanager
def open_ranges(root, receipt):
    """Seal once in the supervisor. Workers map the same pages read-only."""
    digest = receipt["digest"]
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("invalid range digest")
    fd = os.memfd_create("visible", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        with (Path(root) / digest).open("rb") as source:
            while os.sendfile(fd, source.fileno(), None, 2**30):
                pass
        path = f"/proc/{os.getpid()}/fd/{fd}"
        _native.seal_ranges(path)
        if _native.CatalogIndex(path, digest).projection != receipt["projection"]:
            raise ValueError("wrong visible projection")
        yield path
    finally:
        os.close(fd)


@dataclass
class FittedGroup:
    identity: bytes
    binding: dict
    work: _native.Evaluation
    proposals: tuple[dict, ...]
    index: _native.CatalogIndex
    snapshot: str
    policy: str
    recipients: tuple[str, ...] | None = field(init=False, default=None)

    def advance(self, calls):
        delta = json.loads(self.work.advance(calls))
        # Confirmed survivors can progress while an unrelated layout or
        # origin remains unresolved. Only the complete set may be cached.
        self.recipients = tuple(delta["survivors"])
        return delta


def visible_parents(index, proposals, delta):
    """Yield each settled proposal once and each additional exact recipient once."""
    from . import attribution, retained

    binding = proposals[0]["rewrite"]["selected"]
    for proposal in proposals:
        entry = proposal["prompt"]["entry"]
        score = delta["origins"].get(entry)
        if score is not None:
            yield entry, retained.with_lineage(binding, proposal), score, proposal["origin"], proposal, None
    cross = retained.with_lineage(binding, proposals[0])
    tags = dict(proposals[0]["origin"], route=attribution.CROSS)
    encode = retained.perfect_encoder()
    for entry in delta["survivors"]:
        if entry not in delta["origins"]:
            score = retained.perfect_score(len(index.prompt(entry)))
            yield entry, cross, score, tags, proposals[0], encode


class FittedBatch:
    """Register one ordered batch of fits before any verifier-only read.

    The caller supplies a pinned projection. An original binding can normalize
    to the same selected binding as another original. Preserve both histories.
    """

    def __init__(self, index, snapshot, *, rules=None, policy="ordinary/v1"):
        if (index.projection != snapshot["visible"] or snapshot["split"] != SPLIT
                or snapshot["snapshot"] != _manifest_digest(snapshot)):
            raise ValueError("incompatible visible snapshot")
        self.index = index
        self.snapshot = snapshot["snapshot"]
        self.revision = snapshot["revision"]
        self.rules = tuple(_native.DISCOVERY_REWRITE_RULES if rules is None else rules)
        self.policy = policy
        self.failed = []
        self._guest = _native.guest_bytes()
        self._requests = {}
        self._selections = {}
        self._groups = {}
        self._sealed = False

    def register(self, *, run, cursor, entry, origin, model_version, solver, policy,
                 rng_ref, structure, assignment, executable=None, fit_inputs=None):
        from . import attribution, retained, rewrite
        from .tested import encode

        if self._sealed:
            raise ValueError("sealed batch")
        terms = self.index.prompt(entry)
        if not terms:
            raise ValueError("unavailable origin")
        prompt = dict(entry=entry, revision=self.revision, terms=terms)
        if solver not in ("reattest", "review"):
            retained.validate_refit(origin, structure)
        proposal = attribution.proposal(run, cursor, prompt, origin, model_version,
                                        policy, rng_ref, solver, structure, assignment, fit_inputs=fit_inputs)
        identity = proposal["id"]
        request = encode([proposal, executable])
        if identity in self._requests:
            if self._requests[identity] != request:
                raise ValueError("conflicting proposal delivery")
            return identity
        if assignment is None:
            self.failed.append(proposal)
        else:
            original = json.loads(encode(executable)) if executable is not None else json.loads(
                _native.frozen_package(structure, assignment))
            original_id = bytes(_native.binding_identity(
                structure, assignment, json.dumps(original), self._guest))
            if original_id not in self._selections:
                binding, trace, _, _ = rewrite.select_bound(
                    prompt, structure, list(assignment), original, self._guest, rules=self.rules)
                trace.update(selected=binding, preconditions=dict(
                    assignment=list(assignment), rules=original["rules"],
                    original=_native.identity_digest(original_id)))
                key = bytes(_native.binding_identity(binding["structure"], binding["assignment"],
                                                      json.dumps(binding["executable"]), self._guest))
                self._selections[original_id] = key, trace
            key, trace = self._selections[original_id]
            proposal["rewrite"] = trace
            self._groups.setdefault(key, []).append(proposal)
        self._requests[identity] = request
        return identity

    def start(self, *, prepare=True):
        from .tested import encode

        if self._sealed:
            raise ValueError("sealed batch")
        self._sealed = True
        for key, proposals in self._groups.items():
            binding = proposals[0]["rewrite"]["selected"]
            policy = encode([self.snapshot, self.policy, self.rules, SPLIT]).decode()
            evaluation = bytes(_native.evaluation_identity(key, self.snapshot, policy))
            origins = sorted({p["prompt"]["entry"] for p in proposals})
            # Queue admission freezes identity only. Cranelift runs in the reader.
            work = None
            if prepare:
                work = self.index.start(binding["structure"], binding["assignment"],
                                        json.dumps(binding["executable"]), origins, policy=policy)
            yield FittedGroup(evaluation, binding, work, tuple(proposals), self.index,
                              self.snapshot, policy)


def validate_ready_fits(db, index, snapshot, fits, run, ordinal, seen, version, policy, *, retry_seed=None):
    """Validate completed fits under exactly the admission rules, before activation."""
    import random
    from . import validate_solver_fit_seconds

    if type(fits) is not list:
        raise ValueError("invalid completed fit queue")
    if not fits:
        return
    # A completed fit is the original program. Current rewrite selection
    # still belongs to admission, after restoring any rule revocations.
    batch = FittedBatch(index, snapshot, rules=())
    for fit in fits:
        cursor, assignment = fit["cursor"], fit["assignment"]
        if (fit["run"] != run or type(cursor) is not int or not 0 < cursor <= ordinal
                or cursor in seen or fit["model_version"] > version
                or assignment is not None and (not isinstance(assignment, list)
                                                or any(type(x) is not str for x in assignment))):
            raise ValueError("invalid completed fit identity")
        seen.add(cursor)
        tokens = _native.tokens(fit["structure"])
        edits = fit["origin"].get("edits")
        if edits and edits[-1]["structure"] != fit["structure"]:
            raise ValueError("completed fit has a different final child")
        if fit["policy"] == "converted-fit/v1":
            if (fit["solver"] not in ("visible", "admit", "cross_admit") or assignment is None
                    or fit["rng_ref"] != f"{run}/{cursor}" or "fit_inputs" in fit
                    or fit["solver"] != "visible" and not fit.get("executable")):
                raise ValueError("invalid converted fit")
            if fit.get("executable"):
                rules = json.loads(_native.frozen_package(fit["structure"], assignment))["rules"]
                if rules != fit["executable"]["rules"]:
                    raise ValueError("incompatible converted execution limits")
        else:
            inputs = fit["fit_inputs"]
            validate_solver_fit_seconds(inputs["solver_fit_seconds"])
            retry = inputs["retry"]
            position = inputs["retry_position"]
            if (fit["policy"] != policy or fit["solver"] not in ("fast", "solver")
                    or "executable" in fit or type(inputs["fast_only"]) is not bool
                    or inputs["solver_work_limit"] != _native.solver_work_limit()
                    or _native.tokens(inputs["structure"]) != tokens
                    or position is not None and (type(position) is not int or
                        not 0 <= position < len(index.prompt(fit["entry"])) or
                        fit["origin"]["operation"] != "stateful_mutation")
                    or retry and not retry.get("legacy") and (
                        retry["stage"] not in ("fast", "solver") or
                        retry["outcome"] not in ("inconsistent", "invalid_operation", "resource_exhausted") or
                        retry["solver_work_limit"] != inputs["solver_work_limit"])):
                raise ValueError("incompatible completed fit inputs")
            if retry and not retry.get("legacy"):
                validate_solver_fit_seconds(retry["solver_fit_seconds"])
                initial = list(range(len(index.prompt(fit["entry"]))))
                seed = retry["seed"]
                if position is None:
                    if seed not in (f"{run}/{cursor}/retry", f"subset/v1/{retry_seed}/{cursor}"):
                        raise ValueError("incompatible completed fit retry stream")
                    rng = random.Random(seed)
                    expected = sorted(rng.sample(initial, rng.randrange(1, len(initial))))
                else:
                    if seed is not None:
                        raise ValueError("position retry cannot have a seed")
                    expected = [position]
                if inputs["initial_subset"] != initial or inputs["subset"] != expected:
                    raise ValueError("incompatible completed fit retry subset")
        identity = batch.register(**fit)
        if db.execute("SELECT 1 FROM proposals_seen WHERE id=?", (identity,)).fetchone():
            raise ValueError("completed fit already admitted")


def reopen_group(index, snapshot, payload):
    """Reopen a frozen selection. Never invoke the simplifier during recovery."""
    from . import rewrite

    proposals, policy = payload["proposals"], payload["policy"]
    binding = proposals[0]["rewrite"]["selected"]
    if index.projection != snapshot["visible"] or json.loads(policy)[0] != snapshot["snapshot"]:
        raise ValueError("stale visible inputs")
    entries = sorted({p["prompt"]["entry"] for p in proposals})
    work = index.start(binding["structure"], binding["assignment"], json.dumps(binding["executable"]),
                       entries, policy=policy, probe=any(map(rewrite.changed, proposals)))
    identity = bytes(_native.evaluation_identity(bytes(work.identity), snapshot["snapshot"], policy))
    if _native.identity_digest(identity) != payload["identity"]:
        raise ValueError("changed execution identity")
    return FittedGroup(identity, binding, work, tuple(proposals), index, snapshot["snapshot"], policy)
