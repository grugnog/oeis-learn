"""Direct, disposable evidence stores for sizing and recovery checks.

These copies preserve the input to ordered publication. Only an explicitly
approved training release can use an installed publication for learning.
"""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import zlib

from . import _native, archive_reader, compact, evidence, migration, migration_stage, publication, state
from .migration_capacity import Guard, write_budget
from .migration_checks import Checker
from .migration_io import Progress, locked_directory, write_marker
from .tested import encode

DOMAIN = "ordered-evidence/v3"
LAYOUTS = ("inline", "shared", "sqlite", "parquet")
INDEX = "index.sqlite"
SEAL = "inventory.json"
LIMIT = 8 << 20


def _wire(binding):
    module = binding["executable"]
    return (bytes(module["wasm"]), encode(dict(binding, executable={k: v for k, v in module.items() if k != "wasm"})))


def _factor(item, binding):
    """Keep presence explicit. Missing, null and unequal programs remain distinct."""
    if not isinstance(item, dict):
        return item, []
    fields = item.copy()
    names = []
    for name in ("original", "proposed", "selected"):
        if name in fields and encode(fields[name]) == encode(binding):
            names.append(name)
            del fields[name]
    return fields, names


def _restore(pair, binding):
    fields, names = pair
    return dict(fields, **dict.fromkeys(names, binding)) if names else fields


def _pack(value):
    if len(value) >= 256:
        packed = zlib.compress(value, 1)
        if len(packed) < len(value):
            return b"z" + packed
    return b"r" + value


def _unpack(value, budget):
    if value[:1] == b"z":
        return _native.expand_reply(value[1:], budget)
    if value[:1] != b"r" or len(value)-1 > budget:
        raise ValueError("invalid evidence object or budget")
    return value[1:]


def _advance(chain, record, extra):
    return sha256(chain + encode([record, extra])).digest()


def _split(record, guest, extra, layout):
    """Retain the exact source envelope even if it has fields unknown to the current evaluator."""
    key, original, result, prepared = record
    data = original.copy()
    binding = data.pop("binding")
    wasm, meta = _wire(binding)
    qualification = data.pop("qualification").copy()
    positions = encode(qualification.pop("checked_indices"))
    if layout != "inline":
        positions = _native.pack_positions(positions)
    history = data.pop("history")
    prompt = data.pop("prompt")
    envelope = json.loads(extra)
    if encode(envelope).decode() == extra:
        names = [k for k in ("origin", "attempt", "model_version") if k in envelope and k in data
                 and encode(envelope[k]) == encode(data[k])]
        for k in names:
            del envelope[k]
        extra = [envelope, names]
    shared = dict(wasm=wasm, guest=guest, binding=meta, layout=positions, qualification=encode(qualification),
                  selection=encode(_factor(history, binding)), prompt=encode(prompt), proof=encode(result))
    if "origin" in data:
        shared["origin"] = encode(data.pop("origin"))
    if prepared is not None:
        batch, proposal = prepared
        body = batch.copy()
        if encode(body.pop("binding")) != encode(binding):
            raise ValueError("changed publication binding")
        offer, = body.pop("proposals")
        offer = offer.copy()
        if proposal != offer["id"] or offer["rng_ref"] != key[0]:
            raise ValueError("changed attestation owner")
        if offer.pop("run") != f"reattest/{key[0]}/{offer['prompt']['entry']}":
            raise ValueError("invalid attestation run identity")
        del offer["id"], offer["rng_ref"], body["seal"], body["evaluation"]
        if "rewrite" in offer:
            offer["rewrite"] = _factor(offer["rewrite"], binding)
        shared["publication"] = encode(body)
        shared["proposal"] = encode(offer)
    inline = {}
    if layout == "inline":
        for field in ("layout", "qualification", "selection", "prompt", "origin", "proposal", "publication"):
            if field in shared:
                inline[field] = json.loads(shared.pop(field))
    elif layout in ("sqlite", "parquet"):
        shared = {k: _pack(v) for k, v in shared.items()}
    return shared, [list(key), data, extra, inline]


