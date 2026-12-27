"""Optional columnar storage for ordered evidence. A shard is one durable commit."""

from contextlib import contextmanager
import json
import os

from . import state
from .tested import encode

COLUMNS = ("origin", "selection", "publication", "proposal")
REFS = ("wasm", "guest", "binding", "layout", "qualification", "prompt", "proof")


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
    detail = {k: json.loads(entry[k]) for k in COLUMNS if entry[k] is not None}
    return [key, data, json.loads(entry["extra"]), detail, {k: entry[k] for k in REFS if entry[k] is not None}]


class Groups:
    """Keep just the current footer open. Authenticate before passing a file to Arrow."""

    def __init__(self, root, files=None):
        self.root = root
        self.files = files
        self.image = self.opened = None

    def close(self):
        if self.image is not None:
            self.image.close()
            self.image = self.opened = None

    def read(self, shard, group, expected_groups, size, digest, entries, slots, budget, compressed):
        import pyarrow.parquet as pq

        filename = name(shard)
        path = self.root/filename if self.files is None else self.files[filename][0]
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing or substituted segment")
        stat = path.stat()
        if stat.st_size != size or stat.st_nlink != 1:
            raise ValueError("invalid shard size or link")
        identity = shard, stat.st_dev, stat.st_ino, stat.st_ctime_ns, size, digest
        if identity != self.opened:
            self.close()
            # A sealed reader has already hashed the inventory. Resume and direct
            # block verification have no inventory and must hash each new file.
            if self.files is None or self.files[filename][2] != stat.st_ctime_ns:
                actual = state.RecoveryPoints.digest(path)
            else:
                actual = self.files[filename][1]
            if actual != digest.hex():
                raise ValueError("changed shard digest")
            self.image = pq.ParquetFile(path, page_checksum_verification=True)
            self.opened = identity
        if (self.image.num_row_groups != expected_groups or not 0 <= group < expected_groups
                or self.image.schema_arrow != _schema()):
            raise ValueError("inconsistent shard location or schema")
        info = self.image.metadata.row_group(group)
        if info.num_rows != len(entries) or not 0 < info.total_byte_size <= budget:
            raise ValueError("inconsistent row group or budget")
        if sum(info.column(i).total_compressed_size for i in range(info.num_columns)) != compressed:
            raise ValueError("wrong row group length")
        table = self.image.read_row_group(group, use_threads=False)
        if len(slots) == 1:
            # A point lookup can use a zero-copy view and skip Arrow's gather kernel.
            table = table.slice(slots[0], 1)
        elif slots != range(len(entries)):
            table = table.take(slots)
        return [_row(row, entries[i]) for i, row in zip(slots, table.to_pylist(), strict=True)]
