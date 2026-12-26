"""Isolated storage probes. Only write observations into a new private directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def measure(python, directory, mode):
    """Use a fresh process per arm. Sample outside its charged CPU clocks."""
    samples = []
    start = time.monotonic_ns()
    with (directory / "log").open("xb") as log, subprocess.Popen(
            [python, "-m", "fixtures.storage_replay", str(directory), mode],
            stdout=log, stderr=subprocess.STDOUT) as proc:
        try:
            while True:
                allocated, seen = 0, set()
                for path in directory.rglob("*"):
                    try:
                        stat = path.lstat()
                    except FileNotFoundError:
                        continue
                    key = stat.st_dev, stat.st_ino
                    if key not in seen:
                        allocated += stat.st_blocks * 512
                        seen.add(key)
                samples.append((time.monotonic_ns()-start, allocated, shutil.disk_usage(directory).free))
                if proc.poll() is not None:
                    break
                time.sleep(.1)
        except BaseException:
            proc.terminate()
            raise
    if proc.returncode:
        raise ValueError((directory / "log").read_text()[-2000:])
    row = json.loads((directory / "report").read_text())
    row.update(tree_cpu=row["process"] + row["children"], samples=samples,
               peak_bytes=max(s[1] for s in samples), minimum_free=min(s[2] for s in samples),
               device=directory.stat().st_dev, saves=[row["routine"], row["final"]])
    return row


def pilot(output, mode, repeat=1):
    if repeat <= 0:
        raise ValueError("need positive repetitions")
    output.mkdir(mode=0o700)
    driver = Path(__file__).resolve().parents[1] / "tests/fixtures/storage_replay.py"
    with (output / "raw.jsonl").open("x") as out:
        for pair in range(6):
            for position in range(2):
                arm = position ^ (pair % 2)
                for block in range(repeat):
                    with tempfile.TemporaryDirectory(dir=output) as temp:
                        row = measure(sys.executable, Path(temp), mode)
                    row.update(pair=pair, block=block, arm=arm, position=position, calibration=True,
                               driver=hashlib.sha256(driver.read_bytes()).hexdigest())
                    print(json.dumps(row), file=out, flush=True)
                    os.fsync(out.fileno())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("burst", "paced"), default="paced")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    pilot(args.output.resolve(), args.mode, args.repeat)
