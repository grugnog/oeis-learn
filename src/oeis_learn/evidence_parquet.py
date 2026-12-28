"""Optional columnar storage for ordered evidence. A shard is one durable commit."""

from collections import OrderedDict
from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from stat import S_ISREG

from . import _native, state
from .evidence_records import COLUMNS, MAX_GROUPS, MAX_ROWS, REFS
from .tested import encode

OPEN_SHARDS = 8
REVIEW_BYTES = 4 << 20
SELECTION_BYTES = 4 << 20
SELECTION_GROUPS = 32
EXPORT_ONLY = ("extra", "guest", "publication", "proposal")


class BackendUnavailable(ImportError):
    """An environment failure must never trigger fallback to an older save."""


def backend():
    message = "Parquet evidence requires pyarrow==27.0.0. Install oeis-learn[storage] or rebuild the workstation image."
    try:
        import pyarrow
        import pyarrow.parquet
    except (OSError, ImportError) as error:
        raise BackendUnavailable(message) from error
    if pyarrow.__version__ != "27.0.0" or not pyarrow.Codec.is_available("zstd"):
        raise BackendUnavailable(message)
    return pyarrow


def require_for(root):
    """Check before the first writer or scratch cleanup gets a chance to run."""
    from pathlib import Path
    root = Path(root)
    if (root/"migration.json").is_file():
        if json.loads((root/"migration.json").read_bytes()).get("storage", {}).get("layout") == "parquet":
            backend()


def name(number):
    return f"events-{number:016d}.parquet"


def _aliases(detail, entry, prompt, proof):
    body, offer = detail["publication"], detail["proposal"]
    check = body["checks"][entry]
    yield "proposal", {
        "origin": (offer, "origin", detail, "origin"),
        "terms": (offer["prompt"], "terms", {"terms": prompt}, "terms"),
    }
    yield "publication", {
        "terms": (body["prompts"], entry, {"terms": prompt}, "terms"),
        "coverage": (check, "coverage", proof, "coverage"),
        "source": (check, "source_id", proof.get("coverage") or {}, "source_id"),
    }


def factor(detail, entry, prompt, proof):
    """Point into the row's verified facts only when the complete encoding agrees."""
    for column, aliases in _aliases(detail, entry, prompt, proof):
        names = []
        for name, (fields, key, source, ref) in aliases.items():
            if key in fields and ref in source and encode(fields[key]) == encode(source[ref]):
                del fields[key]
                names.append(name)
        detail[column] = [detail[column], names]


def expand(detail, entry, prompt, proof):
    references = {}
    for key in ("proposal", "publication"):
        detail[key], references[key] = detail[key]
    for column, aliases in _aliases(detail, entry, prompt, proof):
        for name in references[column]:
            if name not in aliases:
                raise ValueError("invalid publication alias")
            fields, key, source, ref = aliases[name]
            if key in fields or ref not in source:
                raise ValueError("conflicting publication alias")
            fields[key] = source[ref]


def _schema():
    pa = backend()

    return pa.schema([
        ("ordinal", pa.int64()), ("identity", pa.binary(32)), ("entry", pa.string()),
        ("generation", pa.int64()), ("representative", pa.int8()),
        ("status", pa.string()), ("reason", pa.string()), ("prefix", pa.int64()), ("matched", pa.int64()),
        ("rule", pa.string()), ("guest_sha256", pa.binary(32)), ("revoked", pa.bool_()),
        ("attempt", pa.int64()), ("model_version", pa.int64()),
        ("extra", pa.binary()), ("exceptions", pa.binary()),
        *((key, pa.binary()) for key in COLUMNS),
        *((key, pa.int64()) for key in REFS),
    ])


def _columnar(row, projection):
    _, data, extra, detail, refs = row
    ordinal, identity, generation, entry, representative = projection.key
    status, reason, prefix, matched, _, _ = projection.decision
    fields = data.copy()
    out = dict(ordinal=ordinal, identity=identity, generation=generation, entry=entry,
               representative=representative, status=status, reason=reason, prefix=prefix, matched=matched,
               guest_sha256=bytes.fromhex(fields.pop("guest_sha256")), extra=encode(extra), **refs)
    # Keep nulls, nonstandard values and unknown fields distinct from missing fields.
    for key, kind in (("rule", str), ("revoked", bool), ("attempt", int), ("model_version", int)):
        value = fields.get(key)
        if type(value) is kind and (kind is not int or -(1 << 63) <= value < 1 << 63):
            out[key] = fields.pop(key)
    if fields:
        out["exceptions"] = encode(fields)
    for key, value in detail.items():
        out[key] = encode(value)
    return out


