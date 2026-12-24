"""Validate the independent panel's original bytes before handing them to the verifier."""
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

from inputs import MANIFEST, REVISION
from sources import PANEL


# Pin the logical manifest so splitting or recompressing the same files is harmless.
RECEIPT = "e27e7650e37fb7c2c7a685eb7ef22cefc7a4ae264ee338bbfcc9ce833c5a132c"


def originals(parts, expected, *, receipt=None):
    """Exhaust the iterator to check that the entire declared set is present."""
    parts = sorted(map(Path, parts))
    if not parts or any(p.name != f"07-sources-{n:03}.zip" for n, p in enumerate(parts, 1)):
        raise ValueError("wrong source part number")
    first, *rest = parts
    with zipfile.ZipFile(first) as z:
        if z.namelist().count("sources.json") != 1:
            raise ValueError("expected one source manifest")
        report = json.loads(z.read("sources.json"))
    if receipt is not None:
        canonical = json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(canonical).hexdigest() != receipt:
            raise ValueError("changed source manifest")
    if (report["revision"], report["panel"], report["manifest"]) != (REVISION, PANEL, MANIFEST):
        raise ValueError("wrong source receipts")
    entries = report["entries"]
    if set(entries) != set(expected):
        raise ValueError("wrong panel membership")
    for status in entries.values():
        if not re.fullmatch(r"[a-f0-9]{64}|main only|missing|digest conflict|no record", status):
            raise ValueError("invalid source status")

    declared = {e for e, status in entries.items() if re.fullmatch("[a-f0-9]{64}", status)}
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
                if e not in declared or info.file_size > 1024**2:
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

    if seen != declared:
        raise ValueError(f"missing original for {min(declared - seen)}")


INTEGER = re.compile(rb"[+-]?[0-9]+")


def coverage(content, prompt):
    """Check signed prompt coverage without executing any program or ranking a rewrite."""
    needed = dict(prompt)
    previous = None
    count = 0
    for line in io.BytesIO(content):
        pair = line.partition(b"#")[0].split()
        if not pair:
            continue
        if len(pair) != 2 or not all(INTEGER.fullmatch(field) for field in pair):
            raise ValueError("malformed source pair")
        index = int(pair[0])
        if previous is not None and index <= previous:
            raise ValueError("unordered source positions")
        previous = index
        count += 1
        value = needed.pop(str(index), None)
        if value is not None:
            # Values can exceed Python's default decimal conversion limit.
            digits = pair[1].lstrip(b"+-").lstrip(b"0") or b"0"
            if pair[1].startswith(b"-") and digits != b"0":
                digits = b"-" + digits
            if digits.decode("ascii") != value:
                raise ValueError("source and prompt disagree")
    if needed:
        raise ValueError("source does not cover prompt")
    return count


def inspect(data, parts):
    from panels import partition
    from sources import targets

    split = partition(data)
    expected = set(targets(data, frozen=split))
    prompts = {e: p for e, p in data.visible() if e in expected}
    reserved = set(split["panels"]["reserved"])
    held = Counter(row["entry"] for i, row in enumerate(data.programs()) if i in reserved)
    lengths = {}
    for e, content in originals(parts, expected, receipt=RECEIPT):
        try:
            lengths[e] = coverage(content, prompts.get(e, ()))
        except ValueError as exc:
            raise ValueError(f"{e}: {exc}") from exc
    with zipfile.ZipFile(min(parts)) as z:
        entries = json.loads(z.read("sources.json"))["entries"]
    return dict(requested=len(expected), originals=len(lengths), pairs=sum(lengths.values()),
                above_10001=sum(n > 10001 for n in lengths.values()),
                visible=len(prompts), checked=len(prompts.keys() & lengths.keys()),
                other=dict(Counter(status for e, status in entries.items() if e not in lengths)),
                reserved_ids=len(held), reserved_originals=len(held.keys() & lengths.keys()),
                reserved_samples=held.total(), samples_with_original=sum(held[e] for e in lengths))


if __name__ == "__main__":
    import argparse
    from inputs import Export

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("parts", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps(inspect(Export(args.export), args.parts), indent=2))
