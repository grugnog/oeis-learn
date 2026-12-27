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
    checked_receipt(id, canonical, &fields)
}

fn checked_receipt(
    id: &str,
    canonical: &[u8],
    fields: &serde_json::Value,
) -> Result<Receipt, String> {
    let run = fields["run"]
        .as_str()
        .filter(|run| !run.is_empty())
        .ok_or("missing proposal run")?;
    let cursor = fields["cursor"].as_u64().ok_or("invalid cursor")?;
    if fields
        .get("id")
        .is_some_and(|value| value.as_str() != Some(id))
    {
        return Err("conflicting proposal delivery".into());
    }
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
pub(super) use bindings::verify_receipts;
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

    fn settled(reason: &str) -> bool {
        matches!(
            reason,
            "inconsistent"
                | "invalid_source"
                | "invalid_operation"
                | "resource_exhausted"
                | "indeterminate"
                | "unsupported"
                | "timeout"
        )
    }

    // The delivery digest still covers zlib level-one bytes. This separate
    // ordered commitment detects a missing last receipt or damaged metadata
    // even when no example (or original failure payload) remains.
    fn extend_root(
        root: &[u8],
        key: &[u8],
        digest: &[u8],
        generation: i64,
        codec: i64,
        size: i64,
        outcome: &str,
    ) -> [u8; 32] {
        Sha256::new()
            .chain_update(b"proposal-chain/v2\0")
            .chain_update(root)
            .chain_update(key)
            .chain_update(digest)
            .chain_update(generation.to_be_bytes())
            .chain_update(codec.to_be_bytes())
            .chain_update(size.to_be_bytes())
            .chain_update(outcome.as_bytes())
            .finalize()
            .into()
    }

    fn receipt_root(db: &rusqlite::Connection) -> rusqlite::Result<[u8; 32]> {
        db.prepare_cached("SELECT receipt_root FROM storage_trial WHERE singleton=1")?
            .query_row([], |row| row.get(0))
    }

    pub(crate) fn verify_receipts(db: &rusqlite::Connection) -> rusqlite::Result<()> {
        use rusqlite::Error::InvalidQuery;

        let mut statement = db.prepare(
            "SELECT ordinal,id,digest,codec,encoded_bytes,outcome,run,cursor,failed,generation
             FROM proposals_seen ORDER BY ordinal",
        )?;
        let mut rows = statement.query([])?;
        let mut ordinal = 0;
        let mut previous = 0;
        let mut root = [0; 32];
        while let Some(row) = rows.next()? {
            ordinal += 1;
            let key = row.get_ref(1)?.as_blob()?;
            let digest = row.get_ref(2)?.as_blob()?;
            let size = row.get::<_, i64>(4)?;
            let generation = row.get::<_, i64>(9)?;
            if row.get::<_, i64>(0)? != ordinal
                || key.len() != 32
                || digest.len() != 32
                || size <= 0
                || generation < previous
            {
                return Err(InvalidQuery);
            }
            previous = generation;
            let blob = row.get_ref(8)?;
            let codec = row.get::<_, i64>(3)?;
            let outcome = match codec {
                0 | 1 => {
                    if (5..=7).any(|i| !matches!(row.get_ref(i), Ok(ValueRef::Null))) {
                        return Err(InvalidQuery);
                    }
                    if codec == 0 {
                        if blob != ValueRef::Null {
                            return Err(InvalidQuery);
                        }
                    } else {
                        let data = blob.as_blob()?;
                        if data.len() as i64 != size || Sha256::digest(data)[..] != *digest {
                            return Err(InvalidQuery);
                        }
                    }
                    ""
                }
                2 => {
                    let outcome = row.get_ref(5)?.as_str()?;
                    let run = row.get_ref(6)?.as_str()?;
                    let cursor = row.get::<_, u64>(7)?;
                    let expected = identity::encode(
                        "proposal/v1",
                        &[run.as_bytes(), cursor.to_string().as_bytes()],
                    )
                    .map_err(|_| InvalidQuery)?;
                    if blob != ValueRef::Null
                        || run.is_empty()
                        || !settled(outcome)
                        || Sha256::digest(expected)[..] != *key
                    {
                        return Err(InvalidQuery);
                    }
                    outcome
                }
                _ => return Err(InvalidQuery),
            };
            root = extend_root(&root, key, digest, generation, codec, size, outcome);
        }
        if root != receipt_root(db)? {
            return Err(InvalidQuery);
        }
        Ok(())
    }

    fn admit_versioned(
        db: &rusqlite::Connection,
        inputs: Vec<(String, Vec<u8>)>,
        failed: bool,
        generation: i64,
    ) -> PyResult<Vec<bool>> {
        let mut seen = db
            .prepare_cached(
                "SELECT digest=?1 AND failed IS ?2 AND codec=?3 AND encoded_bytes=?4
               AND outcome IS ?5 AND run IS ?6 AND cursor IS ?7 FROM proposals_seen WHERE id=?8",
            )
            .map_err(sqlite_error)?;
        let mut insert = db.prepare_cached(
            "INSERT INTO proposals_seen(digest,failed,codec,encoded_bytes,outcome,run,cursor,id,generation)
             VALUES(?,?,?,?,?,?,?,?,?)").map_err(sqlite_error)?;
        let old = receipt_root(db).map_err(sqlite_error)?;
        let mut root = old;
        let mut accepted = Vec::with_capacity(inputs.len());
        for (id, raw) in inputs {
            let fields: serde_json::Value = serde_json::from_slice(&raw)
                .map_err(|_| PyValueError::new_err("invalid proposal"))?;
            let delivery = checked_receipt(&id, &raw, &fields).map_err(PyValueError::new_err)?;
            let mut payload = None;
            let mut codec = 0;
            let (mut outcome, mut run, mut cursor) = (None, None, None);
            if failed {
                // A completed solver delivery has no runnable binding. Preserve
                // bytes for legacy, unknown or otherwise unclassified inputs.
                if fields.get("assignment").is_some_and(|a| a.is_null())
                    && fields.get("executable").is_none()
                    && fields.get("rewrite").is_none()
                    && matches!(fields["solver"].as_str(), Some("fast" | "solver"))
                    && fields["terminal_reason"].as_str().is_some_and(settled)
                {
                    codec = 2;
                    outcome = fields["terminal_reason"].as_str();
                    run = fields["run"].as_str();
                    cursor = fields["cursor"].as_u64();
                } else {
                    codec = 1;
                    payload = Some(delivery.data.as_slice());
                }
            } else if fields.get("terminal_reason").is_some() {
                return Err(PyValueError::new_err("conflicting proposal delivery"));
            }
            // Generation belongs to the first insertion only. A later retry
            // need not originate from the same restored generation.
            let size = delivery.data.len() as i64;
            let parameters = params![
                &delivery.digest[..],
                payload,
                codec,
                size,
                outcome,
                run,
                cursor,
                &delivery.key[..],
                generation
            ];
            match seen
                .query_row(&parameters[..8], |r| r.get::<_, bool>(0))
                .optional()
                .map_err(sqlite_error)?
            {
                Some(true) => accepted.push(false),
                Some(false) => return Err(PyValueError::new_err("conflicting proposal delivery")),
                None => {
                    insert.execute(parameters).map_err(sqlite_error)?;
                    root = extend_root(
                        &root,
                        &delivery.key,
                        &delivery.digest,
                        generation,
                        codec,
                        size,
                        outcome.unwrap_or_default(),
                    );
                    accepted.push(true);
                }
            }
        }
        if root != old {
            db.execute(
                "UPDATE storage_trial SET receipt_root=? WHERE singleton=1",
                [&root[..]],
            )
            .map_err(sqlite_error)?;
        }
        Ok(accepted)
    }

    #[pyfunction(signature=(store, inputs, failed, generation=0))]
    fn admit_proposals(
        py: Python<'_>,
        store: &Store,
        inputs: Vec<(String, Vec<u8>)>,
        failed: bool,
        generation: i64,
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
                let (version, _) =
                    super::super::recovery::storage_version(db).map_err(|error| match error {
                        rusqlite::Error::InvalidQuery | rusqlite::Error::QueryReturnedNoRows => {
                            PyValueError::new_err("invalid storage layout")
                        }
                        other => sqlite_error(other),
                    })?;
                if version == 2 {
                    return admit_versioned(db, inputs, failed, generation);
                }
                let binary = version == 1;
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
