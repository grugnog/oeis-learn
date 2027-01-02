"""Prepare the revision-scoped visible index while holding the run's writer lock."""

import filecmp
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from dataclasses import dataclass, field
from contextlib import contextmanager

from . import _native, compact
from .state import fsync_directory


SPLIT = _native.VISIBLE_SPLIT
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
def open_ranges(root, receipt, *, indexed=False):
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
        index = _native.CatalogIndex(path, digest)
        if index.projection != receipt["projection"]:
            raise ValueError("wrong visible projection")
        if indexed:
            yield index
        else:
            del index
            yield path
    finally:
        os.close(fd)


@dataclass
class FittedGroup:
    identity: bytes
    binding: dict
    work: _native.Evaluation | None
    proposals: tuple[dict, ...]
    index: _native.CatalogIndex
    snapshot: str
    policy: str
    recipients: tuple[str, ...] | None = field(init=False, default=None)

    def advance(self, calls, *, origins_only=False):
        delta = json.loads(self.work.advance(calls, origins_only))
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
        # The old producer scored the parent before queuing admission.
        # Keep its fit for verification and any additional recipients.
        if proposal.get("policy") == "converted-fit/v1" and proposal["solver"] in ("admit", "cross_admit"):
            continue
        score = delta["origins"].get(entry)
        if score is not None:
            yield entry, retained.with_lineage(binding, proposal), score, proposal["origin"], proposal, None
    cross = retained.with_lineage(binding, proposals[0])
    tags = dict(proposals[0]["origin"], route=attribution.CROSS)
    encode = retained.perfect_encoder()
    # A higher verification grant may resolve membership without
    # settling a base origin. Never synthesize an edit score for it.
    attempted = {proposal["prompt"]["entry"] for proposal in proposals}
    for entry in delta.get("base_survivors", delta["survivors"]):
        if entry not in attempted and entry not in delta["origins"]:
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
                 rng_ref, structure, assignment, executable=None, fit_inputs=None, terminal_reason=None):
        from . import attribution, evidence, retained, rewrite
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
        if assignment is None and executable is not None:
            raise ValueError("executable requires an assignment")
        if terminal_reason is not None:
            if (assignment is not None or not isinstance(terminal_reason, str)
                    or terminal_reason in ("needs_solver", "retry", "deferred", "fitted")):
                raise ValueError("incompatible terminal fit")
            proposal["terminal_reason"] = terminal_reason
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
            original_id = bytes(evidence.binding_identity(
                structure, assignment, json.dumps(original), self._guest))
            if original_id not in self._selections:
                binding, trace = rewrite.select_bound(
                    structure, list(assignment), original, self._guest, rules=self.rules)
                trace.update(selected=binding, preconditions=dict(
                    assignment=list(assignment), rules=original["rules"],
                    original=_native.identity_digest(original_id)))
                key = evidence.frozen_binding(binding, self._guest)
                self._selections[original_id] = key, trace
            key, trace = self._selections[original_id]
            proposal["rewrite"] = trace
            self._groups.setdefault(key, []).append(proposal)
        self._requests[identity] = request
        return identity

    def start(self):
        from .tested import encode

        if self._sealed:
            raise ValueError("sealed batch")
        self._sealed = True
        for key, proposals in self._groups.items():
            binding = proposals[0]["rewrite"]["selected"]
            policy = encode([self.snapshot, self.policy, self.rules, SPLIT]).decode()
            evaluation = bytes(_native.evaluation_identity(key, self.snapshot, policy))
            # The reader opens the frozen selection when it claims the work.
            yield FittedGroup(evaluation, binding, None, tuple(proposals), self.index,
                              self.snapshot, policy)


def completed_fit_inputs(job, solver_fit_seconds, solver_work_limit):
    """Read the actual submitted positions without changing a pending job."""
    subset = job["subset"]
    retry = job.get("fit_retry")
    if retry is None and job["origin"].get("retry"):
        # Earlier checkpoints kept the positions but no seed or failure cause.
        retry = dict(legacy=True, subset=subset, seed=None, stage=None, outcome=None)
    initial = list(range(len(job["prompt"]["terms"]))) if retry else subset
    return dict(structure=job["structure"], initial_subset=initial, subset=subset,
                retry_position=job.get("retry_position"), retry=retry,
                fast_only=job.get("fast_only", False), solver_fit_seconds=solver_fit_seconds,
                solver_work_limit=solver_work_limit)


