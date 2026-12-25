"""Isolated local repeats. Output and private work live outside the checkout."""
from pathlib import Path
import os
import json
import sys
import tempfile
import hashlib
import subprocess
import time


def snapshot():
    result = {"wall_ns": time.monotonic_ns(), "load": os.getloadavg()}
    for name in ("cpu.stat", "cpu.pressure", "io.stat", "cpu.max", "memory.current"):
        path = Path("/sys/fs/cgroup") / name
        result[name] = path.read_text() if path.is_file() else None
    result["steal"] = int(Path("/proc/stat").read_text().splitlines()[0].split()[8])
    return result


def run(folder, interpreters, pairs=6, mode="mixed"):
    folder.mkdir(exist_ok=True)
    local = Path(__file__).parent.resolve()
    inputs = [local / "workload.py", local / "runner.py", Path("tests/fixtures/evaluation.py")]
    sources = b"".join(p.read_bytes() for p in inputs)
    for pair in range(pairs):
        for position in range(2):
            arm = (position + pair) % 2
            py = interpreters[arm]
            packages = Path(py).parents[1] / "lib/python3.12/site-packages/oeis_learn"
            digest = hashlib.sha256(sources + mode.encode())
            for p in sorted(packages.glob('*')):
                if p.is_file():
                    digest.update(p.read_bytes())
            key = digest.hexdigest()
            target = folder / f"{pair}-{position}-{arm}.json"
            if target.exists():
                record = json.loads(target.read_text())
                if record["key"] != key:
                    raise ValueError("changed build or input, use another output directory")
                if record["sha"] != hashlib.sha256(json.dumps(record["data"], sort_keys=True).encode()).hexdigest():
                    raise ValueError("corrupt case, keep separately for review")
                continue
            with tempfile.TemporaryDirectory() as tmp:
                scratch = Path(tmp)
                env = dict(os.environ, TMPDIR=tmp, XDG_CACHE_HOME=tmp, TORCHINDUCTOR_CACHE_DIR=tmp,
                           PYTHONPATH=os.pathsep.join([str(Path("tests").resolve()),str(local)]),
                           PYTHONWARNINGS="ignore:Failed to initialize NumPy")
                before = snapshot()
                part = folder / (target.stem + "-" + str(time.time_ns()) + ".log")
                cmd = [py, str(local / "workload.py"), str(scratch), mode]
                with part.open("w") as log:
                    subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
                after = snapshot()
                data = dict(before=before, after=after, pair=pair, arm=arm, position=position,
                            result=json.loads((scratch / "report").read_text()))
            sha = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            target.with_suffix(".partial").write_text(json.dumps(dict(data=data,key=key,sha=sha)))
            target.with_suffix(".partial").replace(target)
            print(target.name, data["result"]["wall"], data["result"]["verdicts"][:12], flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]),sys.argv[2:4],int(sys.argv[4]),sys.argv[5])
