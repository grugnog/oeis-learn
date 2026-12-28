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


@pytest.mark.parametrize("interruption", ["moved", "validated", "unlinked", "removing"])
def test_restart_drains_positively_identified_expiry(tmp_path, monkeypatch, interruption):
    now = [3600]
    sample = samples.Examples(tmp_path, 1, clock=lambda: now[0])
    sample.observe([failed()])
    now[0] += 7200
    rename, unlink, rmdir = os.rename, os.unlink, os.rmdir

    def interrupted_rename(*args, **kwargs):
        rename(*args, **kwargs)
        if interruption == "moved":
            raise OSError("after quarantine")

    def interrupted_unlink(*args, **kwargs):
        if interruption == "validated":
            raise OSError("before unlink")
        unlink(*args, **kwargs)
        if interruption == "unlinked":
            raise OSError("after unlink")

    def interrupted_rmdir(*args, **kwargs):
        if interruption == "removing":
            raise OSError("before rmdir")
        rmdir(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", interrupted_rename)
        patch.setattr(os, "unlink", interrupted_unlink)
        patch.setattr(os, "rmdir", interrupted_rmdir)
        sample.sweep()
    restarted = samples.Examples(tmp_path, 0, clock=lambda: now[0])
    assert not restarted.rows()
    assert not list(sample.directory.iterdir())
    assert not restarted.report()["deferred_cleanup"]


def test_expiry_recovery_preserves_unknown_and_replaced_candidates(tmp_path, monkeypatch):
    now = [3600]
    sample = samples.Examples(tmp_path, 1, clock=lambda: now[0])
    sample.observe([failed()])
    now[0] += 7200
    with monkeypatch.context() as patch:
        patch.setattr(os, "unlink", lambda *args, **kw: (_ for _ in ()).throw(OSError("stop")))
        sample.sweep()
    original, = sample.directory.glob(".expiry-*/candidate")
    data = original.read_bytes()
    original.rename(tmp_path / "held")
    foreign = sample.directory / (".expiry-" + "a"*32)
    foreign.mkdir(mode=0o700)
    for path in (original, foreign / "candidate"):
        path.write_bytes(data)
        path.chmod(0o600)
    restarted = samples.Examples(tmp_path, 0, clock=lambda: now[0])
    assert not restarted.rows()
    report = restarted.report()
    assert report["deferred_cleanup"] and report["deferred_bytes"] == 2 * len(data)
    assert report["cleanup_instruction"]
    assert original.read_bytes() == (foreign / "candidate").read_bytes() == data


def test_many_due_buckets_drain_in_one_hour_with_capture_off(tmp_path):
    now = [3600]
    for _ in range(29):
        store = samples.Examples(tmp_path, 100, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    now[0] += 101 * 3600
    off = samples.Examples(tmp_path, 0, clock=lambda: now[0])
    for remaining in (21, 13, 5, 0):
        assert len(list(store.directory.glob("*.jsonl"))) == remaining
        off.observe([])
    assert not off.rows() and not off.report()["deferred_cleanup"]


def test_sample_reads_have_a_lifetime_independent_byte_cap(tmp_path, monkeypatch):
    now = [3600]
    monkeypatch.setattr(samples, "BUDGET", 1024)
    for _ in range(20):
        store = samples.Examples(tmp_path, 100, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    rows = store.rows()
    assert rows and sum(len(json.dumps(row, separators=(",", ":")))+1 for row in rows) <= samples.BUDGET
    assert store.report()["read_truncated"]


def test_old_unowned_bucket_is_left_for_inspection_without_blocking_expiry(tmp_path):
    now = [3600]
    for _ in range(2):
        store = samples.Examples(tmp_path, 3, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    unknown, owned = sorted(store.directory.glob("*.jsonl"))
    os.removexattr(unknown, samples._OWNER)
    now[0] += 10800
    reopened = samples.Examples(tmp_path, 0, clock=lambda: now[0])
    info = reopened.report()
    assert not reopened.rows() and info["deferred_cleanup"]
    assert info["deferred_bytes"] == unknown.stat().st_size and info["cleanup_instruction"]
    assert not owned.exists()


def test_torn_bucket_cannot_block_expiry_or_serve_a_partial_row(tmp_path, monkeypatch):
    now = [3600]
    for _ in range(9):
        store = samples.Examples(tmp_path, 12, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    files = list(store.directory.glob("*.jsonl"))
    bad, foreign = files[:2]
    with bad.open("ab") as stream:
        stream.write(b"{")
    os.removexattr(foreign, samples._OWNER)
    expected = bad.stat().st_size + foreign.stat().st_size
    assert len(store.rows()) == 7
    monkeypatch.setattr(samples, "SWEEP_BUCKETS", 2)
    now[0] += 13 * 3600
    off = samples.Examples(tmp_path, 0, clock=lambda: now[0])
    for _ in range(6):
        off.observe([])
    assert not off.rows()
    assert set(store.directory.iterdir()) == {bad, foreign}
    report = off.report()
    assert report["expired_buckets"] == 7 and report["deferred_bytes"] == expected
    assert report["deferred_cleanup"] and report["cleanup_instruction"]


def test_missing_owner_is_never_served_or_appended(tmp_path):
    now = [3600]
    captured = samples.Examples(tmp_path, clock=lambda: now[0])
    captured.observe([failed()])
    bucket, = captured.directory.glob("*.jsonl")
    os.removexattr(bucket, samples._OWNER)
    before = bucket.read_bytes()
    restored = samples.Examples(tmp_path, clock=lambda: now[0])
    assert not restored.rows()
    restored.observe([failed(solver="fast")])
    assert bucket.read_bytes() == before
    assert restored.report()["deferred_bytes"] == len(before)


def test_read_budget_limits_parsed_input_and_skips_expired_buckets(tmp_path, monkeypatch):
    now = [3600]
    monkeypatch.setattr(samples, "BUDGET", 1024)
    for _ in range(32):
        store = samples.Examples(tmp_path, 100, clock=lambda: now[0])
        store.observe([failed()])
        now[0] += 3600
    with patch.object(samples.json, "loads", wraps=json.loads) as decode:
        assert store.rows() and store.report()["read_truncated"]
        assert sum(len(call.args[0]) for call in decode.call_args_list) <= 2 * samples.BUDGET
    now[0] += 101 * 3600
    with patch.object(samples.json, "loads", wraps=json.loads) as decode:
        assert not store.rows() and not decode.called
    monkeypatch.setattr(samples, "MAX_NAMES", 3)
    left = list(store.directory.iterdir())
    store.sweep()
    assert store.report()["deferred_cleanup"] and list(store.directory.iterdir()) == left
