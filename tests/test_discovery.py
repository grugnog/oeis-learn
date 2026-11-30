import json
import sqlite3

from oeis_learn import _native
from oeis_learn.run import Run
from conftest import command


def test_discovery_and_replay(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(-7, 93)]
    path = catalog({"A000001": terms, "A000002": terms[:12], "A000003": terms[:-1]+[(92, 93)]})
    state = tmp_path / "run"
    # Choose tokens through the ordinary incremental grammar and decoder.
    from oeis_learn.writer import Writer
    original = Writer.sample
    def controlled(self, memory, padding, budgets, **kwargs):
        return original(self, memory, padding, budgets, choices=forced, **kwargs)
    programs = iter(["(program (return $index))", "(program (return (add $index (int 0))))"] * 8)
    def forced(prefix, allowed):
        return [target[len(prefix[i])] for i, target in enumerate(targets)]
    targets = []
    def batch(self, memory, padding, budgets, **kwargs):
        target = json.loads(_native.tokens(next(programs)))
        targets[:] = [target] * len(budgets)
        return controlled(self, memory, padding, [128]*len(budgets), **kwargs)
    monkeypatch.setattr(Writer, "sample", batch)
    with Run(path, state, "cpu", seed=4) as run:
        assert not run.archive.examples
        for _ in range(2):
            run.batch()
            run.drain()
        assert "A000003" not in run.archive.examples
    for aid, kind, count in [("A000001","full",100), ("A000002","short",12)]:
        rows = json.loads(command("replay","--state",state,"--catalog",path,"--entry",aid).stdout)
        assert len(rows) >= 2
        for row in rows:
            assert row["outcome"] == "pass" and row["kind"] == kind
            assert row["checked_indices"] == [str(i) for i, _ in terms[:count]]
    assert command("replay","--state",state,"--catalog",path,"--entry","A000000",ok=False).returncode
    with sqlite3.connect(path / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=json_set(result,'$.available_terms',200,'$.indices',json_array('0'),'$.values',json_array('0')) WHERE aid='A000001'")
    proc = command("replay","--catalog",path,"--state",state,"--entry","A000001",ok=False)
    assert proc.returncode and "unavailable" in proc.stdout


def test_installed_cold_start(catalog, tmp_path):
    import signal
    import subprocess
    from selectors import DefaultSelector, EVENT_READ
    from time import monotonic

    path = catalog({f"A{i:06d}": [(j,j if i%2 else 0) for j in range(-4,8)] for i in range(1,9)})
    state = tmp_path / "cold"
    proc = subprocess.Popen(["oeis-learn","run","--catalog",str(path),"--state",str(state),"--device","cpu"],
                            text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        with DefaultSelector() as selector:
            selector.register(proc.stdout, EVENT_READ)
            deadline = monotonic() + 90
            while monotonic() < deadline and selector.select(max(0,deadline-monotonic())):
                line = proc.stdout.readline()
                assert line, proc.stderr.read()
                progress = json.loads(line)
                if progress["sequences_solved"]:
                    break
            else:
                raise AssertionError("cold run did not report a discovery")
        proc.send_signal(signal.SIGINT)
        _, errors = proc.communicate(timeout=60)
        assert proc.returncode == 0, errors
        saved = json.loads(command("status","--state",state).stdout)
        assert saved["sequences_solved"] >= 1
        result = command("replay","--catalog",path,"--state",state,"--entry",progress["example_ids"][0])
        assert all(r["outcome"] == "pass" for r in json.loads(result.stdout))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
