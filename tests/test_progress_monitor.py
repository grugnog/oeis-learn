import io
import json
import os
from pathlib import Path
import runpy
import subprocess


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def sample(elapsed, full, short, submissions, run_id="one"):
    return dict(elapsed_seconds=elapsed, run_id=run_id, save_generation=95, model_version=100,
                solved_full=full, solved_short=short, sequences_solved=full + short,
                verified_structures=333, pending_by_stage={"fast": 9}, active_workers=[{}],
                proposal_sources={"model": {"submitted": submissions}, "unattributed": {"submitted": 1}})


def test_attach_uses_existing_container_and_reports_interval_rates(tmp_path):
    podman = tmp_path / "podman"
    podman.write_text('#!/bin/sh\n[ "$*" = "logs --follow --tail 1 custom-name" ] || exit 52\ncat\n')
    podman.chmod(0o755)
    reports = [sample(300, 1200, 10, 1500), sample(330, 1201, 10, 1550),
               sample(375, 1202, 11, 1650), sample(390, 1202, 11, 1665)]
    reports[1]["extra"] = "x" * 90000  # A single full diagnostic report can span several pipe reads.
    env = dict(os.environ, PATH=str(tmp_path) + ":" + os.environ["PATH"], OEIS_CONTAINER="custom-name",
               OEIS_CATALOG=str(tmp_path / "does-not-exist"))
    result = subprocess.run([SCRIPTS / "run-hip.sh", "--monitor"], env=env, text=True, capture_output=True,
                            input="\n".join(map(json.dumps, reports)), check=True)
    assert "\033" not in result.stdout
    frames = result.stdout.split("OEIS discovery")[1:]
    assert len(frames) == 3  # First, first report past a minute, final partial window.
    def row(frame, label):
        return next(line for line in frame.splitlines() if line.startswith(label))[len(label):].split()
    assert row(frames[0], "Full solves") == ["1,200", "—", "—", "—"]
    assert row(frames[1], "Full solves") == ["1,202", "+2", "96.0/h", "96.0/h"]
    assert row(frames[1], "Short solves") == ["11", "+1", "48.0/h", "48.0/h"]
    assert row(frames[1], "Sequences solved") == ["1,213", "+3", "144.0/h", "144.0/h"]
    assert row(frames[1], "Sequence visits") == ["1,650", "+150", "2.0/s", "2.0/s"]
    assert row(frames[1], "Proposals submitted") == ["1,651", "+150", "2.0/s", "2.0/s"]
    assert row(frames[2], "Full solves") == ["1,202", "+0", "0.0/h", "80.0/h"]
    assert row(frames[2], "Optimizer steps") == ["—"] * 4


def test_silent_stream_and_reset_do_not_invent_rates(monkeypatch):
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]
    tick = [0]
    def events(stream, timeout):
        yield json.dumps(sample(100, 10, 1, 200)).encode()
        tick[0] += 65
        assert timeout() <= 0
        yield None
        yield json.dumps(sample(10, 1, 0, 2, "restored")).encode()
    monkeypatch.setitem(monitor.__globals__, "read_stream", events)
    monkeypatch.setattr(monitor.__globals__["time"], "monotonic", lambda: tick[0])
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "48")
    monkeypatch.delenv("NO_COLOR", raising=False)

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    for no_color in (False, True):
        if no_color:
            monkeypatch.setenv("NO_COLOR", "1")
        out = Terminal()
        monitor(None, out)
        view = out.getvalue()
        assert ("\033[1;32m" in view) != no_color
        assert "Watch avg" not in view and "Rate" in view
        assert "No new report received for 65s" in view
        last = view.split("OEIS discovery")[-1]
        assert "Window 0s" in last and "0.0/h" not in last
