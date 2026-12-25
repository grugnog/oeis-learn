//! Final WASM execution. Compiled code is reusable, an arena belongs to one input.
mod budget;
mod pages;
use crate::{
    identity,
    lowering::{validate_candidate, Lowered},
};
pub(crate) use budget::tiers;
use dashu_int::{IBig, UBig};
#[cfg(feature = "pyo3")]
pub(crate) use pages::{PageStore, PRESSURE};
use serde::{Deserialize, Serialize};
use std::borrow::Cow;
use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Mutex, Weak};
use std::time::Instant;
use wasmtime::{Config, Engine, Instance, Module, ResourceLimiter, Store, Trap, TypedFunc};

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Rules {
    pub abi: String,
    pub fuel: u64,
    pub memory_bytes: usize,
}
impl Default for Rules {
    fn default() -> Self {
        Self {
            abi: "oeis.big.v1".into(),
            fuel: 16_000_000,
            memory_bytes: 64 << 20,
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Execution {
    pub index: String,
    pub outcome: String,
    pub value: Option<String>,
}
struct Limits {
    memory: usize,
    denied: bool,
}
impl ResourceLimiter for Limits {
    fn memory_growing(
        &mut self,
        _: usize,
        desired: usize,
        maximum: Option<usize>,
    ) -> wasmtime::Result<bool> {
        let ok = desired <= self.memory && maximum.is_none_or(|n| desired <= n);
        self.denied |= !ok;
        Ok(ok)
    }
    fn table_growing(
        &mut self,
        _: usize,
        desired: usize,
        maximum: Option<usize>,
    ) -> wasmtime::Result<bool> {
        Ok(maximum.is_none_or(|n| desired <= n))
    }
}
fn trap(e: wasmtime::Error) -> String {
    if e.downcast_ref::<Trap>() == Some(&Trap::OutOfFuel) {
        "fuel_exhausted"
    } else {
        "worker_failure"
    }
    .into()
}
struct HostCalls {
    begin: TypedFunc<i32, i32>,
    byte: TypedFunc<i32, i32>,
    finish: TypedFunc<i32, i32>,
    seal: TypedFunc<(), i32>,
    status: TypedFunc<(), i32>,
    serialize: TypedFunc<i32, i32>,
    sign: TypedFunc<(), i32>,
    output: TypedFunc<i32, i32>,
}
impl HostCalls {
    fn new(s: &mut Store<Limits>, g: &Instance) -> Result<Self, String> {
        Ok(Self {
            begin: g.get_typed_func(&mut *s, "host_begin_load").map_err(trap)?,
            byte: g.get_typed_func(&mut *s, "host_load_byte").map_err(trap)?,
            finish: g
                .get_typed_func(&mut *s, "host_finish_load")
                .map_err(trap)?,
            seal: g.get_typed_func(&mut *s, "host_seal").map_err(trap)?,
            status: g.get_typed_func(&mut *s, "host_status").map_err(trap)?,
            serialize: g.get_typed_func(&mut *s, "host_serialize").map_err(trap)?,
            sign: g
                .get_typed_func(&mut *s, "host_output_sign")
                .map_err(trap)?,
            output: g
                .get_typed_func(&mut *s, "host_output_byte")
                .map_err(trap)?,
        })
    }
    fn check(&self, s: &mut Store<Limits>) -> Result<(), String> {
        match self.status.call(s, ()).map_err(trap)? {
            0 => Ok(()),
            1 | 3 | 4 | 6 => Err("invalid_operation".into()),
            _ => Err("worker_failure".into()),
        }
    }
    fn load(&self, s: &mut Store<Limits>, n: &IBig, literal: bool) -> Result<i32, String> {
        self.begin.call(&mut *s, literal as i32).map_err(trap)?;
        let bytes = n.clone().into_parts().1.to_le_bytes();
        if bytes.is_empty() {
            self.byte.call(&mut *s, 0).map_err(trap)?;
        }
        for b in bytes.iter() {
            self.byte.call(&mut *s, *b as i32).map_err(trap)?;
        }
        let sign = match n.cmp(&IBig::ZERO) {
            std::cmp::Ordering::Less => -1,
            std::cmp::Ordering::Equal => 0,
            _ => 1,
        };
        let h = self.finish.call(&mut *s, sign).map_err(trap)?;
        self.check(s)?;
        Ok(h)
    }
}
pub fn compile_candidate(engine: &Engine, bytes: &[u8]) -> Result<Module, String> {
    validate_candidate(bytes)?;
    Module::new(engine, bytes).map_err(trap)
}
// An index belongs to one exact compiled module. Resolve only the immutable
// metadata here. Each input still binds its own guest functions in a new Store.
struct Resolved {
    imports: Vec<wasmtime::ModuleExport>,
    compute: wasmtime::ModuleExport,
}

impl Resolved {
    fn new(guest: &Module, module: &Module) -> Option<Self> {
        Some(Self {
            // The validated ABI permits any order of the seven imports.
            imports: module
                .imports()
                .map(|item| guest.get_export_index(item.name()))
                .collect::<Option<_>>()?,
            compute: module.get_export_index("compute")?,
        })
    }
}

/// Compiled modules and decoded constants shared across independent input arenas.
pub struct Prepared {
    profile: Option<Arc<WasmProfile>>,
    engine: Engine,
    guest: Module,
    module: Module,
    resolved: Option<Resolved>,
    literals: Vec<IBig>,
    rules: Rules,
}

// Private to a runtime (one exact guest, engine configuration and build).
// Keep 32 programs with up to 4 MiB of charged execution data each.
// Never retain oversized package keys or share mutable WASM stores.
#[derive(Default)]
struct Answers {
    values: HashMap<String, Execution>,
    bytes: usize,
}

// The owner can read totals even after individual packages have been evicted.
#[derive(Default, Serialize)]
pub(crate) struct Work {
    local_hits: AtomicU64,
    shared_hits: AtomicU64,
    executions: AtomicU64,
}

// Only detailed worker diagnostics request clocks. A fresh store and both
// instances still belong to one input. Only the allocator can reuse memory.
#[derive(Default, Serialize)]
pub(crate) struct WasmProfile {
    compilations: AtomicU64,
    compile_ns: AtomicU64,
    module_hits: AtomicU64,
    prepared_hits: AtomicU64,
    executions: AtomicU64,
    execute_ns: AtomicU64,
    guest_instances: AtomicU64,
    program_instances: AtomicU64,
    instance_ns: AtomicU64,
    warm_memory_reuses: AtomicU64,
}

pub struct Indexed {
    prepared: Prepared,
    work: Arc<Work>,
    answers: Mutex<Answers>,
    #[cfg(feature = "pyo3")]
    shared: Option<crate::shared_execution::Program>,
}

impl Indexed {
    pub fn execute(&self, index: &str) -> Execution {
        self.resolve(index, || (self.prepared.execute(index), false))
    }

    /// Keep a page across consecutive positions, including a partial page
    /// on an early return. Use the local cache before touching shared state.
    pub(crate) fn stream(&self) -> impl FnMut(&str) -> Execution + '_ {
        #[cfg(feature = "pyo3")]
        let mut pages = self.shared.as_ref().map(|program| program.stream());
        move |index| {
            #[cfg(feature = "pyo3")]
            if let Some(stream) = &mut pages {
                return self.resolve(index, || stream.get(index, || self.prepared.execute(index)));
            }
            self.execute(index)
        }
    }

    fn resolve(&self, index: &str, compute: impl FnOnce() -> (Execution, bool)) -> Execution {
        let mut answers = self.answers.lock().unwrap();
        if let Some(answer) = answers.values.get(index).cloned() {
            self.work.local_hits.fetch_add(1, Relaxed);
            return answer;
        }
        let (result, shared) = compute();
        if shared {
            self.work.shared_hits.fetch_add(1, Relaxed);
        } else {
            self.work.executions.fetch_add(1, Relaxed);
        }
        let cost = 256 + 2 * index.len() + result.value.as_ref().map_or(0, String::len);
        if cost + answers.bytes <= 4 * 1024 * 1024
            && matches!(
                result.outcome.as_str(),
                "value" | "invalid_operation" | "memory_exhausted" | "fuel_exhausted"
            )
        {
            answers.values.insert(index.to_owned(), result.clone());
            answers.bytes += cost;
        }
        result
    }
}

/// A live evaluation retains this handle through every slice and verifier.
/// Its answers are independent of the evictable compiled and indexed caches.
pub struct ExecutionOwner {
    key: Arc<[u8]>,
    prepared: Prepared,
    ledger: Mutex<Ledger>,
}

#[derive(Clone, Copy, Debug, Default, Serialize)]
pub struct OwnerStats {
    pub calls: u64,
    pub retries: u64,
    pub comparison_calls: u64,
    pub comparison_fuel: u64,
    pub fuel_used: u64,
    pub hits: u64,
    pub restored: u64,
    pub interrupted: u64,
    pub pinned: usize,
}

#[derive(Default)]
struct Ledger {
    stats: OwnerStats,
    scope: Option<pages::Scope>,
    pages: Option<pages::Pages>,
    page_error: Option<String>,
    retries: HashMap<String, Vec<(u64, Execution)>>,
    results: HashMap<String, Execution>,
    // Only interruptions can precede a completed same-budget execution.
    // Store their count, avoiding a growing list of identical errors.
    interruptions: HashMap<String, usize>,
}

impl ExecutionOwner {
    #[cfg(feature = "pyo3")]
    pub(crate) fn same_limits(&self, rules: &Rules) -> bool {
        self.prepared.rules == *rules
    }

    pub fn identity(&self) -> &[u8] {
        &self.key
    }

    pub fn stats(&self) -> OwnerStats {
        let ledger = self.ledger.lock().unwrap();
        OwnerStats {
            pinned: ledger.results.len(),
            ..ledger.stats
        }
    }

    pub fn known(&self, index: &str) -> Option<Execution> {
        self.ledger.lock().unwrap().results.get(index).cloned()
    }

    pub fn history(&self, index: &str) -> Vec<Execution> {
        let ledger = self.ledger.lock().unwrap();
        let count = ledger.interruptions.get(index).copied().unwrap_or_default();
        (0..count)
            .map(|_| Execution {
                index: index.to_owned(),
                outcome: "worker_failure".into(),
                value: None,
            })
            .chain(ledger.results.get(index).cloned())
            .collect()
    }

    /// Hold the per-binding lock through the bounded guest call. A concurrent
    /// consumer either sees its completed result or can retry an interruption.
    pub fn execute(&self, index: &str) -> Execution {
        self.demand(index, true).unwrap().0
    }

    /// Check the slice allowance, charge the actual caller and insert the
    /// answer under the same lock. Other consumers never spend that call.
    pub(crate) fn demand(&self, index: &str, allowed: bool) -> Option<(Execution, bool)> {
        let mut ledger = self.ledger.lock().unwrap();
        if let Some(result) = ledger.results.get(index).cloned() {
            ledger.stats.hits += 1;
            return Some((result, false));
        }
        if !allowed {
            return None;
        }
        if identity::decimal(index).is_err() {
            return Some((
                Execution {
                    index: index.into(),
                    outcome: "worker_failure".into(),
                    value: None,
                },
                false,
            ));
        }
        let (result, fuel, called) = self.invoke(&mut ledger, index, self.prepared.rules.fuel);
        ledger.stats.calls += u64::from(called);
        ledger.stats.fuel_used = ledger.stats.fuel_used.saturating_add(fuel);
        if reusable(&result) {
            ledger.results.insert(index.into(), result.clone());
        } else {
            ledger.stats.interrupted += 1;
            *ledger.interruptions.entry(index.into()).or_default() += 1;
        }
        Some((result, called))
    }

    /// Import one authenticated batch. Check every record and every conflict
    /// before changing state, including duplicates inside this batch.
    pub fn restore(&self, binding: &[u8], records: &[Execution]) -> Result<(), String> {
        if binding != self.identity() {
            return Err("incompatible execution binding".into());
        }
        let mut ledger = self.ledger.lock().unwrap();
        let mut pending = HashMap::new();
        for record in records {
            identity::decimal(&record.index)?;
            if !reusable(record) {
                return Err("invalid execution receipt".into());
            }
            let existing = ledger
                .results
                .get(&record.index)
                .or_else(|| pending.insert(&record.index, record));
            if existing.is_some_and(|old| old != record) {
                return Err("conflicting execution receipt".into());
            }
        }
        ledger.stats.restored += pending.len() as u64;
        ledger
            .results
            .extend(pending.into_iter().map(|(i, r)| (i.clone(), r.clone())));
        Ok(())
    }

    /// Only the coordinator knows when every consumer has advanced beyond
    /// this position or a durable successor owns the evidence.
    pub fn release(&self, index: &str) {
        let mut ledger = self.ledger.lock().unwrap();
        ledger.results.remove(index);
        ledger.retries.remove(index);
        ledger.interruptions.remove(index);
    }
}

fn reusable(result: &Execution) -> bool {
    match (result.outcome.as_str(), result.value.as_deref()) {
        ("value", Some(value)) => identity::decimal(value).is_ok(),
        ("invalid_operation" | "fuel_exhausted" | "memory_exhausted", None) => true,
        _ => false,
    }
}

pub struct Runtime {
    #[cfg(feature = "pyo3")]
    pub(crate) pages: Option<Arc<crate::shared_execution::Pages>>,
    pub(crate) work: Arc<Work>,
    pub(crate) profile: Option<Arc<WasmProfile>>,
    recent: VecDeque<(Lowered, Arc<Indexed>)>,
    guest_bytes: Cow<'static, [u8]>,
    owners: HashMap<Arc<[u8]>, Weak<ExecutionOwner>>,
    engine: Engine,
    guest: Module,
    modules: VecDeque<(Vec<u8>, Module)>,
}
impl Runtime {
    pub fn new(guest: &[u8]) -> Result<Self, String> {
        let mut config = Config::new();
        // One input at a time uses two core instances, one memory and one
        // table. Only the bundled guest has a known footprint. Don't apply
        // its allocator limits to externally supplied verification guests.
        if cfg!(target_pointer_width = "64") && guest == crate::GUEST {
            let mut pool = wasmtime::PoolingAllocationConfig::default();
            pool.total_core_instances(4)
                .total_memories(2)
                .total_tables(2);
            config.allocation_strategy(wasmtime::InstanceAllocationStrategy::Pooling(pool));
        }
        config.consume_fuel(true);
        let engine = Engine::new(&config).map_err(trap)?;
        let module = Module::new(&engine, guest).map_err(|e| format!("guest module: {e}"))?;
        Ok(Self {
            engine,
            guest: module,
            profile: None,
            modules: VecDeque::new(),
            recent: VecDeque::new(),
            guest_bytes: if guest == crate::GUEST {
                Cow::Borrowed(crate::GUEST)
            } else {
                Cow::Owned(guest.to_vec())
            },
            owners: HashMap::new(),
            #[cfg(feature = "pyo3")]
            pages: None,
            work: Arc::default(),
        })
    }

    /// Join a live owner by exact canonical bytes. Dropping the last Arc
    /// releases its results. Reclaim stale keys on the next registration.
    pub fn owner(
        &mut self,
        structure: &str,
        assignment: &[String],
        exe: &Lowered,
    ) -> Result<Arc<ExecutionOwner>, String> {
        let key = identity::binding(structure, assignment, exe, &self.guest_bytes)?;
        self.owners.retain(|_, owner| owner.strong_count() != 0);
        if let Some(owner) = self.owners.get(key.as_slice()).and_then(Weak::upgrade) {
            return Ok(owner);
        }
        let owner = Arc::new(ExecutionOwner {
            key: key.into(),
            prepared: self.prepare(exe)?,
            ledger: Mutex::default(),
        });
        self.owners
            .insert(owner.key.clone(), Arc::downgrade(&owner));
        Ok(owner)
    }

    pub fn indexed(&mut self, exe: &Lowered) -> Result<Arc<Indexed>, String> {
        if let Some(i) = self.recent.iter().position(|(key, _)| key == exe) {
            if let Some(profile) = &self.profile {
                profile.prepared_hits.fetch_add(1, Relaxed);
            }
            let item = self.recent.remove(i).unwrap();
            let handle = item.1.clone();
            self.recent.push_front(item);
            return Ok(handle);
        }
        let handle = Arc::new(Indexed {
            prepared: self.prepare(exe)?,
            work: self.work.clone(),
            answers: Mutex::default(),
            #[cfg(feature = "pyo3")]
            shared: self
                .pages
                .as_ref()
                .and_then(|p| crate::shared_execution::Program::new(p, exe)),
        });
        let bytes = exe.wasm.len() + exe.literals.iter().map(|s| 32 + s.len()).sum::<usize>();
        if bytes <= 1024 * 1024 {
            self.recent.push_front((exe.clone(), handle.clone()));
            self.recent.truncate(32);
        }
        Ok(handle)
    }

    pub fn indexed_work(&self) -> (u64, u64) {
        (
            self.work.local_hits.load(Relaxed) + self.work.shared_hits.load(Relaxed),
            self.work.executions.load(Relaxed),
        )
    }

    pub fn clear_indexed(&mut self) {
        self.recent.clear();
        self.work = Arc::default();
    }

    pub fn prepare(&mut self, exe: &Lowered) -> Result<Prepared, String> {
        if exe.rules.abi != "oeis.big.v1" {
            return Err("unsupported execution ABI".into());
        }
        let candidate = if let Some(at) = self.modules.iter().position(|(b, _)| b == &exe.wasm) {
            if let Some(profile) = &self.profile {
                profile.module_hits.fetch_add(1, Relaxed);
            }
            self.modules.remove(at).unwrap()
        } else {
            let start = self.profile.as_ref().map(|_| Instant::now());
            let module = compile_candidate(&self.engine, &exe.wasm);
            if let (Some(profile), Some(start)) = (&self.profile, start) {
                profile.compilations.fetch_add(1, Relaxed);
                profile
                    .compile_ns
                    .fetch_add(start.elapsed().as_nanos() as u64, Relaxed);
            }
            (exe.wasm.clone(), module?)
        };
        let module = candidate.1.clone();
        self.modules.push_front(candidate);
        self.modules.truncate(128);
        let literals = exe
            .literals
            .iter()
            .map(|n| n.parse::<IBig>().map_err(|_| "invalid literal"))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Prepared {
            profile: self.profile.clone(),
            engine: self.engine.clone(),
            guest: self.guest.clone(),
            resolved: Resolved::new(&self.guest, &module),
            module,
            literals,
            rules: exe.rules.clone(),
        })
    }

    pub fn run(&mut self, exe: &Lowered, indices: &[String]) -> Result<Vec<Execution>, String> {
        let prepared = self.prepare(exe)?;
        Ok(indices
            .iter()
            .map(|index| prepared.execute(index))
            .collect())
    }
}

impl Prepared {
    fn instantiate(
        &self,
        store: &mut Store<Limits>,
        module: &Module,
        imports: &[wasmtime::Extern],
    ) -> Result<Instance, String> {
        let Some(profile) = &self.profile else {
            return Instance::new(store, module, imports).map_err(trap);
        };
        // Only the guest has a linear memory. Each worker owns its engine
        // exclusively, so a consumed warm slot measures actual allocator reuse.
        let guest = imports.is_empty();
        let pool = if guest {
            self.engine.pooling_allocator_metrics()
        } else {
            None
        };
        let warm = pool.as_ref().map(|p| p.unused_warm_memories());
        let start = Instant::now();
        let result = Instance::new(store, module, imports);
        profile
            .instance_ns
            .fetch_add(start.elapsed().as_nanos() as u64, Relaxed);
        if result.is_ok() {
            if guest {
                profile.guest_instances.fetch_add(1, Relaxed);
                if let (Some(pool), Some(before)) = (pool, warm) {
                    if pool.unused_warm_memories() < before {
                        profile.warm_memory_reuses.fetch_add(1, Relaxed);
                    }
                }
            } else {
                profile.program_instances.fetch_add(1, Relaxed);
            }
        }
        result.map_err(trap)
    }

