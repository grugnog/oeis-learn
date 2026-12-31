//! Seal current logical rows on the owner's pinned native transaction.
//! The stopped format-6 input uses its original rowid order and block boundaries.

use crate::discovery::store::{sqlite_error, Store};
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyFloat, PyString, PyTuple},
};
use rusqlite::{types::ValueRef, Connection};
use serde::Serialize;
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

#[derive(Serialize)]
struct Seal {
    through: i64,
    prefix: [u8; 32],
    digest: [u8; 32],
}

// Hash SQLite storage classes. A column declared TEXT may contain a BLOB,
// so neither the declared schema nor the value's UTF-8 validity is enough.
pub(crate) fn hash_cell(hash: &mut Sha256, value: ValueRef<'_>) {
    match value {
        ValueRef::Null => hash.update(b"n"),
        ValueRef::Text(bytes) | ValueRef::Blob(bytes) => {
            hash.update(if matches!(value, ValueRef::Text(_)) {
                b"s"
            } else {
                b"b"
            });
            hash.update((bytes.len() as u64).to_le_bytes());
            hash.update(bytes);
        }
        ValueRef::Real(n) => {
            hash.update(b"f");
            hash.update(n.to_bits().to_le_bytes());
        }
        ValueRef::Integer(n) => {
            hash.update(b"i");
            hash.update(n.to_le_bytes());
        }
    }
}

fn hash_row(hash: &mut Sha256, row: &Bound<'_, PyTuple>) -> PyResult<()> {
    hash.update((row.len() as u64).to_le_bytes());
    for value in row.iter() {
        let cell = if value.is_none() {
            ValueRef::Null
        } else if let Ok(s) = value.cast::<PyString>() {
            ValueRef::Text(s.to_str()?.as_bytes())
        } else if let Ok(blob) = value.cast::<PyBytes>() {
            ValueRef::Blob(blob.as_bytes())
        } else if let Ok(n) = value.cast::<PyFloat>() {
            ValueRef::Real(n.value())
        } else {
            ValueRef::Integer(value.extract()?)
        };
        hash_cell(hash, cell);
    }
    Ok(())
}

fn hash_sql_row(
    hash: &mut Sha256,
    row: &rusqlite::Row<'_>,
    columns: usize,
) -> rusqlite::Result<()> {
    hash.update((columns as u64).to_le_bytes());
    for i in 0..columns {
        hash_cell(hash, row.get_ref(i)?);
    }
    Ok(())
}

fn sql_digest(db: &Connection, query: &str) -> rusqlite::Result<[u8; 32]> {
    query_digest(db, query, [])
}

pub(crate) fn query_digest(
    db: &Connection,
    query: &str,
    params: impl rusqlite::Params,
) -> rusqlite::Result<[u8; 32]> {
    let mut segment = Sha256::new();
    let mut stmt = db.prepare_cached(query)?;
    let columns = stmt.column_count();
    let mut rows = stmt.query(params)?;
    while let Some(row) = rows.next()? {
        hash_sql_row(&mut segment, row, columns)?;
    }
    Ok(segment.finalize().into())
}

// Format 6 always verifies the entire table, including its last partial block.
// Keep the producer's exact JSON fields even when the final block is full.
fn scan(db: &Bound<'_, PyAny>, table: &str) -> PyResult<Seal> {
    let mut through = i64::MIN;
    let mut prefix: [u8; 32] = Sha256::digest(table.as_bytes()).into();
    let query = format!("SELECT rowid,* FROM {table} NOT INDEXED ORDER BY rowid");
    let rows = db.call_method1("execute", (query,))?;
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

// The stopped path uses only the bundled reader. The Python-connection
// scan above remains an oracle for fixtures inside an uncommitted transaction.
fn stopped_table(db: &Connection, table: &str) -> PyResult<Seal> {
    let mut through = i64::MIN;
    let mut prefix: [u8; 32] = Sha256::digest(table.as_bytes()).into();
    let mut hash = Sha256::new();
    hash.update(prefix);
    let mut query = db
        .prepare(&format!(
            "SELECT rowid,* FROM {table} NOT INDEXED ORDER BY rowid"
        ))
        .map_err(sqlite_error)?;
    let columns = query.column_count();
    let mut rows = query.query([]).map_err(sqlite_error)?;
    let mut count = 0;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        hash_sql_row(&mut hash, row, columns).map_err(sqlite_error)?;
        count += 1;
        if count == BLOCK {
            prefix = hash.finalize_reset().into();
            through = row.get(0).map_err(sqlite_error)?;
            hash.update(prefix);
            count = 0;
            Python::attach(|py| py.check_signals())?;
        }
    }
    Ok(Seal {
        through,
        prefix,
        digest: hash.finalize().into(),
    })
}

