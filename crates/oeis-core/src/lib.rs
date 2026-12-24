pub mod catalog;
pub mod comparison;
pub mod donors;
pub mod exclusion;
pub mod features;
pub mod fit;
pub mod grammar;
pub mod identity;
pub mod language;
pub mod related;
pub mod lowering;
pub mod runtime;
pub mod score;
pub mod simplify;
pub mod tested_cache;
pub mod workers;

pub static GUEST: &[u8] = include_bytes!(env!("OEIS_GUEST_WASM"));

#[cfg(feature = "pyo3")]
mod binding;
#[cfg(feature = "pyo3")]
mod matching;
#[cfg(feature = "pyo3")]
mod retained;
#[cfg(feature = "pyo3")]
mod retained_loops;
#[cfg(feature = "pyo3")]
mod shared_execution;
#[cfg(feature = "pyo3")]
mod training_seal;