    fn compute(
        &self,
        s: &mut Store<Limits>,
        guest: &Instance,
    ) -> Result<TypedFunc<i32, i32>, String> {
        // Missing guest exports are per-input failures, just like a
        // mismatched signature or a trap during instantiation.
        let resolved = self.resolved.as_ref().ok_or("worker_failure")?;
        let imports = resolved
            .imports
            .iter()
            .map(|key| {
                guest
                    .get_module_export(&mut *s, key)
                    .ok_or("worker_failure")
            })
            .collect::<Result<Vec<_>, _>>()?;
        let instance = self.instantiate(&mut *s, &self.module, &imports)?;
        instance
            .get_module_export(&mut *s, &resolved.compute)
            .and_then(|item| item.into_func())
            .ok_or("worker_failure")?
            .typed::<i32, i32>(&*s)
            .map_err(trap)
    }

    pub fn execute(&self, index: &str) -> Execution {
        self.execute_budget(index, self.rules.fuel).0
    }

    fn execute_budget(&self, index: &str, fuel: u64) -> (Execution, u64) {
        let Some(profile) = &self.profile else {
            return self.run_input(index, fuel);
        };
        let start = Instant::now();
        let answer = self.run_input(index, fuel);
        profile
            .execute_ns
            .fetch_add(start.elapsed().as_nanos() as u64, Relaxed);
        profile.executions.fetch_add(1, Relaxed);
        answer
    }

