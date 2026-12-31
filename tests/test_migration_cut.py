"""Direct migration invariants independent of the workstation controller."""

import json
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
import torch

from oeis_learn import format6, migration
from fixtures.format6 import stopped


def test_older_scoring_assets_are_pinned(stopped_publication, tmp_path):
    old = stopped_publication
    with migration._read(old.state) as source:
        assert source.assets["generation-00000001.pt"]
        assert source.receipt["scoring"]["1"] == "generation-00000001.pt"
    with (old.state/"generation-00000001.pt").open("ab") as file:
        file.write(b"changed")
    with pytest.raises(ValueError, match="digest"):
        with migration._read(old.state):
            pass


@pytest.mark.parametrize("generation,field", [(2, "training_seal"), (1, "save_generation")])
def test_reject_changed_publication(stopped_publication, generation, field):
    old = stopped_publication
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        row = db.execute("SELECT counts,summary FROM generations WHERE id=?", (generation,)).fetchone()
        fields = [json.loads(s) for s in row]
        for item in fields:
            del item[field]
        db.execute("UPDATE generations SET counts=?,summary=? WHERE id=?", (*map(json.dumps, fields), generation))
    with pytest.raises(ValueError, match="publication|training seal"):
        with migration._read(old.state):
            pass


def test_requires_stage_before_opening_source(monkeypatch, tmp_path):
    monkeypatch.setattr(migration, "_read", lambda *a, **kw: pytest.fail("read an unapproved source"))
    for approval in (None, "0"*64):
        with pytest.raises(ValueError, match="stage"):
            migration.migrate(tmp_path/"source", tmp_path/"catalog", tmp_path/"new", approval)


@pytest.mark.parametrize("incomplete,reason", [
    (True, "incomplete saved fit"), (False, "invalid completed fit identity"),
])
def test_closed_stage_rejects_broken_continuation(catalog, tmp_path, incomplete, reason):
    def damage(db, bundle):
        search = bundle["pending_search"]
        _, job = search["jobs"].pop()
        fit = dict(cursor=job["cursor"], assignment=[], run="fixture", model_version=2,
                   structure=job["structure"], entry=job["prompt"]["entry"], origin=job["origin"],
                   solver="fast", rng_ref="fixture/1", policy="converted-fit/v1")
        if incomplete:
            del fit["policy"]
        else:
            fit["run"] = "wrong"
        search["ready_fits"] = [fit]

    src = stopped(catalog, tmp_path, customize=damage)
    stage = tmp_path/"cut"
    with pytest.raises(ValueError, match=reason):
        migration.migrate(src.state, src.catalog, tmp_path/"new", stage=stage, layout="sqlite")
    assert not stage.exists()


@pytest.mark.parametrize("phase", ["indexed_history", "template_range"])
def test_restart_after_indexes_and_template_range(catalog, tmp_path, monkeypatch, phase):
    from oeis_learn import migration_finish as finish
    old = stopped(catalog, tmp_path, optional=True)
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"
    monkeypatch.setattr(finish, "RANGE", 1)

    def stop(point):
        if phase == point:
            raise InterruptedError(point)

    with pytest.raises(InterruptedError, match=phase):
        migration.migrate(*args, stage=stage, fault=stop)
    assert not stage.exists()
    with monkeypatch.context() as m:
        m.setattr(migration, "_index_history", lambda *_: pytest.fail("repeated completed rank sort"))
        m.setattr(migration, "_write", lambda *_: pytest.fail("new decision during restart"))
        preview = migration.migrate(*args, stage=stage, resume=True)
    baseline = migration.migrate(*args, stage=tmp_path/"separate")
    assert preview["expected"] == baseline["expected"]
    with closing(sqlite3.connect(stage/"work.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM template_keys").fetchone()[0] > 0
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='migration_ranges'").fetchone()


def test_reject_replaced_template_in_late_stage(catalog, tmp_path):
    old = stopped(catalog, tmp_path, optional=True)
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"

    def stop(point):
        if point == "template_range":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, stage=stage, fault=stop)
    with closing(sqlite3.connect(tmp_path/".stage.preparing"/"work.sqlite")) as db, db:
        db.execute("UPDATE template_keys SET source_generation=101")
    with pytest.raises(ValueError, match="template"):
        migration.migrate(*args, stage=stage, resume=True)
    assert not stage.exists()


