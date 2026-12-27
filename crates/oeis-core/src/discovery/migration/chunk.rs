//! Bind the append-only SQL side of each private migration commit. Include
//! recipients and offers only in the range that references them. Mutable
//! membership is independently rebuilt at restart and at final reconciliation.

use crate::discovery::store::{sqlite_error, Store};
use crate::training_seal::query_digest;
use pyo3::{exceptions::PyValueError, prelude::*};
use sha2::{Digest, Sha256};

// An outer join against each public view materializes the *entire* prefix
// per chunk in SQLite. Follow scalar references here. Hash values, never
// private dictionary ids, and retain a row even when a parent is missing.
const AUDITS: &str = "
    SELECT a.ordinal,a.identity,a.generation,a.entry,a.representative,a.status,a.reason,
           a.prefix,a.matched,m.data,a.logical_bytes,a.proposal,a.evaluation,
           k.id,s.evaluation,k.generation,k.owner,t.data,t.solver,t.entry,t.tags,t.selection,
           v.id,v.entry,v.proposal,v.digest,v.result,r.prompt,r.source,
           e.revision,e.policy,e.rules,e.binding,e.target
    FROM evidence_occurrences a
    LEFT JOIN audit_profiles m ON m.id=a.profile
    LEFT JOIN proposal_keys k ON k.id=lower(hex(a.proposal))
    LEFT JOIN proposal_profiles t ON t.id=k.profile
    LEFT JOIN evaluation_sizes s ON s.ref=k.target
    LEFT JOIN recipient_verdicts v ON v.entry=a.entry AND v.evaluation=s.evaluation
    LEFT JOIN recipient_sources r ON r.entry=v.entry
    LEFT JOIN fitted_evaluations e ON e.id=v.evaluation
    WHERE a.ordinal>? AND a.ordinal<=? ORDER BY a.ordinal";
const EVENTS: &str = "
    SELECT * FROM membership_events WHERE generation>? AND generation<=?
    ORDER BY generation,verdict,kind,proposal";

#[pyfunction]
pub fn publication_chunk(
    py: Python<'_>,
    db: &Store,
    previous: i64,
    through: i64,
    start_generation: i64,
    end_generation: i64,
) -> PyResult<Vec<u8>> {
    if previous < 0
        || through <= previous
        || start_generation < 0
        || end_generation < start_generation
    {
        return Err(PyValueError::new_err("invalid publication boundaries"));
    }
    py.detach(|| {
        db.with_db(|conn| {
            let mut digest = Sha256::new();
            digest.update(b"migration/sql-range/v2");
            digest.update(query_digest(conn, AUDITS, [previous, through]).map_err(sqlite_error)?);
            digest.update(
                query_digest(conn, EVENTS, [start_generation, end_generation])
                    .map_err(sqlite_error)?,
            );
            Ok(digest.finalize().to_vec())
        })
    })
}