    fn run_input(&self, index: &str, fuel: u64) -> (Execution, u64) {
        let mut s = Store::new(
            &self.engine,
            Limits {
                memory: self.rules.memory_bytes,
                denied: false,
            },
        );
        s.limiter(|l| l);
        let term = (|| {
            s.set_fuel(fuel).map_err(trap)?;
            let guest = self.instantiate(&mut s, &self.guest, &[])?;
            let init = guest
                .get_typed_func::<(), i32>(&mut s, "host_init")
                .map_err(trap)?;
            if init.call(&mut s, ()).map_err(trap)? != 1 {
                return Err("worker_failure".into());
            }
            let calls = HostCalls::new(&mut s, &guest)?;
            for n in &self.literals {
                calls.load(&mut s, n, true)?;
            }
            let h = calls.load(
                &mut s,
                &index.parse().map_err(|_| "invalid_operation")?,
                false,
            )?;
            calls.seal.call(&mut s, ()).map_err(trap)?;
            calls.check(&mut s)?;
            let ans = self
                .compute(&mut s, &guest)?
                .call(&mut s, h)
                .map_err(trap)?;
            calls.check(&mut s)?;
            if ans < 0 {
                return Err("invalid_operation".into());
            }
            let len = calls.serialize.call(&mut s, ans).map_err(trap)?;
            calls.check(&mut s)?;
            if len <= 0 || len as usize > self.rules.memory_bytes {
                return Err("invalid_operation".into());
            }
            let sign = calls.sign.call(&mut s, ()).map_err(trap)?;
            let bytes = (0..len)
                .map(|i| calls.output.call(&mut s, i).map(|b| b as u8).map_err(trap))
                .collect::<Result<Vec<_>, _>>()?;
            let n = IBig::from(UBig::from_le_bytes(&bytes));
            Ok((if sign < 0 { -n } else { n }).to_string())
        })();
        let (value, outcome) = if s.data().denied {
            (None, "memory_exhausted".into())
        } else {
            match term {
                Ok(v) => (Some(v), "value".into()),
                Err(e) => (None, e),
            }
        };
        (
            Execution {
                index: index.to_owned(),
                value,
                outcome,
            },
            fuel.saturating_sub(s.get_fuel().unwrap_or(0)),
        )
    }
}

#[cfg(test)]
mod pooling_tests {
    use super::*;
    use crate::{language::parse, lowering::lower, GUEST};

