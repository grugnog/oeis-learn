//! The socket belongs to one worker incarnation. Each issued token maps
//! to exactly one evaluation lease. Remove the mapping before interpreting
//! a terminal event and drop the suffix on transport loss.
use super::receipt::{collect, Context};
use crate::workers::transport;
use std::collections::BTreeMap;

#[derive(Clone)]
pub struct Issued {
    pub context: Context,
    pub nonce: Vec<u8>,
    pub limit: usize,
}

#[cfg_attr(feature = "pyo3", pyo3::pyclass)]
pub struct PreparedAdvance {
    context: Context,
    checked: Option<(Vec<u8>, Vec<u8>)>,
}

impl Issued {
    pub fn prepare(self, bytes: &[u8], stamp: u64) -> Result<Option<PreparedAdvance>, String> {
        let frames = if self.nonce.is_empty() {
            let Some(frames) = transport::current_frames(bytes, stamp)? else {
                return Ok(None);
            };
            frames
        } else if bytes.starts_with(b"\x80\x05") {
            // Storage markers and explicit worker failures retain the old
            // envelope. A successful inline payload cannot cross versions.
            if transport::current_frames(bytes, stamp)?.is_some() {
                return Err("crossed evaluation wire versions".into());
            }
            return Ok(None);
        } else {
            transport::evaluation_frames(&self.nonce, bytes)?
        };
        let checked = collect(&self.context, frames, self.limit)?;
        Ok(Some(PreparedAdvance {
            context: self.context,
            checked: Some(checked),
        }))
    }
}

impl PreparedAdvance {
    pub fn consume(&mut self, context: &Context) -> Result<(Vec<u8>, Vec<u8>), String> {
        let result = self
            .checked
            .take()
            .ok_or("completed Advance already consumed")?;
        if &self.context != context {
            return Err("stale evaluation assignment".into());
        }
        Ok(result)
    }
}

#[derive(Default)]
pub struct Assignments(BTreeMap<u64, BTreeMap<u64, Issued>>);

impl Assignments {
    pub fn reserve(&mut self, slot: u64, first: u64, requests: Vec<Issued>) -> Result<(), String> {
        if self.0.contains_key(&slot)
            || !(1..=8).contains(&requests.len())
            || first == 0
            || first.checked_add(requests.len() as u64 - 1).is_none()
            || requests
                .iter()
                .any(|r| !matches!(r.nonce.len(), 0 | 32) || r.limit == 0)
        {
            return Err("invalid or occupied evaluation seat".into());
        }
        self.0.insert(
            slot,
            requests
                .into_iter()
                .enumerate()
                .map(|(i, r)| (first + i as u64, r))
                .collect(),
        );
        Ok(())
    }
    pub fn lookup(&self, slot: u64, token: u64) -> Option<Issued> {
        self.0.get(&slot)?.get(&token).cloned()
    }
    pub fn take(&mut self, slot: u64, token: u64) -> Result<Option<Issued>, String> {
        let Some(issued) = self.0.get_mut(&slot) else {
            return Ok(None);
        };
        if issued.first_key_value().map(|(k, _)| *k) != Some(token) {
            return Err("unexpected worker token".into());
        }
        let assignment = issued.remove(&token);
        if issued.is_empty() {
            self.0.remove(&slot);
        }
        Ok(assignment)
    }
    pub fn retire(&mut self, slot: u64) {
        self.0.remove(&slot);
    }
}

#[cfg(feature = "pyo3")]
mod binding {
    use super::*;
    use pyo3::{exceptions::PyValueError, prelude::*};

    #[pymethods]
    impl PreparedAdvance {
        fn take(&mut self, context: Context) -> PyResult<(Vec<u8>, Vec<u8>)> {
            self.consume(&context).map_err(PyValueError::new_err)
        }
    }
}
