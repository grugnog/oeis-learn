import json
import subprocess
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize(("change", "diagnostic"), [
    ({}, None),
    ({"elapsed_seconds": 159.5}, "before the requested"),
    ({"proposal_batch_size": 32}, "saved settings differ"),
    ({"solver_workers": 2}, "saved settings differ"),
    ({"save_generation": 1}, "later completed checkpoint"),
    ({"solved_full": 2}, "counters went backwards"),
])
def test_timed_comparison_accepts_only_a_matching_completed_interval(change, diagnostic):
    before = dict(save_generation=1, elapsed_seconds=100, solved_full=3)
    after = dict(save_generation=2, elapsed_seconds=160, solved_full=4, decoded_tokens=100,
                 decoder_steps=25, proposal_batch_size=16, solver_workers=8)
    after.update(change)
    args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "16", "--arg", "workers", "8",
            "-f", str(SCRIPTS / "compare-status.jq")]
    result = subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after),
                            text=True, capture_output=True)
    if diagnostic:
        assert result.returncode and diagnostic in result.stderr and not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        assert (row["full_per_hour"], row["mean_active_rows"]) == (60, 4)
        assert row["updates_per_1000_model_proposals"] is None
