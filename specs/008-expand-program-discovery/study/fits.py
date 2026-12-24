"""Freeze public-policy fitting requests and compare solver placements privately.

freeze EXPORT PANELS SOURCES DIRECTORY
prime DIRECTORY
check DIRECTORY
time DIRECTORY PRIVATE_RESULTS

The frozen model generates new requests. These are simulations on the exported
visible prompts. The export contains successful templates but no arrival log.
"""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import io
import json
from pathlib import Path
from random import Random
import sqlite3
import shutil
import sys
import tempfile
from time import process_time_ns
import zipfile

import torch

from inputs import Export, MANIFEST, REVISION, CHECKPOINT
from oeis_learn import _native, attribution, evaluation, learning, matching, state
from panels import SEEDS
from replay import Result, capture, run
from sources import PANEL
from verification import coverage, RECEIPT
from workloads import paired

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "tests"))
from fixtures.catalog import fixture_catalog

PLACEMENTS = ("control", "simple-first", "simple-second")
# Work cap for a local screen only. Exhaustion is separately observable.
LIMIT = 20_000
MODEL_VERSION = 13_852_446


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def selected_originals(parts, rows):
    # Verify the pinned manifest first. Never decompress a held-back source.
    with zipfile.ZipFile(parts[0]) as z:
        manifest = json.loads(z.read("sources.json"))
    if (digest(manifest) != RECEIPT or manifest["manifest"] != MANIFEST
            or manifest["revision"] != REVISION or manifest["panel"] != PANEL):
        raise ValueError("wrong original source manifest")
    fragments = {e: [] for e in rows}
    for part in parts:
        with zipfile.ZipFile(part) as z:
            for info in z.infolist():
                entry, _, number = info.filename.partition("/")
                if entry in rows:
                    chunks = fragments[entry]
                    if number != f"{len(chunks):08d}" or info.file_size > 1024**2:
                        raise ValueError("malformed source fragment")
                    chunks.append(z.read(info))
    for entry, chunks in fragments.items():
        expected = manifest["entries"].get(entry)
        if not chunks and expected in ("main only", "missing", "no record", "digest conflict"):
            continue
        raw = b"".join(chunks)
        if sha256(raw).hexdigest() != expected:
            raise ValueError("missing or changed source")
        yield entry, raw


def representative_rows(data, split):
    ids = set(split["panels"]["representative"])
    with zipfile.ZipFile(data.part(3)) as z:
        i = 0
        for name in z.namelist():
            with z.open(name) as stream:
                for line in stream:
                    if i in ids:
                        yield json.loads(line)
                    i += 1


def materialize(root, data, parts, rows):
    """Keep exact original bytes. Only the frozen projection returns to search."""
    prompts = {e: list(map(list, pairs)) for e, pairs in data.visible() if e in rows}
    entries, metadata = {}, {}
    objects = root / "catalog" / "git-bfiles"
    for entry, raw in selected_originals(parts, rows):
        prompt = prompts[entry]
        count = coverage(raw, prompt)
        start = int(prompt[0][0])
        prefix = []
        for line in io.BytesIO(raw):
            fields = line.partition(b"#")[0].split()
            if not fields or int(fields[0]) < start:
                continue
            ix, value = fields
            digits = value.lstrip(b"+-").lstrip(b"0") or b"0"
            if value.startswith(b"-") and digits != b"0":
                digits = b"-" + digits
            prefix.append((int(ix), digits.decode()))
            if len(prefix) == 40:
                break
        entries[entry] = prefix
        metadata[entry] = count, sha256(raw).hexdigest(), raw
    catalog = fixture_catalog(root)(entries, revision=REVISION)
    with closing(sqlite3.connect(catalog / "inventory.sqlite")) as db, db:
        for entry, (count, identity, raw) in metadata.items():
            record = json.loads(db.execute("SELECT result FROM processed WHERE aid=?", (entry,)).fetchone()[0])
            (objects / identity).write_bytes(raw)
            record.update(available_terms=count, raw_path=f"git-bfiles/{identity}")
            record["bfile"]["oid"] = identity
            db.execute("UPDATE processed SET result=? WHERE aid=?", (json.dumps(record), entry))
    reader = _native.CatalogReader(str(catalog))
    for entry in entries:
        if json.loads(reader.prompt(entry))["terms"] != prompts[entry] or rows[entry]["prompt"] != prompts[entry]:
            raise ValueError("fixture does not reproduce the frozen visible prefix")
    return {entry: metadata[entry][1] for entry in sorted(metadata)}