def _join(row, objects, proposal, evaluation):
    key, data, extra, inline, refs = row

    def raw(kind):
        if kind in inline:
            return encode(inline[kind])
        name, payload = objects[refs[kind]]
        if name != kind:
            raise ValueError("wrong evidence type")
        return payload

    binding = json.loads(raw("binding"))
    binding["executable"]["wasm"] = list(raw("wasm"))
    check = json.loads(raw("qualification"))
    check["checked_indices"] = (inline["layout"] if "layout" in inline else
                                json.loads(_native.unpack_positions(raw("layout"))))
    data = dict(data, binding=binding, qualification=check, prompt=json.loads(raw("prompt")),
                history=_restore(json.loads(raw("selection")), binding))
    decision = json.loads(raw("proof"))
    prepared = None
    if "origin" in refs or "origin" in inline:
        data["origin"] = json.loads(raw("origin"))
    if proposal is not None:
        offer = json.loads(raw("proposal"))
        offer.update(id=proposal.hex(), run=f"reattest/{key[0]}/{offer['prompt']['entry']}", rng_ref=key[0])
        if "rewrite" in offer:
            offer["rewrite"] = _restore(offer["rewrite"], binding)
        batch = dict(json.loads(raw("publication")), evaluation=evaluation.hex(), proposals=[offer], binding=binding)
        batch["seal"] = evidence.receipt_key("publication/v1", encode(batch))
        prepared = batch, offer["id"]
    if isinstance(extra, list):
        envelope, names = extra
        extra = encode(dict(envelope, **{k: data[k] for k in names})).decode()
    guest = raw("guest")
    if sha256(guest).hexdigest() != data["guest_sha256"]:
        raise ValueError("changed guest")
    return (tuple(key), data, decision, prepared), guest, extra


def _projection(record, refs):
    (identity, generation, entry, representative), data, result, prepared = record
    if (prepared is None) != (result["status"] != "reusable"):
        raise ValueError("missing attestation")
    return (bytes.fromhex(identity), generation, entry, representative, result["status"], result["reason"],
            result["prefix"], data["qualification"]["matched"], refs["binding"], refs["proof"],
            bytes.fromhex(prepared[1]) if prepared else None,
            bytes.fromhex(prepared[0]["evaluation"]) if prepared else None)


def _segment(number):
    return f"events-{number:016d}.parquet"


def _parquet_block(block, first, rows):
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.table(dict(ordinal=range(first, first+len(rows)),
                          generation=[r[0][1] for r in rows],
                          identity=pa.array([bytes.fromhex(r[0][0]) for r in rows], type=pa.binary(32)),
                          detail=[encode(r[1:]) for r in rows],
                          entry=[r[0][2] for r in rows], representative=[r[0][3] for r in rows]))
    pq.write_table(table, block, compression="zstd", row_group_size=len(rows), write_page_checksum=True)


def _decode_segment(raw, first, count):
    import pyarrow as pa
    import pyarrow.parquet as pq

    image = pq.ParquetFile(pa.BufferReader(raw), page_checksum_verification=True)
    if image.num_row_groups != 1 or image.metadata.num_rows != count:
        raise ValueError("inconsistent row group")
    table = image.read_row_group(0, use_threads=False)
    result = []
    for ordinal, entry in enumerate(table.to_pylist(), first):
        if entry["ordinal"] != ordinal:
            raise ValueError("wrong segment ordinal")
        key = [entry["identity"].hex(), entry["generation"], entry["entry"], entry["representative"]]
        result.append([key, *json.loads(entry["detail"])])
    return result


