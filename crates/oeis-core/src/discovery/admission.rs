//! Idempotence is per producing cursor. A successful solver handoff may
//! share an evaluation with peers but may never overwrite an earlier fit.
use super::codec;
use crate::catalog::hex_digest;
use crate::identity;
use sha2::{Digest, Sha256};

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
    let receipt = receipt(id, canonical)?;
    Ok((hex_digest(&receipt.digest), receipt.data))
}

struct Receipt {
    #[cfg(feature = "pyo3")]
    key: [u8; 32],
    digest: [u8; 32],
    data: Vec<u8>,
}

fn receipt(id: &str, canonical: &[u8]) -> Result<Receipt, String> {
    let fields: serde_json::Value =
        serde_json::from_slice(canonical).map_err(|_| "invalid proposal")?;
    let run = fields["run"].as_str().ok_or("missing proposal run")?;
    let cursor = fields["cursor"].as_u64().ok_or("invalid cursor")?;
    let expected = identity::encode(
        "proposal/v1",
        &[run.as_bytes(), cursor.to_string().as_bytes()],
    )?;
    let key: [u8; 32] = Sha256::digest(&expected).into();
    if hex_digest(&key) != id {
        return Err("conflicting proposal delivery".into());
    }
    let data = codec::compress(canonical)?;
    Ok(Receipt {
        #[cfg(feature = "pyo3")]
        key,
        digest: Sha256::digest(&data).into(),
        data,
    })
}

#[cfg(feature = "pyo3")]
pub use bindings::register;
#[cfg(feature = "pyo3")]
mod bindings {
    use super::*;
    use crate::discovery::store::{sqlite_error, Store};
    use crate::discovery::variety::Variety;
    use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
    use rusqlite::{
        params,
        types::{ToSqlOutput::Borrowed, ValueRef},
        OptionalExtension,
    };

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
                if inputs.is_empty() {
                    return Ok(Vec::new());
                }
                // Keep the v1 delivery check for both layouts. Bind bytes
                // directly to avoid re-decoding digests in every SQL call.
                let (binary, _) = crate::discovery::recovery::layout(db).map_err(sqlite_error)?;
                let mut seen = db
                    .prepare_cached("SELECT digest,failed FROM proposals_seen WHERE id=?")
                    .map_err(sqlite_error)?;
                let mut add = db
                    .prepare_cached("INSERT INTO proposals_seen(id,digest,failed) VALUES(?,?,?)")
                    .map_err(sqlite_error)?;
                inputs
                    .into_iter()
                    .map(|(id, canonical)| {
                        let delivery = receipt(&id, &canonical).map_err(PyValueError::new_err)?;
                        let text;
                        let (key, digest) = if binary {
                            (
                                ValueRef::Blob(&delivery.key),
                                ValueRef::Blob(&delivery.digest),
                            )
                        } else {
                            text = hex_digest(&delivery.digest);
                            (
                                ValueRef::Text(id.as_bytes()),
                                ValueRef::Text(text.as_bytes()),
                            )
                        };
                        let saved = if failed {
                            ValueRef::Blob(&delivery.data)
                        } else {
                            ValueRef::Null
                        };
                        let prior = seen
                            .query_row([Borrowed(key)], |r| {
                                Ok(r.get_ref(0)? == digest && r.get_ref(1)? == saved)
                            })
                            .optional()
                            .map_err(sqlite_error)?;
                        if let Some(matches) = prior {
                            if !matches {
                                return Err(PyValueError::new_err("conflicting proposal delivery"));
                            }
                            Ok(false)
                        } else {
                            add.execute(params![Borrowed(key), Borrowed(digest), Borrowed(saved)])
                                .map_err(sqlite_error)?;
                            Ok(true)
                        }
                    })
                    .collect()
            })
        })
    }
    // The reporting observer never opens the exact admission tables.
    #[pyclass]
    pub struct TemplateVariety(Variety);

    #[pymethods]
    impl TemplateVariety {
        #[new]
        #[pyo3(signature = (period, state=None))]
        fn new(period: &str, state: Option<&[u8]>) -> PyResult<Self> {
            let value = match state {
                Some(bytes) => Variety::decode(period, bytes),
                None => Variety::new(period),
            };
            value.map(Self).map_err(PyValueError::new_err)
        }

        fn observe(&mut self, key: &str) {
            self.0.observe(key);
        }

        fn estimate(&self) -> u128 {
            self.0.estimate()
        }

        fn merge(&mut self, state: &[u8]) -> PyResult<()> {
            self.0.merge(state).map_err(PyValueError::new_err)
        }

        fn snapshot<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
            PyBytes::new(py, &self.0.encode())
        }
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
                let query = if db
                    .table_exists(Some("main"), "template_keys")
                    .map_err(sqlite_error)?
                {
                    "SELECT 1 FROM template_keys
                     WHERE period=(SELECT id FROM template_periods WHERE name=?1)
                       AND key=CASE WHEN length(CAST(?2 AS BLOB))=64 AND length(?2)=64
                                     AND ?2 NOT GLOB '*[^0-9a-f]*'
                                    THEN unhex(?2) ELSE ?2 END AND generation<=?3"
                } else {
                    "SELECT 1 FROM proposal_templates WHERE period=? AND digest=? AND generation<=?"
                };
                let seen = db
                    .prepare_cached(query)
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
        m.add_class::<TemplateVariety>()?;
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
