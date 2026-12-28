"""Ordered evidence for direct format-6 migration and private layout comparisons.

These copies preserve the input to ordered publication. Only an explicitly
approved training release can use an installed publication for learning.
"""

from collections import Counter, deque
from contextlib import closing, nullcontext
from functools import cached_property, lru_cache
from itertools import chain as sequence, islice
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zlib

from . import _native, archive_reader, compact, evidence, evidence_parquet, migration, migration_stage, publication, state
from .evidence_records import DOMAIN, MAX_GROUPS, MAX_ROWS, Occurrence
from .evidence_scratch import Files, private_journal
from .migration_capacity import Guard, live_count, write_budget
from .migration_checks import Checked, Request, budget_error, ordered
from .migration_io import Progress, locked_directory
from .tested import encode

SHARD_GROUPS = MAX_GROUPS
MAX_REQUESTS = 4096
LAYOUTS = ("inline", "shared", "sqlite", "parquet")
INDEX = "index.sqlite"
SEAL = "inventory.json"
LIMIT = _native.EVIDENCE_BYTES
_BINDING_FIELDS = ("original", "proposed", "selected")


def validate_geometry(rows, shard_groups):
    if (type(rows) is not int or not 1 <= rows <= MAX_ROWS or type(shard_groups) is not int
            or not 1 <= shard_groups <= SHARD_GROUPS):
        raise ValueError("invalid evidence group or shard geometry")


def _wire(binding):
    module = binding["executable"]
    return (bytes(module["wasm"]), encode(dict(binding, executable={k: v for k, v in module.items() if k != "wasm"})))


def _factor(item, binding_bytes):
    """Keep presence explicit. Missing, null and unequal programs remain distinct."""
    if not isinstance(item, dict):
        return item, []
    fields = item.copy()
    names = []
    for name in _BINDING_FIELDS:
        if name in fields and encode(fields[name]) == binding_bytes:
            names.append(name)
            del fields[name]
    return fields, names


def _restore(pair, binding):
    if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not isinstance(pair[1], list):
        raise ValueError("invalid selection encoding")
    fields, names = pair
    if not names:
        return fields
    if not isinstance(fields, dict):
        raise ValueError("unexpected binding substitution")
    result = fields.copy()
    for name in names:
        if name not in _BINDING_FIELDS or name in result:
            raise ValueError("unexpected binding substitution")
        result[name] = binding
    return result


def _unpack(value, budget):
    if value[:1] == b"z":
        return _native.expand_reply(value[1:], budget)
    if value[:1] != b"r" or len(value)-1 > budget:
        raise ValueError("invalid evidence object or budget")
    return value[1:]


def _advance(chain, encoded, extra):
    # Exact framing of encode([record, extra]). The budget check already
    # encoded the entire record. The original envelope is a JSON *string*.
    digest = sha256(chain)
    digest.update(b"[")
    for part in (encoded,) if isinstance(encoded, bytes) else encoded:
        digest.update(part)
    digest.update(b",")
    digest.update(encode(extra))
    digest.update(b"]")
    return digest.digest()


# A guest is shared across many events but too large for the small object
# codec cache. Store only pure byte transformations, never an id or verdict.
_pack_guest = lru_cache(maxsize=2)(compact.pack_object)


def _split(record, guest, extra, layout, *, lengths=None):
    """Retain the exact source envelope even if it has fields unknown to the current evaluator."""
    key, original, result, prepared = record
    data = original.copy()
    binding = data.pop("binding")
    wasm, meta = _wire(binding)
    qualification = data.pop("qualification").copy()
    # Current checks carry sealed coverage. A missing position list and
    # an explicit empty format-6 list have different meanings.
    positions = {}
    if "checked_indices" in qualification:
        raw = encode(qualification.pop("checked_indices"))
        positions["layout"] = raw if layout == "inline" else _native.pack_positions(raw)
    history = data.pop("history")
    prompt = data.pop("prompt")
    envelope = json.loads(extra)
    if encode(envelope).decode() == extra:
        names = [k for k in ("origin", "attempt", "model_version") if k in envelope and k in data
                 and encode(envelope[k]) == encode(data[k])]
        for k in names:
            del envelope[k]
        extra = [envelope, names]
    shared = dict(wasm=wasm, guest=guest, binding=meta, **positions, qualification=encode(qualification),
                  prompt=encode(prompt), proof=record.proof if isinstance(record, Checked) else encode(result))
    binding_bytes = encode(binding)
    detail = dict(selection=_factor(history, binding_bytes))
    if "origin" in data:
        detail["origin"] = data.pop("origin")
    if prepared is not None:
        batch, proposal = prepared
        body = batch.copy()
        if encode(body.pop("binding")) != binding_bytes:
            raise ValueError("changed publication binding")
        offer, = body.pop("proposals")
        offer = offer.copy()
        owner = data.get("comparison_owner", key[0])
        if proposal != offer["id"] or offer["rng_ref"] != owner:
            raise ValueError("changed attestation owner")
        if offer.pop("run") != f"reattest/{owner}/{offer['prompt']['entry']}":
            raise ValueError("invalid attestation run identity")
        del offer["id"], offer["rng_ref"], body["seal"], body["evaluation"]
        if "rewrite" in offer:
            offer["rewrite"] = _factor(offer["rewrite"], binding_bytes)
        detail.update(publication=body, proposal=offer)
    if layout == "parquet":
        if prepared is not None:
            # Detach just the nested maps whose values may be factored out.
            body["checks"] = {**body["checks"], key[2]: body["checks"][key[2]].copy()}
            body["prompts"] = body["prompts"].copy()
            offer["prompt"] = offer["prompt"].copy()
            evidence_parquet.factor(detail, key[2], prompt, result)
    elif layout == "inline":
        for field in ("layout", "qualification", "prompt"):
            if field in shared:
                detail[field] = json.loads(shared.pop(field))
    else:
        shared.update({k: encode(v) for k, v in detail.items()})
        detail = {}
    if lengths is not None:
        lengths.update((k, len(v)) for k, v in shared.items())
    if layout in ("sqlite", "parquet"):
        shared = {k: _pack_guest(v) if k == "guest" and len(v) <= 256 << 10 else compact.pack_object(v)
                  for k, v in shared.items()}
    return shared, [list(key), data, extra, detail]