def _commit(db, root, layout, number, first, chain, records, fault):
    """A segment becomes visible only when the SQLite transaction commits."""
    with compact.publication_transaction(db):
        rows, index = [], []
        for slot, (record, guest, extra) in enumerate(records):
            shared, item = _split(record, guest, extra, layout)
            refs = dict(zip(shared, _native.intern_evidence(db, list(shared.items())), strict=True))
            rows.append([*item, refs])
            values = _projection(record, refs)
            index.append((first+slot, *values[:8], number, slot, *values[8:]))
            chain = _advance(chain, record, extra)
        raw = encode(rows)
        if len(raw) > LIMIT:
            raise ValueError("encoded block exceeds budget")
        if layout != "parquet":
            payload = zlib.compress(raw, 1) if layout == "sqlite" else raw
            digest, size = sha256(payload).digest(), len(payload)
        else:
            payload = None
            name = root / _segment(number)
            # This name is private, unreferenced and locked until the SQLite commit.
            tmp = root / ".segment.tmp"
            with tmp.open("xb") as part:
                _parquet_block(part, first, rows)
                part.flush()
                fault("before_sync")
                os.fsync(part.fileno())
            digest, size = bytes.fromhex(state.RecoveryPoints.digest(tmp)), tmp.stat().st_size
            # An interrupted private stage may contain an uncommitted file for this number.
            os.replace(tmp, name)
            state.fsync_directory(root)
            fault("renamed")
        db.execute("INSERT INTO evidence_blocks VALUES (?,?,?,?,?,?,?,?)",
                   (number, first, len(records), len(raw), size, digest, chain, payload))
        db.executemany("INSERT INTO evidence_occurrences VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", index)
        fault("indexed")
    fault("committed")
    return chain


def _read_block(db, root, number, layout, *, first_expected=None, slots=None):
    row = db.execute("""SELECT first_ordinal,records,payload_bytes,stored_bytes,digest,chain,
                               CASE WHEN length(payload)<=? THEN payload END, length(payload)
                        FROM evidence_blocks WHERE id=?""", (2*LIMIT, number)).fetchone()
    if not row:
        raise ValueError("missing evidence block")
    first, n, length, size, digest, chain, payload, stored = row
    if first_expected is not None and first != first_expected:
        raise ValueError("wrong first ordinal")
    if (stored is None) != (layout == "parquet"):
        raise ValueError("wrong block location")
    if not 0 < length <= LIMIT or not 0 < n <= LIMIT or not 0 < size <= 2*LIMIT:
        raise ValueError("invalid block budget")
    if layout == "parquet":
        part = root / _segment(number)
        if payload is not None or part.is_symlink() or not part.is_file() or part.stat().st_size != size:
            raise ValueError("missing or substituted segment")
        payload = part.read_bytes()
    if payload is None or len(payload) != size or sha256(payload).digest() != digest:
        raise ValueError("changed block digest")
    if layout != "parquet":
        raw = _native.expand_reply(payload, length) if layout == "sqlite" else payload
        rows = json.loads(raw)
    else:
        rows = _decode_segment(payload, first, n)
        raw = encode(rows)
    if len(rows) != n or len(raw) != length:
        raise ValueError("changed evidence length")
    if slots is None:
        slots = range(n)
    if any(i < 0 or i >= n for i in slots):
        raise ValueError("wrong evidence slot")
    keys = sorted({ref for i in slots for ref in rows[i][-1].values()})
    objects = {}
    left = LIMIT
    for key, (kind, value) in zip(keys, _native.read_evidence(db, keys, LIMIT), strict=True):
        if layout in ("parquet", "sqlite"):
            value = _unpack(value, left)
        left -= len(value)
        objects[key] = kind, value
    entries = db.execute("""SELECT ordinal,identity,generation,entry,representative,status,reason,prefix,matched,
                         binding,proof,proposal,evaluation,slot FROM evidence_occurrences
                         WHERE ordinal BETWEEN ? AND ? AND block=? ORDER BY ordinal""",
                         (first, first+n-1, number)).fetchall()
    if len(entries) != n:
        raise ValueError("missing indexed occurrence")
    result = []
    left = LIMIT
    for i in slots:
        item, entry = rows[i], entries[i]
        record, guest, extra = _join(item, objects, entry[11], entry[12])
        if (first+i, *_projection(record, item[-1]), i) != entry:
            raise ValueError("changed evidence projection")
        left -= len(encode(record)) + len(extra.encode())
        if left < 0:
            raise ValueError("evidence block exceeds decoded budget")
        result.append((record, guest, extra))
    return result, chain


