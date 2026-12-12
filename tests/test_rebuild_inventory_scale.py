import json
import os
import sqlite3
from contextlib import closing

from oeis_learn.rebuild_inventory import inventory, publish_inputs, publish_receipt


def test_publish_individual_rows_above_sqlite_value_limit():
    # The larger setting exercises the workstation cardinality using synthetic,
    # already evaluated decisions. The default keeps the regular CPU gate fast.
    size = int(os.getenv("OEIS_TEST_REBUILD_ORIGINALS", "4096"))
    with closing(sqlite3.connect(":memory:")) as journal, closing(sqlite3.connect(":memory:")) as archive:
        journal.execute("PRAGMA temp_store=MEMORY")
        archive.execute("PRAGMA temp_store=MEMORY")
        journal.executescript("""
            CREATE TABLE inputs(id TEXT PRIMARY KEY, entry TEXT, generation INTEGER, decision TEXT,
                                data TEXT, representative TEXT);
            CREATE TABLE retries(id TEXT, data TEXT);
            CREATE INDEX retries_by_input ON retries(id);
            CREATE TABLE comparison_retries(id TEXT PRIMARY KEY);
        """)
        archive.executescript("""
            CREATE TABLE rebuild_receipts(generation INTEGER PRIMARY KEY,receipt TEXT,report TEXT);
            CREATE TABLE rebuild_inputs(generation INTEGER,id TEXT,entry TEXT,decision TEXT,
                representative TEXT,data TEXT,PRIMARY KEY(generation,id));
        """)
        archive.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16_384)
        journal.execute("""WITH RECURSIVE seq(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM seq WHERE x+1<?)
            INSERT INTO inputs SELECT printf('%064x',x),'A055642',1+(x%3),
            CASE x%64 WHEN 0 THEN 'representative' WHEN 1 THEN 'alias' ELSE 'unresolved' END,
            CASE WHEN x%64 < 2 THEN json_object('rule','saved','evidence',json_object(
                'structure',printf('template-%d',x/64),'executable',json_array(x/64),
                'qualification',json_object('band','20-99','matched',24,'stop_reason','source_end'),
                'rewrite',json_object('disposition','identical')))
                ELSE '{"detail":"missing source original"}' END,
            CASE WHEN x%64 < 2 THEN printf('%064x',x-x%64) END FROM seq""", (size,))
        receipt = {"generation": 3}
        report = inventory(journal, receipt)
        winners, aliases = (size + 63) // 64, (size + 62) // 64
        assert "inputs" not in report and report["original_rows"] == size
        assert report["canonical_templates"] == report["distinct_fitted_programs"] == winners
        assert report["by_entry"]["A055642"]["dispositions"] == {
            "unresolved": size-winners-aliases, "alias": aliases, "representative": winners}
        def audit(rule, discovery, representative):
            assert rule == "saved"
            return ("active_audit" if representative else "published_audit"), discovery["structure"]
        publish_inputs(archive, journal, 1, audit)
        publish_receipt(archive, 1, receipt, report)
        archive.commit()
        stored, = archive.execute("SELECT report FROM rebuild_receipts").fetchone()
        assert len(stored) < 2048 and json.loads(stored) == report
        assert archive.execute("SELECT count(*),min(json_extract(data,'$.source_generation')),"
                               "max(json_extract(data,'$.source_generation')) FROM rebuild_inputs").fetchone() == (size, 1, 3)
