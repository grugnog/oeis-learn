//! The live writer has a new identity on every open, including a rollback
//! to a previously used durable lease number. The lock spans recovery and save.
use rustix::fs::{flock, FlockOperation};
use std::fs::File;
use std::io;
use std::path::Path;

#[cfg_attr(feature = "pyo3", pyo3::pyclass(name = "DiscoveryWriter"))]
pub struct Writer {
    lock: Option<File>,
    pub incarnation: u128,
    sequence: u64,
}

impl Writer {
    pub fn open(root: &Path) -> io::Result<Self> {
        let lock = File::options()
            .create(true)
            .append(true)
            .read(true)
            .open(root.join("publisher.lock"))?;
        flock(&lock, FlockOperation::NonBlockingLockExclusive)?;
        Ok(Self {
            lock: Some(lock),
            incarnation: rand::random(),
            sequence: 0,
        })
    }
    pub fn next_event(&mut self) -> io::Result<u64> {
        if self.lock.is_none() {
            return Err(io::Error::other("closed discovery session"));
        }
        self.sequence = self
            .sequence
            .checked_add(1)
            .ok_or_else(|| io::Error::other("writer sequence exhausted"))?;
        Ok(self.sequence)
    }
    pub fn close(&mut self) {
        self.lock.take();
    }
}

/// Adjacent successes may share an outer transaction. Refill only if the
/// entire poll contains no other effect and the caller has no pending barrier.
pub fn segments(success: &[bool], can_refill: bool) -> Vec<(bool, usize, usize, bool)> {
    let mut start = 0;
    let mut result = Vec::new();
    for group in success.chunk_by(|a, b| a == b) {
        let end = start + group.len();
        result.push((
            group[0],
            start,
            end,
            group[0] && group.len() == success.len() && can_refill,
        ));
        start = end;
    }
    result
}

#[cfg(feature = "pyo3")]
mod bindings {
    use super::*;
    use pyo3::prelude::*;
    #[pymethods]
    impl Writer {
        #[new]
        fn create(py: Python<'_>, root: std::path::PathBuf) -> PyResult<Self> {
            Ok(py.detach(|| Self::open(&root))?)
        }
        #[getter]
        fn incarnation(&self) -> String {
            format!("{:032x}", self.incarnation)
        }
        #[pyo3(name = "close")]
        fn release(&mut self) {
            self.close();
        }
        fn advance(
            &mut self,
            success: Vec<bool>,
            can_refill: bool,
        ) -> PyResult<Vec<(bool, usize, usize, bool)>> {
            self.next_event()?;
            Ok(segments(&success, can_refill))
        }
    }
}
