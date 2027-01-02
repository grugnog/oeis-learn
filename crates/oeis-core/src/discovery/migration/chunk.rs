//! A private cut has four parts. Hash each append-only row once in its
//! committing transaction. Recheck those same ranges before trusting a cursor.
//! Bind small mutable totals at every commit and inherited state at creation.
//! Reconstruct the remaining mutable projections (winners and evaluation sizes)
//! independently at restart and before sealing the copied image.

use super::super::store::{sqlite_error, Store};
use crate::training_seal::query_digest;
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::Connection;
use sha2::{
    digest::common::hazmat::{SerializableState, SerializedState},
    Digest, Sha256,
};

// Includes the references, physical payloads and selector tables as well as
// the public projections. The writer never repacks the private SQLite image.
// During import, learning_use and learning_entries only acquire first offers.
const APPEND: &[&str] = &[
    "audit_events",
    "audit_profiles",
    "evidence_blocks",
    "evidence_objects",
    "proposal_keys",
    "proposal_profiles",
    "fitted_evaluations",
    "evaluation_sizes",
    "recipient_sources",
    "recipient_verdicts",
    "membership_events",
    "learning_use",
    "learning_entries",
    "verdict_conflicts",
    "verdict_supplements",
    "extension_observations",
];
const SMALL: &[&str] = &[
    "discovery_epoch",
    "discovery_totals",
    "learning_state",
    "evaluation_counts",
    "qualification_changes",
];

#[pyfunction]
pub fn publication_static(py: Python<'_>, db: &Store) -> PyResult<Vec<u8>> {
    py.detach(|| {
        db.with_db(|conn| {
            let mut hash = Sha256::new();
            hash.update(b"migration/static/v1");
            super::current::hash_rows(conn, &mut hash, |name| {
                !APPEND.contains(&name)
                    && !SMALL.contains(&name)
                    && !matches!(
                        name,
                        "evidence_session" | "migration_cut" | "current_examples"
                    )
            })
            .map_err(sqlite_error)?;
            Ok(hash.finalize().to_vec())
        })
    })
}

#[pyfunction]
pub fn publication_counters(py: Python<'_>, db: &Store) -> PyResult<Vec<u8>> {
    py.detach(|| {
        db.with_db(|conn| {
            let mut hash = Sha256::new();
            hash.update(b"migration/counters/v1");
            // Optional supplement tables can first appear in any commit.
            for query in [
                "PRAGMA user_version",
                "PRAGMA application_id",
                "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name",
                // The owner and range chain already commit to pins. They
                // may span thousands of earlier assets. Compare the full
                // bytes once at each verification, not at every commit.
                "SELECT singleton,domain,length(pins),layout FROM evidence_session",
            ] {
                hash.update(query_digest(conn, query, []).map_err(sqlite_error)?);
            }
            for name in SMALL {
                let sql = format!("SELECT rowid,* FROM {name} NOT INDEXED ORDER BY rowid");
                hash.update(query_digest(conn, &sql, []).map_err(sqlite_error)?);
            }
            Ok(hash.finalize().to_vec())
        })
    })
}

fn optional(name: &str) -> bool {
    matches!(name, "verdict_supplements" | "extension_observations")
}

fn high_water(conn: &Connection) -> PyResult<Vec<i64>> {
    APPEND
        .iter()
        .map(|name| {
            if optional(name)
                && !conn
                    .table_exists(Some("main"), name)
                    .map_err(sqlite_error)?
            {
                return Ok(0);
            }
            let query = format!("SELECT coalesce(max(rowid),0) FROM {name}");
            conn.prepare_cached(&query)
                .map_err(sqlite_error)?
                .query_row([], |row| row.get(0))
                .map_err(sqlite_error)
        })
        .collect()
}

#[pyfunction]
pub fn publication_limits(py: Python<'_>, db: &Store) -> PyResult<Vec<i64>> {
    py.detach(|| db.with_db(high_water))
}

#[pyfunction]
pub fn publication_chunk(
    py: Python<'_>,
    db: &Store,
    previous: Vec<i64>,
    through: Vec<i64>,
) -> PyResult<Vec<u8>> {
    if previous.len() != APPEND.len() || through.len() != APPEND.len() {
        return Err(PyValueError::new_err("invalid publication boundaries"));
    }
    py.detach(|| {
        db.with_db(|conn| {
            let mut digest = Sha256::new();
            digest.update(b"migration/sql-range/v4");
            for ((name, start), end) in APPEND.iter().zip(previous).zip(through) {
                if start < 0 || end < start {
                    return Err(PyValueError::new_err("invalid publication boundaries"));
                }
                digest.update(start.to_le_bytes());
                digest.update(end.to_le_bytes());
                if start == end {
                    continue;
                }
                // The verdict count grows as later recipients arrive. Rebuild
                // it from verdicts_by_evaluation at the two independent checks.
                let fields = if *name == "evaluation_sizes" {
                    "ref,evaluation,proposals"
                } else {
                    "rowid,*"
                };
                let query = format!(
                    "SELECT {fields} FROM {name} NOT INDEXED
                     WHERE rowid>? AND rowid<=? ORDER BY rowid"
                );
                digest.update(query_digest(conn, &query, [start, end]).map_err(sqlite_error)?);
            }
            Ok(digest.finalize().to_vec())
        })
    })
}

#[pyfunction]
pub fn check_publication_limits(py: Python<'_>, db: &Store, expected: Vec<i64>) -> PyResult<()> {
    py.detach(|| db.with_db(|conn| {
        let bad = || PyValueError::new_err("changed publication ledger");
        if high_water(conn)? != expected { return Err(bad()); }
        for name in APPEND {
            if optional(name) && !conn.table_exists(Some("main"),name).map_err(sqlite_error)? {
                continue;
            }
            let query = format!("SELECT 1 FROM {name} WHERE rowid<=0");
            if conn.prepare_cached(&query).map_err(sqlite_error)?.exists([]).map_err(sqlite_error)? {
                return Err(bad());
            }
        }
        // Only re-attestations can precede the pending-work transfer.
        if conn.prepare_cached("SELECT 1 FROM evaluation_sizes s WHERE s.proposals!=0 OR
                 s.verdicts!=(SELECT count(*) FROM recipient_verdicts v WHERE v.evaluation=s.evaluation)")
                 .map_err(sqlite_error)?.exists([]).map_err(sqlite_error)? {
            return Err(bad());
        }
        Ok(())
    }))
}

// Checkpoint the producer-compatible audit stream using the library codec.
// The private cut binds these bytes to the input, SQL and shard range. The
// final independent stream starts empty and compares every checkpoint again.
#[pyclass]
pub struct MigrationDecisions(Sha256);

#[pymethods]
impl MigrationDecisions {
    #[new]
    #[pyo3(signature = (state=None))]
    fn new(state: Option<&[u8]>) -> PyResult<Self> {
        let invalid = || PyValueError::new_err("invalid decision checkpoint");
        let hash = match state {
            Some(raw) => {
                let bytes = SerializedState::<Sha256>::try_from(raw).map_err(|_| invalid())?;
                Sha256::deserialize(&bytes).map_err(|_| invalid())?
            }
            None => Sha256::new(),
        };
        Ok(Self(hash))
    }
    fn update(&mut self, bytes: &[u8]) {
        self.0.update(bytes);
    }
    fn hexdigest(&self) -> String {
        crate::catalog::hex_digest(&self.0.clone().finalize())
    }
    fn checkpoint(&self) -> Vec<u8> {
        self.0.serialize().to_vec()
    }
}
