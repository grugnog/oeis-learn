"""Short CPU replay uses real guest calls in independent helper processes."""

import json
import sys

import pytest

from assessment.short import compilation
from oeis_learn import _native


def capture():
    rows = []
    for stage, literal in [("admit", "0"), ("cross_admit", "9"), ("admit", "0")]:
        structure = f"(program (return (add $index (int {literal}))))"
        fit = {"structure": structure, "ground": structure, "assignment": []}
        prompt = {"revision": "snapshot", "terms": [["-17", "0"], ["9", "1"]]}
        executable = json.loads(_native.frozen_package(structure, []))
        rows.append([stage, {"fit": fit, "prompt": prompt, "executable": executable}, 0, 0])
    return {"revision": "snapshot", "jobs": [["fast", {}, 0, 0], *rows]}


@pytest.mark.skipif(
    not hasattr(_native, "configure_indexed") or not sys.platform.startswith("linux"),
    reason="requires the Linux cache-trial wheel",
)
def test_private_compilation_replay(tmp_path):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(capture()))
    previous = _native.indexed_work()
    result = compilation.run(path, 2, repeats=1)
    assert _native.indexed_work() == previous
    assert result["requests"] == 3
    assert result["positions"] == 6
    assert result["modules"] == 1  # literals are bound after compilation
    assert result["outcomes"] == {"value": 6}
    assert result["matched"]
    assert len(result["signature"]) == 64
    assert "program" not in json.dumps(result)
    assert [r["mode"] for r in result["rows"]] == [
        "reference",
        "resolved",
        "pooled",
        "guest",
        "modules",
    ]
    for row in result["rows"]:
        for stage in ("setup", "cold", "warm", "total"):
            assert row[stage]["wall_ns"] > 0
            assert row[stage]["cpu_ns"] > 0
        assert row["total"]["wall_ns"] >= sum(row[k]["wall_ns"] for k in ("setup", "cold", "warm"))
        assert row["preload"]["wall_ns"] <= row["setup"]["wall_ns"]


def test_invalid_request_is_never_precompiled():
    cases = capture()
    cases["jobs"][1][1]["executable"]["literals"] = ["1"]
    with pytest.raises(ValueError, match="executable"):
        compilation.run(cases, 1)
    cases = capture()
    cases["jobs"][1][1]["prompt"]["terms"].reverse()
    with pytest.raises(ValueError, match="indices"):
        compilation.run(cases, 1)
    with pytest.raises(ValueError, match="admission"):
        compilation.run({"revision": "none", "jobs": []}, 2)


@pytest.mark.parametrize(("workers", "repeats"), [(0, 1), (1, 0), (4, 1), (True, 1)])
def test_refuse_empty_slices_or_malformed_counts(workers, repeats):
    with pytest.raises(ValueError):
        compilation.run(capture(), workers, repeats=repeats)


def test_mismatched_or_failed_replay_cannot_pass(monkeypatch):
    row = {"cold": {}, "warm": {}, "signature": "one", "outcomes": {"value": 6}}
    replies = iter([row, {**row, "signature": "other"}])
    monkeypatch.setattr(compilation, "_arm", lambda *args: next(replies))
    with pytest.raises(ValueError, match="differ"):
        compilation.run(capture(), 1, repeats=1)


def test_multithreaded_launcher_refuses_to_fork(monkeypatch):
    monkeypatch.setattr(compilation.os, "listdir", lambda _: ["0", "1"])
    with pytest.raises(RuntimeError, match="single-threaded"):
        compilation._single_thread()


def test_response_signature_is_independent_of_worker_allocation():
    class Pipe:
        def __init__(self, outcomes):
            self.outcomes = outcomes

        def send_bytes(self, _):
            pass

        def recv(self):
            return 1, self.outcomes, {"value": len(self.outcomes)}

    serial = compilation._pass([Pipe([b"a", b"b", b"c"])])
    striped = compilation._pass([Pipe([b"a", b"c"]), Pipe([b"b"])])
    assert serial[1:] == striped[1:]


def test_failed_worker_is_not_a_valid_outcome(monkeypatch):
    class Pipe:
        def send(self, _):
            pass

        def recv_bytes(self):
            return b"go"

        def close(self):
            pass

    def broken(*args):
        return json.dumps([{"index": "9", "outcome": "worker_failure", "value": None}])

    monkeypatch.setattr(_native, "execute", broken)
    with pytest.raises(ValueError, match="guest execution failed"):
        compilation._worker(Pipe(), Pipe(), [("ground", ["9"])])
