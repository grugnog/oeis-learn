use crate::{
    catalog::{Catalog, Terms},
    features, fit,
    grammar::{self, Prefix, VOCAB},
    language::parse,
    lowering::{lower, Lowered},
    runtime::{Execution, Runtime},
    matching::{Builder, Index},
    score, GUEST,
};
use pyo3::{buffer::PyBuffer, exceptions::PyValueError, prelude::*, types::PyBytes};
use serde::Serialize;
use std::{cell::RefCell, path::Path, sync::Mutex};

type InputTerms = Vec<[String; 2]>;
fn terms_from(row: InputTerms) -> Terms {
    row.into_iter().map(Into::into).collect()
}
fn err(e: impl ToString) -> PyErr {
    PyValueError::new_err(e.to_string())
}
fn json<T: Serialize>(x: &T) -> Result<String, String> {
    serde_json::to_string(x).map_err(|e| e.to_string())
}
thread_local! {static ENGINE:RefCell<Option<(Vec<u8>,Runtime)>>=const{RefCell::new(None)};}
fn with_runtime<T>(
    guest: &[u8],
    f: impl FnOnce(&mut Runtime) -> Result<T, String>,
) -> Result<T, String> {
    ENGINE.with(|slot| {
        let mut slot = slot.borrow_mut();
        if slot.as_ref().is_none_or(|(g, _)| g.as_slice() != guest) {
            *slot = Some((guest.to_vec(), Runtime::new(guest)?));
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
#[pyfunction]
fn program_bits(source: &str, assignment: Vec<String>) -> PyResult<usize> {
    let bits = grammar::encode_bits(source, &assignment).map_err(err)?;
    let (decoded, values) = grammar::decode_bits(&bits).map_err(err)?;
    if decoded != source || values != assignment {
        return Err(err("writer bit reconstruction failed"));
    }
    Ok(bits.len())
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
            return Err(err("expected a contiguous vocabulary-width mask for each live row"));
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
}
#[pyclass]
#[derive(Default)]
struct DonorIndex(crate::donors::Donors);
#[pymethods]
impl DonorIndex {
    #[new]
    fn new() -> Self { Self::default() }
    fn add(&mut self, entry: String, terms: InputTerms) -> PyResult<()> {
        self.0.insert(entry, terms_from(terms)).map_err(err)
    }
    fn choose(&self, entry: &str, terms: InputTerms, seed: u64) -> PyResult<Option<String>> {
        self.0.select(entry, terms_from(terms), seed).map_err(err)
    }
}
#[pyclass]
struct VisibleIndexBuilder(Mutex<Builder>);
#[pymethods]
impl VisibleIndexBuilder {
    #[new]
    fn new(catalog: &str, file: &str) -> PyResult<Self> {
        Ok(Self(Mutex::new(Builder::new(Path::new(catalog), Path::new(file)).map_err(err)?)))
    }
    fn step(&self, py: Python<'_>) -> PyResult<bool> {
        py.detach(|| self.0.lock().unwrap().step()).map_err(err)
    }
}

fn visible_output(rt: &mut Runtime, ground: &str, terms: &Terms) -> Result<(Lowered, Vec<Execution>), String> {
    let exe = lower(&parse(ground, false)?)?;
    let answers = rt.run(&exe, &terms.iter().map(|(i, _)| i.clone()).collect::<Vec<_>>())?;
    Ok((exe, answers))
}

type VisibleResult = (Lowered, Vec<Execution>, score::VisibleScore);
use crate::tested_cache::Cache;
thread_local! {
    static FITS: RefCell<Cache<fit::FitResult>> = RefCell::new(Cache::new(4096,8<<20));
    static VISIBLE: RefCell<Cache<VisibleResult>> = RefCell::new(Cache::new(32,8<<20));
}

#[pyfunction]
fn clear_tested() {
    FITS.with(|c| *c.borrow_mut()=Cache::new(4096,8<<20));
    VISIBLE.with(|c| *c.borrow_mut()=Cache::new(32,8<<20));
}

#[pyfunction]
fn tested_stats() -> PyResult<String> {
    let fit=FITS.with(|c| c.borrow().stats.clone());
    let visible=VISIBLE.with(|c| c.borrow().stats.clone());
    json(&serde_json::json!({"fit":fit,"visible":visible})).map_err(err)
}

fn cached_visible(rt:&mut Runtime, ground:&str, terms:&Terms) -> Result<(VisibleResult,bool),String> {
    // Only the built-in guest and default execution limits enter these worker-local calls.
    let key=serde_json::to_vec(&(ground,terms)).map_err(|e|e.to_string())?;
    VISIBLE.with(|c| {
        let mut cache=c.borrow_mut();
        if let Some(result)=cache.get(&key) { return Ok((result,true)); }
        let (exe, answers) = visible_output(rt, ground, terms)?;
        let score = score::visible(&answers, terms);
        cache.stats.score_computations += 1;
        let result = (exe, answers, score);
        cache.stats.completed_calls += result.1.len() as u64;
        if !result.1.iter().any(|a|a.outcome=="worker_failure") {
            let size=result.0.wasm.capacity()+result.0.literals.iter().map(|s|s.capacity()+24).sum::<usize>()
                +result.1.iter().map(|e|std::mem::size_of::<Execution>()+e.index.capacity()+e.outcome.capacity()
                    +e.value.as_ref().map_or(0,String::capacity)).sum::<usize>();
            let score = &result.2;
            let score_bytes = std::mem::size_of::<score::VisibleScore>() + score.match_mask.capacity()
                + score.errors.capacity() * std::mem::size_of::<f64>()
                + score.error_ratio.0.capacity() + score.error_ratio.1.capacity()
                + score.failures.keys().map(|key| key.capacity() + 64).sum::<usize>();
            cache.put(key,result.clone(),size + score_bytes,terms.len() as u64);
        }
        Ok((result,false))
    })
}

#[pyclass]
struct CatalogReader {
    catalog: Mutex<Catalog>,
    index: Mutex<Option<Index>>,
    evaluations: std::sync::atomic::AtomicU64,
}
#[pymethods]
impl CatalogReader {
    #[new]
    fn new(path: &str) -> PyResult<Self> {
        Ok(Self {
            index: Mutex::new(None),
            evaluations: 0.into(),
            catalog: Mutex::new(Catalog::open(Path::new(path)).map_err(err)?),
        })
    }
    #[getter]
    fn revision(&self) -> String {
        self.catalog.lock().unwrap().revision.clone()
    }
    fn validate_cursor(&self, cursor: &str) -> PyResult<()> {
        self.catalog.lock().unwrap().validate_cursor(cursor).map_err(err)
    }
    fn page(&self, py: Python<'_>, after: &str, size: usize) -> PyResult<String> {
        py.detach(|| json(&self.catalog.lock().unwrap().page(after, size)?))
            .map_err(err)
    }
    fn prompt(&self, entry: &str) -> PyResult<String> {
        let c = self.catalog.lock().unwrap();
        json(&c.resolve(entry, &c.revision).map_err(err)?.prompt).map_err(err)
    }
    #[getter]
    fn visible_evaluations(&self) -> u64 {
        self.evaluations.load(std::sync::atomic::Ordering::Relaxed)
    }
    fn indexed_visible(&self, py: Python<'_>, path: &str, source: &str, ground: &str,
                       terms: InputTerms, cursor: u64, serial: u64) -> PyResult<String> {
        py.detach(|| with_runtime(GUEST, |rt| {
            let catalog = self.catalog.lock().unwrap();
            let mut index = self.index.lock().unwrap();
            if index.is_none() {
                *index = Some(Index::open(Path::new(path), &catalog.revision).map_err(|e| e.to_string())?);
            }
            let terms = terms_from(terms);
            let ((exe,answers,score),hit)=cached_visible(rt,ground,&terms)?;
            if !hit { self.evaluations.fetch_add(1,std::sync::atomic::Ordering::Relaxed); }
            let probe = index.as_ref().unwrap().probe(rt, &catalog, &exe, &answers, source, cursor, serial)
                .map_err(|e| e.to_string())?;
            let package = (score.exact == terms.len() || !probe.hits.is_empty()).then_some(exe);
            json(&(package, score, probe))
        })).map_err(err)
    }
    fn validate_evidence(&self, entry: &str, revision: &str, prompt: InputTerms,
        checked: Vec<String>, reserved: usize, kind: &str) -> PyResult<()> {
        let c = self.catalog.lock().unwrap();
        let split = c.resolve(entry, revision).map_err(err)?;
        let indices = split.prompt.terms.iter().chain(&split.reserved).map(|(i, _)| i);
        if split.prompt.terms != terms_from(prompt) || split.reserved.len() != reserved
            || kind != (if reserved == 80 { "full" } else { "short" })
            || !indices.eq(checked.iter()) {
            return Err(err("incompatible archived prompt or checked evidence"));
        }
        Ok(())
    }
    #[pyo3(signature = (entry, revision, executable, guest, report=None, policy=None, prompt=None))]
    fn qualify(&self, py: Python<'_>, entry: &str, revision: &str, executable: &str,
               guest: &[u8], report: Option<Py<PyAny>>, policy: Option<&str>, prompt: Option<InputTerms>) -> PyResult<String> {
        py.detach(|| {
            let exe: Lowered = serde_json::from_str(executable).map_err(|e| e.to_string())?;
            with_runtime(guest, |rt| {
                let previous = match policy.unwrap_or(score::QUALIFICATION_POLICY) {
                    score::QUALIFICATION_POLICY => false, score::PREVIOUS_POLICY => true,
                    _ => return Err("unknown qualification policy".into()),
                };
                let c = self.catalog.lock().unwrap();
                let prompt = prompt.map(terms_from);
                json(&score::qualify_frozen(rt, &c, entry, revision, &exe, previous, prompt.as_ref(), |w, indices| {
                    if let Some(report) = &report {
                        Python::attach(|py| {
                            let _ = report.call1(py, (&w.source_id, w.projection_receipt.as_deref(), indices.to_vec()));
                        });
                    }
                })?)
            })
        }).map_err(err)
    }
    fn reuse_identity(&self, entry:&str, revision:&str)->Option<String> {
        self.catalog.lock().unwrap().reuse_identity(entry,revision)
    }
    fn comparison_inputs(&self, py: Python<'_>, entry: &str, revision: &str) -> PyResult<String> {
        py.detach(|| json(&self.catalog.lock().unwrap().comparison_inputs(entry,revision)?)).map_err(err)
    }
    fn keyword_records(&self, entry: &str) -> PyResult<String> {
        json(&self.catalog.lock().unwrap().keyword_records(entry).map_err(err)?).map_err(err)
    }
    fn matched_values(&self, entry: &str, verdict: &str) -> PyResult<Vec<String>> {
        let q = serde_json::from_str(verdict).map_err(|_| err("invalid_verdict"))?;
        self.catalog.lock().unwrap().matched_values(entry, &q).map_err(err)
    }
    fn qualification_window(&self, py: Python<'_>, entry: &str, revision: &str,
                            previous: bool) -> PyResult<String> {
        py.detach(|| {
            let window = self.catalog.lock().unwrap()
                .audit_window(entry, revision, true, previous, None)
                .map_err(|(_, detail)| detail)?;
            let indices: Vec<_> = window.terms.iter().map(|(i, _)| i).collect();
            json(&(&window.source_id, indices, window.source_end, window.source_limited,
                   &window.next_unpublished))
        }).map_err(err)
    }
    fn probe_extension(&self, py: Python<'_>, entry: &str, revision: &str, source_id: &str,
                       matched: usize, last: &str, executable: &str, guest: &[u8]) -> PyResult<String> {
        py.detach(|| {
            let source = self.catalog.lock().unwrap().audit_window(entry, revision, true, false, None)
                .map_err(|(_, detail)| detail)?;
            if source.source_id != source_id || source.terms.len() != matched ||
                source.terms.last().map(|(i, _)| i.as_str()) != Some(last) {
                return Err("published source changed before extension probe".into());
            }
            let Some(index) = &source.next_unpublished else { return Ok("null".into()); };
            let exe: Lowered = serde_json::from_str(executable).map_err(|e| e.to_string())?;
            let output = with_runtime(guest, |rt| Ok(rt.prepare(&exe)?.execute(index)))?;
            match output.outcome.as_str() {
                "value" => json(&serde_json::json!({"index": index, "value": output.value})),
                "worker_failure" => Err("extension worker failure".into()),
                _ => Ok("null".into()),
            }
        }).map_err(err)
    }
    fn replay(
        &self,
        py: Python<'_>,
        entry: &str,
        revision: &str,
        exe: &str,
        guest: &[u8],
    ) -> PyResult<String> {
        py.detach(|| {
            with_runtime(guest, |rt| {
                let exe: Lowered = serde_json::from_str(exe).map_err(|e| e.to_string())?;
                json(&score::replay(
                    rt,
                    &self.catalog.lock().unwrap(),
                    entry,
                    revision,
                    &exe,
                )?)
            })
        })
        .map_err(err)
    }
}
#[pyfunction(signature=(structure, rules=None, assignment=None))]
fn normalize(structure:&str, rules:Option<Vec<String>>, assignment:Option<Vec<String>>) -> PyResult<String> {
    json(&crate::simplify::normalize(structure,rules.as_deref(),assignment.as_deref()).map_err(err)?).map_err(err)
}

#[pyfunction]
fn recover_assignment(structure:&str, wasm:&[u8], literals:Vec<String>)->PyResult<Vec<String>> {
    archived_assignment(structure,wasm,&literals)
}

#[pyfunction]
fn frozen_package(structure:&str, assignment:Vec<String>)->PyResult<String> {
    let (_,ground)=score::grounded(structure,&assignment).map_err(err)?;
    json(&lower(&parse(&ground,false).map_err(err)?).map_err(err)?).map_err(err)
}

/// Validate fitted templates and lower them under the current execution limits once.
#[pyfunction]
fn freeze_batch(py: Python<'_>, inputs: Vec<(String, Vec<String>)>) -> PyResult<String> {
    py.detach(|| {
        let mut bound = Vec::with_capacity(inputs.len());
        for (structure, slots) in inputs {
            let (_, ground) = score::grounded(&structure, &slots)?;
            let executable = lower(&parse(&ground, false)?)?;
            bound.push((ground, executable));
        }
        json(&bound)
    }).map_err(err)
}

#[pyfunction]
fn start_indexed(guest: &[u8], shared: bool) -> PyResult<()> {
    with_runtime(guest, |rt| {
        rt.clear_indexed();
        rt.share = shared;
        Ok(())
    }).map_err(err)
}

#[pyfunction]
fn indexed_work() -> (u64, u64) {
    ENGINE.with(|slot| slot.borrow().as_ref().map(|(_, rt)| rt.indexed_work()).unwrap_or_default())
}

#[pyfunction]
fn clear_indexed() {
    ENGINE.with(|slot| {
        if let Some((_, rt)) = slot.borrow_mut().as_mut() {
            rt.clear_indexed();
        }
    });
}

#[pyfunction]
fn compare_frozen(py:Python<'_>, original:&str, candidate:&str, guest:&[u8], indices:Vec<String>)->PyResult<String> {
    py.detach(|| with_runtime(guest, |rt| {
        let a:Lowered=serde_json::from_str(original).map_err(|e|e.to_string())?;
        let b:Lowered=serde_json::from_str(candidate).map_err(|e|e.to_string())?;
        json(&crate::comparison::frozen(rt, &a, &b, &indices)?)
    })).map_err(err)
}

#[pyfunction]
fn threshold_observations(ground: &str, terms: InputTerms) -> PyResult<String> {
    json(&score::thresholds(ground, &terms_from(terms)).map_err(err)?).map_err(err)
}

#[pyfunction(signature = (structure, assignment, ground=None, executable=None))]
fn validate_assignment(structure: &str, assignment: Vec<String>, ground: Option<&str>,
    executable: Option<&str>) -> PyResult<String> {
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
/// Historical archives did not persist slot assignments. Lower distinct negative
/// markers for slots (the writer's only fixed bigint literals are zero and one).
/// Literal ordinals determine each original binding, including shared slots.
fn archived_assignment(structure: &str, wasm: &[u8], literals: &[String]) -> PyResult<Vec<String>> {
    use dashu_int::IBig;
    let program = parse(structure, true).map_err(err)?;
    grammar::encode(&program).map_err(err)?;
    if program.source != structure {
        return Err(err("noncanonical archived structure"));
    }
    let markers: Vec<_> = (1..=program.parameters.len()).map(|i| -IBig::from(i)).collect();
    let ground = fit::substitute::substitute(&program, &markers).map_err(err)?;
    let template = lower(&parse(&ground, false).map_err(err)?).map_err(err)?;
    if template.wasm != wasm || template.literals.len() != literals.len() {
        return Err(err("archived structure and executable disagree"));
    }
    let mut slots = vec![None; markers.len()];
    for (marker, value) in template.literals.iter().zip(literals) {
        if let Some(slot) = marker.strip_prefix('-') {
            let ordinal = slot.parse::<usize>().map_err(err)? - 1;
            let number = value.parse::<IBig>().map_err(err)?;
            if number.to_string() != *value || *slots[ordinal].get_or_insert(value) != value {
                return Err(err("inconsistent archived slot binding"));
            }
        } else if marker != value {
            return Err(err("archived structural literal mismatch"));
        }
    }
    slots.into_iter().map(|value| value.cloned().ok_or_else(|| err("missing archived binding"))).collect()
}

#[pyfunction]
fn validate_archived_structure(structure: &str, wasm: &[u8], literals: Vec<String>) -> PyResult<()> {
    archived_assignment(structure, wasm, &literals).map(|_| ())
}

#[pyfunction(signature = (structure, assignment, indices, fit_replay=false, guest=None, rules=None))]
fn stateful_witness(py: Python<'_>, structure: &str, assignment: Vec<String>, indices: Vec<String>, fit_replay: bool,
                   guest: Option<&[u8]>, rules: Option<&str>)
    -> PyResult<Option<(String, String, String)>> {
    if !structure.contains("(loop ") {
        return Ok(None);
    }
    py.detach(|| {
        let (_, ground) = score::grounded(structure, &assignment)?;
        let program = parse(&ground, false)?;
        let guest = guest.unwrap_or(GUEST);
        let rules = rules.map(serde_json::from_str).transpose().map_err(|e| e.to_string())?.unwrap_or_default();
        let witness = |runtime: &mut Runtime| grammar::stateful_witness(&program, &indices, runtime, &rules);
        if fit_replay { witness(&mut Runtime::for_fit_replay(guest)?) } else { with_runtime(guest, witness) }
    }).map_err(err)
}

#[pyfunction(signature = (structure, wasm, literals, indices, fit_replay=false, guest=None, rules=None))]
fn archived_stateful_witness(py: Python<'_>, structure: &str, wasm: &[u8], literals: Vec<String>, indices: Vec<String>, fit_replay: bool,
                            guest: Option<&[u8]>, rules: Option<&str>)
    -> PyResult<Option<(String, String, String)>> {
    let assignment = archived_assignment(structure, wasm, &literals)?;
    stateful_witness(py, structure, assignment, indices, fit_replay, guest, rules)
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
    py.detach(|| rows.into_iter().map(|r| features::prepare_row(&terms_from(r)).map(PreparedRow))
        .collect::<Result<Vec<_>, _>>()).map_err(err)
}

type Bytes<'py> = Bound<'py, PyBytes>;
type Bucket<'py> = (usize, Bytes<'py>, Bytes<'py>, Bytes<'py>);

#[pyfunction]
fn pack_features(py: Python<'_>, rows: Vec<Py<PreparedRow>>) -> PyResult<((usize, usize), Vec<Bucket<'_>>, Bytes<'_>, Bytes<'_>)> {
    let batch = py.detach(|| {
        let inputs: Vec<_> = rows.iter().map(|r| &r.get().0).collect();
        features::batch(&inputs)
    }).map_err(err)?;
    let groups = batch.groups.into_iter().map(|(width, g)| {
        let indices: Vec<_> = g.indices.into_iter().flat_map(i64::to_ne_bytes).collect();
        (width, PyBytes::new(py, &indices), PyBytes::new(py, &g.bytes), PyBytes::new(py, &g.lengths))
    }).collect();
    Ok((batch.shape, groups, PyBytes::new(py, &batch.padding), PyBytes::new(py, &batch.scalars)))
}
#[derive(FromPyObject)]
enum FitRequest {
    Scoped(String, InputTerms, InputTerms, Vec<usize>),
    Standalone(String, InputTerms),
}

fn fit_one(request: FitRequest, solver: bool) -> fit::FitResult {
    let (source, terms, context) = match request {
        FitRequest::Scoped(s, t, visible, positions) => (s, t, Some((visible, positions))),
        FitRequest::Standalone(s, t) => (s, t, None),
    };
    // The process-local cache cannot cross a build, guest, or solver implementation.
    let key = serde_json::to_vec(&("fit/v2", &source, &terms, context, solver,
        fit::CHECK_WORK_LIMIT, option_env!("OEIS_BUILD_REVISION"))).expect("serializable fit inputs");
    FITS.with(|c| {
        let mut cache=c.borrow_mut();
        if let Some(f)=cache.get(&key) { return f; }
        let f=uncached_fit(source,terms,solver);
        cache.stats.completed_calls += 1;
        if f.outcome!="indeterminate" {
            let bytes=f.structure.capacity()+f.assignment.iter().map(|s|24+s.capacity()).sum::<usize>()
                +f.ground.as_ref().map_or(0,String::capacity)+f.outcome.capacity();
            cache.put_checked(key,f.clone(),bytes,1);
        }
        f
    })
}

fn uncached_fit(source: String, terms: InputTerms, solver: bool) -> fit::FitResult {
    let Ok(program) = parse(&source, true) else {
        return fit::FitResult { structure: source, assignment: vec![], ground: None, outcome: "invalid_source".into() };
    };
    if !solver && !fit::fast_path(&program) {
        return fit::FitResult { structure: program.source, assignment: vec![], outcome: "needs_solver".into(), ground: None };
    }
    fit::fit(&program, &terms_from(terms), solver)
}

#[pyfunction(signature = (jobs, solver, progress=None))]
fn fit_batch(py: Python<'_>, jobs: Vec<FitRequest>, solver: bool,
             progress: Option<&Bound<'_, PyAny>>) -> PyResult<Option<String>> {
    if let Some(report) = progress {
        for (index, request) in jobs.into_iter().enumerate() {
            report.call1((index, py.None()))?;
            let result = py.detach(|| json(&fit_one(request, solver))).map_err(err)?;
            report.call1((index, result))?;
        }
        Ok(None)
    } else {
        py.detach(|| {
            let results: Vec<_> = jobs.into_iter().map(|request| fit_one(request, solver)).collect();
            json(&results).map(Some)
        }).map_err(err)
    }
}

#[pyfunction(signature = (source, terms, report=None, work_limit=fit::CHECK_WORK_LIMIT))]
fn observed_fit(py: Python<'_>, source: &str, terms: InputTerms,
                report: Option<Py<PyAny>>, work_limit: u32) -> PyResult<String> {
    py.detach(|| {
        let mut observer = |stage: &str, query: Option<fit::Query>| {
            if let Some(report) = &report {
                let payload = query.as_ref().and_then(|q| json(q).ok());
                // A failed observer must leave the native fit on its ordinary path.
                Python::attach(|py| { let _ = report.call1(py, (stage, payload)); });
            }
        };
        observer("pre_query", None);
        let program = match parse(source, true) {
            Ok(program) => program,
            Err(cause) => return json(&(fit::FitResult {
                structure: source.to_owned(), assignment: vec![], ground: None, outcome: "invalid_source".into(),
            }, Some(cause))),
        };
        let watch = report.is_some().then_some(&mut observer as &mut fit::Observer<'_>);
        let (answer, cause) = fit::fit_observed(&program, &terms_from(terms), true, work_limit, watch);
        json(&(answer, cause))
    }).map_err(err)
}

#[pyfunction]
fn solver_work_limit() -> u32 {
    fit::CHECK_WORK_LIMIT
}

#[pyfunction]
fn replay_query(py: Python<'_>, query: &str, variables: Vec<String>, work_limit: u32) -> PyResult<String> {
    py.detach(|| {
        match fit::replay_query(query, &variables, work_limit) {
            Ok(binding) => json(&(binding, None::<String>)),
            Err(cause) => json(&(None::<Vec<String>>, Some(cause))),
        }
    }).map_err(err)
}
#[pyfunction(signature = (jobs, perfect_only=false))]
fn visible_batch(py: Python<'_>, jobs: Vec<(String, InputTerms)>, perfect_only: bool) -> PyResult<String> {
    py.detach(|| {
        with_runtime(GUEST, |rt| {
            let results = jobs
                .into_iter()
                .map(|(ground, terms)| {
                    let terms = terms_from(terms);
                    let ((exe, _, matches), _) = cached_visible(rt, &ground, &terms)?;
                    let package = (!perfect_only || matches.exact == terms.len()).then_some(exe);
                    Ok((package, matches))
                })
                .collect::<Result<Vec<_>, String>>()?;
            json(&results)
        })
    })
    .map_err(err)
}
#[pyfunction(signature = (ground, indices, fit_replay=false))]
fn execute(py: Python<'_>, ground: &str, indices: Vec<String>, fit_replay: bool) -> PyResult<String> {
    py.detach(|| {
        if fit_replay {
            let exe = lower(&parse(ground, false)?)?;
            return json(&Runtime::for_fit_replay(GUEST)?.run(&exe, &indices)?);
        }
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
                let edited = if accumulator_rows.as_ref().is_some_and(|rows| rows.binary_search(&row).is_ok()) {
                    let edit = if refine_rows.as_ref().is_some_and(|rows| rows.binary_search(&row).is_ok()) {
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
    module.add_function(wrap_pyfunction!(crate::training_seal::training_seal, module)?)?;
    module.add("COST_VERSION", grammar::COST_VERSION)?;
    module.add_function(wrap_pyfunction!(program_bits, module)?)?;
    module.add("REWRITE_VERSION", crate::simplify::VERSION)?;
    module.add("STRUCTURAL_REWRITE_VERSION", crate::simplify::STRUCTURAL_VERSION)?;
    module.add("STRUCTURAL_REWRITE_RULES", crate::simplify::STRUCTURAL_RULES.to_vec())?;
    module.add("REWRITE_RULES", crate::simplify::RULES.to_vec())?;
    module.add("DEFAULT_REWRITE_RULES", crate::simplify::DEFAULT_RULES.to_vec())?;
    module.add("DEFAULT_FUEL", crate::runtime::Rules::default().fuel)?;
    module.add("REWRITE_GUARDS", crate::simplify::GUARDS.to_vec())?;
    module.add_function(wrap_pyfunction!(tested_stats, module)?)?;
    module.add_function(wrap_pyfunction!(clear_tested, module)?)?;
    module.add_function(wrap_pyfunction!(normalize, module)?)?;
    module.add_function(wrap_pyfunction!(start_indexed, module)?)?;
    module.add_function(wrap_pyfunction!(indexed_work, module)?)?;
    module.add_function(wrap_pyfunction!(clear_indexed, module)?)?;
    module.add_function(wrap_pyfunction!(compare_frozen, module)?)?;
    module.add_function(wrap_pyfunction!(frozen_package, module)?)?;
    module.add_function(wrap_pyfunction!(freeze_batch, module)?)?;
    module.add_function(wrap_pyfunction!(recover_assignment, module)?)?;
    module.add_function(wrap_pyfunction!(validate_assignment, module)?)?;
    module.add_function(wrap_pyfunction!(threshold_observations, module)?)?;
    module.add_function(wrap_pyfunction!(validate_archived_structure, module)?)?;
    module.add_function(wrap_pyfunction!(stateful_witness, module)?)?;
    module.add_function(wrap_pyfunction!(archived_stateful_witness, module)?)?;
    module.add_function(wrap_pyfunction!(edits, module)?)?;
    module.add("VISIBLE_INDEX_FORMAT", crate::matching::FORMAT)?;
    module.add_class::<VisibleIndexBuilder>()?;
    module.add_class::<DonorIndex>()?;
    module.add_class::<BestCounts>()?;
    module.add_class::<GrammarBatch>()?;
    module.add_class::<CatalogReader>()?;
    module.add_function(wrap_pyfunction!(guest_bytes, module)?)?;
    module.add_function(wrap_pyfunction!(build_revision, module)?)?;
    module.add_function(wrap_pyfunction!(tokens, module)?)?;
    module.add_function(wrap_pyfunction!(vocabulary, module)?)?;
    module.add_function(wrap_pyfunction!(primes, module)?)?;
    module.add_function(wrap_pyfunction!(draws, module)?)?;
    module.add_class::<PreparedRow>()?;
    module.add_function(wrap_pyfunction!(make_features, module)?)?;
    module.add_function(wrap_pyfunction!(pack_features, module)?)?;
    module.add_function(wrap_pyfunction!(fit_batch, module)?)?;
    module.add_function(wrap_pyfunction!(observed_fit, module)?)?;
    module.add_function(wrap_pyfunction!(solver_work_limit, module)?)?;
    module.add_function(wrap_pyfunction!(replay_query, module)?)?;
    module.add_function(wrap_pyfunction!(visible_batch, module)?)?;
    module.add_function(wrap_pyfunction!(execute, module)?)?;
    Ok(())
}
