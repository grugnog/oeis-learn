"""The optional examples are local, bounded and never evidence."""
import json
import os
import random
from unittest.mock import patch

import pytest

from oeis_learn import attempt_samples as samples


def failed(**changes):
    return dict(dict(id="b"*64, solver="solver", terminal_reason="inconsistent",
                     structure="(program (return $index))", assignment=None,
                     prompt=dict(entry="A000001", terms=[[0, 1]], hidden=["private"]),
                     origin=dict(credential="private"), log="private"), **changes)


def test_capture_default_disabled_clock_and_reopen(tmp_path):
    time = [60 * 3600 + 45]
    clock = lambda: time[0]
    state = random.getstate()
    store = samples.Examples(tmp_path, clock=clock)
    store.observe([failed()] * 8)
    assert random.getstate() == state
    row, = store.rows()
    assert "private" not in json.dumps(row)
    assert row["expires"] == time[0]+86400
    assert store.report()["captured"] == 1 and store.report()["omitted"] == 7
    time[0] += 300
    off = samples.Examples(tmp_path, 0, clock=clock)
    with patch.object(samples, "_encode", side_effect=AssertionError("disabled")):
        off.observe([failed()])
    assert off.rows() == [row]
    time[0] -= 301
    assert not off.rows()
    assert not samples.Examples(tmp_path, clock=clock).rows()
    off.sweep()
    assert off.report()["deferred_cleanup"]
    time[0] = row["expires"]-1
    assert samples.Examples(tmp_path, 48, clock=clock).rows() == [row]
    time[0] += 1
    assert not samples.Examples(tmp_path, 0, clock=clock).rows()
    assert not list(store.directory.glob("*.jsonl"))


def test_restarts_share_an_hour_and_skip_oversize_before_writing(tmp_path, monkeypatch):
    monkeypatch.setattr(samples, "BUDGET", 800)
    now = [500_000]
    for i in range(24):
        store = samples.Examples(tmp_path, i+1, clock=lambda: now[0])
        store.observe([failed()])
    assert store.report()["omitted"]
    assert sum(p.stat().st_size for p in store.directory.glob("*.jsonl")) <= 800
    now[0] += 3600
    store.observe([failed(structure="x"*8192)])
    assert store.report()["oversize"] == 1
    store.observe([failed(terminal_reason="private", solver="unknown solver")])
    assert store.report()["captured"] == 1 and "private" not in str(store.rows())


def test_foreign_files_and_broken_optional_io_cannot_fail_publication(tmp_path):
    clock = [1_000_000]
    store = samples.Examples(tmp_path, clock=lambda: clock[0])
    store.observe([failed()])
    original, = store.directory.glob("*.jsonl")
    original.write_bytes(b"{")
    other = tmp_path/"operator.log"
    other.write_text("unchanged")
    link = store.directory/"unrelated"
    link.symlink_to(other)
    assert not store.rows()
    original.rename(store.directory/"partial")
    original.symlink_to(other)
    store.observe([failed(solver="fast")])
    clock[0] += 172800
    store.sweep()
    assert other.read_text() == "unchanged" and link.is_symlink() and original.is_symlink()
    root = tmp_path/"disabled"
    root.mkdir()
    (root/store.directory.name).symlink_to(store.directory)
    unsafe = samples.Examples(root, clock=lambda: clock[0])
    unsafe.observe([failed()])
    assert not unsafe.rows() and unsafe.report()["omitted"]
    with patch("os.open", side_effect=OSError("ENOSPC")):
        inaccessible = samples.Examples(tmp_path)
        inaccessible.observe([failed()])
        assert inaccessible.report()["deferred_cleanup"]
    assert (store.directory/"partial").read_bytes() == b"{"


@pytest.mark.parametrize("hours", [-1, True, 1.5])
def test_hours_must_be_whole(tmp_path, hours):
    with pytest.raises(ValueError):
        samples.Examples(tmp_path, hours)


