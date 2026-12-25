//! Exact matching against the immutable visible projection.
pub(crate) mod evaluation;
mod ranges;

type Error = Box<dyn std::error::Error + Send + Sync>;
type Result<T> = std::result::Result<T, Error>;