@lru_cache(maxsize=64)
def _indices(base):
    # Only decimal spellings are shared. No catalog, qualification or list
    # identity crosses readers, and overlapping signed runs reuse the same pages.
    return tuple(map(str, range(base, base+512)))


def _positions(payload):
    run = _native.position_run(payload)
    if run is None:
        return json.loads(_native.unpack_positions(payload))
    start, count = run
    end = start+count
    values = []
    for base in range(start-start%512, end, 512):
        values.extend(_indices(base)[max(0, start-base):end-base])
    return values


def _join(row, objects, proposal, evaluation, *, audit=False):
    key, data, extra, inline, refs = row

    def raw(kind):
        name, payload = objects[refs[kind]]
        if name != kind:
            raise ValueError("wrong evidence type")
        return payload

    def decoded(kind):
        return inline[kind] if kind in inline else json.loads(raw(kind))

    binding = decoded("binding")
    binding["executable"]["wasm"] = list(raw("wasm"))
    check = decoded("qualification")
    if "layout" in inline or "layout" in refs:
        check["checked_indices"] = (inline["layout"] if "layout" in inline else
                                    _positions(raw("layout")))
    data = dict(data, binding=binding, qualification=check, prompt=decoded("prompt"),
                history=_restore(decoded("selection"), binding))
    decision = decoded("proof")
    prepared = None
    if "origin" in refs or "origin" in inline:
        data["origin"] = decoded("origin")
    if audit:
        return tuple(key), data, decision
    if proposal is not None:
        if isinstance(inline.get("proposal"), list):
            evidence_parquet.expand(inline, key[2], data["prompt"], decision)
        offer = decoded("proposal")
        owner = data.get("comparison_owner", key[0])
        offer.update(id=proposal.hex(), run=f"reattest/{owner}/{offer['prompt']['entry']}", rng_ref=owner)
        if "rewrite" in offer:
            offer["rewrite"] = _restore(offer["rewrite"], binding)
        batch = dict(decoded("publication"), evaluation=evaluation.hex(), proposals=[offer], binding=binding)
        batch["seal"] = evidence.receipt_key("publication/v1", encode(batch))
        prepared = batch, offer["id"]
    if isinstance(extra, list):
        envelope, names = extra
        if (not isinstance(envelope, dict) or not isinstance(names, list)
                or any(k not in ("origin", "attempt", "model_version") or k in envelope or k not in data
                       for k in names) or len(names) != len(set(names))):
            raise ValueError("invalid source envelope aliases")
        extra = encode(dict(envelope, **{k: data[k] for k in names})).decode()
    return (tuple(key), data, decision, prepared), raw("guest"), extra


def _projection(record, refs):
    key, data, result, prepared = record
    return _fields(key, data, result, refs, bytes.fromhex(prepared[1]) if prepared else None,
                   bytes.fromhex(prepared[0]["evaluation"]) if prepared else None)


def _fields(key, data, result, refs, proposal, evaluation):
    identity, generation, entry, representative = key
    if (proposal is None) != (result["status"] != "reusable") or (proposal is None) != (evaluation is None):
        raise ValueError("missing attestation")
    return (bytes.fromhex(identity), generation, entry, representative, result["status"], result["reason"],
            result["prefix"], data["qualification"]["matched"], refs["binding"], refs["proof"],
            proposal, evaluation, refs.get("selection"))


