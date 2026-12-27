//! One ordered row per occurrence. The projections use only SQLite builtins so
//! offline inspection and backup never require a guest or Python callback.
//! Public ids remain independent of the local dictionary and B-tree order.
use crate::discovery::store::{sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{params, Connection, OptionalExtension};
use sha2::{Digest, Sha256};

const SCHEMA: &str = r#"
-- Both stores are empty. Replace the standalone projection before any
-- tables refer to it. Rename the proposal parent to retarget all foreign keys,
-- including membership and revocation. It remains the one lookup by id.
DROP TABLE evidence_occurrences;
ALTER TABLE fitted_proposals RENAME TO proposal_keys;
-- The existing counter row already has one entry per evaluation. Give
-- it an explicit durable integer key, stable across physical repacks.
DROP TABLE evaluation_sizes;
CREATE TABLE evaluation_sizes(ref INTEGER PRIMARY KEY,
    evaluation TEXT UNIQUE NOT NULL REFERENCES fitted_evaluations,
    proposals INTEGER NOT NULL, verdicts INTEGER NOT NULL) STRICT;
DROP INDEX proposals_by_evaluation;
ALTER TABLE proposal_keys DROP COLUMN evaluation;
ALTER TABLE proposal_keys ADD COLUMN target INTEGER NOT NULL REFERENCES evaluation_sizes;
CREATE INDEX proposals_by_evaluation ON proposal_keys(target);
ALTER TABLE proposal_keys RENAME COLUMN data TO profile;
ALTER TABLE proposal_keys ADD COLUMN generation INTEGER NOT NULL DEFAULT 0;
ALTER TABLE proposal_keys ADD COLUMN owner INTEGER REFERENCES audit_events(ordinal)
    DEFERRABLE INITIALLY DEFERRED;
-- Live offers have no imported selection owner and can share NULL.
CREATE UNIQUE INDEX proposal_owner ON proposal_keys(owner);
CREATE TABLE proposal_profiles(
    id INTEGER PRIMARY KEY, digest BLOB UNIQUE NOT NULL, data TEXT NOT NULL,
    solver TEXT NOT NULL, entry TEXT NOT NULL, tags TEXT NOT NULL, selection TEXT
) STRICT;
DROP TABLE origin_summary;

-- One indexed evaluation witnesses the exact first use in this epoch.
-- Neither loading a historical object nor withdrawing support changes it.
DROP TABLE fitted_shapes;
ALTER TABLE fitted_evaluations ADD COLUMN first_shape INTEGER NOT NULL DEFAULT 0
    CHECK(first_shape IN (0,1));
CREATE UNIQUE INDEX shape_first_use ON fitted_evaluations(structure) WHERE first_shape=1;
CREATE TRIGGER first_evaluation AFTER INSERT ON fitted_evaluations
WHEN NOT EXISTS(SELECT 1 FROM fitted_evaluations WHERE first_shape=1 AND structure=NEW.structure)
BEGIN
    UPDATE fitted_evaluations SET first_shape=1 WHERE id=NEW.id;
    UPDATE discovery_totals SET shapes=shapes+1;
END;
ALTER TABLE selection_history RENAME TO review_selections;

-- Substitute only a canonical JSON token. A quoted string containing the
-- same text has escaped quotes. A different comparison owner stays explicit.
CREATE VIEW fitted_proposals AS
    SELECT k.rowid AS rowid,k.id,s.evaluation,
      CASE WHEN k.owner IS NULL THEN t.data ELSE
        replace(t.data,'"rng_ref":null','"rng_ref":"' ||
            (SELECT lower(hex(e.identity)) FROM audit_events e WHERE e.ordinal=k.owner) || '"')
      END AS data
    FROM proposal_keys k LEFT JOIN proposal_profiles t ON t.id=k.profile
    LEFT JOIN evaluation_sizes s ON s.ref=k.target;
CREATE VIEW origin_summary AS
    SELECT k.id AS proposal,t.solver,t.entry,t.tags,k.generation
    FROM proposal_keys k LEFT JOIN proposal_profiles t ON t.id=k.profile;
CREATE VIEW selection_history AS
    SELECT k.id AS proposal,replace(t.selection,'"evidence_ordinal":0','"evidence_ordinal":'||k.owner) AS history
    FROM proposal_keys k LEFT JOIN proposal_profiles t ON t.id=k.profile WHERE k.owner IS NOT NULL
    UNION ALL SELECT proposal,history FROM review_selections;
CREATE TRIGGER save_selection INSTEAD OF INSERT ON selection_history BEGIN
    SELECT CASE WHEN EXISTS(SELECT 1 FROM proposal_keys WHERE id=NEW.proposal AND owner IS NOT NULL)
        THEN raise(ABORT,'immutable imported selection') END;
    INSERT OR REPLACE INTO review_selections VALUES(NEW.proposal,NEW.history);
END;

-- Only the standalone writer needs two full identifiers per occurrence.
-- An installed event points at the first reusable recipient of its offer.
-- The public projections keep text ids and the block reader still gets bytes.
CREATE TABLE audit_profiles(
    id INTEGER PRIMARY KEY, reason TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(reason,data)
) STRICT;
CREATE TABLE audit_events(
    ordinal INTEGER PRIMARY KEY, identity BLOB NOT NULL UNIQUE CHECK(length(identity)=32),
    generation INTEGER NOT NULL, entry TEXT NOT NULL,
    representative INTEGER NOT NULL CHECK(representative IN (0,1)),
    status TEXT NOT NULL, prefix INTEGER NOT NULL, matched INTEGER NOT NULL,
    block INTEGER NOT NULL REFERENCES evidence_blocks DEFERRABLE INITIALLY DEFERRED, slot INTEGER NOT NULL,
    binding INTEGER NOT NULL REFERENCES evidence_objects,
    proof INTEGER NOT NULL REFERENCES evidence_objects,
    selection INTEGER REFERENCES evidence_objects,
    owner INTEGER REFERENCES proposal_keys(owner) CHECK(owner BETWEEN 1 AND ordinal),
    profile INTEGER NOT NULL REFERENCES audit_profiles, logical_bytes INTEGER NOT NULL,
    CHECK ((owner IS NOT NULL) = (status='reusable'))
) STRICT;
CREATE UNIQUE INDEX evidence_routes ON audit_events(owner,entry) WHERE owner IS NOT NULL;
CREATE INDEX evidence_members ON audit_events(entry) WHERE representative;

-- Scalar projections let block, slot and watermark reads skip the joins.
CREATE VIEW evidence_occurrences AS
    SELECT o.ordinal,o.identity,o.generation,o.entry,o.representative,o.status,
        (SELECT m.reason FROM audit_profiles m WHERE m.id=o.profile) AS reason,
        o.prefix,o.matched,o.block,o.slot,o.binding,o.proof,
        (SELECT unhex(k.id) FROM proposal_keys k WHERE k.owner=o.owner) AS proposal,
        (SELECT unhex(s.evaluation) FROM proposal_keys k JOIN evaluation_sizes s ON s.ref=k.target
            WHERE k.owner=o.owner) AS evaluation,
        o.selection,o.profile,o.logical_bytes
    FROM audit_events o;
CREATE VIEW historical_audits AS
    SELECT lower(hex(o.identity)) AS id,o.generation,o.entry,o.representative,
        o.status,m.reason,o.prefix,o.matched,
        replace(m.data,'"evidence_ordinal":0','"evidence_ordinal":'||o.ordinal) AS data,
        (SELECT v.id FROM proposal_keys k JOIN evaluation_sizes s ON s.ref=k.target
            JOIN recipient_verdicts v ON v.entry=o.entry AND v.evaluation=s.evaluation
            WHERE k.owner=o.owner) AS verdict,
        o.ordinal,o.logical_bytes,o.ordinal AS rowid
    FROM audit_events o LEFT JOIN audit_profiles m ON m.id=o.profile;
CREATE VIEW attested_links AS
    SELECT v.id AS verdict,k.id AS proposal,lower(hex(o.identity)) AS audit
    FROM audit_events o JOIN proposal_keys k ON k.owner=o.owner
    JOIN evaluation_sizes s ON s.ref=k.target
    JOIN recipient_verdicts v ON v.entry=o.entry AND v.evaluation=s.evaluation
    WHERE o.owner IS NOT NULL;
UPDATE active_publication SET version=2;
"#;

fn require_writer(conn: &Connection) -> PyResult<()> {
    if conn.is_autocommit() {
        return Err(PyValueError::new_err("expected a publication transaction"));
    }
    Ok(())
}

#[pyfunction]
pub fn install_occurrences(db: &Store) -> PyResult<()> {
    db.with_db(|conn| {
        require_writer(conn)?;
        if conn
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM fitted_evaluations)
            OR EXISTS(SELECT 1 FROM origin_summary) OR EXISTS(SELECT 1 FROM selection_history)
            OR EXISTS(SELECT 1 FROM evidence_occurrences)",
                [],
                |r| r.get::<_, bool>(0),
            )
            .map_err(sqlite_error)?
        {
            return Err(PyValueError::new_err("expected empty occurrence store"));
        }
        conn.execute_batch(SCHEMA).map_err(sqlite_error)
    })
}

