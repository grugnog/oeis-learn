"""The worker split control uses real queues with a private cache and fixed input."""

import json

import pytest

from assessment.short.allocation import run
from assessment.trial_records import digest
from oeis_learn import _native
from oeis_learn.matching import prepare_index

SPLITS = ((1, 1, 1), (1, 1, 2))


def test_invalid_allocation_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="scratch"):
        run({}, tmp_path, tmp_path / "catalog")
    with pytest.raises(ValueError, match="allocation"):
        run({}, tmp_path / "state", tmp_path / "catalog", splits=((1, 1, 1), (1, 2, 1)))
    with pytest.raises(ValueError, match="capture"):
        run(dict(jobs=[], order=[1, 2, 3]), tmp_path / "state", tmp_path / "catalog")
    assert not list(tmp_path.iterdir())


def test_allocation_order_and_parity(tmp_path, monkeypatch, catalog):
    root = catalog({"A000001": [(n, n) for n in range(-5, 29)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    state = tmp_path / "state"
    state.mkdir()
    prepare_index(str(root), state, reader.revision, lambda: False)
    before = {p.name: p.read_bytes() for p in state.iterdir()}
    program = "(program (return $index))"
    jobs = []
    for cursor in range(30):
        stage = ("solver", "visible", "fast", "admit", "cross_admit")[cursor % 5]
        job = dict(cursor=cursor, prompt=prompt)
        if stage in ("solver", "fast"):
            job.update(structure=program, subset=[0, 1, 2])
        else:
            job.update(fit=dict(structure=program, assignment=[], ground=program))
            if stage == "visible":
                job.update(probe_serial=1)
            else:
                job.update(executable=json.loads(_native.frozen_package(program, [])))
        jobs.append((stage, job))
    cases = dict(jobs=jobs, order=[10, 15, 10], revision=reader.revision)
    original = digest(cases)
    scratch = tmp_path / "work"
    scratch.mkdir()
    monkeypatch.chdir(scratch)
    result = run(cases, state, root, splits=SPLITS)
    assert result["matched"] and result["work"] == 20 and result["warmup"] == 10
    assert original == digest(cases)
    arms = result["arms"]
    order = [(r["manager"], tuple(r["split"])) for r in arms]
    assert len(arms) == 8 and order[:4] == order[4:][::-1]
    assert set(order) == {(m, s) for m in ("python", "rust") for s in SPLITS}
    assert len({r["signature"] for r in arms}) == 1
    for row in arms:
        assert row["ns"] == row["end_ns"] - row["start_ns"] > 0
        assert row["cpu_ns"] > 0 and row["completed"] == result["work"]
        assert row["worker_cpu_ns"] is None or row["worker_cpu_ns"] >= 0
        assert row["errors"] == row["replacements"] == 0
        assert sum(tail[0] for tail in row["routes"].values()) == result["work"]
        assert row["routes"]["admit"][0] == row["routes"]["cross_admit"][0] == 4
    assert not list(scratch.iterdir())
    assert {p.name: p.read_bytes() for p in state.iterdir()} == before
    assert "A000001" not in json.dumps(result, allow_nan=False)
    jobs[0][1]["tested_path"] = str(state / "forbidden")
    with pytest.raises(ValueError, match="capture"):
        run(cases, state, root, splits=SPLITS)
