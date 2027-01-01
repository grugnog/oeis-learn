"""Selective reads and independent source comparisons on installed-format shards."""

from contextlib import closing, contextmanager
import json
from random import Random

import pytest

from fixtures.publication import IDENTITY, LONG, SHORT, evaluated
from oeis_learn import _native, evidence_parquet, evidence_store as store, migration, publication
from oeis_learn import migration_source
from oeis_learn.tested import encode


def counted(db, action):
    db.trace(True)
    try:
        result = action()
    finally:
        queries = [" ".join(sql.lower().split()) for sql in db.trace(False)]
    metadata = sum("from current_examples c" in sql for sql in queries)
    details = sum("select e.binding,p.data from fitted_proposals" in sql for sql in queries)
    return result, metadata, details


def test_random_receipts_and_donors_follow_supplier_changes(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        first = publication.prepare(*evaluate())
        second = publication.prepare(*evaluate(2, origin=LONG))
        ids = publisher.publish(first)
        assert publisher.publish(second) == ids
        view, scans, loads = counted(db, publisher.training)
        assert scans == 1 and loads == 0
        assert view.entry_ids == [SHORT, LONG]
        receipts = {entry: publisher.verdict(identity) for entry, identity in ids.items()}
        order = Random(10).choices(sorted(ids), k=64)
        assert [publisher.verdict(ids[e]) for e in order] == [receipts[e] for e in order]

        # Record the cost of the scalar control on a page with repeated keys.
        page = Random(10).choices([SHORT, LONG], k=64)
        rows, scans, loads = counted(db, lambda: [view.donor(e, IDENTITY) for e in page])
        assert rows == [(first["binding"], first["proposals"][0])] * len(page)
        assert 0 < loads <= len(page) and scans <= len(page)
        generation = view.generation
        db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY, witness TEXT)")
        db.execute("INSERT INTO revoked_proposals VALUES(?,'first')", (first["proposals"][0]["id"],))
        # Revoking a supplier alone need not advance the membership generation.
        publisher.advance_training(view)
        assert view.generation == generation
        for e in (SHORT, LONG):
            assert view.donor(e, IDENTITY) == (second["binding"], second["proposals"][0])
            assert view.origins[e, IDENTITY] == second["proposals"][0]["id"]
            assert publisher.verdict(ids[e], surviving_only=True)["proposals"] == second["proposals"]
        db.execute("INSERT INTO revoked_proposals VALUES(?,'last')", (second["proposals"][0]["id"],))
        with pytest.raises(ValueError, match="no surviving"):
            view.donor(SHORT, IDENTITY)
        publisher.publish(withdraw=[ids[SHORT], ids[LONG]])
        with pytest.raises(ValueError, match="stale donor"):
            view.donor(SHORT, IDENTITY)
        publisher.advance_training(view)
        assert not view.entry_ids and not view.support and not view.origins
        with pytest.raises(ValueError, match="withdrawn donor"):
            view.donor(LONG, IDENTITY)


def donor_program(number):
    """Distinct grammar-compatible structures returning the index on this cut."""
    if not 0 <= number < 2**16:
        raise ValueError("structure outside fixture range")
    # Constant-only trees can disappear under the normal rewrite policy.
    term = "(add $index (int 1))"
    for bit in f"{number:016b}":
        op = "mul" if bit == "1" else "add"
        term = f"({op} $index {term})"
    return f"(program (return (select (lt $index (int 0)) {term} $index)))"


