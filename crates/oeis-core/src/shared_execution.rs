//! Share one exact binding across live consumers. The legacy pool's
//! evictable pages cannot arbitrate concurrent misses, so evaluation leases
//! pin the native owner instead. Only requested indices reach the guest.
use crate::{
    binding::with_runtime,
    lowering::Lowered,
    runtime::{Execution, ExecutionOwner},
};
use pyo3::{exceptions::PyValueError, prelude::*};
use sha2::{Digest, Sha256};
use std::{
    fs::{File, OpenOptions},
    os::unix::fs::FileExt,
    sync::{
        atomic::{AtomicU64, Ordering::Relaxed},
        Arc,
    },
};

#[pyclass(name = "ExecutionOwner", frozen)]
pub(crate) struct PyExecutionOwner(Arc<ExecutionOwner>);

#[pymethods]
impl PyExecutionOwner {
    #[new]
    fn new(
        py: Python<'_>,
        structure: &str,
        assignment: Vec<String>,
        executable: &str,
        guest: &[u8],
    ) -> PyResult<Self> {
        py.detach(|| {
            let exe: Lowered = serde_json::from_str(executable).map_err(|e| e.to_string())?;
            with_runtime(guest, |rt| rt.owner(structure, &assignment, &exe)).map(Self)
        })
        .map_err(PyValueError::new_err)
    }

    fn identity(&self) -> Vec<u8> {
        self.0.identity().to_vec()
    }

    fn execute(&self, py: Python<'_>, indices: Vec<String>) -> PyResult<String> {
        py.detach(|| {
            for index in &indices {
                crate::identity::decimal(index)?;
            }
            let results: Vec<_> = indices.iter().map(|i| self.0.execute(i)).collect();
            serde_json::to_string(&results).map_err(|e| e.to_string())
        })
        .map_err(PyValueError::new_err)
    }

    fn restore(&self, py: Python<'_>, binding: &[u8], records: &str) -> PyResult<()> {
        py.detach(|| {
            let batch: Vec<Execution> = serde_json::from_str(records).map_err(|e| e.to_string())?;
            self.0.restore(binding, &batch)
        })
        .map_err(PyValueError::new_err)
    }

    fn stats(&self) -> PyResult<String> {
        serde_json::to_string(&self.0.stats()).map_err(|e| PyValueError::new_err(e.to_string()))
    }
}

const TERMS: i64 = 128;
const BYTES: usize = 8192;
const SLOTS: u64 = (32 << 20) / BYTES as u64;
const HASH: usize = 32;

#[derive(Default)]
struct PageReads {
    requests: AtomicU64,
    completed: AtomicU64,
}

