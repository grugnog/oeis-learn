//! Apply an already checked immutable page in its owner's outer savepoint.
//! Only conflicting, previously published claims need supplement adjudication.
use super::{
    evidence::{self, Input, Proof},
    store::{sqlite_error, Store},
};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{params, Connection, OptionalExtension};

struct Page {
    evaluation: String,
    rows: Vec<Proof>,
}

#[pyclass(frozen)]
struct VerifiedPage(Page);

#[pyfunction]
fn verify_page(
    py: Python<'_>,
    evaluation: String,
    rules: &[u8],
    policy: String,
    revision: String,
    fuel: u64,
    inputs: Vec<Input>,
) -> PyResult<VerifiedPage> {
    let rows = py
        .detach(|| evidence::prepare(&evaluation, rules, &policy, &revision, fuel, inputs))
        .map_err(PyValueError::new_err)?;
    Ok(VerifiedPage(Page { evaluation, rows }))
}

fn cached<'a>(db: &'a Connection, sql: &'static str) -> PyResult<rusqlite::CachedStatement<'a>> {
    db.prepare_cached(sql).map_err(sqlite_error)
}

#[derive(Clone, Copy)]
enum Admission {
    Ordinary { history: Option<&'static str> },
    Reattest,
    Append,
}

// Materialize only a contested withdrawal. The queue belongs to this
// connection and transaction. An intervening admission invalidates its
// family. Subsequent withdrawals remove one indexed verdict apiece, so a
// bulk revocation never re-sorts the same surviving suffix per change.
fn winner_for(db: &Connection, entry: &str, structure: &str) -> rusqlite::Result<Option<String>> {
    if !db.table_exists(Some("temp"), "replacement_queue")? {
        db.execute_batch(
            "CREATE TEMP TABLE replacement_queue(
                entry TEXT,structure TEXT,position INTEGER,verdict TEXT UNIQUE,version INTEGER,
                PRIMARY KEY(entry,structure,position)) WITHOUT ROWID;
            CREATE TEMP TRIGGER replacement_add AFTER INSERT ON main.recipient_verdicts
            BEGIN
                DELETE FROM replacement_queue WHERE entry=new.entry AND structure=(
                    SELECT structure FROM fitted_evaluations WHERE id=new.evaluation);
            END;
            CREATE TEMP TRIGGER replacement_remove AFTER INSERT ON main.membership_events
            WHEN new.kind='withdrawal' BEGIN
                DELETE FROM replacement_queue WHERE verdict=new.verdict;
            END;",
        )?;
    }
    // SQLite backup can replace main independently of TEMP objects.
    let version: i64 = db
        .prepare_cached("PRAGMA main.schema_version")?
        .query_row([], |r| r.get(0))?;
    let mut next = db.prepare_cached(
        "SELECT verdict FROM temp.replacement_queue WHERE entry=? AND structure=? AND version=?
         ORDER BY position LIMIT 1",
    )?;
    if let Some(winner) = next
        .query_row(params![entry, structure, version], |r| r.get(0))
        .optional()?
    {
        return Ok(winner);
    }
    db.prepare_cached("DELETE FROM temp.replacement_queue WHERE entry=? AND structure=?")?
        .execute([entry, structure])?;
    let (bindings, _, _) = super::active::tables(db)?;
    let count = db
        .prepare_cached(&format!(
            "INSERT INTO temp.replacement_queue
         SELECT c.entry,c.structure,row_number() OVER (
                ORDER BY c.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding),c.verdict,?
         FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
         JOIN {bindings} e ON e.id=v.evaluation WHERE c.entry=+? AND c.structure=+?"
        ))?
        .execute(params![version, entry, structure])?;
    if count == 0 {
        return Ok(None);
    }
    // A terminal sentinel distinguishes an exhausted queue from a cold one.
    db.prepare_cached("INSERT INTO temp.replacement_queue VALUES(?,?,?,NULL,?)")?
        .execute(params![entry, structure, i64::MAX, version])?;
    next.query_row(params![entry, structure, version], |r| r.get(0))
}

fn offer(
    db: &Connection,
    entry: &str,
    structure: &str,
    winner: &str,
    generation: i64,
) -> PyResult<(bool, bool)> {
    cached(db,"INSERT INTO current_examples VALUES(?,?,?) ON CONFLICT(entry,structure) DO UPDATE SET verdict=excluded.verdict")?
        .execute([entry,structure,winner]).map_err(sqlite_error)?;
    let offered = cached(
        db,
        "INSERT OR IGNORE INTO learning_use(verdict,offered_generation) VALUES(?,?)",
    )?
    .execute(params![winner, generation])
    .map_err(sqlite_error)?
        != 0;
    let first_offer = offered
        && cached(
            db,
            "INSERT OR IGNORE INTO learning_entries(entry) VALUES(?)",
        )?
        .execute([entry])
        .map_err(sqlite_error)?
            != 0;
    Ok((offered, first_offer))
}

