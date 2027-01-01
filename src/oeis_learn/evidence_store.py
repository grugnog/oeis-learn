"""Ordered Parquet evidence and the publication's SQLite index."""

from collections import Counter, deque
from contextlib import closing
from functools import cached_property, lru_cache
from itertools import chain as sequence, islice
from hashlib import sha256
import json
import re

from . import _native, checkpoint_files, compact, evidence, evidence_parquet, migration
from .evidence_records import DOMAIN, MAX_GROUPS, MAX_ROWS, Occurrence
from .migration_capacity import live_count, write_budget
from .migration_checks import Request, budget_error, ordered
from .tested import encode

SHARD_GROUPS = MAX_GROUPS
MAX_REQUESTS = 4096
LAYOUT = "parquet"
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


def _split(record, guest, extra, *, lengths):
    """Retain the exact source envelope even if it has fields unknown to the current evaluator."""
    key, original, result, prepared = record
    data = original.copy()
    binding = data.pop("binding")
    wasm, meta = _wire(binding)
    qualification = data.pop("qualification").copy()
    # Current checks carry sealed coverage. A missing position list and
    # an explicit empty checked position list have different meanings.
    positions = {}
    if "checked_indices" in qualification:
        raw = encode(qualification.pop("checked_indices"))
        positions["layout"] = _native.pack_positions(raw)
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
                  prompt=encode(prompt), proof=record.proof)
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
        # Detach just the nested maps whose values may be factored out.
        body["checks"] = {**body["checks"], key[2]: body["checks"][key[2]].copy()}
        body["prompts"] = body["prompts"].copy()
        offer["prompt"] = offer["prompt"].copy()
        evidence_parquet.factor(detail, key[2], prompt, result)
    lengths.update((k, len(v)) for k, v in shared.items())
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

    binding = json.loads(raw("binding"))
    binding["executable"]["wasm"] = list(raw("wasm"))
    check = json.loads(raw("qualification"))
    if "layout" in refs:
        check["checked_indices"] = _positions(raw("layout"))
    data = dict(data, binding=binding, qualification=check, prompt=json.loads(raw("prompt")),
                history=_restore(inline["selection"], binding))
    decision = json.loads(raw("proof"))
    prepared = None
    if "origin" in inline:
        data["origin"] = inline["origin"]
    if audit:
        return tuple(key), data, decision
    if proposal is not None:
        if isinstance(inline.get("proposal"), list):
            evidence_parquet.expand(inline, key[2], data["prompt"], decision)
        offer = inline["proposal"]
        owner = data.get("comparison_owner", key[0])
        offer.update(id=proposal.hex(), run=f"reattest/{owner}/{offer['prompt']['entry']}", rng_ref=owner)
        if "rewrite" in offer:
            offer["rewrite"] = _restore(offer["rewrite"], binding)
        batch = dict(inline["publication"], evaluation=evaluation.hex(), proposals=[offer], binding=binding)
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
            proposal, evaluation, None)


def _commit(db, root, number, first, groups, fault, *, shard, sink, files):
    """Publish one durable shard, its postings and its cut in one transaction."""
    blocks = []
    with compact.publication_transaction(db):
        with evidence_parquet.writer(root, shard, fault, budget=2*LIMIT, files=files) as append:
            for group, (records, chain) in enumerate(groups):
                validate_geometry(len(records), group+1)
                rows, index, charged = [], [], set()
                packed = decoded = 0
                for slot, (record, guest, extra) in enumerate(records):
                    lengths = {}
                    shared, item = _split(record, guest, extra, lengths=lengths)
                    refs = dict(zip(shared, _native.intern_evidence(db, list(shared.items())), strict=True))
                    for kind, ref in refs.items():
                        if ref not in charged:
                            charged.add(ref)
                            packed += len(shared[kind])
                            decoded += lengths[kind]
                    if max(packed, decoded) > LIMIT:
                        raise ValueError("evidence objects exceed group budget")
                    rows.append([*item, refs])
                    index.append(Occurrence.projected(first+slot, number, slot, _projection(record, refs)))
                sink.publish_group(records, {row[0][0]: row[-1]["proof"] for row in rows}, index)
                size, length = append(rows, index)
                _check_budget(len(rows), length, size)
                blocks.append(((number, first, len(rows), length, size), chain))
                first += len(rows)
                number += 1
        # Authenticate the synced file before advancing the SQL cut.
        path = root/evidence_parquet.name(shard)
        digest = bytes.fromhex(checkpoint_files.digest(path))
        shard_bytes = path.stat().st_size
        for group, (info, end) in enumerate(blocks):
            db.execute("INSERT INTO evidence_blocks VALUES (?,?,?,?,?,?,?,NULL,?,?,?)",
                       (*info, digest, end, shard, group, shard_bytes))
        sink.commit(first-1, chain)
        fault("indexed")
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