def test_net_zero_is_not_zero_churn():
    import io
    from oeis_learn.migration_impact import compare
    stream = io.BytesIO()
    rows = [("winner", "A000001", "p", "[1]", 1, 0), ("winner", "A000001", "p", "[2]", 0, 1),
            ("support", "A000001", "p", "[2]", 14, 18)]
    report = compare(rows, stream)
    assert report["membership"]["winner"] == dict(withheld=1, newly_eligible=1)
    assert report["membership"]["credit"] == dict(changed=1)
    assert len(stream.getvalue().splitlines()) == 3


@pytest.mark.parametrize("change", ["unchanged", "index", "value", "unknown"])
def test_validate_saved_scores_against_signed_visible_terms(stopped_publication, change):
    from types import SimpleNamespace
    from oeis_learn import _native
    old = stopped_publication
    with migration._read(old.state) as source:
        previous = _native.CatalogReader(str(old.catalog))
        entry = "A000001"
        terms = json.loads(previous.prompt(entry))["terms"]
        if change == "index":
            terms[0][0] = "-1000"
        if change == "value":
            terms[0][1] = "-1000"
        source.previous = None if change == "unknown" else previous
        source.bundle["best_visible"] = {entry: 12, "A999999": 10}
        source.bundle["pending_search"].update(jobs=[], pending_training_examples=0, milestones={entry: 1})
        target = SimpleNamespace(index=SimpleNamespace(prompt=lambda aid: terms),
                                 snapshot={"revision": source.receipt["catalog_revision"]})
        report = migration._pending(source, target)
        assert report["dropped_best"] == (1 if change == "unchanged" else 2)
        assert bool(source.bundle["best_visible"]) == (change == "unchanged")


def test_publication_seal_and_epoch_inspection(stopped_publication, tmp_path):
    old = stopped_publication
    first, second = tmp_path/"one", tmp_path/"two"
    for n, (source, dest) in enumerate(((old.state, first), (first, second))):
        stage = tmp_path/f"stage-{n}"
        args = source, old.catalog, dest
        preview = migration.migrate(*args, stage=stage)
        totals = preview["storage_components"]
        assert preview["storage_estimate_bytes"] == totals["stage"] + totals["installed"]
        assert totals["stage"] == sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
        assert totals["rollback"] == sum((source/name).stat().st_size for name in preview["rollback"]["assets"])
        migration.migrate(*args, preview["digest"], stage=stage)
        marker = dest/"installation.json"
        original = marker.read_bytes()
        marker.write_bytes(b"{}")
        with pytest.raises(ValueError, match="destination pair"):
            migration.migrate(*args, preview["digest"], stage=stage)
        marker.write_bytes(original)
        stage.rename(tmp_path/f"off-{n}")
        source.rename(tmp_path/f"gone-{n}")
    result = migration.history(second)
    assert not result["additive"] and [r["epoch"] for r in result["retained"]] == [1, 0]
    old = Path(result["retained"][-1]["path"])
    assert (old/"writer.lock").is_file() and (old/"archive.sqlite").is_file()
    (old/"history/lineage.sqlite").write_bytes(b"lost")
    with pytest.raises(ValueError, match="changed retained"):
        migration.history(second)


def test_approved_stage_uses_source_byte_proof_without_rewalking_rows(stopped_publication, tmp_path, monkeypatch):
    old = stopped_publication
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"
    report = migration.migrate(*args, stage=stage)
    monkeypatch.setattr(migration._native, "legacy_seals", lambda *_: pytest.fail("recomputed approved row proof"))
    assert migration.migrate(*args, report["digest"], stage=stage, inspect_only=True) == report
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("UPDATE solution_tags SET first_solution=0")
    with pytest.raises(ValueError, match="stale approved"):
        migration.migrate(*args, report["digest"], stage=stage, inspect_only=True)


