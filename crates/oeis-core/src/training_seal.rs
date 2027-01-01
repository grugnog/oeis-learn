//! Seal current logical rows on the owner's pinned native transaction.
use crate::discovery::store::{sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{types::ValueRef, Connection};
use sha2::{Digest, Sha256};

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

// Reuse only complete ordered leaves of the original logical seal. These
// are the three joins in active.rs. Changing a binding or its executable
// also invalidates offers. A withdrawal alone needs none of those joins.
pub(crate) type EvidenceParts = [Option<[u8; 32]>; 3];

pub(crate) fn publication_inputs(db: &Connection) -> rusqlite::Result<[String; 4]> {
    let mut schema = Sha256::new();
    schema.update(b"publication-inputs/v3\0");
    schema.update(sql_digest(
        db,
        "SELECT * FROM main.sqlite_schema ORDER BY rowid",
    )?);
    schema.update(sql_digest(db, "SELECT * FROM main.active_publication")?);
    let mut groups = [schema.clone(), schema.clone(), schema.clone(), schema];
    // Scan the shared dictionary only once. Unknown kinds still participate
    // in the full comparison, even though no active projection uses them.
    let mut stmt =
        db.prepare_cached("SELECT id,kind,digest,payload FROM main.evidence_objects NOT INDEXED")?;
    let mut rows = stmt.query([])?;
    while let Some(row) = rows.next()? {
        let group = match row.get_ref(1)? {
            ValueRef::Text(b"wasm") => 0,
            ValueRef::Text(b"offer") => 1,
            ValueRef::Text(b"proof") => 2,
            _ => 3,
        };
        hash_sql_row(&mut groups[group], row, 4)?;
    }
    // fitted_proposals is a view on installed archives. Its projection
    // includes the profile, target and original audit identity.
    let mut include = |i: usize, table: &str| -> rusqlite::Result<()> {
        groups[i].update(table.as_bytes());
        groups[i].update(sql_digest(
            db,
            &format!("SELECT * FROM main.{table} NOT INDEXED"),
        )?);
        Ok(())
    };
    include(0, "fitted_evaluations")?;
    let compact: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM main.sqlite_schema WHERE type='view' AND name='fitted_proposals' AND sql=?1)",
        [crate::discovery::proposal_view()], |row| row.get(0))?;
    if !compact {
        include(1, "fitted_proposals")?;
    }
    include(2, "recipient_verdicts")?;
    for table in [
        "discovery_epoch",
        "recipient_sources",
        "verdict_conflicts",
        "membership_events",
    ] {
        include(3, table)?;
    }
    for (table, _) in SUPPLEMENTS {
        if db.table_exists(Some("main"), table)? {
            include(3, table)?;
        }
    }
    if compact {
        // Only an invalidation key. Rebuild the original public leaf on any
        // change. Bind raw owner identities too, even before prefix verification.
        for sql in [
            "SELECT k.rowid,k.id,k.target,k.profile,k.owner,e.identity FROM main.proposal_keys k NOT INDEXED
                LEFT JOIN main.audit_events e ON e.ordinal=k.owner",
            "SELECT id,data FROM main.proposal_profiles NOT INDEXED",
            "SELECT ref,evaluation FROM main.evaluation_sizes NOT INDEXED",
        ] {
            groups[1].update(sql_digest(db, sql)?);
        }
    }
    let bindings = groups[0].clone().finalize();
    groups[1].update(bindings);
    Ok(groups.map(|group| crate::catalog::hex_digest(&group.finalize())))
}

pub(crate) fn current_seal(
    db: &Connection,
    scope: &str,
    parts: &mut EvidenceParts,
) -> PyResult<String> {
    let (bindings, offers, verdicts) =
        crate::discovery::active::tables(db).map_err(sqlite_error)?;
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
    hash.update(sql_digest(db, "SELECT * FROM discovery_epoch").map_err(sqlite_error)?);
    for (index, query) in queries.iter().enumerate() {
        let leaf = match (scope, index) {
            ("evidence", 0) => Some(0), // bindings
            ("evidence", 1) => Some(1), // offers
            ("evidence", 3) => Some(2), // verdicts
            _ => None,
        };
        let digest = match leaf.and_then(|i| parts[i]) {
            Some(digest) => digest,
            None => sql_digest(db, query).map_err(sqlite_error)?,
        };
        if let Some(i) = leaf {
            parts[i] = Some(digest);
        }
        hash.update(digest);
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

#[pyfunction(signature = (db, *, scope))]
pub(crate) fn training_seal(py: Python<'_>, db: &Store, scope: &str) -> PyResult<String> {
    py.detach(|| db.with_db(|sql| current_seal(sql, scope, &mut [None; 3])))
}
