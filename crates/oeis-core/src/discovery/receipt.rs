//! A disposable, verified reply. A receipt authenticates the fragment
//! sequence only. Evidence and the current lease are rechecked at commit.
use crate::workers::transport::{Advance, MAX};

pub const CHUNK: usize = 1 << 20;
pub type Context = (String, String, String, u64, u64, u64);

pub fn collect<'a>(
    context: &Context,
    frames: impl IntoIterator<Item = &'a [u8]>,
    limit: usize,
) -> Result<(Vec<u8>, Vec<u8>), String> {
    let (stage, work, owner, epoch, attempt, cursor) = context;
    let mut receiver = Advance::new(stage, work, owner, *epoch, *attempt, *cursor, CHUNK)?;
    let mut result = Vec::new();
    let mut staged = 0usize;
    for frame in frames {
        staged = staged
            .checked_add(frame.len())
            .ok_or("Advance storage overflow")?;
        if staged > MAX {
            return Err("oversized inline Advance".into());
        }
        let (next, chunk) = receiver.receive(frame)?;
        receiver = next;
        let size = result
            .len()
            .checked_add(chunk.len())
            .ok_or("Advance expansion overflow")?;
        if size > limit {
            return Err("oversized Advance result".into());
        }
        result.try_reserve(chunk.len()).map_err(|e| e.to_string())?;
        result.extend_from_slice(chunk);
    }
    let (_, size, checksum) = receiver.receipt()?;
    if size != result.len() as u64 {
        return Err("invalid Advance byte count".into());
    }
    Ok((result, checksum))
}

#[cfg(feature = "pyo3")]
pub use binding::register;

#[cfg(feature = "pyo3")]
mod binding {
    use super::*;
    use pyo3::{exceptions::PyValueError, prelude::*, types::PyBytes};

    // Retain immutable frames across the call. Detaching here avoids
    // per-frame callbacks and copies while checking the rolling checksum.
    #[pyfunction]
    fn collect_advance(
        py: Python<'_>,
        context: Context,
        frames: Vec<Py<PyBytes>>,
        limit: usize,
    ) -> PyResult<(Vec<u8>, Vec<u8>)> {
        let slices: Vec<_> = frames.iter().map(|f| f.as_bytes(py)).collect();
        py.detach(move || collect(&context, slices, limit))
            .map_err(PyValueError::new_err)
    }

    #[pyfunction]
    fn expand_reply(py: Python<'_>, payload: &[u8], limit: usize) -> PyResult<Vec<u8>> {
        py.detach(|| crate::discovery::codec::decompress(payload, limit))
            .map_err(PyValueError::new_err)
    }

    pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_class::<crate::discovery::workers::PreparedAdvance>()?;
        m.add_function(wrap_pyfunction!(expand_reply, m)?)?;
        m.add_function(wrap_pyfunction!(collect_advance, m)?)
    }
}