def _read_block(db, groups, number, *, shard_groups, blocks, first_expected=None, slots=None,
                decode_guest=None, sizes=None, audit=None, budget=LIMIT, prior_chain=None, inputs=None):
    row = db.execute("""SELECT first_ordinal,records,payload_bytes,stored_bytes,digest,chain,
                               shard,group_no,shard_bytes FROM evidence_blocks
                        WHERE id=? AND payload IS NULL""", (number,)).fetchone()
    if not row:
        raise ValueError("missing evidence block or wrong block location")
    first, n, length, size, digest, chain, shard, group, shard_bytes = row
    if first_expected is not None and first != first_expected:
        raise ValueError("wrong first ordinal")
    _check_budget(n, length, size)
    full = slots is None
    if full:
        slots = range(n)
    if not 1 <= len(slots) <= n or any(i < 0 or i >= n for i in slots):
        raise ValueError("wrong evidence slot")
    point = not full and len(slots) == 1
    if audit is not None and (not point or first+slots[0] != audit):
        raise ValueError("wrong evidence projection")
    lo, hi = (first+slots[0],)*2 if point else (first, first+n-1)
    entries = [Occurrence(*row) for row in db.execute("""
        SELECT ordinal,identity,generation,entry,representative,status,reason,prefix,matched,
               block,slot,binding,proof,proposal,evaluation,selection FROM evidence_occurrences
        WHERE ordinal BETWEEN +? AND +? AND block=+? ORDER BY ordinal""", (lo, hi, number))]
    if len(entries) != hi-lo+1:
        raise ValueError("missing indexed occurrence")
    count = _group_count(number, blocks, shard_groups, shard, group)
    rows = groups.read(shard, group, count, shard_bytes, digest, n, entries, slots, 2*LIMIT, size,
                       review=audit is not None)
    if audit is not None and len(encode(rows)) > length:
        raise ValueError("oversized review projection")
    if full and len(encode(rows)) != length:
        raise ValueError("changed evidence length")
    keys = sorted({ref for row in rows for ref in row[-1].values()})
    objects = {}
    left = LIMIT
    for key, (kind, value) in zip(keys, _native.read_evidence(db, keys, LIMIT), strict=True):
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
                raise ValueError(f"source and committed event disagree at occurrence {first+i}")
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


def _verify(db, groups, pins, shard_groups, *, inputs=None, sink=None):
    if db.execute("SELECT domain,pins,layout FROM evidence_session").fetchone() != (DOMAIN, pins, LAYOUT):
        raise ValueError("changed evidence pins")
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise ValueError("broken evidence references")
    chain = sha256(pins).digest()
    total = 0
    count, = db.execute("SELECT count(*) FROM evidence_blocks").fetchone()
    for number in range(1, count+1):
        records, chain = _read_block(db, groups, number, first_expected=total+1, prior_chain=chain,
                                     shard_groups=shard_groups, blocks=count, inputs=inputs)
        if sink is not None:
            sink.recover(records, total+1)
        total += len(records)
        if sink is not None and (number % shard_groups == 0 or number == count):
            sink.check_boundary(total, chain)
    if (db.execute("SELECT count(*) FROM audit_events").fetchone() != (total,)
            or db.execute("SELECT coalesce(max(ordinal),0) FROM audit_events").fetchone() != (total,)):
        raise ValueError("missing committed ordinal")
    return total, count, chain


def _inventory(root, names, *, authenticated, paths=None):
    files = {}
    for name in names:
        path = paths[name] if paths is not None else root/name
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError("invalid inventory component")
        stat = path.stat()
        files[name] = [stat.st_size, checkpoint_files.digest(path)]
        authenticated[name] = (path, files[name][1], evidence_parquet.stamp(stat))
    return files


def _paths(count):
    for i in range(1, count+1):
        yield evidence_parquet.name(i)


def _inputs(source, target):
    current = bytes(_native.guest_bytes())
    for event in migration._active_events(source):
        yield migration._task(event, target, current), event[2], "{}"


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


def _groups(records, rows, progress, chain):
    validate_geometry(rows, 1)
    batch, size, guests = [], 0, set()
    for record, guest, extra in records:
        encoded = record.slices()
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