def columns(rows, index):
    """Measure the original canonical block while projecting the Arrow fields.

    In each row replace extra and detail by null and {}. Restore their exact
    lengths from the already encoded columns, including JSON punctuation.
    """
    projected = [_columnar(row, item) for row, item in zip(rows, index, strict=True)]
    size = len(encode([[key, data, None, {}, refs] for key, data, _, _, refs in rows]))
    for (_, _, _, detail, _), fields in zip(rows, projected, strict=True):
        size += len(fields["extra"]) - 4
        # All detail keys are fixed ASCII identifiers. The empty object
        # in the skeleton already includes the enclosing braces.
        size += max(0, len(detail)-1)
        size += sum(len(name) + 3 + len(fields[name]) for name in detail)
    return projected, size


def _check_group(image, group, expected_groups, records, budget, compressed):
    if (not 1 <= expected_groups <= MAX_GROUPS or image.num_row_groups != expected_groups
            or not 0 <= group < expected_groups):
        raise ValueError("inconsistent shard location")
    info = image.metadata.row_group(group)
    if not 1 <= records <= MAX_ROWS or info.num_rows != records or not 0 < info.total_byte_size <= budget:
        raise ValueError("inconsistent row group or budget")
    if (not 0 < compressed <= budget
            or sum(info.column(i).total_compressed_size for i in range(info.num_columns)) != compressed):
        raise ValueError("wrong row group length")


@contextmanager
def writer(root, shard, fault, *, budget=2*_native.EVIDENCE_BYTES, files=None):
    pa = backend()
    pq = pa.parquet

    schema = _schema()
    counts = []
    tmp = root/".segment.tmp"
    dest = root/name(shard)
    with (files.create(tmp, dest.name) if files else tmp.open("xb")) as part:
        created = os.fstat(part.fileno())
        fault("temporary")
        with pq.ParquetWriter(part, schema, compression="zstd", write_page_checksum=True,
                              write_statistics=["ordinal", "entry", "generation", "status", "matched"],
                              store_schema=False) as image:
            def append(rows, index):
                if not 1 <= len(rows) <= MAX_ROWS or len(counts) >= MAX_GROUPS:
                    raise ValueError("invalid evidence geometry")
                before = part.tell()
                values, length = columns(rows, index)
                if length > budget//2:
                    raise ValueError("encoded block exceeds budget")
                table = pa.Table.from_pylist(values, schema)
                image.write_table(table, row_group_size=len(rows))
                size = part.tell() - before
                counts.append((len(rows), size))
                return size, length

            yield append
        part.flush()
        fault("before_sync")
        os.fsync(part.fileno())
        fault("synced")
    with pq.ParquetFile(tmp, page_checksum_verification=True, pre_buffer=False) as check:
        if check.schema_arrow != schema or not counts:
            raise ValueError("wrong group inventory before publication")
        for i, (n, size) in enumerate(counts):
            _check_group(check, i, len(counts), n, budget, size)
            check.read_row_group(i, use_threads=False).validate(full=True)
    if files:
        files.require(tmp, dest.name)
    if not os.path.samestat(tmp.lstat(), created):
        raise ValueError("changed private shard")
    # Never overwrite a file that appeared after the resume check. A crash
    # between link and unlink leaves two links, which requires inspection.
    os.link(tmp, dest, follow_symlinks=False)
    tmp.unlink()
    state.fsync_directory(root)
    fault("renamed")


def _row(entry, indexed):
    key = [entry["identity"].hex(), entry["generation"], entry["entry"], entry["representative"]]
    if (entry["ordinal"], entry["status"], entry["reason"], entry["prefix"], entry["matched"]) != (
            indexed.ordinal, indexed.status, indexed.reason, indexed.prefix, indexed.matched):
        raise ValueError("changed column projection or ordinal")
    data = json.loads(entry["exceptions"]) if entry["exceptions"] is not None else {}
    data["guest_sha256"] = entry["guest_sha256"].hex()
    for field in ("rule", "revoked", "attempt", "model_version"):
        if entry[field] is not None:
            data[field] = entry[field]
    detail = {k: json.loads(entry[k]) for k in COLUMNS if entry.get(k) is not None}
    extra = json.loads(entry["extra"]) if "extra" in entry else None
    return [key, data, extra, detail, {k: entry[k] for k in REFS if entry.get(k) is not None}]


def stamp(info):
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size


