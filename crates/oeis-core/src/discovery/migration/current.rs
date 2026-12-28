//! Read a stopped publication without expanding its history in Python.

use crate::discovery::store::{sqlite_error, Store};
use crate::training_seal::query_digest;
use pyo3::prelude::*;
use rusqlite::Connection;
use sha2::{Digest, Sha256};

/// Re-attestations already have a historical occurrence. Count new origins
/// times recipients without enumerating the cross product or decoding proofs.
#[pyfunction]
pub fn live_occurrences(py: Python<'_>, db: &Store) -> PyResult<i64> {
    py.detach(|| {
        db.with_db(|conn| {
            conn.query_row(
                "SELECT coalesce(sum((SELECT count(*) FROM recipient_verdicts v
                    WHERE v.evaluation=f.evaluation)),0)
                 FROM origin_summary a JOIN fitted_proposals f ON f.id=a.proposal
                 WHERE a.solver!='reattest'",
                [],
                |row| row.get(0),
            )
            .map_err(sqlite_error)
        })
    })
}

/// Independently commit immutable installed rows in physical ordinal order.
/// A live writer appends to the dictionary and offer tables, never to the
/// historical audit partition. Mutable evaluation counters have separate roots.
#[pyfunction(signature = (db, bounds=None))]
pub fn imported_digest(
    py: Python<'_>,
    db: &Store,
    bounds: Option<[i64; 4]>,
) -> PyResult<([i64; 4], String)> {
    py.detach(|| {
        db.with_db(|conn| {
            let mut hash = Sha256::new();
            hash.update(b"installed/immutable/v1");
            for query in [
                "SELECT name,sql FROM sqlite_schema WHERE type='view' AND name IN
                ('historical_audits','evidence_occurrences','attested_links','selection_history',
                 'origin_summary','fitted_proposals') ORDER BY name",
                "SELECT * FROM audit_events NOT INDEXED ORDER BY ordinal",
                "SELECT * FROM audit_profiles NOT INDEXED ORDER BY id",
                "SELECT * FROM evidence_blocks NOT INDEXED ORDER BY id",
            ] {
                hash.update(query_digest(conn, query, []).map_err(sqlite_error)?);
            }
            let limits = match bounds {
                Some(saved) => saved,
                None => conn
                    .query_row(
                        "SELECT (SELECT ifnull(max(id),0) FROM evidence_objects),
                       (SELECT ifnull(max(rowid),0) FROM proposal_keys),
                       (SELECT ifnull(max(id),0) FROM proposal_profiles),
                       (SELECT ifnull(max(ref),0) FROM evaluation_sizes)",
                        [],
                        |r| Ok([r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?]),
                    )
                    .map_err(sqlite_error)?,
            };
            for (query, bound) in [
                "SELECT * FROM evidence_objects NOT INDEXED WHERE id<=? ORDER BY id",
                "SELECT rowid,* FROM proposal_keys NOT INDEXED WHERE rowid<=? ORDER BY rowid",
                "SELECT * FROM proposal_profiles NOT INDEXED WHERE id<=? ORDER BY id",
                "SELECT ref,evaluation FROM evaluation_sizes NOT INDEXED WHERE ref<=? ORDER BY ref",
            ]
            .into_iter()
            .zip(limits)
            {
                hash.update(bound.to_le_bytes());
                hash.update(query_digest(conn, query, [bound]).map_err(sqlite_error)?);
            }
            Ok((limits, crate::catalog::hex_digest(&hash.finalize())))
        })
    })
}

