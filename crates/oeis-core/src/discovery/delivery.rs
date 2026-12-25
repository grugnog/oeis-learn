//! At most one unacknowledged delivery crosses the learner boundary.
//! Dropping a page halfway leaves its last offered member on the queue.
use super::store::{sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
use rusqlite::{Connection, OptionalExtension};
use std::sync::Arc;

#[derive(Clone, Copy)]
enum Queue {
    Legacy,
    Current,
}

struct Pending {
    queue: Queue,
    seq: i64,
    request: Vec<u8>,
    delta: Vec<u8>,
}

impl Pending {
    fn head(db: &Connection) -> rusqlite::Result<Option<Self>> {
        for (queue, sql) in [
            (Queue::Legacy, "SELECT seq,request,delta FROM visible_delivery ORDER BY seq LIMIT 1"),
            (Queue::Current, "SELECT seq,request,delta FROM visible_order ORDER BY coalesce(slot,seq),seq LIMIT 1"),
        ] {
            let mut select=db.prepare_cached(sql)?;
            let mut rows=select.query([])?;
            if let Some(row)=rows.next()? {
                let Some(delta)=row.get::<_,Option<Vec<u8>>>(2)? else { return Ok(None); };
                return Ok(Some(Self { queue,seq:row.get(0)?,request:row.get(1)?,delta }));
            }
        }
        Ok(None)
    }

    fn acknowledge(&self, db: &Connection) -> PyResult<()> {
        let sql = match self.queue {
            Queue::Legacy => {
                "DELETE FROM visible_delivery WHERE seq=? AND request=? AND delta=?
                AND seq=(SELECT min(seq) FROM visible_delivery)"
            }
            Queue::Current => {
                "DELETE FROM visible_order WHERE seq=? AND request=? AND delta=?
                AND seq=(SELECT seq FROM visible_order ORDER BY coalesce(slot,seq),seq LIMIT 1)
                AND NOT EXISTS(SELECT 1 FROM visible_delivery)"
            }
        };
        let deleted = db
            .prepare_cached(sql)
            .map_err(sqlite_error)?
            .execute((self.seq, &self.request, &self.delta))
            .map_err(sqlite_error)?;
        if deleted != 1 {
            return Err(PyValueError::new_err("stale visible delivery prefix"));
        }
        Ok(())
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
            for sql in ["SELECT delta IS NOT NULL FROM visible_delivery ORDER BY seq LIMIT 1",
            "SELECT delta IS NOT NULL FROM visible_order ORDER BY coalesce(slot,seq),seq LIMIT 1"] {
            if let Some(ready) = db.prepare_cached(sql).map_err(sqlite_error)?
                .query_row([],|r| r.get(0)).optional().map_err(sqlite_error)? {
                return Ok(ready);
            }
        }
            Ok(false)
        })
    })
}

pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<DeliveryPage>()?;
    m.add_function(wrap_pyfunction!(feedback_ready, m)?)?;
    m.add_function(wrap_pyfunction!(delivery_page, m)?)?;
    Ok(())
}
