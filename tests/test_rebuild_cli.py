import json
import subprocess
import sys
from pathlib import Path

import pytest

from oeis_learn.rebuild import rebuild
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status


def test_rebuild_cli_and_reconciliation(catalog, tmp_path):
    root = catalog(
        {"A000001": [(n, n) for n in range(24)], "A000002": [(n, n if n < 20 else -1) for n in range(24)]}
    )
    source, dest = tmp_path / "source", tmp_path / "destination"
    with Run(root, source, "cpu") as run:
        for prompt in run.page():
            for expr in ("$index", "(add $index (int 0))"):
                run.submit(prompt, f"(program (return {expr}))")
        run.drain(learn=False)
    args = ["--catalog", str(root), "--state", str(source)]

    def cli(command, extra, ok=True):
        proc = subprocess.run([*command, *args, *extra], capture_output=True, text=True)
        assert (proc.returncode == 0) == ok, proc.stderr
        if ok:
            return json.loads(proc.stdout)

    command = ["oeis-learn", "requalify"]
    script = [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/requalify.py")]
    filtered = cli(command, ["--report-only", "--entry", "A000002"])
    assert filtered == cli(script, ["--report-only", "--entry", "A000002"])
    evidence = [r["rewrite_evidence"] for r in filtered["inputs"]]
    assert all({"original", "proposed", "trace", "rules"} <= e.keys() for e in evidence)
    assert filtered["original_rows"] == 2 and filtered["eligible_representatives"] == 0
    cli(command, ["--report-only", "--destination", str(dest)], False)
    cli(command, ["--report-only", "--rules", "typo"], False)
    with pytest.raises(ValueError):
        rebuild(root, source, destination=source)
    full = cli(command, ["--destination", str(dest)])
    assert full["original_rows"] == sum(full["dispositions"].values()) == 4
    assert full["eligible_representatives"] == 1
    assert full == cli(script, ["--destination", str(dest)])
    cli(command, ["--destination", str(dest), "--generation", "9"], False)
    assert saved_status(dest)["sequences_solved"] == 1
    assert replay(root, source, "A000001")[0]["outcome"] == "pass"
    assert replay(root, dest, "A000001")[0]["outcome"] == "pass"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        assert "A000002" in run.parents and "A000002" not in run.archive.entry_ids


def test_new_rebuild_modes_and_diagnostics(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state, dest, history = [tmp_path / p for p in ("source", "candidate", "history")]
    command = ["oeis-learn", "requalify", "--catalog", str(root), "--state", str(state)]

    def call(*options, status=0):
        p = subprocess.run([*command, *map(str, options)], text=True, capture_output=True)
        assert p.returncode == status, p.stderr
        if status:
            assert p.stderr and "Traceback" not in p.stderr and not p.stdout
        else:
            return json.loads(p.stdout)

    call("--report-only", "--destination", dest, status=2)
    call("--destination", dest, "--sample", 1, status=2)
    assert not dest.exists()
    call("--report-only", "--sample", 1, status=2)
    call("--report-only", "--seed", 8, status=2)
    call("--destination", dest, "--clean", status=2)
    with Run(root, state, "cpu") as run:
        prompt, = run.page()
        for expr in ("$index", "(add $index (int 0))"):
            run.submit(prompt, f"(program (return {expr}))")
        run.drain(learn=False)
    earlier = tmp_path / "earlier"
    other = tmp_path / "other"
    other.mkdir()
    (tmp_path / "source.history").rename(earlier)
    broken = subprocess.run([*command, "--destination", str(tmp_path / "incomplete"),
                             "--clean", "--history", str(tmp_path / "partial-history")],
                            text=True, capture_output=True)
    assert broken.returncode == 1 and not broken.stdout
    failure = json.loads(broken.stderr.splitlines()[-1])
    assert failure["stage"] == "incomplete" and failure["unresolved"] == 2
    assert failure["affected"] and failure["resume"] and failure["frontier"] == 1
    assert all(row["history_ref"] in row["detail"] and row["retry_required"] for row in failure["affected"])
    command.extend(["--history-root", str(earlier), "--history-root", str(other)])
    assert call("--report-only")["original_rows"] == 2
    sample = ["--report-only", "--sample", 1, "--seed", 77]
    one = call(*sample)
    assert one["population"] == 2 and one["original_rows"] == 1 and one["strata"]
    assert one["inputs"] == call(*sample)["inputs"]
    assert call(*sample, "--exhaustive")["inputs"] == one["inputs"]
    assert one["scope"] == "sample" and not one["published"]
    assert one["remaining"] == 0 and one["peak_extra_bytes"]
    target = ["--destination", dest, "--clean", "--history", history]
    initial = call(*target, "--generation", 1)
    assert initial["rollback"] == str(state) and initial["frontier"] == 1
    assert initial["processed"] == initial["total"] == 2
    assert initial["target"]["checkpoint_digest"] and initial["unresolved"] == 0
    call(*target, "--rules", "", status=2)
    with Run(root, state, "cpu") as run:
        run.save()
    head = saved_status(state)["save_generation"]
    assert call(*target)["receipt"]["generation"] == 1
    for _ in range(2):
        assert call(*target, "--advance-to", head)["receipt"]["generation"] == head
    assert (history / "lineage.sqlite").exists()


def test_report_only_explicit_detail_destination(catalog, tmp_path):
    import hashlib
    from conftest import command
    root = catalog({"A000001": [(j, j) for j in range(24)]})
    source, details = tmp_path / "source", tmp_path / "report.jsonl"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
    report = json.loads(command("requalify", "--report-only", "--catalog", root, "--state", source,
                                "--details-file", details).stdout)
    assert "inputs" not in report and report["details"]["count"] == 1
    assert hashlib.sha256(details.read_bytes()).hexdigest() == report["details"]["sha256"]
    assert json.loads(details.read_text())["rewrite_evidence"]["original"]


def test_large_failure_report_streams_key_and_retry(tmp_path):
    import sqlite3
    import hashlib
    from oeis_learn.rebuild_inventory import selection_report

    with sqlite3.connect(":memory:") as db:
        db.executescript("""CREATE TABLE inputs(id TEXT PRIMARY KEY,entry,generation,decision,data,representative);
            CREATE TABLE comparison_retries(id);""")
        causes = ["missing key", "busy", "corrupt", "worker_interrupted"]
        for i in reversed(range(1025)):
            data = dict(history_ref=str(i), detail=f"rewrite history {i}: {causes[i%4]}") if i%4 != 3 else dict(
                evidence=dict(qualification=dict(stop_reason="worker_interrupted")))
            db.execute("INSERT INTO inputs VALUES(?,'A000010',1,'unresolved',?,NULL)",
                       (f"{i:06}",json.dumps(data)))
        result = selection_report(db, tmp_path, {"original_rows":1025})
    path = Path(result["path"])
    assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    with path.open() as stream:
        for i, line in enumerate(stream):
            row = json.loads(line)
            assert row["input"] == f"{i:06}" and row["retry_required"]
            assert causes[i%4] in row["detail"]
            if i%4 != 3:
                assert row["history_ref"] == str(i)
    assert i == 1024