#[pyfunction]
pub fn record_offer(
    db: &Store,
    id: &str,
    evaluation: &str,
    generation: i64,
    fields: (&str, &str, &str, &str),
    owner: Option<(i64, &str)>,
) -> PyResult<bool> {
    let (data, solver, entry, tags) = fields;
    let selection = owner.map(|(_, selection)| selection);
    let mut digest = Sha256::new();
    for field in [data, solver, entry, tags, selection.unwrap_or_default()] {
        digest.update((field.len() as u64).to_le_bytes());
        digest.update(field);
    }
    let digest = digest.finalize();
    db.with_db(|conn| {
        require_writer(conn)?;
        let profile = conn
            .prepare_cached(
                "SELECT id,data=? AND solver=? AND entry=? AND tags=? AND selection IS ?
                             FROM proposal_profiles WHERE digest=?",
            )
            .map_err(sqlite_error)?
            .query_row(
                params![data, solver, entry, tags, selection, &digest[..]],
                |r| Ok((r.get::<_, i64>(0)?, r.get::<_, bool>(1)?)),
            )
            .optional()
            .map_err(sqlite_error)?;
        let profile = match profile {
            Some((id, true)) => id,
            Some(_) => return Err(PyValueError::new_err("proposal profile collision")),
            None => conn
                .prepare_cached(
                    "INSERT INTO proposal_profiles VALUES(NULL,?,?,?,?,?,?) RETURNING id",
                )
                .map_err(sqlite_error)?
                .query_row(
                    params![&digest[..], data, solver, entry, tags, selection],
                    |r| r.get(0),
                )
                .map_err(sqlite_error)?,
        };
        let target: i64 = conn
            .prepare_cached("SELECT ref FROM evaluation_sizes WHERE evaluation=?")
            .map_err(sqlite_error)?
            .query_row([evaluation], |r| r.get(0))
            .map_err(sqlite_error)?;
        let ordinal = owner.map(|x| x.0);
        let saved = conn
            .prepare_cached(
                "SELECT target=? AND profile=? AND owner IS ? FROM proposal_keys WHERE id=?",
            )
            .map_err(sqlite_error)?
            .query_row(params![target, profile, ordinal, id], |r| {
                r.get::<_, bool>(0)
            })
            .optional()
            .map_err(sqlite_error)?;
        match saved {
            Some(true) => Ok(false),
            Some(false) => Err(PyValueError::new_err(
                "conflicting fitted_proposals identity",
            )),
            None => {
                conn.prepare_cached(
                    "INSERT INTO proposal_keys(id,target,profile,generation,owner)
                                     VALUES(?,?,?,?,?)",
                )
                .map_err(sqlite_error)?
                .execute(params![id, target, profile, generation, ordinal])
                .map_err(sqlite_error)?;
                Ok(true)
            }
        }
    })
}

