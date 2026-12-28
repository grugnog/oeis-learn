//! Source-side owner of a single ordered format-6 scan. Only a durable
//! destination commit advances the restart point. A source cursor is ephemeral.
pub(super) mod checks;
pub(super) mod chunk;
pub(super) mod current;
mod legacy;
pub(super) mod publish;
pub(super) mod templates;

use super::store::{python_row, sqlite_error, Store};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyTuple};

#[pyclass]
pub struct MigrationReader {
    db: Py<Store>,
    head: i64,
    revision: String,
    order: String,
    cursor: legacy::Cursor,
    cancelled: bool,
}

type Page = (Vec<Py<PyTuple>>, Vec<Py<PyTuple>>);

#[pymethods]
impl MigrationReader {
    #[new]
    fn new(db: Py<Store>, head: i64, revision: String, order: String) -> PyResult<Self> {
        db.get().with_db(|conn| {
            if !conn.is_readonly("main").map_err(sqlite_error)?
                || conn
                    .query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
                    .map_err(sqlite_error)?
                    != 6
                || conn
                    .query_row("SELECT max(id) FROM generations", [], |r| {
                        r.get::<_, i64>(0)
                    })
                    .map_err(sqlite_error)?
                    != head
                || conn
                    .query_row("SELECT value FROM info WHERE key='revision'", [], |r| {
                        r.get::<_, String>(0)
                    })
                    .map_err(sqlite_error)?
                    != revision
            {
                return Err(PyValueError::new_err("wrong stopped source"));
            }
            Ok(())
        })?;
        Ok(Self {
            db,
            head,
            revision,
            order,
            cursor: legacy::Cursor::default(),
            cancelled: false,
        })
    }

    fn skip(&mut self, py: Python<'_>, committed: &Store, count: usize) -> PyResult<usize> {
        let source = self.db.get();
        if self.cancelled
            || self.cursor.seen != 0
            || self.cursor.done
            || std::ptr::eq(source, committed)
        {
            return Err(PyValueError::new_err("invalid migration restart cursor"));
        }
        let mut cursor = legacy::Cursor::default();
        py.detach(|| {
            source.with_db(|old| committed.with_db(|cut| cursor.skip(old, cut, self.head, count)))
        })?;
        self.cursor = cursor;
        Ok(self.cursor.representatives)
    }

    fn advance(&mut self, py: Python<'_>, rows: usize, budget: usize) -> PyResult<Page> {
        if self.cancelled || rows == 0 || budget == 0 {
            return Err(PyValueError::new_err(
                "cancelled or empty source page budget",
            ));
        }
        let mut next = self.cursor.clone();
        let (events, objects) = py.detach(|| {
            self.db
                .get()
                .with_db(|conn| next.advance(conn, self.head, &self.revision, rows, budget))
        })?;
        let page = (
            events
                .into_iter()
                .map(|r| python_row(py, r))
                .collect::<PyResult<_>>()?,
            objects
                .into_iter()
                .map(|r| python_row(py, r))
                .collect::<PyResult<_>>()?,
        );
        self.cursor = next;
        Ok(page)
    }

    fn cancel(&mut self) -> PyResult<()> {
        self.db.get().with_db(|_| Ok(()))?;
        self.cancelled = true;
        Ok(())
    }

    fn finish(&self) -> PyResult<(usize, usize)> {
        self.db.get().with_db(|conn| {
            if self.cancelled || !self.cursor.done {
                return Err(PyValueError::new_err("incomplete source scan"));
            }
            let count: usize = conn
                .query_row("SELECT count(*) FROM clean_events", [], |r| r.get(0))
                .map_err(sqlite_error)?;
            if self.cursor.order != self.order || count != self.cursor.seen {
                return Err(PyValueError::new_err("changed admission order or count"));
            }
            Ok((count, self.cursor.representatives))
        })
    }
}