def test_different_windows_share_bytes_but_never_renew_a_sample(tmp_path):
    now = [60 * 3600]
    short = samples.Examples(tmp_path, 1, clock=lambda: now[0])
    short.observe([failed(terminal_reason="invalid_operation")])
    long = samples.Examples(tmp_path, 36, clock=lambda: now[0])
    long.observe([failed(terminal_reason="timeout")])
    assert len(long.rows()) == 2
    assert long.used == sum(path.stat().st_size for path in long.directory.glob("*.jsonl"))
    now[0] += 3600
    long.sweep()
    long.sweep()
    row, = long.rows()
    assert row["reason"] == "timeout" and long.report()["expired_buckets"] == 1
    now[0] = float("nan")
    assert not long.rows()
    long.sweep()
    assert long.report()["deferred_cleanup"] and len(list(long.directory.glob("*.jsonl"))) == 1


def test_reject_nonvisible_content_and_short_writes(tmp_path, monkeypatch):
    samples_store = samples.Examples(tmp_path, clock=lambda: 500000)
    for index, changes in enumerate((
            dict(structure="secret text"),
            dict(prompt=dict(entry="A000001", terms=[[0, {"secret": 0}]])),
            dict(prompt=dict(entry="credentials", terms=[[0, 1]])),
            dict(prompt=dict(entry="A000001", terms=[[0, 1]]*21)))):
        samples_store.observe([failed(terminal_reason=sorted(samples.FAILURE_REASONS)[index], **changes)])
    assert samples_store.report()["invalid"] == 4 and not samples_store.rows()
    actual_write = os.write
    with monkeypatch.context() as m:
        m.setattr(os, "write", lambda fd, raw: actual_write(fd, raw[:5]))
        samples_store.observe([failed(solver="fast")])
    assert samples_store.report()["bytes"] == 5
    assert samples_store.report()["deferred_cleanup"] and not samples_store.rows()
    assert not samples_store.report()["captured"]


def test_minute_limit_survives_restarts_and_changes_of_lifetime(tmp_path):
    now = [500_000]
    for hours in (1, 2, 1, 24):
        store = samples.Examples(tmp_path, hours, clock=lambda: now[0])
        store.observe([failed()])
    assert len(store.rows()) == 1
    now[0] += 60
    store.observe([failed()])
    assert len(store.rows()) == 2


def test_malformed_expired_bucket_and_exchanged_file_are_preserved(tmp_path, monkeypatch):
    now = [3600]
    store = samples.Examples(tmp_path, 1, clock=lambda: now[0])
    store.observe([failed()])
    path, = store.directory.glob("*.jsonl")
    original = path.read_bytes()
    path.write_bytes(json.dumps(dict(json.loads(original), terms=[["secret", "1"]])).encode()+b"\n")
    now[0] += 7200
    store.sweep()
    assert path.is_file() and store.report()["deferred_cleanup"]
    path.write_bytes(original)
    other = tmp_path/"replacement"
    other.write_bytes(b"unowned")
    rename = os.rename

    def exchanged(name, new, **options):
        if name == path.name and other.exists():
            os.replace(other, path)
        return rename(name, new, **options)

    monkeypatch.setattr(os, "rename", exchanged)
    store.sweep()
    assert path.read_bytes() == b"unowned"
    assert store.report()["deferred_cleanup"] and not store.report()["expired_buckets"]


def test_long_retention_sweeps_only_due_and_current_rows(tmp_path, monkeypatch):
    now = [3600]
    for _ in range(20):
        store = samples.Examples(tmp_path, 1000, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    with patch.object(samples.json, "loads", wraps=json.loads) as decode:
        store = samples.Examples(tmp_path, 1000, clock=lambda: now[0])
        assert not decode.called
    monkeypatch.setattr(samples, "SWEEP_BUCKETS", 2)
    now[0] += 1001 * 3600
    store.sweep()
    assert len(list(store.directory.glob("*.jsonl"))) == 18
    assert store.report()["deferred_cleanup"]
