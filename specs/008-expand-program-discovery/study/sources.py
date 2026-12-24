"""Export original b-files for independent checks. No learner, training or accelerator."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile

from inputs import Export, MANIFEST, REVISION
from panels import partition

PANEL = "9f2da370543f5dad58e44f170592169b3c08b9dd592253b8bb19ce3f5be01250"


def targets(data, *, frozen=None):
    if frozen is None:
        frozen = partition(data)
    if hashlib.sha256(json.dumps(frozen, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != PANEL:
        raise ValueError("unrecognized split")
    held = set(frozen["panels"]["reserved"])
    control = set(frozen["panels"]["representative"])
    entries = [(i, row["entry"]) for i, row in enumerate(data.programs()) if i in held or i in control]

    def order(ids):
        return sorted(set(ids), key=lambda e: hashlib.sha256(("8 " + e).encode()).digest())

    return list(dict.fromkeys(order(e for i, e in entries if i in held) +
                              order(frozen["cuts"][18]) + order(e for i, e in entries if i in control)[:128]))


def fetch(db, catalog, entry):
    row = db.execute("SELECT result FROM processed WHERE aid=?", (entry,)).fetchone()
    if not row:
        return "no record", None
    record = json.loads(row[0])
    original = record.get("raw_path")
    if not original:
        return "missing" if record.get("bfile") else "main only", None
    path = (catalog / original).resolve()
    if not path.is_relative_to(catalog) or not path.is_file():
        return "missing", None
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != (record.get("bfile") or {}).get("oid"):
        return "digest conflict", None
    return actual, path


def write(catalog, destination, ids):
    if json.loads((catalog / "snapshot.json").read_bytes())["commit"] != REVISION:
        raise ValueError("different catalog revision")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = {}
    with closing(sqlite3.connect((catalog / "inventory.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        for i, e in enumerate(ids):
            digest, path = fetch(db, catalog, e)
            report[e] = (digest, path)
            if i % 100 == 0:
                print(f"Checked {i + 1}/{len(ids)}", flush=True)
    index = {e: digest for e, (digest, _) in report.items()}
    print("Status", Counter("verified" if p else k for k, p in report.values()), flush=True)
    # Size governs packaging only. Split large original files into pieces,
    # then recheck source bytes and ZIP integrity before handing off the archives.
    parts = []
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        def new_part():
            parts.append(Path(temp) / f"07-sources-{len(parts) + 1:03}.zip")
            return zipfile.ZipFile(parts[-1], "x", zipfile.ZIP_DEFLATED, compresslevel=5)
        z = new_part()
        try:
            z.writestr("sources.json", json.dumps(dict(manifest=MANIFEST, panel=PANEL, revision=REVISION,
                attribution="OEIS Foundation, https://oeis.org/, CC BY-SA 4.0", entries=index)))
            for entry, (expected, path) in report.items():
                if path is None:
                    continue
                h = hashlib.sha256()
                with path.open("rb") as f:
                    ordinal = 0
                    while piece := f.read(1024 * 1024):
                        if z.fp.tell() > 27 * 1024**2:
                            z.close()
                            z = new_part()
                        h.update(piece)
                        z.writestr(f"{entry}/{ordinal:08d}", piece)
                        ordinal += 1
                if h.hexdigest() != expected:
                    raise ValueError(f"changed original for {entry}")
        finally:
            z.close()
        for part in parts:
            with zipfile.ZipFile(part) as z:
                if z.testzip() or part.stat().st_size >= 30 * 1024**2:
                    raise ValueError(f"check {part.name}")
            result = part.rename(destination / part.name)
            print(result, f"{result.stat().st_size/1024**2:.2f} MiB", flush=True)


def main():
    home = Path.home()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="original overnight ZIP directory")
    parser.add_argument("--catalog", type=Path, default=os.getenv("OEIS_CATALOG"))
    parser.add_argument("--out", type=Path, default=home / datetime.now(UTC).strftime("oeis-sources-%Y%m%dT%H%M%SZ"))
    args = parser.parse_args()
    launch = Path(os.getenv("OEIS_RUN", home / "oeis-state")) / "launch.json"
    root = args.catalog or (Path(json.loads(launch.read_bytes())["catalog"]) if launch.exists()
                            else home / "oeis-corpus-001")
    root = root.expanduser().resolve()
    if not args.export:
        args.export = next((p.parent for p in sorted(home.glob("oeis-008-*/00-manifest-001.zip"))
                            if hashlib.sha256(p.read_bytes()).hexdigest() == MANIFEST), None)
    if not args.export:
        parser.error("pass --export with the generation 29 ZIP directory")
    out = args.out.expanduser().resolve()
    if any(out.is_relative_to(d) for d in (args.export.resolve(), root, launch.parent.resolve())):
        parser.error("use a fresh output outside the sources and training state")
    print("Identifying verification files from", args.export, flush=True)
    write(root, out, targets(Export(args.export)))


if __name__ == "__main__":
    main()
