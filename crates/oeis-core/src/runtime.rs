//! Final WASM execution. Compiled code is reusable, an arena belongs to one input.
use crate::lowering::{validate_candidate, Lowered, ABI};
use dashu_int::{IBig, UBig};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use wasmtime::{Config, Engine, Instance, Linker, Module, ResourceLimiter, Store, Trap, TypedFunc};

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
#[derive(Clone, Debug, Serialize, Deserialize)]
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
#[cfg(feature = "cache-trial")]
struct Resolved {
    imports: Vec<wasmtime::ModuleExport>,
    compute: wasmtime::ModuleExport,
}

#[cfg(feature = "cache-trial")]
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

#[cfg(feature = "cache-trial")]
#[derive(Clone, Copy)]
pub struct IndexedConfig {
    programs: usize,
    resolved_imports: bool,
}

#[cfg(feature = "cache-trial")]
impl IndexedConfig {
    pub fn new(programs: usize, resolved_imports: bool) -> Result<Self, String> {
        if !matches!(programs, 4 | 16 | 32 | 64) {
            return Err("expected 4, 16, 32, or 64 indexed programs".into());
        }
        Ok(Self {
            programs,
            resolved_imports,
        })
    }
}

/// Compiled modules and decoded constants shared across independent input arenas.
pub struct Prepared {
    engine: Engine,
    guest: Module,
    module: Module,
    #[cfg(feature = "cache-trial")]
    resolved: Option<Resolved>,
    literals: Vec<IBig>,
    rules: Rules,
}

// Private to a runtime (one exact guest, engine configuration and build).
// Four active programs by default, each with at most 4 MiB charged execution data.
// Never retain oversized package keys or share mutable WASM stores.
#[derive(Default)]
struct Answers {
    values: HashMap<String, Execution>,
    bytes: usize,
    hits: usize,
    misses: usize,
}

// The owner can read totals even after individual packages have been evicted.
#[derive(Default)]
struct Work {
    hits: AtomicU64,
    executions: AtomicU64,
}

pub struct Indexed {
    prepared: Prepared,
    work: Arc<Work>,
    answers: Mutex<Answers>,
    #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
    shared: Option<crate::shared_execution::Program>,
}

impl Indexed {
    pub fn stats(&self) -> (usize, usize) {
        let a = self.answers.lock().unwrap();
        (a.hits, a.misses)
    }

    pub fn execute(&self, index: &str) -> Execution {
        self.resolve(index, || (self.prepared.execute(index), false))
    }

    /// Keep a page across consecutive positions, including a partial page
    /// on an early return. Use the local cache before touching shared state.
    pub(crate) fn stream(&self) -> impl FnMut(&str) -> Execution + '_ {
        #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
        let mut pages = self.shared.as_ref().map(|program| program.stream());
        move |index| {
            #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
            if let Some(stream) = &mut pages {
                return self.resolve(index, || stream.get(index, || self.prepared.execute(index)));
            }
            self.execute(index)
        }
    }

    fn resolve(&self, index: &str, compute: impl FnOnce() -> (Execution, bool)) -> Execution {
        let mut a = self.answers.lock().unwrap();
        if let Some(answer) = a.values.get(index).cloned() {
            self.work.hits.fetch_add(1, Relaxed);
            a.hits += 1;
            return answer;
        }
        let (result, shared) = compute();
        if shared {
            self.work.hits.fetch_add(1, Relaxed);
            a.hits += 1;
        } else {
            self.work.executions.fetch_add(1, Relaxed);
            a.misses += 1;
        }
        let cost = 256 + 2 * index.len() + result.value.as_ref().map_or(0, String::len);
        if cost + a.bytes <= 4 * 1024 * 1024 && matches!(result.outcome.as_str(),
            "value" | "invalid_operation" | "memory_exhausted" | "fuel_exhausted")
        {
            a.values.insert(index.to_owned(), result.clone());
            a.bytes += cost;
        }
        result
    }
}

pub struct Runtime {
    #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
    pub(crate) pages: Option<Arc<crate::shared_execution::Pages>>,
    #[cfg(feature = "cache-trial")]
    config: Option<IndexedConfig>,
    work: Arc<Work>,
    recent: VecDeque<(Lowered, Arc<Indexed>)>,
    engine: Engine,
    guest: Module,
    modules: VecDeque<(Vec<u8>, Module)>,
}
impl Runtime {
    pub fn new(guest: &[u8]) -> Result<Self, String> {
        Self::from_config(guest, Config::new())
    }

    fn from_config(guest: &[u8], mut config: Config) -> Result<Self, String> {
        config.consume_fuel(true);
        let engine = Engine::new(&config).map_err(trap)?;
        let guest = Module::new(&engine, guest).map_err(|e| format!("guest module: {e}"))?;
        Ok(Self {
            engine,
            guest,
            modules: VecDeque::new(),
            #[cfg(feature = "cache-trial")]
            config: None,
            recent: VecDeque::new(),
            #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
            pages: None,
            work: Arc::default(),
        })
    }
    #[cfg(feature = "cache-trial")]
    #[cfg(any(feature = "pyo3", test))]
    pub(crate) fn trial(guest: &[u8], policy: IndexedConfig, pooled: bool) -> Result<Self, String> {
        let mut config = Config::new();
        // Only the thread-local trial worker can request this allocator.
        // One input at a time uses two core instances, one memory and one
        // table. Keep historical guests on the original allocation strategy.
        if pooled && cfg!(target_pointer_width = "64") && guest == crate::GUEST {
            let mut pool = wasmtime::PoolingAllocationConfig::default();
            pool.total_core_instances(4)
                .total_memories(2)
                .total_tables(2);
            config.allocation_strategy(wasmtime::InstanceAllocationStrategy::Pooling(pool));
        }
        Ok(Self::from_config(guest, config)?.with_indexed(policy))
    }

