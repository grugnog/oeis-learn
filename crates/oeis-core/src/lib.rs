pub mod catalog;
pub mod comparison;
pub mod simplify;
pub mod tested_cache;
pub mod donors;
pub mod features;
pub mod fit;
pub mod grammar;
pub mod language;
pub mod lowering;
#[cfg(feature = "pyo3")]
mod matching;
pub mod runtime;
#[cfg(all(feature = "cache-trial", feature = "pyo3"))]
mod shared_execution;
pub mod score;
pub static GUEST: &[u8] = include_bytes!(env!("OEIS_GUEST_WASM"));

#[cfg(feature = "pyo3")]
mod binding;
#[cfg(all(feature = "cache-trial", any(test, feature = "pyo3")))]
mod cache_trial;
#[cfg(all(feature = "cache-trial", feature = "pyo3"))]
mod retained;
#[cfg(all(feature = "cache-trial", feature = "pyo3"))]
mod retained_loops;
#[cfg(feature = "pyo3")]
mod training_seal;
pub mod workers;