fn count_offers(db: &Connection, offers: i64, first_offers: i64) -> PyResult<()> {
    if offers != 0 {
        cached(db, "UPDATE learning_state SET offered=offered+?")?
            .execute([offers])
            .map_err(sqlite_error)?;
    }
    if first_offers != 0 {
        cached(db, "UPDATE discovery_totals SET offers=offers+?")?
            .execute([first_offers])
            .map_err(sqlite_error)?;
    }
    Ok(())
}

// The caller owns the same outer transaction and band tracking as an
// admission. Never expose a withdrawal without its replacement or deletion.
#[pyfunction]
fn withdraw_verdict(
    py: Python<'_>,
    store: &Store,
    verdict: &str,
    generation: i64,
) -> PyResult<bool> {
    py.detach(|| {
        store.with_db(|db| {
            let (entry, structure, proposal, eligible): (String, String, String, bool) = cached(
                db,
                "SELECT v.entry,e.structure,v.proposal,json_extract(v.result,'$.eligible')
             FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation WHERE v.id=?",
            )?
            .query_row([verdict], |row| {
                Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?))
            })
            .optional()
            .map_err(sqlite_error)?
            .ok_or_else(|| PyValueError::new_err("unknown verdict for withdrawal"))?;
            if !eligible
                || cached(
                    db,
                    "INSERT OR IGNORE INTO membership_events VALUES(?,'withdrawal',?,?)",
                )?
                .execute(params![verdict, proposal, generation])
                .map_err(sqlite_error)?
                    == 0
            {
                return Ok(false);
            }
            if !cached(db, "SELECT 1 FROM current_examples WHERE verdict=?")?
                .exists([verdict])
                .map_err(sqlite_error)?
            {
                return Ok(true);
            }
            if let Some(winner) = winner_for(db, &entry, &structure).map_err(sqlite_error)? {
                let (offered, first) = offer(db, &entry, &structure, &winner, generation)?;
                count_offers(db, i64::from(offered), i64::from(first))?;
            } else {
                cached(
                    db,
                    "DELETE FROM current_examples WHERE entry=? AND structure=?",
                )?
                .execute([entry, structure])
                .map_err(sqlite_error)?;
            }
            Ok(true)
        })
    })
}

