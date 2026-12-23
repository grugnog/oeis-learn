//! One entry's loop winners, in training order. Only a validated receipt
//! survives capture. Live and waiting positions always come from this draw.

use crate::training_seal::hash_row;
use pyo3::{
    exceptions::{PyIndexError, PyValueError},
    prelude::*,
    types::{PyList, PyTuple},
};
use sha2::{Digest, Sha256};
use std::collections::VecDeque;

struct Slot {
    source: String,
    row: usize,
    receipt: Option<([u8; 32], String)>,
}

fn fingerprint(audit: &Bound<'_, PyTuple>) -> PyResult<[u8; 32]> {
    let mut hash = Sha256::new();
    hash_row(&mut hash, audit)?;
    Ok(hash.finalize().into())
}

#[pyclass]
#[derive(Default)]
pub(crate) struct LoopPool {
    slots: Vec<Slot>,
    waiting: VecDeque<usize>,
    live: Vec<usize>,
}

impl LoopPool {
    fn find(&self, source: &str) -> PyResult<usize> {
        self.slots
            .iter()
            .position(|s| s.source == source)
            .ok_or_else(|| PyValueError::new_err("incompatible loop witness winner"))
    }
}

#[pymethods]
impl LoopPool {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn add(&mut self, source: String, row: usize) {
        self.waiting.push_back(self.slots.len());
        self.slots.push(Slot {
            source,
            row,
            receipt: None,
        });
    }

    fn replace(&mut self, source: &str) -> PyResult<()> {
        let i = self.find(source)?;
        self.slots[i].receipt = None;
        self.live.retain(|&v| v != i);
        if !self.waiting.contains(&i) {
            self.waiting.push_back(i);
        }
        Ok(())
    }

    #[getter]
    fn next_probe(&self) -> Option<&str> {
        self.waiting.front().map(|&i| self.slots[i].source.as_str())
    }

    #[getter]
    fn queued(&self) -> Vec<&str> {
        self.waiting
            .iter()
            .map(|&i| self.slots[i].source.as_str())
            .collect()
    }

    fn consume(&mut self) {
        self.waiting.pop_front();
    }

    fn record(&mut self, source: &str) -> PyResult<()> {
        self.live.push(self.find(source)?);
        Ok(())
    }

    // Keep Python's choice and its RNG consumption. Return an index into the
    // existing immutable training examples, including after a replacement.
    fn __len__(&self) -> usize {
        self.live.len()
    }

    fn __getitem__(&self, i: usize) -> PyResult<usize> {
        self.live
            .get(i)
            .map(|&slot| self.slots[slot].row)
            .ok_or_else(|| PyIndexError::new_err("loop example index out of bounds"))
    }

    fn remember(
        &mut self,
        source: &str,
        audit: &Bound<'_, PyTuple>,
        signature: String,
    ) -> PyResult<()> {
        let i = self.find(source)?;
        self.slots[i].receipt = Some((fingerprint(audit)?, signature));
        Ok(())
    }

    fn restore(&mut self, live: Vec<String>, waiting: Vec<String>) -> PyResult<()> {
        let live = live.iter().map(|s| self.find(s)).collect::<PyResult<_>>()?;
        let waiting = waiting
            .iter()
            .map(|s| self.find(s))
            .collect::<PyResult<_>>()?;
        self.live = live;
        self.waiting = waiting;
        Ok(())
    }

    fn capture<'py>(
        &mut self,
        entry: &Bound<'py, PyAny>,
        lookup: &Bound<'py, PyAny>,
        validate: &Bound<'py, PyAny>,
        probes: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyList>> {
        let py = entry.py();
        let records = PyList::empty(py);
        let mut positions = vec![(None, None); self.slots.len()];
        for (n, &i) in self.live.iter().enumerate() {
            positions[i].0 = Some(n);
        }
        for (n, &i) in self.waiting.iter().enumerate() {
            positions[i].1 = Some(n);
        }
        for (slot, (live, waiting)) in self.slots.iter_mut().zip(positions) {
            let row = lookup.call1((entry, &slot.source))?;
            if row.is_none() {
                continue;
            }
            let audit = row.cast::<PyTuple>()?;
            let digest = fingerprint(audit)?;
            let signature = match &slot.receipt {
                Some((previous, signature)) if *previous == digest => signature,
                _ => {
                    let signature = validate.call1((audit,))?.extract()?;
                    &slot.receipt.insert((digest, signature)).1
                }
            };
            let id = audit.get_item(0)?;
            let record = PyList::empty(py);
            record.append(entry)?;
            record.append(&slot.source)?;
            record.append(&id)?;
            record.append(signature)?;
            record.append(live)?;
            record.append(waiting)?;
            record.append(probes.contains(&id)?)?;
            records.append(record)?;
        }
        Ok(records)
    }
}