    #[test]
    fn pooled_stores_preserve_resource_failures_and_do_not_share_answers() {
        assert!(Runtime::new(b"malformed").is_err());
        let guest = wat::parse_str("(module)").unwrap();
        let mut empty = Runtime::new(&guest).unwrap();
        // An inert WASM custom section makes the bytes differ from the
        // built-in guest. Compare the two allocators on identical semantics.
        let mut external_guest = GUEST.to_vec();
        external_guest.extend_from_slice(&[0, 2, 0, 1]);
        let mut external = Runtime::new(&external_guest).unwrap();
        let mut pooled = Runtime::new(GUEST).unwrap();
        assert!(external.engine.pooling_allocator_metrics().is_none());
        assert!(empty.engine.pooling_allocator_metrics().is_none());
        assert_eq!(
            pooled.engine.pooling_allocator_metrics().is_some(),
            cfg!(target_pointer_width = "64")
        );
        let script = "(program (return (add (int -30000000000000000000000) (mul $index $index))))";
        let mut module = lower(&parse(script, false).unwrap()).unwrap();
        assert_eq!(
            empty.prepare(&module).unwrap().execute("2").outcome,
            "worker_failure"
        );
        let wide = (dashu_int::IBig::ONE << 600usize).to_string();
        let indices = [
            wide,
            "-17".into(),
            "invalid".into(),
            "0".into(),
            "33".into(),
        ];
        for (fuel, memory_bytes) in [
            (16_000_000, 64 << 20),
            (0, 0),
            (0, 64 << 20),
            (500, 64 << 20),
            (16_000_000, 4096),
            (16_000_000, 64 << 20),
        ] {
            module.rules.fuel = fuel;
            module.rules.memory_bytes = memory_bytes;
            assert_eq!(
                external.run(&module, &indices).unwrap(),
                pooled.run(&module, &indices).unwrap()
            );
            module.literals[0] = (fuel + 5).to_string();
        }

        let mut other = module.clone();
        other.literals[0] = "0".into();
        let compared =
            crate::comparison::frozen(&mut pooled, &module, &other, &indices[1..]).unwrap();
        assert_eq!((compared.executed, compared.stop_reason), (1, "difference"));
        assert_eq!(pooled.indexed_work(), (0, 2));
    }
}
