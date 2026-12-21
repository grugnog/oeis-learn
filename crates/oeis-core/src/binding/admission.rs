//! CPU experiment. Packages stay typed from admission through the independent
//! qualification. Python owns durable receipts and the existing observer cut points.
use super::{err, json, terms_from, with_runtime, CatalogReader, InputTerms};
use crate::{
    catalog::Terms,
    comparison, grammar,
    language::parse,
    lowering::{lower, Lowered},
    score, simplify, GUEST,
};
use pyo3::prelude::*;

#[pyclass(frozen)]
struct Pair {
    original: Lowered,
    proposal: Option<Lowered>,
    terms: Terms,
    visible_ground: Option<String>,
}

#[pymethods]
impl Pair {
    fn compare(&self, py: Python<'_>, indices: Vec<String>) -> PyResult<String> {
        let proposal = self
            .proposal
            .as_ref()
            .ok_or_else(|| err("missing proposal"))?;
        py.detach(|| {
            with_runtime(GUEST, |rt| {
                let compared = match &self.visible_ground {
                    Some(ground) => super::visible_trial::compare(
                        rt,
                        &self.original,
                        proposal,
                        &indices,
                        ground,
                        &self.terms,
                    )?,
                    None => comparison::frozen(rt, &self.original, proposal, &indices)?,
                };
                json(&compared)
            })
        })
        .map_err(err)
    }

    fn qualify(
        &self,
        py: Python<'_>,
        reader: &CatalogReader,
        proposed: bool,
        entry: &str,
        revision: &str,
        report: Option<Py<PyAny>>,
    ) -> PyResult<String> {
        let exe = if proposed {
            self.proposal
                .as_ref()
                .ok_or_else(|| err("missing proposal"))?
        } else {
            &self.original
        };
        reader.qualify_bound(py, entry, revision, exe, GUEST, report, Some(&self.terms))
    }
}

fn prepare(
    structure: &str,
    assignment: &[String],
    rules: &crate::runtime::Rules,
) -> Result<(simplify::Normalized, Option<Lowered>), String> {
    let selected = simplify::RULES
        .iter()
        .map(|s| s.to_string())
        .collect::<Vec<_>>();
    let norm = simplify::normalize(structure, Some(&selected), Some(assignment))?;
    let binding = norm
        .assignment
        .as_deref()
        .ok_or("missing normalized assignment")?;
    let candidate = if norm.structure != structure || binding != assignment {
        let (_, ground) = score::grounded(&norm.structure, binding)?;
        let mut package = lower(&parse(&ground, false)?)?;
        package.rules = rules.clone();
        Some(package)
    } else {
        None
    };
    Ok((norm, candidate))
}

#[pyfunction]
#[pyo3(signature = (hooks, structure, assignment, package, visible, ground=None, use_visible=false))]
fn admit(
    py: Python<'_>,
    hooks: &Bound<'_, PyAny>,
    structure: &str,
    assignment: Vec<String>,
    package: &str,
    visible: InputTerms,
    ground: Option<&str>,
    use_visible: bool,
) -> PyResult<Py<PyAny>> {
    let valid = py.detach(|| {
        let (_, expected) = score::grounded(structure, &assignment)?;
        let supplied = super::checked_package(&expected, package)?;
        Ok::<_, String>((expected, supplied))
    });
    let Ok((expected, original)) = valid else {
        return Ok(py.None());
    };
    if ground.is_some_and(|s| s != expected) {
        return Ok(py.None());
    }
    hooks.call_method0("prepared")?;
    let Ok((norm, proposal)) = py.detach(|| prepare(structure, &assignment, &original.rules))
    else {
        // No selection or evidence has escaped. The reference owns the
        // existing interrupted-rewrite diagnostics.
        return Ok(hooks.call_method0("fallback")?.unbind());
    };
    let changed = proposal.as_ref().is_some_and(|p| p != &original);
    let meta = json(&norm).map_err(err)?;
    let proposed = proposal.as_ref().map(json).transpose().map_err(err)?;
    let pair = Py::new(
        py,
        Pair {
            original,
            proposal,
            terms: terms_from(visible),
            visible_ground: use_visible.then(|| expected.clone()),
        },
    )?;
    let verdict = hooks.call_method1("comparison", (meta, proposed, changed, &pair))?;
    let disposition = verdict.extract::<String>()?;
    let use_proposal = pair.get().proposal.is_some()
        && matches!(
            disposition.as_str(),
            "agreement" | "improvement" | "identical"
        );
    hooks.call_method1("qualification", (&pair, use_proposal, disposition))?;
    let selected = if use_proposal {
        norm.structure.as_str()
    } else {
        structure
    };
    let tokens = grammar::encode(&parse(selected, true).map_err(err)?).map_err(err)?;
    let observations = score::thresholds(&expected, &pair.get().terms).map_err(err)?;
    Ok(hooks
        .call_method1("publish", (tokens, json(&observations).map_err(err)?))?
        .unbind())
}

pub(super) fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(admit, module)?)
}
