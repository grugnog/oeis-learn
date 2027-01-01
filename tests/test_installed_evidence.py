"""End-to-end tests from a closed format-6 cut to an independent learner."""
from contextlib import closing
import hashlib
import json
import shutil
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from fixtures.format6 import stopped
from fixtures.storage_oracle import capture, compare, inventory, verify_format6_import
from oeis_learn import _native, evidence_store, listing, migration, related, review, state
from oeis_learn.run import Run
from oeis_learn.migration_checks import Checker
from oeis_learn.tested import encode
from scripts.profile_capture import committed_files


def export(source):
    result = capture(source)
    if source.evidence is not None:
        records = list(source.evidence.records())
        histories = {r[3][1]: r[1]["history"] for r in records if r[3]}
        for row in result["selection_history"]:
            row["history"] = encode(histories[row["proposal"]]).decode()
        expanded = []
        for row, (key, data, decision, _) in zip(result["events"], records, strict=True):
            assert row[:4] == key
            data = dict(data, coverage=decision["coverage"], checkpoint=decision.get("checkpoint"))
            expanded.append((*row[:8], encode(data).decode(), row[9]))
        result["events"] = expanded
    return result


def test_occurrence_chain_retains_exact_json_framing():
    previous = b"p"*32
    record = [["identity", 12, "A", False], {"t": "Ω", "f": -0.0}, {}, None]
    for extra in ('{}', '{ "extra": "Ω" }', r'{"s":"\n"}'):
        expected = hashlib.sha256(previous+encode([record, extra])).digest()
        assert evidence_store._advance(previous, encode(record), extra) == expected