def model(data):
    metrics = next(row["metrics"] for row in data.reports() if row["kind"] == "save"
                   and row["metrics"]["save_generation"] == 29)
    with zipfile.ZipFile(data.part(6)) as z:
        saved = torch.load(io.BytesIO(z.read("model-00000029.pt")), weights_only=True, map_location="cpu")
    receipt = {k: metrics[k] for k in ("run_id", "catalog_revision", "source_revision", "model_version")}
    if receipt["model_version"] != MODEL_VERSION:
        raise ValueError("different frozen writer version")
    state.check_model_receipt(saved, dict(receipt, checkpoint_digest=CHECKPOINT, generation=29),
                              metrics["compact_weights_sha256"])
    learner = learning.Learner(torch.device("cpu"))
    learner.load_compact(saved)
    return learner


def draws(rows, learner, seed):
    prompts = [dict(entry=r["entry"], revision=REVISION, terms=r["prompt"]) for r in rows]
    rng = Random(seed)
    budget = lambda: min(128, 4 + int(rng.expovariate(1 / 16)))
    with torch.no_grad(), torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        samples = learner.writer.sample(*learner.encode(prompts), [budget() for _ in prompts])
    independent = _native.draws([(budget(), rng.getrandbits(64)) for _ in prompts])
    edits = _native.edits([(r["structure"], len(r["prompt"]), rng.getrandbits(64), False) for r in rows])
    return [dict(model=m, independent=i, expression=e[0] if e else None)
            for m, i, e in zip(samples, independent, edits, strict=True)]


def freeze(export, panel, parts, directory, size):
    torch.set_num_threads(1)
    data = Export(export)
    split = json.loads(panel.read_bytes())
    if digest(split) != PANEL:
        raise ValueError("unexpected split")
    if not 1 <= size <= 128:
        raise ValueError("size outside the fixed representative panel")
    by_entry = {}
    for row in representative_rows(data, split):
        by_entry.setdefault(row["entry"], dict(entry=row["entry"], structure=row["structure"],
            prompt=row["prompt"], assignment=row["assignment"], family=split["families"][row["entry"]]))
    order = sorted(by_entry, key=lambda e: sha256(("8 " + e).encode()).digest())[:size]
    directory.mkdir(mode=0o700)
    originals_seen = materialize(directory, data, sorted(parts.glob("07-sources-*.zip")),
                                 {e: by_entry[e] for e in order})
    rows = [by_entry[e] for e in order if e in originals_seen]
    if not rows:
        raise ValueError("empty authenticated panel")
    learner = model(data)
    payload = dict(rows=rows, sources=originals_seen, omitted=sorted(set(order) - originals_seen.keys()),
                   model=CHECKPOINT, export=MANIFEST, partition=PANEL, raw=RECEIPT,
                   inventory=capture.file_digest(directory / "catalog/inventory.sqlite"),
                   requests={str(seed): draws(rows, learner, seed) for seed in SEEDS})
    (directory / "inputs.json").write_text(json.dumps(payload, sort_keys=True))
    print(json.dumps(dict(digest=digest(payload), archived=len(rows), omitted=len(payload["omitted"]))))


