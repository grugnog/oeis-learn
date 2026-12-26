//! Idempotence is per producing cursor. A successful solver handoff may
//! share an evaluation with peers but may never overwrite an earlier fit.
use super::codec;
use crate::identity;

#[derive(Debug, PartialEq)]
pub enum Action {
    Solver,
    RecoveredSeat,
    Deferred,
    Retry,
    Complete,
}

pub fn action(
    outcome: &str,
    constrained: bool,
    full: bool,
    proper_subset_available: bool,
) -> Action {
    match outcome {
        "needs_solver" if !constrained => Action::Solver,
        "needs_solver" if full => Action::Deferred,
        "needs_solver" => Action::RecoveredSeat,
        "inconsistent" | "invalid_operation" | "resource_exhausted" if proper_subset_available => {
            Action::Retry
        }
        _ => Action::Complete,
    }
}

pub fn delivery(id: &str, canonical: &[u8]) -> Result<(String, Vec<u8>), String> {
    let fields: serde_json::Value =
        serde_json::from_slice(canonical).map_err(|_| "invalid proposal")?;
    let run = fields["run"].as_str().ok_or("missing proposal run")?;
    let cursor = fields["cursor"].as_u64().ok_or("invalid cursor")?;
    let expected = identity::encode(
        "proposal/v1",
        &[run.as_bytes(), cursor.to_string().as_bytes()],
    )?;
    if identity::digest(&expected, None)? != id {
        return Err("conflicting proposal delivery".into());
    }
    let data = codec::compress(canonical)?;
    Ok((identity::digest(&data, None)?, data))
}

#[cfg(feature = "pyo3")]
pub use bindings::register;
#[cfg(feature = "pyo3")]
mod bindings {
    use super::*;
    use crate::discovery::store::{sqlite_error, Store};
    use pyo3::{exceptions::PyValueError, prelude::*};
    use rusqlite::{params, OptionalExtension};

    #[pyfunction]
    fn admit_proposals(
        py: Python<'_>,
        store: &Store,
        inputs: Vec<(String, Vec<u8>)>,
        failed: bool,
    ) -> PyResult<Vec<bool>> {
        py.detach(|| {
            store.with_db(|db| {
                if db.is_autocommit() {
                    return Err(PyValueError::new_err(
                        "admission requires writer transaction",
                    ));
                }
                // The trial changes only the physical spelling. Keep the v1
                // delivery check (including compression) for both layouts.
                // Decode after validating the caller's exact lowercase ID.
                let binary = db
                    .column_exists(None, "proposals_seen", "ordinal")
                    .map_err(sqlite_error)?;
                let (lookup, insert) = if binary {
                    (
                        "SELECT lower(hex(digest)),failed FROM proposals_seen WHERE id=unhex(?)",
                        "INSERT INTO proposals_seen(id,digest,failed) VALUES(unhex(?),unhex(?),?)",
                    )
                } else {
                    (
                        "SELECT digest,failed FROM proposals_seen WHERE id=?",
                        "INSERT INTO proposals_seen VALUES(?,?,?)",
                    )
                };
                let mut seen = db.prepare_cached(lookup).map_err(sqlite_error)?;
                let mut add = db.prepare_cached(insert).map_err(sqlite_error)?;
                inputs
                    .into_iter()
                    .map(|(id, canonical)| {
                        let (digest, raw) =
                            delivery(&id, &canonical).map_err(PyValueError::new_err)?;
                        let prior: Option<(String, Option<Vec<u8>>)> = seen
                            .query_row([&id], |r| Ok((r.get(0)?, r.get(1)?)))
                            .optional()
                            .map_err(sqlite_error)?;
                        let saved = failed.then_some(raw);
                        if let Some(row) = prior {
                            if row != (digest, saved) {
                                return Err(PyValueError::new_err("conflicting proposal delivery"));
                            }
                            Ok(false)
                        } else {
                            add.execute(params![id, digest, saved])
                                .map_err(sqlite_error)?;
                            Ok(true)
                        }
                    })
                    .collect()
            })
        })
    }
    #[pyfunction]
    fn record_template(
        py: Python<'_>,
        store: &Store,
        period: &str,
        digest: &str,
        generation: i64,
    ) -> PyResult<bool> {
        py.detach(|| {
            store.with_db(|db| {
                // Keep committed repeats read-only. The sole writer holds this
                // connection for the check and the single atomic staging write.
                let seen = db
                    .prepare_cached(
                        "SELECT 1 FROM proposal_templates
                         WHERE period=? AND digest=? AND generation<=?",
                    )
                    .map_err(sqlite_error)?
                    .exists(params![period, digest, generation])
                    .map_err(sqlite_error)?;
                if seen {
                    return Ok(false);
                }
                let added = db
                    .prepare_cached("INSERT OR IGNORE INTO templates(period,digest) VALUES(?,?)")
                    .map_err(sqlite_error)?
                    .execute(params![period, digest])
                    .map_err(sqlite_error)?;
                Ok(added != 0)
            })
        })
    }

    #[pyfunction]
    fn promote_templates(py: Python<'_>, store: &Store, generation: i64) -> PyResult<()> {
        py.detach(|| {
            store.with_db(|db| {
                if db.is_autocommit() {
                    return Err(PyValueError::new_err(
                        "template promotion requires writer transaction",
                    ));
                }
                db.execute(
                    "INSERT OR IGNORE INTO proposal_templates(period,digest,generation)
                     SELECT period,digest,? FROM templates",
                    [generation],
                )
                .map_err(sqlite_error)?;
                db.execute("DELETE FROM templates", [])
                    .map_err(sqlite_error)?;
                Ok(())
            })
        })
    }

    #[pyfunction]
    fn fit_action(
        outcome: &str,
        constrained: bool,
        full: bool,
        proper_subset_available: bool,
    ) -> &'static str {
        match action(outcome, constrained, full, proper_subset_available) {
            Action::Solver => "solver",
            Action::RecoveredSeat => "recovered",
            Action::Deferred => "deferred",
            Action::Retry => "retry",
            Action::Complete => "complete",
        }
    }
    pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(record_template, m)?)?;
        m.add_function(wrap_pyfunction!(promote_templates, m)?)?;
        m.add_function(wrap_pyfunction!(fit_action, m)?)?;
        m.add_function(wrap_pyfunction!(admit_proposals, m)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fast_only_reservations_and_retry() {
        assert_eq!(
            action("needs_solver", true, false, false),
            Action::RecoveredSeat
        );
        assert_eq!(action("needs_solver", true, true, true), Action::Deferred);
        assert_eq!(action("needs_solver", false, true, true), Action::Solver);
        assert_eq!(action("inconsistent", false, false, true), Action::Retry);
        assert_eq!(
            action("inconsistent", false, false, false),
            Action::Complete
        );
    }
}
