//! The private work image has exactly one SQLite implementation, including
//! worker reads, typed seals and backup. No connection or statement crosses
//! the Python boundary. Remaining synchronous consumers see only owned rows.

use super::{learning::Gate, recovery};
use pyo3::{
    exceptions::{PyMemoryError, PyRuntimeError, PyTypeError, PyValueError},
    prelude::*,
    types::{PyBytes, PyDict, PyFloat, PyInt, PyString, PyTuple},
    IntoPyObjectExt,
};
use rusqlite::{
    limits::Limit,
    params_from_iter,
    trace::{TraceEvent, TraceEventCodes},
    types::Value,
    Connection, ErrorCode,
};
use std::{
    collections::{HashMap, VecDeque},
    path::PathBuf,
    sync::{Arc, Mutex},
    thread::{self, ThreadId},
};

pyo3::import_exception!(sqlite3, DatabaseError);
pyo3::import_exception!(sqlite3, IntegrityError);
pyo3::import_exception!(sqlite3, OperationalError);
pyo3::import_exception!(sqlite3, ProgrammingError);

pub(crate) fn sqlite_error(error: rusqlite::Error) -> PyErr {
    let message = error.to_string();
    // SQLite surfaces a scalar function's rejection as a generic SQL
    // error. Only explicit invalid data permits checkpoint fallback.
    if message == super::active::INVALID {
        return PyValueError::new_err(message);
    }
    match error.sqlite_error_code() {
        Some(ErrorCode::OutOfMemory) => PyMemoryError::new_err(message),
        Some(ErrorCode::ConstraintViolation | ErrorCode::TypeMismatch) => {
            IntegrityError::new_err(message)
        }
        Some(ErrorCode::DatabaseCorrupt | ErrorCode::NotADatabase) => {
            DatabaseError::new_err(message)
        }
        Some(ErrorCode::ApiMisuse | ErrorCode::ParameterOutOfRange) => {
            ProgrammingError::new_err(message)
        }
        _ => OperationalError::new_err(message),
    }
}

fn parameter(v: &Bound<'_, PyAny>) -> PyResult<Value> {
    Ok(if v.is_none() {
        Value::Null
    } else if let Ok(s) = v.cast::<PyString>() {
        Value::Text(s.to_str()?.to_owned())
    } else if let Ok(b) = v.cast::<PyBytes>() {
        Value::Blob(b.as_bytes().to_owned())
    } else if let Ok(n) = v.cast::<PyInt>() {
        Value::Integer(n.extract()?)
    } else if let Ok(n) = v.cast::<PyFloat>() {
        Value::Real(n.value())
    } else {
        return Err(PyTypeError::new_err("unsupported work database parameter"));
    })
}

enum Arguments {
    Sequence(Vec<Value>),
    Named(HashMap<String, Value>),
}

impl Arguments {
    fn read(values: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(mapping) = values.cast::<PyDict>() {
            Ok(Self::Named(
                mapping
                    .iter()
                    .map(|(key, value)| Ok((key.extract()?, parameter(&value)?)))
                    .collect::<PyResult<_>>()?,
            ))
        } else {
            Ok(Self::Sequence(
                values
                    .try_iter()?
                    .map(|value| parameter(&value?))
                    .collect::<PyResult<_>>()?,
            ))
        }
    }

    fn ordered(self, stmt: &rusqlite::Statement<'_>) -> PyResult<Vec<Value>> {
        match self {
            Self::Sequence(values) => Ok(values),
            Self::Named(mut values) => (1..=stmt.parameter_count())
                .map(|i| {
                    stmt.parameter_name(i)
                        .and_then(|s| s.get(1..))
                        .and_then(|name| values.remove(name))
                        .ok_or_else(|| ProgrammingError::new_err("missing work database parameter"))
                })
                .collect(),
        }
    }
}

pub(super) type Row = Vec<Value>;

