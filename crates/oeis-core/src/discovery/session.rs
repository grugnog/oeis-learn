//! The live writer has a new identity on every open, including a rollback
//! to a previously used durable lease number. The lock spans recovery and save.
use rustix::fs::{flock, FlockOperation, OFlags};
use std::fs::File;
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

#[cfg_attr(feature = "pyo3", pyo3::pyclass(name = "DiscoveryWriter"))]
pub struct Writer {
    lock: Option<(File, File, File)>,
    root: PathBuf,
    pub incarnation: u128,
    sequence: u64,
}

impl Writer {
    pub fn open(root: &Path) -> io::Result<Self> {
        // A replaced lock pathname must not admit a second writer into the
        // directory while the first one is still using its live database.
        let directory = File::open(root)?;
        // Review mailboxes also take a shared directory lock. A separate
        // live-only guard survives replacement of either lock file alone.
        flock(&directory, FlockOperation::NonBlockingLockShared)?;
        let acquire = |name| -> io::Result<File> {
            let file = File::options()
                .create(true)
                .append(true)
                .read(true)
                .custom_flags(OFlags::NOFOLLOW.bits() as i32)
                .open(root.join(name))?;
            flock(&file, FlockOperation::NonBlockingLockExclusive)?;
            Ok(file)
        };
        let lock = acquire("publisher.lock")?;
        let guard = acquire("publisher.guard")?;
        let writer = Self {
            lock: Some((lock, guard, directory)),
            root: root.to_owned(),
            incarnation: rand::random(),
            sequence: 0,
        };
        writer.check()?;
        Ok(writer)
    }
    pub fn check(&self) -> io::Result<()> {
        let (lock, guard, directory) = self
            .lock
            .as_ref()
            .ok_or_else(|| io::Error::other("closed discovery writer"))?;
        let matches = |file: &File, path: &Path| -> io::Result<bool> {
            let held = file.metadata()?;
            let current = path.symlink_metadata()?;
            Ok(held.dev() == current.dev() && held.ino() == current.ino())
        };
        let info = lock.metadata()?;
        if !guard.metadata()?.is_file()
            || guard.metadata()?.nlink() != 1
            || !matches(guard, &self.root.join("publisher.guard"))?
            || !info.is_file()
            || info.nlink() != 1
            || !matches(directory, &self.root)?
            || !matches(lock, &self.root.join("publisher.lock"))?
        {
            return Err(io::Error::other(
                "changed discovery writer lock or directory",
            ));
        }
        Ok(())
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
        fn check_writer(&self) -> PyResult<()> {
            Ok(self.check()?)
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::workers::transport::Advance;

    #[test]
    fn full_preparation_queue_returns_the_untouched_reply_to_the_collector() {
        let (tx, rx) = mpsc::sync_channel::<Task>(8);
        let endpoint = Prepare(tx);
        let (release, gate) = mpsc::channel();
        let helper = thread::spawn(move || {
            // No task can leave the queue until the fallback has completed.
            gate.recv().unwrap();
            rx.into_iter()
                .map(|task| (task.stamp, task.data))
                .collect::<Vec<_>>()
        });
        let issued = Issued {
            context: ("check".into(), "work".into(), "owner".into(), 9, 1, 0),
            limit: 1024,
        };
        for stamp in 1..=8 {
            let mut data = vec![stamp as u8];
            assert!(endpoint.offer(issued.clone(), &mut data, stamp).is_some());
            assert!(data.is_empty());
        }

        // The ninth reply must still validate synchronously, in poll order.
        let mut stream = Advance::new("check", "work", "owner", 9, 1, 0, 1024).unwrap();
        let mut raw = b"\x80\x05\x8c\x04done\x94]\x94]\x94(".to_vec();
        for frame in [
            stream.encode(b"progress").unwrap(),
            stream.encode(b"").unwrap(),
        ] {
            raw.push(b'B');
            raw.extend_from_slice(&(frame.len() as u32).to_le_bytes());
            raw.extend_from_slice(&frame);
            raw.push(0x94);
        }
        raw.extend_from_slice(b"eaK\x09\x87\x94.");
        let expected = raw.clone();
        assert!(endpoint.offer(issued.clone(), &mut raw, 9).is_none());
        assert_eq!(raw, expected);
        let mut ready = issued.clone().prepare(&raw, 9).unwrap().unwrap();
        assert_eq!(
            ready.consume(&issued.context).unwrap(),
            (b"progress".to_vec(), stream.receipt().unwrap().2)
        );
        drop(endpoint);
        release.send(()).unwrap();
        let queued = helper.join().unwrap();
        let expected: Vec<_> = (1_u64..=8).map(|i| (i, vec![i as u8])).collect();
        assert_eq!(queued, expected);
    }
}
