import hashlib
import json
import sqlite3
from collections import deque
from types import SimpleNamespace

import pytest

from oeis_learn import _native
from oeis_learn.matching import prepare_index
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status
from oeis_learn.workers import Workers

IDENTITY = "(program (return $index))"


def test_source_miss_recipient_audits_and_recovery(catalog, tmp_path):
    rows = [(i, i) for i in range(-7, 193, 2)]
    root = catalog({"A000001": [(i, i + 1) for i, _ in rows], "A000002": rows,
                    "A000003": rows[:-1] + [(191, 0)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu") as run:
        a, b, c = run.page()
        for prompt in (b, c):
            run.submit(prompt, "(program (return (int 1)))", source="model")
        run.drain(learn=False)
        assert not run.archive.examples
    with Run(root, dest, "cpu", cross_target_matching=True) as run:
        run.submit(a, IDENTITY, source="independent")
        while run.workers.depth("cross_admit") < 2:
            run.accept_results(run.workers.poll(.1))
            assert not run.worker_failures
        pending = run.workers.pending()
        assert len(pending) == 2 and run.ordinal == 5 and run.submitted == 3
        assert run.parents[b["entry"]].winner["score"] == run.parents[c["entry"]].winner["score"]
        assert run.tags.rows["independent"]["hits_20"] == 0
    with Run(root, dest, "cpu") as run:
        assert run.workers.pending() == pending
        run.drain()
        assert run.archive.entry_ids == [b["entry"]] and run.writer.version == 1
        assert run.tags.routes["cross_target"] == 1
        assert run.match_metrics["checks_completed"] == 2
        assert run.tags.rows["cross_target"]["contributed_full"] == 1
        assert run.tags.rows["independent"]["earlier_full"] == 0
        # Reusing the retained cross-target parent carries routing credit forward.
        tags = run.child_origin("expression_mutation", b["entry"], run.parents[b["entry"]].winner)
        assert tags["parents"] == ["cross_target", "independent"]
        run.submit(b, "(program (return (add $index (int 0))))", source="edit", tags=tags)
        run.drain()
    view = saved_status(dest, b["entry"])
    first = view["first_solution"]
    assert first["operation"] == "independent" and first["route"] == "cross_target"
    assert first["source_entry"] == a["entry"] and set(first["earlier"]) == {"model"}
    assert view["alternatives"][0]["parents"] == ["cross_target", "independent"]
    assert saved_status(dest, c["entry"])["first_solution"] is None
    assert [v["outcome"] for v in replay(root, dest, b["entry"])] == ["pass", "pass"]


def test_rotating_limit_different_bindings_and_digest_collision(catalog, tmp_path):
    wide = str(2**130 + 1)
    root = catalog({f"A{i:06}": [(n, wide if i < 22 else "17") for n in range(6)] for i in range(1, 24)})
    dest = tmp_path / "state"
    dest.mkdir()
    reader = _native.CatalogReader(str(root))
    path, info = prepare_index(str(root), dest, reader.revision, lambda: False)
    assert (info["indexed_ids"], info["invalid_rows"], info["layouts"]) == (23, 0, 1)
    terms = json.loads(reader.prompt("A000023"))["terms"]

    def probe(value, cursor):
        ground = f"(program (return (int {value})))"
        return json.loads(reader.indexed_visible(path, "A000023", ground, terms, cursor, 1))

    exe, score, first = probe(wide, 0)
    other, _, second = probe(wide, 15)
    assert score["exact"] == 0 and first["truncated"] == 5
    assert first["examined"] == second["examined"] == 16
    assert first["hits"] != second["hits"] and exe == other
    other, _, different = probe(17, 1)
    assert other["wasm"] == exe["wasm"] and other["literals"] != exe["literals"]
    assert different["hits"][0][1] == ["A000022"]
    assert probe(18, 0)[0] is None
    # Point one genuine hash bucket at an entry with different visible values.
    raw = wide.encode()
    key = hashlib.sha256((len(raw).to_bytes(8, "big") + raw) * 3).digest()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE members SET entry='A000022' WHERE digest=? AND ordinal=0", (key,))
    assert "A000022" not in probe(wide, 0)[2]["hits"][0][1]


def test_second_layout_reuses_shared_indices_and_isolates_failed_indices(catalog, tmp_path):
    root = catalog({"A000001": [(i, 55) for i in [-1, 2, 4, 7, 9, 13]],
                    "A000002": [(i, i) for i in [2, 3, 4, 6, 9, 10]]})
    dest = tmp_path / "state"
    dest.mkdir()
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), dest, reader.revision, lambda: False)
    a = json.loads(reader.prompt("A000001"))
    ground = "(program (return (to_bigint (to_control $index))))"
    for serial in (63, 64):
        exe, _, report = json.loads(reader.indexed_visible(path, a["entry"], ground, a["terms"], 8, serial))
        assert report["failed_layouts"] == 1 and report["same_probes"] == 0
        assert report["extra_indices"] == report["alternate_probes"] == int(serial == 64)
        assert bool(exe) == (serial == 64)
        if exe:
            assert report["hits"][0][1] == ["A000002"]


def test_index_interruption_retry_and_revision_rebuild(catalog, tmp_path):
    root = catalog({"A000001": [(0, 1), (1, 1)], "A000002": [(0, 1)]})
    dest = tmp_path / "state"
    dest.mkdir()
    with pytest.raises(InterruptedError):
        prepare_index(str(root), dest, "pinned-fixture", lambda: True)
    assert not (dest / "visible-index.sqlite").exists()
    path, info = prepare_index(str(root), dest, "pinned-fixture", lambda: False)
    assert (info["indexed_ids"], info["invalid_rows"]) == (1, 1)
    assert prepare_index(str(root), dest, "pinned-fixture", lambda: True) == (path, info)
    fresh = catalog({"A000003": [(0, 3), (1, 3)]}, name="fresh", revision="different")
    assert prepare_index(str(fresh), dest, "different", lambda: False)[1]["revision"] == "different"
    with sqlite3.connect(fresh / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=json_remove(result, '$.projections')")
    (fresh / "snapshot.json").write_text('{"commit":"unavailable"}')
    with pytest.raises(ValueError, match="retryable catalog read"):
        prepare_index(str(fresh), dest, "unavailable", lambda: False)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT revision FROM metadata").fetchone()[0] == "different"


def test_optional_checker_fairness_with_both_queues_ready():
    worker = object.__new__(Workers)
    ordinary = deque({"cursor": i} for i in range(32))
    optional = deque({"cursor": i} for i in range(32, 40))
    worker.queues = dict(visible=ordinary, admit=deque(), cross_admit=optional)
    worker.index_path = None
    worker.ordinary_since_optional = 0
    slot = SimpleNamespace(lane="check", active=deque(), requests=SimpleNamespace(put=lambda _: None))
    worker.slots = [slot]
    for stage, count in [("visible", 8), ("cross_admit", 1)] * 3:
        worker.dispatch()
        assert slot.stage == stage and len(slot.active) == count
        slot.active.clear()