pub(super) fn python_row(py: Python<'_>, row: Row) -> PyResult<Py<PyTuple>> {
    let cells: PyResult<Vec<_>> = row
        .into_iter()
        .map(|cell| match cell {
            Value::Null => Ok(py.None()),
            Value::Integer(i) => i.into_py_any(py),
            Value::Real(r) => r.into_py_any(py),
            Value::Text(s) => s.into_py_any(py),
            Value::Blob(b) => Ok(PyBytes::new(py, &b).into_any().unbind()),
        })
        .collect();
    Ok(PyTuple::new(py, cells?)?.unbind())
}

pub(super) fn read_row(row: &rusqlite::Row<'_>) -> rusqlite::Result<Row> {
    (0..row.as_ref().column_count())
        .map(|i| row.get(i))
        .collect()
}

// A Python loop can issue writes on the very same connection. Complete the
// read at its original transaction boundary. Keep only a bounded prefix in
// memory. A private auto-deleting temporary database holds any overflow,
// with NONE affinity so even BLOB values in TEXT columns survive verbatim.
#[derive(Default)]
struct Results {
    rows: VecDeque<Row>,
    overflow: Option<Connection>,
    through: i64,
}

const WINDOW: usize = 1 << 20;

fn row_bytes(row: &Row) -> usize {
    row.iter()
        .map(|v| {
            std::mem::size_of::<Value>()
                + match v {
                    Value::Text(s) => s.len(),
                    Value::Blob(b) => b.len(),
                    _ => 0,
                }
        })
        .sum()
}

impl Results {
    fn collect(mut source: rusqlite::Rows<'_>) -> rusqlite::Result<Self> {
        let mut result = Self::default();
        let mut bytes = 0;
        while let Some(row) = source.next()? {
            let row = read_row(row)?;
            let size = row_bytes(&row);
            bytes += size;
            if bytes <= WINDOW || result.rows.is_empty() {
                result.rows.push_back(row);
                continue;
            }
            // Never expose a partially collected result. Commits only
            // bound dirty pages on this private throwaway connection.
            let temp = Connection::open("")?;
            let names: Vec<_> = (0..row.len()).map(|i| format!("c{i}")).collect();
            temp.execute_batch(&format!(
                "PRAGMA cache_size=-2048; CREATE TABLE spool({}); BEGIN",
                names.join(",")
            ))?;
            let args = vec!["?"; row.len()].join(",");
            {
                let mut insert = temp.prepare(&format!("INSERT INTO spool VALUES({args})"))?;
                insert.execute(params_from_iter(&row))?;
                let mut pending = size;
                while let Some(next) = source.next()? {
                    if pending >= WINDOW {
                        temp.execute_batch("COMMIT; BEGIN")?;
                        pending = 0;
                    }
                    let values = read_row(next)?;
                    pending += row_bytes(&values);
                    insert.execute(params_from_iter(values))?;
                }
            }
            temp.execute_batch("COMMIT")?;
            result.overflow = Some(temp);
            break;
        }
        Ok(result)
    }

    fn next(&mut self) -> rusqlite::Result<Option<Row>> {
        if self.rows.is_empty() {
            if let Some(db) = &self.overflow {
                let mut select = db
                    .prepare_cached("SELECT * FROM spool WHERE rowid>? ORDER BY rowid LIMIT 512")?;
                let mut rows = select.query([self.through])?;
                let mut bytes = 0;
                while bytes < WINDOW {
                    let Some(next) = rows.next()? else { break };
                    let row = read_row(next)?;
                    bytes += row_bytes(&row);
                    self.rows.push_back(row);
                    self.through += 1;
                }
            }
            if self.rows.is_empty() {
                self.overflow = None;
            }
        }
        Ok(self.rows.pop_front())
    }
}

#[pyclass]
struct Cursor {
    data: Mutex<Results>,
    #[pyo3(get)]
    rowcount: i64,
}