def test_repeated_layout_must_still_match_independent_source(stopped_publication, tmp_path):
    old = stopped_publication
    wrong = _native.pack_positions(b'["-1","0","1"]')
    with patch.object(_native, "pack_positions", return_value=wrong):
        with pytest.raises(ValueError, match="source and committed event disagree"):
            migration.migrate(old.state, old.catalog, tmp_path/"installed", stage=tmp_path/"stage",
                              layout="sqlite", rows=2, shard_groups=2)
    assert not (tmp_path/"stage").exists()


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_bad_receipt_cannot_be_published_or_resumed(stopped_publication, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    args = old.state, old.catalog, tmp_path/"installed"
    settings = dict(stage=tmp_path/"stage", layout=layout, rows=2, shard_groups=1)
    check = Checker.check

    def damage(self, task, timings):
        key, result, prepared = check(self, task, timings)
        if prepared:
            prepared[0]["seal"] = "broken"
        return key, result, prepared

    with patch.object(Checker, "check", damage), pytest.raises(ValueError, match="damaged receipt"):
        migration.migrate(*args, **settings)
    assert not args[-1].exists() and not settings["stage"].exists()
    report = migration.migrate(*args, **settings, resume=True)
    assert report["historical"]["events"] == 5


def opening(old, path):
    with migration._read(path) as source:
        events = list(migration._active_events(source))
        order = list(review.sources(source.db, "both"))
    with closing(Run(old.catalog, path, "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
        service = review.Service(run.archive)
        inputs = [service._input(key) for key, *_ in order]
        for verdict, proposal in run.archive.db.execute("SELECT verdict,proposal FROM attested_links ORDER BY audit"):
            inputs.append(service._input(f"current/{verdict}/{proposal}"))
        options = SimpleNamespace(category="qualified", tier=None, catalog=None,
                                  include_keyword=None, exclude_keyword=None)
        # Keep offline verification out of the live read, update and save path.
        with patch.object(evidence_store, "_read_block", side_effect=AssertionError("decoded historical block")):
            inputs.extend(run.archive.donor_parent(*key) for key in run.archive.view.support)
            db = run.archive.db
            inputs.append(list(listing.program_rows(db, run.archive.publisher.generation, options, None)))
            inputs.append(related._archive_donors(db, run.archive.snapshot))
            inputs.extend(run.archive.publisher.verdict(key) for key in run.archive.view.support.values())
            before = run.learner.writer.version
            run.update_learner(8, 8)
            assert run.learner.writer.version > before
            # Compare the same admission boundary. A worker can finish the
            # outstanding fit on either side of an ordinary shutdown save.
            with patch.object(run, "collect_results", return_value=0):
                run.save()
    with migration._read(path) as saved:
        return (events, order, inputs, saved.publisher.verify(), migration._continuation(saved.bundle))


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_direct_install_and_learning(stopped_publication, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    frozen = inventory(old.state)
    oracle = tmp_path / "oracle"
    ref = migration._convert(old.state, old.catalog, oracle)
    migration._convert(old.state, old.catalog, oracle, ref["digest"])
    with migration._read(oracle) as ref_source, migration._read(old.state) as source:
        reference = export(ref_source)
        original = capture(source)
        verify_format6_import(original, reference)
    baseline = opening(old, oracle)
    args = old.state, old.catalog, tmp_path / "installed"
    stage = tmp_path / "stage"
    settings = dict(stage=stage, layout=layout, rows=2, shard_groups=2)

    def interrupt(point):
        if point == "committed":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, **settings, fault=interrupt)
    assert not stage.exists() and not args[-1].exists()
    with pytest.raises(ValueError, match="pins"):
        migration.migrate(*args, **dict(settings, rows=1), resume=True)
    checked = []
    check = Checker.check

    def observe(self, task, timings):
        checked.append(task[0][0])
        return check(self, task, timings)

    with (patch.object(Checker, "check", observe),
          patch.object(migration, "_rebuild", side_effect=AssertionError("expanded intermediate"))):
        report = migration.migrate(*args, **settings, resume=True)
    assert len(checked) == 1
    approved = inventory(stage)
    # Inspect the physical rows independently of the canonical export.
    # Even the hybrid must answer active lookups using only SQLite.
    with closing(sqlite3.connect(stage/"work.sqlite")) as db:
        derived = {"fitted_proposals", "origin_summary", "selection_history", "historical_audits", "attested_links"}
        assert derived <= {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='view'")}
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='fitted_shapes'").fetchall()
        assert db.execute("SELECT structure FROM fitted_evaluations WHERE first_shape=1 ORDER BY structure").fetchall() == (
            db.execute("SELECT DISTINCT structure FROM fitted_evaluations ORDER BY structure").fetchall())
        assert db.execute("SELECT count(*) FROM review_selections").fetchone() == (0,)
        assert db.execute("""SELECT count(*) FROM proposal_keys k JOIN evaluation_sizes s ON s.ref=k.target
                          WHERE k.owner IS NOT NULL AND typeof(k.target)='integer'""").fetchone() == (4,)
        assert db.execute("""SELECT p.id,p.evaluation FROM fitted_proposals p
                EXCEPT SELECT lower(hex(proposal)),lower(hex(evaluation)) FROM evidence_occurrences
                WHERE proposal IS NOT NULL""").fetchall() == []
        assert db.execute("SELECT count(*) FROM evidence_occurrences").fetchone() == (5,)
        columns = {row[1] for row in db.execute("PRAGMA table_info(audit_events)")}
        assert "owner" in columns and columns.isdisjoint({"proposal", "evaluation"})
        assert db.execute("""SELECT count(*) FROM audit_events
            WHERE owner IS NOT NULL AND owner=ordinal""").fetchone() == (4,)
        assert db.execute("""SELECT count(*) FROM fitted_evaluations e JOIN evidence_objects o
            ON o.id=json_extract(e.binding,'$.executable.wasm') AND o.kind='wasm'""").fetchone() == (4,)
        assert db.execute("""SELECT count(*) FROM fitted_proposals p JOIN evidence_objects o
            ON o.id=json_extract(p.data,'$.body') AND o.kind='offer'
            WHERE json_type(p.data,'$.rewrite.selected') IS NULL""").fetchone() == (4,)
        assert db.execute("""SELECT count(*) FROM recipient_verdicts v JOIN evidence_objects o
            ON o.id=json_extract(v.result,'$.coverage') AND o.kind='proof'""").fetchone() == (4,)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert report["historical"] == ref["historical"]
    assert report["expected"] == ref["expected"]
    assert report["stage"]["format"] == 2
    assert len(list(stage.rglob("*.parquet"))) == (2 if layout == "parquet" else 0)
    with pytest.raises(ValueError, match="layout"):
        migration.migrate(*args, report["digest"], stage=stage, layout="sqlite" if layout == "parquet" else "parquet")
    with patch.object(migration, "_prepare", side_effect=AssertionError("rebuilt stage")):
        with patch.object(migration, "_verify", side_effect=InterruptedError):
            with pytest.raises(InterruptedError):
                migration.migrate(*args, report["digest"], stage=stage)
            assert not args[-1].exists()
        for _ in range(2):
            result = migration.migrate(*args, report["digest"], stage=stage)
            assert result["reconciled"] == report["expected"]
    assert inventory(old.state) == frozen and inventory(stage) == approved
    stage.rename(tmp_path / "sealed-offline")
    old.state.rename(tmp_path / "source-offline")
    moved = args[-1].rename(tmp_path / "moved")
    with migration._read(moved) as source:
        installed = export(source)
        compare(reference, installed)
        verify_format6_import(original, installed)
        for event, (key, data, guest, extra) in zip(original["events"], source.evidence.originals(), strict=True):
            assert key == event["key"] and data["binding"] == event["binding"]
            assert (extra, guest) == (event["original"][0], event["guest"])
        rows = list(source.db.execute("SELECT data FROM historical_audits ORDER BY rowid"))
        assert [json.loads(row[0])["evidence_ordinal"] for row in rows] == list(range(1, 6))
        assert source.evidence.page([5, 2, 5])[0] == source.evidence.page([5])[0]
        # Explain the actual native statements on the installed engine. The
        # page and json_each may scan. A repeated pass over every occurrence
        # or a transient index over every origin makes bounded pages quadratic.
        source.db.trace(True)
        assert list(review.sources(source.db, "both"))
        statements = source.db.trace(False)
        inspected = set()
        for statement in statements:
            if "SELECT position,source FROM audit_order" in statement:
                assert "LIMIT 2" in statement
                plan = [row[3] for row in source.db.execute("EXPLAIN QUERY PLAN " + statement, (0, 0))]
                assert any("SEARCH audit_order " in item for item in plan), plan
                inspected.add("ranks")
                continue
            if "WITH page AS MATERIALIZED" in statement:
                # Only the decoded, bounded page crosses into json_each.
                parameters = dict(qualify=0, position=0, size=65, ranks="[1,2,3,4,5]")
                inspected.add("history")
            elif "END AS eligible" in statement and "CROSS JOIN proposal_keys" in statement:
                parameters = (1, 64, 0, 64, 64)
                inspected.add("links")
            else:
                continue
            plan = [row[3] for row in source.db.execute("EXPLAIN QUERY PLAN " + statement, parameters)]
            assert not any(item.startswith(("SCAN o ", "SCAN k", "SCAN review_selections"))
                           or "AUTOMATIC COVERING INDEX" in item for item in plan), plan
        assert inspected == {"ranks", "history", "links"}
        # An origin can support several recipients. Seek the origin, then the
        # exact recipient without scanning all imported owners or verdicts.
        plan = list(source.db.execute("""EXPLAIN QUERY PLAN
            SELECT 1 FROM attested_links WHERE proposal=? AND verdict=?""", ("p", "v")))
        assert not any("SCAN " in row[3] or "AUTOMATIC" in row[3] for row in plan), plan
    from oeis_learn.repack import repack

    for n in (1, 2):
        copy = tmp_path/f"repacked-{n}"
        repack(moved, copy)
        moved = copy
    assert opening(old, moved) == baseline
    assert state.replay(old.catalog, moved, "A000001") == state.replay(old.catalog, oracle, "A000001")
    # A profile clone carries a standalone selected generation. The production
    # store retains an independent fallback even if the newest asset fails.
    points = state.RecoveryPoints(moved)
    head, paths = committed_files(moved)
    clone = tmp_path/"clone"
    for path in paths:
        destination = clone/path.relative_to(moved)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    with migration.CurrentArchive(old.catalog, clone) as copy:
        assert len(list(copy.points.evidence.records())) == 5
    first, _ = points.record(1)
    assert head["generation"] > 1
    if layout == "parquet":
        prior = points.evidence_paths(first)
        newest = points.evidence_paths(head)
        assert len(prior) == len(newest) == 2
        assert all(not x.samefile(y) for x, y in zip(prior, newest, strict=True))
        newest[-1].write_bytes(b"bad")
    else:
        # Reseal the outer bytes. Only the logical reader can detect the
        # missing body inside this otherwise intact SQLite image.
        marker = points._records()[0]
        image = points.root/head["work"]
        with closing(sqlite3.connect(image)) as db, db:
            db.execute("DELETE FROM evidence_objects WHERE kind='offer'")
        changed = points.digest(image)
        image.rename(points.root/changed)
        marker.write_bytes(encode(dict(head, work=changed)))
        marker.rename(points.root/f'{head["generation"]:016d}-{points.digest(marker)}.commit')
    with migration.CurrentArchive(old.catalog, moved) as session:
        assert session.points.head == first
        assert session.points.evidence.page([5])
        assert session.rejected[0][0] == head["generation"]
        if layout == "sqlite":
            assert "invalid active publication" in session.rejected[0][1]


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_repeated_attestations_keep_distinct_owners_and_missing_inputs(catalog, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped(catalog, tmp_path, shared=66)
    # Lose the first original, referenced twice. The second program also
    # appears twice, with two independent offers for the same evaluation.
    with closing(sqlite3.connect(old.state/"history/lineage.sqlite")) as history, history:
        history.execute("DELETE FROM rewrites WHERE rowid=1")
    stage = tmp_path/"preview"
    args = old.state, old.catalog, tmp_path/"installed"
    report = migration.migrate(*args, stage=stage, layout=layout, rows=32, shard_groups=1)
    assert report["historical"]["missing_originals"] == 2
    with closing(_native.Store(stage/"work.sqlite", readonly=True, immutable=True)) as db:
        assert db.execute("""SELECT count(*),count(owner) FROM audit_events""").fetchone() == (66, 64)
        assert db.execute("""SELECT count(*) FROM evidence_occurrences
            WHERE reason='missing_history' AND proposal IS NULL AND evaluation IS NULL""").fetchone() == (2,)
        assert db.execute("""SELECT count(DISTINCT o.identity),count(DISTINCT k.id),count(DISTINCT k.target)
            FROM audit_events o JOIN proposal_keys k ON k.owner=o.owner
            WHERE o.entry='A000002'""").fetchone() == (2, 2, 1)
    migration.migrate(*args, report["digest"], stage=stage)
    with migration._read(args[-1]) as installed:
        reader = installed.evidence
        records = list(reader.records())
        assert reader.page([66, 1, 2, 65, 2]) == [records[i-1] for i in (66, 1, 2, 65, 2)]
        assert sum(prepared is None for _, _, _, prepared in records) == 2
        assert installed.publisher.verify() == report["expected"]["roots"]

        # A valid foreign key for a different program must not redirect
        # an occurrence, even when every ordinal and row count is intact.
        installed.db.execute("BEGIN IMMEDIATE")
        try:
            installed.db.execute("""UPDATE audit_events SET owner=(
                SELECT min(owner) FROM audit_events WHERE entry='A000002') WHERE entry='A000003'""")
            assert not installed.db.execute("PRAGMA foreign_key_check").fetchall()
            with pytest.raises(ValueError, match="changed|invalid"):
                reader.verify()
        finally:
            installed.db.execute("ROLLBACK")


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_revocation_and_extended_catalog(catalog, tmp_path, monkeypatch, layout):
    """Format 6 has no revocation table. Revoke an imported rewrite after installation."""
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    from fixtures.drivers import drain_checks
    from fixtures.publication import IDENTITY
    from oeis_learn import attribution, rewrite_failures
    from oeis_learn.evaluation import unpack

    old = stopped(catalog, tmp_path, length=64, simplified=True)
    args = old.state, old.catalog, tmp_path/"installed"
    stage = tmp_path/"stage"

    def interrupt(phase):
        if phase == "committed":
            raise InterruptedError

    frozen = inventory(old.state)
    settings = dict(stage=stage, layout=layout, rows=2, shard_groups=1, workers=2)
    with patch.object(migration, "_rebuild", side_effect=AssertionError("expanded intermediate")):
        with pytest.raises(InterruptedError):
            migration.migrate(*args, **settings, fault=interrupt)
        report = migration.migrate(*args, **settings, resume=True)
        sealed = inventory(stage)
        with patch.object(migration, "_prepare", side_effect=AssertionError("rebuilt approved stage")):
            for _ in range(2):
                migration.migrate(*args, report["digest"], stage=stage)
    assert frozen == inventory(old.state) and sealed == inventory(stage)
    with migration._read(old.state) as source, migration._read(args[-1]) as installed:
        original = capture(source)
        verify_format6_import(original, export(installed))
        history = next(row["history"] for row in original["events"] if row["binding"]["structure"] == IDENTITY)

    if layout == "sqlite":
        with migration._read(args[-1]) as source:
            record = next(source.evidence.records())
            proposal = record[3][1]
            binding = record[1]["binding"]
            select = source.evidence.selection
            assert select(1, proposal, binding) == record[1]["history"]
            with pytest.raises(ValueError, match="selection"):
                select(1, "0"*64, binding)
            source.db.execute("BEGIN IMMEDIATE")
            try:
                source.db.execute("UPDATE audit_events SET selection=proof WHERE ordinal=1")
                with pytest.raises(ValueError, match="selection"):
                    select(1, proposal, binding)
                with pytest.raises(ValueError, match="projection"):
                    source.evidence.verify()
            finally:
                source.db.execute("ROLLBACK")

    entry = "A000001"
    padded = "(program (return (add $index (int 0))))"
    normalize = _native.normalize

    def faulty(structure, rules, assignment):
        result = json.loads(normalize(structure, rules, assignment))
        if structure == padded and "add-zero" in rules:
            result["structure"] = "(program (return (int 0)))"
        return json.dumps(result)

    with Run(old.catalog, args[-1], "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
        session = run.archive
        parent = session.donor_parent(entry, IDENTITY)
        assert parent["refit"] == dict(proposal=parent["proposal"], structure=padded,
                                       selected=dict(structure=IDENTITY, assignment=[]),
                                       slot_map=history["slot_map"], preconditions=dict(assignment=[]),
                                       trace=history["trace"], version=history["version"])
        with monkeypatch.context() as patcher:
            patcher.setattr(_native, "normalize", faulty)
            session.enqueue([dict(run="new", cursor=13, entry=entry, origin=attribution.origin("model"),
                                  model_version=2, solver="fast", policy="fit", rng_ref="new/13",
                                  structure=padded, assignment=[])])
            drain_checks(session)
        session.refresh()
        saved, = session.db.execute("SELECT data FROM original_rechecks WHERE proposal=?",
                                    (parent["proposal"],)).fetchone()
        assert json.loads(saved)["rewrite"]["original"]["structure"] == padded

    from oeis_learn.repack import repack

    for n in (1, 2):
        copy = tmp_path/f"copy-{n}"
        repack(args[-1], copy)
        args = old.state, old.catalog, copy

    new = catalog({entry: [(n, n) for n in range(81)]}, name="longer", revision="longer")
    dest = tmp_path/"activated"
    stage = tmp_path/"activation"
    control = tmp_path/"reference"
    baseline = migration._convert(args[-1], new, control, previous_catalog=old.catalog)
    migration._convert(args[-1], new, control, baseline["digest"], previous_catalog=old.catalog)

    options = dict(stage=stage, previous_catalog=old.catalog, layout=layout, rows=2, shard_groups=1)
    with pytest.raises(InterruptedError):
        migration.migrate(args[-1], new, dest, **options, fault=interrupt)
    image = tmp_path/".activation.preparing"/"work.sqlite"
    with closing(sqlite3.connect(image)) as db, db:
        repair, completed = db.execute("SELECT proposal,completed FROM original_rechecks LIMIT 1").fetchone()
        db.execute("UPDATE original_rechecks SET completed=1-completed WHERE proposal=?", (repair,))
    with patch.object(Checker, "check", side_effect=AssertionError("reassessed after repair mutation")):
        with pytest.raises(ValueError, match="changed inherited publication"):
            migration.migrate(args[-1], new, dest, **options, resume=True)
    with closing(sqlite3.connect(image)) as db, db:
        db.execute("UPDATE original_rechecks SET completed=? WHERE proposal=?", (completed, repair))
    update = migration.migrate(args[-1], new, dest, **options, resume=True)
    assert update["historical"] == baseline["historical"]
    assert update["expected"] == baseline["expected"]
    assert update["historical"]["quarantined"] >= 1
    assert update["historical"]["extensions"] >= 1
    prior = args[-1]/"history/epoch-0/archive.sqlite"
    original = prior.rename(tmp_path/"held")
    with pytest.raises((ValueError, FileNotFoundError)):
        migration.migrate(args[-1], new, dest, update["digest"], **options)
    assert not dest.exists()
    original.rename(prior)
    with patch.object(migration, "_prepare", side_effect=AssertionError("rebuilt approved activation")):
        for _ in range(2):
            migration.migrate(args[-1], new, dest, update["digest"], **options)
    args[-1].rename(tmp_path/"previous-offline")
    stage.rename(tmp_path/"activation-offline")
    retained = dest/"history/epoch-1"
    assert (retained/"history/epoch-0/archive.sqlite").read_bytes() == (old.state/"archive.sqlite").read_bytes()
    assert state.RecoveryPoints(retained).record(1)[0]["generation"] == 1
    assert state.replay(old.catalog, retained, entry, generation=1)
    with migration._read(dest) as active, migration._read(control) as reference:
        assert active.evidence.layout == layout
        assert active.receipt["epoch"] == 2
        compare(export(reference), export(active))
        raw, = active.db.execute("""SELECT l.data FROM comparison_log l JOIN original_rechecks r
                                   ON l.key=r.witness WHERE r.proposal=?""", (parent["proposal"],)).fetchone()
        assert rewrite_failures.full_replay(unpack(raw))["disposition"] == "rejected"
        unavailable, = active.db.execute("SELECT count(*) FROM historical_audits WHERE reason='revoked_proof'").fetchone()
        assert unavailable >= 1


def test_multi_group_resume_rebuilds_only_the_uncommitted_shard(catalog, tmp_path):
    """Three full groups, followed by a short shard with groups of two and one."""
    parquet = pytest.importorskip("pyarrow.parquet")
    old = stopped(catalog, tmp_path, additional=4)
    frozen = inventory(old.state)
    args = old.state, old.catalog, tmp_path/"dest"
    stage, scratch = tmp_path/"preview", tmp_path/".preview.preparing"
    settings = dict(stage=stage, layout="parquet", rows=2, shard_groups=3)
    with migration._read(old.state) as source:
        keys = [row["key"] for row in capture(source)["events"]]
    check = Checker.check
    checked = []

    def observe(self, task, timings):
        checked.append(task[0])
        if point == "between_groups" and task[0] == keys[-1]:
            raise InterruptedError
        return check(self, task, timings)

    def stop(phase):
        if phase == point:
            raise InterruptedError

    # Keep restarting the very same import. The unfinished file is disposable,
    # including after rename and after the index inserts but before commit.
    for index, point in enumerate(("committed", "between_groups", "synced", "renamed", "indexed", "committed")):
        checked.clear()
        with patch.object(Checker, "check", observe), pytest.raises(InterruptedError):
            migration.migrate(*args, **settings, fault=stop, resume=bool(index))
        assert checked == (keys[6:] if index else keys[:6])
        assert not stage.exists() and not args[-1].exists()
        cuts = [(6,), (9,)] if index and point == "committed" else [(6,)]
        with closing(sqlite3.connect(scratch/"work.sqlite")) as db:
            assert db.execute("SELECT ordinal FROM migration_cut ORDER BY ordinal").fetchall() == cuts
            for table in ("evidence_occurrences", "historical_audits"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == cuts[-1]
            assert db.execute("SELECT count(*) FROM attested_links").fetchone() == (cuts[-1][0]-1,)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        first = scratch/"events-0000000000000001.parquet"
        if not index:
            prefix = first.read_bytes()
        assert first.read_bytes() == prefix
        if point != "committed":
            orphan = scratch/(".segment.tmp" if point in ("between_groups", "synced")
                              else "events-0000000000000002.parquet")
            assert orphan.is_file()
            orphan.write_bytes(b"not a committed group")

    with patch.object(Checker, "check", side_effect=AssertionError("repeated qualification")):
        report = migration.migrate(*args, **settings, resume=True)
    assert inventory(old.state) == frozen and not scratch.exists()
    assert report["historical"]["events"] == 9
    paths = sorted((stage/"shards").iterdir())
    assert len(paths) == 2 and paths[0].read_bytes() == prefix
    for path, groups in zip(paths, ([[1, 2], [3, 4], [5, 6]], [[7, 8], [9]]), strict=True):
        with parquet.ParquetFile(path) as image:
            assert [image.read_row_group(i, columns=["ordinal"])["ordinal"].to_pylist()
                    for i in range(image.num_row_groups)] == groups


def test_independent_shards_after_relocation_and_fallback(catalog, tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    old = stopped(catalog, tmp_path, additional=4)
    stage, dest = tmp_path/"preview", tmp_path/"dest"
    args = old.state, old.catalog, dest
    before = inventory(old.state)
    with migration._read(old.state) as source:
        original = capture(source)
    report = migration.migrate(*args, stage=stage, layout="parquet", rows=2, shard_groups=3)
    assert migration.migrate(*args, report["digest"], stage=stage)["reconciled"] == report["expected"]
    stage.rename(tmp_path/"preview-offline")
    rollback = old.state.rename(tmp_path/"old-offline")
    moved = dest.rename(tmp_path/"moved")
    retained = moved/"history/epoch-0"
    assert inventory(retained) == report["rollback"]["assets"]
    assert all(not (rollback/name).samefile(retained/name) for name in report["rollback"]["assets"])
    with migration._read(moved) as installed:
        verify_format6_import(original, export(installed))
        records = list(installed.evidence.records())

    def save(session):
        summary = session.saved["summary"]
        session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"], reuse_learner=True)
        return session.points.head

    with migration.CurrentArchive(old.catalog, moved) as session:
        first = session.points.head
        second = save(session)
    points = state.RecoveryPoints(moved)
    prior, latest = points.evidence_paths(first), points.evidence_paths(second)
    assert len(prior) == len(latest) == 2
    assert all(not a.samefile(b) for a, b in zip(prior, latest, strict=True))
    assert not points.learner_path(first).samefile(points.learner_path(second))

    # A missing or incompatible reader must never start a writer or make
    # healthy evidence look damaged, including the earlier independent copy.
    import sys
    import pyarrow
    from oeis_learn import evidence_parquet

    before_read = inventory(moved)
    for missing_reader in (True, False):
        with monkeypatch.context() as env:
            if missing_reader:
                env.setitem(sys.modules, "pyarrow", None)
            else:
                env.setattr(pyarrow, "__version__", "unqualified")
            env.setattr(_native, "DiscoveryWriter", lambda *_: pytest.fail("started writer without reader"))
            with pytest.raises(evidence_parquet.BackendUnavailable, match="oeis-learn"):
                migration.CurrentArchive(old.catalog, moved)
            with patch.object(evidence_parquet, "backend", wraps=evidence_parquet.backend) as check:
                with pytest.raises(evidence_parquet.BackendUnavailable, match="oeis-learn"):
                    state.saved_status(moved)
                check.assert_called_once()
        assert inventory(moved) == before_read

    # Each pair must stand alone. Two incomplete sets cannot be spliced
    # together, even if their union still contains every required shard.
    missing = prior[0].rename(tmp_path/"missing")
    with migration.CurrentArchive(old.catalog, moved) as session:
        assert session.points.head == second and list(session.points.evidence.records()) == records
    broken = latest[-1]
    broken.write_bytes(bytes(broken.stat().st_size))
    with pytest.raises(state.NoValidRecoveryPoint):
        points.record()
    missing.rename(prior[0])
    with migration.CurrentArchive(old.catalog, moved) as session:
        assert session.points.head == first and session.rejected[0][0] == second["generation"]
        assert list(session.points.evidence.records()) == records
        assert migration._continuation(session.saved["bundle"]) == report["expected"]["continuation"]
        repaired = save(session)
    assert repaired["generation"] == 3 and repaired["parent"] == [1, first["work"]]
    assert points.evidence_paths(repaired) == latest
    assert points.record(1)[0] == first
    prior[-1].write_bytes(b"lost")
    with migration.CurrentArchive(old.catalog, moved) as session:
        assert session.points.head == repaired and list(session.points.evidence.records()) == records
    assert inventory(rollback) == before
    with migration._read(rollback) as source:
        compare(original, capture(source))


def test_interrupted_install_rechecks_cold_groups(stopped_publication, tmp_path):
    """The stage approval stays intact while the pending installation changes."""
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    destination, stage = tmp_path/"dest", tmp_path/"preview"
    args = old.state, old.catalog, destination
    report = migration.migrate(*args, stage=stage, layout="parquet", rows=2, shard_groups=2)
    approved = inventory(stage)
    with patch.object(migration, "_verify", side_effect=InterruptedError), pytest.raises(InterruptedError):
        migration.migrate(*args, report["digest"], stage=stage)
    assert not destination.exists()
    points = state.RecoveryPoints(tmp_path/".dest.migrating")
    marker, = points._records()
    row = points._marker(marker)
    # Reseal just the outer work file and checkpoint. The immutable shards,
    # active membership, occurrence counts and approval are all unchanged.
    image = points.root/row["work"]
    with closing(sqlite3.connect(image)) as db, db:
        db.execute("UPDATE evidence_blocks SET group_no=0 WHERE id=2")
    row["work"] = points.digest(image)
    image.rename(points.root/row["work"])
    marker.write_bytes(encode(row))
    changed = marker.rename(points.root/f'{row["generation"]:016d}-{points.digest(marker)}.commit')
    with pytest.raises(ValueError, match="destination pair"):
        migration.migrate(*args, report["digest"], stage=stage)
    # Even if the private receipt is replaced as well, the logical shard
    # location must still agree with the independently approved inventory.
    (points.root.parent/"installation.json").write_bytes(encode(dict(approval=report["digest"], marker=changed.name)))
    with pytest.raises(ValueError, match="wrong shard location"):
        migration.migrate(*args, report["digest"], stage=stage)
    assert not destination.exists() and inventory(stage) == approved


def test_install_retry_requires_an_independent_rollback_copy(stopped_publication, tmp_path):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    destination, stage = tmp_path/"dest", tmp_path/"preview"
    args = old.state, old.catalog, destination
    report = migration.migrate(*args, stage=stage, layout="parquet", rows=128, shard_groups=8)
    migration.migrate(*args, report["digest"], stage=stage)
    retained = destination/"history/epoch-0/archive.sqlite"
    original = retained.rename(tmp_path/"independent")
    # A second name for the retained bytes must fail destination verification.
    # Sharing OLD itself fails even earlier, while authenticating the source.
    for alias, reason in ((original, "indirect migration dependency"),
                          (old.state/"archive.sqlite", "indirect source image archive.sqlite")):
        retained.hardlink_to(alias)
        assert inventory(destination/"history/epoch-0") == report["rollback"]["assets"]
        with pytest.raises(ValueError, match=reason):
            migration.migrate(*args, report["digest"], stage=stage)
        retained.unlink()
    original.replace(retained)
    assert migration.migrate(*args, report["digest"], stage=stage)["reconciled"] == report["expected"]


@pytest.mark.parametrize("point", ["before_sync", "synced", "renamed", "indexed", "before_seal"])
def test_incomplete_publication_is_private_and_recoverable(stopped_publication, tmp_path, point):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    args = old.state, old.catalog, tmp_path/"dest"
    stage = tmp_path/"preview"
    scratch = tmp_path/".preview.preparing"
    settings = dict(stage=stage, layout="parquet", rows=2, shard_groups=1)

    def interrupt(phase):
        if phase == point:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, **settings, fault=interrupt)
    assert not stage.exists() and not args[-1].exists()
    with closing(sqlite3.connect(scratch/"work.sqlite")) as db:
        expected = 5 if point == "before_seal" else 0
        for table in ("evidence_occurrences", "historical_audits"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (expected,)
        assert db.execute("SELECT count(*) FROM attested_links").fetchone() == (4 if expected else 0,)
    report = migration.migrate(*args, **settings, resume=True)
    assert report["historical"]["events"] == 5
    assert not scratch.exists()
    shard = next((stage/"shards").iterdir())
    shard.write_bytes(shard.read_bytes()[:-1])
    with pytest.raises(ValueError, match="damaged"):
        migration.migrate(*args, report["digest"], stage=stage)
    assert not args[-1].exists()


@pytest.mark.parametrize("damage", ["audit", "proposal", "decision", "shard", "append", "counters",
                                    "module", "body", "coverage", "projection"])
def test_reject_changed_committed_prefix(stopped_publication, tmp_path, damage):
    layout = "parquet" if damage == "shard" else "sqlite"
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    args = old.state, old.catalog, tmp_path/"dest"
    stage = tmp_path/"preview"
    scratch = tmp_path/".preview.preparing"
    settings = dict(stage=stage, layout=layout, rows=2, shard_groups=1)

    def interrupt(phase):
        if phase == "committed":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, **settings, fault=interrupt)
    if damage == "shard":
        next(scratch.glob("*.parquet")).write_bytes(b"changed")
    else:
        with closing(sqlite3.connect(scratch/"work.sqlite")) as db, db:
            db.execute({"audit": "UPDATE audit_events SET matched=0",
                        "proposal": "UPDATE proposal_keys SET generation=generation+1",
                        "module": "UPDATE fitted_evaluations SET binding=json_set(binding,'$.executable.wasm',-1)",
                        "body": "UPDATE evidence_objects SET payload=zeroblob(7) WHERE kind='offer'",
                        "coverage": "UPDATE recipient_verdicts SET result=json_set(result,'$.coverage',-1)",
                        "projection": "UPDATE proposal_profiles SET solver='review'",
                        "append": "UPDATE migration_cut SET appending=1-appending",
                        "counters": "UPDATE evaluation_counts SET n=n+1",
                        "decision": "UPDATE migration_cut SET decisions='bad'"}[damage])
    with patch.object(Checker, "check", side_effect=AssertionError("checked past bad cut")):
        with pytest.raises(ValueError, match="changed|invalid"):
            migration.migrate(*args, **settings, resume=True)
    assert not stage.exists() and not args[-1].exists()


def test_active_projection_roundtrip_rollback_and_damage(catalog, tmp_path):
    """Resolve active offers without a reader, stage, shard or surviving source."""
    from fixtures.publication import evaluated
    from oeis_learn import compact, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    offer = group.proposals[0]
    offer.update(rng_ref="b"*64, extra=["\x00\x01\x02", "λ", 1e-7, offer["id"], None, "b"*64])
    first = publication.prepare(group, checks)
    second = publication.prepare(*evaluate(2, assignment=["80", "1"]))
    with closing(_native.Store(":memory:")) as reference, closing(_native.Store(":memory:")) as db:
        plain = publication.Publisher(reference, snapshot)
        owner = publication.Publisher(db, snapshot)
        _native.create_evidence_store(db)
        compact.enable_active(db)
        db.execute("BEGIN IMMEDIATE")
        owner.publish(first)
        db.execute("ROLLBACK")
        for table in ("evidence_objects", "fitted_evaluations", "fitted_proposals", "recipient_verdicts"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
        for batch in (first, second, first):
            ids = owner.publish(batch)
            assert ids == plain.publish(batch)
            assert owner.verify() == plain.verify()
            for key in ids.values():
                assert owner.verdict(key) == plain.verdict(key)

        # Two modules, two different offers. No collision may hide a changed
        # executable, selector, payload, or local link.
        assert dict(db.execute("SELECT kind,count(*) FROM evidence_objects GROUP BY kind")) == {
            "wasm": 2, "offer": 2}
        roots = owner.verify()
        # Even a warm delivery rechecks durable bytes. It should neither compress
        # the same small objects again nor try to insert an existing parent.
        for table in ("fitted_evaluations", "fitted_proposals", "evidence_objects"):
            db.execute(f"""CREATE TEMP TRIGGER no_repeat_{table} BEFORE INSERT ON {table}
                BEGIN SELECT RAISE(ABORT,'redundant parent insert'); END""")
        with patch.object(compact.zlib, "compress", side_effect=AssertionError("repeated compression")):
            assert owner.publish(first) == ids
        assert owner.verify() == roots
        for table in ("fitted_evaluations", "fitted_proposals", "evidence_objects"):
            db.execute(f"DROP TRIGGER no_repeat_{table}")
        offer["extra"].append("conflicting same id")
        with pytest.raises(ValueError, match="conflicting fitted_proposals"):
            owner.publish(publication.prepare(group, checks))
        assert owner.verify() == roots
        offer["extra"].pop()
        for change in (
            "UPDATE evidence_objects SET payload=x'72' WHERE kind='offer'",
            "UPDATE fitted_evaluations SET target='wrong'",
            "UPDATE fitted_proposals SET data='{}'",
            "UPDATE recipient_verdicts SET result='{}'",
        ):
            db.execute("BEGIN")
            db.execute(change)
            with pytest.raises(ValueError, match="conflicting|collision"):
                owner.publish(first)
            db.execute("ROLLBACK")
            assert owner.verify() == roots
        for change in (
            "DELETE FROM evidence_objects WHERE kind='offer'",
            "UPDATE evidence_objects SET payload=x'72' WHERE kind='offer'",
            "UPDATE evidence_objects SET kind='wrong' WHERE kind='wasm'",
            "UPDATE fitted_proposals SET data=json_set(data,'$.solver','unrelated')",
            "UPDATE fitted_proposals SET data=json_set(data,'$.body',"
            "(SELECT min(id) FROM evidence_objects WHERE kind='offer'))",
            "UPDATE fitted_evaluations SET binding=json_set(binding,'$.executable.wasm',"
            "(SELECT min(id) FROM evidence_objects WHERE kind='wasm'))",
            "UPDATE active_publication SET version=2",
        ):
            db.execute("BEGIN IMMEDIATE")
            db.execute(change)
            try:
                changed = owner.verify()
            except (ValueError, sqlite3.DatabaseError):
                pass
            else:
                assert changed != roots, change
            db.execute("ROLLBACK")
            assert owner.verify() == roots
        verdict = next(iter(ids.values()))
        assert owner.publish(withdraw=[verdict]) == plain.publish(withdraw=[verdict])
        assert owner.publish(first) == plain.publish(first)
        assert owner.verify() == plain.verify()


@pytest.mark.parametrize("layout", ["sqlite", "parquet"])
def test_capped_success_remains_independent_of_late_failure(catalog, tmp_path, layout):
    if layout == "parquet":
        pytest.importorskip("pyarrow.parquet")
    old = stopped(catalog, tmp_path, length=10_003)
    entry = "A000001"
    target = catalog({entry: [(i, i) for i in range(10_002)] + [(10_002, 0)]},
                     name="changed", revision="late")
    stage = tmp_path/"stage"
    installed = tmp_path/"installed"
    args = old.state, target, installed
    options = dict(stage=stage, previous_catalog=old.catalog)
    preview = migration.migrate(*args, layout=layout, **options)
    migration.migrate(*args, preview["digest"], **options)
    with migration._read(installed) as source:
        before = list(source.evidence.records())
        capped = [(r[1]["qualification"], r[2]) for r in before if r[1]["qualification"]["stop_reason"] == "cap"]
        assert len(capped) == 4
        for original, decision in capped:
            assert original["eligible"] and original["matched"] == 10_001
            assert decision["status"] == "pending" and decision["prefix"] == 10_001
            assert decision["coverage"]["count"] == 10_003 and decision["checkpoint"]
        assert not source.db.execute("SELECT 1 FROM current_examples").fetchone()
    assert review.command("start", installed, catalog=target, operation="qualify")["state"] == "complete"
    with migration._read(installed) as saved:
        assert list(saved.evidence.records()) == before
        results = [saved.publisher.verified_receipt(k)[0]["check"]
                   for k, in saved.db.execute("SELECT id FROM recipient_verdicts")]
        assert any(c["matched"] == 10_002 and c["stop_reason"] == "mismatch" for c in results)
        assert all(not c["eligible"] for c in results)
        assert not saved.db.execute("SELECT 1 FROM current_examples").fetchone()
