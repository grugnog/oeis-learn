"""Validate the independent panel's original bytes before handing them to the verifier."""
import hashlib
import json
from pathlib import Path
import re
import zipfile

from inputs import MANIFEST, REVISION
from sources import PANEL


def originals(parts, expected):
    """Yield only verified originals. A partial upload leaves other IDs unresolved."""
    first, *rest = sorted(parts)
    with zipfile.ZipFile(first) as z:
        raw = z.read("sources.json")
        report = json.loads(raw)
    if (report["revision"], report["panel"], report["manifest"]) != (REVISION, PANEL, MANIFEST):
        raise ValueError("wrong source receipts")
    entries = report["entries"]
    if set(entries) != set(expected):
        raise ValueError("wrong panel membership")
    for status in entries.values():
        if not re.fullmatch(r"[a-f0-9]{64}|main only|missing|digest conflict|no record", status):
            raise ValueError("invalid source status")

    current = None
    data = bytearray()
    seen = set()

    def finish():
        if hashlib.sha256(data).hexdigest() != entries[current]:
            raise ValueError(f"wrong source digest for {current}")
        return current, bytes(data)

    for part in (first, *rest):
        with zipfile.ZipFile(part) as z:
            for info in z.infolist():
                if info.filename == "sources.json" and part == first:
                    continue
                e, number = info.filename.split("/")
                if e not in entries or info.file_size > 1024**2:
                    raise ValueError("unexpected source fragment")
                if e != current:
                    if current:
                        yield finish()
                    if e in seen:
                        raise ValueError("duplicate source")
                    current, ordinal = e, 0
                    data.clear()
                    seen.add(e)
                if number != f"{ordinal:08d}":
                    raise ValueError("missing or reordered source fragment")
                data.extend(z.read(info))
                ordinal += 1
    if current:
        yield finish()


if __name__ == "__main__":
    import argparse
    from inputs import Export
    from sources import targets
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("parts", type=Path, nargs="+")
    args = parser.parse_args()
    expected = targets(Export(args.export))
    count = sum(1 for _ in originals(args.parts, expected))
    print("Authenticated exported files", count, "unresolved or limited", len(expected) - count)
