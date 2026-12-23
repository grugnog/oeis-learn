//! Fingerprint the actual rows underlying a compact training pool. Logical rows
//! survive a SQLite backup, checkpoint or different page layout. Only the
//! writer can extend an already verified prefix, and recovery always starts at
//! the first row. Keep a single block boundary per append-only table.

use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyFloat, PyString, PyTuple},
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

const TABLES: &[&str] = &[
    "guests",
    "rules",
    "clean_objects",
    "clean_programs",
    "clean_results",
    "clean_events",
    "discovery_members",
    "solution_tags",
    "evidence_seals",
    "qualification_manifests",
];
const BLOCK: usize = 16_384;

#[derive(Serialize, Deserialize)]
struct Seal {
    through: i64,
    prefix: [u8; 32],
    digest: [u8; 32],
}

pub(crate) fn hash_row(hash: &mut Sha256, row: &Bound<'_, PyTuple>) -> PyResult<()> {
    hash.update((row.len() as u64).to_le_bytes());
    for value in row.iter() {
        if value.is_none() {
            hash.update(b"n");
        } else if let Ok(s) = value.cast::<PyString>() {
            let text = s.to_str()?.as_bytes();
            hash.update(b"s");
            hash.update((text.len() as u64).to_le_bytes());
            hash.update(text);
        } else if let Ok(blob) = value.cast::<PyBytes>() {
            let bytes = blob.as_bytes();
            hash.update(b"b");
            hash.update((bytes.len() as u64).to_le_bytes());
            hash.update(bytes);
        } else if let Ok(n) = value.cast::<PyFloat>() {
            hash.update(b"f");
            hash.update(n.value().to_bits().to_le_bytes());
        } else {
            hash.update(b"i");
            hash.update(value.extract::<i64>()?.to_le_bytes());
        }
    }
    Ok(())
}

// Use the caller's SQLite connection, including its exact pinned read transaction.
// Opening the same WAL through a second copy of SQLite can break POSIX locks.
fn scan(db: &Bound<'_, PyAny>, table: &str, prior: Option<&Seal>) -> PyResult<Seal> {
    let mut through = prior.map_or(i64::MIN, |s| s.through);
    let mut prefix = prior.map_or_else(|| Sha256::digest(table.as_bytes()).into(), |s| s.prefix);
    let filter = if through == i64::MIN {
        ""
    } else {
        " WHERE rowid>?"
    };
    let query = format!("SELECT rowid,* FROM {table} NOT INDEXED{filter} ORDER BY rowid");
    let rows = if filter.is_empty() {
        db.call_method1("execute", (query,))?
    } else {
        db.call_method1("execute", (query, (through,)))?
    };
    let mut hash = Sha256::new();
    hash.update(prefix);
    let mut count = 0;
    for row in rows.try_iter()? {
        let row = row?.cast_into::<PyTuple>()?;
        hash_row(&mut hash, &row)?;
        count += 1;
        if count == BLOCK {
            prefix = hash.finalize_reset().into();
            through = row.get_item(0)?.extract()?;
            hash.update(prefix);
            count = 0;
            db.py().check_signals()?;
        }
    }
    Ok(Seal {
        through,
        prefix,
        digest: hash.finalize().into(),
    })
}

#[pyfunction]
pub(crate) fn training_seal(db: &Bound<'_, PyAny>, prior: &str) -> PyResult<String> {
    let previous: BTreeMap<String, Seal> =
        serde_json::from_str(prior).map_err(|e| PyValueError::new_err(e.to_string()))?;
    let mut result = BTreeMap::new();
    for &table in TABLES {
        result.insert(table, scan(db, table, previous.get(table))?);
    }
    serde_json::to_string(&result).map_err(|e| PyValueError::new_err(e.to_string()))
}
