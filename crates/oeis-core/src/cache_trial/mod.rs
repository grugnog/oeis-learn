//! Explicit CPU trial only. See the phase 12 cache architecture.
mod batch;
#[cfg(feature = "pyo3")]
mod binding;
mod mirror;
#[cfg(feature = "pyo3")]
pub(crate) use binding::register;
