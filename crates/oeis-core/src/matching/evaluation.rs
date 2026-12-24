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
    sync::{Arc, Mutex},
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

type MatchCache = Arc<Mutex<crate::tested_cache::Cache<Arc<ranges::Matches>>>>;

#[pyclass(frozen)]
pub(crate) struct CatalogIndex(Arc<Ranges>, MatchCache);

fn value(ranges: &Ranges, s: &str) -> Demand {
    ranges.value(s).map_or(Demand::Reject, Demand::Value)
}

#[pymethods]
impl CatalogIndex {
    #[new]
    #[pyo3(signature = (path, digest, *, cache_entries=256, cache_bytes=8388608))]
    fn new(
        py: Python<'_>,
        path: &str,
        digest: &str,
        cache_entries: usize,
        cache_bytes: usize,
    ) -> PyResult<Self> {
        py.detach(|| Ranges::open(Path::new(path), digest))
            .map(|r| {
                Self(
                    Arc::new(r),
                    Arc::new(Mutex::new(crate::tested_cache::Cache::new(
                        cache_entries,
                        cache_bytes,
                    ))),
                )
            })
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

    #[pyo3(signature = (structure, assignment, executable, origins, *, policy="ordinary/v1", probe=false))]
    fn start(
        &self,
        py: Python<'_>,
        structure: &str,
        assignment: Vec<String>,
        executable: &str,
        origins: Vec<String>,
        policy: &str,
        probe: bool,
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
            // Scope results to this immutable mapping. Its projection is the
            // visible identity. The caller includes the snapshot and any
            // additional policy versions in the evaluation policy.
            let key = crate::identity::evaluation(owner.identity(), &self.0.projection, policy)
                .map_err(error)?;
            // A survivor list alone omits the inputs that excluded other
            // recipients. A different original can disagree on those inputs.
            let reused = if probe {
                None
            } else {
                self.1.lock().unwrap().get(&key)
            };
            Ok(Evaluation {
                cache: self.1.clone(),
                key,
                reused,
                index: self.0.clone(),
                owner,
                prompts,
                survivors: Vec::new(),
                answers: BTreeMap::new(),
                visible_calls: 0,
            })
        })
    }
}

#[pyclass]
pub(crate) struct Evaluation {
    index: Arc<Ranges>,
    cache: MatchCache,
    key: Vec<u8>,
    reused: Option<Arc<ranges::Matches>>,
    owner: Arc<ExecutionOwner>,
    prompts: BTreeMap<String, Terms>,
    survivors: Vec<String>,
    answers: BTreeMap<String, Execution>,
    visible_calls: u64,
}

struct Slice<'a> {
    owner: &'a ExecutionOwner,
    answers: &'a mut BTreeMap<String, Execution>,
    remaining: usize,
}

impl Slice<'_> {
    fn get(&mut self, index: &str) -> Option<&Execution> {
        if !self.answers.contains_key(index) {
            let (answer, executed) = self.owner.demand(index, self.remaining != 0)?;
            self.remaining -= usize::from(executed);
            self.answers.insert(index.into(), answer);
        }
        self.answers.get(index)
    }
}

#[pymethods]
impl Evaluation {
    #[getter]
    fn identity(&self) -> Vec<u8> {
        self.owner.identity().to_vec()
    }

    fn snapshot(&self, py: Python<'_>) -> PyResult<Py<pyo3::types::PyBytes>> {
        let bytes = py.detach(|| {
            let ledger = self.owner.snapshot().map_err(error)?;
            let recipients = serde_json::to_vec(&self.survivors).map_err(error)?;
            crate::identity::encode("evaluation-slice/v1", &[&self.key, &recipients, &ledger])
                .map_err(error)
        })?;
        Ok(pyo3::types::PyBytes::new(py, &bytes).unbind())
    }