def test_ten_thousand_same_entry_structures_keep_order_and_counted_point_reads(catalog, tmp_path):
    # Projection-only stress fixture. Reuse a checked source and eligibility
    # result. Full executable verification belongs to the real reader trials.
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        structures = {donor_program(i): str(i) for i in range(9999)}
        db.execute("CREATE TEMP TABLE page_keys(structure TEXT, k TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO page_keys VALUES(?,?)", list(structures.items()))
        db.execute("""INSERT INTO fitted_evaluations(id,revision,policy,rules,binding,target)
            SELECT k,revision,policy,rules,json_object('structure',p.structure),'[]'
            FROM page_keys p JOIN fitted_evaluations e ON e.id=(
                SELECT evaluation FROM recipient_verdicts WHERE id=?)""", (ids[SHORT],))
        db.executescript("""
            INSERT INTO fitted_proposals SELECT k,k,json_object('id',k) FROM page_keys;
            INSERT INTO origin_summary SELECT k,'fast','A000001','{}',0 FROM page_keys;
        """)
        db.execute("""INSERT INTO recipient_verdicts
            SELECT k,k,v.entry,k,v.result,k FROM page_keys JOIN recipient_verdicts v ON v.id=?""", (ids[SHORT],))
        db.execute("INSERT INTO current_examples SELECT ?,structure,k FROM page_keys", (SHORT,))
        db.execute("INSERT INTO learning_use(verdict,offered_generation) SELECT k,1 FROM page_keys")
        view, scans, loads = counted(db, publisher.training)
        assert scans == 1 and loads == 0
        assert list(view.examples[SHORT]) == sorted([IDENTITY, *structures])
        assert len({id(row[0]) for row in view.examples[SHORT].values()}) == 1
        keys = sorted(structures)
        # Remove and reinsert a large prefix in reverse input order. The
        # remaining structures must keep the same positions as a full rebuild.
        prefix = [(SHORT, key) for key in reversed(keys[:5000])]
        db.executemany("DELETE FROM current_examples WHERE entry=? AND structure=?", prefix)
        view.refresh(prefix, view.generation)
        assert list(view.examples[SHORT]) == sorted([IDENTITY, *keys[5000:]])
        db.executemany("INSERT INTO current_examples VALUES(?,?,?)",
                       [(entry, key, structures[key]) for entry, key in prefix])
        view.refresh(prefix, view.generation)
        rebuilt = publisher.training()
        assert list(view.examples[SHORT].items()) == list(rebuilt.examples[SHORT].items())
        assert view.origins == rebuilt.origins and view.support == rebuilt.support
        assert len({id(row[0]) for row in view.examples[SHORT].values()}) == 1
        for key in (keys[0], Random(10).choice(keys), keys[-1]):
            row, scans, loads = counted(db, lambda: view.donor(SHORT, key))
            assert row == ({"structure": key}, {"id": structures[key]})
            assert scans <= 1 and loads == 1
        # An unrelated alternative must neither expand nor validate on this
        # lookup. Its own verification still rejects the corrupt payload.
        db.execute("UPDATE recipient_verdicts SET result='{}' WHERE id=?", (structures[keys[-1]],))
        assert view.donor(SHORT, keys[0])[1] == {"id": structures[keys[0]]}
        with pytest.raises(ValueError):
            view.donor(SHORT, keys[-1])


@contextmanager
def _staged(old, root, *, rows, shard_groups=2):
    pytest.importorskip("pyarrow.parquet")
    stage = root/"preview"
    report = migration.migrate(old.state, old.catalog, root/"destination", stage=stage,
                               rows=rows, shard_groups=shard_groups)
    with (closing(_native.Store(stage/"work.sqlite")) as db,
          store.Reader.embedded(db, stage/"shards", report["storage"]["inventory"], None) as reader):
        yield reader


def _expected(old):
    # Read the producer's own tables before comparing the sealed archive.
    # A shared mistake in the migration writer and reader must still fail.
    with migration_source.read(old.state) as source:
        rows = list(source.db.execute("""SELECT p.data,e.binding,v.entry,v.result,s.prompt
            FROM fitted_proposals p JOIN fitted_evaluations e ON e.id=p.evaluation
            JOIN recipient_verdicts v ON v.evaluation=e.id JOIN recipient_sources s ON v.entry=s.entry
            ORDER BY v.rowid,p.rowid"""))
    return [(json.loads(offer), json.loads(binding), entry, json.loads(check), json.loads(prompt))
            for offer, binding, entry, check, prompt in rows]


def _assert_record(record, expected):
    offer, binding, entry, check, prompt = expected
    key, data, decision = record[:3]
    assert key[2] == entry
    assert data["attempt"] == offer, "producer attempt"
    assert data["history"] == offer["rewrite"] and data["binding"] == binding
    assert data["prompt"] == prompt and data["origin"] == offer["origin"]
    assert {k: data["qualification"][k] for k in check} == check
    assert decision["status"] == "reusable" and decision["prefix"] == check["matched"] == 32


def test_evidence_resolves_only_the_requested_row(stopped_publication, tmp_path, monkeypatch):
    expected = _expected(stopped_publication)
    with _staged(stopped_publication, tmp_path, rows=3) as reader:
        for (record, guest, extra), old in zip(reader.envelopes(), expected, strict=True):
            _assert_record(record, old)
            assert guest == bytes(_native.guest_bytes()) and extra == "{}"
        original = store._join
        decoded = []
        def observed(*args):
            decoded.append(1)
            return original(*args)
        monkeypatch.setattr(store, "_join", observed)
        # Duplicate requests need only one slice within this three-row group.
        import pyarrow.compute as pc
        monkeypatch.setattr(pc, "take", lambda *a, **kw: pytest.fail("gathered a single row"))
        canonical = []
        def measured(value):
            if isinstance(value, tuple) and len(value) == 4:
                canonical.append(1)
            return encode(value)
        monkeypatch.setattr(store, "encode", measured)
        a, b = reader.page([2, 2])
        assert a == b and len(decoded) == len(canonical) == 1
        _assert_record(a, expected[1])
        reader.page([2])
        assert reader._guest.cache_info().hits >= 1
        with pytest.raises(ValueError, match="budget"):
            reader.page([2, 2], budget=len(encode(a)))
        with pytest.raises(ValueError):
            reader.page([True])