    #[cfg(feature = "cache-trial")]
    pub fn with_indexed(mut self, config: IndexedConfig) -> Self {
        self.clear_indexed();
        self.config = Some(config);
        self
    }

    pub fn indexed(&mut self, exe: &Lowered) -> Result<Arc<Indexed>, String> {
        if let Some(i) = self.recent.iter().position(|(key, _)| key == exe) {
            let item = self.recent.remove(i).unwrap();
            let handle = item.1.clone();
            self.recent.push_front(item);
            return Ok(handle);
        }
        let handle = Arc::new(Indexed {
            prepared: self.prepare(exe)?,
            work: self.work.clone(),
            answers: Mutex::default(),
            #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
            shared: self.pages.as_ref().and_then(|p| crate::shared_execution::Program::new(p, exe)),
        });
        let bytes = exe.wasm.len() + exe.literals.iter().map(|s| 32 + s.len()).sum::<usize>();
        if bytes <= 1024 * 1024 {
            self.recent.push_front((exe.clone(), handle.clone()));
            let programs = 4;
            #[cfg(feature = "cache-trial")]
            let programs = self.config.map_or(programs, |c| c.programs);
            self.recent.truncate(programs);
        }
        Ok(handle)
    }

    pub fn indexed_work(&self) -> (u64, u64) {
        (self.work.hits.load(Relaxed), self.work.executions.load(Relaxed))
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
            self.modules.remove(at).unwrap()
        } else {
            (
                exe.wasm.clone(),
                compile_candidate(&self.engine, &exe.wasm)?,
            )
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
            engine: self.engine.clone(),
            guest: self.guest.clone(),
            #[cfg(feature = "cache-trial")]
            resolved: self
                .config
                .filter(|c| c.resolved_imports)
                .and_then(|_| Resolved::new(&self.guest, &module)),
            module,
            literals,
            rules: exe.rules.clone(),
        })
    }

    pub fn run(&mut self, exe: &Lowered, indices: &[String]) -> Result<Vec<Execution>, String> {
        let prepared = self.prepare(exe)?;
        Ok(indices.iter().map(|index| prepared.execute(index)).collect())
    }
}

impl Prepared {
    fn compute(
        &self,
        s: &mut Store<Limits>,
        guest: &Instance,
    ) -> Result<TypedFunc<i32, i32>, String> {
        #[cfg(feature = "cache-trial")]
        if let Some(resolved) = &self.resolved {
            let imports = resolved
                .imports
                .iter()
                .map(|key| {
                    guest
                        .get_module_export(&mut *s, key)
                        .ok_or("worker_failure")
                })
                .collect::<Result<Vec<_>, _>>()?;
            let instance = Instance::new(&mut *s, &self.module, &imports).map_err(trap)?;
            return instance
                .get_module_export(&mut *s, &resolved.compute)
                .and_then(|item| item.into_func())
                .ok_or("worker_failure")?
                .typed::<i32, i32>(&*s)
                .map_err(trap);
        }
        let mut linker = Linker::new(&self.engine);
        for op in ABI {
            let f = guest.get_func(&mut *s, op).ok_or("worker_failure")?;
            linker.define(&*s, "oeis.big.v1", op, f).map_err(trap)?;
        }
        let inst = linker.instantiate(&mut *s, &self.module).map_err(trap)?;
        inst.get_typed_func::<i32, i32>(&mut *s, "compute")
            .map_err(trap)
    }

    pub fn execute(&self, index: &str) -> Execution {
        let mut s = Store::new(
            &self.engine,
            Limits {
                memory: self.rules.memory_bytes,
                denied: false,
            },
        );
        s.limiter(|l| l);
        let term = (|| {
            s.set_fuel(self.rules.fuel).map_err(trap)?;
            let guest = Instance::new(&mut s, &self.guest, &[]).map_err(trap)?;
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
        Execution {
            index: index.to_owned(),
            value,
            outcome,
        }
    }
}

#[cfg(all(feature = "cache-trial", test))]
mod pooling_tests {
    use super::*;
    use crate::{language::parse, lowering::lower, GUEST};

    #[test]
    fn pooled_stores_preserve_resource_failures_and_do_not_share_answers() {
        let policy = IndexedConfig::new(32, true).unwrap();
        assert!(Runtime::trial(b"malformed", policy, true).is_err());
        let guest = wat::parse_str("(module)").unwrap();
        let mut empty = Runtime::trial(&guest, policy, true).unwrap();
        let mut original = Runtime::new(GUEST).unwrap();
        let mut pooled = Runtime::trial(GUEST, policy, true).unwrap();
        // Identical answers alone cannot show that the opt-in took effect.
        assert!(original.engine.pooling_allocator_metrics().is_none());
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
            let a = original.run(&module, &indices).unwrap();
            let b = pooled.run(&module, &indices).unwrap();
            assert_eq!(
                serde_json::to_value(&a).unwrap(),
                serde_json::to_value(&b).unwrap()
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