    fn restore(&mut self, data: &[u8]) -> PyResult<()> {
        let fields = crate::identity::decode("evaluation-slice/v1", data).map_err(error)?;
        if fields.len() != 3 || fields[0] != self.key {
            return Err(error("incompatible evaluation slice"));
        }
        let survivors: Vec<String> = serde_json::from_slice(fields[1]).map_err(error)?;
        if survivors.windows(2).any(|pair| pair[0] >= pair[1]) {
            return Err(error("invalid visible membership"));
        }
        self.owner.import(fields[2]).map_err(error)?;
        self.survivors = survivors;
        Ok(())
    }

    fn stats(&self) -> PyResult<String> {
        serde_json::to_string(&self.owner.stats()).map_err(error)
    }

    /// Compare only visible demands already answered by this binding. An
    /// excluded recipient can reveal a lost match even when another survived.
    fn visible_effects(
        &self,
        py: Python<'_>,
        original: &str,
        indices: Vec<String>,
        offset: usize,
    ) -> PyResult<String> {
        use crate::comparison::{record_effect, Effects};

        py.detach(|| {
            let exe: Lowered = serde_json::from_str(original).map_err(error)?;
            if !self.owner.same_limits(&exe.rules) {
                return Err(error("different comparison limits"));
            }
            let indexed = with_runtime(GUEST, |rt| rt.indexed(&exe)).map_err(error)?;
            let mut execute = indexed.stream();
            let mut effects = Effects::new();
            for (ordinal, index) in indices.iter().enumerate() {
                let answer = self
                    .owner
                    .known(index)
                    .ok_or_else(|| error("missing visible answer"))?;
                // A transient failure leaves the original in force. Preserve
                // independent counterexamples in the rest of this slice.
                record_effect(
                    &mut effects,
                    &execute(index),
                    &answer,
                    true,
                    offset + ordinal,
                );
            }
            serde_json::to_string(&effects).map_err(error)
        })
    }

    #[pyo3(signature=(root,revision,entries,*,checkpoint=None,escalating=false,release_completed=false))]
    fn check(
        &self,
        py: Python<'_>,
        root: &str,
        revision: &str,
        entries: Vec<String>,
        checkpoint: Option<&str>,
        escalating: bool,
        release_completed: bool,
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
            let mut checks = match checkpoint {
                None => score::checks::Checks::new(self.owner.clone(), &catalog, requests),
                Some(saved) => {
                    score::checks::Checks::restore(self.owner.clone(), &catalog, requests, saved)
                        .map_err(error)?
                }
            };
            if checkpoint.is_some()
                && (checks.release_completed != release_completed
                    || checks.escalating != escalating && !(escalating && checks.is_suspended()))
            {
                return Err(error("incompatible verifier settings"));
            }
            checks.escalating = escalating;
            checks.release_completed = release_completed;
            Ok(Verification(checks))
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
        let matches = if let Some(ref cached) = self.reused {
            cached.clone()
        } else {
            let result = index.search(|i| {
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
            let finished = Arc::new(result);
            // This covers only the complete catalog match set. Unknown
            // origins and verifier work remain separate obligations.
            if finished.unresolved == 0 {
                self.cache.lock().unwrap().put_checked(
                    self.key.clone(),
                    finished.clone(),
                    finished.retained_bytes(),
                    0,
                );
            }
            finished
        };
        let mut report = json!(&*matches);
        report["reused_set"] = json!(self.reused.is_some());
        self.survivors.clone_from(&matches.survivors);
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
        self.visible_calls += (budget - slice.remaining) as u64;
        report["calls"] = json!(self.visible_calls);
        report["answers"] = json!(self.answers.values().collect::<Vec<_>>());
        Ok(report)
    }
}

#[pyclass]
pub(crate) struct Verification(score::checks::Checks);

#[pymethods]
impl Verification {
    fn checkpoint(&self) -> PyResult<String> {
        self.0.checkpoint().map_err(error)
    }

    fn probe(&mut self, entry: &str, ordinal: usize) -> PyResult<()> {
        self.0.probe(entry, ordinal).map_err(error)
    }

    fn advance(&mut self, py: Python<'_>, budget: usize) -> PyResult<String> {
        if budget == 0 {
            return Err(error("zero verification slice"));
        }
        py.detach(|| serde_json::to_string(&self.0.advance(budget)).map_err(error))
    }
}