@pytest.mark.parametrize("change", ["older", "head", "band", "tags", "seal", "partial", "preseal", "category", "matches", "extensions", "first_band", None])
def test_snapshot_and_cumulative_format6_statistics(catalog, tmp_path, change):
    # The full producer records counters in the authenticated snapshot and
    # in each generation's separately stored public summary.
    def capture(db, bundle):
        bundle["training_snapshot"] = dict(stops={"source_end": 4, "mismatch": 1},
            bands={"20-99": 4, "below-20": 1}, matches=["A000002" if change == "matches" else "A000001"],
            extensions=["A000002" if change == "extensions" else "A000001"])

    old = stopped(catalog, tmp_path, customize=capture)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        for n, raw in db.execute("SELECT id,summary FROM generations ORDER BY id").fetchall():
            item = json.loads(raw)
            item.update(qualification_stop_reasons={"source_end": n*2, "mismatch": 1},
                        qualification_bands={"20-99": n*2, "below-20": 1},
                        full_matches=1, possible_extensions=1)
            if n == 1:
                item["training_seal"] = "a"*64
                if change == "older":
                    item["qualification_stop_reasons"]["source_end"] = 3
                if change == "category":
                    item["qualification_stop_reasons"] = {"source_end": 3}
                if change == "first_band":
                    item.update(solved_short=0, solved_full=1,
                                qualified_entries_by_band={"20-99": 0, "100-999": 1, "1000-10001": 0})
                if change == "seal":
                    item["training_seal"] = ""
                if change == "preseal":
                    item.pop("training_seal")
                    item["source_revision"] = "before-ordered-snapshots"
            elif change == "head":
                item["qualification_stop_reasons"] = {"source_end": 3, "mismatch": 2}
            elif change == "band":
                item["qualification_bands"] = {"20-99": 3, "below-20": 2}
            elif change == "partial":
                del item["qualification_stop_reasons"]
            if change == "tags":
                db.execute("UPDATE solution_tags SET first_solution=0")
                # Recompute the seal to exercise the semantic check independently.
                from fixtures.seals import format6_rows
                from hashlib import sha256
                digest, = db.execute("SELECT digest FROM generations WHERE id=?", (n,)).fetchone()
                item["training_seal"] = sha256(f"ordered-training/v1/{digest}/{format6_rows(db)}".encode()).hexdigest()
            counts = {k: v for k, v in item.items() if k not in ("elapsed_seconds", "new_full_solves_per_hour")}
            db.execute("UPDATE generations SET counts=?,summary=? WHERE id=?",
                       (json.dumps(counts), json.dumps(item), n))
    if change in (None, "preseal"):
        with migration._read(old.state) as source:
            assert source.summary["full_matches"] == 1
    else:
        with pytest.raises(ValueError, match="counters|training seal|solution"):
            with migration._read(old.state):
                pass


def test_private_repair_is_distinct_from_an_external_request(tmp_path):
    from oeis_learn import review

    report = dict(expected=dict(original_repairs=1), target=dict(snapshot="epoch"))
    with closing(review.controls(tmp_path)) as db:
        review.request(db, review.REPAIRS, tmp_path, "epoch", "both", "follow", 1, 64 << 20)
    migration._installation_mailbox(tmp_path, tmp_path, report)
    for column, changed in (("requested", "paused"), ("workers", 2), ("snapshot", "other")):
        with closing(review.controls(tmp_path)) as db:
            original, = db.execute(f"SELECT {column} FROM requests").fetchone()
            db.execute(f"UPDATE requests SET {column}=?", (changed,))
        with pytest.raises(ValueError, match="inbox changed"):
            migration._installation_mailbox(tmp_path, tmp_path, report)
        with closing(review.controls(tmp_path)) as db:
            db.execute(f"UPDATE requests SET {column}=?", (original,))
    report["expected"]["original_repairs"] = 0
    with pytest.raises(ValueError, match="inbox changed"):
        migration._installation_mailbox(tmp_path, tmp_path, report)


