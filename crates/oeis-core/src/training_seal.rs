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

// Current projections can shrink on withdrawal. Seal them by logical key
// from the pinned transaction, never by an append-only prefix or rowid.
const SUPPORT: &str = "SELECT entry,structure,assignment,verdict FROM current_support
    ORDER BY entry,structure,assignment,verdict";
const ACTIVE: &str =
    "SELECT entry,structure,verdict FROM current_examples ORDER BY entry,structure";
// Independent full projection from immutable checks and withdrawal events.
// Read the actual binding and outcome, bypassing the indexed preference fields.
const REBUILD: &str = "WITH eligible AS (
    SELECT v.entry, json_extract(e.binding,'$.structure') AS structure,
        json_extract(e.binding,'$.assignment') AS assignment, v.id AS verdict,
        e.rules AS rules, json_extract(e.policy,'$[1]') AS policy, e.binding AS binding
    FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
    WHERE json_extract(v.result,'$.eligible') AND NOT EXISTS
        (SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
    ), ranked AS (
        SELECT entry,structure,verdict,row_number() OVER (
            PARTITION BY entry,structure ORDER BY assignment,rules,policy,binding) AS preference
        FROM eligible
    ) SELECT entry,structure,verdict FROM ranked WHERE preference=1 ORDER BY entry,structure";

fn current_seal(db: &Bound<'_, PyAny>, scope: &str) -> PyResult<String> {
    let queries: &[&str] = match scope {
        "evidence" => &[
            "SELECT * FROM fitted_evaluations ORDER BY id",
            "SELECT * FROM fitted_proposals ORDER BY id",
            "SELECT * FROM recipient_sources ORDER BY entry",
            "SELECT * FROM recipient_verdicts ORDER BY id",
            "SELECT * FROM verdict_conflicts ORDER BY verdict,digest",
            "SELECT * FROM membership_events ORDER BY verdict,kind,proposal",
        ],
        "membership" => &[SUPPORT, ACTIVE],
        "rebuild" => &[SUPPORT, REBUILD],
        "learning" => &[
            "SELECT * FROM learning_state",
            "SELECT * FROM learning_use ORDER BY verdict",
        ],
        _ => return Err(PyValueError::new_err("unknown training seal scope")),
    };
    let domain = if scope == "rebuild" {
        "membership"
    } else {
        scope
    };
    let mut hash = Sha256::new();
    hash.update(format!("current-{domain}/v1\0"));
    // Supplementary evidence cannot affect learning or membership. Omit
    // absent tables to preserve roots for images predating observations.
    let has = |table: &str| -> PyResult<bool> {
        Ok(scope == "evidence"
            && !db
                .call_method1(
                    "execute",
                    (
                        "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",
                        (table,),
                    ),
                )?
                .call_method0("fetchone")?
                .is_none())
    };
    let observations = has("extension_observations")?;
    let supplements = has("verdict_supplements")?;
    for query in std::iter::once("SELECT * FROM discovery_epoch")
        .chain(queries.iter().copied())
        .chain(observations.then_some("SELECT * FROM extension_observations ORDER BY verdict"))
        .chain(supplements.then_some("SELECT * FROM verdict_supplements ORDER BY verdict,digest"))
    {
        let rows = db.call_method1("execute", (query,))?;
        let mut segment = Sha256::new();
        for (i, row) in rows.try_iter()?.enumerate() {
            hash_row(&mut segment, &row?.cast_into::<PyTuple>()?)?;
            if i % BLOCK == 0 {
                db.py().check_signals()?;
            }
        }
        hash.update(segment.finalize());
    }
    Ok(crate::catalog::hex_digest(&hash.finalize()))
}

#[pyfunction(signature = (db, prior, *, scope=None))]
pub(crate) fn training_seal(
    db: &Bound<'_, PyAny>,
    prior: &str,
    scope: Option<&str>,
) -> PyResult<String> {
    if let Some(scope) = scope {
        if prior != "{}" {
            return Err(PyValueError::new_err(
                "current training seal cannot use a prefix",
            ));
        }
        return current_seal(db, scope);
    }
    let previous: BTreeMap<String, Seal> =
        serde_json::from_str(prior).map_err(|e| PyValueError::new_err(e.to_string()))?;
    let mut result = BTreeMap::new();
    for &table in TABLES {
        result.insert(table, scan(db, table, previous.get(table))?);
    }
    serde_json::to_string(&result).map_err(|e| PyValueError::new_err(e.to_string()))
}
