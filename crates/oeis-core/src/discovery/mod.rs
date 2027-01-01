//! State owned by one discovery coordinator.
#[cfg(feature = "pyo3")]
pub(crate) mod active;
pub mod admission;
pub mod codec;
pub mod comparison;
#[cfg(feature = "pyo3")]
mod continuation;
#[cfg(feature = "pyo3")]
mod delivery;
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
mod migration;
#[cfg(feature = "pyo3")]
pub(crate) use migration::publish::proposal_view;
#[cfg(feature = "pyo3")]
mod objects;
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
pub mod variety;
pub mod workers;
#[cfg(feature = "pyo3")]
use pyo3::prelude::*;
#[cfg(feature = "pyo3")]
pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("EVIDENCE_BYTES", active::LIMIT)?;
    module.add_function(wrap_pyfunction!(active::active_decodes, module)?)?;
    module.add_class::<session::Writer>()?;
    module.add_class::<store::Store>()?;
    module.add_class::<store::SelectorReceipts>()?;
    module.add_class::<migration::MigrationReader>()?;
    module.add_class::<migration::templates::TemplateRanges>()?;
    module.add_function(wrap_pyfunction!(
        migration::templates::verify_template_ranges,
        module
    )?)?;
    module.add_class::<migration::chunk::MigrationDecisions>()?;
    module.add_function(wrap_pyfunction!(
        migration::chunk::publication_limits,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::chunk::publication_static,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::chunk::publication_counters,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::chunk::check_publication_limits,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::checks::migration_indices_increase,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(migration::checks::assess_prefix, module)?)?;
    module.add_function(wrap_pyfunction!(
        migration::checks::attempted_entry,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::chunk::publication_chunk,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::live_occurrences,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::imported_digest,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::transition_digest,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::transition_templates,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::maintenance_digest,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::current::import_index_digest,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::publish::install_occurrences,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        migration::publish::recover_publication,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(migration::publish::record_offer, module)?)?;
    module.add_function(wrap_pyfunction!(
        migration::publish::record_occurrence,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(objects::create_evidence_store, module)?)?;
    module.add_function(wrap_pyfunction!(objects::intern_evidence, module)?)?;
    module.add_function(wrap_pyfunction!(objects::read_evidence, module)?)?;
    module.add_function(wrap_pyfunction!(objects::pack_positions, module)?)?;
    module.add_function(wrap_pyfunction!(objects::unpack_positions, module)?)?;
    module.add_function(wrap_pyfunction!(objects::position_run, module)?)?;
    module.add_function(wrap_pyfunction!(objects::evidence_rows, module)?)?;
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
