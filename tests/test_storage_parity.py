"""Golden controls independent of migration readers and publication decisions."""

import copy
import hashlib
import json
from collections import Counter

import pytest

from fixtures.evaluation import evaluate
from fixtures.storage import expected, occurrences
from fixtures.storage_oracle import capture, compare, digest
from oeis_learn import migration


def test_reporting_approval_is_scoped_to_the_authenticated_period_and_nothing_else():
    from contextlib import closing
    from types import SimpleNamespace
    from fixtures.storage_oracle import compare_reporting
    from fixtures.storage_variety import estimated_observer
    from oeis_learn import _native
    from oeis_learn.novelty import Novelty

    exact = Novelty()
    bounded = estimated_observer(exact.period)
    draws = ["(program (return $index))", "invalid", "(program (return (add $index (int 0))))"]
    prompt = {"entry": "A000001", "terms": [["1", "1"]]}
    with closing(_native.Store(":memory:")) as db:
        db.executescript("""
            CREATE TABLE templates(period, digest, PRIMARY KEY(period, digest));
            CREATE TABLE proposal_templates(period, digest, generation, PRIMARY KEY(period, digest));
        """)
        exact.attach(SimpleNamespace(generation=0, db=db))
        for draw in draws:
            for observer in (exact, bounded):
                observer.record(prompt, 32, draw, (5., 1000, False), allocation=SimpleNamespace(identity="v1"))
        keys = [k for k, in db.execute("SELECT digest FROM templates")]

    def projection(observer):
        saved = observer.snapshot()
        return dict(scope=dict(generation=2), observer=saved,
                    continuation=dict(random_proposals=digest(saved), learner="weights", rng="after",
                                      pending_search="pending", allocation="v1"),
                    summary=dict(random_proposals=observer.report(), steps=5), draws=list(draws),
                    fit_inputs=[prompt], retry=dict(key="attempt", result=b"failure"),
                    credit=[("origin", 2)], evidence=["result"], applied=[5])

    approval = dict(period=exact.period, generation=2, method="hll-v1",
                    commitment=exact.snapshot()["template_digest"])
    base, trial = projection(exact), projection(bounded)
    compare_reporting(base, trial, keys, **approval)
    with pytest.raises(AssertionError):
        compare(base, trial)  # No implicit exception for any difference.
    with pytest.raises(AssertionError):
        compare_reporting(base, trial, [keys[0], "b"*64], **approval)
    for field, value in (("period", "elsewhere"), ("generation", 1), ("method", "future"),
                         ("commitment", "unapproved")):
        with pytest.raises(AssertionError):
            compare_reporting(base, trial, keys, **dict(approval, **{field: value}))

    for path in (("observer", "history", 0), ("observer", "template_variety"),
                 ("observer", "counts", "raw_draws"), ("summary", "random_proposals", "exact_repeats"),
                 ("summary", "random_proposals", "estimated_canonical_submissions"), ("summary", "steps"),
                 ("continuation", "rng"), ("continuation", "learner"), ("continuation", "pending_search"),
                 ("continuation", "allocation"), ("continuation", "random_proposals"),
                 ("draws", 0), ("fit_inputs", 0), ("retry", "result"), ("credit", 0),
                 ("evidence", 0), ("applied", 0)):
        other = copy.deepcopy(trial)
        obj = other
        for part in path[:-1]:
            obj = obj[part]
        obj[path[-1]] = "mutated"
        if path[0] == "observer":
            other["continuation"]["random_proposals"] = digest(other["observer"])
        with pytest.raises(AssertionError):
            compare_reporting(base, other, keys, **approval)


@pytest.mark.parametrize("case", ["repeat", "unique", "skewed", "legacy", "mixed"])
def test_generator(case):
    counts = Counter()
    bindings = set()
    for i, item in enumerate(occurrences(case), 1):
        assert item.cursor == i
        counts[item.outcome] += 1
        bindings.add(item.binding)
    assert expected(case) == dict(attempts=i, fitted=i-counts["failed"],
                                  **{k: counts[k] for k in ("eligible", "miss", "failed", "pending")})
    assert len(bindings) == dict(repeat=1, unique=i, mixed=8 + 6 * i // 16 + 1,
                                 legacy=64, skewed=len(bindings))[case]
    if case == "skewed":
        assert item.length == 10001 and 1 < len(bindings) < i // 10


