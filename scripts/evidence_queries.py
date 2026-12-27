"""Optional read-only aggregate check. Run in a separate process on a sealed private copy."""

from importlib.util import find_spec
import json
from pathlib import Path
import sys


def queries(database, files):
    if find_spec("duckdb") is None or find_spec("duckdb_extension_sqlite_scanner") is None:
        return None
    import duckdb
    import duckdb_extension_sqlite_scanner as scanner

    extension = Path(scanner.__file__).parent/"extensions"/f"v{duckdb.__version__}"/"sqlite_scanner.duckdb_extension"
    if not extension.is_file():
        return None
    config = dict(autoinstall_known_extensions=False, autoload_known_extensions=False, threads=1)
    with duckdb.connect(config=config) as con:
        def quoted(path):
            return "'" + str(path).replace("'", "''") + "'"

        con.execute("LOAD " + quoted(extension))
        con.execute("ATTACH " + quoted(database) + " AS evidence (TYPE SQLITE, READ_ONLY)")
        relation = "evidence.evidence_occurrences AS e"
        indexed = None
        if files:
            # Bind an explicit inventory. A directory may contain an interrupted write.
            con.read_parquet(files).create_view("detail")
            count, distinct = con.execute("SELECT count(*),count(DISTINCT ordinal) FROM detail").fetchone()
            if count != distinct:
                raise ValueError("duplicate evidence occurrence")
            # Compare each projected value. Equal totals can hide a swap between
            # two recipients. The archive key is unique on both sides, so the
            # grouped counts below also validate the join without repeating it.
            relation += """ JOIN detail d ON d.ordinal=e.ordinal AND d.identity=e.identity AND d.entry=e.entry
                         AND d.generation=e.generation AND d.representative=e.representative
                         AND d.status=e.status AND d.matched=e.matched AND d.prefix=e.prefix"""
            indexed, = con.execute("SELECT count(*) FROM evidence.evidence_occurrences").fetchone()
            if count != indexed:
                raise ValueError("unmatched detail rows")
        # Count multi-origin recipient groups separately. A repeated occurrence always
        # contributes to coverage, even when several offers support one evaluation.
        totals = con.execute("""WITH groups AS (
            SELECT e.generation,e.status,e.entry,e.evaluation,count(*) AS n,sum(e.matched) AS matches,
                   sum(e.prefix) AS verified,count(e.proposal) AS origins
            FROM """ + relation + """ GROUP BY 1,2,3,4)
            SELECT generation,status,sum(n),sum(matches),sum(verified),sum(origins),
                   count(DISTINCT evaluation),count(*) FILTER (WHERE origins>1)
            FROM groups GROUP BY 1,2 ORDER BY 1,2""").fetchall()
        if indexed is not None and sum(row[2] for row in totals) != indexed:
            raise ValueError("unmatched detail rows")
        return totals


if __name__ == "__main__":
    print(json.dumps(queries(**json.load(sys.stdin))))
