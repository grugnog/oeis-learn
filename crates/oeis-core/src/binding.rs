use crate::{
    catalog::{Catalog, Terms},
    features, fit,
    grammar::{self, Prefix, VOCAB},
    identity,
    language::parse,
    lowering::{lower, Lowered},
    runtime::Runtime,
    score,
    tested_cache::Cache,
    GUEST,
};
use pyo3::{buffer::PyBuffer, exceptions::PyValueError, prelude::*, types::PyBytes};
use serde::Serialize;
use std::{
    cell::RefCell,
    path::Path,
    sync::{Arc, Mutex},
};

type InputTerms = Vec<[String; 2]>;
fn terms_from(row: InputTerms) -> Terms {
    row.into_iter().map(Into::into).collect()
}
pub(crate) fn err(e: impl ToString) -> PyErr {
    let message = e.to_string();
    if message == crate::runtime::PRESSURE {
        pyo3::exceptions::PyBufferError::new_err(message)
    } else {
        PyValueError::new_err(message)
    }
}
fn json<T: Serialize>(x: &T) -> Result<String, String> {
    serde_json::to_string(x).map_err(|e| e.to_string())
}
thread_local! {
    static ENGINE: RefCell<Option<(Vec<u8>, Runtime)>> = const { RefCell::new(None) };
    static FITS: RefCell<Cache<fit::FitResult>> = RefCell::new(Cache::new(4096,8<<20));
}
pub(crate) fn with_runtime<T>(
    guest: &[u8],
    f: impl FnOnce(&mut Runtime) -> Result<T, String>,
) -> Result<T, String> {
    ENGINE.with(|slot| {
        let mut slot = slot.borrow_mut();
        if slot.as_ref().is_none_or(|(g, _)| g.as_slice() != guest) {
            let mut runtime = Runtime::new(guest)?;
            if guest == GUEST
                && std::env::var("OEIS_PHASE_TIMING").as_deref() == Ok("1")
                && std::env::var("OEIS_HANDOFF_METRICS").as_deref() == Ok("1")
            {
                runtime.profile = Some(Arc::default());
            }
            *slot = Some((guest.to_vec(), runtime));
        }
        f(&mut slot.as_mut().unwrap().1)
    })
}
#[pyfunction(pass_module)]
fn build_revision(module: &Bound<'_, PyModule>) -> PyResult<Option<String>> {
    if let Some(revision) = option_env!("OEIS_BUILD_REVISION") {
        return Ok(Some(revision.to_owned()));
    }
    // Container wheels stamp their revision after the native layer is built.
    let binary: std::path::PathBuf = module.getattr("__file__")?.extract()?;
    match std::fs::read_to_string(binary.with_file_name("_build_revision.txt")) {
        Ok(text) => Ok(Some(text.trim().to_owned()).filter(|s| !s.is_empty())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}
#[pyfunction]
fn guest_bytes(py: Python<'_>) -> Bound<'_, PyBytes> {
    PyBytes::new(py, GUEST)
}
#[pyfunction]
fn primes() -> Vec<u32> {
    features::PRIMES.to_vec()
}
#[pyfunction]
fn vocabulary() -> Vec<&'static str> {
    VOCAB.to_vec()
}
#[pyfunction]
fn tokens(source: &str) -> PyResult<String> {
    json(&grammar::encode(&parse(source, true).map_err(err)?).map_err(err)?).map_err(err)
}

#[pyclass]
struct GrammarBatch {
    rows: Vec<Prefix>,
    mask_bytes: Vec<u8>,
}
#[pymethods]
impl GrammarBatch {
    #[new]
    fn new(budgets: Vec<usize>) -> Self {
        Self {
            rows: budgets.into_iter().map(Prefix::new).collect(),
            mask_bytes: Vec::new(),
        }
    }
    fn fill_live_masks(&mut self, py: Python<'_>, destination: PyBuffer<u8>) -> PyResult<()> {
        // Only Rust-owned storage is touched while the GIL is released.
        py.detach(|| {
            self.mask_bytes.clear();
            for row in self.rows.iter().filter(|row| !row.done()) {
                let start = self.mask_bytes.len();
                self.mask_bytes.resize(start + VOCAB.len(), 0);
                let allowed = row.allowed();
                self.mask_bytes[start] = u8::from(allowed.is_empty());
                for token in allowed {
                    self.mask_bytes[start + token] = 1;
                }
            }
        });
        if destination.len_bytes() != self.mask_bytes.len() || !destination.is_c_contiguous() {
            return Err(err(
                "expected a contiguous vocabulary-width mask for each live row",
            ));
        }
        destination.copy_from_slice(py, &self.mask_bytes)
    }
    fn step(&mut self, py: Python<'_>, tokens: Vec<usize>) -> PyResult<bool> {
        py.detach(|| {
            if tokens.len() != self.rows.len() {
                return Err("token batch size mismatch".into());
            }
            for (p, t) in self.rows.iter_mut().zip(tokens) {
                if p.done() && t == 0 {
                    continue;
                }
                p.consume(t)?;
            }
            Ok::<_, String>(self.rows.iter().all(Prefix::done))
        })
        .map_err(err)
    }
    fn finish(&self) -> PyResult<Vec<String>> {
        self.rows.iter().map(|p| p.finish().map_err(err)).collect()
    }
    fn minimums(&self) -> Vec<usize> {
        self.rows.iter().map(Prefix::min_tokens).collect()
    }
}

#[pyfunction]
fn render_batch(
    py: Python<'_>,
    budgets: Vec<usize>,
    histories: Vec<Vec<usize>>,
) -> PyResult<Vec<String>> {
    py.detach(|| {
        if budgets.len() != histories.len() {
            return Err("token batch size mismatch".to_owned());
        }
        histories
            .into_iter()
            .zip(budgets)
            .enumerate()
            .map(|(row, (history, budget))| {
                let mut prefix = Prefix::new(budget);
                for (step, token) in history.into_iter().enumerate() {
                    prefix
                        .consume(token)
                        .map_err(|error| format!("row {row}, step {step}: {error}"))?;
                }
                prefix
                    .finish()
                    .map_err(|error| format!("row {row}: {error}"))
            })
            .collect()
    })
    .map_err(err)
}

#[pyclass]
#[derive(Default)]
pub(crate) struct DonorIndex(pub(crate) crate::donors::Donors);
#[pymethods]
impl DonorIndex {
    #[new]
    fn new() -> Self {
        Self::default()
    }
    fn add(&mut self, entry: String, terms: InputTerms) -> PyResult<()> {
        self.0.insert(entry, terms_from(terms)).map_err(err)
    }
    fn choose(&self, entry: &str, terms: InputTerms, seed: u64) -> PyResult<Option<String>> {
        self.0.select(entry, terms_from(terms), seed).map_err(err)
    }
}
#[pyfunction]
fn clear_tested() {
    FITS.with(|c| *c.borrow_mut() = Cache::new(4096, 8 << 20));
}

#[pyfunction]
fn tested_stats() -> PyResult<String> {
    let fit = FITS.with(|c| c.borrow().stats.clone());
    let mut stats = serde_json::json!({"fit": fit});
    ENGINE.with(|slot| {
        if let Some((_, rt)) = &*slot.borrow() {
            if let Some(profile) = &rt.profile {
                stats["profile.wasm"] = serde_json::json!(profile.as_ref());
            }
        }
    });
    json(&stats).map_err(err)
}

#[pyclass]
struct ComparisonWindow(Mutex<crate::comparison::FullWindow>);

#[pymethods]
impl ComparisonWindow {
    fn advance(&self, py: Python<'_>, limit: usize) -> PyResult<String> {
        py.detach(|| json(self.0.lock().unwrap().advance(limit)?))
            .map_err(err)
    }

    fn checkpoint(&self) -> PyResult<String> {
        self.0.lock().unwrap().checkpoint().map_err(err)
    }

    fn completed(&self, py: Python<'_>, checkpoint: &str) -> PyResult<String> {
        py.detach(|| json(&self.0.lock().unwrap().completed(checkpoint)?))
            .map_err(err)
    }
}

#[pyclass]
struct CatalogReader {
    catalog: Mutex<Catalog>,
}
#[pymethods]
impl CatalogReader {
    #[new]
    fn new(path: &str) -> PyResult<Self> {
        Ok(Self {
            catalog: Mutex::new(Catalog::open(Path::new(path)).map_err(err)?),
        })
    }
    #[getter]
    fn revision(&self) -> String {
        self.catalog.lock().unwrap().revision.clone()
    }
    fn validate_cursor(&self, cursor: &str) -> PyResult<()> {
        self.catalog
            .lock()
            .unwrap()
            .validate_cursor(cursor)
            .map_err(err)
    }
    fn page(&self, py: Python<'_>, after: &str, size: usize) -> PyResult<String> {
        py.detach(|| json(&self.catalog.lock().unwrap().page(after, size)?))
            .map_err(err)
    }
    fn project_page(
        &self,
        py: Python<'_>,
        after: &str,
    ) -> PyResult<(String, Vec<u8>, Vec<(String, String)>, usize)> {
        py.detach(|| self.catalog.lock().unwrap().project_page(after))
            .map_err(err)
    }
    fn prompt(&self, entry: &str) -> PyResult<String> {
        let c = self.catalog.lock().unwrap();
        c.with_visible_prompt(entry, json).flatten().map_err(err)
    }
    fn profile_stats(&self) -> PyResult<String> {
        let c = self.catalog.lock().unwrap();
        match &c.profile {
            Some(values) => json(&*values.borrow()).map_err(err),
            None => Ok("{}".to_string()),
        }
    }
    fn reuse_identity(&self, entry: &str, revision: &str) -> Option<String> {
        self.catalog.lock().unwrap().reuse_identity(entry, revision)
    }
    fn stale_entries(
        &self,
        py: Python<'_>,
        stamps: std::collections::HashMap<String, Option<String>>,
    ) -> std::collections::HashSet<String> {
        py.detach(|| {
            let c = self.catalog.lock().unwrap();
            stamps
                .into_iter()
                .filter_map(|(entry, stamp)| {
                    let fresh = stamp.is_some_and(|s| {
                        !s.is_empty()
                            && c.reuse_identity(&entry, &c.revision).as_deref() == Some(&s)
                    });
                    (!fresh).then_some(entry)
                })
                .collect()
        })
    }
    #[pyo3(signature = (entry, revision, prompt, original, replacement, policy, supplemental, checkpoint=None))]
    fn comparison_window(
        &self,
        py: Python<'_>,
        entry: &str,
        revision: &str,
        prompt: InputTerms,
        original: &str,
        replacement: &str,
        policy: &str,
        supplemental: Vec<String>,
        checkpoint: Option<&str>,
    ) -> PyResult<ComparisonWindow> {
        py.detach(|| {
            let source = self
                .catalog
                .lock()
                .unwrap()
                .published_source(entry, &terms_from(prompt))
                .map_err(|(reason, detail)| format!("{reason}: {detail}"))?;
            if source.receipt().revision != revision {
                return Err("wrong catalog revision".to_string());
            }
            let left = serde_json::from_str(original).map_err(|e| e.to_string())?;
            let right = serde_json::from_str(replacement).map_err(|e| e.to_string())?;
            let mut work = with_runtime(GUEST, |rt| {
                crate::comparison::FullWindow::new(rt, source, &left, &right, policy, supplemental)
            })?;
            if let Some(saved) = checkpoint {
                work.restore(saved)?;
            }
            Ok(ComparisonWindow(Mutex::new(work)))
        })
        .map_err(err)
    }

    // Format 6 stored checked positions, so compare those explicitly, even
    // when the source digest has not changed. For revisions with different
    // bytes, both authenticated streams must establish the common prefix.
    #[pyo3(signature = (entry, prompt, source_id, matched, binding, retries, checked=None, previous=None))]
    fn source_prefix(
        &self,
        py: Python<'_>,
        entry: &str,
        prompt: InputTerms,
        source_id: &str,
        matched: usize,
        binding: &[u8],
        retries: &str,
        checked: Option<Vec<String>>,
        previous: Option<PyRef<'_, CatalogReader>>,
    ) -> PyResult<String> {
        let previous = previous.as_deref();
        py.detach(|| {
            let terms = terms_from(prompt);
            let diagnostic = |(reason, detail): (&str, String)| format!("{reason}: {detail}");
            let mut source = self
                .catalog
                .lock()
                .unwrap()
                .published_source(entry, &terms)
                .map_err(diagnostic)?;
            let receipt = source.receipt().clone();
            let mut old = None;
            let mut limit = matched.min(receipt.count);
            if source_id != receipt.source_id {
                limit = 0;
                if let Some(reader) = previous {
                    let prior = reader
                        .catalog
                        .lock()
                        .unwrap()
                        .published_source(entry, &terms)
                        .map_err(diagnostic)?;
                    if prior.receipt().source_id == source_id && prior.receipt().verified_end {
                        limit = prior.receipt().count.min(receipt.count).min(matched);
                        old = Some(prior);
                    }
                }
            }
            // Never use the position-only projection to compare different
            // originals. In that case both values and indices must agree.
            let run = checked
                .as_deref()
                .filter(|_| source_id == receipt.source_id)
                .and_then(|claims| source.position_prefix(claims, limit));
            let count = if let Some(length) = run {
                length
            } else {
                let mut count = 0;
                while count < limit {
                    let pair = source.pinned_pair(count).map_err(diagnostic)?;
                    if checked
                        .as_ref()
                        .is_some_and(|v| v.get(count) != Some(&pair.0))
                    {
                        break;
                    }
                    if let Some(prior) = old.as_mut() {
                        if prior.pinned_pair(count).map_err(diagnostic)? != pair {
                            break;
                        }
                    }
                    count += 1;
                }
                count
            };
            if let Some(prior) = old.as_ref() {
                prior.verify_current().map_err(diagnostic)?;
            }
            source.verify_current().map_err(diagnostic)?;
            let (usable, checkpoint) =
                score::checks::prefix_checkpoint(binding, &receipt, count, retries)?;
            // A complete re-attestation retains the old permission. A new
            // lease may inherit only attempts its own envelope authorizes.
            let prefix = if source_id == receipt.source_id && count == receipt.count {
                count
            } else {
                usable
            };
            json(&(receipt, prefix, checkpoint))
        })
        .map_err(err)
    }

    fn keyword_records(&self, entry: &str) -> PyResult<String> {
        json(
            &self
                .catalog
                .lock()
                .unwrap()
                .keyword_records(entry)
                .map_err(err)?,
        )
        .map_err(err)
    }
}
#[pyfunction]
fn rewrite_version(rules: Vec<String>) -> PyResult<&'static str> {
    crate::simplify::rule_version(&rules).map_err(err)
}

#[pyfunction(signature=(structure, rules, assignment=None))]
fn normalize(
    structure: &str,
    rules: Vec<String>,
    assignment: Option<Vec<String>>,
) -> PyResult<String> {
    json(&crate::simplify::normalize(structure, &rules, assignment.as_deref()).map_err(err)?)
        .map_err(err)
}

#[pyfunction]
fn frozen_package(structure: &str, assignment: Vec<String>) -> PyResult<String> {
    let (_, ground) = score::grounded(structure, &assignment).map_err(err)?;
    json(&lower(&parse(&ground, false).map_err(err)?).map_err(err)?).map_err(err)
}

#[pyfunction]
fn compare_frozen(
    py: Python<'_>,
    original: &str,
    candidate: &str,
    guest: &[u8],
    indices: Vec<String>,
) -> PyResult<String> {
    py.detach(|| {
        with_runtime(guest, |rt| {
            let a: Lowered = serde_json::from_str(original).map_err(|e| e.to_string())?;
            let b: Lowered = serde_json::from_str(candidate).map_err(|e| e.to_string())?;
            json(&crate::comparison::frozen(rt, &a, &b, &indices)?)
        })
    })
    .map_err(err)
}

#[pyfunction(signature = (structure, assignment, ground=None, executable=None))]
fn validate_assignment(
    structure: &str,
    assignment: Vec<String>,
    ground: Option<&str>,
    executable: Option<&str>,
) -> PyResult<String> {
    let (_, expected) = score::grounded(structure, &assignment).map_err(err)?;
    if ground.is_some_and(|s| s != expected) {
        return Err(err("incompatible fitted ground"));
    }
    if let Some(package) = executable {
        let supplied: Lowered = serde_json::from_str(package).map_err(err)?;
        let mut lowered = lower(&parse(&expected, false).map_err(err)?).map_err(err)?;
        // An admission already queued by the previous writer retains its exact budget.
        if supplied.rules.fuel == 10_000_000 {
            lowered.rules.fuel = supplied.rules.fuel;
        }
        if supplied != lowered {
            return Err(err("incompatible frozen executable"));
        }
    }
    Ok(expected)
}

#[pyfunction]
fn validate_frozen(
    structure: &str,
    assignment: Vec<String>,
    wasm: &[u8],
    literals: Vec<String>,
) -> PyResult<()> {
    identity::validate_frozen(structure, &assignment, wasm, &literals).map_err(err)?;
    Ok(())
}

#[pyfunction]
fn identity_bytes(domain: &str, fields: Vec<Bytes<'_>>) -> PyResult<Vec<u8>> {
    let fields = fields.iter().map(|b| b.as_bytes()).collect::<Vec<_>>();
    identity::encode(domain, &fields).map_err(err)
}

#[pyfunction]
fn receipt_key(domain: &str, fields: Vec<Bytes<'_>>) -> PyResult<String> {
    let fields = fields.iter().map(|b| b.as_bytes()).collect::<Vec<_>>();
    identity::receipt(domain, &fields).map_err(err)
}

#[pyfunction(signature = (content, stored=None))]
fn identity_digest(content: &[u8], stored: Option<&[u8]>) -> PyResult<String> {
    identity::digest(content, stored).map_err(err)
}

#[pyfunction]
fn coverage_seal(
    evaluation: &str,
    policy: &str,
    visible: &[u8],
    fuel: &[u8],
    ordered: &[u8],
) -> PyResult<String> {
    identity::coverage_seal(evaluation, policy, visible, fuel, ordered).map_err(err)
}

#[pyfunction]
fn verdict_receipt(
    evaluation: &str,
    rules: &[u8],
    visible: &[u8],
    source: &str,
    result: &[u8],
) -> PyResult<(String, String)> {
    identity::verdict_receipt(evaluation, rules, visible, source, result).map_err(err)
}

#[pyfunction]
fn prompt_identity(entry: &str, split: &str, terms: InputTerms) -> PyResult<Vec<u8>> {
    identity::prompt(entry, split, &terms_from(terms)).map_err(err)
}

#[pyfunction]
fn binding_identity(
    py: Python<'_>,
    structure: &str,
    assignment: Vec<String>,
    executable: &str,
    guest: &[u8],
) -> PyResult<Vec<u8>> {
    py.detach(|| {
        let exe: Lowered = serde_json::from_str(executable).map_err(|e| e.to_string())?;
        identity::binding(structure, &assignment, &exe, guest)
    })
    .map_err(err)
}

#[pyfunction]
fn evaluation_identity(binding: &[u8], snapshot: &str, policy: &str) -> PyResult<Vec<u8>> {
    identity::evaluation(binding, snapshot, policy).map_err(err)
}

#[pyfunction]
fn draws(py: Python<'_>, budgets: Vec<(usize, u64)>) -> PyResult<Vec<String>> {
    py.detach(|| {
        budgets
            .into_iter()
            .map(|(b, s)| grammar::draw(b, s))
            .collect::<Result<_, _>>()
    })
    .map_err(err)
}
#[pyclass(frozen)]
struct PreparedRow(features::Row);

#[pyfunction(name = "features")]
fn make_features(py: Python<'_>, rows: Vec<InputTerms>) -> PyResult<Vec<PreparedRow>> {
    py.detach(|| {
        rows.into_iter()
            .map(|r| features::prepare_row(&terms_from(r)).map(PreparedRow))
            .collect::<Result<Vec<_>, _>>()
    })
    .map_err(err)
}

type Bytes<'py> = Bound<'py, PyBytes>;
type Bucket<'py> = (usize, Bytes<'py>, Bytes<'py>, Bytes<'py>);