/// The occurrence seal predates rank construction and template transfer.
/// Freeze the completed indexes now. Future exact additions have a strictly
/// later generation and retain the existing learner membership commitment.
#[pyfunction(signature=(db, expected=None))]
pub fn transition_digest(
    py: Python<'_>,
    db: &Store,
    expected: Option<super::templates::Summary>,
) -> PyResult<String> {
    py.detach(|| db.with_db(|conn| {
        let mut hash = Sha256::new();
        hash.update(b"installed/transition/v1");
        let has = |name| conn.table_exists(Some("main"), name).map_err(sqlite_error);
        let mut extend = |query: &str| -> PyResult<()> {
            hash.update(query.as_bytes());
            hash.update(query_digest(conn, query, []).map_err(sqlite_error)?);
            Ok(())
        };
        if has("historical_firsts")? {
            extend("SELECT entry FROM historical_firsts ORDER BY entry")?;
        }
        if has("audit_events")? || has("audit_rank_guard")? {
            let guarded = has("audit_rank_guard")?;
            let valid = if !has("audit_order")? || !has("audit_rank_cut")? {
                false
            } else if !guarded {
                expected.is_none() && has("evidence_inventory")?
                    && crate::discovery::review::verify_legacy_order(conn).map_err(sqlite_error)?
            } else {
                conn.query_row("SELECT (SELECT count(*) FROM audit_rank_cut)=1
                AND (SELECT count(*) FROM audit_rank_guard)=1
                AND EXISTS(SELECT 1 FROM audit_rank_guard g JOIN audit_rank_cut
                  USING(version,through,n,root,snapshot,epoch)
                  JOIN discovery_epoch d ON d.snapshot=g.snapshot AND d.epoch=g.epoch
                  WHERE version IN (2,3) AND through=coalesce((SELECT max(ordinal) FROM audit_events),0)
                  AND n=coalesce((SELECT max(position) FROM audit_order WHERE qualify=0),0))
                AND 12=(SELECT count(*) FROM sqlite_schema
                  WHERE type='trigger' AND name GLOB 'invalidate_rank_*')", [], |r| r.get::<_, bool>(0)).map_err(sqlite_error)?
            };
            if !valid {
                return Err(pyo3::exceptions::PyValueError::new_err("invalid completed review ranks"));
            }
            extend("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND name GLOB 'invalidate_rank_*' ORDER BY name")?;
            extend("SELECT * FROM audit_rank_cut")?;
            if guarded {
                extend("SELECT * FROM audit_rank_guard")?;
            }
            extend("SELECT * FROM audit_order ORDER BY qualify,position")?;
        }
        if has("template_keys")? {
            let (count, sum) = super::templates::baseline(conn, expected)?;
            hash.update(b"templates");
            hash.update(count.to_be_bytes());
            hash.update(sum);
        } else if expected.is_some() {
            return Err(pyo3::exceptions::PyValueError::new_err("missing template index"));
        }
        Ok(crate::catalog::hex_digest(&hash.finalize()))
    }))
}

fn quoted(name: &str) -> String {
    format!("\"{}\"", name.replace('"', "\"\""))
}

/// Physical page addresses can move. Everything observable in SQL, including
/// implicit cursor positions and SQLite value types, must survive a repack.
fn image_digest(conn: &Connection) -> rusqlite::Result<Vec<u8>> {
    digest_selected(conn, |_| true)
}

fn digest_selected(conn: &Connection, include: impl Fn(&str) -> bool) -> rusqlite::Result<Vec<u8>> {
    let mut hash = Sha256::new();
    hash.update(b"maintenance/rows/v1");
    for sql in [
        "PRAGMA user_version",
        "PRAGMA application_id",
        "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name",
    ] {
        hash.update(query_digest(conn, sql, [])?);
    }
    hash_rows(conn, &mut hash, include)?;
    Ok(hash.finalize().to_vec())
}

pub(super) fn hash_rows(
    conn: &Connection,
    hash: &mut Sha256,
    include: impl Fn(&str) -> bool,
) -> rusqlite::Result<()> {
    let mut tables = conn.prepare(
        "SELECT name,wr FROM pragma_table_list WHERE schema='main' AND type='table'
         AND name!='sqlite_schema' ORDER BY name",
    )?;
    let mut rows = tables.query([])?;
    while let Some(row) = rows.next()? {
        let name = row.get::<_, String>(0)?;
        if !include(&name) {
            continue;
        }
        let (fields, order) = if row.get::<_, bool>(1)? {
            let mut keys =
                conn.prepare("SELECT name FROM pragma_table_xinfo(?) WHERE pk>0 ORDER BY pk")?;
            let names = keys
                .query_map([&name], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            (
                "*",
                names
                    .iter()
                    .map(|n| quoted(n))
                    .collect::<Vec<_>>()
                    .join(","),
            )
        } else {
            ("rowid,*", "rowid".to_owned())
        };
        let sql = format!(
            "SELECT {fields} FROM {} NOT INDEXED ORDER BY {order}",
            quoted(&name)
        );
        hash.update(query_digest(conn, &sql, [])?);
    }
    Ok(())
}

/// The schema and all immutable publication and rank rows are frozen before
/// the first template range. The importer checks the three changing tables
/// against the authenticated source cursor separately on restart and seal.
#[pyfunction]
pub fn import_index_digest(py: Python<'_>, db: &Store) -> PyResult<Vec<u8>> {
    py.detach(|| {
        db.with_db(|conn| {
            digest_selected(conn, |name| {
                !matches!(
                    name,
                    "migration_ranges" | "template_periods" | "template_keys"
                )
            })
            .map_err(sqlite_error)
        })
    })
}

#[pyfunction]
pub fn maintenance_digest(py: Python<'_>, db: &Store) -> PyResult<Vec<u8>> {
    py.detach(|| db.with_db(|conn| image_digest(conn).map_err(sqlite_error)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repack_preserves_sparse_positions_and_storage_classes() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(
            "CREATE TABLE t(x);
             CREATE VIEW live AS SELECT x FROM t;
             INSERT INTO t(rowid,x) VALUES(17,'abc');
             CREATE TABLE s(x TEXT PRIMARY KEY, y) WITHOUT ROWID;
             INSERT INTO s VALUES('a','abc');",
        )
        .unwrap();
        let before = image_digest(&conn).unwrap();
        conn.execute_batch("UPDATE s SET y=cast(y AS BLOB)")
            .unwrap();
        assert_ne!(before, image_digest(&conn).unwrap());
        conn.execute_batch("UPDATE s SET y='abc'").unwrap();
        assert_eq!(before, image_digest(&conn).unwrap());
        conn.execute_batch("UPDATE t SET rowid=18").unwrap();
        assert_ne!(before, image_digest(&conn).unwrap());
    }
}