fn activate(
    db: &Connection,
    row: &Proof,
    structure: &str,
    proposal: &str,
    generation: i64,
    admission: Admission,
    fresh_source: bool,
) -> PyResult<(bool, bool)> {
    let entry = &row.entry;
    let append = matches!(admission, Admission::Append);
    let (mut historical, current, active, incumbent): (bool, bool, bool, Option<String>) =
        if fresh_source {
            // Verdicts reference recipient_sources. No previous verdict or
            // current membership can exist for a newly inserted source.
            (false, false, false, None)
        } else if append {
            // A fresh format-6 import has no withdrawals. Active membership
            // therefore also tells us whether this entry has ever been current.
            let incumbent = cached(
                db,
                "SELECT verdict FROM current_examples WHERE entry=? AND structure=?",
            )?
            .query_row([entry.as_str(), structure], |r| r.get(0))
            .optional()
            .map_err(sqlite_error)?;
            let active = incumbent.is_some()
                || cached(db, "SELECT 1 FROM current_examples WHERE entry=? LIMIT 1")?
                    .exists([entry])
                    .map_err(sqlite_error)?;
            (true, active, active, incumbent)
        } else {
            // Each entry is inserted into learning_entries at its first
            // current offer and survives withdrawal. No scan of earlier
            // verdicts is needed to distinguish restoration from first use.
            let (current, active, incumbent) = cached(
                db,
                "
                SELECT EXISTS(SELECT 1 FROM learning_entries WHERE entry=?1),
                       EXISTS(SELECT 1 FROM current_examples WHERE entry=?1),
                       (SELECT verdict FROM current_examples WHERE entry=?1 AND structure=?2)",
            )?
            .query_row([entry.as_str(), structure], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?))
            })
            .map_err(sqlite_error)?;
            (false, current, active, incumbent)
        };
    // Re-attestations cannot create a first historical discovery. On
    // ordinary admission, seek the original representative first. An entry
    // absent from both indexes has no earlier membership to inspect.
    if let Admission::Ordinary { history } = admission {
        historical = if let Some(query) = history {
            cached(db, query)?.exists([entry]).map_err(sqlite_error)?
        } else {
            false
        };
        if !historical && current {
            historical = cached(
                db,
                "SELECT 1 FROM membership_events m JOIN recipient_verdicts v ON v.id=m.verdict
                 WHERE v.entry=? AND m.kind='first_historical' LIMIT 1",
            )?
            .exists([entry])
            .map_err(sqlite_error)?;
        }
    }
    // Offer and withdrawal maintain one current example per supported
    // (entry, structure) in this transaction. Other structures for the same
    // entry cannot compete, even after the last support was withdrawn.
    let winner = match &incumbent {
        None => row.id.clone(),
        // Withdrawal installs its replacement atomically. The incumbent
        // therefore also represents every surviving ordinary alternative.
        Some(previous) => db
            .prepare_cached(&format!(
                "SELECT v.id FROM recipient_verdicts v
                JOIN {} e ON e.id=v.evaluation WHERE v.id IN (+?,+?)
                ORDER BY e.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding LIMIT 1",
                super::active::tables(db).map_err(sqlite_error)?.0
            ))
            .map_err(sqlite_error)?
            .query_row([previous, &row.id], |r| r.get(0))
            .map_err(sqlite_error)?,
    };
    if append && winner != row.id {
        cached(
            db,
            "INSERT INTO membership_events VALUES(?,'alternative',?,?)",
        )?
        .execute(params![row.id, proposal, generation])
        .map_err(sqlite_error)?;
        return Ok((false, false));
    }
    let offers = offer(db, entry, structure, &winner, generation)?;
    let mut event = cached(db, "INSERT INTO membership_events VALUES(?,?,?,?)")?;
    if !historical && matches!(admission, Admission::Ordinary { .. }) {
        event
            .execute(params![row.id, "first_historical", proposal, generation])
            .map_err(sqlite_error)?;
    }
    let kind = if !current {
        "first_current"
    } else if !active {
        "restoration"
    } else if incumbent.is_some() && winner == row.id {
        "improvement"
    } else {
        "alternative"
    };
    event
        .execute(params![row.id, kind, proposal, generation])
        .map_err(sqlite_error)?;
    Ok(offers)
}

// An unchanged delivery carrying an extension still needs an extension check.
// Only a new conflicting digest requires adjudication against earlier evidence.
type Receipts = (
    Vec<(String, String)>,
    Vec<(String, Option<String>)>,
    i64,
    i64,
);