type Key<'a> = (i64, &'a [u8], i64, &'a str, i64);
type Decision<'a> = (&'a str, &'a str, i64, i64, i64, i64);
type References<'a> = (i64, i64, Option<&'a [u8]>, Option<&'a [u8]>, Option<i64>);

#[pyfunction]
pub fn record_occurrence(
    db: &Store,
    key: Key<'_>,
    decision: Decision<'_>,
    refs: References<'_>,
    data: &str,
    logical_bytes: i64,
) -> PyResult<()> {
    let (ordinal, id, generation, entry, representative) = key;
    let (status, reason, prefix, matched, block, slot) = decision;
    let (binding, proof, proposal, evaluation, selection) = refs;
    if proposal.is_some() != evaluation.is_some() || proposal.is_some() != (status == "reusable") {
        return Err(PyValueError::new_err("inconsistent attestation"));
    }
    db.with_db(|conn| {
        require_writer(conn)?;
        conn.prepare_cached(
            "INSERT INTO audit_profiles(reason,data) VALUES(?,?) ON CONFLICT(reason,data) DO NOTHING",
        )
        .map_err(sqlite_error)?
        .execute(params![reason, data])
        .map_err(sqlite_error)?;
        conn.prepare_cached(
            "INSERT INTO audit_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,
                (SELECT k.owner FROM proposal_keys k JOIN evaluation_sizes s ON s.ref=k.target
                 WHERE k.id=lower(hex(?)) AND s.evaluation=lower(hex(?))),
                (SELECT id FROM audit_profiles WHERE reason=? AND data=?),?)",
        )
        .map_err(sqlite_error)?
        .execute(params![
            ordinal,
            id,
            generation,
            entry,
            representative,
            status,
            prefix,
            matched,
            block,
            slot,
            binding,
            proof,
            selection,
            proposal,
            evaluation,
            reason,
            data,
            logical_bytes
        ])
        .map_err(sqlite_error)?;
        Ok(())
    })
}
