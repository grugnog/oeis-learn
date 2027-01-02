//! Sampling and applying are distinct effects. The optimizer holds a logical
//! permit, never a database transaction. Only its owner can finish the step.
use super::membership::{Projection, Support};
use rusqlite::Connection;
use std::collections::BTreeMap;

#[derive(Debug)]
pub(super) enum Error {
    Invalid(&'static str),
    Sql(rusqlite::Error),
}
impl From<rusqlite::Error> for Error {
    fn from(value: rusqlite::Error) -> Self {
        Self::Sql(value)
    }
}
pub(super) type Result<T> = std::result::Result<T, Error>;

pub fn pending(
    mut draws: Vec<usize>,
    available: usize,
    due: bool,
    first: bool,
    size: usize,
) -> Option<(Vec<usize>, Vec<Vec<usize>>)> {
    if !matches!(size, 8 | 16 | 32)
        || draws.len() >= 4
        || draws.iter().any(|n| !(1..=8).contains(n))
    {
        return None;
    }
    if available == 0 {
        return Some((vec![], vec![]));
    }
    draws.iter_mut().for_each(|n| *n = (*n).min(available));
    if due {
        draws.push(available.min(8));
    }
    let immediate = usize::from(first && !draws.is_empty());
    let mut batches = Vec::new();
    if immediate != 0 {
        batches.push(vec![draws[0]]);
    }
    batches.extend(
        draws[immediate..]
            .chunks_exact(size / 8)
            .map(<[usize]>::to_vec),
    );
    Some((draws, batches))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Boundary {
    pub snapshot: String,
    pub epoch: i64,
    pub generation: i64,
    pub step: i64,
    pub version: Option<i64>,
}

impl Boundary {
    pub fn read(db: &Connection) -> Result<Self> {
        Ok(db.query_row(
            "SELECT snapshot,epoch,generation,step,version
            FROM discovery_epoch CROSS JOIN learning_state",
            [],
            |r| {
                Ok(Self {
                    snapshot: r.get(0)?,
                    epoch: r.get(1)?,
                    generation: r.get(2)?,
                    step: r.get(3)?,
                    version: r.get(4)?,
                })
            },
        )?)
    }
}

pub(super) struct Batch {
    pub boundary: Boundary,
    pub consumed: i64,
    pub draws: Vec<u8>,
    pub ordered: Vec<Support>,
}

impl Batch {
    fn valid(&self, db: &Connection) -> Result<bool> {
        if self.boundary != Boundary::read(db)? {
            return Ok(false);
        }
        Projection::approved(db, &self.ordered)
    }

    fn charge(&self, db: &Connection, applied: bool) -> Result<()> {
        let mut counts = BTreeMap::<&str, i64>::new();
        for row in &self.ordered {
            *counts.entry(&row.verdict).or_default() += 1;
        }
        let generation = self.boundary.generation;
        let step = self.boundary.step + 1;
        let produced = self.consumed + 1;
        let (update, entry, total) = if applied {
            (
                "UPDATE learning_use SET used=used+?1,applied_generation=?2,
              first_step=CASE WHEN used=0 THEN ?4 ELSE first_step END, step=?4,model_version=?5
              WHERE verdict=?3 AND sampled>=used+?1",
                "UPDATE learning_entries SET used=1 WHERE entry=? AND used=0",
                "UPDATE discovery_totals SET uses=uses+?",
            )
        } else {
            (
                "UPDATE learning_use SET sampled=sampled+?1,sampled_generation=?2 WHERE verdict=?3",
                "UPDATE learning_entries SET sampled=1 WHERE entry=? AND sampled=0",
                "UPDATE discovery_totals SET samples=samples+?",
            )
        };
        let mut update = db.prepare_cached(update)?;
        for (verdict, n) in counts {
            let changed = if applied {
                update.execute((n, generation, verdict, step, produced))?
            } else {
                update.execute((n, generation, verdict))?
            };
            if changed != 1 {
                return Err(Error::Invalid(
                    "missing or inconsistent training support usage",
                ));
            }
        }
        let mut entries = db.prepare_cached(entry)?;
        let mut added = 0;
        for row in &self.ordered {
            added += entries.execute([&row.entry])?;
        }
        if added != 0 {
            db.execute(total, [added as i64])?;
        }
        let n = self.ordered.len() as i64;
        if applied {
            db.execute(
                "UPDATE learning_state SET step=?,version=?,used=used+?",
                (step, produced, n),
            )?;
        } else {
            db.execute("UPDATE learning_state SET sampled=sampled+?", [n])?;
        }
        Ok(())
    }

    fn record(&self, db: &Connection) -> Result<()> {
        let tx = db.unchecked_transaction()?;
        if self.boundary != Boundary::read(&tx)? {
            return Err(Error::Invalid(
                "optimizer permit crossed a changed model boundary",
            ));
        }
        super::history::append(&tx, self)?;
        self.charge(&tx, true)?;
        tx.commit()?;
        Ok(())
    }
}

#[cfg(feature = "pyo3")]
pub(crate) use bindings::{register, Gate};

#[cfg(feature = "pyo3")]
mod bindings {
    use super::super::{
        history,
        membership::Key,
        store::{sqlite_error, Store},
    };
    use super::*;
    use pyo3::{
        exceptions::{PyRuntimeError, PyValueError},
        prelude::*,
    };
    use std::sync::{Arc, Mutex};

    impl From<Error> for PyErr {
        fn from(error: Error) -> Self {
            match error {
                Error::Sql(e) => sqlite_error(e),
                Error::Invalid(msg) => PyValueError::new_err(msg),
            }
        }
    }

    #[derive(Default)]
    enum State {
        #[default]
        Idle,
        Permitted(Arc<()>),
        Uncertain,
    }

    #[derive(Default)]
    pub(crate) struct Gate {
        pub(crate) writer: Arc<()>,
        state: Mutex<State>,
    }

    impl Gate {
        pub(crate) fn ready(&self) -> PyResult<()> {
            match &*self.state.lock().unwrap() {
                State::Idle => Ok(()),
                State::Permitted(_) => {
                    Err(PyRuntimeError::new_err("optimizer permit still active"))
                }
                State::Uncertain => Err(PyRuntimeError::new_err(
                    "uncertain optimizer completion, recover the last complete save",
                )),
            }
        }
    }

    #[pyfunction]
    fn pending_draws(
        draws: Vec<usize>,
        available: usize,
        due: bool,
        first: bool,
        size: usize,
    ) -> PyResult<(Vec<usize>, Vec<Vec<usize>>)> {
        pending(draws, available, due, first, size)
            .ok_or_else(|| PyValueError::new_err("invalid pending training draws"))
    }

    #[pyclass]
    struct TrainingIndex {
        writer: Arc<()>,
        snapshot: String,
        epoch: i64,
        generation: i64,
        rows: Projection,
    }

    type Example = (
        String,
        String,
        String,
        String,
        String,
        Option<String>,
        String,
        f64,
    );
    type Selection = (String, String, String, String, String, f64);
    fn example(r: &Support, first: bool) -> Example {
        (
            r.entry.clone(),
            r.structure.clone(),
            r.verdict.clone(),
            r.proposal.clone(),
            r.revision.clone(),
            first.then(|| r.prompt.to_string()),
            r.target.clone(),
            f64::from_bits(r.weight as u64),
        )
    }

    #[pyclass]
    struct TrainingBatch {
        writer: Arc<()>,
        batch: Option<Batch>,
        permit: Option<Arc<()>>,
    }

    #[pymethods]
    impl TrainingIndex {
        #[new]
        fn new(store: &Store, snapshot: String, epoch: i64, generation: i64) -> Self {
            Self {
                writer: store.learning.writer.clone(),
                snapshot,
                epoch,
                generation,
                rows: Projection::default(),
            }
        }

        #[pyo3(signature=(store,generation,keys=None))]
        fn refresh(
            &mut self,
            py: Python<'_>,
            store: &Store,
            generation: i64,
            mut keys: Option<Vec<Key>>,
        ) -> PyResult<Vec<Example>> {
            py.detach(|| {
                store.with_db(|db| {
                    let boundary = Boundary::read(db)?;
                    if !Arc::ptr_eq(&self.writer, &store.learning.writer)
                        || self.snapshot != boundary.snapshot
                        || self.epoch != boundary.epoch
                        || generation != boundary.generation
                    {
                        return Err(PyValueError::new_err("stale training snapshot"));
                    }
                    if let Some(keys) = &mut keys {
                        keys.sort_unstable();
                        keys.dedup();
                    }
                    let delta = Projection::read(db, keys.as_deref())?;
                    let result = delta
                        .by_entry
                        .values()
                        .flat_map(|choices| {
                            choices.iter().enumerate().map(|(i, r)| example(r, i == 0))
                        })
                        .collect();
                    if let Some(keys) = keys {
                        self.rows.replace(&keys, delta)?;
                    } else {
                        self.rows = delta;
                    }
                    self.generation = generation;
                    Ok(result)
                })
            })
        }

        fn lineage_changes(&mut self, py: Python<'_>, store: &Store) -> PyResult<Vec<Key>> {
            py.detach(|| store.with_db(|db| Ok(self.rows.lineage_changes(db)?)))
        }

        // The donor ranking sees visible terms only. Removing a final proof
        // deletes exactly its profile without rebuilding unaffected buckets.
        #[pyo3(signature=(donors,entries=None))]
        fn refresh_donors(
            &self,
            py: Python<'_>,
            donors: &mut crate::binding::DonorIndex,
            entries: Option<Vec<String>>,
        ) -> PyResult<()> {
            py.detach(|| {
                if entries.is_none() {
                    donors.0 = crate::donors::Donors::default();
                }
                for entry in entries.as_deref().unwrap_or(&self.rows.entries) {
                    if let Some(choices) = self.rows.by_entry.get(entry) {
                        let terms = serde_json::from_str(&choices[0].prompt)
                            .map_err(crate::binding::err)?;
                        donors
                            .0
                            .insert(entry.clone(), terms)
                            .map_err(crate::binding::err)?;
                    } else {
                        donors.0.remove(entry);
                    }
                }
                Ok(())
            })
        }

        fn donor(
            &self,
            py: Python<'_>,
            store: &Store,
            entry: String,
            structure: String,
        ) -> PyResult<(String, String)> {
            py.detach(|| {
                store.with_db(|db| {
                    let cursor = Boundary::read(db)?;
                    if !Arc::ptr_eq(&self.writer, &store.learning.writer)
                        || self.generation != cursor.generation
                        || self.snapshot != cursor.snapshot
                        || self.epoch != cursor.epoch
                    {
                        return Err(PyValueError::new_err("stale donor projection"));
                    }
                    let current = Projection::donor(db, &entry, &structure)?;
                    let row = current
                        .by_entry
                        .get(&entry)
                        .and_then(|choices| choices.iter().find(|s| s.structure == structure))
                        .ok_or_else(|| PyValueError::new_err("withdrawn donor support"))?;
                    let (bindings, offers, _) =
                        crate::discovery::active::tables(db).map_err(sqlite_error)?;
                    // Unary plus keeps SQLite STAT4 from replanning these fixed
                    // primary-key joins for each new bound value. Leave the
                    // indexed columns bare and preserve the parameter types.
                    db.prepare_cached(&format!(
                        "SELECT e.binding,p.data FROM {offers} p
                         JOIN {bindings} e ON e.id=p.evaluation
                         JOIN recipient_verdicts v ON v.evaluation=e.id
                         WHERE p.id=+? AND v.id=+?"
                    ))
                    .and_then(|mut stmt| {
                        stmt.query_row((&row.proposal, &row.verdict), |r| {
                            Ok((r.get(0)?, r.get(1)?))
                        })
                    })
                    .map_err(sqlite_error)
                })
            })
        }

        // The caller thread owns the speculative Random copy. Finish each
        // structure choice (including singleton choices) before the next
        // sample. No database, writer mutex or transaction is held here.
        fn sample(
            &self,
            store: &Store,
            rng: &Bound<'_, PyAny>,
            sizes: Vec<usize>,
            version: i64,
        ) -> PyResult<(TrainingBatch, Vec<Selection>)> {
            let py = rng.py();
            store.learning.ready()?;
            let count = self.rows.entries.len();
            if !Arc::ptr_eq(&self.writer, &store.learning.writer)
                || count == 0
                || !matches!(sizes.len(), 1 | 2 | 4)
                || sizes.iter().any(|n| !(1..=8).contains(n))
            {
                return Err(PyValueError::new_err("invalid training sample"));
            }
            let range = py.import("builtins")?.getattr("range")?;
            let population = range.call1((count,))?;
            let mut draws = Vec::new();
            let mut ordered = Vec::new();
            for requested in sizes {
                let size = requested.min(count);
                let positions: Vec<usize> =
                    rng.call_method1("sample", (&population, size))?.extract()?;
                if positions.len() != size
                    || positions
                        .iter()
                        .enumerate()
                        .any(|(i, p)| *p >= count || positions[..i].contains(p))
                {
                    return Err(PyValueError::new_err("invalid training positions"));
                }
                draws.push(size as u8);
                for pos in positions {
                    let choices = &self.rows.by_entry[&self.rows.entries[pos]];
                    let chosen: usize = rng
                        .call_method1("choice", (range.call1((choices.len(),))?,))?
                        .extract()?;
                    ordered.push(
                        choices
                            .get(chosen)
                            .ok_or_else(|| PyValueError::new_err("invalid training structure"))?
                            .clone(),
                    );
                }
            }
            let batch = py.detach(|| {
                store.with_db(|db| {
                    let boundary = Boundary::read(db)?;
                    if self.snapshot != boundary.snapshot
                        || self.epoch != boundary.epoch
                        || self.generation != boundary.generation
                        || boundary.version.is_some_and(|v| v != version)
                        || !(0..i64::MAX).contains(&version)
                        || !(0..i64::MAX).contains(&boundary.step)
                        || !db.is_autocommit()
                    {
                        return Err(PyValueError::new_err(
                            "stale training snapshot or model version",
                        ));
                    }
                    let batch = Batch {
                        boundary,
                        consumed: version,
                        draws,
                        ordered,
                    };
                    if !batch.valid(db)? {
                        return Err(PyValueError::new_err("stale training support"));
                    }
                    db.execute_batch("SAVEPOINT learning_sample")
                        .map_err(sqlite_error)?;
                    if let Err(e) = batch.charge(db, false) {
                        if !db.is_autocommit() {
                            db.execute_batch(
                                "ROLLBACK TO learning_sample; RELEASE learning_sample",
                            )
                            .map_err(sqlite_error)?;
                        }
                        return Err(e.into());
                    }
                    if let Err(e) = db.execute_batch("RELEASE learning_sample") {
                        *store.learning.state.lock().unwrap() = State::Uncertain;
                        return Err(sqlite_error(e));
                    }
                    Ok(batch)
                })
            })?;
            let rows = batch
                .ordered
                .iter()
                .map(|s| {
                    (
                        s.entry.clone(),
                        s.structure.clone(),
                        s.verdict.clone(),
                        s.proposal.clone(),
                        s.revision.clone(),
                        f64::from_bits(s.weight as u64),
                    )
                })
                .collect();
            let ticket = TrainingBatch {
                writer: self.writer.clone(),
                batch: Some(batch),
                permit: None,
            };
            Ok((ticket, rows))
        }
    }

    #[pyfunction]
    fn authorize_update(
        py: Python<'_>,
        store: &Store,
        ticket: &mut TrainingBatch,
        version: i64,
    ) -> PyResult<bool> {
        py.detach(|| {
            store.with_db(|db| {
                if ticket.permit.is_some() || !Arc::ptr_eq(&ticket.writer, &store.learning.writer) {
                    return Err(PyValueError::new_err("invalid optimizer permit"));
                }
                let batch = ticket
                    .batch
                    .take()
                    .ok_or_else(|| PyValueError::new_err("consumed training batch"))?;
                if !db.is_autocommit() || version != batch.consumed || !batch.valid(db)? {
                    return Ok(false);
                }
                let key = Arc::new(());
                ticket.batch = Some(batch);
                ticket.permit = Some(key.clone());
                *store.learning.state.lock().unwrap() = State::Permitted(key);
                Ok(true)
            })
        })
    }

    #[pyfunction]
    fn finish_update(
        py: Python<'_>,
        store: &Store,
        ticket: &mut TrainingBatch,
        success: bool,
    ) -> PyResult<()> {
        py.detach(|| store.with_model_db(|db| {
            let mut state=store.learning.state.lock().unwrap();
            if !matches!((&*state,&ticket.permit),(State::Permitted(a),Some(b)) if Arc::ptr_eq(a,b)) {
                return Err(PyValueError::new_err("stale or consumed optimizer permit"));
            }
            ticket.permit=None;
            let batch=ticket.batch.take().ok_or_else(||PyValueError::new_err("consumed training batch"))?;
            if success {
                *state=State::Uncertain;
                batch.record(db)?;
            }
            *state=State::Idle;
            Ok(())
        }))
    }

    #[pyfunction]
    fn uncertain_update(store: &Store) {
        *store.learning.state.lock().unwrap() = State::Uncertain;
    }

    #[pyfunction]
    fn check_history(
        py: Python<'_>,
        store: &Store,
        parent: Option<i64>,
    ) -> PyResult<Option<String>> {
        py.detach(|| store.with_db(|db| Ok(history::verify(db, parent)?)))
    }

    #[pyfunction]
    fn learning_step(py: Python<'_>, store: &Store, step: i64) -> PyResult<Option<String>> {
        py.detach(|| store.with_db(|db| Ok(history::lookup(db, step)?)))
    }

    pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_class::<TrainingIndex>()?;
        m.add_class::<TrainingBatch>()?;
        m.add_function(wrap_pyfunction!(pending_draws, m)?)?;
        m.add_function(wrap_pyfunction!(authorize_update, m)?)?;
        m.add_function(wrap_pyfunction!(finish_update, m)?)?;
        m.add_function(wrap_pyfunction!(uncertain_update, m)?)?;
        m.add_function(wrap_pyfunction!(check_history, m)?)?;
        m.add_function(wrap_pyfunction!(learning_step, m)?)?;
        Ok(())
    }
}
