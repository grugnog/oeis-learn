"""Exercise profiler receipts. CI also traces an installed run with rocprofv3."""
import json
from pathlib import Path
import runpy

import pytest


def test_marker_interval_requires_both_calls_in_the_traced_process(tmp_path):
    profile = runpy.run_path(str(Path(__file__).parents[1] / "scripts/profile-hip.py"))
    check = profile["check_window"]
    receipt = dict(start_ns=1, end_ns=1_000_000_001, pid=42, seconds=1, resume_status=0, pause_status=0)
    (tmp_path / "target.pid").write_text("42")
    path = tmp_path / "window.json"
    path.write_text(json.dumps(receipt))
    check(tmp_path, 1)
    for change in (dict(pid=1), dict(seconds=3), dict(resume_status=1), dict(pause_status=1), dict(end_ns=10)):
        path.write_text(json.dumps(dict(receipt, **change)))
        with pytest.raises(ValueError, match="ROCm"):
            check(tmp_path, 1)