#[pymethods]
impl Cursor {
    fn __iter__(slf: PyRef<'_, Self>) -> PyRef<'_, Self> {
        slf
    }

    fn __next__(&self, py: Python<'_>) -> PyResult<Option<Py<PyTuple>>> {
        self.fetchone(py)
    }

    fn fetchone(&self, py: Python<'_>) -> PyResult<Option<Py<PyTuple>>> {
        let mut result = self.data.lock().unwrap();
        let row = if result.rows.is_empty() && result.overflow.is_some() {
            drop(result);
            py.detach(|| self.data.lock().unwrap().next())
                .map_err(sqlite_error)?
        } else {
            result.rows.pop_front()
        };
        row.map(|r| python_row(py, r)).transpose()
    }

    #[pyo3(signature = (size=1))]
    fn fetchmany(&self, py: Python<'_>, size: usize) -> PyResult<Vec<Py<PyTuple>>> {
        let mut rows = Vec::new();
        while rows.len() < size {
            let Some(row) = self.fetchone(py)? else { break };
            rows.push(row);
        }
        Ok(rows)
    }

    fn fetchall(&self, py: Python<'_>) -> PyResult<Vec<Py<PyTuple>>> {
        self.fetchmany(py, usize::MAX)
    }
}

/// Only content receipts move between the writer and a standalone
/// checkpoint reader. Neither the SQLite connection nor its callbacks do.
#[pyclass(frozen)]
#[derive(Default)]
pub(crate) struct SelectorReceipts(Mutex<super::active::OfferChecks>);

#[pymethods]
impl SelectorReceipts {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn capacity(&self) -> (usize, usize) {
        self.0.lock().unwrap().capacity()
    }
}

#[pyclass(frozen)]
pub(crate) struct Store {
    db: Mutex<Option<Connection>>,
    owner: ThreadId,
    destination: Mutex<Option<PathBuf>>,
    frozen: Mutex<Option<recovery::Freeze>>,
    offer_checks: Arc<Mutex<super::active::OfferChecks>>,
    trace_log: Arc<Mutex<Vec<String>>>,
    pub(crate) learning: Gate,
}

impl Store {
    fn check_thread(&self) -> PyResult<()> {
        if thread::current().id() != self.owner {
            return Err(ProgrammingError::new_err(
                "work database belongs to another thread",
            ));
        }
        Ok(())
    }

    fn with_connection<T>(&self, f: impl FnOnce(&Connection) -> PyResult<T>) -> PyResult<T> {
        self.check_thread()?;
        let guard = self.db.lock().unwrap();
        f(guard
            .as_ref()
            .ok_or_else(|| ProgrammingError::new_err("closed work database"))?)
    }

    fn require_unfrozen(&self) -> PyResult<()> {
        if self.frozen.lock().unwrap().is_some() {
            return Err(PyRuntimeError::new_err(
                "publication is frozen for checkpoint",
            ));
        }
        Ok(())
    }

    pub(crate) fn with_model_db<T>(
        &self,
        f: impl FnOnce(&Connection) -> PyResult<T>,
    ) -> PyResult<T> {
        self.require_unfrozen()?;
        self.with_connection(f)
    }

    pub(crate) fn with_db<T>(&self, f: impl FnOnce(&Connection) -> PyResult<T>) -> PyResult<T> {
        self.learning.ready()?;
        self.with_model_db(f)
    }
}

#[pymethods]
impl Store {
    #[new]
    #[pyo3(signature = (path, *, readonly=false, immutable=false, restore=false))]
    fn new(
        py: Python<'_>,
        path: PathBuf,
        readonly: bool,
        immutable: bool,
        restore: bool,
    ) -> PyResult<Self> {
        if immutable && !readonly {
            return Err(PyValueError::new_err(
                "immutable work images must be read-only",
            ));
        }
        if restore && readonly {
            return Err(PyValueError::new_err("cannot restore a read-only database"));
        }
        let db = py.detach(|| -> PyResult<_> {
            let db = if restore {
                // No reads, sidecar creation or journal replay on an untrusted tail.
                Connection::open_in_memory().map_err(sqlite_error)?
            } else if readonly {
                recovery::open_reader(&path, immutable)?
            } else {
                return recovery::open_writer(&path);
            };
            db.set_prepared_statement_cache_capacity(256);
            db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON;")
                .map_err(sqlite_error)?;
            Ok(db)
        })?;
        let offer_checks = Arc::default();
        super::active::register(&db, Arc::clone(&offer_checks)).map_err(sqlite_error)?;
        Ok(Self {
            db: Mutex::new(Some(db)),
            owner: thread::current().id(),
            destination: Mutex::new(restore.then_some(path)),
            frozen: Mutex::default(),
            offer_checks,
            trace_log: Arc::default(),
            learning: Gate::default(),
        })
    }

