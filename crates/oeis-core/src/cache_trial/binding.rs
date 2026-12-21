use super::{
    batch::{Mutation, Operation, Store},
    mirror::Mirror,
};
use pyo3::{
    exceptions::{PyRuntimeError, PyValueError},
    prelude::*,
    types::PyBytes,
};
use std::path::PathBuf;

fn error(e: impl ToString) -> PyErr {
    PyRuntimeError::new_err(e.to_string())
}

#[pyclass]
struct CacheReader(Mirror);

#[pymethods]
impl CacheReader {
    #[new]
    fn new(directory: PathBuf, size: usize) -> PyResult<Self> {
        Mirror::open(&directory, size, true)
            .map(Self)
            .map_err(error)
    }

    fn lookup<'py>(
        &self,
        py: Python<'py>,
        fp: &[u8],
        key: &[u8],
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.0
            .get(fp, key)
            .map(|row| row.map(|b| PyBytes::new(py, &b)))
            .map_err(error)
    }
}

#[pyclass(unsendable)]
struct CacheBatch {
    store: Store,
    mirror: Option<Mirror>,
}

type Request = (u8, Vec<u8>, Vec<u8>, Vec<u8>);
type Reply<'py> = (bool, bool, Option<Bound<'py, PyBytes>>);

#[pymethods]
impl CacheBatch {
    #[new]
    fn new(path: PathBuf, directory: PathBuf, size: usize) -> PyResult<Self> {
        let store = Store::open(&path).map_err(error)?;
        let mirror = if size > 0 {
            // A fresh directory is the generation boundary. Never attach an
            // old mirror, even after a clean exit.
            std::fs::create_dir(&directory)?;
            Some(Mirror::open(&directory, size, false).map_err(error)?)
        } else {
            None
        };
        Ok(Self { store, mirror })
    }

    fn apply<'py>(&mut self, py: Python<'py>, requests: Vec<Request>) -> PyResult<Vec<Reply<'py>>> {
        if requests.is_empty() || requests.len() > 32 {
            return Err(PyValueError::new_err("invalid cache batch size"));
        }
        let ops: Vec<_> = requests
            .into_iter()
            .map(|(tag, fp, key, data)| {
                let op = match tag {
                    0 if data.is_empty() => Operation::Load,
                    1 => Operation::Put(data),
                    2 => Operation::Reject(data.into()),
                    _ => return Err(PyValueError::new_err("invalid cache operation")),
                };
                Ok(Mutation { fp, key, op })
            })
            .collect::<PyResult<_>>()?;
        if let Some(m) = &self.mirror {
            match m.invalidate(&ops) {
                Err(lmdb::Error::MapFull) => m.clear(),
                other => other,
            }
            .map_err(error)?;
        }
        let outcomes = self.store.apply(&ops).map_err(error)?;
        if let Some(m) = &self.mirror {
            if outcomes.iter().any(|r| r.current.is_some()) {
                // On overflow, discard the generation of hot rows. The
                // committed database still holds every acknowledged answer.
                match m.populate(&ops, &outcomes) {
                    Err(lmdb::Error::MapFull) => m.clear(),
                    other => other,
                }
                .map_err(error)?;
            }
        }
        Ok(ops
            .iter()
            .zip(outcomes)
            .map(|(op, r)| {
                let value = if matches!(op.op, Operation::Load) {
                    r.current.map(|b| PyBytes::new(py, &b))
                } else {
                    None
                };
                (r.conflict, r.wrote, value)
            })
            .collect())
    }
}

pub(crate) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<CacheReader>()?;
    module.add_class::<CacheBatch>()
}