def _validate(record, target):
    (identity, _, entry, _), data, _, prepared = record
    if prepared:
        batch, proposal = prepared
        offer, = batch["proposals"]
        if (data["revoked"] or batch["binding"] != data["binding"] or offer["id"] != proposal
                or offer["rng_ref"] != identity or list(batch["checks"]) != [entry] or offer["solver"] != "reattest"):
            raise ValueError("invalid prepared attestation")
        publication._validate(batch, target.publisher.snapshot, target.publisher.epoch)


def _verify(db, root, layout, pins, *, inputs=None, target=None):
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise ValueError("broken evidence references")
    chain = sha256(pins).digest()
    total = 0
    count, = db.execute("SELECT count(*) FROM evidence_blocks").fetchone()
    for number in range(1, count+1):
        records, expected = _read_block(db, root, number, layout, first_expected=total+1)
        for record, guest, extra in records:
            if inputs is not None:
                task, original, envelope = next(inputs, (None, None, None))
                if original != guest or extra != envelope or encode(task[:2]) != encode(record[:2]):
                    raise ValueError("source and committed event disagree")
                _validate(record, target)
            chain = _advance(chain, record, extra)
            total += 1
        if chain != expected:
            raise ValueError("changed committed range")
    if db.execute("SELECT count(*),coalesce(max(ordinal),0) FROM evidence_occurrences").fetchone() != (total, total):
        raise ValueError("missing committed ordinal")
    return total, count, chain


def _inventory(root, names):
    files = {}
    for name in names:
        path = root / name
        if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError("invalid inventory component")
        files[name] = [path.stat().st_size, state.RecoveryPoints.digest(path)]
    return files


def _paths(layout, count):
    yield INDEX
    if layout == "parquet":
        for i in range(1, count+1):
            yield _segment(i)


def _inputs(source, target):
    current = bytes(_native.guest_bytes())
    pages = _native.MigrationReader(source.db, source.receipt["generation"], source.receipt["catalog_revision"],
                                    source.bundle["admission_order"])
    try:
        for event, extra in migration._legacy_records(source, pages, 128):
            yield migration._task(event, target, current), event[2], extra
    except (KeyboardInterrupt, InterruptedError):
        pages.cancel()
        raise


def _build(db, root, source, target, pins, layout, rows, fault, resume, progress):
    if not resume:
        with compact.publication_transaction(db):
            _native.create_evidence_store(db)
            db.execute("INSERT INTO evidence_session VALUES(1,?,?,?,0)", (DOMAIN, pins, layout))
    elif (not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='evidence_session'").fetchone()
          or db.execute("SELECT domain,pins,layout FROM evidence_session").fetchone() != (DOMAIN, pins, layout)):
        raise ValueError("changed evidence pins")
    tasks = _inputs(source, target)
    expected, = source.db.execute("SELECT count(*) FROM clean_events").fetchone()
    progress.begin("checking_committed_blocks")
    committed, number, chain = _verify(db, root, layout, pins, inputs=tasks, target=target)
    if layout == "parquet" and resume:
        # Only an unsealed, authenticated private stage can own this scratch name.
        (root / ".segment.tmp").unlink(missing_ok=True)
    checker = Checker(target.index, target.snapshot, target.configuration["policy"], target.publisher.epoch,
                      source.receipt["model_version"], target.worker.verifier.reader, source.previous)
    progress.begin("preparing_evidence", events=committed)
    batch, size = [], 0
    timings = Counter()

    def flush():
        nonlocal committed, number, chain, size
        number += 1
        progress.check("evidence_chunk", write_budget(size, len(batch)))
        chain = _commit(db, root, layout, number, committed+1, chain, batch, fault)
        committed += len(batch)
        progress.update(committed, expected)
        batch.clear()
        size = 0

    for task, guest, extra in tasks:
        key, result, prepared = checker.check(task, timings)
        record = key, task[1], result, prepared
        _validate(record, target)
        needed = len(encode(record)) + len(extra.encode())
        if needed > LIMIT:
            raise ValueError("record exceeds evidence block budget")
        if batch and (len(batch) == rows or size+needed > LIMIT):
            flush()
        batch.append((record, guest, extra))
        size += needed
        if len(batch) == rows:
            flush()
    if batch:
        flush()
    progress.begin("verifying_evidence", events=committed)
    if committed != expected or _verify(db, root, layout, pins) != (committed, number, chain):
        raise ValueError("unreconciled evidence")
    db.execute("UPDATE evidence_session SET completed=1")
    return dict(domain=DOMAIN, layout=layout, events=committed, blocks=number, chain=chain.hex(),
                pins=sha256(pins).hexdigest(), classification=dict(db.execute(
                    "SELECT status,count(*) FROM evidence_occurrences GROUP BY status")))


