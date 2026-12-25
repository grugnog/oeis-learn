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

// The I/O thread must remain free to service solver deadlines. This single
// consumer prepares immutable receipts only. Publication stays with the
// writer, in poll order, even if a later result was prepared first.
use super::workers::{Issued, PreparedAdvance};
use std::sync::mpsc::{self, Receiver, SyncSender, TrySendError};
use std::thread::{self, JoinHandle};

pub type Prepared = Result<Result<PreparedAdvance, Vec<u8>>, String>;
struct Task {
    issued: Issued,
    data: Vec<u8>,
    stamp: u64,
    result: mpsc::Sender<Prepared>,
}
#[derive(Clone)]
pub struct Prepare(SyncSender<Task>);

pub struct PreparationThread {
    endpoint: Option<Prepare>,
    worker: Option<JoinHandle<()>>,
}

impl PreparationThread {
    pub fn start() -> io::Result<Self> {
        let (tx, rx) = mpsc::sync_channel::<Task>(8);
        let worker = thread::Builder::new()
            .name("oeis-checks".into())
            .spawn(move || {
                while let Ok(task) = rx.recv() {
                    let outcome = task
                        .issued
                        .prepare(&task.data, task.stamp)
                        .map(|ready| ready.ok_or(task.data));
                    let _ = task.result.send(outcome);
                }
            })?;
        Ok(Self {
            endpoint: Some(Prepare(tx)),
            worker: Some(worker),
        })
    }
    pub fn endpoint(&self) -> Prepare {
        self.endpoint.as_ref().unwrap().clone()
    }
}

impl Drop for PreparationThread {
    fn drop(&mut self) {
        // Owned by the supervisor binding after all slots have been dropped.
        self.endpoint.take();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

impl Prepare {
    pub fn offer(
        &self,
        issued: Issued,
        data: &mut Vec<u8>,
        stamp: u64,
    ) -> Option<Receiver<Prepared>> {
        let (result, rx) = mpsc::channel();
        let task = Task {
            issued,
            data: std::mem::take(data),
            stamp,
            result,
        };
        match self.0.try_send(task) {
            Ok(()) => Some(rx),
            Err(TrySendError::Full(task) | TrySendError::Disconnected(task)) => {
                // Fall back to preparation at collect, never lose a reply.
                *data = task.data;
                None
            }
        }
    }
}
