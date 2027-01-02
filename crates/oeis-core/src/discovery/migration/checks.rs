//! Decide exactly what the authenticated prefix can attest. The catalog
//! reader already compares the two ordered sources in Rust. Keep only
//! borrowed references to the potentially large proof and retry history.
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyDict, PyList},
};

/// Check the historical strings without materializing another list or
/// imposing a machine integer limit on a sparse layout.
#[pyfunction]
pub fn migration_indices_increase(indices: &Bound<'_, PyList>) -> PyResult<bool> {
    let invalid = || PyValueError::new_err("invalid qualification integer");
    let mut previous: Option<Bound<'_, PyAny>> = None;
    for item in indices.iter() {
        let text = item.extract::<&str>().map_err(|_| invalid())?;
        crate::identity::decimal(text).map_err(|_| invalid())?;
        if let Some(old) = &previous {
            if !super::super::evidence::before(old.extract::<&str>()?, text) {
                return Ok(false);
            }
        }
        previous = Some(item);
    }
    Ok(true)
}

#[pyfunction]
pub fn assess_prefix<'py>(
    py: Python<'py>,
    previous: &Bound<'py, PyAny>,
    coverage: &Bound<'py, PyAny>,
    prefix: u64,
    visible: u64,
) -> PyResult<(&'static str, Option<Bound<'py, PyDict>>)> {
    if !coverage.get_item("verified_end")?.is_truthy()? {
        return Ok(("main_only", None));
    }
    let source = coverage.get_item("source_id")?;
    let count = coverage.get_item("count")?.extract::<u64>()?;
    let matched = previous.get_item("matched")?.extract::<u64>()?;
    if !source.eq(previous.get_item("source_id")?)? {
        let reason = if prefix == matched && count > prefix {
            "extension"
        } else {
            "changed_source"
        };
        return Ok((reason, None));
    }
    let fields = previous.cast::<PyDict>()?;
    if let Some(old) = fields.get_item("coverage")? {
        if !old
            .get_item("pair_digest")?
            .eq(coverage.get_item("pair_digest")?)?
        {
            return Ok(("changed_pairs", None));
        }
    }
    if previous.get_item("stop_reason")?.eq("cap")? {
        return Ok(("legacy_cap", None));
    }
    if !previous.get_item("source_end")?.is_truthy()? || prefix != count || matched != count {
        return Ok(("incomplete_coverage", None));
    }
    if count < 20 || count <= visible {
        return Ok(("below_minimum", None));
    }
    let held_out = count - visible;
    if count > i64::MAX as u64 {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "invalid coverage count",
        ));
    }
    let result = PyDict::new(py);
    result.set_item("source_id", source)?;
    result.set_item("matched", count)?;
    result.set_item("executed", count)?;
    result.set_item("held_out", held_out)?;
    result.set_item("first_failure", py.None())?;
    result.set_item("first_unresolved", py.None())?;
    result.set_item("source_end", true)?;
    result.set_item("stop_reason", "source_end")?;
    result.set_item("eligible", true)?;
    result.set_item("weight", crate::score::evidence_weight(held_out))?;
    result.set_item("coverage", coverage)?;
    result.set_item(
        "retries",
        fields
            .get_item("retries")?
            .unwrap_or_else(|| PyList::empty(py).into_any()),
    )?;
    for key in ["allowance", "sparse", "grants", "inherited"] {
        if let Some(value) = fields.get_item(key)? {
            result.set_item(key, value)?;
        }
    }
    Ok(("verified_end", Some(result)))
}

// Format 6 identifies a cross-target admission via source_entry. Current
// proposals identify it via the attempted prompt. Missing prompts still
// need their original identity for later repairs.
#[pyfunction]
pub fn attempted_entry(
    origin: &Bound<'_, PyDict>,
    attempt: &Bound<'_, PyDict>,
    recipient: String,
) -> PyResult<String> {
    for field in ["attempted_entry", "source_entry"] {
        if let Some(value) = origin.get_item(field)? {
            if value.is_truthy()? {
                return value.extract();
            }
        }
    }
    if let Some(prompt) = attempt.get_item("prompt")? {
        if prompt.is_truthy()? {
            if let Some(value) = prompt.cast::<PyDict>()?.get_item("entry")? {
                if value.is_truthy()? {
                    return value.extract();
                }
            }
        }
    }
    Ok(recipient)
}
