import json
import subprocess
import sys
from pathlib import Path


def cli(*args):
    script = Path(__file__).parents[1] / "scripts" / "validate-007.py"
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, timeout=90
    )


def test_cpu_round_reopens_offline_and_reuses_all(tmp_path):
    job = tmp_path / "cpu"
    args = ("cpu", "--output", job)
    assert cli("bogus").returncode == 2
    assert cli("qualify", "--output", job).returncode == 2
    for i in range(2):
        p = cli(*args)
        assert p.returncode == 0, p.stderr
        assert len(list((job / "attempts").glob("*/[0-9]*/receipt.json"))) == 18
    report = tmp_path / "review"
    p = cli("review", job / "review.zip", "--output", report)
    assert p.returncode == 0, p.stderr
    summary = json.loads((report / "summary.json").read_text())
    assert summary["complete"] and not summary["adopt"]
    assert summary["comparisons"]["extra"]["status"] == "rejected"
    assert cli("review", job / "review.zip", "--output", report).returncode == 2
