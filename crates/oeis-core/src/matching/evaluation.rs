//! One native binding owns every visible demand, including missed origins.
use super::ranges::{self, Demand, Ranges};
use crate::{
    binding::with_runtime,
    catalog::{Catalog, Terms},
    lowering::Lowered,
    runtime::{Execution, ExecutionOwner},
    score, GUEST,
};
use pyo3::{exceptions::PyValueError, prelude::*};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, HashMap, HashSet},
    path::Path,
    sync::Arc,
};

fn error(e: impl ToString) -> PyErr {
    PyValueError::new_err(e.to_string())
}

#[pyfunction]
pub(crate) fn build_ranges(py: Python<'_>, input: &str, output: &str) -> PyResult<()> {
    py.detach(|| ranges::build(Path::new(input), Path::new(output)))
        .map_err(error)
}

// Python builds using older libc headers may lack the Linux seal constants.
#[pyfunction]
pub(crate) fn seal_ranges(path: &str) -> PyResult<()> {
    use rustix::fs::{fcntl_add_seals, SealFlags};
    let file = std::fs::OpenOptions::new().write(true).open(path)?;
    fcntl_add_seals(
        file,
        SealFlags::GROW | SealFlags::SHRINK | SealFlags::WRITE | SealFlags::SEAL,
    )
    .map_err(error)
}

#[pyclass(frozen)]
pub(crate) struct CatalogIndex(Arc<Ranges>);

fn value(ranges: &Ranges, s: &str) -> Demand {
    ranges.value(s).map_or(Demand::Reject, Demand::Value)
}

#[pymethods]
impl CatalogIndex {
    #[new]
    fn new(py: Python<'_>, path: &str, digest: &str) -> PyResult<Self> {
        py.detach(|| Ranges::open(Path::new(path), digest))
            .map(|r| Self(Arc::new(r)))
            .map_err(error)
    }

    #[getter]
    fn projection(&self) -> &str {
        &self.0.projection
    }

    fn residual(&self, spans: Vec<[usize; 3]>) -> PyResult<Vec<String>> {
        self.0.residual(&spans).map_err(error)
    }

    fn prompt(&self, entry: &str) -> PyResult<Option<Terms>> {
        self.0.prompt(entry).map_err(error)
    }

    // Synthetic and recorded outputs exercise the very same index without
    // including WASM compilation or execution in index-only comparisons.
    fn probe(
        &self,
        py: Python<'_>,
        known: Vec<String>,
        outputs: HashMap<String, Option<String>>,
    ) -> PyResult<String> {
        py.detach(|| {
            let known: HashSet<_> = known.into_iter().collect();
            let mut answers = HashMap::new();
            let mut calls = 0;
            let result = self
                .0
                .search(|i| {
                    if let Some(&answer) = answers.get(i) {
                        return Ok(answer);
                    }
                    let answer = outputs
                        .get(i)
                        .ok_or("missing probe result")?
                        .as_ref()
                        .map_or(Demand::Reject, |s| value(&self.0, s));
                    answers.insert(i.to_owned(), answer);
                    calls += usize::from(!known.contains(i));
                    Ok(answer)
                })
                .map_err(error)?;
            let mut report = json!(result);
            report["calls"] = json!(calls);
            Ok(report.to_string())
        })
    }

    fn start(
        &self,
        py: Python<'_>,
        structure: &str,
        assignment: Vec<String>,
        executable: &str,
        origins: Vec<String>,
    ) -> PyResult<Evaluation> {
        py.detach(|| {
            let exe: Lowered = serde_json::from_str(executable).map_err(error)?;
            let owner =
                with_runtime(GUEST, |rt| rt.owner(structure, &assignment, &exe)).map_err(error)?;
            let mut prompts = BTreeMap::new();
            for entry in origins {
                let terms = self
                    .0
                    .prompt(&entry)
                    .map_err(error)?
                    .ok_or_else(|| error("unavailable origin"))?;
                prompts.insert(entry, terms);
            }
            Ok(Evaluation {
                index: self.0.clone(),
                owner,
                prompts,
                survivors: Vec::new(),
                answers: BTreeMap::new(),
            })
        })
    }
}

#[pyclass]
pub(crate) struct Evaluation {
    index: Arc<Ranges>,
    owner: Arc<ExecutionOwner>,
    prompts: BTreeMap<String, Terms>,
    survivors: Vec<String>,
    answers: BTreeMap<String, Execution>,
}