def _validate_converted_fit(fit, index):
    """Migration preserves the originating stage and its execution limits."""
    if (fit["solver"] not in ("visible", "admit", "cross_admit") or fit["assignment"] is None
            or fit["rng_ref"] != f'{fit["run"]}/{fit["cursor"]}' or "fit_inputs" in fit
            or fit["solver"] != "visible" and not fit.get("executable")):
        raise ValueError("invalid converted fit")
    origin = fit["origin"]
    if saved := origin.get("converted"):
        subset = saved["subset"]
        n = len(index.prompt(fit["entry"]))
        if (saved["stage"] != fit["solver"] or not subset or subset != sorted(set(subset))
                or any(type(i) is not int or not 0 <= i < n for i in subset)):
            raise ValueError("invalid converted visible subset")
    if fit["solver"] == "cross_admit":
        source = origin.get("source_cursor")
        if (origin.get("route") != "cross_target" or origin.get("source_entry") == fit["entry"]
                or type(source) is not int or not 0 < source < fit["cursor"]
                or not index.prompt(origin["source_entry"])):
            raise ValueError("invalid converted cross-target fit")
    if fit.get("executable"):
        # Authenticate the exact producer package, including its historical
        # fuel limit. Replacing it with today's default would change execution.
        _native.validate_assignment(fit["structure"], fit["assignment"], None, json.dumps(fit["executable"]))


def _validate_fit_inputs(index, fit, tokens, retry_seed):
    import random
    from . import validate_solver_fit_seconds

    inputs = fit["fit_inputs"]
    validate_solver_fit_seconds(inputs["solver_fit_seconds"])
    position = inputs["retry_position"]
    if (fit["solver"] not in ("fast", "solver")
            or "executable" in fit or type(inputs["fast_only"]) is not bool
            or inputs["solver_work_limit"] != _native.solver_work_limit()
            or _native.tokens(inputs["structure"]) != tokens
            or position is not None and (type(position) is not int or
                not 0 <= position < len(index.prompt(fit["entry"])) or
                fit["origin"]["operation"] != "stateful_mutation")):
        raise ValueError("incompatible completed fit inputs")
    retry = inputs["retry"]
    if not retry or retry.get("legacy"):
        # Admission checks both subsets and the receipt digest. Only a
        # recorded retry stream can also reproduce the random selection.
        return
    if (retry["stage"] not in ("fast", "solver")
            or retry["outcome"] not in ("inconsistent", "invalid_operation", "resource_exhausted")
            or retry["solver_work_limit"] != inputs["solver_work_limit"]):
        raise ValueError("incompatible completed fit inputs")
    validate_solver_fit_seconds(retry["solver_fit_seconds"])
    initial = list(range(len(index.prompt(fit["entry"]))))
    seed = retry["seed"]
    if position is None:
        run, cursor = fit["run"], fit["cursor"]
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


def validate_ready_fits(db, index, snapshot, fits, run, ordinal, seen, version, policy, *, retry_seed=None):
    """Validate completed fits under exactly the admission rules, before activation."""
    if type(fits) is not list:
        raise ValueError("invalid completed fit queue")
    if not fits:
        return
    # A completed fit is the original program. Current rewrite selection
    # still belongs to admission, after restoring any rule revocations.
    batch = FittedBatch(index, snapshot, rules=())
    required = {"cursor", "assignment", "run", "model_version", "structure", "policy"}
    for fit in fits:
        if not isinstance(fit, dict) or not required.issubset(fit):
            raise ValueError("incomplete saved fit")
        cursor, assignment = fit["cursor"], fit["assignment"]
        if (fit["run"] != run or type(cursor) is not int or not 0 < cursor <= ordinal
                or cursor in seen or fit["model_version"] > version
                or assignment is not None and (not isinstance(assignment, list)
                                                or any(type(x) is not str for x in assignment))):
            raise ValueError("invalid completed fit identity")
        seen.add(cursor)
        tokens = _native.tokens(fit["structure"])
        if fit["policy"] == "converted-fit/v1":
            _validate_converted_fit(fit, index)
        elif fit["policy"] == policy:
            _validate_fit_inputs(index, fit, tokens, retry_seed)
        else:
            raise ValueError("unsupported completed fit policy")
        identity = batch.register(**fit)
        if compact.proposal_seen(db, identity):
            raise ValueError("completed fit already admitted")


def reopen_group(index, snapshot, payload, *, origins=None):
    """Reopen a frozen selection. Never invoke the simplifier during recovery."""
    from . import rewrite

    proposals, policy = payload["proposals"], payload["policy"]
    binding = proposals[0]["rewrite"]["selected"]
    if index.projection != snapshot["visible"] or json.loads(policy)[0] != snapshot["snapshot"]:
        raise ValueError("stale visible inputs")
    if origins is None:
        entries = payload.get("origins_only") or sorted({p["prompt"]["entry"] for p in proposals})
        probe = not payload.get("direct") and any(map(rewrite.changed, proposals))
    else:
        entries, probe = origins
    work = index.start(binding["structure"], binding["assignment"], json.dumps(binding["executable"]),
                       entries, policy=policy, probe=probe)
    identity = bytes(_native.evaluation_identity(bytes(work.identity), snapshot["snapshot"], policy))
    if _native.identity_digest(identity) != payload["identity"]:
        raise ValueError("changed execution identity")
    return FittedGroup(identity, binding, work, tuple(proposals), index, snapshot["snapshot"], policy)