def read(directory):
    payload = json.loads((directory / "inputs.json").read_bytes())
    if (payload["partition"] != PANEL or payload["model"] != CHECKPOINT or payload["export"] != MANIFEST
            or payload["raw"] != RECEIPT
            or payload["inventory"] != capture.file_digest(directory / "catalog/inventory.sqlite")):
        raise ValueError("changed fitting panel")
    for identity in payload["sources"].values():
        if sha256((directory / "catalog/git-bfiles" / identity).read_bytes()).hexdigest() != identity:
            raise ValueError("changed original source")
    marker = directory / "warm.json"
    if marker.exists():
        warm = json.loads(marker.read_text())
        if warm["inputs"] != digest(payload) or warm["cache"] != capture.file_digest(directory / "warm.sqlite"):
            raise ValueError("incompatible warm verifier cache")
        payload["warm"] = warm
    return payload


def prime(directory):
    """One independent cold control, copied as immutable warm input to each arm."""
    panel = read(directory)
    if "warm" in panel:
        raise ValueError("already primed")
    with tempfile.TemporaryDirectory() as work:
        with evaluation.FittedReplay(directory / "catalog", work) as session:
            result = run_arm(session, requests(panel, "archived", SEEDS[0]), "control", False)
            if result.outcomes["invalid"] or result.work["pending"] or result.work.get("reused", 0):
                raise ValueError("incomplete cold control")
        warm = directory / "warm.sqlite"
        shutil.copyfile(Path(work) / "cache.sqlite", warm)
        marker = dict(inputs=digest(panel), cache=capture.file_digest(warm), cold=result.work)
        with (directory / "warm.json").open("x") as stream:
            json.dump(marker, stream, sort_keys=True)
    print(json.dumps(marker))


def initialize(directory, data, work):
    if "warm" in data:
        shutil.copyfile(directory / "warm.sqlite", Path(work) / "cache.sqlite")


def requests(data, name, seed):
    for r, generated in zip(data["rows"], data["requests"][str(seed)], strict=True):
        if name == "archived":
            yield r, r["structure"], "model"
        elif name == "incoming":
            for op, structure in generated.items():
                if structure:
                    yield r, structure, "expression_mutation" if op == "expression" else op
        else:
            raise ValueError("unknown workload")


def fit(row, source, placement, timed):
    """Replay every assignment through independent compiled guest execution."""
    terms = row["prompt"]
    before = process_time_ns() if timed else None
    result = json.loads(_native.fit_trial(source, terms, placement, LIMIT))
    if timed:
        result["fit_cpu_ns"] = process_time_ns() - before
    fitted = result["fit"]
    if fitted["ground"] is None:
        return result
    ground = _native.validate_assignment(fitted["structure"], fitted["assignment"], fitted["ground"])
    answers = json.loads(_native.execute(ground, [x for x, _ in terms]))
    result["exact"] = all((a["index"], a.get("value")) == tuple(term)
                          for a, term in zip(answers, terms, strict=True))
    # A no-hole candidate enters universal evaluation even if its origin
    # misses. It made no assertion about fitting an unknown constant.
    result["invalid"] = bool(fitted["assignment"] and not result["exact"])
    return result


def run_arm(session, population, placement, timed):
    counts, decisions, proposals = Counter(), [], []
    for cursor, (row, structure, op) in enumerate(population, 1):
        trial = fit(row, structure, placement, timed)
        answer = trial["fit"]
        counts[answer["outcome"]] += 1
        counts.update("called_" + k for k in trial["trace"])
        counts["requests"] += 1
        counts["full_visible"] += trial.get("exact", False)
        counts["invalid"] += trial.get("invalid", False)
        counts["work_exhausted"] += trial["cause"] == "smt_work_limit"
        if timed:
            counts["fit_cpu_ns"] += trial["fit_cpu_ns"]
            # Includes routing, symbolic lowering and conversions on those
            # requests. It cannot be interpreted as time inside Z3 alone.
            if "solver" in trial["trace"]:
                counts["fallback_request_cpu_ns"] += trial["fit_cpu_ns"]
        assignment = answer["assignment"] if answer["ground"] is not None else None
        decisions.append(dict(entry=row["entry"], structure=structure, assignment=assignment,
                              solver=trial["solver"], attempt=cursor, outcome=answer["outcome"],
                              visible=trial.get("exact")))
        if not trial.get("invalid"):
            proposals.append(dict(run="trial", cursor=cursor, entry=row["entry"], origin=attribution.origin(op),
                                  model_version=MODEL_VERSION, solver=trial["solver"], policy=placement, rng_ref=str(cursor),
                                  structure=structure, assignment=assignment))
    session.enqueue(proposals)
    session.drain()
    counts.update(session.stats())
    eligible = [e for e, in session.db.execute("SELECT DISTINCT entry FROM current_examples ORDER BY entry")]
    return Result(dict(counts), dict(invalid=counts["invalid"], pending=counts["pending"],
                                     eligible=eligible, decisions=decisions),
                  expected=dict(invalid=0, pending=0))