def test_typed_projection_is_unambiguous():
    assert digest(b"abc") != digest(["binary", "616263"])
    assert digest({1: "value"}) != digest({"1": "value"})
    assert digest([1, "2"]) != digest((1, "2"))


def test_golden(stopped_publication, tmp_path):
    source = stopped_publication
    with migration._read(source.state) as saved:
        before = capture(saved)
        control = list(migration._legacy_events(saved))
        assert [row[0] for row in control] == [event["key"] for event in before["events"]]
        for event, (_, data, guest, _) in zip(before["events"], control, strict=True):
            assert event["binding"] == data["binding"]
            assert event["guest"] == guest
            check = dict(data["qualification"], checked_indices=list(data["qualification"]["checked_indices"]))
            assert digest(event["payload"]["qualification"]) == digest(check)
            assert event["history"] == data["history"]
    assert len(before["events"]) == 5
    failed = before["events"][2]
    assert failed["payload"]["qualification"]["first_failure"]["actual"] == "0"
    for change in ("missing", "failure", "credit", "order", "empty", "guest"):
        other = copy.deepcopy(before)
        events = other["events"]
        match change:
            case "missing":
                events.pop()
            case "failure":
                events[2]["payload"]["qualification"]["first_failure"]["actual"] = "2"
            case "credit":
                other["credit"].append(other["credit"][0])
            case "order":
                events.reverse()
            case "empty":
                events[0]["payload"]["attempt"] = None
            case "guest":
                events[0]["guest"] += b"x"
        with pytest.raises(AssertionError, match="events|credit"):
            compare(before, other)

    independent = evaluate(source.catalog, before["events"][1]["binding"]["executable"])
    assert independent["checks"]["A000001"]["matched"] == 32
    dest = tmp_path / "installed"
    report = migration._convert(source.state, source.catalog, dest, workers=1)
    migration._convert(source.state, source.catalog, dest, report["digest"], workers=1)
    with migration._read(dest) as current:
        golden = capture(current)
        assert [e[:4] for e in golden["events"]] == [e["key"] for e in before["events"]]
        from fixtures.storage_oracle import verify_format6_import
        verify_format6_import(before, golden)
        changed = copy.deepcopy(golden)
        fields = list(changed["events"][2])
        bad = json.loads(fields[8])
        bad["qualification"]["stop_reason"] = "source_end"
        fields[8] = json.dumps(bad)
        changed["events"][2] = tuple(fields)
        changed["roots"] = digest(changed["events"])
        with pytest.raises(AssertionError, match="qualification"):
            verify_format6_import(before, changed)
        compare(golden, capture(current))
        assert golden["continuation"]["learner"] == before["continuation"]["learner"]
        assert json.dumps(golden["roots"])


