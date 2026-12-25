use super::{
    scheduler::{self, Obligation, Spans},
    supervisor,
    transport::{Advance, Receipt},
};
use crate::discovery::{
    receipt::Context,
    session::PreparationThread,
    workers::{Assignments, Issued, PreparedAdvance},
};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};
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
    fn open(&mut self, id: u64, lane: String) -> usize {
        self.0.open(id, lane)
    }
    fn select(&self, lane: Option<&str>) -> Vec<scheduler::Batch> {
        self.0.select(lane)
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
    fn complete(&mut self, i: usize, id: u64) -> PyResult<u64> {
        self.0.complete(i, id).ok_or_else(stale)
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
    fn submit(&mut self, stage: &str, handle: u64) -> PyResult<()> {
        self.0
            .submit(stage, handle)
            .then_some(())
            .ok_or_else(|| PyValueError::new_err("unknown worker stage"))
    }
    fn snapshot(&self, stage: &str) -> Vec<u64> {
        self.0.snapshot(stage)
    }
    fn depth(&self, stage: &str) -> usize {
        self.0.depth(stage)
    }
    fn next_stage(&self, lane: &str) -> Option<&'static str> {
        self.0.next_stage(lane)
    }
}
#[derive(IntoPyObject)]
enum Body {
    #[pyo3(transparent)]
    Wire(Vec<u8>),
    #[pyo3(transparent)]
    Prepared(PreparedAdvance),
}
type Event = (
    u64,
    u8,
    u64,
    u64,
    bool,
    Body,
    u64,
    usize,
    Option<u64>,
    (u64, u64, Option<(u64, bool)>, u64),
);
fn events(id: u64, rows: Vec<supervisor::Reply>, issued: &mut Assignments) -> Vec<Event> {
    rows.into_iter()
        .map(|mut r| {
            let checked = if r.event == 2 {
                issued
                    .take(id, r.id)
                    .and_then(|assignment| match assignment {
                        Some(bound) => match r.prepared {
                            Some(job) => {
                                match job.recv().map_err(|_| "preparation thread exited")?? {
                                    Ok(advance) => Ok(Some(advance)),
                                    Err(wire) => {
                                        r.data = wire;
                                        Ok(None)
                                    }
                                }
                            }
                            None => bound.prepare(&r.data, r.stamp),
                        },
                        None => Ok(None),
                    })
            } else {
                if r.event == 7 || r.event == 8 {
                    issued.retire(id);
                }
                Ok(None)
            };
            let body = match checked {
                Ok(Some(ready)) => Body::Prepared(ready),
                Ok(None) => Body::Wire(r.data),
                Err(_) => {
                    // Preserve the prefix. The owner will retire the seat
                    // and return the unstarted suffix to its original queue.
                    r.event = 9;
                    Body::Wire(Vec::new())
                }
            };
            (
                r.id,
                r.event,
                r.at,
                r.elapsed,
                r.started,
                body,
                r.sent,
                r.size,
                r.peak,
                (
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
struct Supervisor(
    supervisor::Supervisor,
    Assignments,
    Option<PreparationThread>,
);
#[pymethods]
impl Supervisor {
    #[new]
    #[pyo3(signature = (measured=false,overlap=false))]
    fn new(measured: bool, overlap: bool) -> io::Result<Self> {
        let helper = overlap.then(PreparationThread::start).transpose()?;
        Ok(Self(
            supervisor::Supervisor::new(measured)?,
            Assignments::default(),
            helper,
        ))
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
                    prepare: None,
                    bytes,
                    replies,
                    wall,
                    fit,
                })
                .collect(),
        )
    }
    fn send_checks(
        &mut self,
        id: u64,
        first: u64,
        batch: Vec<(Vec<u8>, usize, u64, u64)>,
        contexts: Vec<(Context, Vec<u8>, usize)>,
    ) -> PyResult<()> {
        if batch.len() != contexts.len() || batch.iter().any(|r| r.1 != 1) {
            return Err(PyValueError::new_err("invalid evaluation reservation"));
        }
        self.1
            .reserve(
                id,
                first,
                contexts
                    .into_iter()
                    .map(|(context, nonce, limit)| Issued {
                        context,
                        nonce,
                        limit,
                    })
                    .collect(),
            )
            .map_err(PyValueError::new_err)?;
        let requests = batch
            .into_iter()
            .enumerate()
            .map(|(i, (bytes, replies, wall, fit))| {
                let token = first + i as u64;
                let prepare = self.2.as_ref().and_then(|thread| {
                    self.1
                        .lookup(id, token)
                        .map(|issued| (token, issued, thread.endpoint()))
                });
                supervisor::Request {
                    bytes,
                    replies,
                    wall,
                    fit,
                    prepare,
                }
            })
            .collect();
        if let Err(e) = self.0.send(id, requests) {
            self.1.retire(id);
            return Err(e.into());
        }
        Ok(())
    }
    fn collect_many(&mut self, py: Python<'_>, ids: Vec<u64>) -> Vec<Vec<Event>> {
        py.detach(|| {
            ids.into_iter()
                .map(|id| events(id, self.0.collect(id), &mut self.1))
                .collect()
        })
    }
    fn collect(&mut self, py: Python<'_>, id: u64) -> Vec<Event> {
        py.detach(|| events(id, self.0.collect(id), &mut self.1))
    }
    fn stop(&mut self, py: Python<'_>, id: u64) -> io::Result<Vec<Event>> {
        py.detach(|| {
            let result = self.0.stop(id).map(|rows| events(id, rows, &mut self.1));
            self.1.retire(id);
            result
        })
    }
}

fn advance_error(context: &str, detail: &str) -> PyErr {
    PyValueError::new_err(format!("{context} {detail}"))
}

// Preserve the callback exception, its cause and traceback even when the
// callback controls the exception type and rejects diagnostic annotations.
fn annotate(py: Python<'_>, error: PyErr, context: &str) -> PyErr {
    let _ = error.add_note(py, context);
    error
}

/// Hand off one frame at a time. Backpressure or sender failure stops the
/// stream immediately. This end receipt alone is not an acknowledgment.
#[pyfunction(signature = (stage, work_id, owner, lease_epoch, attempt, cursor, payload, send, max_bytes=1048576))]
#[allow(clippy::too_many_arguments)]
fn advance_frames(
    stage: &str,
    work_id: &str,
    owner: &str,
    lease_epoch: u64,
    attempt: u64,
    cursor: u64,
    payload: &[u8],
    send: &Bound<'_, PyAny>,
    max_bytes: usize,
) -> PyResult<Receipt> {
    let mut stream = Advance::new(
        stage,
        work_id,
        owner,
        lease_epoch,
        attempt,
        cursor,
        max_bytes,
    )
    .map_err(PyValueError::new_err)?;
    for chunk in payload.chunks(max_bytes).chain(std::iter::once(&[][..])) {
        let frame = stream
            .encode(chunk)
            .map_err(|e| advance_error(&stream.context, &e))?;
        send.call1((frame,))
            .map_err(|e| annotate(send.py(), e, &stream.context))?;
    }
    stream.receipt().map_err(PyValueError::new_err)
}

#[pyclass]
struct AdvanceReceiver {
    context: String,
    stream: Option<Advance>,
}

#[pymethods]
impl AdvanceReceiver {
    #[new]
    #[pyo3(signature = (stage, work_id, owner, lease_epoch, attempt, cursor, max_bytes=1048576))]
    fn new(
        stage: &str,
        work_id: &str,
        owner: &str,
        lease_epoch: u64,
        attempt: u64,
        cursor: u64,
        max_bytes: usize,
    ) -> PyResult<Self> {
        let stream = Advance::new(
            stage,
            work_id,
            owner,
            lease_epoch,
            attempt,
            cursor,
            max_bytes,
        )
        .map_err(PyValueError::new_err)?;
        Ok(Self {
            context: stream.context.clone(),
            stream: Some(stream),
        })
    }

    /// Only stage verified bytes. Any error consumes this incarnation.
    fn push(&mut self, frame: &[u8], stage_chunk: &Bound<'_, PyAny>) -> PyResult<bool> {
        let stream = self
            .stream
            .take()
            .ok_or_else(|| advance_error(&self.context, "closed Advance stream"))?;
        let (stream, chunk) = stream
            .receive(frame)
            .map_err(|e| advance_error(&self.context, &e))?;
        if !chunk.is_empty() {
            stage_chunk
                .call1((PyBytes::new(stage_chunk.py(), chunk),))
                .map_err(|e| annotate(stage_chunk.py(), e, &self.context))?;
        }
        self.stream = Some(stream);
        Ok(chunk.is_empty())
    }

    /// The publisher must recheck the lease, commit staged bytes and successor
    /// atomically, and return the nonempty durable receipt to acknowledge.
    fn finish(&mut self, persist: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
        let end = self
            .stream
            .take()
            .ok_or_else(|| advance_error(&self.context, "closed Advance stream"))?
            .receipt()
            .map_err(|e| advance_error(&self.context, &e))?;
        let ack = persist
            .call1(end)
            .map_err(|e| annotate(persist.py(), e, &self.context))?;
        let bytes = ack
            .cast::<PyBytes>()
            .ok()
            .map(|b| b.as_bytes())
            .filter(|b| !b.is_empty())
            .ok_or_else(|| advance_error(&self.context, "missing durable successor receipt"))?;
        Ok(bytes.to_vec())
    }
}

#[pymethods]
impl Obligation {
    #[new]
    fn from_parts(
        work_id: String,
        versions: Vec<u8>,
        queue: String,
        cursor: u64,
        spans: Spans,
        refs: Vec<Vec<u8>>,
    ) -> PyResult<Self> {
        Self::new(work_id, versions, queue, cursor, spans, refs).map_err(PyValueError::new_err)
    }
    #[staticmethod]
    fn restore(blob: &[u8]) -> PyResult<Self> {
        Self::decode(blob).map_err(PyValueError::new_err)
    }
    fn to_bytes(&self) -> PyResult<Vec<u8>> {
        self.encode().map_err(PyValueError::new_err)
    }
    #[getter]
    fn work_id(&self) -> &str {
        &self.id
    }
    #[getter]
    fn demand(&self) -> &str {
        &self.demand
    }
    #[getter]
    fn versions(&self) -> &[u8] {
        &self.versions
    }
    #[getter]
    fn queue(&self) -> &str {
        &self.queue
    }
    #[getter]
    fn cursor(&self) -> u64 {
        self.cursor
    }
    #[getter]
    fn spans(&self) -> Spans {
        self.spans.clone()
    }
    #[getter]
    fn refs(&self) -> Vec<Vec<u8>> {
        self.refs.clone()
    }
    fn continued(
        &self,
        cursor: u64,
        limit: u64,
        queue: String,
        spans: Spans,
        refs: Vec<Vec<u8>>,
    ) -> PyResult<Self> {
        self.successor(cursor, limit, queue, spans, refs)
            .map_err(PyValueError::new_err)
    }
    fn partition(&self, child: String, count: u64) -> PyResult<(Self, Self)> {
        self.split(child, count).map_err(PyValueError::new_err)
    }
    fn combine(&self, other: &Self) -> PyResult<Self> {
        self.merge(other).map_err(PyValueError::new_err)
    }
    fn contains(&self, request: &Self) -> PyResult<bool> {
        self.includes(request).map_err(PyValueError::new_err)
    }
}

#[pyfunction]
fn reserved_queue(turn: u64) -> Option<&'static str> {
    scheduler::reserved_queue(turn)
}

#[pyfunction]
fn work_transition(
    previous: supervisor::LeaseState,
    event: &str,
    now: u64,
    allowances: Vec<u64>,
) -> PyResult<supervisor::LeaseState> {
    supervisor::work_transition(previous, event, now, &allowances).map_err(PyValueError::new_err)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(advance_frames, m)?)?;
    m.add_class::<AdvanceReceiver>()?;
    m.add_class::<Obligation>()?;
    m.add_function(wrap_pyfunction!(reserved_queue, m)?)?;
    m.add_function(wrap_pyfunction!(work_transition, m)?)?;
    m.add_class::<Scheduler>()?;
    m.add_class::<Supervisor>()
}
