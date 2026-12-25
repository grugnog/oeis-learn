//! Select against the same connection as publication. A released lease or
//! new sibling is visible to the next claim, even within one poll group.
use crate::workers::scheduler::reserved_queue;
use rusqlite::{params, Connection, OptionalExtension, Result};

pub fn active(db: &Connection) -> Result<(u64, u64)> {
    let (count, charge): (u64, u64) = db
        .prepare_cached("SELECT active,charge FROM work_flow")?
        .query_row([], |row| Ok((row.get(0)?, row.get(1)?)))?;
    // Paused reviews keep their durable reservation. The review tables
    // do not exist in legacy ledgers.
    let reviews: bool = db
        .prepare_cached(
            "SELECT EXISTS(SELECT 1 FROM work_items WHERE state='ready' AND queue='maintenance')
         AND EXISTS(SELECT 1 FROM sqlite_schema WHERE name='review_runnable')",
        )?
        .query_row([], |r| r.get(0))?;
    if !reviews {
        return Ok((count, charge));
    }
    db.prepare_cached(
        "SELECT ?1-count(*),?2-coalesce(sum(bytes+extra),0)
         FROM work_items w JOIN work_load USING(id) WHERE state='ready' AND queue='maintenance'
         AND NOT EXISTS(SELECT 1 FROM review_runnable WHERE work=w.id)",
    )?
    .query_row(params![count, charge], |r| Ok((r.get(0)?, r.get(1)?)))
}