def test_admission_order_uses_generation_then_sparse_rowid(stopped_publication):
    from oeis_learn import _native

    old = stopped_publication
    archive = old.state / "archive.sqlite"
    with migration._read(old.state) as saved:
        expected = saved.bundle["admission_order"]
    # The two generations now interleave physically. The logical order within
    # each is unchanged, so the producer's original chain must still match.
    with closing(sqlite3.connect(archive)) as db, db:
        db.executemany("UPDATE clean_events SET rowid=? WHERE rowid=?",
                       [(10, 1), (30, 2), (50, 3), (20, 4), (40, 5)])
    assert _native.legacy_seals(archive, 2, manifests=True)[1] == expected
    with pytest.raises(ValueError, match="training seal"):
        with migration._read(old.state):
            pass
    # Reordering two admissions leaves identity-sorted membership unchanged.
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("UPDATE clean_events SET rowid=60 WHERE rowid=20")
    assert _native.legacy_seals(archive, 2, manifests=True)[1] != expected
    with pytest.raises(ValueError, match="admission order"):
        with migration._read(old.state):
            pass


def test_manifest_native_generation_check_and_page_budget(stopped_publication):
    from oeis_learn import _native
    old = stopped_publication
    archive = old.state/"archive.sqlite"
    assert _native.legacy_seals(archive, 2, manifests=True) == _native.legacy_seals(archive, 2)
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("UPDATE qualification_manifests SET digest=? WHERE generation=1", ("7"*64,))
        db.execute("UPDATE clean_events SET extra=zeroblob(4096) WHERE rowid=2")
    with pytest.raises(ValueError, match="membership digest.*generation 1"):
        _native.legacy_seals(archive, 2, manifests=True)
    with closing(_native.Store(archive, readonly=True, immutable=True)) as db:
        revision, = db.execute("SELECT value FROM info WHERE key='revision'").fetchone()
        rows = _native.MigrationReader(db, 2, revision, "")
        assert len(rows.advance(1, 1 << 20)[0]) == 1
        with pytest.raises(ValueError, match="ordinal 2.*budget.*resume"):
            rows.advance(3, 4095)
        assert len(rows.advance(3, 1 << 20)[0]) == 3


@pytest.mark.parametrize("raw", [None, "[1]", "null", "1", "{", b"{}"])
def test_missing_summary_is_a_generation_error(stopped_publication, raw):
    old = stopped_publication
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("UPDATE generations SET summary=? WHERE id=1", (raw,))
    with pytest.raises(ValueError, match="generation 1"):
        with migration._read(old.state):
            pass


def test_partial_export_still_checks_saved_membership(stopped_publication):
    old = stopped_publication
    with migration._read(old.state) as saved:
        fields = saved.receipt["verified_fields"]
        assert fields["membership"] == 2 and not fields["qualification_histograms"]
        assert not fields["ordered_winners"]
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("""UPDATE generations SET summary=json_set(summary,'$.verified_structures',0),
                        counts=json_set(counts,'$.verified_structures',0) WHERE id=1""")
    with pytest.raises(ValueError, match="generation 1"):
        with migration._read(old.state):
            pass