pub(crate) struct Pages {
    file: File,
    reads: Option<PageReads>,
    hits: AtomicU64,
    writes: AtomicU64,
    bypasses: AtomicU64,
}
impl Pages {
    pub fn open(path: &str) -> std::io::Result<Arc<Self>> {
        let file = OpenOptions::new().read(true).write(true).open(path)?;
        Ok(Arc::new(Self {
            file,
            reads: matches!(
                std::env::var("OEIS_PHASE_TIMING").as_deref(),
                Ok("1" | "summary")
            )
            .then(PageReads::default),
            hits: AtomicU64::new(0),
            writes: AtomicU64::new(0),
            bypasses: AtomicU64::new(0),
        }))
    }
    pub fn traffic(&self) -> Option<serde_json::Value> {
        let reads = self.reads.as_ref()?;
        Some(serde_json::json!({
            "reads": reads.requests.load(Relaxed),
            "read_bytes": reads.completed.load(Relaxed) * BYTES as u64,
            "write_bytes": self.writes.load(Relaxed) * BYTES as u64
        }))
    }
    pub fn stats(&self) -> (u64, u64, u64) {
        (
            self.hits.load(Relaxed),
            self.writes.load(Relaxed),
            self.bypasses.load(Relaxed),
        )
    }
}
pub(crate) struct Program {
    pages: Arc<Pages>,
    key: Vec<u8>,
    slot: u64,
}
impl Program {
    pub fn new(pages: &Arc<Pages>, exe: &Lowered) -> Option<Self> {
        // Only the built-in guest in one worker pool uses this private file.
        if exe.wasm.len() + exe.literals.iter().map(String::len).sum::<usize>() > BYTES / 2 {
            return None;
        }
        let mut key = serde_json::to_vec(&(&exe.rules, &exe.literals, exe.wasm.len())).ok()?;
        key.extend(&exe.wasm);
        if key.len() > BYTES / 2 {
            return None;
        }
        let slot = u64::from_le_bytes(Sha256::digest(&key)[..8].try_into().unwrap());
        Some(Self {
            pages: Arc::clone(pages),
            key,
            slot,
        })
    }
    pub fn stream(&self) -> Stream<'_> {
        Stream {
            program: self,
            number: None,
            values: Vec::new(),
            dirty: false,
            bytes: 0,
        }
    }
}
pub(crate) struct Stream<'a> {
    program: &'a Program,
    number: Option<i64>,
    values: Vec<Option<String>>,
    dirty: bool,
    bytes: usize,
}
impl Stream<'_> {
    fn offset(&self, n: i64) -> u64 {
        (self.program.slot.wrapping_add(n as u64) % SLOTS) * BYTES as u64
    }

    fn read(&self, n: i64) -> Option<Vec<Option<String>>> {
        let mut buf = [0; BYTES];
        let pages = &self.program.pages;
        let result = pages.file.read_exact_at(&mut buf, self.offset(n));
        // A first lookup may hit EOF. Charge logical bytes only for full
        // transfers, including misses and torn slots.
        if let Some(reads) = &pages.reads {
            reads.requests.fetch_add(1, Relaxed);
            if result.is_ok() {
                reads.completed.fetch_add(1, Relaxed);
            }
        }
        result.ok()?;
        let (checksum, data) = buf.split_at(HASH);
        let payload = data
            .strip_prefix(n.to_le_bytes().as_slice())?
            .strip_prefix(self.program.key.as_slice())?;
        // A killed or concurrent writer can leave a torn slot. Validate both
        // complete executable identity and contents before consuming any output.
        if checksum != &Sha256::digest(data)[..] {
            return None;
        }
        let end = payload
            .iter()
            .position(|&b| b == 0)
            .unwrap_or(payload.len());
        let values: Vec<Option<String>> = serde_json::from_slice(&payload[..end]).ok()?;
        (values.len() == TERMS as usize).then_some(values)
    }

    fn flush(&mut self) {
        if !std::mem::take(&mut self.dirty) {
            return;
        }
        let n = self.number.unwrap();
        let pages = &self.program.pages;
        let mut buf = [0; BYTES];
        let (checksum, data) = buf.split_at_mut(HASH);
        data[..8].copy_from_slice(&n.to_le_bytes());
        let end = 8 + self.program.key.len();
        data[8..end].copy_from_slice(&self.program.key);
        if serde_json::to_writer(&mut data[end..], &self.values).is_ok() {
            checksum.copy_from_slice(&Sha256::digest(data));
            if pages.file.write_all_at(&buf, self.offset(n)).is_ok() {
                pages.writes.fetch_add(1, Relaxed);
                return;
            }
        }
        pages.bypasses.fetch_add(1, Relaxed);
    }
    pub fn get(&mut self, index: &str, compute: impl FnOnce() -> Execution) -> (Execution, bool) {
        // Preserve arbitrary precision and noncanonical inputs on the normal path.
        let Ok(i) = index.parse::<i64>() else {
            return (compute(), false);
        };
        if i.to_string() != index {
            return (compute(), false);
        }
        let n = i.div_euclid(TERMS);
        if self.number != Some(n) {
            self.flush();
            self.number = Some(n);
            self.values = self.read(n).unwrap_or_else(|| vec![None; TERMS as usize]);
            self.bytes = self.values.iter().flatten().map(String::len).sum();
        }
        let place = &mut self.values[i.rem_euclid(TERMS) as usize];
        if let Some(value) = place {
            self.program.pages.hits.fetch_add(1, Relaxed);
            return (
                Execution {
                    index: index.into(),
                    outcome: "value".into(),
                    value: Some(value.clone()),
                },
                true,
            );
        }
        let answer = compute();
        if answer.outcome == "value" {
            if let Some(value) = &answer.value {
                if self.bytes + value.len()
                    <= BYTES - HASH - 8 - self.program.key.len() - 5 * TERMS as usize
                {
                    *place = Some(value.clone());
                    self.bytes += value.len();
                    self.dirty = true;
                }
            }
        }
        (answer, false)
    }
}
impl Drop for Stream<'_> {
    fn drop(&mut self) {
        self.flush();
    }
}
