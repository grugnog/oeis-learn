import hashlib
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")


def projection_digest(pairs):
    data = "".join(f"{i} {v}\n" for i, v in pairs).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


@pytest.fixture
def discovery_yield():
    return json.loads((Path(__file__).parent / "fixtures/discovery-yield.json").read_text())


@pytest.fixture
def catalog(tmp_path):
    def build(rows, name="catalog", revision="pinned-fixture", *, source="bfile", trailing_newlines=0):
        if source not in {"bfile", "missing", "main"}:
            raise ValueError(f"unknown fixture source: {source}")
        root = tmp_path / name
        root.mkdir()
        (root / "snapshot.json").write_text(json.dumps({"commit": revision}))
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.executescript(
                "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error); CREATE TABLE processed(aid TEXT PRIMARY KEY, signature, result);"
            )
            for aid, pairs in rows.items():
                offset = pairs[0][0] if pairs else 0
                projection = [(i, v) for i, v in pairs if i < offset + 120]
                original = "".join(f"{i} {v}\n" for i, v in pairs).encode("ascii") + b"\n" * trailing_newlines
                oid = hashlib.sha256(original).hexdigest()
                raw_path = f"git-bfiles/{oid}"
                if source == "bfile":
                    (root / "git-bfiles").mkdir(exist_ok=True)
                    (root / raw_path).write_bytes(original)
                has_bfile = source != "main"
                result = dict(
                    aid=aid,
                    status="PROCESSED",
                    indices=[str(i) for i, _ in projection],
                    values=[str(v) for _, v in projection],
                    available_terms=len(pairs),
                    projections={"terms": {"sha256": projection_digest(projection)}},
                    bfile={"storage": "git", "oid": oid} if has_bfile else None,
                    reasons=["table"] if has_bfile else ["no_bfile_main_terms_only"],
                    raw_path=raw_path if has_bfile else None,
                )
                db.execute(
                    "INSERT INTO entries VALUES (?,?,?,?,NULL)",
                    (
                        aid,
                        "blob",
                        json.dumps({"offset": offset}),
                        "[]" if has_bfile else json.dumps([str(v) for _, v in pairs]),
                    ),
                )
                db.execute(
                    "INSERT INTO processed VALUES (?,?,?)",
                    (aid, "", json.dumps(result)),
                )
        return root

    return build


def command(*args, ok=True):
    proc = subprocess.run(
        ["oeis-learn", *map(str, args)], text=True, capture_output=True
    )
    if ok:
        assert proc.returncode == 0, proc.stderr
    return proc


def sample_tokens(sample, memory, padding, budgets, labels):
    """Force legal draws through the ordinary decoder, including rows that finish early."""
    from unittest.mock import patch
    import torch

    step = 0
    def draw(probabilities, count):
        nonlocal step
        ids = [row[step] for row in labels if step < len(row)]
        step += 1
        tokens = torch.tensor(ids, device=probabilities.device).view(-1, 1)
        assert count == 1 and probabilities.gather(1, tokens).gt(0).all()
        return tokens

    with patch.object(torch, "multinomial", draw):
        return sample(memory, padding, budgets)


def training_signature(run):
    """Observe actual upcoming draws without advancing the persisted stream."""
    import copy
    rng = copy.deepcopy(run.learning_rng)
    archive = run.archive
    return (list(archive.entry_ids), copy.deepcopy(archive.training_rows),
            {key: rank[:-1] for key, rank in archive.representatives.items()},
            [list(archive.sample_examples(rng, 2)) for _ in range(6)], rng.getstate())


def admit_identity(run, aid):
    from oeis_learn import _native
    from oeis_learn.rewrite import review
    prompt = json.loads(run.reader.prompt(aid))
    source = "(program (return $index))"
    package = json.loads(_native.frozen_package(source, []))
    run.verified(review(run.reader, prompt, source, [], package, _native.guest_bytes()))

@pytest.fixture
def structural_rules():
    """Full Phase 12 leave-one-out reference with the restricted fold only."""
    from oeis_learn import _native

    return [name for name in _native.REWRITE_RULES if name not in ("control-literal", "strict-cost")]


@pytest.fixture
def stopped_publication(catalog, tmp_path):
    """Two real saves. The first binding loses and the two index templates merge."""
    from contextlib import closing
    from types import SimpleNamespace

    from oeis_learn import _native
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    state = tmp_path / "source"
    index = "(program (return $index))"
    add = "(program (return (add $index (int 0))))"
    branch = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
    with closing(Run(root, state, "cpu", seed=321)) as run:
        prompt, = run.page()

        def admit(structure, args=(), **options):
            pkg = json.loads(_native.frozen_package(structure, list(args)))
            pkg["rules"]["fuel"] = 10_000_000
            result = review(run.reader, prompt, structure, list(args), pkg,
                            bytes(_native.guest_bytes()), **options)
            run.verified(result)
            return result

        def unavailable(*_):
            raise OSError("legacy comparison interrupted")

        admit(branch, ["40", "2"], rules=[])
        admit(index)
        assert not admit("(program (return (int 0)))")["qualification"]["eligible"]
        run.update_learner(1)
        run.save()
        assert admit(add, compare_pair=unavailable)["rewrite"]["retry"]
        admit(branch, ["40", "1"], rules=[])
        run.update_learner(1)
        run.submit(prompt, index)
        run.pending_training_draws = [1]
        run.save()
        assert run.archive.verified_structures == 3
        return SimpleNamespace(catalog=root, state=state, prompt=prompt, expected=[
            (branch, ["40", "1"]), (index, []), (add, [])], entries=1, targets=2,
            credit=run.events.snapshot(), version=run.writer.version)


def same_checkpoint_value(left, right):
    """Compare optimizer and RNG tensors as well as nested search state."""
    import torch
    if type(left) is not type(right):
        return False
    if isinstance(left, torch.Tensor):
        return left.dtype == right.dtype and torch.equal(left, right)
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_checkpoint_value(left[k], right[k]) for k in left)
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(same_checkpoint_value(a, b) for a, b in zip(left, right))
    return left == right
