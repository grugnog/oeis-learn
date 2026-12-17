"""Optional ordered training view inside a verified generation checkpoint.

The publication authenticates both the checkpoint and the logical archive rows.
A reader never supplies a prefix to the verifier. Only the locked writer can
extend a prefix that it just verified or sealed itself.
"""

import base64
import hashlib
import json
import os
import zlib
from collections import Counter
from itertools import batched

from . import _native, qualification
from .workers import WITNESS_POLICY

VERSION = "ordered-training/v1"
PARENT_FORMAT = "visible-parents/v1"


def enabled():
    return os.environ.get("OEIS_TRAINING_SNAPSHOT") != "0"


def policy():
    # Bump VERSION on a change to winner selection, ordering or pool semantics.
    return [VERSION, qualification.POLICY, WITNESS_POLICY, _native.STRUCTURAL_REWRITE_VERSION,
            list(_native.REWRITE_RULES), _native.DEFAULT_FUEL]


def pack(rows):
    # Large object graphs are very expensive for the weights-only unpickler.
    # ASCII keeps the existing safe torch envelope, even without NumPy.
    for batch in batched(rows, 512):
        data = json.dumps(batch, separators=(",", ":"), allow_nan=False).encode()
        yield base64.b64encode(zlib.compress(data, 1)).decode("ascii")


def unpack(blocks):
    for block in blocks:
        try:
            yield from json.loads(zlib.decompress(base64.b64decode(block, validate=True)))
        except zlib.error as exc:
            raise ValueError("invalid compressed checkpoint block") from exc


def parent_rows(search):
    ties = search.get("tied_parents", {})
    if ties.keys() - search["parents"].keys():
        raise ValueError("orphaned tied parents")
    for entry, (winner, witnesses) in search["parents"].items():
        # Several positions typically point to exactly the same candidate.
        candidates = {id(p): p for p in (winner, *witnesses.values(), *ties.get(entry, ()))}
        ref = {key: i for i, key in enumerate(candidates)}
        yield (entry, list(candidates.values()), [(i, ref[id(p)]) for i, p in witnesses.items()],
               [ref[id(p)] for p in ties.get(entry, ())])


def pack_search(bundle):
    search = bundle.get("pending_search")
    if not search or len(search.get("parents", {})) < 512:
        return bundle
    compact = dict(search, parent_blocks=list(pack(parent_rows(search))), parent_format=PARENT_FORMAT)
    del compact["parents"]
    compact.pop("tied_parents", None)
    return dict(bundle, pending_search=compact)


def unpack_search(bundle):
    if not isinstance(bundle, dict) or not isinstance(bundle.get("pending_search"), dict):
        return
    search = bundle["pending_search"]
    if "parent_format" not in search:
        return
    if search.pop("parent_format") != PARENT_FORMAT or "parents" in search or "tied_parents" in search:
        raise ValueError("incompatible visible parent encoding")
    parents, tied = {}, {}
    for entry, candidates, positions, ties in unpack(search.pop("parent_blocks")):
        if entry in parents or any(type(i) is not int or not 0 <= i < len(candidates)
                                   for i in [*ties, *(i for _, i in positions)]):
            raise ValueError("incompatible visible parent references")
        by_position = {pos: candidates[i] for pos, i in positions}
        if len(by_position) != len(positions):
            raise ValueError("duplicate visible parent position")
        parents[entry] = candidates[0], by_position
        if ties:
            tied[entry] = [candidates[i] for i in ties]
    search.update(parents=parents, tied_parents=tied)


def winners(archive):
    for (entry, structure), rank in archive.representatives.items():
        prompt, target, held = archive.examples[entry][structure]
        first = archive.training_rows[entry][0]
        # Preserve the original slot on a better binding and share equal prompts.
        if archive.examples[entry][structure] is not first and prompt is first[0]:
            prompt = None
        yield (entry, structure, rank, prompt, target, held, archive.initial_bands[entry],
               archive.origin_records[entry, structure])


def capture(archive, generation):
    return dict(policy=policy(), generation=generation, revision=archive.revision,
                rows=list(pack(winners(archive))), bands=dict(archive.bands),
                stops=dict(archive.stop_reasons), matches=sorted(archive.full_matches),
                extensions=sorted(archive.possible_extensions))


def receipt(archive, digest, *, extending=False):
    # The writer lock spans verification, activation, inserts and publication.
    prefix = archive.sealed_prefix if extending else "{}"
    actual = _native.training_seal(archive.db, prefix)
    binding = hashlib.sha256((VERSION + "/" + digest + "/" + actual).encode()).hexdigest()
    return binding, actual


def restore(archive, generation, saved, digest, recovery):
    if (saved["policy"] != policy() or saved["generation"] != generation
            or saved["revision"] != archive.revision):
        raise ValueError("stale training snapshot policy or generation")
    summary = archive.expected_summary
    with archive.timing.span("verify_training_snapshot"):
        binding, prefix = receipt(archive, digest)
        if binding != summary.get("training_seal"):
            raise ValueError("training snapshot and archive seal differ")
    recovery.check_stop()
    with archive.timing.span("decode_training_snapshot"):
        for i, row in enumerate(unpack(saved["rows"])):
            if i % 512 == 0:
                recovery.check_stop()
            entry, structure, rank, prompt, target, held, band, tags = row
            key = entry, structure
            if (key in archive.representatives or len(rank) != 4 or rank[1] != len(target)
                    or band not in qualification.BANDS):
                raise ValueError("inconsistent training winner")
            if prompt is None:
                prompt = archive.training_rows[entry][0][0]
            if qualification.band_for(held + len(prompt)) != band:
                raise ValueError("inconsistent training band")
            archive.add_example(entry, structure, prompt, target, held, band)
            archive.representatives[key] = tuple(rank)
            archive.origin_records[key] = tags
        archive.bands = Counter(saved["bands"])
        archive.stop_reasons = Counter(saved["stops"])
        archive.full_matches = set(saved["matches"])
        archive.possible_extensions = set(saved["extensions"])
        if any(summary.get(k) != v for k, v in archive.stats().items()):
            raise ValueError("inconsistent training snapshot counters")
    archive.sealed_prefix = prefix
