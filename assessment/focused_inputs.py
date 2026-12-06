"""Locate and read the G95 evidence produced by assessment.export_stopped."""

import os
from pathlib import Path
import shutil
import subprocess
import tarfile

from .collector import file_digest, read

CHECKPOINT = "a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390"
REPORT_FILES = ("trial-model.json", "frozen.json", "panel.json", "capture/trace.jsonl", "capture/hits.jsonl")
FIRST_SOLUTIONS = "evidence/first-solutions.jsonl"


def is_g95(receipt):
    return isinstance(receipt, dict) and receipt.get("generation") == 95 and receipt.get("checkpoint_digest") == CHECKPOINT


def core_parts(manifest):
    record = read(manifest)
    publications = record.get("publications") if isinstance(record, dict) else None
    if not isinstance(publications, dict) or not is_g95(publications.get("trial")):
        raise ValueError(f"{manifest} does not describe the stopped G95 checkpoint")
    streams = record.get("payloads")
    if not isinstance(streams, list):
        raise ValueError(f"{manifest} has no payload list")
    payloads = [s for s in streams if isinstance(s, dict) and s.get("stream") == "core.tar.zst"]
    parts = payloads[0].get("parts") if len(payloads) == 1 else None
    if not isinstance(parts, list) or not parts:
        raise ValueError(f"{manifest} has no complete core payload")
    paths = []
    for i, part in enumerate(parts, 1):
        name = "core.tar.zst" if len(parts) == 1 else f"core.tar.zst.part-{i:05d}"
        if not isinstance(part, dict) or part.get("name") != name:
            raise ValueError(f"{manifest} is missing the expected core part {name}")
        path = manifest.parent / name
        if not path.is_file() or path.stat().st_size != part.get("bytes"):
            raise ValueError(f"missing or incomplete G95 core part: {path}")
        digest = part.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"{manifest} has no valid checksum for {name}")
        paths.append((path, digest))
    return paths


def core_source(path):
    path = path.expanduser().resolve()
    if path.is_dir() and (path / "trial-model.json").is_file():
        if not is_g95(read(path / "trial-model.json")):
            raise ValueError(f"{path} is from a different checkpoint")
        for name in REPORT_FILES:
            if not (path / name).is_file():
                raise ValueError(f"G95 report is missing {path / name}")
        return path
    if path.is_dir() or path.name.startswith("core.tar.zst.part-"):
        path = (path if path.is_dir() else path.parent) / "manifest.json"
    if path.is_file() and path.name == "manifest.json":
        core_parts(path)
        return path
    if path.is_file() and path.name.endswith(".tar.zst"):
        manifest = path.with_name("manifest.json")
        if path.name == "core.tar.zst" and manifest.is_file():
            return core_source(manifest)
        return path
    raise ValueError(f"cannot use {path} as G95 evidence. Omit --core for automatic discovery, "
                     "or pass the actual report, evidence directory or core.tar.zst")


def find_core(explicit=None):
    if explicit is not None:
        return core_source(explicit)
    roots = list(dict.fromkeys(Path(p).expanduser() for p in (
        os.environ.get("OEIS_REPORT_PARENT"), os.environ.get("OEIS_EVIDENCE_PARENT"), Path.home(),
        Path.home() / "Downloads") if p))
    candidates = []
    for root in roots:
        candidates.extend(sorted(root.glob("oeis-policy-*/oeis-evidence-*/manifest.json")))
        candidates.extend(sorted(root.glob("oeis-evidence-*/manifest.json")))
        candidates.extend(sorted(root.glob("oeis-policy-*/trial-model.json")))
        candidates.extend(sorted(root.glob("*/trial-model.json")))
        candidates.extend(root / f for f in ("manifest.json", "trial-model.json") if (root / f).is_file())
    problems = []
    for path in dict.fromkeys(candidates):
        try:
            return core_source(path.parent if path.name == "trial-model.json" else path)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            problems.append(str(exc))
    # A downloaded standalone core may have no sidecar manifest. Its internal receipt
    # will be checked during unpacking, before copying any state or building images.
    archives = sorted({root / "core.tar.zst" for root in roots if (root / "core.tar.zst").is_file()
                       and not (root / "manifest.json").exists()})
    if len(archives) == 1:
        return archives[0].resolve()
    if len(archives) > 1:
        raise ValueError("Multiple standalone archives found; select the G95 one with --core: "
                         + ", ".join(map(str, archives)))
    detail = f" Last candidate: {problems[-1]}." if problems else ""
    raise ValueError(f"No usable G95 report or evidence export found under {', '.join(map(str, roots))}.{detail} "
                     "Set OEIS_G95_CORE or --core to the actual report, evidence directory or core.tar.zst.")


def unpack_core(source, destination):
    if source.is_dir():
        return source
    parts = core_parts(source) if source.name == "manifest.json" else [(source, None)]
    for path, digest in parts:
        if digest and file_digest(path) != digest:
            raise ValueError(f"G95 evidence checksum mismatch: {path}")
    destination.mkdir()
    wanted = {*REPORT_FILES, FIRST_SOLUTIONS}
    # Split exports are pieces of one zstd frame. Read selected regular files only.
    with subprocess.Popen(["cat", "--", *(p for p, _ in parts)], stdout=subprocess.PIPE) as cat:
        with subprocess.Popen(["zstd", "-dcq"], stdin=cat.stdout, stdout=subprocess.PIPE) as decoder:
            cat.stdout.close()
            with decoder.stdout as stream:
                with tarfile.open(fileobj=stream, mode="r|") as archive:
                    for member in archive:
                        name = Path(member.name).as_posix()
                        if name not in wanted:
                            continue
                        if not member.isfile():
                            raise ValueError(f"unexpected non-file core member: {name}")
                        target = destination / name
                        target.parent.mkdir(exist_ok=True)
                        with archive.extractfile(member) as src, target.open("xb") as dst:
                            shutil.copyfileobj(src, dst)
                while stream.read(1024 * 1024):
                    pass
            if decoder.wait() or cat.wait():
                raise ValueError(f"could not decompress all parts of {source}")
    return core_source(destination)