    #[getter]
    fn in_transaction(&self) -> PyResult<bool> {
        self.with_model_db(|db| Ok(!db.is_autocommit()))
    }

    fn getlimit(&self, category: i32) -> PyResult<i32> {
        let variables = Limit::SQLITE_LIMIT_VARIABLE_NUMBER;
        if category != variables as i32 {
            return Err(PyValueError::new_err("unsupported work database limit"));
        }
        self.with_db(|db| db.limit(variables).map_err(sqlite_error))
    }

    // Observe statements issued by both Rust and Python, without expanding
    // bound values. With tracing off, ordinary queries touch no log or lock.
    fn trace(&self, enabled: bool) -> PyResult<Vec<String>> {
        self.check_thread()?;
        self.require_unfrozen()?;
        self.learning.ready()?;
        let mut guard = self.db.lock().unwrap();
        let db = guard
            .as_mut()
            .ok_or_else(|| ProgrammingError::new_err("closed work database"))?;
        if enabled {
            let log = Arc::clone(&self.trace_log);
            db.trace_v2(
                TraceEventCodes::SQLITE_TRACE_STMT,
                Some(move |event: TraceEvent<'_>| {
                    if let TraceEvent::Stmt(_, sql) = event {
                        log.lock().unwrap().push(sql.to_owned());
                    }
                }),
            )
        } else {
            db.trace_v2(TraceEventCodes::empty(), None::<fn(TraceEvent<'_>)>)
        }
        .map_err(sqlite_error)?;
        Ok(std::mem::take(&mut *self.trace_log.lock().unwrap()))
    }

    #[pyo3(signature = (sql, args=None))]
    fn execute(
        &self,
        py: Python<'_>,
        sql: &str,
        args: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Cursor> {
        let values = args
            .map(Arguments::read)
            .transpose()?
            .unwrap_or_else(|| Arguments::Sequence(vec![]));
        py.detach(|| {
            self.with_db(|db| {
                let mut query = db.prepare_cached(sql).map_err(sqlite_error)?;
                let values = values.ordered(&query)?;
                if query.column_count() == 0 {
                    let changed = query
                        .execute(params_from_iter(values))
                        .map_err(sqlite_error)?;
                    Ok(Cursor {
                        data: Mutex::default(),
                        rowcount: changed as i64,
                    })
                } else {
                    let result = query
                        .query(params_from_iter(values))
                        .map_err(sqlite_error)?;
                    let data = Results::collect(result).map_err(sqlite_error)?;
                    Ok(Cursor {
                        data: Mutex::new(data),
                        rowcount: -1,
                    })
                }
            })
        })
    }

    fn executemany(&self, py: Python<'_>, sql: &str, args: &Bound<'_, PyAny>) -> PyResult<Cursor> {
        let mut rows = args.try_iter()?;
        let mut rowcount = 0;
        loop {
            // Never enter Python while the database is borrowed.
            let batch: Vec<_> = rows
                .by_ref()
                .take(128)
                .map(|row| Arguments::read(&row?))
                .collect::<PyResult<_>>()?;
            if batch.is_empty() {
                break;
            }
            rowcount += py.detach(|| {
                self.with_db(|db| {
                    let mut stmt = db.prepare_cached(sql).map_err(sqlite_error)?;
                    let mut changed = 0;
                    for row in batch {
                        let row = row.ordered(&stmt)?;
                        changed +=
                            stmt.execute(params_from_iter(row)).map_err(sqlite_error)? as i64;
                    }
                    Ok(changed)
                })
            })?;
        }
        Ok(Cursor {
            data: Mutex::default(),
            rowcount,
        })
    }

    fn executescript(&self, py: Python<'_>, sql: &str) -> PyResult<()> {
        py.detach(|| self.with_db(|db| db.execute_batch(sql).map_err(sqlite_error)))
    }

    // Stream typed rows straight into the delta instead of staging every
    // SQLite value in a generic cursor before copying it into a Python list.
    fn changed_keys(&self, py: Python<'_>, since: i64) -> PyResult<Vec<(String, String)>> {
        py.detach(|| {
            self.with_db(|db| {
                let mut statement = db
                    .prepare_cached(
                        "SELECT DISTINCT v.entry,e.structure
                FROM membership_events m CROSS JOIN recipient_verdicts v ON v.id=m.verdict
                CROSS JOIN fitted_evaluations e ON e.id=v.evaluation
                WHERE m.generation>? AND m.kind!='repeat' ORDER BY v.entry,e.structure",
                    )
                    .map_err(sqlite_error)?;
                let rows = statement
                    .query_map([since], |row| Ok((row.get(0)?, row.get(1)?)))
                    .map_err(sqlite_error)?;
                rows.collect::<rusqlite::Result<_>>().map_err(sqlite_error)
            })
        })
    }

    fn publication_inputs(&self, py: Python<'_>) -> PyResult<[String; 4]> {
        py.detach(|| {
            self.with_db(|db| crate::training_seal::publication_inputs(db).map_err(sqlite_error))
        })
    }

    fn checkpoint_evidence(
        &self,
        py: Python<'_>,
        mut parts: crate::training_seal::EvidenceParts,
        receipts: &SelectorReceipts,
    ) -> PyResult<(String, crate::training_seal::EvidenceParts, [u64; 2])> {
        py.detach(|| {
            self.with_db(|db| {
                let mut saved = receipts.0.lock().unwrap();
                saved.begin();
                // Only this thread can execute statements on this Store.
                // Return the receipts even if the SQL scan rejects a row.
                std::mem::swap(&mut *self.offer_checks.lock().unwrap(), &mut *saved);
                let root = crate::training_seal::current_seal(db, "evidence", &mut parts);
                std::mem::swap(&mut *self.offer_checks.lock().unwrap(), &mut *saved);
                let counts = saved.finish();
                Ok((root?, parts, counts))
            })
        })
    }

    fn verified_membership(&self, py: Python<'_>) -> PyResult<String> {
        py.detach(|| self.with_db(crate::training_seal::verified_membership))
    }

    fn template_commitment(
        &self,
        py: Python<'_>,
        period: &str,
        generation: i64,
        seed: bool,
    ) -> PyResult<super::variety::Commitment> {
        py.detach(|| {
            self.with_db(|db| {
                super::variety::commitment(db, period, generation, seed, false).map(|r| r.0)
            })
        })
    }

    fn template_census(
        &self,
        py: Python<'_>,
        period: &str,
        generation: i64,
        seed: bool,
    ) -> PyResult<(super::variety::Commitment, (u64, u64))> {
        py.detach(|| {
            self.with_db(|db| super::variety::commitment(db, period, generation, seed, true))
        })
    }

    fn compact_publication(&self) -> PyResult<bool> {
        self.with_db(|db| super::active::enabled(db).map_err(sqlite_error))
    }

    fn publication_tables(&self) -> PyResult<(&'static str, &'static str, &'static str)> {
        self.with_db(|db| super::active::tables(db).map_err(sqlite_error))
    }

    fn initialize_work(&self, py: Python<'_>) -> PyResult<()> {
        py.detach(|| self.with_db(recovery::initialize_work))
    }

    #[pyo3(signature = (*, bound=false))]
    fn proposal_link(&self, py: Python<'_>, bound: bool) -> PyResult<String> {
        let verdict = if bound { "+:verdict" } else { "v.id" };
        py.detach(|| {
            self.with_db(|db| {
                super::membership::proposal_link(
                    db,
                    "(SELECT solver FROM origin_summary WHERE proposal=p.id)",
                    verdict,
                )
                .map_err(Into::into)
            })
        })
    }

    /// Always verify both layers. Report the SQLite share of the total ledger time.
    fn verify_ledger(&self, py: Python<'_>) -> PyResult<u64> {
        py.detach(|| self.with_db(recovery::verify_ledger))
    }

    #[pyo3(signature=(generation, version, *, defer_integrity=false))]
    fn freeze(
        &self,
        py: Python<'_>,
        generation: u64,
        version: Option<i64>,
        defer_integrity: bool,
    ) -> PyResult<u64> {
        py.detach(|| {
            self.with_db(|db| {
                let paused = recovery::Freeze::begin(db, generation, version, defer_integrity)?;
                let token = paused.ticket;
                *self.frozen.lock().unwrap() = Some(paused);
                Ok(token)
            })
        })
    }

    fn thaw(&self, token: u64) -> PyResult<()> {
        self.check_thread()?;
        let mut guard = self.frozen.lock().unwrap();
        if guard.as_ref().map(|cut| cut.ticket) != Some(token) {
            return Err(PyRuntimeError::new_err("stale frozen checkpoint"));
        }
        *guard = None;
        Ok(())
    }

    fn prepare_marker(
        &self,
        py: Python<'_>,
        token: u64,
        path: PathBuf,
        data: Vec<u8>,
    ) -> PyResult<String> {
        self.learning.ready()?;
        py.detach(|| {
            self.with_connection(|db| {
                let mut guard = self.frozen.lock().unwrap();
                let paused = guard
                    .as_mut()
                    .ok_or_else(|| PyRuntimeError::new_err("checkpoint is not frozen"))?;
                paused.prepare(db, token, &path, &data)
            })
        })
    }

    #[pyo3(signature=(path, token=None))]
    fn backup_to(&self, py: Python<'_>, path: PathBuf, token: Option<u64>) -> PyResult<()> {
        self.learning.ready()?;
        py.detach(|| {
            self.with_connection(|db| {
                let guard = self.frozen.lock().unwrap();
                match (&*guard, token) {
                    (Some(paused), Some(key)) => paused.check(db, key)?,
                    (None, None) => (),
                    _ => return Err(PyRuntimeError::new_err("stale frozen checkpoint")),
                }
                recovery::backup(db, &path)
            })
        })
    }

    #[pyo3(signature=(source, *, consolidate=false))]
    fn restore_from(&self, py: Python<'_>, source: &Store, consolidate: bool) -> PyResult<()> {
        self.require_unfrozen()?;
        self.check_thread()?;
        self.learning.ready()?;
        py.detach(|| {
            let mut guard = self.db.lock().unwrap();
            let dest = guard
                .as_mut()
                .ok_or_else(|| ProgrammingError::new_err("closed work database"))?;
            if std::ptr::eq(self, source) {
                return Err(PyValueError::new_err("restore source equals destination"));
            }
            let mut pending = self.destination.lock().unwrap();
            source.with_db(|db| {
                recovery::require_layout(db)?;
                if let Some(path) = pending.as_ref() {
                    let installed = recovery::install(db, path, consolidate)?;
                    super::active::register(&installed, Arc::clone(&self.offer_checks))
                        .map_err(sqlite_error)?;
                    *dest = installed;
                    *pending = None;
                    Ok(())
                } else if consolidate {
                    Err(PyValueError::new_err(
                        "consolidation requires a new private work image",
                    ))
                } else {
                    recovery::restore(dest, db)
                }
            })
        })
    }

    fn close(&self, py: Python<'_>) -> PyResult<()> {
        self.check_thread()?;
        py.detach(|| {
            if let Some(db) = self.db.lock().unwrap().take() {
                db.close().map_err(|(_, error)| sqlite_error(error))?;
            }
            Ok(())
        })
    }
}
