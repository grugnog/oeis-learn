"""The targeted round can diagnose the original screen, never qualify an arm."""

import json
import sqlite3
import subprocess
import sys
from copy import deepcopy
from zipfile import ZipFile

import pytest

from assessment.focus import report
from assessment.focus.host import collect
from assessment.trial_workstation import ROOT, schedule


def test_schedule_is_small_balanced_and_host_only():
    blocks = report.blocks()
    assert list(blocks)[0] == "snapshot" and len(blocks) == 10
    assert (
        sum(storage == "snapshot" for block in blocks.values() for _, _, storage, _ in block) == 2
    )
    for kind in ("mixed", "sparse", "burst"):
        a, b, c = (blocks[f"{kind}-{i}"] for i in range(3))
        assert a == c and a != b and sorted(a) == sorted(b)
        if kind == "mixed":
            assert {s for _, m, s, t in a if m == "rust" and t} == {
                "disk",
                "memory",
                "warm-disk",
                "warm-memory",
            }
            assert {(m, t) for _, m, s, t in a if s == "memory"} == {
                (m, t) for m in ("python", "rust") for t in (True, False)
            }
        else:
            assert {s for _, m, s, t in a if m == "rust" and t} == {"disk", "memory"}
    subprocess.run([sys.executable, "-IS", ROOT / "scripts/diagnose-007.py", "--help"], check=True)


def test_busy_is_recorded_even_on_failed_sql_and_never_exports_queries(tmp_path):
    from assessment.focus.sql import observe, reduce_sql
    from oeis_learn.tested import TestedStore as Store

    path = tmp_path / "private.sqlite"
    first = Store(path)
    with observe(tmp_path):
        from oeis_learn.tested import TestedStore as Measured

        second = Measured(path)
        second.db.execute("PRAGMA busy_timeout=1")
        first.db.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                second.put("comparison", "sensitive", {"value": "private"})
        finally:
            first.db.rollback()
            first.close()
        second.put("comparison", "sensitive", {"value": "private"})
        second.close()
    rows = reduce_sql(tmp_path, 0)
    assert rows["write"]["wall"][0] == 2
    assert rows["write"]["busy"] == 1
    assert rows["write"]["wall"][-1] >= 1_000_000
    assert "private" not in json.dumps(rows) and "sensitive" not in json.dumps(rows)
    assert rows["write"]["before"][0] == rows["write"]["after"][0] == 1
    reopened = Store(path)
    assert type(reopened.db) is sqlite3.Connection
    assert reopened.get("comparison", "sensitive") == {"value": "private"}
    reopened.close()


def test_panel_resume_keeps_failures_and_checks_identity(tmp_path):
    called = []

    def guest(name, path):
        called.append(name)
        if len(called) == 1:
            raise RuntimeError("private")
        if len(called) == 2:
            raise KeyboardInterrupt
        return []

    with pytest.raises(KeyboardInterrupt):
        collect(tmp_path, "a" * 64, guest, [], names=["snapshot", "mixed-0"])
    for _ in range(2):
        rows = []
        collect(tmp_path, "a" * 64, guest, rows, names=["snapshot", "mixed-0"])
        assert [r["status"] for r in rows] == ["crash", "ok"]
        assert [r["attempt"] for r in rows] == [1, 2]
    assert called == ["snapshot", "mixed-0", "mixed-0"]
    with pytest.raises(ValueError):
        collect(tmp_path, "b" * 64, guest, [], names=["snapshot", "mixed-0"])
    bad = tmp_path / "attempts/snapshot/0001/failure.log"
    bad.write_text("changed")
    with pytest.raises(ValueError):
        collect(tmp_path, "a" * 64, guest, [], names=["snapshot", "mixed-0"])
    assert len(called) == 3


