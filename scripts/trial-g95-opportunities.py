#!/usr/bin/env python3
"""Reproduce the completed G95 trial with the exact measured harness and learner."""

from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile


REVISION = "516c681a80096add04c03a5c7c09c620ebbdb935"


def main():
    script = Path(__file__).resolve()
    git = ["git", "-C", str(script.parents[1])]
    if subprocess.run([*git, "cat-file", "-e", REVISION + "^{commit}"], stderr=subprocess.DEVNULL).returncode:
        subprocess.run([*git, "fetch", "--no-tags", "origin", REVISION], check=True)
    with tempfile.TemporaryDirectory(prefix="oeis-g95-replay-") as tmp:
        checkout = Path(tmp) / "trial"
        subprocess.run([*git, "worktree", "add", "--quiet", "--detach", checkout, REVISION], check=True)
        try:
            sys.dont_write_bytecode = True
            runpy.run_path(str(checkout / "scripts" / script.name), run_name="__main__")
        finally:
            subprocess.run([*git, "worktree", "remove", checkout], check=True)


if __name__ == "__main__":
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    main()
