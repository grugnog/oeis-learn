"""One cached audit can support multiple independent publications."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fixtures.admission import check, panel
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
        # Count calls crossing the connection boundary. SQLite's trace callback
        # repeats the parent INSERT for each byte-accounting trigger instruction.
        connection = Mock(wraps=cache.db)
        reader.reset_mock()
        ordered.reset_mock()
        with monkeypatch.context() as scoped:
            scoped.setattr(cache, "db", connection)
            evidence, errors = audit_job(reader, job, cache=cache)
        statements = []
        for call in connection.execute.call_args_list:
            statement = call.args[0]
            op = statement.split()[0]
            statements.append(statement if op == "PRAGMA" else op)
        assert not errors
        check(name, evidence)
        assert statements == sql
        assert reader.comparison_inputs.call_count == 1
        assert reader.qualification_window.call_count == 1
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


def test_recipient_needs_a_verdict_for_each_package(tmp_path):
    root, jobs = panel(tmp_path, full=False)
    reader = _native.CatalogReader(str(root))
    with closing(Store(tmp_path / "tested.sqlite")) as cache:
        check("signed20", audit_job(reader, jobs["signed20"], cache=cache)[0])
        # A different package for exactly the same recipient needs its own verdict.
        job = dict(jobs["wide100"], prompt=jobs["signed20"]["prompt"])
        evidence, errors = audit_job(reader, job, cache=cache)
        assert not errors
        assert evidence["qualification"]["stop_reason"] == "mismatch"
        assert evidence["qualification"]["matched"] == 0
        assert cache.stats["qualification.misses"] == 2


def test_recipient_rereads_changed_or_missing_original(tmp_path):
    root, jobs = panel(tmp_path, full=False)
    reader = _native.CatalogReader(str(root))
    job = jobs["signed20"]
    with closing(Store(tmp_path / "tested.sqlite")) as cache:
        evidence = audit_job(reader, job, cache=cache)[0]
        check("signed20", evidence)
        path = root / "git-bfiles" / evidence["qualification"]["source_id"].split(":")[1]
        original = path.read_bytes()
        path.write_bytes(original[:-10])
        changed = audit_job(reader, job, cache=cache)[0]
        assert qualification.unresolved(changed["qualification"])
        path.rename(root / "removed")
        missing = audit_job(reader, job, cache=cache)[0]
        assert qualification.unresolved(missing["qualification"])
        path.write_bytes(original)
        check("signed20", audit_job(reader, job, cache=cache)[0])


def test_changed_window_cannot_be_saved_under_a_previous_identity(tmp_path):
    root, jobs = panel(tmp_path, full=False)
    job = jobs["signed20"]
    native = _native.CatalogReader(str(root))
    reader = Mock(wraps=native, revision=native.revision)
    identity = native.reuse_identity(job["prompt"]["entry"], native.revision)
    reader.reuse_identity.side_effect = [identity, "moved", "moved", "moved"]
    with closing(Store(tmp_path / "tested.sqlite")) as cache:
        evidence = audit_job(reader, job, cache=cache)[0]
        assert evidence["rewrite"]["retry"]
        assert qualification.unresolved(evidence["qualification"])
        reader.reuse_identity.side_effect = None
        check("signed20", audit_job(reader, job, cache=cache)[0])
        assert reader.comparison_inputs.call_count == 2
        assert reader.qualification_window.call_count == 2


def test_recipient_comparison_supplies_fresh_lineage_and_extension(tmp_path):
    root, jobs = panel(tmp_path, full=False)
    reader = _native.CatalogReader(str(root))
    with closing(Store(tmp_path / "tested.sqlite")) as cache:
        def run():
            evidence, errors = audit_job(reader, jobs["signed20"], cache=cache)
            assert not errors
            check("signed20", evidence)
            return evidence

        old = run()
        old["rewrite"]["inputs"]["source_id"] = "edited"
        old["qualification"]["checked_indices"].clear()
        old["qualification"]["possible_extension"]["value"] = "edited"
        run()
        assert cache.stats["qualification.hot_hits"] == 1
        assert cache.stats["comparison.hot_hits"] == 1


def test_overlapping_routes_keep_both_receipts_on_a_shared_miss(tmp_path):
    root, jobs = panel(tmp_path, full=False)
    path = tmp_path / "tested.sqlite"
    overlap = Barrier(2)

    def submit(route):
        job = dict(jobs["signed20"], origin={"route": route})
        reader = _native.CatalogReader(str(root))
        published = []
        owner = SimpleNamespace(timing=None, on_verified=published.append)
        with closing(Store(path)) as cache:
            lookup = cache.get

            def simultaneous(stage, key):
                value = lookup(stage, key)
                assert value is None
                overlap.wait(timeout=30)
                return value

            cache.get = simultaneous
            evidence, errors = audit_job(reader, job, cache=cache)
            assert not errors
            check("signed20", evidence)
            Workers.publish_audit(owner, route, job, evidence)
            assert len(published) == 1
            return published[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        direct, cross = pool.map(submit, ("admit", "cross_admit"))
    assert direct.pop("origin")["route"] == "admit"
    assert cross.pop("origin")["route"] == "cross_admit"
    assert direct == cross
    with closing(Store(path)) as reopened:
        assert reopened.db.execute("SELECT count(*) FROM completed").fetchone() == (3,)
        reader = _native.CatalogReader(str(root))
        check("signed20", audit_job(reader, jobs["signed20"], cache=reopened)[0])
        assert reopened.stats["qualification.durable_hits"] == 1


def test_reassess_requires_a_proven_ordered_prefix(catalog, monkeypatch):
    from oeis_learn import evidence, rewrite

    entry = "A000001"
    pairs = [(i * 2, i * 2) for i in range(50)]

    def pinned(name, rows):
        root = catalog({entry: rows}, name=name, revision=name)
        reader = _native.CatalogReader(str(root))
        return reader, json.loads(reader.prompt(entry))

    original, prompt = pinned("old", pairs)
    structure = "(program (return $index))"
    guest = _native.guest_bytes()
    pkg = json.loads(_native.frozen_package(structure, []))
    prior = rewrite.review(original, prompt, structure, [], pkg, guest, rules=[])
    binding = prior["rewrite"]["original"]
    previous = prior["qualification"]
    assert previous["eligible"]

    def assess(name, rows, **changes):
        reader, current = pinned(name, rows)
        kwargs = dict(previous_prompt=prompt["terms"], previous_binding=binding, guest=guest,
                      history=prior["rewrite"], old_reader=original)
        kwargs.update(changes)
        return evidence.reassess(reader, entry, current["terms"], binding, previous, **kwargs)

    monkeypatch.setattr(_native, "execute_frozen", lambda *args: pytest.fail("unexpected execution"))
    fresh = assess("new", pairs, old_reader=None)
    assert fresh["status"] == "reusable" and fresh["prefix"] == 50
    assert fresh["check"]["eligible"] and fresh["check"]["coverage"]["revision"] == "new"
    for name, changed, prefix in [
        ("extend", [*pairs, (100, 100)], 50),
        ("correct", [*pairs[:35], (70, 0), *pairs[36:]], 35),
        ("insert", [*pairs[:35], (69, 69), *pairs[35:]], 35),
        ("shorten", pairs[:43], 43),
        ("new-split", pairs[1:], 0),
    ]:
        decision = assess(name, changed)
        assert decision["status"] == "pending" and decision["prefix"] == prefix
        assert decision["check"] is None
    assert assess("missing-history", pairs, history=None)["status"] == "pending"
    assert assess("revoked", pairs, revoked=True)["status"] == "pending"
    changed = json.loads(json.dumps(binding))
    changed["executable"]["rules"]["fuel"] += 1
    assert assess("budget", pairs, previous_binding=changed)["prefix"] == 0
    bad = assess("wrong-source", [*pairs[:-1], (98, 0)], old_reader=None)
    assert bad["status"] == "pending" and bad["prefix"] == 0


def test_reassessment_continues_at_authenticated_suffix(catalog, tmp_path):
    from oeis_learn import attribution, evidence, matching, qualification, rewrite
    from oeis_learn.tested import TestedStore

    entry = "A000001"
    rows = [(i, i) for i in range(46)]
    old = _native.CatalogReader(str(catalog({entry: rows[:40]}, name="old", revision="old")))
    prompt = json.loads(old.prompt(entry))
    structure = "(program (return $index))"
    guest = _native.guest_bytes()
    package = json.loads(_native.frozen_package(structure, []))
    prior = rewrite.review(old, prompt, structure, [], package, guest, rules=[])
    root = catalog({entry: rows}, name="append", revision="append")
    directory = tmp_path / "visible"
    snapshot = matching.project_catalog(root, directory)
    receipt = matching.build_ranges(directory, snapshot)
    with matching.open_ranges(directory, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot, rules=[], policy="prefix-fuel/v1")
    batch.register(run="source", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/1",
                   structure=structure, assignment=[])
    group, = batch.start()
    assert group.advance(20)["survivors"] == [entry]
    store = TestedStore(tmp_path / "tested.sqlite")
    try:
        verifier = qualification.OriginalVerifier(root, snapshot, store)
        reassessed = evidence.reassess(
            verifier.reader, entry, index.prompt(entry), group.binding, prior["qualification"],
            previous_prompt=prompt["terms"], previous_binding=prior["rewrite"]["original"],
            guest=guest, history=prior["rewrite"], old_reader=old)
        assert reassessed["status"] == "pending" and reassessed["prefix"] == 40
        assert reassessed["check"] is None and reassessed["checkpoint"]
        proof = reassessed["checkpoint"]
        damaged = json.loads(proof)
        damaged[1]["pending"][entry]["matched"] += 1
        with pytest.raises(ValueError, match="checkpoint"):
            verifier.start(group, checkpoint=json.dumps(damaged), escalating=True)
        resumed = verifier.start(group, checkpoint=proof, escalating=True)
        tail = resumed.advance(6)
        assert tail["positions"] == tail["new_calls"] == 6
        assert tail["checks"][entry]["eligible"] and tail["checks"][entry]["matched"] == 46
    finally:
        store.close()