struct Slice<'a> {
    owner: &'a ExecutionOwner,
    answers: &'a mut BTreeMap<String, Execution>,
    remaining: usize,
}

impl Slice<'_> {
    fn get(&mut self, index: &str) -> Option<&Execution> {
        if !self.answers.contains_key(index) {
            let answer = if let Some(a) = self.owner.known(index) {
                a
            } else {
                self.remaining = self.remaining.checked_sub(1)?;
                self.owner.execute(index)
            };
            self.answers.insert(index.into(), answer);
        }
        self.answers.get(index)
    }
}

#[pymethods]
impl Evaluation {
    fn check(
        &self,
        py: Python<'_>,
        root: &str,
        revision: &str,
        entries: Vec<String>,
    ) -> PyResult<Verification> {
        py.detach(|| {
            let mut requests = BTreeMap::new();
            for entry in entries {
                if self.survivors.binary_search(&entry).is_err() {
                    return Err(error("recipient is not an exact survivor"));
                }
                let terms = self
                    .index
                    .prompt(&entry)
                    .map_err(error)?
                    .ok_or_else(|| error("missing prompt"))?;
                requests.insert(entry, terms);
            }
            let catalog = Catalog::open(Path::new(root)).map_err(error)?;
            if catalog.revision != revision {
                return Err(error("changed catalog revision"));
            }
            Ok(Verification(score::checks::Checks::new(
                self.owner.clone(),
                &catalog,
                requests,
            )))
        })
    }

    fn advance(&mut self, py: Python<'_>, budget: usize) -> PyResult<String> {
        if budget == 0 {
            return Err(error("zero work slice"));
        }
        py.detach(|| self.step(budget).map(|v| v.to_string()).map_err(error))
    }
}

impl Evaluation {
    fn step(&mut self, budget: usize) -> super::Result<Value> {
        let index = &self.index;
        self.answers.retain(|_, a| a.outcome != "worker_failure");
        let mut slice = Slice {
            owner: &self.owner,
            answers: &mut self.answers,
            remaining: budget,
        };
        let mut origins = BTreeMap::new();
        let mut observed = HashMap::new();
        for (entry, terms) in &self.prompts {
            let mut answers = Vec::with_capacity(terms.len());
            for (i, _) in terms {
                let Some(a) = slice.get(i) else {
                    break;
                };
                answers.push(a.clone());
            }
            if answers.len() == terms.len() {
                let mut score = json!(score::visible(&answers, terms));
                score["outcomes"] = json!(answers.iter().map(|a| &a.outcome).collect::<Vec<_>>());
                origins.insert(entry, score);
            }
        }
        let matches = index.search(|i| {
            if let Some(&v) = observed.get(i) {
                return Ok(v);
            }
            let demand = match slice.get(i) {
                Some(a) if a.outcome == "value" => {
                    value(index, a.value.as_deref().ok_or("missing returned value")?)
                }
                Some(a) if a.outcome == "invalid_operation" => Demand::Reject,
                _ => Demand::Pending,
            };
            observed.insert(i.to_owned(), demand);
            Ok(demand)
        })?;
        let mut report = json!(matches);
        self.survivors = matches.survivors;
        let unknown: Vec<_> =
            self.prompts
                .values()
                .flatten()
                .map(|(i, _)| i)
                .filter(|i| {
                    !slice.answers.get(*i).is_some_and(|a| {
                        matches!(a.outcome.as_str(), "value" | "invalid_operation")
                    })
                })
                .collect::<std::collections::BTreeSet<_>>()
                .into_iter()
                .collect();
        report["complete"] = json!(matches.unresolved == 0 && unknown.is_empty());
        report["missing_origin_positions"] = json!(unknown);
        report["origins"] = json!(origins);
        report["new_calls"] = json!(budget - slice.remaining);
        report["calls"] = json!(self.owner.stats().calls);
        report["answers"] = json!(self.answers.values().collect::<Vec<_>>());
        Ok(report)
    }
}

#[pyclass]
pub(crate) struct Verification(score::checks::Checks);

#[pymethods]
impl Verification {
    fn advance(&mut self, py: Python<'_>, budget: usize) -> PyResult<String> {
        if budget == 0 {
            return Err(error("zero verification slice"));
        }
        py.detach(|| serde_json::to_string(&self.0.advance(budget)).map_err(error))
    }
}