def test_review_resolves_only_its_original_and_decision(stopped_publication, tmp_path, monkeypatch):
    reference = _expected(stopped_publication)
    with _staged(stopped_publication, tmp_path, rows=3) as reader:
        expected = [encode(record[:3]) for record in reader.records()]
        load = _native.read_evidence
        kinds = set()
        def observe(*args):
            objects = load(*args)
            kinds.update(name for name, _ in objects)
            return objects
        monkeypatch.setattr(_native, "read_evidence", observe)
        for ordinal in (2, 1, 4, 3, 5, 1, 2):
            record = reader.audit(ordinal)
            _assert_record(record, reference[ordinal-1])
            assert encode(record) == expected[ordinal-1]
            # Neither position strings nor nested metadata may leak caller mutations.
            record[1]["qualification"]["coverage"].clear()
            record[1]["binding"]["executable"]["wasm"].clear()
            record[1]["history"] = None
        assert "proof" in kinds and not kinds.intersection({"publication", "proposal", "guest"})
        for invalid in (0, True, 6):
            with pytest.raises(ValueError):
                reader.audit(invalid)
        with pytest.raises(ValueError, match="budget|limit"):
            reader.audit(1, budget=len(expected[0])-1)
        assert encode(reader.audit(1, budget=len(expected[0]))) == expected[0]

        # Warm reads must still authenticate the current payload and projections.
        db = reader.db
        reader.audit(1)
        for change in (
            "UPDATE audit_events SET matched=matched+1 WHERE ordinal=1",
            "UPDATE audit_events SET slot=1 WHERE ordinal=1",
            "UPDATE evidence_objects SET payload=x'72' WHERE kind='binding'",
            "UPDATE evidence_blocks SET digest=zeroblob(32) WHERE id=1",
            "UPDATE evidence_blocks SET payload=x'72',shard=NULL,group_no=NULL,shard_bytes=NULL WHERE id=1",
            "UPDATE evidence_blocks SET stored_bytes=stored_bytes+1 WHERE id=1",
            "UPDATE evidence_blocks SET records=records+1 WHERE id=1",
            "UPDATE evidence_blocks SET payload_bytes=1 WHERE id=1",
        ):
            db.execute("BEGIN")
            db.execute(change)
            with pytest.raises(ValueError):
                reader.audit(1)
            db.execute("ROLLBACK")
            assert encode(reader.audit(1)) == expected[0]

        # A valid adjacent slot must not redirect a request to its neighbour.
        db.execute("BEGIN")
        db.execute("UPDATE audit_events SET slot=1 WHERE ordinal=1")
        for page in ([1], [3, 1], [1, 1, 4]):
            with pytest.raises(ValueError):
                reader.page(page)
        db.execute("ROLLBACK")


def test_parquet_review_reuses_one_bounded_authenticated_projection(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    with _staged(stopped_publication, tmp_path, rows=3) as reader:
        root = reader.root
        expected = [record[:3] for record in reader.records()]
        reads = []
        read = pq.ParquetFile.read_row_group

        def observe(image, group, *, columns=None, use_threads):
            reads.append((group, columns))
            return read(image, group, columns=columns, use_threads=use_threads)

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", observe)
        for n in (1, 3, 2, 5, 4, 1):
            assert reader.audit(n) == expected[n-1]
        assert [group for group, _ in reads] == [0, 1, 0]
        for _, columns in reads:
            assert {"selection", "proof", "guest_sha256"}.issubset(columns)
            assert not {"extra", "publication", "proposal", "guest"}.intersection(columns)

        # Page access and full verification must still use all columns.
        reads.clear()
        assert reader.page([2])[0][:3] == expected[1]
        reader.verify()
        assert reads == [(0, None), (0, None), (1, None)]
        reader.groups.close()
        with monkeypatch.context() as m:
            m.setattr(evidence_parquet, "REVIEW_BYTES", 1)
            reads.clear()
            reader.audit(1)
            reader.audit(2)
            assert len(reads) == 2

        reader.audit(1)
        path = root/evidence_parquet.name(1)
        replacement = tmp_path/"replacement"
        replacement.write_bytes(b"!" + path.read_bytes()[1:])
        replacement.replace(path)
        with pytest.raises(ValueError, match="shard digest"):
            reader.audit(1)


def test_bad_location_and_oversized_block_never_resume(tmp_path, stopped_publication):
    old = stopped_publication
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"

    def interrupt(point):
        if point == "committed":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, stage=stage, fault=interrupt)
    image = tmp_path/".stage.preparing"/"work.sqlite"
    with closing(_native.Store(image)) as db:
        db.execute("UPDATE audit_events SET slot=100 WHERE ordinal=1")
    with pytest.raises(ValueError, match="projection"):
        migration.migrate(*args, stage=stage, resume=True)
    with closing(_native.Store(image)) as db:
        db.execute("UPDATE audit_events SET slot=0 WHERE ordinal=1")
        db.execute("UPDATE evidence_blocks SET payload_bytes=99999999999")
    with pytest.raises(ValueError, match="budget"):
        migration.migrate(*args, stage=stage, resume=True)
    assert not stage.exists() and not args[-1].exists()