impl Page {
    fn apply(
        &self,
        db: &Connection,
        proposal: &str,
        generation: i64,
        append: bool,
        proof: Option<i64>,
    ) -> PyResult<Receipts> {
        if db.is_autocommit() {
            return Err(PyValueError::new_err(
                "publication requires a writer transaction",
            ));
        }
        let (structure,reattest):(String,bool)=cached(db,"SELECT e.structure,o.solver='reattest'
            FROM fitted_proposals p JOIN fitted_evaluations e ON e.id=p.evaluation JOIN origin_summary o ON o.proposal=p.id
            WHERE p.id=? AND p.evaluation=?")?.query_row([proposal,&self.evaluation],|r|Ok((r.get(0)?,r.get(1)?))).map_err(sqlite_error)?;
        let admission = match (reattest, append) {
            (false, true) => {
                return Err(PyValueError::new_err(
                    "only re-attestations can use append-only publication",
                ))
            }
            (true, true) => Admission::Append,
            (true, false) => Admission::Reattest,
            (false, false) => Admission::Ordinary {
                history: if db
                    .table_exists(Some("main"), "historical_firsts")
                    .map_err(sqlite_error)?
                {
                    Some("SELECT 1 FROM historical_firsts WHERE entry=?")
                } else if cached(
                    db,
                    "SELECT 1 FROM sqlite_schema WHERE name='historical_audits'",
                )?
                .exists([])
                .map_err(sqlite_error)?
                {
                    Some("SELECT 1 FROM historical_audits WHERE entry=? AND representative LIMIT 1")
                } else {
                    None
                },
            },
        };
        let mut ids = Vec::with_capacity(self.rows.len());
        let (mut offers, mut first_offers) = (0i64, 0i64);
        let mut existing = vec![];
        let mut eligible = 0;
        let mut extension = false;
        let mut source = cached(
            db,
            "INSERT INTO recipient_sources VALUES(?,?,?) ON CONFLICT DO NOTHING",
        )?;
        let (_, _, verdicts) = super::active::tables(db).map_err(sqlite_error)?;
        if proof.is_some()
            && (!reattest || self.rows.len() != 1 || verdicts == "recipient_verdicts")
        {
            return Err(PyValueError::new_err("invalid imported coverage owner"));
        }
        // Live results already contain complete canonical bytes. On an exact
        // redelivery avoid a JSON coverage join per recipient. An imported
        // reference or any byte difference still needs the logical reader.
        let mut prior = cached(
            db,
            "SELECT evaluation,entry,result,digest FROM recipient_verdicts WHERE id=+?",
        )?;
        let mut verdict = cached(db, "INSERT INTO recipient_verdicts VALUES(?,?,?,?,?,?)")?;
        let mut added = 0i64;
        for row in &self.rows {
            ids.push((row.entry.clone(), row.id.clone()));
            let fresh_source = source
                .execute(params![row.entry, row.prompt, row.source])
                .map_err(sqlite_error)?
                != 0;
            if !fresh_source
                && !cached(
                    db,
                    "SELECT 1 FROM recipient_sources WHERE entry=? AND prompt=? AND source=?",
                )?
                .exists(params![row.entry, row.prompt, row.source])
                .map_err(sqlite_error)?
            {
                return Err(PyValueError::new_err(
                    "conflicting recipient_sources identity",
                ));
            }
            let old = prior
                .query_row([&row.id], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                    ))
                })
                .optional()
                .map_err(sqlite_error)?;
            if let Some((evaluation, entry, data, digest)) = old {
                if evaluation != self.evaluation || entry != row.entry {
                    return Err(PyValueError::new_err("conflicting verdict identity"));
                }
                let data = if data != row.data && verdicts != "recipient_verdicts" {
                    db.prepare_cached(&format!("SELECT result FROM {verdicts} WHERE id=+?"))
                        .map_err(sqlite_error)?
                        .query_row([&row.id], |r| r.get::<_, String>(0))
                        .map_err(sqlite_error)?
                } else {
                    data
                };
                if digest == row.digest && data != row.data {
                    return Err(PyValueError::new_err("conflicting evidence digest"));
                }
                if digest != row.digest || row.observation.is_some() {
                    existing.push((
                        row.entry.clone(),
                        (digest != row.digest).then(|| row.digest.clone()),
                    ));
                }
                continue;
            }
            let projected = proof
                .map(|id| super::active::project_result(db, &row.data, id))
                .transpose()
                .map_err(sqlite_error)?;
            verdict
                .execute(params![
                    row.id,
                    self.evaluation,
                    row.entry,
                    proposal,
                    projected.as_deref().unwrap_or(&row.data),
                    row.digest
                ])
                .map_err(sqlite_error)?;
            added += 1;
            if row.eligible {
                let (offered, first) = activate(
                    db,
                    row,
                    &structure,
                    proposal,
                    generation,
                    admission,
                    fresh_source,
                )?;
                offers += i64::from(offered);
                first_offers += i64::from(first);
                eligible += 1;
            }
            if let Some(observed) = &row.observation {
                if !extension {
                    db.execute_batch("CREATE TABLE IF NOT EXISTS extension_observations(
                         verdict TEXT PRIMARY KEY REFERENCES recipient_verdicts, observation TEXT NOT NULL)").map_err(sqlite_error)?;
                    extension = true;
                }
                cached(db, "INSERT INTO extension_observations VALUES(?,?)")?
                    .execute([&row.id, observed])
                    .map_err(sqlite_error)?;
            }
        }
        // These totals are consumed only after the atomic page. Leave the
        // membership events and per-verdict offers in encounter order.
        count_offers(db, offers, first_offers)?;
        if added != 0 {
            let n:i64=cached(db,"UPDATE evaluation_sizes SET verdicts=verdicts+? WHERE evaluation=? RETURNING proposals")?
                .query_row(params![added,self.evaluation],|r|r.get(0)).map_err(sqlite_error)?;
            if n > 1 {
                cached(db, "UPDATE discovery_totals SET repeats=repeats+?")?
                    .execute([added
                        .checked_mul(n - 1)
                        .ok_or_else(|| PyValueError::new_err("repeat count overflow"))?])
                    .map_err(sqlite_error)?;
            }
        }
        Ok((ids, existing, added, eligible))
    }
}

#[pymethods]
impl VerifiedPage {
    #[pyo3(signature=(store, proposal, generation, *, append=false, proof=None))]
    fn publish(
        &self,
        py: Python<'_>,
        store: &Store,
        proposal: &str,
        generation: i64,
        append: bool,
        proof: Option<i64>,
    ) -> PyResult<Receipts> {
        py.detach(|| store.with_db(|db| self.0.apply(db, proposal, generation, append, proof)))
    }
}
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(withdraw_verdict, m)?)?;
    m.add_function(wrap_pyfunction!(verify_page, m)?)
}
