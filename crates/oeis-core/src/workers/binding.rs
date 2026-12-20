use super::{scheduler, supervisor};
use pyo3::prelude::*;
use std::{io, os::fd::AsRawFd};

fn stale() -> PyErr {
    pyo3::exceptions::PyValueError::new_err("stale worker assignment")
}
#[pyclass]
struct Scheduler(scheduler::Scheduler);
#[pymethods]
impl Scheduler {
    #[new]
    fn new() -> Self {
        Self(Default::default())
    }
    fn submit_many(&mut self, stage: &str, handles: Vec<u64>) {
        for h in handles {
            self.0.submit(stage, h)
        }
    }
    fn open(&mut self, id: u64, lane: String) -> usize {
        self.0.open(id, lane)
    }
    fn select(&mut self, fast: bool) -> Vec<scheduler::Batch> {
        self.0.select(fast)
    }
    fn assign(&mut self, i: usize, id: u64, stage: String, keys: Vec<u64>) -> PyResult<()> {
        self.0.assign(i, id, stage, keys).ok_or_else(stale)
    }
    fn unsent(&mut self, i: usize, id: u64) -> PyResult<()> {
        self.0.unsent(i, id).ok_or_else(stale)
    }
    fn active_len(&self, i: usize, id: u64) -> PyResult<usize> {
        Ok(self.0.active(i, id).ok_or_else(stale)?.len())
    }
    fn active(&self, i: usize, id: u64) -> PyResult<Vec<u64>> {
        Ok(self
            .0
            .active(i, id)
            .ok_or_else(stale)?
            .iter()
            .copied()
            .collect())
    }
    fn take(&mut self, i: usize, id: u64, n: usize) -> PyResult<Vec<u64>> {
        self.0.take(i, id, n).ok_or_else(stale)
    }
    fn retire(&mut self, i: usize, id: u64) -> PyResult<()> {
        self.0.retire(i, id).ok_or_else(stale)
    }
    fn pending(&self, stages: Vec<String>) -> Vec<(String, u64)> {
        self.0.pending(stages)
    }
    fn order(&self) -> Vec<(usize, u64)> {
        self.0.order()
    }
    fn submit(&mut self, stage: &str, handle: u64) {
        self.0.submit(stage, handle)
    }
    fn requeue(&mut self, stage: &str, handles: Vec<u64>) {
        self.0.requeue(stage, handles)
    }
    fn snapshot(&self, stage: &str) -> Vec<u64> {
        self.0.snapshot(stage)
    }
    fn pop(&mut self, stage: &str, left: bool) -> PyResult<u64> {
        self.0
            .pop(stage, left)
            .ok_or_else(|| pyo3::exceptions::PyIndexError::new_err("empty stage"))
    }
    fn depth(&self, stage: &str) -> usize {
        self.0.depth(stage)
    }
    fn dispatch(
        &mut self,
        lanes: Vec<String>,
        busy: Vec<bool>,
        fast_only: bool,
    ) -> Vec<scheduler::Batch> {
        self.0.dispatch(&lanes, &busy, fast_only)
    }
    #[getter]
    fn ordinary(&self) -> usize {
        self.0.ordinary
    }
    #[setter]
    fn set_ordinary(&mut self, n: usize) -> PyResult<()> {
        if n > 8 {
            return Err(pyo3::exceptions::PyValueError::new_err("invalid fairness"));
        }
        self.0.ordinary = n;
        Ok(())
    }
}
type Event = (
    u64,
    u8,
    u64,
    u64,
    bool,
    Vec<u8>,
    u64,
    usize,
    Option<u64>,
    (u64, u64, u64, Option<(u64, bool)>, u64),
);
fn events(rows: Vec<supervisor::Reply>) -> Vec<Event> {
    rows.into_iter()
        .map(|r| {
            (
                r.id,
                r.event,
                r.at,
                r.elapsed,
                r.started,
                r.data,
                r.sent,
                r.size,
                r.peak,
                (
                    r.deadline,
                    r.write_ns,
                    r.reads,
                    r.wake.and_then(supervisor::Wake::observation),
                    r.stamp,
                ),
            )
        })
        .collect()
}

#[pyclass(unsendable)]
struct Supervisor(supervisor::Supervisor);
#[pymethods]
impl Supervisor {
    #[new]
    fn new() -> io::Result<Self> {
        supervisor::Supervisor::new().map(Self)
    }
    fn fileno(&self) -> i32 {
        self.0.wake.as_raw_fd()
    }
    fn add(
        &mut self,
        py: Python<'_>,
        executable: String,
        intro: Vec<u8>,
    ) -> io::Result<(u64, u32)> {
        let s = &mut self.0;
        py.detach(move || s.add(&executable, intro))
    }
    fn send(&mut self, id: u64, batch: Vec<(Vec<u8>, usize, u64, u64)>) -> io::Result<()> {
        self.0.send(
            id,
            batch
                .into_iter()
                .map(|(bytes, replies, wall, fit)| supervisor::Request {
                    bytes,
                    replies,
                    wall,
                    fit,
                })
                .collect(),
        )
    }
    fn collect_many(&mut self, ids: Vec<u64>) -> Vec<Vec<Event>> {
        ids.into_iter()
            .map(|id| events(self.0.collect(id)))
            .collect()
    }
    fn collect(&mut self, id: u64) -> Vec<Event> {
        events(self.0.collect(id))
    }
    fn stop(&mut self, py: Python<'_>, id: u64) -> io::Result<Vec<Event>> {
        let s = &mut self.0;
        py.detach(move || s.stop(id)).map(events)
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Scheduler>()?;
    m.add_class::<Supervisor>()
}