def test_swapped_cap_and_source_end_with_unchanged_totals(catalog, tmp_path):
    old = stopped(catalog, tmp_path, length=10_004)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        # Use the same capped prefix on both generations. The later receipt
        # also claims an exact end so both categories appear in the head.
        ref, = db.execute("""SELECT result FROM clean_events WHERE generation=2
                             ORDER BY rowid LIMIT 1""").fetchone()
        db.execute("UPDATE clean_results SET stop_reason='source_end' WHERE id=?", (ref,))
        db.execute("""UPDATE clean_objects SET value=json_set(value,'$.stop_reason','source_end',
                       '$.source_end',json('true')) WHERE id=(SELECT verdict FROM clean_results WHERE id=?)""",
                   (ref,))
        snapshot = dict(stops={"cap": 3, "source_end": 1, "mismatch": 1},
                        bands={"1000-10001": 4, "below-20": 1}, matches=["A000001"], extensions=[])
        for generation, raw in db.execute("SELECT id,summary FROM generations ORDER BY id").fetchall():
            summary = json.loads(raw)
            summary.update(training_seal="a"*64, full_matches=1, possible_extensions=0,
                           qualification_bands={"1000-10001": 2*generation, "below-20": 1},
                           qualification_stop_reasons=({"cap": 2, "mismatch": 1} if generation == 1
                                                       else snapshot["stops"]))
            db.execute("UPDATE generations SET summary=? WHERE id=?", (json.dumps(summary), generation))
        assert format6.validate_counters(db, summary, snapshot)["qualification_histograms"] == 2
        db.execute("""UPDATE generations SET summary=json_set(summary,
                   '$.qualification_stop_reasons.cap',1,'$.qualification_stop_reasons.source_end',1)
                   WHERE id=1""")
        with pytest.raises(ValueError, match="qualification counters at generation 1"):
            format6.validate_counters(db, summary, snapshot)


def test_checkpoint_inflate_limit_and_trailing_streams(monkeypatch):
    from oeis_learn import training_snapshot as snapshots
    import base64
    import zlib
    monkeypatch.setattr(snapshots, "BLOCK_BYTES", 16 << 10)
    good = [["a" * 15_000]]
    assert list(snapshots.unpack([snapshots.compress(json.dumps(good).encode())])) == good
    bomb = snapshots.compress(json.dumps([["a" * 500_000]]).encode())
    with pytest.raises(ValueError, match="block 2.*budget"):
        list(snapshots.unpack([snapshots.compress(b"[]"), bomb]))
    with pytest.raises(ValueError, match="block 1"):
        list(snapshots.unpack([base64.b64encode(zlib.compress(b"[]")*2).decode()]))


def test_rules_and_lineage_are_bounded_before_expansion(monkeypatch):
    from fixtures.format6 import digest, encode
    monkeypatch.setattr(format6, "EVIDENCE_BYTES", 256)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("CREATE TABLE rules(id,guest,payload); CREATE TABLE guests(id,bytes);"
                         "CREATE TABLE rewrites(id TEXT PRIMARY KEY,data BLOB);")
        guest, value = digest("x"), encode({"rules": "x"*257})
        rule = digest(guest + value)
        db.execute("INSERT INTO guests VALUES(?,?)", (guest, b"x"))
        db.execute("INSERT INTO rules VALUES(?,?,?)", (rule, guest, value))
        with pytest.raises(ValueError, match="rule.*budget"):
            format6.read_assets(db, rule, {})
        db.execute("UPDATE guests SET bytes=zeroblob(257)")
        db.execute("UPDATE rules SET id=?, payload='{}'", (digest(guest+"{}"),))
        with pytest.raises(ValueError, match="guest.*budget"):
            format6.read_assets(db, digest(guest+"{}"), {})
        record = dict(detail="x"*120)
        for _ in range(3):
            data = encode(record).encode()
            db.execute("INSERT INTO rewrites VALUES(?,?)", (digest(data), data))
            record = dict(history_ref=digest(data))
        with pytest.raises(ValueError, match="history.*budget"):
            format6.expand(record, db)


@pytest.mark.parametrize("change", ["operation", "route", "reference", "audit_lane"])
def test_original_solution_tags_must_match_admission(catalog, tmp_path, change):
    def modify(db, bundle):
        key, raw = db.execute("SELECT rowid, record FROM solution_tags ORDER BY rowid LIMIT 1").fetchone()
        tags = json.loads(raw)
        if change == "operation":
            tags["operation"] = "independent"
        elif change == "reference":
            del tags["reference"]
        else:
            tags["route"] = "cross_target"
            if change == "audit_lane":
                tags["audit_lane"] = "reserved"
        db.execute("UPDATE solution_tags SET record=? WHERE rowid=?", (json.dumps(tags), key))

    old = stopped(catalog, tmp_path, customize=modify)
    with pytest.raises(ValueError, match="solution attribution"):
        with migration._read(old.state):
            pass