def test_shard_locations_and_bounded_reads(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    expected = _expected(stopped_publication)
    with _staged(stopped_publication, tmp_path, rows=1, shard_groups=3) as reader:
        assert (reader.report["blocks"], reader.report["shards"]) == (5, 2)
        parts = sorted(reader.root.glob("*.parquet"))
        for part, groups in zip(parts, (3, 2), strict=True):
            with pq.ParquetFile(part) as image:
                assert image.num_row_groups == groups
                assert {"publication", "proposal", "origin", "attempt", "rule", "matched", "status"} <= set(image.schema.names)
        reads = []
        original = pq.ParquetFile.read_row_group

        def counted(self, group, *args, **kwargs):
            reads.append(group)
            return original(self, group, *args, **kwargs)

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", counted)
        assert not reader.db.execute("""SELECT id FROM evidence_objects
            WHERE kind IN ('proposal','publication','origin','selection')""").fetchall()
        assert not reader.db.execute("SELECT id FROM evidence_blocks WHERE payload IS NOT NULL").fetchall()
        order = [5, 3, 5]
        result = reader.page(order)
        assert reads == [1, 2]
        for record, ordinal in zip(result, order, strict=True):
            _assert_record(record, expected[ordinal-1])
        assert result[0] == result[2]
        with pytest.raises(ValueError, match="budget"):
            reader.page(order, budget=sum(len(encode(row)) for row in result)-1)
        # A cached file descriptor must never hide a removed shard.
        parts[-1].unlink()
        with pytest.raises(ValueError, match="missing segment"):
            reader.page(order)


def test_parquet_donor_reads_only_the_matching_selection(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    from oeis_learn import retained

    expected = _expected(stopped_publication)
    with _staged(stopped_publication, tmp_path, rows=2) as reader:
        records = list(reader.records())
        reads = []
        read = pq.ParquetFile.read_row_group

        def observe(image, group, *, columns=None, use_threads):
            reads.append((group, columns))
            return read(image, group, columns=columns, use_threads=use_threads)

        with monkeypatch.context() as m:
            m.setattr(pq.ParquetFile, "read_row_group", observe)
            m.setattr(_native, "read_evidence", lambda *args: pytest.fail("expanded an unrelated object"))
            for ordinal in (2, 5, 4, 1, 2):
                _, data, _, (_, proposal) = records[ordinal-1]
                raw = encode(dict(evidence_ordinal=ordinal))
                history = retained.selection_history(raw, proposal, reader, binding=data["binding"])
                assert history == expected[ordinal-1][0]["rewrite"] and history["original"] is data["binding"]
                history["trace"].append("caller mutation")
            assert reads == [(g, ["ordinal", "identity", "selection"]) for g in (0, 0, 1)]

        # Repair without a bound donor and verification still use the complete record.
        assert retained.selection_history(raw, proposal, reader) == data["history"]
        reader.verify()

        db, live = reader.db, reader
        def select(n):
            return live.selection(n, proposal, data["binding"])

        for invalid in (True, 0, 6, 1, 3):
            with pytest.raises(ValueError, match="selection"):
                select(invalid)
        with pytest.raises(ValueError, match="selection"):
            live.selection(2, proposal.upper(), data["binding"])
        for change in (
            "UPDATE audit_events SET identity=zeroblob(32) WHERE ordinal=2",
            "UPDATE audit_events SET selection=proof WHERE ordinal=2",
            "UPDATE audit_events SET slot=-1 WHERE ordinal=2",
            "UPDATE audit_events SET slot=0 WHERE ordinal=2",
            "UPDATE audit_events SET slot=2 WHERE ordinal=2",
            "UPDATE evidence_blocks SET first_ordinal=0 WHERE id=1",
            "UPDATE evidence_blocks SET group_no=1 WHERE id=1",
            "UPDATE evidence_blocks SET records=3 WHERE id=1",
            "UPDATE evidence_blocks SET digest=zeroblob(32) WHERE id=1",
            "UPDATE evidence_blocks SET shard_bytes=shard_bytes+1 WHERE id=1",
            "UPDATE evidence_blocks SET stored_bytes=stored_bytes+1 WHERE id=1",
            "UPDATE evidence_blocks SET payload_bytes=1 WHERE id=1",
            "UPDATE evidence_blocks SET payload_bytes=99999999999 WHERE id=1",
        ):
            assert select(2) == data["history"]
            db.execute("BEGIN")
            db.execute(change)
            with pytest.raises(ValueError):
                select(2)
            db.execute("ROLLBACK")

        # A malformed factor must never silently overwrite the original or drop its binding.
        def damaged(image, *args, **kwargs):
            import pyarrow as pa

            table = read(image, *args, **kwargs)
            return table.set_column(2, "selection", pa.array([b"", encoded]))

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", damaged)
        for encoded in (None, b"{}", b"[1,[]]", b"[{},null]", b'[{},["guest"]]',
                        b'[{},["original","original"]]', b'[{"original":null},["original"]]'):
            live.groups.close()
            with pytest.raises(ValueError):
                select(2)


def test_donor_projection_budget_and_eviction(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    with _staged(stopped_publication, tmp_path, rows=1, shard_groups=5) as reader:
        records = list(reader.records())
        reads = []
        read = pq.ParquetFile.read_row_group

        def observe(image, group, **kwargs):
            table = read(image, group, **kwargs)
            reads.append((group, table.get_total_buffer_size()))
            return table

        def select(n):
            _, data, _, (_, proposal) = records[n-1]
            assert reader.selection(n, proposal, data["binding"]) == data["history"]

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", observe)
        for n in (1, 2, 1, 2):
            select(n)
        assert [g for g, _ in reads] == [0, 1]
        reader.groups.close()
        with monkeypatch.context() as m:
            m.setattr(evidence_parquet, "SELECTION_GROUPS", 2)
            reads.clear()
            for n in (1, 2, 1, 4, 1, 2):
                select(n)
            assert [g for g, _ in reads] == [0, 1, 3, 1]
        reader.groups.close()
        monkeypatch.setattr(evidence_parquet, "SELECTION_BYTES", max(n for _, n in reads))
        reads.clear()
        for n in (1, 1, 2, 2, 1):
            select(n)
        assert [g for g, _ in reads] == [0, 1, 0]
        reader.groups.close()
        monkeypatch.setattr(evidence_parquet, "SELECTION_BYTES", 1)
        reads.clear()
        select(1)
        select(1)
        assert len(reads) == 2


def test_parquet_donor_reuses_only_recent_unchanged_shards(stopped_publication, tmp_path, monkeypatch):
    pq = pytest.importorskip("pyarrow.parquet")
    monkeypatch.setattr(evidence_parquet, "OPEN_SHARDS", 2)
    with _staged(stopped_publication, tmp_path, rows=1, shard_groups=1) as reader:
        root = reader.root
        records = list(reader.records())
        images = []
        read = pq.ParquetFile.read_row_group

        def observe(image, *args, **kwargs):
            images.append(image)
            return read(image, *args, **kwargs)

        monkeypatch.setattr(pq.ParquetFile, "read_row_group", observe)

        def select(ordinal, source=reader):
            _, data, _, (_, proposal) = records[ordinal-1]
            assert source.selection(ordinal, proposal, data["binding"]) == data["history"]

        for ordinal in (1, 2, 1, 4):
            select(ordinal)
        first, second, fourth = images
        assert second.closed and not first.closed and not fourth.closed
        with store.Reader.bind(reader.db, reader) as rebound:
            select(1, rebound)
            assert images[-1] is not first
        assert images[-1].closed and not first.closed
        path = root/evidence_parquet.name(1)
        original = path.read_bytes()
        replacement = tmp_path/"replacement"
        replacement.write_bytes(b"!" + original[1:])
        replacement.replace(path)
        with pytest.raises(ValueError):
            select(1)
        assert first.closed
        path.write_bytes(original)
        select(1)
        assert images[-1] is not first
        other = path.rename(tmp_path/"other")
        path.symlink_to(other)
        with pytest.raises(ValueError):
            select(1)
        assert images[-1].closed
    assert all(image.closed for image in images)
