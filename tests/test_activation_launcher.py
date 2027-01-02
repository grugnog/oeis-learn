"""The host wrapper accepts only stopped, separately staged activations."""

import os
from pathlib import Path
import subprocess

import pytest


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts/migrate-storage.sh"


@pytest.fixture
def activation(tmp_path, monkeypatch):
    state, catalog, work = (tmp_path / name for name in ("state", "catalog", "private workspace"))
    for directory in state, catalog, work:
        directory.mkdir(mode=0o700)
    (state/"recovery").mkdir()
    (state/"publisher.lock").touch()
    for name, value in (("OEIS_RUN", state), ("OEIS_CATALOG", catalog), ("OEIS_HIP_IMAGE", "already-built"),
                        ("OEIS_CHECKERS", "3"), ("OEIS_RESERVE_BYTES", "1024")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("OEIS_PREVIOUS_CATALOG", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    for command, body in {
        "git": 'echo revision',
        "podman": """
case "$1 $4" in
  "image {{.Id}}") printf '%064d\\n' 1 ;;
  image*) echo revision ;;
  run*) printf '%s\\n' "$@" ;;
  *) exit 10 ;;
esac"""
    }.items():
        tool = tmp_path/command
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o700)
    return state, catalog, work


@pytest.mark.parametrize("action,options", [
    ("--estimate", ["--estimate"]), ("--preview", ["--preview"]),
    ("--resume", ["--preview", "--resume"]), ("--apply", ["--apply", "a"*64]),
])
def test_private_activation(activation, action, options):
    state, catalog, work = activation
    args = [LAUNCHER, action, work]
    if action == "--apply":
        args.append(options[1])
    command = subprocess.check_output(args, text=True).splitlines()
    for path in state, catalog:
        assert f"type=bind,src={path},dst={path},readonly" in command
    assert f"type=bind,src={work},dst={work}" in command
    assert command[command.index("migrate"):] == [
        "migrate", "--state", str(state), "--catalog", str(catalog), "--stage", str(work/"stage"),
        "--destination", str(work/"new"), "--workers", "3", "--reserve-bytes", "1024", *options]


def test_reject_incompatible_launch_before_writing(activation):
    state, catalog, work = activation
    indirect = work.with_name("alias")
    indirect.symlink_to(work)
    for args in [("--preflight", work), ("--preview", state), ("--preview", catalog),
                 ("--preview", indirect), ("--apply", work, "unsigned")]:
        assert subprocess.run([LAUNCHER, *args]).returncode == 2
    (state/"archive.sqlite").touch()
    assert subprocess.run([LAUNCHER, "--preview", work]).returncode == 2
    assert not list(work.iterdir())