def test_replay_and_review_real_cpu_children(trial_source, tmp_path, monkeypatch):
    import torch

    from assessment.focus.guest import block
    from assessment.trial_device import Work
    from assessment.trial_replay import capture, coverage, expected_attempts

    plan = dict(
        schedule("screen"),
        capture_pages=6,
        split=[1, 1, 2],
        waves=[12, 20],
        warm_jobs=16,
        audit_count=2,
    )
    cases = tmp_path / "cases.json"
    source = trial_source
    capture(source.catalog, source.clone("opening"), "cpu", cases, plan)
    work = Work(source.state, cases, torch.device("cpu"))
    # The tiny CPU prefix can be entirely fast jobs. Put one actual
    # admission of each kind into it before freezing the synthetic schedule.
    for index, stage in enumerate(("admit", "cross_admit")):
        i = next(i for i, j in enumerate(work.jobs[48:], 48) if j[0] == stage)
        work.jobs[index], work.jobs[i] = work.jobs[i], work.jobs[index]
    ids = expected_attempts(work.jobs, plan)
    expectations = dict(plan=plan, identities=ids, routes=coverage(work.jobs, plan)["mixed"])
    cells = []
    for name in ("mixed-0", "sparse-0", "burst-0"):
        results = list(block(work, source.catalog, source.state, tmp_path, name, plan))
        for item, result in zip(report.blocks()[name], results, strict=True):
            report.validate_cell(result, item, **expectations)
            assert not result["failures"]
            if name == "mixed-0" and result["detail"]:
                assert len(result["device_steps"]) == 2 * len(plan["waves"])
                assert result["io"] is None or result["io"]["read_bytes"] >= 0
                if result["storage"].startswith("warm"):
                    assert result["sql"]["write"]["wall"][0] == 0
                    assert sum(result["hits"].values()) > 0
        assert len({r["signature"] for r in results}) == 1
        cells.extend(results)
    assert any(r["sql"]["write"]["wall"][0] for r in cells if r["detail"])
    # Also exercise the bounded reader on real CPU evidence with a small
    # test-only schedule. Uploaded declarations cannot select these values.
    from assessment.trial_records import digest

    subset = {"mixed-0": report.blocks()["mixed-0"]}
    with monkeypatch.context() as patch:
        patch.setattr(report, "blocks", lambda: subset)
        patch.setattr(report, "schedule", lambda _: plan)
        patch.setattr(report, "MIXED", expectations["routes"])
        patch.setattr(report, "ATTEMPTS", digest(ids))
        rows = [dict(name="mixed-0", status="ok", attempt=1, cells=cells[:7])]
        report.write(tmp_path, "a" * 64, rows, True, None, ids)
        summary = report.read(tmp_path / "review.zip")
        assert summary["complete"] and not summary["adopt"] and not summary["clean"]
        assert all(pair["saving"] is None for pair in summary["comparisons"])
        assert len(summary["observations"]) == 7
        assert not any(c["io"] for c in summary["observations"] if not c["detail"])
        with ZipFile(tmp_path / "review.zip") as archive:
            for name in archive.namelist():
                payload = archive.read(name)
                assert str(tmp_path).encode() not in payload
                assert b"A000001" not in payload and b"executable" not in payload
    invalid = deepcopy(cells[0])
    invalid["sql"]["write"]["wall_ns"] = 2**61
    with pytest.raises(ValueError):
        report.validate_cell(invalid, report.blocks()["mixed-0"][0], **expectations)
    for change in (
        dict(work=0),
        dict(notes="/private"),
        dict(tokens=-1),
        dict(failures=[[100000, "admit", "busy"]]),
    ):
        with pytest.raises(ValueError):
            report.validate_cell(
                dict(cells[0], **change), report.blocks()["mixed-0"][0], **expectations
            )
    invalid = deepcopy(cells[0])
    invalid["routes"]["fast"][0] += 1
    with pytest.raises(ValueError):
        report.validate_cell(invalid, report.blocks()["mixed-0"][0], **expectations)


def test_incomplete_archive_is_non_promoting_and_rejects_extra_members(tmp_path):
    report.write(tmp_path, "a" * 64, [], False, "interrupted")
    path = tmp_path / "review.zip"
    info = report.read(path)
    assert not info["complete"] and not info["adopt"]
    with ZipFile(path, "a") as z:
        z.writestr("secret", "log")
    with pytest.raises(ValueError):
        report.read(path)


def test_historical_store_is_the_only_writable_copy(trial_source, tmp_path):
    from assessment.focus.host import command, copy_cache
    from assessment.trial_workstation import Source
    from oeis_learn.tested import TestedStore as Store

    selected = trial_source.clone("state-copy")
    source = Source(selected, trial_source.catalog, tmp_path / "diagnosis")
    live = selected / "history/tested-v2.sqlite"
    store = Store(live)
    store.put("comparison", "before", 1)
    store.close()
    cache = tmp_path / "copy"
    cache.mkdir()
    copy_cache(source, source.seal(), cache)
    assert {p.name for p in cache.iterdir()} == {"tested-v2.sqlite"}
    dest = cache / live.name
    assert not dest.samefile(live)
    copied = Store(dest)
    assert copied.get("comparison", "before") == 1
    copied.put("comparison", "after", 2)
    copied.close()
    assert dest.read_bytes() != live.read_bytes()
    folder = tmp_path / "capture"
    cmd = command(source, tmp_path / "render", "image", "snapshot", tmp_path, cache, folder)
    assert f"{source.state}:/source:ro" in cmd and f"{source.catalog}:/catalog:ro" in cmd
    assert f"{cache}:/cache:rw" in cmd and f"{folder}:/inputs:ro" in cmd
    assert "--network=none" in cmd


def test_recheck_drift_invalidates_even_after_restore(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from assessment.focus import host

    directory = tmp_path / "result"
    directory.mkdir()
    host.bootstrap(directory, "focus")
    screen = tmp_path / "screen"
    screen.mkdir()
    calls = iter([{"source": 1}, {"source": 2}])
    source = SimpleNamespace(root=directory, seal=lambda: next(calls))
    monkeypatch.setattr(host, "revision", lambda: "b" * 40)
    progress = SimpleNamespace(show=lambda n: None)
    monkeypatch.setattr(
        host, "inputs", lambda *_: (_ for _ in ()).throw(ValueError("missing cases"))
    )
    with pytest.raises(ValueError, match="missing cases"):
        host.locked(source, screen, tmp_path / "render", progress)
    result = report.read(directory / "review.zip")
    assert not result["complete"] and result["reason"] == "drift"
    source.seal = lambda: {"source": 1}
    with pytest.raises(ValueError, match="drift"):
        host.locked(source, screen, tmp_path / "render", progress)


def test_lost_terminal_receipt_cannot_erase_crash(tmp_path):
    def failed(*args):
        raise ValueError("private")

    collect(tmp_path, "a" * 64, failed, [], names=["snapshot"])
    (tmp_path / "attempts/snapshot/0001/receipt.json").unlink()
    with pytest.raises(ValueError):
        collect(tmp_path, "a" * 64, failed, [], names=["snapshot"])
    assert not (tmp_path / "attempts/snapshot/0002").exists()