def test_reversed_arrivals_preserve_verdicts_and_replay_their_own_roots(catalog, tmp_path):
    from contextlib import closing
    from fixtures.publication import evaluated
    from fixtures.storage_replay import Trace
    from oeis_learn import _native, publication

    snapshot, prepare = evaluated(catalog, tmp_path)
    batches = [publication.prepare(*prepare()), publication.prepare(*prepare(2, assignment=["40", "1"]))]
    results = []
    for sequence in (batches, batches[::-1]):
        with closing(_native.Store("")) as db:
            publisher = publication.Publisher(db, snapshot)
            replay = Trace()
            replay.snapshot = publisher.snapshot
            for batch in sequence:
                publisher.publish(batch)
                replay.actions.append(("publish", batch, ()))
            assert replay.replay() == publisher.verify()
            results.append(list(db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2")))
            replay.actions.pop()
            assert replay.replay() != publisher.verify()
    assert results[0] == results[1] and results[0]


def test_generated_occurrences_through_real_readers(catalog, tmp_path):
    from contextlib import closing
    from itertools import islice
    import sqlite3
    from types import SimpleNamespace
    from fixtures.admission import indexed, fitted
    from fixtures.format6 import SCHEMA, _events
    from fixtures.storage_oracle import legacy
    from oeis_learn import _native

    mixed = list(occurrences("mixed", 32))
    targets = {item.name: list(item.pairs()) for item in mixed}
    assert len(targets) == 2
    root = catalog(targets)
    index, snapshot = indexed(root, tmp_path / "projection")
    actual = Counter()
    for item in mixed:
        offer = item.offered()
        assert targets[item.name] == list(item.pairs())
        if offer is None:
            actual["failed"] += 1
            continue
        group = fitted(index, snapshot, offer)
        assert group.advance(100)["complete"]
        recipients = set(group.recipients)
        assert recipients == (set(targets) if item.outcome == "eligible" else set())
        actual["hit" if recipients else "miss"] += 1
    assert actual == dict(hit=24, miss=4, failed=4)

    data = list(islice(occurrences("legacy"), 66))
    data += list(islice(occurrences("legacy"), 39618, 39620))
    targets = {item.name: list(item.pairs()) for item in data}
    assert len({tuple(i for i, _ in rows) for rows in targets.values()}) == 64
    from fixtures.catalog import fixture_catalog
    path = tmp_path / "signed"
    path.mkdir()
    reader = _native.CatalogReader(str(fixture_catalog(path)(targets)))
    with closing(sqlite3.connect(":memory:")) as db, closing(sqlite3.connect(":memory:")) as history:
        db.executescript(SCHEMA)
        history.execute("CREATE TABLE rewrites(id TEXT PRIMARY KEY,data BLOB)")
        for item in data:
            prompt = json.loads(reader.prompt(item.name))
            _events(db, history, prompt, occurrence=item)
        source = SimpleNamespace(db=db, history=history, receipt=dict(generation=1, catalog_revision=reader.revision),
                                 summary=dict(verified_structures=64))
        rows = list(migration._legacy_events(source))
        assert len(rows) == len(data)
        for item, (key, record, _, _) in zip(data, rows, strict=True):
            assert key[2] == item.name and record["attempt"] == item.cursor
            assert record["binding"]["assignment"] == item.offered()["assignment"]
            assert (record["history"] is None) == (item.outcome == "pending")
            assert list(record["qualification"]["checked_indices"]) == [str(i) for i, _ in item.pairs()]
        assert len({row[0][0] for row in rows}) == len(rows)
        assert [item["key"] for item in legacy(source)] == [row[0] for row in rows]


def test_closed_format6_cut_counts_each_reachable_asset_once(stopped_publication):
    from fixtures.storage_oracle import source_graph
    from scripts.profile_storage import format6_inventory

    root = stopped_publication.state
    with migration._read(root) as source:
        graph = source_graph(source)
    snapshot = format6_inventory(root)
    assert snapshot["graph"] == graph
    assert graph["events"] == 5 and graph["representatives"] == 3
    assert graph["objects"] == 35 and graph["history"] == 5
    assert snapshot["producer"] == "02dd7c95"
    assert snapshot["catalog"] and snapshot["templates"] == 0
    assert {row["role"] for row in snapshot["files"]} == {"archive", "lineage"}
    (root / "unused.sqlite").write_bytes(b"x" * 65536)
    assert format6_inventory(root) == snapshot

    # Physical corruption cannot be hidden by a join which silently drops the row.
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(root / "archive.sqlite")) as db, db:
        db.execute("DELETE FROM clean_objects WHERE id=1")
    with pytest.raises(ValueError, match="(seal|object)"):
        format6_inventory(root)


def test_source_graph_counts_history_references_and_rejects_changed_bytes(stopped_publication):
    from fixtures.storage_oracle import source_graph
    from contextlib import closing
    import sqlite3

    root = stopped_publication.state
    lineage = root / "history/lineage.sqlite"
    with closing(sqlite3.connect(lineage)) as db, db:
        db.execute("DELETE FROM rewrites WHERE rowid=1")
        db.execute("INSERT INTO rewrites VALUES('extra',zeroblob(10000))")
    with migration._read(root) as source:
        graph = source_graph(source)
        assert graph["history"] == 4 and graph["missing"] == 1
        assert graph["unreferenced"]["rewrites"] == 1
    with closing(sqlite3.connect(lineage)) as db, db:
        db.execute("UPDATE rewrites SET data=x'00' WHERE rowid=2")
    with migration._read(root) as source, pytest.raises(ValueError, match="history"):
        source_graph(source)


def test_signed_sample_preserves_program_and_result_sharing(catalog, tmp_path):
    from scripts.profile_storage import checked_layouts, format6_inventory
    from fixtures.format6 import stopped

    old = stopped(catalog, tmp_path, sample="balanced", shared=2048)
    inventory = format6_inventory(old.state)
    assert inventory["templates"] == round(2048 * 34837741 / 29970545)
    graph = inventory["graph"]
    assert graph["events"] == 2048
    assert graph["results"] == graph["representatives"] == 1069
    assert graph["programs"] == graph["history"] == 596
    assert not graph["missing"] and not graph["unreferenced"]
    with migration._read(old.state) as source:
        sample = checked_layouts(source.db)
        assert sample["generations"] == source.receipt["generation"] == 45
        assert sample["distinct_layouts"] == 177 and sample["entries"] == 1069
        assert sample["events"] == {"contiguous": 2048}
        assert sample["position_json_bytes"]["all"] == 3982985


def test_shared_publication_keeps_occurrences_instead_of_expanding_results(catalog, tmp_path):
    from fixtures.format6 import stopped
    from scripts.profile_storage import format6_inventory

    case = stopped(catalog, tmp_path, shared=130)
    inventory = format6_inventory(case.state)
    assert inventory["graph"] == dict(events=130, representatives=64, results=64, programs=64,
                                    rules=1, guests=1, objects=448, history=64, missing=0,
                                    order=inventory["graph"]["order"], unreferenced={})
    with migration._read(case.state) as source:
        events = list(migration._legacy_events(source))
        assert [data["attempt"] for key, data, *_ in events] == list(range(1, 131))
        assert events[0][0][0] != events[64][0][0] and events[0][1]["binding"] == events[64][1]["binding"]


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_checked_source_uses_each_canonical_record_and_shared_guest_once(tmp_path, layout, monkeypatch):
    from contextlib import closing
    from oeis_learn import _native, evidence_store as store

    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    pins, guest = b"pins", b"fixture guest"
    data = dict(binding=dict(executable=dict(wasm=[0, 255])), guest_sha256=hashlib.sha256(guest).hexdigest(),
                history=None, prompt=[], qualification=dict(matched=0), origin={"key": ["☃", False, -0.0]})
    decision = dict(status="pending", reason="unfinished", prefix=0)
    rows = [(((f"{i:064x}", 1, "A", 0), data, decision, None), guest, " {}") for i in (1, 2)]
    inputs = [(record[:2]+(None,), raw, extra) for record, raw, extra in rows]
    calls = Counter()
    encode = store.encode

    def counted(value):
        if isinstance(value, tuple) and len(value) == 2 and value[1] == data:
            calls["source"] += 1
        return encode(value)

    def hashed(value=b""):
        if value == guest:
            calls["guest"] += 1
        return hashlib.sha256(value)

    with closing(_native.Store(tmp_path/"index.sqlite")) as db:
        _native.create_evidence_store(db)
        groups = store._groups(rows, None, 2, store.Progress(), hashlib.sha256(pins).digest())
        _, _, chain = store._commit(db, tmp_path, layout, 1, 1, groups, lambda _: None, shard=1)

        def verify(source):
            return store._verify(db, tmp_path, layout, pins, 1, inputs=iter(source))

        with monkeypatch.context() as m:
            m.setattr(store, "encode", counted)
            m.setattr(store, "sha256", hashed)
            assert verify(inputs) == (2, 1, chain)
            assert calls == {"source": 2, "guest": 1}

        task, _, extra = inputs[1]
        # Python equality alone misses these changes in the canonical bytes.
        changed = dict(data, origin={"key": ["☃", 0, 0.0]})
        assert changed == data
        for replacement in (((task[0], changed, None), guest, extra),
                            (task, guest, "{}"), (task, b"wrong", extra), inputs[0]):
            with pytest.raises(ValueError, match="source and committed event disagree"):
                verify([inputs[0], replacement])
        with pytest.raises(ValueError, match="source and committed event disagree"):
            verify(inputs[:1])
        join = store._join

        def wrong_claim(*args, **kwargs):
            record, raw, extra = join(*args, **kwargs)
            if record[0] == rows[1][0][0]:
                record[1]["guest_sha256"] = "0"*64
            return record, raw, extra

        monkeypatch.setattr(store, "_join", wrong_claim)
        with pytest.raises(ValueError, match="changed guest"):
            verify(inputs)


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_evidence_layout_fallback_and_field_presence(tmp_path, layout):
    from contextlib import closing
    from oeis_learn import _native, evidence_store as store

    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    guest = b"\0\xff"
    binding = dict(structure="x", executable=dict(wasm=[0, 255]))
    original = dict(binding=binding, guest_sha256=hashlib.sha256(guest).hexdigest(), prompt=[["-1", "0"]],
                    history=dict(original=binding, proposed=None, selected=dict(binding, structure="y")),
                    qualification=dict(checked_indices=["-1", "00", "8"*5001, "+3"], matched=1))
    decisions = dict(status="pending", reason="changed", prefix=1)
    records = [(((f"{n:064x}", 1, "A", 0), data, decisions, None), guest, extra)
               for n, data, extra in ((1, original, "{}"), (2, dict(original, origin=None), ' {"origin":null}'))]
    with closing(_native.Store(tmp_path/"index.sqlite")) as db:
        _native.create_evidence_store(db)
        groups = store._groups(records, None, len(records), store.Progress(), b"")
        _, count, chain = store._commit(db, tmp_path, layout, 1, 1, groups, lambda _: None, shard=1)
        assert count == len(records)
        assert store._read_block(db, tmp_path, 1, layout, prior_chain=b"") == (records, chain)
        with pytest.raises(ValueError, match="changed committed range"):
            store._read_block(db, tmp_path, 1, layout, prior_chain=b"wrong")
        db.execute("UPDATE evidence_blocks SET first_ordinal=2")
        with pytest.raises(ValueError, match="ordinal"):
            store._read_block(db, tmp_path, 1, layout, first_expected=1)
        db.execute("UPDATE evidence_blocks SET first_ordinal=1, digest=zeroblob(32)")
        with pytest.raises(ValueError, match="digest"):
            store._read_block(db, tmp_path, 1, layout)


def test_dependency_graph_preserves_sparse_generations_and_rowid_gaps(stopped_publication):
    from contextlib import closing
    from types import SimpleNamespace
    import sqlite3
    from fixtures.storage_oracle import source_graph

    # Isolate the graph walk from seal verification. Such an edited copy
    # could not pass format6_inventory as an authenticated input.
    with migration._read(stopped_publication.state) as old, closing(sqlite3.connect(":memory:")) as copy:
        before = source_graph(old)
        old.db.backup(copy)
        copy.execute("UPDATE clean_events SET rowid=10*rowid, generation=100 WHERE generation=2")
        source = SimpleNamespace(db=copy, publisher=None, history=old.history,
                                 receipt=dict(old.receipt, generation=100))
        after = source_graph(source)
        assert after["order"] != before["order"]
        assert after == dict(before, order=after["order"])
        copy.execute("UPDATE clean_events SET result=99999 WHERE rowid=1")
        with pytest.raises(ValueError, match="dangling"):
            source_graph(source)


def test_columnar_references_require_exact_bytes():
    import copy
    from oeis_learn import evidence_parquet as columns
    from oeis_learn.tested import encode

    prompt = [["0", "0"]]
    proof = dict(coverage=dict(source_id="a", count=1))
    detail = dict(origin=dict(x=1), proposal=dict(origin=dict(x=True), prompt=dict(terms=prompt)),
                  publication=dict(prompts={"A": prompt}, checks={"A": dict(coverage=proof["coverage"], source_id="b")}))
    expected = encode(detail)
    encoded = copy.deepcopy(detail)
    columns.factor(encoded, "A", prompt, proof)
    assert "coverage" not in encoded["publication"][0]["checks"]["A"]
    assert encoded["proposal"][0]["origin"] == dict(x=True)
    columns.expand(encoded, "A", prompt, proof)
    assert encode(encoded) == expected
    assert encode(detail) == expected

def test_complete_historical_inventory_survives_direct_install(catalog, tmp_path):
    import sqlite3
    from contextlib import closing
    from fixtures.format6 import stopped
    from fixtures.storage_oracle import historical_inventory, legacy

    old = stopped(catalog, tmp_path, optional=True)
    with migration._read(old.state) as source:
        records = list(legacy(source))
        metadata = historical_inventory(source.db)
    target, stage = tmp_path/"installed", tmp_path/"stage"
    args = old.state, old.catalog, target
    preview = migration.migrate(*args, stage=stage, layout="sqlite", rows=2)
    migration.migrate(*args, preview["digest"], stage=stage)
    with closing(sqlite3.connect(target/"history/epoch-0/archive.sqlite")) as original:
        assert historical_inventory(original) == metadata
    with migration._read(target) as active:
        assert any(not r["key"][3] and not r["payload"]["qualification"]["eligible"] for r in records)
        for ((key, data, _, _), guest, extra), r in zip(active.evidence.envelopes(), records, strict=True):
            assert key == r["key"] and guest == r["guest"] and extra == r["original"][0]
            assert data["binding"] == r["binding"] and data["history"] == r["history"]
            assert data["qualification"] == r["payload"]["qualification"]
            assert data["prompt"] == r["payload"]["prompt"]
            present = json.loads(extra)
            for field in ("threshold_observations", "rebuild_input", "loop_witness", "loop_witness_policy"):
                assert (field in present) == bool(key[3])
                if key[3]:
                    assert present[field] == r["payload"][field]
        assert list(active.db.execute("""SELECT period,digest,source_generation FROM template_history
                                     ORDER BY period,digest""")) == metadata["proposal_templates"]


def test_receipt_oracle_rejects_omissions_and_changed_outcomes(tmp_path):
    from contextlib import closing
    from fixtures.admission import proposal
    from fixtures.storage_oracle import retention_deliveries, verify_deliveries
    from oeis_learn import _native, compact

    entries = {"A000001": [["0", "1"]]}
    a = dict(proposal(2), assignment=None, terminal_reason="inconsistent")
    b = dict(a, cursor=1, terminal_reason="invalid_operation")
    trace = list(retention_deliveries([a, b, a], entries, "r", ()))
    with closing(_native.Store(tmp_path / "work")) as db:
        db.initialize_work()
        compact.enable_live_trial(db, receipts=True, terminal=True)
        with compact.publication_transaction(db):
            messages = [(json.loads(raw)["id"], raw) for _, raw in trace]
            assert _native.admit_proposals(db, messages, True) == [True, True, False]
        verified = verify_deliveries(db, trace)
        assert [entry[4] for entry in verified] == [2, 1]
        for mutation in (trace[:1], trace[1:], [(False, trace[0][1]), trace[1]],
                         list(retention_deliveries([dict(a, terminal_reason="timeout"), b], entries, "r", ()))):
            with pytest.raises(ValueError, match="delivery"):
                verify_deliveries(db, mutation)
        for change in ("DELETE FROM proposals_seen WHERE ordinal=2",
                       "UPDATE proposals_seen SET outcome='invalid_source' WHERE ordinal=1"):
            db.execute("BEGIN")
            db.execute(change)
            with pytest.raises(ValueError, match="delivery"):
                verify_deliveries(db, trace)
            with pytest.raises(ValueError, match="layout"):
                db.initialize_work()
            db.execute("ROLLBACK")


def test_diagnostic_failures_and_expiry_cannot_change_the_next_update(tmp_path):
    from fixtures.storage_oracle import digest
    from fixtures.storage_replay import retention_replay
    from scripts.compare_storage import RETENTION, retention_review

    reference = retention_replay(tmp_path / "old", terminal=False, hours=0)
    assert reference["diagnostics"]["written"] == 0
    control = retention_replay(tmp_path / "binary", terminal=False, hours=0, mode="binary")
    cases = {"control": reference, "binary": control}
    compare(reference["semantic"], control["semantic"])
    assert control["diagnostics"]["raw_bytes"] == reference["diagnostics"]["raw_bytes"]
    assert control["diagnostics"]["raw_count"] == 3
    for name in ("off", "normal", "changed", "full", "expired", "absent", "inaccessible"):
        # Keep the reduced-payload experiment isolated. Only the production
        # policy is eligible for the entire diagnostic and recovery matrix.
        replay = retention_replay(tmp_path / name, terminal=name == "off", hours=0 if name == "off" else 24,
                                  mode="normal" if name == "off" else name)
        cases[{"off": "disabled", "normal": "default"}.get(name, name)] = replay
        assert replay["source"] == reference["source"]
        compare(reference["semantic"], replay["semantic"])
        detail = replay["diagnostics"]
        assert detail["failures"] == 3 and detail["deliveries"] == 6
        if name == "off":
            assert detail["raw_count"] == 1 and 0 < detail["raw_bytes"] < control["diagnostics"]["raw_bytes"]
        else:
            assert detail["raw_count"] == 3 and detail["raw_bytes"] == control["diagnostics"]["raw_bytes"]
        assert detail["portable"] and detail["next_step"] == detail["portable_next_step"]
        assert detail["conflicts"] == 2
        assert detail["expired_visible"] == 0 and detail["cleanup_stable"]
        assert (detail["written"] == 0) == (name in ("off", "full", "inaccessible"))
        assert (detail["visible"] == 0) == (name in ("off", "expired", "absent", "inaccessible"))
        assert detail["deferred_cleanup"] == (name == "inaccessible")
        assert detail["omitted"] + detail["written"] == detail["failures"]
        for key in ("receipts", "qualification", "feedback", "counters", "reviews", "steps", "learner"):
            with pytest.raises(AssertionError):
                compare(reference["semantic"], dict(replay["semantic"], **{key: None}))
    assert retention_review({name: dict(row, work=digest(row["semantic"]), revision="a"*40,
                                        settings=RETENTION[name]) for name, row in cases.items()})

@pytest.mark.parametrize("missing", [False, True])
def test_streamed_control_matches_expanded_importer(catalog, tmp_path, missing):
    from contextlib import closing
    import sqlite3

    from fixtures.format6 import stopped
    from oeis_learn import review
    from scripts import evidence_pilot as pilot

    old = stopped(catalog, tmp_path, shared=65) if not missing else stopped(catalog, tmp_path)
    if missing:
        with closing(sqlite3.connect(old.state/"history/lineage.sqlite")) as db, db:
            db.execute("DELETE FROM rewrites WHERE rowid=1")
    count = 5 if missing else 65
    ordered, _ = pilot._oracle(tmp_path, count)
    destination = tmp_path/"expanded"
    full = migration._convert(old.state, old.catalog, destination, workers=1)
    assert full["historical"]["missing_originals"] == int(missing)
    migration._convert(old.state, old.catalog, destination, full["digest"], workers=1)
    with migration._read(destination) as source:
        ranked, _ = pilot._ordered(review.sources(source.db, "both"))

    # Neither layout is a dependency of the comparison control.
    pins = pilot.streamed_control(tmp_path, count)
    assert pins == dict(ordered=ordered, expected=full["expected"], historical=full["historical"], ranked=ranked)
    with pytest.raises(ValueError, match="count"):
        pilot.streamed_control(tmp_path, count+1)
