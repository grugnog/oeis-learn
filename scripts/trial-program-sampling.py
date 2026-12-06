#!/usr/bin/env python3
"""Run the archived G95 sampler comparison with its original command line."""

from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile

TRIAL_REVISION = "4025c4863e8f5a2b1fe2860805198213e1c36caf"


def run_recorded_trial(repo, revision):
    git = ["git", "-C", str(repo)]
    shallow = subprocess.check_output([*git, "rev-parse", "--is-shallow-repository"], text=True).strip() == "true"
    # The controller creates its two learner checkouts from its own Git history.
    if shallow or subprocess.run([*git, "cat-file", "-e", revision], stderr=subprocess.DEVNULL).returncode:
        fetch = ["fetch", "--no-tags", "--no-write-fetch-head"]
        if shallow:
            fetch.append("--unshallow")
        subprocess.run([*git, *fetch, "origin", revision], check=True)

    with tempfile.TemporaryDirectory(prefix="oeis-g95-") as work:
        checkout = Path(work) / "trial"
        try:
            subprocess.run([*git, "worktree", "add", "--quiet", "--detach", checkout, revision], check=True)
            runpy.run_path(str(checkout / "scripts/trial-program-sampling.py"), run_name="__main__")
        finally:
            if (checkout / ".git").is_file():
                subprocess.run([*git, "worktree", "remove", checkout], check=True)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        run_recorded_trial(Path(__file__).resolve().parents[1], TRIAL_REVISION)
    except (OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
