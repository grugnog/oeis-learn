"""Optional columnar storage for ordered evidence. A shard is one durable commit."""

from collections import OrderedDict
from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from stat import S_ISREG

from . import state
from .tested import encode

COLUMNS = ("origin", "selection", "publication", "proposal")
REFS = ("wasm", "guest", "binding", "layout", "qualification", "prompt", "proof")
OPEN_SHARDS = 8
REVIEW_BYTES = 4 << 20
SELECTION_BYTES = 4 << 20
SELECTION_GROUPS = 32
EXPORT_ONLY = ("extra", "guest", "publication", "proposal")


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
            fields, key, source, ref = aliases[name]
            fields[key] = source[ref]


def _schema():
    import pyarrow as pa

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
    ordinal, identity, generation, entry, representative, status, reason, prefix, matched = projection[:9]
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


@contextmanager
def writer(root, shard, fault):
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = _schema()
    counts = []
    tmp = root/".segment.tmp"
    with tmp.open("xb") as part:
        with pq.ParquetWriter(part, schema, compression="zstd", write_page_checksum=True,
                              write_statistics=["ordinal", "entry", "generation", "status", "matched"],
                              store_schema=False) as image:
            def append(rows, index):
                before = part.tell()
                table = pa.Table.from_pylist([_columnar(r, p) for r, p in zip(rows, index, strict=True)], schema)
                image.write_table(table, row_group_size=len(rows))
                counts.append(len(rows))
                return part.tell() - before

            yield append
        part.flush()
        fault("before_sync")
        os.fsync(part.fileno())
        fault("synced")
    with pq.ParquetFile(tmp) as check:
        if (check.schema_arrow != schema or check.num_row_groups != len(counts)
                or any(check.metadata.row_group(i).num_rows != n for i, n in enumerate(counts))):
            raise ValueError("wrong group inventory before publication")
    # Only this uncommitted number may be left over from an interrupted attempt.
    os.replace(tmp, root/name(shard))
    state.fsync_directory(root)
    fault("renamed")


def _row(entry, indexed):
    key = [entry["identity"].hex(), entry["generation"], entry["entry"], entry["representative"]]
    if (entry["ordinal"], entry["status"], entry["reason"], entry["prefix"], entry["matched"]) != (
            indexed[0], *indexed[5:9]):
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
    import pyarrow as pa
    import pyarrow.parquet as pq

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
    """Keep projections only while their authenticated file is open in this reader."""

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
            for key in [k for k in self.selections if k[0] == shard]:
                self.selection_bytes -= self.selections.pop(key).get_total_buffer_size()
            item[1].close(force=True)  # The underlying OSFile is ours.

    def close(self):
        for shard in list(self.opened):
            self._discard(shard)

    def _image(self, shard, size, digest):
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
        current = stamp(info)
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
        try:
            image = self._image(shard, size, digest)
        except BaseException:
            self._discard(shard)
            raise
        if image.num_row_groups != expected_groups or not 0 <= group < expected_groups:
            raise ValueError("inconsistent shard location")
        info = image.metadata.row_group(group)
        if info.num_rows != records or not 0 < info.total_byte_size <= budget:
            raise ValueError("inconsistent row group or budget")
        if sum(info.column(i).total_compressed_size for i in range(info.num_columns)) != compressed:
            raise ValueError("wrong row group length")
        if selection:
            # Only immutable column buffers cross requests. The caller checks
            # the exact slot and proposal, then restores a fresh donor history.
            key = shard, group
            if key in self.selections:
                self.selections.move_to_end(key)
                return self.selections[key]
            table = image.read_row_group(group, columns=["ordinal", "identity", "selection"], use_threads=False)
            size = table.get_total_buffer_size()
            if size <= SELECTION_BYTES:
                while len(self.selections) >= SELECTION_GROUPS or self.selection_bytes + size > SELECTION_BYTES:
                    self.selection_bytes -= self.selections.popitem(last=False)[1].get_total_buffer_size()
                self.selections[key] = table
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
