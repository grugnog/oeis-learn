//! Lossless format-6 position storage. The tag is a storage choice only.
//! It cannot attest a prompt, catalog or qualification result.
use pyo3::{exceptions::PyValueError, prelude::*};

fn strings(raw: &[u8]) -> PyResult<Vec<String>> {
    serde_json::from_slice(raw).map_err(|_| PyValueError::new_err("invalid checked positions"))
}

fn consecutive(items: &[String]) -> Option<(i64, u16)> {
    let start: i64 = items.first()?.parse().ok()?;
    let n = u16::try_from(items.len()).ok()?;
    for (offset, text) in (0..n).zip(items) {
        if *text != start.checked_add(offset.into())?.to_string() {
            return None;
        }
    }
    Some((start, n))
}

#[pyfunction]
pub fn pack_positions(raw: &[u8]) -> PyResult<Vec<u8>> {
    let items = strings(raw)?;
    if let Some((start, count)) = consecutive(&items) {
        // Protect the old JSON spelling including whitespace and escape sequences.
        if raw.len() > 11 && serde_json::to_vec(&items).is_ok_and(|v| raw == v) {
            let mut out = vec![1];
            out.extend(start.to_le_bytes());
            out.extend(count.to_le_bytes());
            return Ok(out);
        }
    }
    let mut out = vec![0];
    out.extend(raw);
    Ok(out)
}

#[pyfunction]
pub fn position_run(raw: &[u8]) -> PyResult<Option<(i64, u16)>> {
    let invalid = || PyValueError::new_err("invalid checked positions");
    match raw {
        [0, ..] => Ok(None), // Only the lossless decoder interprets exceptions.
        [1, data @ ..] if data.len() == 10 => {
            let start = i64::from_le_bytes(data[..8].try_into().unwrap());
            let count = u16::from_le_bytes(data[8..].try_into().unwrap());
            if count == 0 || start.checked_add(i64::from(count) - 1).is_none() {
                return Err(invalid());
            }
            Ok(Some((start, count)))
        }
        _ => Err(invalid()),
    }
}

#[pyfunction]
pub fn unpack_positions(raw: &[u8]) -> PyResult<Vec<u8>> {
    let Some((start, count)) = position_run(raw)? else {
        strings(&raw[1..])?;
        return Ok(raw[1..].to_vec());
    };
    let values: Vec<_> = (0..count)
        .map(|i| (start + i64::from(i)).to_string())
        .collect();
    serde_json::to_vec(&values).map_err(|_| PyValueError::new_err("invalid checked positions"))
}

/// Split a small verified block without building mutable objects for unrelated rows.
/// Keep raw JSON spellings and limit both the retained bytes and the number of slices.
#[pyfunction]
pub fn evidence_rows(payload: &[u8], length: usize, count: usize) -> PyResult<Vec<Vec<u8>>> {
    let invalid = || PyValueError::new_err("invalid evidence block");
    if length > 128 << 10 || count > 128 {
        return Err(invalid());
    }
    let raw = super::codec::decompress(payload, length).map_err(PyValueError::new_err)?;
    let rows: Vec<&serde_json::value::RawValue> =
        serde_json::from_slice(&raw).map_err(|_| invalid())?;
    if raw.len() != length || rows.len() != count {
        return Err(invalid());
    }
    Ok(rows
        .iter()
        .map(|row| row.get().as_bytes().to_vec())
        .collect())
}

use super::store::{sqlite_error, Store};
use pyo3::types::PyBytes;
use rusqlite::{params, OptionalExtension};
use sha2::{Digest, Sha256};

#[pyfunction]
pub fn create_evidence_store(db: &Store) -> PyResult<()> {
    db.with_db(|conn| {
        conn.execute_batch(include_str!("storage.sql"))
            .map_err(sqlite_error)
    })
}

/// The enclosing transaction also owns the references and commit cursor.
/// Comparing bytes on every hit rejects collisions and stale projections.
#[pyfunction]
pub fn intern_evidence(
    py: Python<'_>,
    db: &Store,
    items: Vec<(String, Py<PyBytes>)>,
) -> PyResult<Vec<i64>> {
    let records: Vec<_> = items
        .iter()
        .map(|(name, raw)| (name.as_str(), raw.as_bytes(py)))
        .collect();
    py.detach(|| {
        db.with_db(|conn| {
            if conn.is_autocommit() {
                return Err(PyValueError::new_err("evidence outside transaction"));
            }
            let mut insert = conn
                .prepare_cached("INSERT INTO evidence_objects(kind,digest,payload) VALUES(?,?,?)")
                .map_err(sqlite_error)?;
            let mut check = conn
                .prepare_cached(
                    "SELECT id,payload=? FROM evidence_objects WHERE kind=+? AND digest=+?",
                )
                .map_err(sqlite_error)?;
            records
                .into_iter()
                .map(|(kind, bytes)| {
                    let key: [u8; 32] = Sha256::digest(bytes).into();
                    let old: Option<(i64, bool)> = check
                        .query_row(params![bytes, kind, key], |row| {
                            Ok((row.get(0)?, row.get(1)?))
                        })
                        .optional()
                        .map_err(sqlite_error)?;
                    match old {
                        Some((id, true)) => Ok(id),
                        Some((_, false)) => {
                            Err(PyValueError::new_err("evidence identity collision"))
                        }
                        None => {
                            insert
                                .execute(params![kind, key, bytes])
                                .map_err(sqlite_error)?;
                            Ok(conn.last_insert_rowid())
                        }
                    }
                })
                .collect()
        })
    })
}

/// Load only requested identities in caller order. Bound both an individual
/// blob and the expanded page, including repeated keys, before copying bytes.
#[pyfunction]
pub fn read_evidence(
    py: Python<'_>,
    db: &Store,
    keys: Vec<i64>,
    budget: usize,
) -> PyResult<Vec<(String, Vec<u8>)>> {
    py.detach(|| db.with_db(|conn| {
        let mut lookup = conn.prepare_cached(
            "SELECT kind,digest,length(payload),CASE WHEN length(payload)<=? THEN payload END FROM evidence_objects WHERE id=?"
        ).map_err(sqlite_error)?;
        let mut left = budget;
        let mut found = std::collections::HashMap::<i64,usize>::new();
        let mut results: Vec<(String,Vec<u8>)> = Vec::with_capacity(keys.len());
        for key in keys {
            if let Some(pos) = found.get(&key) {
                let item = &results[*pos];
                left = left.checked_sub(item.1.len()).ok_or_else(|| PyValueError::new_err("evidence page exceeds budget"))?;
                results.push(item.clone());
                continue;
            }
            let (kind,digest,n,bytes): (String, Vec<u8>, usize, Option<Vec<u8>>) =
                lookup.query_row(params![left,key], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
                .optional().map_err(sqlite_error)?.ok_or_else(|| PyValueError::new_err("missing evidence object"))?;
            let bytes = bytes.ok_or_else(|| PyValueError::new_err("evidence page exceeds budget"))?;
            if n != bytes.len() || Sha256::digest(&bytes)[..] != digest {
                return Err(PyValueError::new_err("changed evidence digest"));
            }
            left -= n;
            found.insert(key,results.len());
            results.push((kind,bytes));
        }
        Ok(results)
    }))
}