def _commit(db, root, layout, number, first, groups, fault, *, shard, sink=None, files=None):
    """Publish all the groups of one file and their indexes in a single transaction."""
    external = layout == "parquet"
    blocks = []

    def insert(info, end, index, digest, payload=None, location=(None, None, None)):
        db.execute("INSERT INTO evidence_blocks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (*info, digest, end, payload, *location))
        if sink is None:
            db.executemany("INSERT INTO evidence_occurrences VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", index)

    with compact.publication_transaction(db):
        with (evidence_parquet.writer(root, shard, fault, budget=2*LIMIT, files=files)
              if external else nullcontext()) as append:
            for group, (records, chain) in enumerate(groups):
                validate_geometry(len(records), group+1)
                rows, index, charged = [], [], set()
                packed = decoded = 0
                for slot, (record, guest, extra) in enumerate(records):
                    lengths = {}
                    shared, item = _split(record, guest, extra, layout, lengths=lengths)
                    refs = dict(zip(shared, _native.intern_evidence(db, list(shared.items())), strict=True))
                    for kind, ref in refs.items():
                        if ref not in charged:
                            charged.add(ref)
                            packed += len(shared[kind])
                            decoded += lengths[kind]
                    if max(packed, decoded) > LIMIT:
                        raise ValueError("evidence objects exceed group budget")
                    rows.append([*item, refs])
                    values = _projection(record, refs)
                    index.append(Occurrence.projected(first+slot, number, slot, values))
                if sink is not None:
                    sink.publish_group(records, {row[0][0]: row[-1]["proof"] for row in rows}, index)
                if external:
                    size, length = append(rows, index)
                else:
                    raw = encode(rows)
                    length = len(raw)
                    if length > LIMIT:
                        raise ValueError("encoded block exceeds budget")
                    payload = zlib.compress(raw, 1) if layout == "sqlite" else raw
                    size = len(payload)
                _check_budget(len(rows), length, size)
                info = number, first, len(rows), length, size
                if external:
                    # The external file must be durable before indexing. The
                    # installed writer already owns each occurrence in SQL.
                    blocks.append((info, chain, None if sink is not None else index))
                else:
                    insert(info, chain, index, sha256(payload).digest(), payload)
                first += len(rows)
                number += 1
        if external:
            path = root/evidence_parquet.name(shard)
            digest = bytes.fromhex(state.RecoveryPoints.digest(path))
            shard_bytes = path.stat().st_size
            for group, (info, end, index) in enumerate(blocks):
                insert(info, end, index, digest, location=(shard, group, shard_bytes))
        if sink is not None:
            sink.commit(first-1, chain)
        fault("indexed")
    if external and sink is not None:
        sink.progress.scratch_shards += shard_bytes
    fault("committed")
    return number-1, first-1, chain


def _review_input(item, entry, objects, ordinal, slot, budget, source_bytes):
    record = _join(item, objects, entry.proposal, entry.evaluation, audit=True)
    fields = _fields(*record, item[-1], entry.proposal, entry.evaluation)
    if Occurrence.projected(ordinal, entry.block, slot, fields) != entry:
        raise ValueError("changed evidence projection")
    # Bound the expansion before paying for a second JSON serialization.
    # Each binding can occur once plus three selection fields. JSON escapes
    # expand UTF-8 by at most 6x (raw WASM to decimal by at most 4x).
    # Add the generated field names and up to 20 digits/sign plus quotes
    # and a comma per signed position. Exceptions are also in source_bytes.
    count = len(record[1]["qualification"].get("checked_indices", ()))
    bound = 4 * 6 * source_bytes + 256 + 23 * count
    if bound > budget and len(encode(record)) > budget:
        raise ValueError("audit exceeds decoded budget")
    return record


def _check_budget(n, length, size):
    if not 0 < length <= LIMIT or not 0 < n <= MAX_ROWS or not 0 < size <= 2*LIMIT:
        raise ValueError("invalid block budget")


def _group_count(number, blocks, shard_groups, shard, group):
    validate_geometry(1, shard_groups)
    expected_shard, offset = divmod(number-1, shard_groups)
    if not 1 <= number <= blocks or (shard, group) != (expected_shard+1, offset):
        raise ValueError("wrong shard location")
    return min(shard_groups, blocks - expected_shard*shard_groups)


def _read_block(db, root, number, layout, *, first_expected=None, slots=None, groups=None,
                shard_groups=SHARD_GROUPS, blocks=1, decode_guest=None, sizes=None,
                split=None, audit=None, budget=LIMIT, prior_chain=None, inputs=None):
    row = db.execute("""SELECT first_ordinal,records,payload_bytes,stored_bytes,digest,chain,
                               CASE WHEN length(payload)<=? THEN payload END, length(payload),
                               shard,group_no,shard_bytes FROM evidence_blocks WHERE id=?""",
                     (2*LIMIT, number)).fetchone()
    if not row:
        raise ValueError("missing evidence block")
    first, n, length, size, digest, chain, payload, stored, shard, group, shard_bytes = row
    if first_expected is not None and first != first_expected:
        raise ValueError("wrong first ordinal")
    if (stored is None) != (layout == "parquet"):
        raise ValueError("wrong block location")
    _check_budget(n, length, size)
    full = slots is None
    if full:
        slots = range(n)
    if not 1 <= len(slots) <= n or any(i < 0 or i >= n for i in slots):
        raise ValueError("wrong evidence slot")
    point = layout in ("sqlite", "parquet") and not full and len(slots) == 1
    if audit is not None and (not point or first+slots[0] != audit):
        raise ValueError("wrong evidence projection")
    lo, hi = (first+slots[0],)*2 if point else (first, first+n-1)
    entries = [Occurrence(*row) for row in db.execute("""
        SELECT ordinal,identity,generation,entry,representative,status,reason,prefix,matched,
               block,slot,binding,proof,proposal,evaluation,selection FROM evidence_occurrences
        WHERE ordinal BETWEEN +? AND +? AND block=+? ORDER BY ordinal""", (lo, hi, number))]
    if len(entries) != hi-lo+1:
        raise ValueError("missing indexed occurrence")
    if layout == "parquet":
        count = _group_count(number, blocks, shard_groups, shard, group)
        with (nullcontext(groups) if groups else closing(evidence_parquet.Groups(root))) as source:
            rows = source.read(shard, group, count, shard_bytes, digest, n, entries, slots, 2*LIMIT, size,
                               review=audit is not None)
        if audit is not None and len(encode(rows)) > length:
            raise ValueError("oversized review projection")
        if full and len(encode(rows)) != length:
            raise ValueError("changed evidence length")
    else:
        if payload is None or len(payload) != size or sha256(payload).digest() != digest:
            raise ValueError("changed block digest")
        if point and split and max(length, size) <= 128 << 10 and n <= 128:
            # The cache holds only verified immutable row bytes. Parse the
            # requested row afresh so a caller can never mutate a future read.
            rows = [json.loads(split(payload, length, n)[slots[0]])]
        else:
            raw = _native.expand_reply(payload, length) if layout == "sqlite" else payload
            rows = json.loads(raw)
            if len(rows) != n or len(raw) != length:
                raise ValueError("changed evidence length")
            rows = [rows[i] for i in slots]
    skip = ("guest", "proposal", "publication") if audit is not None else ()
    keys = sorted({ref for row in rows for kind, ref in row[-1].items() if kind not in skip})
    objects = {}
    left = LIMIT
    for key, (kind, value) in zip(keys, _native.read_evidence(db, keys, LIMIT), strict=True):
        if layout in ("parquet", "sqlite"):
            unpack = decode_guest if kind == "guest" and decode_guest else _unpack
            value = unpack(value, left)
        left -= len(value)
        objects[key] = kind, value
    if audit is not None:
        return _review_input(rows[0], entries[0], objects, audit, slots[0], budget, length+LIMIT-left)
    # All occurrences of one object in this block use the same verified
    # bytes. Check each occurrence's claim against that object's digest.
    guests = {k: sha256(v).hexdigest() for k, (kind, v) in objects.items() if kind == "guest"}
    result = []
    left = LIMIT
    for i, item in zip(slots, rows, strict=True):
        entry = entries[0 if point else i]
        record, guest, extra = _join(item, objects, entry.proposal, entry.evaluation)
        if guests[item[-1]["guest"]] != record[1]["guest_sha256"]:
            raise ValueError("changed guest")
        if Occurrence.projected(first+i, number, i, _projection(record, item[-1])) != entry:
            raise ValueError("changed evidence projection")
        encoded = encode(record)
        if inputs is not None:
            task, original, envelope = next(inputs, (None, None, None))
            # The record is [key,data,decision,publication]. Include the
            # separator to compare the entire canonical source pair exactly
            # (Python equality would accept false for 0 or 0.0 for -0.0).
            if (task is None or original != guest or extra != envelope
                    or not encoded.startswith(encode((task[0], task[1]))[:-1] + b",")):
                raise ValueError("source and committed event disagree")
        size = len(encoded)
        if prior_chain is not None:
            prior_chain = _advance(prior_chain, encoded, extra)
        if sizes is not None:
            sizes.append(size)
        left -= size + len(extra.encode())
        if left < 0:
            raise ValueError("evidence block exceeds decoded budget")
        result.append((record, guest, extra))
    if prior_chain is not None and prior_chain != chain:
        raise ValueError("changed committed range")
    return result, chain


def _validate(record, target, *, detached=False):
    (identity, _, entry, _), data, _, prepared = record
    if prepared:
        batch, proposal = prepared
        offer, = batch["proposals"]
        if (data["revoked"] or batch["binding"] != data["binding"] or offer["id"] != proposal
                or offer["rng_ref"] != data.get("comparison_owner", identity)
                or list(batch["checks"]) != [entry] or offer["solver"] != "reattest"):
            raise ValueError("invalid prepared attestation")
        if detached:
            return publication._validation_inputs(batch, target.publisher.snapshot, target.publisher.epoch)
        publication._validate(batch, target.publisher.snapshot, target.publisher.epoch)


def _committed_prefix(db, root, layout, through, shard_groups, sink):
    """Authenticate complete earlier shards. The caller decodes the final shard normally."""
    total = 0
    for start in range(1, through+1, shard_groups):
        last = start + shard_groups - 1
        row = db.execute("""SELECT first_ordinal,records,chain,shard,shard_bytes,digest
                            FROM evidence_blocks WHERE id=?""", (last,)).fetchone()
        if not row:
            raise ValueError("missing committed range")
        first, records, chain, shard, size, digest = row
        if first <= total or not 1 <= records <= MAX_ROWS:
            raise ValueError("changed committed range")
        total = first+records-1
        sink.check_boundary(total, chain, restore=True)
        if layout == "parquet":
            if shard != last//shard_groups:
                raise ValueError("invalid committed shard")
            name = evidence_parquet.name(shard)
            if _inventory(root, [name])[name] != [size, digest.hex()]:
                raise ValueError("changed committed shard")
    return total, chain


def _verify(db, root, layout, pins, shard_groups, *, inputs=None, target=None, sink=None, pinned=None,
            resume_source=None):
    if sink is not None and db.execute("SELECT domain,pins,layout FROM evidence_session").fetchone() != (
            DOMAIN, pins, layout):
        raise ValueError("changed evidence pins")
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise ValueError("broken evidence references")
    chain = sha256(pins).digest()
    total = 0
    count, = db.execute("SELECT count(*) FROM evidence_blocks").fetchone()
    prefix = 0
    if resume_source is not None:
        if count:
            prefix = ((count-1)//shard_groups)*shard_groups
        if prefix:
            total, chain = _committed_prefix(db, root, layout, prefix, shard_groups, sink)
        inputs = _inputs(resume_source, target, committed=db, skip=total)
    with (nullcontext(pinned) if pinned is not None else closing(evidence_parquet.Groups(root))) as groups:
        for number in range(prefix+1, count+1):
            records, chain = _read_block(db, root, number, layout, first_expected=total+1, prior_chain=chain,
                                         groups=groups, shard_groups=shard_groups, blocks=count, inputs=inputs)
            if sink is not None:
                sink.recover(records, total+1)
            elif inputs is not None:
                for record, _, _ in records:
                    _validate(record, target)
            total += len(records)
            if sink is not None and (number % shard_groups == 0 or number == count):
                sink.check_boundary(total, chain)
    table = "audit_events" if sink is not None else "evidence_occurrences"
    if (db.execute(f"SELECT count(*) FROM {table}").fetchone() != (total,)
            or db.execute(f"SELECT coalesce(max(ordinal),0) FROM {table}").fetchone() != (total,)):
        raise ValueError("missing committed ordinal")
    if resume_source is not None:
        return total, count, chain, inputs
    return total, count, chain


def _inventory(root, names, *, authenticated=None, paths=None):
    files = {}
    for name in names:
        path = paths[name] if paths is not None else root/name
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError("invalid inventory component")
        stat = path.stat()
        files[name] = [stat.st_size, state.RecoveryPoints.digest(path)]
        if authenticated is not None:
            authenticated[name] = (path, files[name][1], evidence_parquet.stamp(stat))
    return files


def _paths(layout, count):
    yield INDEX
    if layout == "parquet":
        for i in range(1, count+1):
            yield evidence_parquet.name(i)


def _inputs(source, target, *, committed=None, skip=0):
    current = bytes(_native.guest_bytes())
    if source.publisher:
        for event in migration._active_events(source):
            yield migration._task(event, target, current), event[2], "{}"
        return
    pages = _native.MigrationReader(source.db, source.receipt["generation"], source.receipt["catalog_revision"],
                                    source.bundle["admission_order"])
    try:
        members = pages.skip(committed, skip) if skip else 0
        for event, extra in migration._legacy_records(source, pages, 128, members=members):
            yield migration._task(event, target, current), event[2], extra
    except (KeyboardInterrupt, InterruptedError):
        pages.cancel()
        raise


def _checked(tasks, source, target, workers, progress):
    # Keep the original envelopes only as long as the bounded worker queue.
    envelopes = deque()

    def requests():
        for task, guest, extra in tasks:
            if max(len(guest), len(extra)) > _native.EVIDENCE_BYTES:
                raise budget_error(progress.active_ordinal, "guest or envelope")
            length = len(extra.encode())
            if length > _native.EVIDENCE_BYTES:
                raise budget_error(progress.active_ordinal, "envelope")
            request = Request(task)
            request.retained = len(guest) + length
            envelopes.append((guest, extra))
            yield request

    with closing(ordered(requests(), source, target, target.worker.verifier.reader, workers, progress)) as records:
        for record in records:
            yield record, *envelopes.popleft()


def _groups(records, target, rows, progress, chain):
    validate_geometry(rows, 1)
    batch, size, guests = [], 0, set()
    for record, guest, extra in records:
        # Standalone copies have no publication boundary. Integrated imports
        # validate the envelope and receipt inside the same transaction as
        # the links in migration._write and Publisher._link.
        if target is not None:
            _validate(record, target)
        encoded = record.slices() if isinstance(record, Checked) else (encode(record),)
        needed = sum(map(len, encoded)) + len(extra.encode())
        if needed > LIMIT or len(guest) > LIMIT:
            ordinal = getattr(progress, "active_ordinal", None) or progress.committed+len(batch)+1
            raise ValueError(f"migration occurrence {ordinal}: record or guest exceeds evidence block budget, "
                             "preserve the cut and resume with sufficient resources")
        if batch and size + needed + (0 if guest in guests else len(guest)) > LIMIT:
            progress.check("evidence_chunk", write_budget(size, len(batch)))
            yield batch, chain
            batch, size, guests = [], 0, set()
        # The reader has separate export and object budgets. Charge each
        # distinct guest once and check the exact object set in _commit.
        if guest not in guests:
            size += len(guest)
            guests.add(guest)
        chain = _advance(chain, encoded, extra)
        del encoded
        batch.append((record, guest, extra))
        size += needed
        if len(batch) == rows:
            progress.check("evidence_chunk", write_budget(size, len(batch)))
            yield batch, chain
            batch, size, guests = [], 0, set()
    if batch:
        progress.check("evidence_chunk", write_budget(size, len(batch)))
        yield batch, chain


def _build(db, root, source, target, pins, layout, rows, shard_groups, fault, resume, progress,
           *, sink=None, workers=1):
    validate_geometry(rows, shard_groups)
    files = Files(root, sha256(pins).hexdigest())
    db.execute("PRAGMA synchronous=FULL")
    if not resume and sink is None:
        with compact.publication_transaction(db):
            _native.create_evidence_store(db)
            db.execute("INSERT INTO evidence_session VALUES(1,?,?,?,0)", (DOMAIN, pins, layout))
    elif (not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='evidence_session'").fetchone()
          or db.execute("SELECT domain,pins,layout FROM evidence_session").fetchone() != (DOMAIN, pins, layout)):
        raise ValueError("changed evidence pins")
    if source.publisher:
        imported = source.evidence.report["events"] if source.evidence is not None else 0
        expected = imported + live_count(source)
    else:
        expected, = source.db.execute("SELECT count(*) FROM clean_events WHERE generation<=?",
                                      (source.receipt["generation"],)).fetchone()
    progress.begin("checking_committed_blocks")
    if sink is not None and resume and not source.publisher:
        committed, number, chain, tasks = _verify(db, root, layout, pins, shard_groups, target=target, sink=sink,
                                                 resume_source=source)
    else:
        tasks = _inputs(source, target)
        committed, number, chain = _verify(db, root, layout, pins, shard_groups, inputs=tasks, target=target, sink=sink)
    if sink is not None:
        sink.validate_cut(committed)
        sink.progress.scratch_shards, = db.execute(
            "SELECT coalesce(sum(shard_bytes),0) FROM evidence_blocks WHERE group_no=0").fetchone()
    if committed != expected and db.execute("SELECT completed FROM evidence_session").fetchone() != (0,):
        raise ValueError("changed evidence completion state")
    if layout == "parquet" and resume:
        # A synced file may have been published before the SQL rollback. Only
        # the writer of the next uncommitted shard can have left these files.
        name = evidence_parquet.name(number//shard_groups+1)
        if number % shard_groups == 0 and committed < expected:
            files.unlink(root/".segment.tmp", name)
            files.unlink(root/name, name)
        if (root/".segment.tmp").exists():
            raise ValueError("unexpected private segment outside committed range")

    def mix():
        if sink is None:
            return {}
        return dict(prefix_pairs=sink.totals.pairs, reusable=sink.totals.statuses["reusable"])

    progress.committed = committed
    progress.begin("preparing_evidence", events=committed, workers=workers, last_committed_ordinal=committed, **mix())
    with closing(_checked(tasks, source, target, workers, progress)) as checked:
        batches = _groups(checked, target if sink is None else None, rows, progress, chain)
        for batch in batches:
            if number % shard_groups:
                raise ValueError("incomplete committed shard")
            chunk = sequence((batch,), islice(batches, shard_groups-1))
            number, committed, chain = _commit(db, root, layout, number+1, committed+1, chunk, fault,
                                               shard=number//shard_groups+1, sink=sink, files=files)
            progress.update(committed, expected, last_committed_ordinal=committed, **mix())
            fault("acknowledged")
    progress.begin("verifying_evidence", events=committed)
    # Integrated imports reopen the closed image and verify the publication
    # before sealing. Standalone experiments have only this single image.
    if committed != expected or (sink is None and
                                 _verify(db, root, layout, pins, shard_groups) != (committed, number, chain)):
        raise ValueError("unreconciled evidence")
    db.execute("UPDATE evidence_session SET completed=1")
    shards = (number+shard_groups-1)//shard_groups if layout == "parquet" else 0
    return dict(domain=DOMAIN, layout=layout, events=committed, blocks=number, chain=chain.hex(),
                shards=shards, shard_groups=shard_groups,
                pins=sha256(pins).hexdigest(), classification=dict(sink.totals.statuses) if sink else dict(db.execute(
                    "SELECT status,count(*) FROM evidence_occurrences GROUP BY status")))


def prepare(old, catalog, directory, *, layout, rows=128, shard_groups=SHARD_GROUPS,
            resume=False, progress=None, fault=lambda point: None):
    """Write a private comparison copy, without publishing a training checkpoint."""
    progress = progress or Progress()
    progress.begin("authenticating_format6")
    root = Path(directory).absolute()
    old, catalog = Path(old).resolve(), Path(catalog).resolve()
    validate_geometry(rows, shard_groups)
    if (root.resolve() != root or layout not in LAYOUTS
            or any(p.is_relative_to(root) or root.is_relative_to(p) for p in (old, catalog))):
        raise ValueError("invalid evidence store location or layout")
    if not (old / "archive.sqlite").is_file() or (old / "recovery").exists():
        raise ValueError("expected a stopped format-6 archive")
    if progress.guard is None:
        progress.guard = Guard({"work": root.parent})
    progress.check("evidence_preflight")
    with locked_directory(root.parent), migration._read(old) as source:
        if not resume:
            root.mkdir(mode=0o700)
        elif (not (root / INDEX).is_file() or (root / INDEX).is_symlink() or (root / INDEX).stat().st_nlink != 1
              or (root / SEAL).exists() or (root / SEAL).is_symlink()):
            raise ValueError("expected unfinished private evidence stage")
        migration._predecessor(source, None, root)
        catalogs = migration_stage.pins(source, catalog, Progress())
        with tempfile.TemporaryDirectory(dir=root.parent) as workspace, migration.CurrentArchive(
                catalog, Path(workspace)/"new", epoch=1) as target, evidence.binding_cache():
            pins = encode(dict(domain=DOMAIN, source=source.receipt, assets=source.assets, catalogs=catalogs,
                               build=_native.build_revision(), target=target.configuration,
                               layout=layout, rows=rows, shard_groups=shard_groups, budget=LIMIT))
            files = Files(root, sha256(pins).hexdigest(), create=not resume)
            if resume:
                for path in root.iterdir():
                    files.require(path)
            else:
                with files.create(root/INDEX, INDEX):
                    pass
            with archive_reader.native_source(source) as native, closing(_native.Store(root / INDEX)) as db:
                private_journal(db, root, INDEX)
                report = _build(db, root, native, target, pins, layout, rows, shard_groups, fault, resume, progress)
                rechecked = migration_stage.pins(native, catalog, Progress())
            files.unlink(root/(INDEX+"-journal"), INDEX+"-journal")
        if catalogs != rechecked or any(
                state.RecoveryPoints.digest(old/name) != digest for name, digest in source.assets.items()):
            raise ValueError("changed source during evidence import")
        report["files"] = _inventory(root, _paths(layout, report["shards"]))
        progress.check("sealing_evidence", len(encode(report)))
        marker = root / ".inventory.tmp"
        if resume:
            files.unlink(marker, marker.name)
        files.write(marker, report)
        fault("before_seal")
        files.require(marker)
        os.link(marker, root/SEAL, follow_symlinks=False)
        marker.unlink()
        state.fsync_directory(root)
        state.fsync_directory(root.parent)
        fault("sealed")
        return dict(report, digest=sha256(encode(report)).hexdigest())


class Reader:
    """Only the sealed inventory grants access to immutable payloads."""

    def __init__(self, directory, digest):
        self.root = Path(directory)
        marker = self.root / SEAL
        if self.root.is_symlink() or marker.is_symlink() or not marker.is_file():
            raise ValueError("invalid evidence inventory")
        raw = marker.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("changed evidence inventory")
        self._open(json.loads(raw))

    @classmethod
    def _replica(cls, root, report, paths):
        reader = cls.__new__(cls)
        reader.root = root
        reader._open(report, paths)
        return reader

    @classmethod
    def embedded(cls, db, root, report, paths):
        """The active work image owns the index and its connection."""
        reader = cls.__new__(cls)
        reader.root = root
        reader._open(report, paths, db=db)
        return reader

    @classmethod
    def bind(cls, db, source):
        reader = cls.__new__(cls)
        reader.root, reader.report, reader.layout = source.root, source.report, source.layout
        reader.groups = evidence_parquet.Groups(reader.root, source.groups.files)
        reader.db, reader.owns_db = db, False
        return reader

    def _open(self, report, paths=None, *, db=None):
        self.report = report
        self.layout = report["layout"]
        if self.layout == "parquet":
            evidence_parquet.backend()
        width = report["shard_groups"]
        validate_geometry(1, width)
        events, blocks, shards = report["events"], report["blocks"], report["shards"]
        if (any(type(n) is not int or n < 0 for n in (events, blocks, shards))
                or not blocks <= events <= blocks * MAX_ROWS
                or shards != ((blocks+width-1)//width if self.layout == "parquet" else 0)
                or len(report["files"]) != shards + int(db is None)):
            raise ValueError("changed evidence inventory geometry")
        authenticated = {}
        names = _paths(self.layout, report["shards"])
        if db is not None:
            next(names)  # index is part of the authenticated checkpoint
        if (report["domain"] != DOMAIN or self.layout not in LAYOUTS
                or report["files"] != _inventory(self.root, names,
                                                  authenticated=authenticated, paths=paths)):
            raise ValueError("changed evidence inventory")
        self.groups = evidence_parquet.Groups(self.root, authenticated)
        self.owns_db = db is None
        self.db = _native.Store(authenticated[INDEX][0], readonly=True, immutable=True) if self.owns_db else db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.groups.close()
        if self.owns_db:
            self.db.close()

    @cached_property
    def _guest(self):
        # One repeated guest per reader. Key by exact verified bytes and
        # remaining budget so a changed payload or tighter limit always misses.
        return lru_cache(maxsize=1)(_unpack)

    @cached_property
    def _split(self):
        # At most 16 × (128 KiB compressed + 128 KiB decoded) plus framing.
        return lru_cache(maxsize=16)(_native.evidence_rows)

    def _block(self, number, **kwargs):
        return _read_block(self.db, self.root, number, self.layout, groups=self.groups, decode_guest=self._guest, split=self._split,
                           blocks=self.report["blocks"], shard_groups=self.report["shard_groups"], **kwargs)

    def verify(self):
        """Recompute every ordered block on the pinned installed replica."""
        pins, = self.db.execute("SELECT pins FROM evidence_session").fetchone()
        total, blocks, chain = _verify(self.db, self.root, self.layout, pins, self.report["shard_groups"],
                                       pinned=self.groups)
        if (total, blocks, chain.hex()) != (self.report["events"], self.report["blocks"], self.report["chain"]):
            raise ValueError("changed installed evidence chain")

    def envelopes(self):
        first = 1
        for i in range(1, self.report["blocks"]+1):
            rows, _ = self._block(i, first_expected=first)
            yield from rows
            first += len(rows)
        if first != self.report["events"]+1:
            raise ValueError("wrong sealed occurrence count")

    def records(self):
        for record, _, _ in self.envelopes():
            yield record

    def originals(self):
        for (key, data, _, _), guest, extra in self.envelopes():
            yield key, data, guest, extra

    def _shard_selection(self, ordinal, proposal):
        row = self.db.execute("""SELECT o.identity,o.slot,b.id,b.first_ordinal,b.records,b.payload_bytes,
                                    b.stored_bytes,b.digest,b.shard,b.group_no,b.shard_bytes
                                 FROM evidence_occurrences o JOIN evidence_blocks b ON b.id=o.block
                                 WHERE o.ordinal=? AND o.proposal=? AND o.selection IS NULL AND b.payload IS NULL""",
                              (ordinal, proposal)).fetchone()
        if not row:
            raise ValueError("wrong installed selection identity")
        identity, slot, number, first, n, length, size, digest, shard, group, shard_bytes = row
        _check_budget(n, length, size)
        if not 0 <= slot < n or first+slot != ordinal or first < 1 or first+n-1 > self.report["events"]:
            raise ValueError("wrong selection slot")
        count = _group_count(number, self.report["blocks"], self.report["shard_groups"], shard, group)
        table = self.groups.table(shard, group, count, shard_bytes, digest, n, 2*LIMIT, size,
                                  selection=True)
        if table["ordinal"][slot].as_py() != ordinal or table["identity"][slot].as_py() != identity:
            raise ValueError("wrong installed selection identity")
        raw = table["selection"][slot].as_py()
        if not raw or len(raw) > length:
            raise ValueError("missing or oversized selection")
        return raw

    def _object_selection(self, ordinal, proposal):
        row = self.db.execute("""SELECT selection FROM evidence_occurrences
                                 WHERE ordinal=? AND proposal=?""", (ordinal, proposal)).fetchone()
        if not row or row[0] is None:
            raise ValueError("wrong installed selection identity")
        (kind, value), = _native.read_evidence(self.db, [row[0]], LIMIT)
        if kind != "selection":
            raise ValueError("wrong selection object")
        return _unpack(value, LIMIT)

    def selection(self, ordinal, proposal, binding):
        """Use the binding already resolved for this donor and its exact selection."""
        if type(ordinal) is not int or not 1 <= ordinal <= self.report["events"]:
            raise ValueError("missing selection ordinal")
        if (not isinstance(binding, dict) or not isinstance(proposal, str)
                or not re.fullmatch("[0-9a-f]{64}", proposal)):
            raise ValueError("invalid installed selection")
        lookup = self._shard_selection if self.layout == "parquet" else self._object_selection
        history = _restore(json.loads(lookup(ordinal, bytes.fromhex(proposal))), binding)
        if history is not None and not isinstance(history, dict):
            raise ValueError("invalid installed selection")
        return history

    def audit(self, ordinal, *, budget=LIMIT):
        """Recover the review dependency. Publication and guest belong to full verification."""
        if type(budget) is not int or not 0 <= budget <= LIMIT:
            raise ValueError("invalid audit budget")
        if self.layout not in ("sqlite", "parquet"):
            return self.page([ordinal], budget=budget)[0][:3]
        if type(ordinal) is not int or not 1 <= ordinal <= self.report["events"]:
            raise ValueError("missing occurrence")
        row = self.db.execute("SELECT block,slot FROM evidence_occurrences WHERE ordinal=?", (ordinal,)).fetchone()
        if row is None:
            raise ValueError("missing occurrence")
        return self._block(row[0], slots=[row[1]], audit=ordinal, budget=budget)

    def page(self, ordinals, *, budget=LIMIT):
        if type(budget) is not int or not 0 <= budget <= LIMIT:
            raise ValueError("invalid page budget")
        requests = []
        for ordinal in ordinals:
            if type(ordinal) is not int or not 1 <= ordinal <= self.report["events"]:
                raise ValueError("missing occurrence")
            # Every record occupies at least one byte in the canonical export.
            if len(requests) >= min(budget, MAX_REQUESTS):
                raise ValueError("evidence page exceeds budget")
            requests.append(ordinal)
        repeats = Counter(requests)
        found = {}
        for ordinal in repeats:
            row = self.db.execute("SELECT block,slot FROM evidence_occurrences WHERE ordinal=?", (ordinal,)).fetchone()
            if row is None:
                raise ValueError("missing occurrence")
            found.setdefault(row[0], []).append((ordinal, row[1]))
        result = {}
        for block, positions in found.items():
            sizes = []
            # Bind the requested ordinals to this block before looking up
            # projections by slot. A corrupted slot can name another valid row.
            first = positions[0][0] - positions[0][1]
            if any(first + slot != ordinal for ordinal, slot in positions):
                raise ValueError("inconsistent page slots")
            records, _ = self._block(block, first_expected=first, slots=[p[1] for p in positions], sizes=sizes)
            for (ordinal, _), (record, _, _), size in zip(positions, records, sizes, strict=True):
                budget -= size * repeats[ordinal]
                if budget < 0:
                    raise ValueError("evidence page exceeds budget")
                result[ordinal] = record
        return [result[n] for n in requests]


def copy_verified(source, destination, digest):
    """Move the sealed dependency closure to an independently readable copy."""
    source, destination = Path(source).absolute(), Path(destination).absolute()
    if (destination.resolve() != destination or source.resolve() != source or
            destination.is_relative_to(source) or source.is_relative_to(destination)):
        raise ValueError("invalid copy destination")
    with locked_directory(destination.parent), Reader(source, digest) as reader:
        if destination.exists():
            with Reader(destination, digest):
                return
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            private = Path(tmp)
            for name in (*reader.report["files"], SEAL):
                with (source/name).open("rb") as src, (private/name).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
            state.fsync_directory(private)
            with Reader(private, digest):
                pass
            private.rename(destination)
            state.fsync_directory(destination.parent)