def _open(path, expected, digest, verified):
    pa = backend()
    pq = pa.parquet

    # Authenticate the descriptor that Arrow will actually use. Resume has no
    # sealed inventory. A replaced file also needs a fresh digest.
    stream = pa.OSFile(os.fspath(path), "rb")
    try:
        if stamp(os.fstat(stream.fileno())) != expected:
            raise ValueError("substituted segment")
        if not verified:
            if file_digest(stream, "sha256").digest() != digest:
                raise ValueError("changed shard digest")
            stream.seek(0)
        image = pq.ParquetFile(stream, page_checksum_verification=True, pre_buffer=False)
        if image.schema_arrow != _schema():
            raise ValueError("inconsistent shard schema")
        return image
    except BaseException:
        stream.close()
        raise


class Groups:
    """Budget Arrow selection buffers independently of open shard handles."""

    def __init__(self, root, files=None):
        self.root = root
        self.files = files
        self.opened = OrderedDict()
        self.review = None
        self.selections = OrderedDict()
        self.selection_bytes = 0

    def _discard(self, shard):
        if item := self.opened.pop(shard, None):
            if self.review and self.review[0] is item[1]:
                self.review = None
            item[1].close(force=True)  # The underlying OSFile is ours.

    def close(self):
        for shard in list(self.opened):
            self._discard(shard)
        self.review = None
        self.selections.clear()
        self.selection_bytes = 0

    def _identity(self, shard, size, digest):
        filename = name(shard)
        pinned = self.files.get(filename) if self.files is not None else None
        if self.files is not None and (not pinned or pinned[1] != digest.hex()):
            raise ValueError("changed shard digest")
        path = pinned[0] if pinned else self.root/filename
        try:
            info = path.lstat()
        except FileNotFoundError as exc:
            raise ValueError("missing segment") from exc
        if not S_ISREG(info.st_mode) or info.st_size != size or info.st_nlink != 1:
            raise ValueError("invalid shard size or link")
        return path, stamp(info), pinned

    def _image(self, shard, current, digest, path, pinned):
        key = current, digest
        if item := self.opened.get(shard):
            if item[0] == key:
                self.opened.move_to_end(shard)
                return item[1]
            self._discard(shard)
        if len(self.opened) >= (OPEN_SHARDS if pinned else 1):
            self._discard(next(iter(self.opened)))
        image = _open(path, current, digest, pinned and pinned[2] == current)
        self.opened[shard] = key, image
        return image

    def table(self, shard, group, expected_groups, size, digest, records, budget, compressed, *,
              selection=False, review=False):
        key = shard, group
        try:
            path, current, pinned = self._identity(shard, size, digest)
            token = current, digest, expected_groups, records, budget, compressed
            # Recheck the path and all indexed metadata even when an Arrow
            # buffer has outlived its file. Replacement forces a new hash.
            if selection and key in self.selections and self.selections[key][0] == token:
                self.selections.move_to_end(key)
                if shard in self.opened:
                    self.opened.move_to_end(shard)
                return self.selections[key][1]
            image = self._image(shard, current, digest, path, pinned)
            _check_group(image, group, expected_groups, records, budget, compressed)
        except BaseException:
            self._discard(shard)
            raise
        if selection:
            table = image.read_row_group(group, columns=["ordinal", "identity", "selection"], use_threads=False)
            size = table.get_total_buffer_size()
            if key in self.selections:
                self.selection_bytes -= self.selections.pop(key)[1].get_total_buffer_size()
            if SELECTION_GROUPS and size <= SELECTION_BYTES:
                while len(self.selections) >= SELECTION_GROUPS or self.selection_bytes + size > SELECTION_BYTES:
                    _, (_, evicted) = self.selections.popitem(last=False)
                    self.selection_bytes -= evicted.get_total_buffer_size()
                self.selections[key] = token, table
                self.selection_bytes += size
            return table
        if not review:
            return image.read_row_group(group, use_threads=False)
        # Check the path, digest and all indexed sizes even on a hit. Only
        # retain immutable Arrow buffers. Each caller gets fresh Python values.
        if self.review and self.review[0] is image and self.review[1] == group:
            return self.review[2]
        self.review = None
        fields = [field for field in image.schema_arrow.names if field not in EXPORT_ONLY]
        table = image.read_row_group(group, columns=fields, use_threads=False)
        if table.get_total_buffer_size() <= REVIEW_BYTES:
            self.review = image, group, table
        return table

    def read(self, shard, group, expected_groups, size, digest, records, entries, slots, budget, compressed, *, review):
        table = self.table(shard, group, expected_groups, size, digest, records, budget, compressed, review=review)
        if len(slots) == 1:
            # A point lookup can use a zero-copy view and skip Arrow's gather kernel.
            table = table.slice(slots[0], 1)
        elif slots != range(records):
            table = table.take(slots)
        indexed = entries if len(slots) == 1 else (entries[i] for i in slots)
        return [_row(row, entry) for row, entry in zip(table.to_pylist(), indexed, strict=True)]