#[pyfunction]
fn pack_features(
    py: Python<'_>,
    rows: Vec<Py<PreparedRow>>,
) -> PyResult<((usize, usize), Vec<Bucket<'_>>, Bytes<'_>, Bytes<'_>)> {
    let batch = py
        .detach(|| {
            let inputs: Vec<_> = rows.iter().map(|r| &r.get().0).collect();
            features::batch(&inputs)
        })
        .map_err(err)?;
    let groups = batch
        .groups
        .into_iter()
        .map(|(width, g)| {
            let indices: Vec<_> = g.indices.into_iter().flat_map(i64::to_ne_bytes).collect();
            (
                width,
                PyBytes::new(py, &indices),
                PyBytes::new(py, &g.bytes),
                PyBytes::new(py, &g.lengths),
            )
        })
        .collect();
    Ok((
        batch.shape,
        groups,
        PyBytes::new(py, &batch.padding),
        PyBytes::new(py, &batch.scalars),
    ))
}
// workers.fit_inputs supplies structure, selected pairs, full visible prompt
// and the ordered subset of positions in that prompt.
type FitRequest = (String, InputTerms, InputTerms, Vec<usize>);

fn fit_one(request: FitRequest, solver: bool) -> fit::FitResult {
    let (source, terms, visible, positions) = request;
    // The process-local cache cannot cross a build, guest, or solver implementation.
    let key = serde_json::to_vec(&(
        "fit/v2",
        &source,
        &terms,
        (visible, positions),
        solver,
        fit::CHECK_WORK_LIMIT,
        option_env!("OEIS_BUILD_REVISION"),
    ))
    .expect("serializable fit inputs");
    FITS.with(|c| {
        let mut cache = c.borrow_mut();
        if let Some(f) = cache.get(&key) {
            return f;
        }
        let f = uncached_fit(source, terms, solver);
        cache.stats.completed_calls += 1;
        if f.outcome != "indeterminate" {
            let bytes = f.structure.capacity()
                + f.assignment
                    .iter()
                    .map(|s| 24 + s.capacity())
                    .sum::<usize>()
                + f.ground.as_ref().map_or(0, String::capacity)
                + f.outcome.capacity();
            cache.put_checked(key, f.clone(), bytes, 1);
        }
        f
    })
}

