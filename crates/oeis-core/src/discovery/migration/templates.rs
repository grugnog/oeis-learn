//! A private migration cursor. Nothing about this order is a reporting
//! promise. The existing learner commitment and optional seed are verified
//! independently on the authenticated source before this transfer starts.
use super::{sqlite_error, Store};
use crate::{
    discovery::variety::{canonical, Exact},
    training_seal::hash_cell,
};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{
    params,
    types::{Value, ValueRef},
    Connection,
};
use sha2::{Digest, Sha256};

const MAX_ROWS: usize = 8192;
const MAX_BYTES: usize = 8 << 20;
pub(super) type Summary = (u64, Vec<u8>);

#[derive(Default)]
struct Sum {
    count: u64,
    total: [u64; 5],
}

impl Sum {
    // SQLite sorts text before BLOBs. Compact hex keys become BLOBs, so
    // source and destination orders differ. Bind the typed, normalized
    // identity and its source generation. The destination PK rejects repeats.
    fn add(&mut self, period: &str, key: ValueRef<'_>, generation: i64) {
        let mut hash = Sha256::new();
        hash.update(b"template-transfer/v1");
        hash_cell(&mut hash, ValueRef::Text(period.as_bytes()));
        hash_cell(&mut hash, key);
        hash_cell(&mut hash, ValueRef::Integer(generation));
        let mut carry = 0u128;
        for (word, chunk) in self
            .total
            .iter_mut()
            .rev()
            .zip(hash.finalize().rchunks_exact(8))
        {
            let sum = u128::from(*word)
                + u128::from(u64::from_be_bytes(chunk.try_into().unwrap()))
                + carry;
            *word = sum as u64;
            carry = sum >> 64;
        }
        self.total[0] += carry as u64;
        self.count += 1;
    }

    fn summary(&self) -> Summary {
        (
            self.count,
            self.total.into_iter().flat_map(u64::to_be_bytes).collect(),
        )
    }
}

enum Cursor {
    // A dense or sparse rowid archive can include malformed duplicate keys.
    // Advance by physical occurrence to ensure even those duplicates reach
    // the unique constraint, including across a durable range boundary.
    Row(Option<i64>),
    Exact(Option<(String, String)>),
    Compact(i64, Value),
}

impl Cursor {
    fn query(&self) -> (&'static str, Value, Value) {
        match self {
            Self::Row(after) => ("SELECT rowid,digest,period,generation FROM proposal_templates
                WHERE rowid>=?1 AND generation<=?3 ORDER BY rowid LIMIT ?4",
                Value::Integer(after.map_or(i64::MIN, |n| n.saturating_add(1))), Value::Null),
            Self::Exact(None) => ("SELECT period,digest,period,generation FROM proposal_templates
                WHERE generation<=?3 ORDER BY period,digest LIMIT ?4", Value::Null, Value::Null),
            Self::Exact(Some((period, key))) => ("SELECT period,digest,period,generation FROM proposal_templates
                WHERE (period,digest)>(?1,?2) AND generation<=?3 ORDER BY period,digest LIMIT ?4",
                Value::Text(period.clone()), Value::Text(key.clone())),
            Self::Compact(period, key) => ("SELECT k.period,k.key,p.name,k.source_generation
                FROM template_keys k LEFT JOIN template_periods p ON p.id=k.period
                WHERE (k.period,k.key)>(?1,?2) AND k.generation<=?3 ORDER BY k.period,k.key LIMIT ?4",
                Value::Integer(*period), key.clone()),
        }
    }
}

fn invalid() -> PyErr {
    PyValueError::new_err("invalid historical template")
}

#[pyclass]
pub struct TemplateRanges {
    source: Py<Store>,
    generation: i64,
    cursor: Cursor,
    rows: Vec<(String, Value, i64)>,
    sum: Sum,
}

#[pymethods]
impl TemplateRanges {
    #[new]
    fn new(source: Py<Store>, generation: i64) -> PyResult<Self> {
        let cursor = source.get().with_db(|db| {
            if db
                .table_exists(Some("main"), "template_keys")
                .map_err(sqlite_error)?
            {
                // INTEGER sorts before both allowed key classes. Include
                // even a period at the smallest signed SQLite rowid.
                Ok(Cursor::Compact(i64::MIN, Value::Integer(0)))
            } else if db
                .query_row(
                    "SELECT wr FROM pragma_table_list WHERE schema='main'
                AND name='proposal_templates'",
                    [],
                    |r| r.get::<_, bool>(0),
                )
                .map_err(sqlite_error)?
            {
                Ok(Cursor::Exact(None))
            } else {
                Ok(Cursor::Row(None))
            }
        })?;
        Ok(Self {
            source,
            generation,
            cursor,
            rows: Vec::new(),
            sum: Sum::default(),
        })
    }