def _build(db, root, source, target, pins, rows, shard_groups, fault, resume, progress,
           *, sink, workers, files):
    validate_geometry(rows, shard_groups)
    imported = source.evidence.report["events"] if source.evidence is not None else 0
    expected = imported + live_count(source)
    progress.begin("checking_committed_blocks")
    tasks = _inputs(source, target)
    with closing(evidence_parquet.Groups(root)) as groups:
        committed, number, chain = _verify(db, groups, pins, shard_groups, inputs=tasks, sink=sink)
    sink.validate_cut(committed)
    progress.scratch_shards, = db.execute(
        "SELECT coalesce(sum(shard_bytes),0) FROM evidence_blocks WHERE group_no=0").fetchone()
    if committed != expected and db.execute("SELECT completed FROM evidence_session").fetchone() != (0,):
        raise ValueError("changed evidence completion state")
    if resume:
        # A synced file may have been published before the SQL rollback. Only
        # the writer of the next uncommitted shard can have left these files.
        name = evidence_parquet.name(number//shard_groups+1)
        if number % shard_groups == 0 and committed < expected:
            files.unlink(root/".segment.tmp", name)
            files.unlink(root/name, name)
        if (root/".segment.tmp").exists():
            raise ValueError("unexpected private segment outside committed range")

    def mix():
        return dict(prefix_pairs=sink.totals.pairs, reusable=sink.totals.statuses["reusable"])

    progress.committed = committed
    progress.begin("preparing_evidence", events=committed, workers=workers, last_committed_ordinal=committed, **mix())
    with closing(_checked(tasks, source, target, workers, progress)) as checked:
        batches = _groups(checked, rows, progress, chain)
        for batch in batches:
            if number % shard_groups:
                raise ValueError("incomplete committed shard")
            chunk = sequence((batch,), islice(batches, shard_groups-1))
            number, committed, chain = _commit(db, root, number+1, committed+1, chunk, fault,
                                               shard=number//shard_groups+1, sink=sink, files=files)
            progress.update(committed, expected, last_committed_ordinal=committed, **mix())
            fault("acknowledged")
    progress.begin("verifying_evidence", events=committed)
    # The coordinator independently verifies the closed image before sealing.
    if committed != expected:
        raise ValueError("unreconciled evidence")
    db.execute("UPDATE evidence_session SET completed=1")
    return dict(domain=DOMAIN, layout=LAYOUT, events=committed, blocks=number, chain=chain.hex(),
                shards=(number+shard_groups-1)//shard_groups, shard_groups=shard_groups,
                pins=sha256(pins).hexdigest(), classification=dict(sink.totals.statuses))


class Reader:
    """Read authenticated shards through the active work image's SQLite connection."""

    @classmethod
    def embedded(cls, db, root, report, paths):
        if report["domain"] != DOMAIN or report["layout"] != LAYOUT:
            raise ValueError("changed evidence inventory domain or layout")
        width = report["shard_groups"]
        validate_geometry(1, width)
        events, blocks, shards = report["events"], report["blocks"], report["shards"]
        if (any(type(n) is not int or n < 0 for n in (events, blocks, shards))
                or not blocks <= events <= blocks * MAX_ROWS or shards != (blocks+width-1)//width
                or len(report["files"]) != shards):
            raise ValueError("changed evidence inventory geometry")
        evidence_parquet.backend()
        authenticated = {}
        if report["files"] != _inventory(root, _paths(shards), authenticated=authenticated, paths=paths):
            raise ValueError("changed evidence inventory")
        return cls._authenticated(db, root, report, authenticated)

    @classmethod
    def bind(cls, db, source):
        return cls._authenticated(db, source.root, source.report, source.groups.files)

    @classmethod
    def _authenticated(cls, db, root, report, files):
        reader = cls.__new__(cls)
        reader.db, reader.root, reader.report = db, root, report
        reader.groups = evidence_parquet.Groups(root, files)
        return reader

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.groups.close()

    @cached_property
    def _guest(self):
        # One repeated guest per reader. Key by exact verified bytes and
        # remaining budget so a changed payload or tighter limit always misses.
        return lru_cache(maxsize=1)(_unpack)

    def _block(self, number, **kwargs):
        return _read_block(self.db, self.groups, number, decode_guest=self._guest,
                           blocks=self.report["blocks"], shard_groups=self.report["shard_groups"], **kwargs)

    def verify(self):
        """Recompute every ordered block on the pinned installed replica."""
        pins, = self.db.execute("SELECT pins FROM evidence_session").fetchone()
        if sha256(pins).hexdigest() != self.report["pins"]:
            raise ValueError("changed evidence pins")
        total, blocks, chain = _verify(self.db, self.groups, pins, self.report["shard_groups"])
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

    def selection(self, ordinal, proposal, binding):
        """Use the binding already resolved for this donor and its exact selection."""
        if type(ordinal) is not int or not 1 <= ordinal <= self.report["events"]:
            raise ValueError("missing selection ordinal")
        if (not isinstance(binding, dict) or not isinstance(proposal, str)
                or not re.fullmatch("[0-9a-f]{64}", proposal)):
            raise ValueError("invalid installed selection")
        history = _restore(json.loads(self._shard_selection(ordinal, bytes.fromhex(proposal))), binding)
        if history is not None and not isinstance(history, dict):
            raise ValueError("invalid installed selection")
        return history

    def audit(self, ordinal, *, budget=LIMIT):
        """Recover the review dependency. Publication and guest belong to full verification."""
        if type(budget) is not int or not 0 <= budget <= LIMIT:
            raise ValueError("invalid audit budget")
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