pub fn ready_training(db: &Connection) -> Result<u64> {
    db.prepare_cached(
        "SELECT count(DISTINCT execution) FROM work_items w
         WHERE state='ready' AND queue!='maintenance' AND NOT EXISTS(
            SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased')",
    )?
    .query_row([], |r| r.get(0))
}

pub fn fresh_pending(db: &Connection) -> Result<bool> {
    db.prepare_cached(
        "SELECT EXISTS(SELECT 1 FROM work_items w WHERE state!='parked' AND queue='fresh'
            AND (state='leased' OR (state='ready' AND NOT EXISTS(
                SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased'))))",
    )?
    .query_row([], |r| r.get(0))
}

pub fn record_intake(db: &Connection, admitted: u64) -> Result<()> {
    let (count, _) = active(db)?;
    db.prepare_cached("INSERT OR REPLACE INTO work_intake SELECT 1,?1-?2,turn+?1 FROM work_clock")?
        .execute(params![count, admitted])?;
    Ok(())
}

pub fn awaiting_service(db: &Connection) -> Result<bool> {
    // Permit another page after matching retirements or one full rotation
    // of active owners. The logical turn is persistent across restarts.
    let prior = db
        .prepare_cached("SELECT prior FROM work_intake CROSS JOIN work_clock WHERE turn<next_turn")?
        .query_row([], |r| r.get::<_, i64>(0))
        .optional()?;
    match prior {
        Some(n) => Ok(active(db)?.0 as i64 > n),
        None => Ok(false),
    }
}

pub fn training_room(db: &Connection, idle: usize, queued: usize, refill: bool) -> Result<usize> {
    let review: bool = db
        .prepare_cached(
            "SELECT EXISTS(SELECT 1 FROM work_items WHERE queue='maintenance' AND state!='parked')",
        )?
        .query_row([], |r| r.get(0))?;
    let width = match (review, refill) {
        (true, true) => 0,
        (true, false) => 1,
        (false, _) => 8,
    };
    Ok(idle.saturating_mul(width).saturating_sub(queued))
}

/// Distinct prepared statements allow SQLite to use work_class for a
/// reservation and work_fifo for the fallback. Among check siblings only
/// the earliest birth can run.
pub fn next_ready(
    db: &Connection,
    turn: u64,
    review: bool,
    only_review: Option<&str>,
) -> Result<Option<String>> {
    let mut sql = String::from(
        "SELECT id FROM work_items w WHERE state='ready'
         AND NOT EXISTS(SELECT 1 FROM work_items other
                    WHERE other.execution=w.execution AND other.state='leased')
         AND (w.queue!='check' OR NOT EXISTS(
               SELECT 1 FROM work_items o WHERE o.execution=w.execution
                 AND o.queue='check' AND o.state='ready' AND o.born<w.born))",
    );
    let mut args = Vec::new();
    if review {
        if let Some(id) = only_review.filter(|s| !s.is_empty()) {
            sql.push_str(" AND w.id IN (SELECT work FROM review_runnable WHERE id=?)");
            args.push(id);
        } else {
            sql.push_str(
                " AND (w.queue!='maintenance' OR w.id IN (SELECT work FROM review_runnable))",
            );
        }
    }
    const ORDER: &str = " ORDER BY waiting,id LIMIT 1";
    if let Some(class) = reserved_queue(turn) {
        args.push(class);
        let reserved = db
            .prepare_cached(&format!("{sql} AND queue=?{ORDER}"))?
            .query_row(rusqlite::params_from_iter(&args), |r| r.get(0))
            .optional()?;
        if reserved.is_some() {
            return Ok(reserved);
        }
        args.pop();
    }
    sql.push_str(ORDER);
    db.prepare_cached(&sql)?
        .query_row(rusqlite::params_from_iter(args), |r| r.get(0))
        .optional()
}

// Comparison projection. It has no authority to claim work. Rebuild or
// invalidate touched IDs only after the enclosing publication commits.
#[cfg(feature = "pyo3")]
pub(crate) use projection::register;

#[cfg(feature = "pyo3")]
mod projection {
    use super::*;
    use crate::discovery::store::{sqlite_error, Store};
    use pyo3::{exceptions::PyValueError, prelude::*};
    use std::collections::{BTreeMap, BTreeSet};

    type Order = BTreeSet<(u64, String)>;
    struct Entry {
        queue: String,
        born: u64,
        waiting: u64,
        execution: Vec<u8>,
        leased: bool,
        review: Option<String>,
    }

    #[derive(Default)]
    #[pyclass]
    struct ReadyIndex {
        by_id: BTreeMap<String, Entry>,
        oldest: Order,
        classes: BTreeMap<String, Order>,
        checks: BTreeMap<Vec<u8>, Order>,
        held: BTreeSet<Vec<u8>>,
    }

    fn read(db: &Connection, ids: Option<&str>) -> Result<Vec<(String, Entry)>> {
        let review: bool = db
            .prepare_cached(
                "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE name='review_runnable')",
            )?
            .query_row([], |r| r.get(0))?;
        let (field, join) = if review {
            ("r.id", "LEFT JOIN review_runnable r ON r.work=w.id")
        } else {
            ("NULL", "")
        };
        let filter = if ids.is_some() {
            "AND w.id IN (SELECT value FROM json_each(?))"
        } else {
            ""
        };
        let mut statement = db.prepare_cached(&format!(
            "SELECT w.id,w.queue,w.born,w.waiting,w.execution,w.state='leased',{field}
             FROM work_items w {join} WHERE w.state!='parked' {filter}"
        ))?;
        let rows = statement.query_map(rusqlite::params_from_iter(ids), |r| {
            Ok((
                r.get(0)?,
                Entry {
                    queue: r.get(1)?,
                    born: r.get(2)?,
                    waiting: r.get(3)?,
                    execution: r.get(4)?,
                    leased: r.get(5)?,
                    review: r.get(6)?,
                },
            ))
        })?;
        rows.collect()
    }
    impl ReadyIndex {
        fn update(&mut self, store: &Store, touched: Option<Vec<String>>) -> PyResult<()> {
            let ids = touched
                .as_ref()
                .map(serde_json::to_string)
                .transpose()
                .map_err(|e| PyValueError::new_err(e.to_string()))?;
            let changes = store.with_db(|db| {
                if !db.is_autocommit() {
                    return Err(PyValueError::new_err("ready index requires committed rows"));
                }
                read(db, ids.as_deref()).map_err(sqlite_error)
            })?;
            for id in touched.into_iter().flatten() {
                let Some(e) = self.by_id.remove(&id) else {
                    continue;
                };
                if e.leased {
                    self.held.remove(&e.execution);
                    continue;
                }
                let key = (e.waiting, id);
                self.oldest.remove(&key);
                self.classes.get_mut(&e.queue).unwrap().remove(&key);
                if e.queue == "check" {
                    let siblings = self.checks.get_mut(&e.execution).unwrap();
                    siblings.remove(&(e.born, key.1));
                    if siblings.is_empty() {
                        self.checks.remove(&e.execution);
                    }
                }
            }
            for (id, e) in changes {
                if e.leased {
                    self.held.insert(e.execution.clone());
                } else {
                    self.oldest.insert((e.waiting, id.clone()));
                    self.classes
                        .entry(e.queue.clone())
                        .or_default()
                        .insert((e.waiting, id.clone()));
                    if e.queue == "check" {
                        self.checks
                            .entry(e.execution.clone())
                            .or_default()
                            .insert((e.born, id.clone()));
                    }
                }
                self.by_id.insert(id, e);
            }
            Ok(())
        }
    }

    #[pymethods]
    impl ReadyIndex {
        #[new]
        fn new(py: Python<'_>, store: &Store) -> PyResult<Self> {
            let mut index = Self::default();
            py.detach(|| index.update(store, None))?;
            Ok(index)
        }
        fn refresh(&mut self, py: Python<'_>, store: &Store, ids: Vec<String>) -> PyResult<()> {
            py.detach(|| self.update(store, Some(ids)))
        }
        fn select(&self, turn: u64, review: bool, only: Option<&str>) -> Option<String> {
            let first = |order: &Order| {
                order.iter().find_map(|(_, id)| {
                    let e = &self.by_id[id];
                    if self.held.contains(&e.execution)
                        || e.queue == "check" && self.checks[&e.execution].first()?.0 < e.born
                    {
                        return None;
                    }
                    if review {
                        match only.filter(|s| !s.is_empty()) {
                            Some(job) if e.review.as_deref() != Some(job) => return None,
                            None if e.queue == "maintenance" && e.review.is_none() => return None,
                            _ => (),
                        }
                    }
                    Some(id.clone())
                })
            };
            reserved_queue(turn)
                .and_then(|q| self.classes.get(q))
                .and_then(first)
                .or_else(|| first(&self.oldest))
        }
    }

    #[pyfunction]
    fn sql_ready(
        py: Python<'_>,
        store: &Store,
        turn: u64,
        review: bool,
        only: Option<&str>,
    ) -> PyResult<Option<String>> {
        py.detach(|| store.with_db(|db| next_ready(db, turn, review, only).map_err(sqlite_error)))
    }

    pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_class::<ReadyIndex>()?;
        m.add_function(wrap_pyfunction!(sql_ready, m)?)
    }
}