fn uncached_fit(source: String, terms: InputTerms, solver: bool) -> fit::FitResult {
    let Ok(program) = parse(&source, true) else {
        return fit::FitResult {
            structure: source,
            assignment: vec![],
            ground: None,
            outcome: "invalid_source".into(),
        };
    };
    if !solver && !fit::fast_path(&program) {
        return fit::FitResult {
            structure: program.source,
            assignment: vec![],
            outcome: "needs_solver".into(),
            ground: None,
        };
    }
    fit::fit(&program, &terms_from(terms), solver)
}

#[pyfunction(signature = (jobs, solver, progress=None))]
fn fit_batch(
    py: Python<'_>,
    jobs: Vec<FitRequest>,
    solver: bool,
    progress: Option<&Bound<'_, PyAny>>,
) -> PyResult<Option<String>> {
    if let Some(report) = progress {
        for (index, request) in jobs.into_iter().enumerate() {
            report.call1((index, py.None()))?;
            let result = py.detach(|| json(&fit_one(request, solver))).map_err(err)?;
            report.call1((index, result))?;
        }
        Ok(None)
    } else {
        py.detach(|| {
            let results: Vec<_> = jobs
                .into_iter()
                .map(|request| fit_one(request, solver))
                .collect();
            json(&results).map(Some)
        })
        .map_err(err)
    }
}

