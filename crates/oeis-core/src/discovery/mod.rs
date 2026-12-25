//! State owned by one discovery coordinator.
pub mod admission;
pub mod codec;
pub mod comparison;
#[cfg(feature = "pyo3")]
mod delivery;
pub mod evaluation;
#[cfg(feature = "pyo3")]
mod evidence;
#[cfg(feature = "pyo3")]
mod history;
#[cfg(feature = "pyo3")]
mod learning;
pub mod ledger;
#[cfg(feature = "pyo3")]
mod membership;
#[cfg(feature = "pyo3")]
mod publication;
pub mod receipt;
#[cfg(feature = "pyo3")]
mod recovery;
#[cfg(feature = "pyo3")]
mod review;
pub mod schedule;
pub mod session;
#[cfg(feature = "pyo3")]
pub(crate) mod store;
pub mod workers;
#[cfg(feature = "pyo3")]
use pyo3::prelude::*;
#[cfg(feature = "pyo3")]
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<session::Writer>()?;
    module.add_class::<store::Store>()?;
    publication::register(module)?;
    module.add_function(wrap_pyfunction!(comparison::comparison_outcome, module)?)?;
    module.add_function(wrap_pyfunction!(comparison::detach_audit, module)?)?;
    admission::register(module)?;
    ledger::register(module)?;
    receipt::register(module)?;
    learning::register(module)?;
    delivery::register(module)?;
    review::register(module)?;
    Ok(())
}
