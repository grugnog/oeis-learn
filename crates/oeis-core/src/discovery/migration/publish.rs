//! One ordered row per occurrence. The projections use only SQLite builtins so
//! offline inspection and backup never require a guest or Python callback.
//! Public ids remain independent of the local dictionary and B-tree order.
use crate::discovery::store::{sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{params, Connection, OptionalExtension};
use sha2::{Digest, Sha256};

pub(crate) fn proposal_view() -> &'static str {
    let start = SCHEMA.find("CREATE VIEW fitted_proposals AS").unwrap();
    SCHEMA[start..].split_once(';').unwrap().0
}

const SCHEMA: &str = r#"
-- Rename the proposal parent to retarget all foreign keys, including
-- membership and revocation. It remains the one lookup by id.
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
CREATE INDEX live_proposals ON proposal_keys(target) WHERE owner IS NULL;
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
CREATE TABLE active_publication(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL) STRICT;
INSERT INTO active_publication VALUES(1,2);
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
                "SELECT NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='evidence_objects')
            OR EXISTS(SELECT 1 FROM fitted_evaluations)
            OR EXISTS(SELECT 1 FROM origin_summary) OR EXISTS(SELECT 1 FROM selection_history)
            OR EXISTS(SELECT 1 FROM evidence_blocks)",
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
    if owner.is_some() && solver != "reattest" {
        return Err(PyValueError::new_err("invalid imported selection owner"));
    }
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

// Ordered v2 verification. No aggregate over an owner's recipients is
// necessary: the checked constraint owner<=ordinal plus a self-owned first
// event establishes the minimum. Fetch the actual supplier receipt once, at
// the unique (owner, entry) route belonging to v.proposal. Other occurrences
// still have to validate their own proof, binding, offer and selection.
const RECOVER: &str = r#"
    SELECT o.ordinal,lower(hex(o.identity)),o.generation,o.entry,o.representative,
           o.status,a.reason,o.prefix,o.matched,a.data,o.logical_bytes,
           o.owner,first.owner,k.id,s.evaluation,t.selection,v.id,
           b.policy,b.rules,b.revision,r.prompt,r.source,
           CASE WHEN o.owner IS NOT NULL THEN oeis_binding(b.binding,w.digest,w.payload) END,
           CASE WHEN o.owner IS NOT NULL THEN
             replace(t.data,'"rng_ref":null','"rng_ref":"'||lower(hex(first.identity))||'"') END,
           body.digest,body.payload,
           CASE WHEN k.id=v.proposal THEN v.digest END,
           CASE WHEN k.id=v.proposal THEN oeis_result(v.result,proof.digest,proof.payload) END
    FROM audit_events o
    LEFT JOIN audit_profiles a ON a.id=o.profile
    LEFT JOIN audit_events first ON first.ordinal=o.owner
    LEFT JOIN proposal_keys k ON k.owner=o.owner
    LEFT JOIN proposal_profiles t ON t.id=k.profile
    LEFT JOIN evaluation_sizes s ON s.ref=k.target
    LEFT JOIN fitted_evaluations b ON b.id=s.evaluation
    LEFT JOIN evidence_objects w ON w.id=json_extract(b.binding,'$.executable.wasm') AND w.kind='wasm'
    LEFT JOIN evidence_objects body ON body.id=json_extract(t.data,'$.body') AND body.kind='offer'
    LEFT JOIN recipient_verdicts v ON v.entry=o.entry AND v.evaluation=s.evaluation
    LEFT JOIN recipient_sources r ON r.entry=v.entry
    LEFT JOIN evidence_objects proof ON k.id=v.proposal AND proof.id=json_extract(v.result,'$.coverage')
                                     AND proof.kind='proof'
    WHERE o.ordinal BETWEEN +? AND +? ORDER BY o.ordinal"#;

use super::super::{active, evidence};

type AuditKey = (String, i64, String, i64);
type AuditProjection = (String, String, i64, i64, String, i64);
type Selected = (String, String, String, String);
type Bound = (String, String, String, String, u64);
type Expected = (
    AuditKey,
    AuditProjection,
    Option<(Selected, Bound, evidence::Input)>,
);

