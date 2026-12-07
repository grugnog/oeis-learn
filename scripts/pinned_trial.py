"""Run a completed workstation trial from its recorded checkout."""

from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile


def replay(script, revision):
    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    script = Path(script).resolve()
    git = ["git", "-C", str(script.parents[1])]
    if subprocess.run([*git, "cat-file", "-e", revision + "^{commit}"], stderr=subprocess.DEVNULL).returncode:
        subprocess.run([*git, "fetch", "--no-tags", "origin", revision], check=True)
    with tempfile.TemporaryDirectory(prefix="oeis-g95-replay-") as tmp:
        checkout = Path(tmp) / "trial"
        subprocess.run([*git, "worktree", "add", "--quiet", "--detach", checkout, revision], check=True)
        try:
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(checkout / "scripts"))
            runpy.run_path(str(checkout / "scripts" / script.name), run_name="__main__")
        finally:
            subprocess.run([*git, "worktree", "remove", checkout], check=True)