#[pyfunction]
fn solver_work_limit() -> u32 {
    fit::CHECK_WORK_LIMIT
}

/// Replay the supplied artifact and limits, with a fresh execution per position.
#[pyfunction]
fn execute_frozen(
    py: Python<'_>,
    executable: &str,
    guest: &[u8],
    indices: Vec<String>,
) -> PyResult<String> {
    py.detach(|| {
        let exe: Lowered = serde_json::from_str(executable).map_err(|e| e.to_string())?;
        with_runtime(guest, |rt| json(&rt.run(&exe, &indices)?))
    })
    .map_err(err)
}

#[pyfunction(signature = (ground, indices))]
fn execute(py: Python<'_>, ground: &str, indices: Vec<String>) -> PyResult<String> {
    py.detach(|| {
        with_runtime(GUEST, |rt| {
            json(&rt.run(&lower(&parse(ground, false)?)?, &indices)?)
        })
    })
    .map_err(err)
}
#[pyfunction(signature = (jobs, accumulator_rows=None, refine_rows=None))]
fn edits(
    py: Python<'_>,
    jobs: Vec<(String, usize, u64, bool)>,
    accumulator_rows: Option<Vec<usize>>,
    refine_rows: Option<Vec<usize>>,
) -> Vec<Option<(String, Vec<usize>)>> {
    py.detach(|| {
        jobs.into_iter()
            .enumerate()
            .map(|(row, (source, length, seed, refit))| {
                if refit {
                    return Some((source, fit::subset(length, seed).ok()?));
                }
                let parent = parse(&source, true).ok()?;
                let edited = if accumulator_rows
                    .as_ref()
                    .is_some_and(|rows| rows.binary_search(&row).is_ok())
                {
                    let edit = if refine_rows
                        .as_ref()
                        .is_some_and(|rows| rows.binary_search(&row).is_ok())
                    {
                        grammar::refined_accumulator_edit
                    } else {
                        grammar::accumulator_edit
                    };
                    edit(&parent, seed, 128).ok()?
                } else {
                    grammar::edit(&parent, seed, 16).ok()?
                };
                Some((edited, (0..length).collect()))
            })
            .collect()
    })
}
#[pyclass]
#[derive(Default)]
struct BestCounts(score::BestVisible);
#[pymethods]
impl BestCounts {
    #[new]
    fn new() -> Self {
        Self::default()
    }
    #[getter]
    fn total(&self) -> usize {
        self.0.total
    }
    fn update(&mut self, counts: Vec<(String, usize)>) -> PyResult<()> {
        self.0.update(counts).map_err(err)
    }
    fn get(&self, entry: &str) -> usize {
        self.0.counts.get(entry).copied().unwrap_or(0)
    }
    fn snapshot(&self) -> std::collections::BTreeMap<String, usize> {
        self.0.counts.clone()
    }
}
#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    crate::workers::binding::register(module)?;
    crate::discovery::register(module)?;
    module.add_class::<crate::related::RelatedIndex>()?;
    module.add_function(wrap_pyfunction!(
        crate::training_seal::training_seal,
        module
    )?)?;
    module.add(
        "DISCOVERY_REWRITE_RULES",
        crate::simplify::discovery_rules(),
    )?;
    module.add_function(wrap_pyfunction!(rewrite_version, module)?)?;
    module.add("DEFAULT_FUEL", crate::runtime::Rules::default().fuel)?;
    module.add_function(wrap_pyfunction!(tested_stats, module)?)?;
    module.add_function(wrap_pyfunction!(clear_tested, module)?)?;
    module.add_function(wrap_pyfunction!(normalize, module)?)?;
    module.add_function(wrap_pyfunction!(compare_frozen, module)?)?;
    module.add_function(wrap_pyfunction!(frozen_package, module)?)?;
    module.add_function(wrap_pyfunction!(validate_assignment, module)?)?;
    module.add_function(wrap_pyfunction!(validate_frozen, module)?)?;
    module.add_function(wrap_pyfunction!(identity_bytes, module)?)?;
    module.add_function(wrap_pyfunction!(receipt_key, module)?)?;
    module.add_function(wrap_pyfunction!(identity_digest, module)?)?;
    module.add("GUEST_SHA256", identity::digest(GUEST, None).map_err(err)?)?;
    module.add("ORIGINAL_POLICY", score::checks::POLICY)?;
    module.add("PREFIX_FUEL", score::checks::PREFIX_FUEL)?;
    module.add("PREFIX_FUEL_V2", score::checks::PREFIX_FUEL_V2)?;
    module.add("VISIBLE_SPLIT", crate::catalog::VISIBLE_SPLIT)?;
    module.add("SOURCE_PARSER", crate::catalog::SOURCE_PARSER)?;
    module.add_function(wrap_pyfunction!(coverage_seal, module)?)?;
    module.add_function(wrap_pyfunction!(verdict_receipt, module)?)?;
    module.add_function(wrap_pyfunction!(prompt_identity, module)?)?;
    module.add_function(wrap_pyfunction!(binding_identity, module)?)?;
    module.add_function(wrap_pyfunction!(evaluation_identity, module)?)?;
    module.add_function(wrap_pyfunction!(edits, module)?)?;
    module.add_function(wrap_pyfunction!(
        crate::matching::evaluation::build_ranges,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(
        crate::matching::evaluation::seal_ranges,
        module
    )?)?;
    module.add_class::<crate::matching::evaluation::CatalogIndex>()?;
    module.add_class::<crate::matching::evaluation::ExecutionPages>()?;
    module.add_class::<crate::matching::evaluation::Evaluation>()?;
    module.add_class::<crate::matching::evaluation::Verification>()?;
    module.add_class::<DonorIndex>()?;
    module.add_class::<BestCounts>()?;
    module.add_class::<crate::retained::ParentPool>()?;
    module.add_class::<GrammarBatch>()?;
    module.add_class::<CatalogReader>()?;
    module.add_class::<ComparisonWindow>()?;
    module.add_function(wrap_pyfunction!(guest_bytes, module)?)?;
    module.add_function(wrap_pyfunction!(build_revision, module)?)?;
    module.add_function(wrap_pyfunction!(tokens, module)?)?;
    module.add_function(wrap_pyfunction!(render_batch, module)?)?;
    module.add_function(wrap_pyfunction!(vocabulary, module)?)?;
    module.add_function(wrap_pyfunction!(primes, module)?)?;
    module.add_function(wrap_pyfunction!(draws, module)?)?;
    module.add_class::<PreparedRow>()?;
    module.add_function(wrap_pyfunction!(make_features, module)?)?;
    module.add_function(wrap_pyfunction!(pack_features, module)?)?;
    module.add_function(wrap_pyfunction!(fit_batch, module)?)?;
    module.add_function(wrap_pyfunction!(solver_work_limit, module)?)?;
    module.add_function(wrap_pyfunction!(score::current_band, module)?)?;
    module.add_function(wrap_pyfunction!(execute, module)?)?;
    module.add_function(wrap_pyfunction!(execute_frozen, module)?)?;
    Ok(())
}