fn verify_row(
    row: &rusqlite::Row<'_>,
    ordinal: i64,
    expected: Expected,
) -> PyResult<(Option<String>, bool)> {
    let invalid = || {
        PyValueError::new_err(format!(
            "changed committed publication at occurrence {ordinal}"
        ))
    };
    let text = |i: usize| {
        row.get_ref(i)
            .map_err(sqlite_error)?
            .as_str()
            .map_err(|_| invalid())
    };
    let int = |i: usize| row.get::<_, i64>(i).map_err(|_| invalid());
    let (key, projection, selected) = expected;
    let (identity, generation, entry, representative) = key;
    let (status, reason, prefix, matched, data, bytes) = projection;
    if int(0)? != ordinal
        || text(1)? != identity
        || int(2)? != generation
        || text(3)? != entry
        || int(4)? != representative
        || text(5)? != status
        || text(6)? != reason
        || int(7)? != prefix
        || int(8)? != matched
        || text(9)? != data
        || int(10)? != bytes
    {
        return Err(invalid());
    }
    let Some((offer, binding, input)) = selected else {
        if status == "reusable"
            || row
                .get::<_, Option<i64>>(11)
                .map_err(sqlite_error)?
                .is_some()
        {
            return Err(invalid());
        }
        return Ok((None, false));
    };
    let (proposal, evaluation, expected_offer, history) = offer;
    let (executable, policy, rules, revision, fuel) = binding;
    if status != "reusable"
        || !(1..=ordinal).contains(&int(11)?)
        || int(11)? != int(12)?
        || text(13)? != proposal
        || text(14)? != evaluation
        || text(15)? != history
        || text(17)? != policy
        || row
            .get_ref(18)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid())?
            != rules.as_bytes()
        || text(19)? != revision
        || text(22)? != executable
    {
        return Err(invalid());
    }
    let raw = active::unpack(
        row.get_ref(24)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid())?,
        row.get_ref(25)
            .map_err(sqlite_error)?
            .as_blob()
            .map_err(|_| invalid())?,
    )
    .map_err(|_| invalid())?;
    if active::offer(text(23)?, &proposal, &executable, &raw).map_err(|_| invalid())?
        != expected_offer
    {
        return Err(invalid());
    }
    let proof = evidence::prepare(
        &evaluation,
        rules.as_bytes(),
        &policy,
        &revision,
        fuel,
        vec![input],
    )
    .map_err(|_| invalid())?
    .pop()
    .ok_or_else(invalid)?;
    if proof.entry != entry
        || text(16)? != proof.id
        || text(20)? != proof.prompt
        || text(21)? != proof.source
    {
        return Err(invalid());
    }
    let supplier = row.get::<_, Option<String>>(26).map_err(sqlite_error)?;
    if let Some(ref digest) = supplier {
        if *digest != proof.digest || text(27)? != proof.data {
            return Err(invalid());
        }
    }
    Ok((Some(proof.id), supplier.is_some()))
}

#[pyfunction]
pub fn recover_publication(
    py: Python<'_>,
    db: &Store,
    first: i64,
    expected: Vec<Expected>,
) -> PyResult<(Vec<Option<String>>, usize)> {
    if first < 1 || expected.is_empty() || expected.len() > 1024 {
        return Err(PyValueError::new_err(
            "invalid publication verification range",
        ));
    }
    let last = first
        .checked_add(expected.len() as i64 - 1)
        .ok_or_else(|| PyValueError::new_err("invalid publication verification range"))?;
    py.detach(|| {
        db.with_db(|conn| {
            let mut query = conn.prepare_cached(RECOVER).map_err(sqlite_error)?;
            let mut rows = query.query([first, last]).map_err(sqlite_error)?;
            let mut verdicts = Vec::with_capacity(expected.len());
            let mut receipts = 0;
            for (i, item) in expected.into_iter().enumerate() {
                let ordinal = first + i as i64;
                let row = rows.next().map_err(sqlite_error)?.ok_or_else(|| {
                    PyValueError::new_err(format!("missing committed occurrence {ordinal}"))
                })?;
                let (verdict, supplier) = verify_row(row, ordinal, item)?;
                verdicts.push(verdict);
                receipts += usize::from(supplier);
            }
            if rows.next().map_err(sqlite_error)?.is_some() {
                return Err(PyValueError::new_err("unexpected committed occurrence"));
            }
            Ok((verdicts, receipts))
        })
    })
}
