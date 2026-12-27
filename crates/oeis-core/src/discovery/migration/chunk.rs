//! Bind the append-only SQL side of each private migration commit. Include
//! recipients and offers only in the range that references them. Mutable
//! membership is independently rebuilt at restart and at final reconciliation.

use crate::discovery::store::{sqlite_error, Store};
use crate::training_seal::query_digest;
use pyo3::{exceptions::PyValueError, prelude::*};
use sha2::{Digest, Sha256};

const AUDITS: &str = "
    SELECT a.*, l.verdict, l.proposal, p.evaluation, p.data, s.history, o.*,
           v.entry,v.proposal,v.digest,v.result,r.prompt,r.source,
           e.revision,e.policy,e.rules,e.binding,e.target
    FROM historical_audits a
    LEFT JOIN attested_links l ON l.audit=a.id
    LEFT JOIN fitted_proposals p ON p.id=l.proposal
    LEFT JOIN selection_history s ON s.proposal=p.id
    LEFT JOIN origin_summary o ON o.proposal=p.id
    LEFT JOIN recipient_verdicts v ON v.id=l.verdict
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
            digest.update(b"migration/sql-range/v1");
            digest.update(query_digest(conn, AUDITS, [previous, through]).map_err(sqlite_error)?);
            digest.update(
                query_digest(conn, EVENTS, [start_generation, end_generation])
                    .map_err(sqlite_error)?,
            );
            Ok(digest.finalize().to_vec())
        })
    })
}
