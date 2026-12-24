"""Private long-source verification controls. No ranking or proposal inputs."""

from pathlib import Path

from inputs import Export, REVISION, check, rows

REWRITES = "bbdefdabddedc60cdf7dca97f234fafd45618a457ca61b3d015642db7bf56ca5"
ORIGINALS = {
    "A317439": (245051, "f53b2ae2ad3c7f977f66b9951fb0896df9b3ead226fcf36bf28bf0d01776ef46"),
    "A317440": (245060, "ea8382ec3d73f64deecf36d2f0d8f9caffbf4af792175ca789a934adcee4ec0e"),
}


def controls(rewrites):
    """Use the five capped bindings of the original study, before generation 29."""
    cases = []
    for record in rows(check(Path(rewrites), REWRITES)):
        data = record["data"]
        entry, verdict = data["entry"], data["qualification"]
        if entry not in ORIGINALS or verdict["matched"] != 10001:
            continue
        if (not data["audit_hash_matches"] or not verdict["eligible"]
                or verdict["policy"] != "oeis-indexed-prefix/v2" or verdict["stop_reason"] != "cap"
                or verdict["source_id"] != "sha256:" + ORIGINALS[entry][1]):
            raise ValueError("changed historical witness")
        cases.append(data)
    if len(cases) != 5 or len({r["program_id"] for r in cases}) != 5:
        raise ValueError("missing or repeated historical witness")
    return cases


def catalog_from_export(export, tmp_path, catalog):
    """Accept a reconstruction only on byte-for-byte equality with the original digest."""
    from contextlib import ExitStack

    paths = {entry: tmp_path / (entry + ".txt") for entry in ORIGINALS}
    counts = {}
    with ExitStack() as stack:
        files = {entry: stack.enter_context(path.open("xb")) for entry, path in paths.items()}
        for row in Export(export).verification():
            if isinstance(row, dict):
                entry = row["entry"]
                if entry in ORIGINALS:
                    if entry in counts or (row["available"], row["sha256"]) != ORIGINALS[entry]:
                        raise ValueError("wrong original receipt")
                    counts[entry] = 0
                continue
            entry, index, value = row
            if entry in files:
                counts[entry] += 1
                files[entry].write(f"{index} {value}\n".encode("ascii"))

    def pairs(path):
        with path.open("rb") as source:
            for line in source:
                index, value = line.split()
                yield int(index), int(value)

    for entry, (length, digest) in ORIGINALS.items():
        if counts.get(entry) != length:
            raise ValueError("incomplete verifier export")
        check(paths[entry], digest)
    root = catalog({e: pairs(p) for e, p in paths.items()}, revision=REVISION)
    for _, digest in ORIGINALS.values():
        check(root / "git-bfiles" / digest, digest)
    return root
