//! At most one unacknowledged delivery crosses the learner boundary.
//! Dropping a page halfway leaves its last offered member on the queue.
use super::store::{sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
use rusqlite::{Connection, OptionalExtension};
use std::sync::Arc;

// Keep readiness, delivery and acknowledgment pinned to the same indexed
// head. A missing delta blocks the whole prefix, including a ready successor.
macro_rules! head {
    ($columns:literal) => {
        concat!("SELECT ", $columns, " FROM visible_order
                 ORDER BY (work IS NOT NULL OR born IS NOT NULL),coalesce(slot,seq),seq LIMIT 1")
    };
}

struct Pending {
    seq: i64,
    work: Option<String>,
    request: Vec<u8>,
    delta: Vec<u8>,
}

impl Pending {
    fn head(db: &Connection) -> rusqlite::Result<Option<Self>> {
        let mut select = db.prepare_cached(head!("seq,work,request,delta"))?;
        let mut rows = select.query([])?;
        let Some(row) = rows.next()? else {
            return Ok(None);
        };
        let Some(delta) = row.get(3)? else {
            return Ok(None);
        };
        Ok(Some(Self {
            seq: row.get(0)?,
            work: row.get(1)?,
            request: row.get(2)?,
            delta,
        }))
    }

    fn acknowledge(&self, db: &Connection) -> PyResult<()> {
        super::ledger::atomic(db, || {
            let deleted = db
                .prepare_cached(concat!(
                    "DELETE FROM visible_order WHERE seq=? AND work IS ? AND request=? AND delta=? AND seq=(",
                    head!("seq"), ")"
                ))?
                .execute((self.seq, &self.work, &self.request, &self.delta))?;
            if deleted != 1 || db.prepare_cached(
                "DELETE FROM continuation_checks WHERE kind=5 AND key=? AND part=0",
            )?.execute([self.seq])? != 1 {
                return Err(rusqlite::Error::QueryReturnedNoRows);
            }
            Ok(())
        }).map_err(|e| match e {
            rusqlite::Error::QueryReturnedNoRows => PyValueError::new_err("stale visible delivery prefix"),
            _ => sqlite_error(e),
        })
    }
}

#[pyclass]
struct DeliveryPage {
    writer: Arc<()>,
    remaining: usize,
    pending: Option<Pending>,
}

#[pymethods]
impl DeliveryPage {
    fn next<'py>(
        &mut self,
        py: Python<'py>,
        store: &Store,
    ) -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
        if !Arc::ptr_eq(&store.learning.writer, &self.writer) {
            return Err(PyValueError::new_err("wrong writer for visible delivery"));
        }
        py.detach(|| {
            store.with_db(|db| {
                if let Some(row) = self.pending.as_ref() {
                    row.acknowledge(db)?;
                    self.pending = None;
                }
                if self.remaining != 0 {
                    self.pending = Pending::head(db).map_err(sqlite_error)?;
                    self.remaining = if self.pending.is_some() {
                        self.remaining - 1
                    } else {
                        0
                    };
                }
                Ok(())
            })
        })?;
        Ok(self
            .pending
            .as_ref()
            .map(|p| (PyBytes::new(py, &p.request), PyBytes::new(py, &p.delta))))
    }
}

#[pyfunction]
fn delivery_page(store: &Store, limit: usize) -> DeliveryPage {
    DeliveryPage {
        writer: store.learning.writer.clone(),
        remaining: limit.min(64),
        pending: None,
    }
}

#[pyfunction]
fn feedback_ready(py: Python<'_>, store: &Store) -> PyResult<bool> {
    py.detach(|| {
        store.with_db(|db| {
            db.prepare_cached(head!("delta IS NOT NULL"))
                .map_err(sqlite_error)?
                .query_row([], |r| r.get(0))
                .optional()
                .map(|ready| ready.unwrap_or(false))
                .map_err(sqlite_error)
        })
    })
}

pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<DeliveryPage>()?;
    m.add_function(wrap_pyfunction!(feedback_ready, m)?)?;
    m.add_function(wrap_pyfunction!(delivery_page, m)?)?;
    Ok(())
}