    fn read(&mut self, py: Python<'_>, limit: usize) -> PyResult<(usize, usize)> {
        if !(1..=MAX_ROWS).contains(&limit) {
            return Err(invalid());
        }
        self.rows.clear();
        if matches!(self.cursor, Cursor::Row(Some(i64::MAX))) {
            return Ok((0, 0));
        }
        py.detach(|| {
            self.source.get().with_db(|db| {
                let (query, a, b) = self.cursor.query();
                let mut stmt = db.prepare_cached(query).map_err(sqlite_error)?;
                let mut rows = stmt
                    .query(params![a, b, self.generation, limit])
                    .map_err(sqlite_error)?;
                let mut size = 0;
                while let Some(row) = rows.next().map_err(sqlite_error)? {
                    let period = row
                        .get_ref(2)
                        .map_err(sqlite_error)?
                        .as_str()
                        .map_err(|_| invalid())?;
                    let key = row.get_ref(1).map_err(sqlite_error)?;
                    let origin: i64 = row.get(3).map_err(|_| invalid())?;
                    let bytes = key.as_bytes().map_err(|_| invalid())?.len() + period.len() + 8;
                    if bytes > MAX_BYTES || origin < 1 {
                        return Err(invalid());
                    }
                    if size + bytes > MAX_BYTES {
                        break;
                    }
                    size += bytes;
                    match &mut self.cursor {
                        Cursor::Row(after) => *after = Some(row.get(0).map_err(sqlite_error)?),
                        Cursor::Exact(after) => {
                            *after = Some((
                                period.to_owned(),
                                key.as_str().map_err(|_| invalid())?.to_owned(),
                            ))
                        }
                        Cursor::Compact(after, value) => {
                            *after = row.get(0).map_err(sqlite_error)?;
                            *value = row.get(1).map_err(sqlite_error)?;
                        }
                    }
                    let key = match key {
                        ValueRef::Blob(blob)
                            if matches!(self.cursor, Cursor::Compact(..)) && blob.len() == 32 =>
                        {
                            Value::Blob(blob.to_vec())
                        }
                        ValueRef::Text(_) => {
                            let text = key.as_str().map_err(|_| invalid())?;
                            if canonical(text) {
                                let mut raw = Vec::with_capacity(32);
                                for i in (0..64).step_by(2) {
                                    raw.push(
                                        u8::from_str_radix(&text[i..i + 2], 16)
                                            .expect("canonical hex"),
                                    );
                                }
                                Value::Blob(raw)
                            } else {
                                Value::Text(text.to_owned())
                            }
                        }
                        _ => return Err(invalid()),
                    };
                    self.sum.add(period, (&key).into(), origin);
                    self.rows.push((period.to_owned(), key, origin));
                }
                Ok((self.rows.len(), size))
            })
        })
    }

    fn write(&self, py: Python<'_>, target: &Store) -> PyResult<()> {
        py.detach(|| {
            target.with_db(|db| {
                if db.is_autocommit() {
                    return Err(PyValueError::new_err("expected template range transaction"));
                }
                let mut period = db
                    .prepare_cached("INSERT OR IGNORE INTO template_periods(name) VALUES(?)")
                    .map_err(sqlite_error)?;
                let mut find = db
                    .prepare_cached("SELECT id FROM template_periods WHERE name=?")
                    .map_err(sqlite_error)?;
                let mut insert = db
                    .prepare_cached("INSERT INTO template_keys VALUES(?,?,?,1)")
                    .map_err(sqlite_error)?;
                let mut last = None;
                let mut id = 0i64;
                for (name, key, origin) in &self.rows {
                    if last != Some(name) {
                        period.execute([name]).map_err(sqlite_error)?;
                        id = find.query_row([name], |r| r.get(0)).map_err(sqlite_error)?;
                        last = Some(name);
                    }
                    insert
                        .execute(params![id, key, origin])
                        .map_err(sqlite_error)?;
                }
                Ok(())
            })
        })
    }

    fn summary(&self) -> Summary {
        self.sum.summary()
    }
}

pub(super) fn baseline(
    db: &Connection,
    expected: Option<Summary>,
    mut exact: Option<&mut Exact<'_>>,
) -> PyResult<Summary> {
    let mut total = Sum::default();
    let mut stmt = db.prepare_cached("SELECT p.name,k.key,k.source_generation,k.generation
         FROM template_keys k LEFT JOIN template_periods p ON p.id=k.period ORDER BY k.period,k.key").map_err(sqlite_error)?;
    let mut rows = stmt.query([]).map_err(sqlite_error)?;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        let generation = row.get::<_, i64>(3).map_err(sqlite_error)?;
        let period = row
            .get_ref(0)
            .map_err(sqlite_error)?
            .as_str()
            .map_err(|_| invalid())?;
        let key = row.get_ref(1).map_err(sqlite_error)?;
        if generation == 1 {
            total.add(period, key, row.get(2).map_err(sqlite_error)?);
        } else if expected.is_some() {
            return Err(invalid());
        }
        if let Some(observer) = exact.as_deref_mut() {
            if generation <= observer.generation {
                observer.add(period, key, true)?;
            }
        }
    }
    let actual = total.summary();
    if let Some(saved) = expected {
        if actual != saved
            || db
                .prepare_cached(
                    "SELECT 1 FROM template_periods p WHERE NOT EXISTS(
            SELECT 1 FROM template_keys WHERE period=p.id) LIMIT 1",
                )
                .map_err(sqlite_error)?
                .exists([])
                .map_err(sqlite_error)?
        {
            return Err(PyValueError::new_err("changed imported template range"));
        }
    }
    Ok(actual)
}

#[pyfunction]
pub fn verify_template_ranges(py: Python<'_>, db: &Store, expected: Summary) -> PyResult<()> {
    py.detach(|| db.with_db(|conn| baseline(conn, Some(expected), None).map(|_| ())))
}
