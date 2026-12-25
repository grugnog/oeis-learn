"""Rehearse upgrade and rollback from separate copies of a stopped cold start."""
import hashlib
import json
import os
from pathlib import Path
from shutil import copytree
import subprocess
import sys
import tempfile


def fingerprint(root):
    digest=hashlib.sha256()
    for file in sorted(f for f in root.rglob("*") if f.is_file()):
        digest.update(file.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def check(base, programs):
    prior=json.loads((base/"after.json").read_text())
    original=fingerprint(base)
    for program in programs:
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"work"
            copytree(base,target)
            state=target/"state"
            env=dict(os.environ,TMPDIR=temp,XDG_CACHE_HOME=temp,PYTHONPATH="")
            subprocess.run([program,"run","--device","cpu","--catalog",target/"catalog","--state",state,
                            "--fast-workers","1","--solver-workers","1","--check-workers","1","--drain"],
                           check=True,env=env,stdout=subprocess.DEVNULL)
            after=json.loads(subprocess.check_output([program,"status","--state",state],env=env))
            assert after["save_generation"]==prior["save_generation"]+1
            assert after["run_id"]==prior["run_id"] and not after["recovery_warnings"]
            assert not any(after["pending_by_stage"].values()) and not after["verification"]["pending"]
            assert after["model_version"]==prior["model_version"]
            for k in ("independent","model_opportunities"):
                assert after["allocation"]["counts"][k]==prior["allocation"]["counts"][k]
            print(after["save_generation"],after["model_version"],after["pending_by_stage"])
        assert fingerprint(base)==original


if __name__=="__main__":
    check(Path(sys.argv[1]),sys.argv[2:])