def prepare(old, catalog, directory, *, layout, rows=128, resume=False, progress=None, fault=lambda point: None):
    """Write a private comparison copy, without publishing a training checkpoint."""
    progress = progress or Progress()
    progress.begin("authenticating_format6")
    root = Path(directory).absolute()
    old, catalog = Path(old).resolve(), Path(catalog).resolve()
    if (root.resolve() != root or layout not in LAYOUTS or type(rows) is not int or rows < 1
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
                               layout=layout, rows=rows, budget=LIMIT))
            with archive_reader.native_source(source) as native, closing(_native.Store(root / INDEX)) as db:
                report = _build(db, root, native, target, pins, layout, rows, fault, resume, progress)
                rechecked = migration_stage.pins(native, catalog, Progress())
        if catalogs != rechecked or any(
                state.RecoveryPoints.digest(old/name) != digest for name, digest in source.assets.items()):
            raise ValueError("changed source during evidence import")
        report["files"] = _inventory(root, _paths(layout, report["blocks"]))
        progress.check("sealing_evidence", len(encode(report)))
        marker = root / ".inventory.tmp"
        if resume:
            marker.unlink(missing_ok=True)
        write_marker(marker, report)
        fault("before_seal")
        os.replace(marker, root / SEAL)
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
        report = self.report = json.loads(raw)
        self.layout = report["layout"]
        if (report["domain"] != DOMAIN or self.layout not in LAYOUTS
                or report["files"] != _inventory(self.root, _paths(self.layout, report["blocks"]))):
            raise ValueError("changed evidence inventory")
        self.db = _native.Store(self.root / INDEX, readonly=True, immutable=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def _stream(self):
        first = 1
        for i in range(1, self.report["blocks"]+1):
            rows, _ = _read_block(self.db, self.root, i, self.layout, first_expected=first)
            yield from rows
            first += len(rows)
        if first != self.report["events"]+1:
            raise ValueError("wrong sealed occurrence count")

    def records(self):
        for record, _, _ in self._stream():
            yield record

    def originals(self):
        for (key, data, _, _), guest, extra in self._stream():
            yield key, data, guest, extra

    def page(self, ordinals, *, budget=LIMIT):
        if type(budget) is not int or budget < 0:
            raise ValueError("invalid page budget")
        requests = []
        for ordinal in ordinals:
            if type(ordinal) is not int or not 1 <= ordinal <= self.report["events"]:
                raise ValueError("missing occurrence")
            # Every record occupies at least one byte in the canonical export.
            if len(requests) >= budget:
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
            records, _ = _read_block(self.db, self.root, block, self.layout, slots=[p[1] for p in positions])
            for (ordinal, _), (record, _, _) in zip(positions, records, strict=True):
                budget -= len(encode(record)) * repeats[ordinal]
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
