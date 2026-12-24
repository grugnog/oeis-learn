"""Study-only comparison of authenticated byte ranges and a mapped decimal pack.

Both readers use the same Python framing, authentication and access pattern.
These data-access controls do not measure the Rust worker's throughput.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import mmap
import random
import re
import struct

HEADER = struct.Struct(">QQ")
RANGE = struct.Struct(">QQQQ")
CHUNK_PAIRS = 512


def decimal(field):
    if re.fullmatch(rb"[+-]?[0-9]+", field) is None:
        raise ValueError("malformed decimal")
    digits = field.lstrip(b"+-").lstrip(b"0") or b"0"
    return b"-" + digits if field.startswith(b"-") and digits != b"0" else digits


def parsed(line):
    fields = line.partition(b"#")[0].split()
    if not fields:
        return None
    if len(fields) != 2:
        raise ValueError("wrong field count")
    return decimal(fields[0]), decimal(fields[1])


def decode(data, packed):
    if not packed:
        for line in data.splitlines():
            if pair := parsed(line):
                yield pair
        return
    offset = 0
    while offset < len(data):
        if len(data) - offset < HEADER.size:
            raise ValueError("truncated sizes")
        i, v = HEADER.unpack_from(data, offset)
        offset += HEADER.size
        if not i or not v or offset + i + v > len(data):
            raise ValueError("truncated pair")
        yield data[offset:offset+i], data[offset+i:offset+i+v]
        offset += i + v


def stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def synthetic(path, count):
    """One signed and gapped source. Compute its truth without either reader."""
    source, canonical = sha256(), sha256()
    with path.open("xb") as raw:
        for n in range(count):
            index = 3 * n - 91
            value = (-1) ** n * (n if n % 701 else n ** 11)
            canonical.update(f"{index} {value}\n".encode())
            line = f"{index:+d} {value:05d} # row\n".encode()
            raw.write(line)
            source.update(line)
    return source.digest(), canonical.hexdigest()


@dataclass(frozen=True)
class Chunk:
    first: int
    end: int
    offset: int
    size: int
    digest: bytes
    previous: bytes

    def commit(self):
        ranges = RANGE.pack(self.first, self.end, self.offset, self.size)
        return sha256(self.previous + ranges + self.digest).digest()


class Tape:
    """A derived path is usable only after the original has been authenticated."""

    def __init__(self, raw, expected, pack=None):
        self.raw, self.stamp = raw, stamp(raw)
        self.packed = pack is not None
        self.path = pack or raw
        self.initial = sha256(b"study/chunks/1" + bytes([self.packed]) + expected).digest()
        self.chunks = []
        previous = self.initial
        content = sha256()
        prior = None
        first = count = offset = 0
        block = bytearray()

        def flush(out):
            nonlocal first, offset, previous
            chunk = Chunk(first, count, offset, len(block), sha256(block).digest(), previous)
            self.chunks.append(chunk)
            previous = chunk.commit()
            first, offset = count, offset + len(block)
            if out is not None:
                out.write(block)
            block.clear()

        with raw.open("rb") as source, (pack.open("xb") if pack else nullcontext()) as out:
            for line in source:
                content.update(line)
                if pair := parsed(line):
                    index, value = pair
                    n = Decimal(index.decode())
                    if prior is not None and n <= prior:
                        raise ValueError("repeated or unordered index")
                    prior = n
                    if count - first == CHUNK_PAIRS:
                        flush(out)
                    count += 1
                    if out is not None:
                        block.extend(HEADER.pack(len(index), len(value)) + index + value)
                if out is None:
                    block.extend(line)
            if count == 0 or content.digest() != expected or self.stamp != stamp(raw):
                raise ValueError("wrong original")
            flush(out)
        self.end, self.count, self.size = previous, count, offset
        self.verify()

    def verify(self):
        first = offset = 0
        previous = self.initial
        for chunk in self.chunks:
            if ((chunk.first, chunk.offset, chunk.previous) != (first, offset, previous)
                    or chunk.end <= first or chunk.size <= 0):
                raise ValueError("wrong chunk continuity")
            first, offset, previous = chunk.end, offset + chunk.size, chunk.commit()
        if ((first, offset, previous) != (self.count, self.size, self.end)
                or self.path.stat().st_size != self.size or stamp(self.raw) != self.stamp):
            raise ValueError("wrong source or end")

    def read(self, seed):
        """Touch random authenticated seeks before reading the full ordered stream."""
        self.verify()
        digest = sha256()
        count = transferred = 0
        probes = random.Random(seed).sample(self.chunks, min(len(self.chunks), 8))
        with ExitStack() as stack:
            stream = stack.enter_context(self.path.open("rb"))
            if self.packed:
                stream = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
            for ordered, chunks in ((False, probes), (True, self.chunks)):
                for chunk in chunks:
                    stream.seek(chunk.offset)
                    data = stream.read(chunk.size)
                    transferred += len(data)
                    if sha256(data).digest() != chunk.digest:
                        raise ValueError("damaged range")
                    size = 0
                    for i, v in decode(data, self.packed):
                        if ordered:
                            digest.update(i + b" " + v + b"\n")
                            count += 1
                        size += 1
                    if size != chunk.end - chunk.first:
                        raise ValueError("wrong range length")
        self.verify()
        return count, digest.hexdigest(), transferred

    def run(self, seed, access):
        if access == "concurrent":
            with ThreadPoolExecutor(max_workers=2) as workers:
                observations = list(workers.map(self.read, (seed, seed + 1)))
        else:
            observations = [self.read(seed) for _ in range(3 if access == "warm" else 1)]
        return (dict(readers=len(observations), touched_bytes=sum(v[2] for v in observations),
                     original_bytes=self.stamp[2], derived_bytes=self.size if self.packed else 0,
                     ranges=len(self.chunks), range_bytes=len(self.chunks) * (RANGE.size + 64)),
                [[count, digest] for count, digest, _ in observations])
