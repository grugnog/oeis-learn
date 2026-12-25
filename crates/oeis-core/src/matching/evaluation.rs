//! One native binding owns every visible demand, including missed origins.
use super::ranges::{self, Demand, Ranges};
use crate::{
    binding::{err as error, with_runtime},
    catalog::{Catalog, Terms},
    lowering::Lowered,
    runtime::{Execution, ExecutionOwner, PageStore},
    score, GUEST,
};
use pyo3::prelude::*;
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, HashMap, HashSet},
    path::Path,
    sync::{Arc, Mutex},
};

const CACHE_BYTES: i64 = 128 << 20;
const RESIDENT_BYTES: usize = 8 << 20;

#[pyclass(frozen)]
pub(crate) struct ExecutionPages(Arc<PageStore>);

#[pymethods]
impl ExecutionPages {
    #[new]
    #[pyo3(signature = (path, max_bytes=CACHE_BYTES, resident_bytes=RESIDENT_BYTES))]
    fn new(py: Python<'_>, path: &str, max_bytes: i64, resident_bytes: usize) -> PyResult<Self> {
        py.detach(|| PageStore::open(path, max_bytes, resident_bytes))
            .map(Self)
            .map_err(error)
    }

    fn resident_bytes(&self) -> usize {
        self.0.resident_bytes()
    }

    fn take_counters(&self) -> BTreeMap<&'static str, u64> {
        self.0.take_counters()
    }

    fn occupancy(&self, py: Python<'_>) -> PyResult<(i64, i64, i64)> {
        py.detach(|| self.0.occupancy()).map_err(error)
    }

    fn bytes(&self, py: Python<'_>) -> PyResult<i64> {
        py.detach(|| self.0.bytes()).map_err(error)
    }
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

#[derive(PartialEq)]
struct Completed {
    matches: Arc<ranges::Matches>,
    answers: Vec<Execution>,
}

type MatchCache = Arc<Mutex<crate::tested_cache::Cache<Arc<Completed>>>>;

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
            let cached = self.1.lock().unwrap().get(&key);
            if let Some(hit) = cached.as_ref() {
                owner
                    .restore(owner.identity(), &hit.answers)
                    .map_err(error)?;
            }
            let reused = cached.filter(|_| !probe).map(|hit| hit.matches.clone());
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
                allowance: 0,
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
    allowance: usize,
}

impl Evaluation {
    fn page_digest(&self, entries: &[String]) -> Result<String, String> {
        let members = serde_json::to_vec(entries).map_err(|e| e.to_string())?;
        crate::identity::digest(
            &crate::identity::encode("visible-recipients/v1", &[&self.key, &members])?,
            None,
        )
    }
}

struct Slice<'a> {
    owner: &'a ExecutionOwner,
    answers: &'a mut BTreeMap<String, Execution>,
    remaining: usize,
    allowance: usize,
}

