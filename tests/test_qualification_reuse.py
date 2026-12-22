"""One cached audit can support multiple independent publications."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from assessment.cache_trial.admission_cases import check, panel
from oeis_learn import _native, qualification
from oeis_learn.tested import TestedStore as Store
from oeis_learn.workers import Workers, audit_job


@pytest.mark.parametrize(
    "name, stages", [("signed20", 3), ("early100", 2), ("late1000", 2)]
)
def test_direct_and_cross_reuse_without_extra_sql(tmp_path, monkeypatch, name, stages):
    root, jobs = panel(tmp_path, full=name == "late1000")
    job = jobs[name]
    native = _native.CatalogReader(str(root))
    reader = Mock(wraps=native, revision=native.revision)
    ordered = Mock(wraps=qualification.increasing_indices)
    monkeypatch.setattr(qualification, "increasing_indices", ordered)
    published = []
    owner = SimpleNamespace(timing=None, on_verified=published.append)
    path = tmp_path / "tested.sqlite"

    def run(cache, stage, origin, sql):
        statements = []

        def trace(statement):
            op = statement.split()[0]
            statements.append(statement if op == "PRAGMA" else op)

        cache.db.set_trace_callback(trace)
        reader.reset_mock()
        ordered.reset_mock()
        evidence, errors = audit_job(reader, job, cache=cache)
        assert not errors
        check(name, evidence)
        assert statements == sql
        assert ordered.call_count == 1
        if published:
            reader.qualify.assert_not_called()
            reader.probe_extension.assert_not_called()
            # Initial, after comparison, after qualification, and (if present) extension.
            assert reader.reuse_identity.call_count == stages + 1
            assert evidence["rewrite"]["coverage"]["mode"] == "reused"
        Workers.publish_audit(
            owner, stage, dict(job, origin={"request": origin}), evidence
        )

    with closing(Store(path)) as peer:
        with closing(Store(path)) as cache:
            run(cache, "admit", 1, ["SELECT", "INSERT"] * stages)
            # Hits must make progress with the only writer slot occupied.
            peer.db.execute("BEGIN IMMEDIATE")
            run(cache, "cross_admit", 2, ["PRAGMA data_version"] * stages)
        with closing(Store(path)) as cache:
            run(cache, "admit", 3, ["SELECT"] * stages)
    assert [e["origin"]["request"] for e in published] == [1, 2, 3]
    assert published[1]["origin"]["audit_lane"] == "general"
    assert all(e["qualification"] == published[0]["qualification"] for e in published)


@pytest.mark.parametrize("stage", ["qualification", "extension"])
@pytest.mark.parametrize("operation", ["put", "get"])
def test_source_change_during_cache_access(tmp_path, stage, operation):
    root, jobs = panel(tmp_path, full=False)
    job = jobs["signed20"]
    reader = _native.CatalogReader(str(root))
    with closing(Store(tmp_path / "tested.sqlite")) as cache:
        if operation == "get":
            check("signed20", audit_job(reader, job, cache=cache)[0])
        access = getattr(cache, operation)

        def edit(namespace, *args):
            result = access(namespace, *args)
            if namespace == stage:
                with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
                    db.execute(
                        "UPDATE entries SET entry_oid='moved' WHERE aid=?",
                        (job["prompt"]["entry"],),
                    )
            return result

        setattr(cache, operation, edit)
        q = audit_job(reader, job, cache=cache)[0]["qualification"]
        assert not q["eligible"] and "possible_extension" not in q
        assert q["stop_reason"] == "source_conflict"
        setattr(cache, operation, access)
        check("signed20", audit_job(reader, job, cache=cache)[0])


@pytest.mark.parametrize("corrupt", [False, True])
def test_peer_invalidates_hot_negative_and_invalid_rows_are_repaired(tmp_path, corrupt):
    root, jobs = panel(tmp_path, full=False)
    reader = _native.CatalogReader(str(root))
    path = tmp_path / "tested.sqlite"
    with closing(Store(path)) as cache, closing(Store(path)) as peer:

        def run():
            evidence, _ = audit_job(reader, jobs["early100"], cache=cache)
            check("early100", evidence)
            return evidence["qualification"]

        negative = run()
        (key,) = (key for key in cache.hot if json.loads(key)[1] == "qualification")
        if corrupt:
            peer.db.execute("UPDATE completed SET value=x'01' WHERE identity=?", (key,))
        else:
            identity = json.loads(key)[2]
            peer.reject("qualification", identity, negative)
            peer.put("qualification", identity, dict(negative, source_id="wrong"))
        assert run() == run() == negative
        reason = "conflicts" if corrupt else "invalid"
        assert cache.stats[f"qualification.{reason}"] == 1
        assert cache.stats["qualification.hot_hits"] == 1
