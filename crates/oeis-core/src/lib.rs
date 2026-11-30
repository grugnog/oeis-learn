#[cfg(feature = "pyo3")]
use pyo3::{prelude::*, types::PyBytes};

pub mod catalog;
pub mod language;

pub static GUEST: &[u8] = include_bytes!(env!("OEIS_GUEST_WASM"));

#[cfg(feature = "pyo3")]
#[pyfunction]
fn guest_bytes(py: Python<'_>) -> Bound<'_, PyBytes> {
    PyBytes::new(py, GUEST)
}

#[cfg(feature = "pyo3")]
#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(guest_bytes, module)?)?;
    Ok(())
}