impl Slice<'_> {
    fn get(&mut self, index: &str) -> Option<&Execution> {
        if !self.answers.contains_key(index) {
            let (answer, calls) = self
                .owner
                .demand_tiers(index, self.allowance, self.remaining);
            self.remaining -= calls;
            self.answers.insert(index.into(), answer?);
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

    /// The publisher protects live execution pages by obligation ID.
    #[pyo3(signature = (path, work, live=None))]
    fn share(&self, path: &Bound<'_, PyAny>, work: &str, live: Option<Py<PyAny>>) -> PyResult<()> {
        let store = if let Ok(pages) = path.extract::<PyRef<'_, ExecutionPages>>() {
            pages.0.clone()
        } else {
            ExecutionPages::new(
                path.py(),
                &path.extract::<String>()?,
                CACHE_BYTES,
                RESIDENT_BYTES,
            )?
            .0
        };
        let lookup = live.map(|callback| {
            Arc::new(move |candidates: Vec<String>| {
                Python::attach(|py| {
                    callback
                        .bind(py)
                        .call1((candidates,))
                        .and_then(|response| response.extract::<Vec<String>>())
                        .map_err(|e| e.to_string())
                })
            }) as Arc<dyn Fn(Vec<String>) -> Result<Vec<String>, String> + Send + Sync>
        });
        self.owner.share(store, work, lookup).map_err(error)
    }

    fn allowance(&mut self, level: usize) -> PyResult<()> {
        if level > 3 || level < self.allowance {
            return Err(error("incompatible execution allowance"));
        }
        if level != self.allowance {
            self.answers.clear();
            self.reused = None;
            self.allowance = level;
        }
        Ok(())
    }

    /// A successor has no qualification authority. Distinguish actual
    /// optional executions from answers already supplied by a sibling.
    fn predict(&self, py: Python<'_>, indices: Vec<String>) -> PyResult<String> {
        py.detach(|| {
            self.owner.with_pages(None, || {
                let mut answers = Vec::new();
                for index in indices {
                    crate::identity::decimal(&index)?;
                    answers.push(self.owner.predict(&index));
                }
                serde_json::to_string(&answers).map_err(|e| e.to_string())
            })
        })
        .map_err(error)
    }

    /// Bind each immutable membership page to this evaluation once. Readers
    /// can reopen a page without decoding every other recipient on each yield.
    fn membership(&self, entries: Vec<String>) -> PyResult<String> {
        if entries
            .iter()
            .any(|e| self.survivors.binary_search(e).is_err())
        {
            return Err(error("recipient is not an exact survivor"));
        }
        self.page_digest(&entries).map_err(error)
    }

    fn open_membership(&mut self, entries: Vec<String>, digest: &str) -> PyResult<()> {
        if entries.windows(2).any(|p| p[0] >= p[1])
            || self.page_digest(&entries).map_err(error)? != digest
        {
            return Err(error("incompatible membership page"));
        }
        self.survivors = entries;
        Ok(())
    }

    #[pyo3(signature = (*, paged=false))]
    fn snapshot(&self, py: Python<'_>, paged: bool) -> PyResult<Py<pyo3::types::PyBytes>> {
        let bytes = py.detach(|| {
            let ledger = self.owner.snapshot().map_err(error)?;
            let entries = if paged { &[][..] } else { &self.survivors[..] };
            let recipients = serde_json::to_vec(entries).map_err(error)?;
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
            let bound: crate::comparison::BoundProgram =
                serde_json::from_str(original).map_err(error)?;
            if !self.owner.same_limits(&bound.executable.rules) {
                return Err(error("different comparison limits"));
            }
            let left = with_runtime(GUEST, |rt| bound.owner(rt)).map_err(error)?;
            self.owner
                .with_pages(Some(&left), || {
                    let mut effects = Effects::new();
                    for (ordinal, index) in indices.iter().enumerate() {
                        let answer = self.owner.known(index).ok_or("missing visible answer")?;
                        record_effect(
                            &mut effects,
                            &left.compare(index, &self.owner),
                            &answer,
                            true,
                            offset + ordinal,
                        );
                    }
                    serde_json::to_string(&effects).map_err(|e| e.to_string())
                })
                .map_err(error)
        })
    }

    #[pyo3(signature=(root,revision,entries,*,checkpoint=None,escalating=false,release_completed=false,allowance=0))]
    fn check(
        &self,
        py: Python<'_>,
        root: &str,
        revision: &str,
        entries: Vec<String>,
        checkpoint: Option<&str>,
        escalating: bool,
        release_completed: bool,
        allowance: usize,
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
            if allowance > 3
                || allowance < checks.allowance
                || checkpoint.is_some()
                    && checks.escalating != escalating
                    && !(escalating && checks.is_suspended())
            {
                return Err(error("incompatible verifier settings"));
            }
            checks.escalating = escalating;
            checks.allowance = allowance;
            checks.release_completed = release_completed;
            Ok(Verification(checks))
        })
    }

    fn advance(&mut self, py: Python<'_>, budget: usize) -> PyResult<String> {
        if budget == 0 {
            return Err(error("zero work slice"));
        }
        let owner = self.owner.clone();
        py.detach(|| {
            owner.with_pages(None, || {
                self.step(budget)
                    .map(|v| v.to_string())
                    .map_err(|e| e.to_string())
            })
        })
        .map_err(error)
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
            allowance: self.allowance,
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
            if finished.unresolved == 0 && self.allowance == 0 {
                // Only actual visible demands enter this bounded cache.
                // A future origin must independently score every position,
                // including positions not needed to reject its layout.
                let answers: Vec<_> = slice
                    .answers
                    .values()
                    .filter(|a| a.outcome != "worker_failure")
                    .cloned()
                    .collect();
                let bytes = answers.capacity() * std::mem::size_of::<Execution>()
                    + answers
                        .iter()
                        .map(|a| {
                            a.index.capacity()
                                + a.outcome.capacity()
                                + a.value.as_ref().map_or(0, String::capacity)
                        })
                        .sum::<usize>();
                self.cache.lock().unwrap().put_checked(
                    self.key.clone(),
                    Arc::new(Completed {
                        matches: finished.clone(),
                        answers,
                    }),
                    finished.retained_bytes().saturating_add(bytes),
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
        if self.answers.values().any(|a| a.outcome == "worker_failure") {
            report["worker_failure"] = json!(true);
        }
        report["answers"] = json!(self.answers.values().collect::<Vec<_>>());
        Ok(report)
    }
}

#[pyclass]
pub(crate) struct Verification(score::checks::Checks);

#[pymethods]
impl Verification {
    fn suspend_from(&self, saved: &str, entry: &str) -> PyResult<(String, usize)> {
        self.0.suspend_from(saved, entry).map_err(error)
    }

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
        let owner = self.0.owner.clone();
        py.detach(|| {
            owner.with_pages(None, || {
                serde_json::to_string(&self.0.advance(budget)).map_err(|e| e.to_string())
            })
        })
        .map_err(error)
    }
}