fn stopped_order(db: &Connection, generation: i64) -> PyResult<String> {
    let mut query = db
        .prepare(
            "SELECT generation,id,representative FROM clean_events
        INDEXED BY clean_event_order WHERE generation<=? ORDER BY generation,rowid",
        )
        .map_err(sqlite_error)?;
    let mut rows = query.query([generation]).map_err(sqlite_error)?;
    let mut order = String::new();
    let mut count = 0;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        let number: i64 = row.get(0).map_err(sqlite_error)?;
        let identity = row
            .get_ref(1)
            .map_err(sqlite_error)?
            .as_str()
            .map_err(|_| PyValueError::new_err("invalid archived identity"))?;
        let representative: i64 = row.get(2).map_err(sqlite_error)?;
        order = crate::catalog::hex_digest(&Sha256::digest(format!(
            "{order}/{number}/{identity}/{representative}"
        )));
        count += 1;
        if count == BLOCK {
            count = 0;
            Python::attach(|py| py.check_signals())?;
        }
    }
    Ok(order)
}

// Qualification membership uses identity order within a generation,
// unlike the admission chain above. The producer's covering index provides
// that second order without exporting all event IDs to Python or sorting.
fn stopped_manifests(db: &Connection, head: i64) -> PyResult<()> {
    let mut receipts = db
        .prepare("SELECT generation,digest FROM qualification_manifests ORDER BY generation")
        .map_err(sqlite_error)?;
    let mut rows = receipts.query([]).map_err(sqlite_error)?;
    let mut events = db
        .prepare("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id")
        .map_err(sqlite_error)?;
    let mut previous = String::new();
    let mut count = 0;
    let missing = || PyValueError::new_err("missing qualification generation receipt");
    for generation in 1..=head {
        let row = rows.next().map_err(sqlite_error)?.ok_or_else(missing)?;
        if row.get::<_, i64>(0).map_err(sqlite_error)? != generation {
            return Err(missing());
        }
        let mut digest = Sha256::new();
        digest.update(format!("{previous}/{generation}\n"));
        let mut keys = events.query([generation]).map_err(sqlite_error)?;
        while let Some(event) = keys.next().map_err(sqlite_error)? {
            let identity = event
                .get_ref(0)
                .map_err(sqlite_error)?
                .as_str()
                .map_err(|_| missing())?;
            if identity.len() != 64 {
                return Err(missing());
            }
            digest.update(identity.as_bytes());
            digest.update(match event.get::<_, i64>(1).map_err(sqlite_error)? {
                0 => b"/0\n",
                1 => b"/1\n",
                _ => return Err(missing()),
            });
            count += 1;
            if count == BLOCK {
                count = 0;
                Python::attach(|py| py.check_signals())?;
            }
        }
        previous = crate::catalog::hex_digest(&digest.finalize());
        if row
            .get_ref(1)
            .map_err(sqlite_error)?
            .as_str()
            .map_err(|_| missing())?
            != previous
        {
            return Err(PyValueError::new_err(format!(
                "qualification membership digest mismatch at generation {generation}"
            )));
        }
    }
    if rows.next().map_err(sqlite_error)?.is_some()
        || db
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM clean_events WHERE generation<1)
                 OR EXISTS(SELECT 1 FROM clean_events WHERE generation IS NULL)
                 OR EXISTS(SELECT 1 FROM clean_events WHERE generation>?)",
                [head],
                |r| r.get::<_, bool>(0),
            )
            .map_err(sqlite_error)?
    {
        return Err(missing());
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (path, generation, *, manifests=false))]
pub(crate) fn legacy_seals(
    py: Python<'_>,
    path: std::path::PathBuf,
    generation: Option<i64>,
    manifests: bool,
) -> PyResult<(String, Option<String>)> {
    py.detach(|| {
        let db = Store::immutable(&path)?;
        if manifests {
            stopped_manifests(
                &db,
                generation.ok_or_else(|| PyValueError::new_err("missing head"))?,
            )?;
        }
        let order = generation.map(|n| stopped_order(&db, n)).transpose()?;
        let mut seals = BTreeMap::new();
        for &table in TABLES {
            seals.insert(table, stopped_table(&db, table)?);
        }
        let rows =
            serde_json::to_string(&seals).map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok((rows, order))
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
fn rebuild(bindings: &str, verdicts: &str) -> String {
    format!(
        "WITH eligible AS (
    SELECT v.entry, json_extract(e.binding,'$.structure') AS structure,
        json_extract(e.binding,'$.assignment') AS assignment, v.id AS verdict,
        e.rules AS rules, json_extract(e.policy,'$[1]') AS policy, e.binding AS binding
    FROM {verdicts} v JOIN {bindings} e ON e.id=v.evaluation
    WHERE json_extract(v.result,'$.eligible') AND NOT EXISTS
        (SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
    ), ranked AS (
        SELECT entry,structure,verdict,row_number() OVER (
            PARTITION BY entry,structure ORDER BY assignment,rules,policy,binding) AS preference
        FROM eligible
    ) SELECT entry,structure,verdict FROM ranked WHERE preference=1 ORDER BY entry,structure"
    )
}

// Rebuild representatives independently. The support sequence and epoch are
// common by definition, so read each once on this same pinned transaction.
pub(crate) fn verified_membership(db: &Connection) -> PyResult<String> {
    let (bindings, _, verdicts) = crate::discovery::active::tables(db).map_err(sqlite_error)?;
    let mut hash = Sha256::new();
    hash.update(b"current-membership/v1\0");
    for query in ["SELECT * FROM discovery_epoch", SUPPORT, ACTIVE] {
        let digest = sql_digest(db, query).map_err(sqlite_error)?;
        if query == ACTIVE
            && digest != sql_digest(db, &rebuild(bindings, verdicts)).map_err(sqlite_error)?
        {
            return Err(PyValueError::new_err(
                "current membership differs from rebuilt evidence",
            ));
        }
        hash.update(digest);
    }
    Ok(crate::catalog::hex_digest(&hash.finalize()))
}

const SUPPLEMENTS: [(&str, &str); 3] = [
    (
        "historical_firsts",
        "SELECT entry FROM historical_firsts ORDER BY entry",
    ),
    (
        "extension_observations",
        "SELECT * FROM extension_observations ORDER BY verdict",
    ),
    (
        "verdict_supplements",
        "SELECT * FROM verdict_supplements ORDER BY verdict,digest",
    ),
];

// This is an in-process comparison key, never a public root. Hash the actual
// inputs to the logical projections, including shared payloads and their types.
// Full table scans avoid the random lookups and expansion in ID order. The
// independent membership rebuild uses only these bindings, verdicts and events.
// Keep this list together with the logical queries below.
fn publication_inputs(db: &Connection) -> rusqlite::Result<String> {
    let mut hash = Sha256::new();
    hash.update(b"publication-inputs/v1\0");
    hash.update(sql_digest(
        db,
        "SELECT * FROM main.sqlite_schema ORDER BY rowid",
    )?);
    let tables = [
        "discovery_epoch",
        "active_publication",
        "evidence_objects",
        "fitted_evaluations",
        "fitted_proposals",
        "recipient_sources",
        "recipient_verdicts",
        "verdict_conflicts",
        "membership_events",
    ];
    // fitted_proposals is a view on installed archives. Always read it:
    // the table metadata API does not recognise views. Its projection
    // includes the profile, target and the audit owner's original identity.
    let mut include = |table: &str| -> rusqlite::Result<()> {
        hash.update(table.as_bytes());
        hash.update(sql_digest(
            db,
            &format!("SELECT * FROM main.{table} NOT INDEXED"),
        )?);
        Ok(())
    };
    for table in tables {
        include(table)?;
    }
    for (table, _) in SUPPLEMENTS {
        if db.table_exists(Some("main"), table)? {
            include(table)?;
        }
    }
    Ok(crate::catalog::hex_digest(&hash.finalize()))
}

fn current_seal(db: &Connection, scope: &str) -> PyResult<String> {
    let (bindings, offers, verdicts) =
        crate::discovery::active::tables(db).map_err(sqlite_error)?;
    if scope == "publication_inputs" {
        return publication_inputs(db).map_err(sqlite_error);
    }
    let queries: &[&str] = match scope {
        "evidence" if offers != "fitted_proposals" => &[
            &format!("SELECT id,revision,policy,rules,binding,target,structure,assignment FROM {bindings} ORDER BY id"),
            &format!("SELECT id,evaluation,data FROM {offers} ORDER BY id"),
            "SELECT * FROM recipient_sources ORDER BY entry",
            &format!("SELECT id,evaluation,entry,proposal,result,digest FROM {verdicts} ORDER BY id"),
            "SELECT * FROM verdict_conflicts ORDER BY verdict,digest",
            "SELECT * FROM membership_events ORDER BY verdict,kind,proposal",
        ],
        "evidence" => &[
            "SELECT * FROM fitted_evaluations ORDER BY id",
            "SELECT * FROM fitted_proposals ORDER BY id",
            "SELECT * FROM recipient_sources ORDER BY entry",
            "SELECT * FROM recipient_verdicts ORDER BY id",
            "SELECT * FROM verdict_conflicts ORDER BY verdict,digest",
            "SELECT * FROM membership_events ORDER BY verdict,kind,proposal",
        ],
        "membership" => &[SUPPORT, ACTIVE],
        "rebuild" => &[SUPPORT, &rebuild(bindings,verdicts)],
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
    let base = std::iter::once("SELECT * FROM discovery_epoch").chain(queries.iter().copied());
    for query in base {
        hash.update(sql_digest(db, query).map_err(sqlite_error)?);
    }
    if scope == "evidence" {
        for (name, query) in SUPPLEMENTS {
            if db.table_exists(None::<&str>, name).map_err(sqlite_error)? {
                hash.update(sql_digest(db, query).map_err(sqlite_error)?);
            }
        }
    }
    Ok(crate::catalog::hex_digest(&hash.finalize()))
}

#[pyfunction(signature = (db, *, scope=None))]
pub(crate) fn training_seal(db: &Bound<'_, PyAny>, scope: Option<&str>) -> PyResult<String> {
    if let Some(scope) = scope {
        let owner = db.cast::<Store>()?.get();
        return db
            .py()
            .detach(|| owner.with_db(|sql| current_seal(sql, scope)));
    }
    let mut result = BTreeMap::new();
    for &table in TABLES {
        result.insert(table, scan(db, table)?);
    }
    serde_json::to_string(&result).map_err(|e| PyValueError::new_err(e.to_string()))
}