def receipts(data, files=()):
    return dict(panel=digest(data), model=CHECKPOINT, catalog=data["inventory"], split=matching.SPLIT,
                guest=sha256(_native.guest_bytes()).hexdigest(),
                code={p.name: capture.file_digest(p) for p in (Path(__file__), Path(_native.__file__),
                      Path(evaluation.__file__), Path(matching.__file__), Path(attribution.__file__), *files)},
                features="CPU reference, complete fixed visible panel and authenticated originals")


def summarize(results):
    samples = []
    for key, pair in results["pairs"].items():
        observations = {r["arm"]: r for r in pair["observations"]}
        baseline = observations["control"]
        for placement, arm in observations.items():
            decisions = arm["outcomes"]["decisions"]
            control = baseline["outcomes"]["decisions"]
            alternatives = 0
            for a, b in zip(decisions, control, strict=True):
                if any(a[k] != b[k] for k in ("entry", "structure", "attempt")):
                    raise ValueError("unpaired fit requests")
                alternatives += a["visible"] and b["visible"] and a["assignment"] != b["assignment"] or 0
            timed = key in results["timing_pairs"]
            samples.append(dict(seed=pair["unit"]["seed"], population=pair["unit"]["name"], arm=placement,
                                counts=arm["work"], valid_alternatives=alternatives,
                                eligible=len(arm["outcomes"]["eligible"]), timed=timed,
                                elapsed_s=arm["cost"]["elapsed_s"] if timed else None))
    return samples


def compare(directory, destination=None):
    data = read(directory)
    units = list(paired(("archived", "incoming"), PLACEMENTS))
    with tempfile.TemporaryDirectory() as tmp:
        def execute(unit, placement):
            with tempfile.TemporaryDirectory(dir=tmp) as work:
                initialize(directory, data, work)
                with evaluation.FittedReplay(directory / "catalog", work) as session:
                    return run_arm(session, requests(data, unit.name, unit.seed), placement, bool(destination))
        if destination:
            result = run(destination, receipts(data), dict(work_limit=LIMIT, generated_incoming=True,
                                                          warm=data.get("warm")), units, execute)
            print(json.dumps(dict(timing_pairs=len(result["timing_pairs"]), unsafe=result["unsafe"],
                                  samples=summarize(result))))
        else:
            for name in ("archived", "incoming"):
                for placement in PLACEMENTS:
                    u = next(unit for unit in units if unit.name == name)
                    result = execute(u, placement)
                    if any(result.outcomes[k] != v for k, v in result.expected.items()):
                        raise ValueError("inconsistent assignment or incomplete evaluation")
                    print(json.dumps(dict(name=name, placement=placement, counts=result.work,
                                          eligible=len(result.outcomes["eligible"]))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    prepare = commands.add_parser("freeze")
    for name in ("export", "panel", "parts", "directory"):
        prepare.add_argument(name, type=Path)
    prepare.add_argument("--size", type=int, default=24)
    for name in ("prime", "check", "time"):
        cmd = commands.add_parser(name)
        cmd.add_argument("directory", type=Path)
        if name == "time":
            cmd.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.mode == "freeze":
        freeze(args.export, args.panel, args.parts, args.directory, args.size)
    elif args.mode == "prime":
        prime(args.directory)
    else:
        compare(args.directory, getattr(args, "destination", None))
