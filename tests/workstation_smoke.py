"""Exercise the installed workstation image on a CPU-only Docker host."""

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from oeis_learn import _native
from oeis_learn.state import RecoveryPoints


def check_pinned_main(root):
    snapshot = b'{"commit":"pinned-fixture"}'
    (root / "snapshot.json").write_bytes(snapshot)
    repo = root / "oeisdata.git"
    subprocess.run(["git", "init", "--bare", "--quiet", str(repo)], check=True)
    aid = "A000001"
    wide = "-" + "9" * 4200
    raw = f"%S {aid} 0,0,0\n%V {aid} {wide},2,3\n%O {aid} -4,1\n%K {aid} fini\n"
    oid = subprocess.check_output(["git", "--git-dir", str(repo), "hash-object", "-w", "--stdin"],
                                  input=raw, text=True).strip()
    reason = "non-integer or oversized main-entry term"
    processed = dict(aid=aid, status="PROCESSED", reasons=[reason, "incomplete100", "no_bfile_main_terms_only"],
                     entry_oid=oid, bfile=None, raw_path=None, indices=[], values=[], available_terms=0)
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.executescript("""
            CREATE TABLE identity(value TEXT);
            CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
            CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
        """)
        db.execute("INSERT INTO identity VALUES (?)", ("sha256:" + hashlib.sha256(snapshot).hexdigest(),))
        db.execute("INSERT INTO entries VALUES (?,?,?,?,?)", (aid, oid, '{"offset":-4}', "[]", reason))
        db.execute("INSERT INTO processed VALUES (?,?)", (aid, json.dumps(processed)))
    reader = _native.CatalogReader(str(root))
    assert json.loads(reader.page("", 1))[0]["prompt"]["terms"] == [["-4", wide]]


def check_profiled_stop(root, collector):
    trace, state = root / "trace", root / "state"
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", ROCPROF_TMPDIR=str(trace))
    learner = ["oeis-learn", "run", "--catalog", str(root), "--state", str(state), "--device", "cpu",
               "--fast-workers", "1", "--solver-workers", "1", "--check-workers", "1"]
    status = ["oeis-learn", "status", "--state", str(state)]
    subprocess.run([*learner, "--run-seconds", "1"], env=env, check=True, timeout=120, stdout=subprocess.DEVNULL)
    before = json.loads(subprocess.check_output(status, env=env, timeout=60))
    result = subprocess.run([sys.executable, collector, "--output", str(trace), "--seconds", "1", "--",
                             *learner[2:], "--run-seconds", "600"], env=env, check=True,
                            stdout=subprocess.PIPE, text=True, timeout=120)
    live = next(json.loads(line) for line in result.stdout.splitlines() if '"queued_by_stage"' in line)
    assert live["run_id"] == before["run_id"] and live["save_generation"] == before["save_generation"]
    after = json.loads(subprocess.check_output(status, env=env, timeout=60))
    assert after["run_id"] == before["run_id"] and after["save_generation"] > before["save_generation"]
    assert after["checkpoint_digest"] != before["checkpoint_digest"]
    # Reopen and verify both segments. A fallback to an older save would mask a damaged stop.
    record, rejected = RecoveryPoints(state).record()
    assert not rejected, rejected
    assert record["generation"] == after["save_generation"]
    assert record["work"] == after["checkpoint_digest"]
    assert any(trace.rglob("*_results.db"))
    print(f"Profiled learner stopped cleanly and published G{after['save_generation']}", flush=True)


if __name__ == "__main__":
    import torch

    assert torch.version.hip, torch.__version__
    assert _native.build_revision() == os.environ["OEIS_EXPECT_REVISION"]
    help_text = subprocess.check_output(["oeis-learn", "run", "--help"], text=True)
    assert "--solver-workers" in help_text
    index = 2**100
    answer, = json.loads(_native.execute("(program (return (add $index (int 1))))", [str(index)]))
    assert answer == {"index": str(index), "outcome": "value", "value": str(index + 1)}
    with tempfile.TemporaryDirectory() as tmp:
        check_pinned_main(Path(tmp))
        if len(sys.argv) > 1:
            check_profiled_stop(Path(tmp), sys.argv[1])
    print(f"PyTorch {torch.__version__}, HIP {torch.version.hip}, pinned Git record verified")
