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
            fuel: 10_000_000,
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
/// Compiled modules and decoded constants shared across independent input arenas.
pub struct Prepared {
    engine: Engine,
    guest: Module,
    module: Module,
    literals: Vec<IBig>,
    rules: Rules,
}

// Private to a runtime (one exact guest, engine configuration and build).
// Four active programs, each with at most 4 MiB charged execution data.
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
}

impl Indexed {
    pub fn stats(&self) -> (usize, usize) {
        let a = self.answers.lock().unwrap();
        (a.hits, a.misses)
    }

    pub fn execute(&self, index: &str) -> Execution {
        let mut a = self.answers.lock().unwrap();
        if let Some(answer) = a.values.get(index).cloned() {
            self.work.hits.fetch_add(1, Relaxed);
            a.hits += 1;
            return answer;
        }
        self.work.executions.fetch_add(1, Relaxed);
        a.misses += 1;
        let result = self.prepared.execute(index);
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
    work: Arc<Work>,
    pub(crate) share: bool,
    recent: VecDeque<(Lowered, Arc<Indexed>)>,
    engine: Engine,
    guest: Module,
    modules: VecDeque<(Vec<u8>, Module)>,
}
impl Runtime {
    pub fn new(guest: &[u8]) -> Result<Self, String> {
        Self::configured(guest, Config::new())
    }

    #[cfg(feature = "pyo3")]
    pub fn for_fit_replay(guest: &[u8]) -> Result<Self, String> {
        // Wasmtime's default virtual reservation alone can exceed RLIMIT_AS.
        // Keep the same guest and execution limits with explicit bounds checks.
        let mut config = Config::new();
        config.memory_reservation(Rules::default().memory_bytes as u64).memory_guard_size(0);
        Self::configured(guest, config)
    }

    fn configured(guest: &[u8], mut config: Config) -> Result<Self, String> {
        config.consume_fuel(true);
        let engine = Engine::new(&config).map_err(trap)?;
        let guest = Module::new(&engine, guest).map_err(|e| format!("guest module: {e}"))?;
        Ok(Self {
            engine,
            guest,
            modules: VecDeque::new(),
            recent: VecDeque::new(),
            work: Arc::default(),
            share: true,
        })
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
        });
        let bytes = exe.wasm.len() + exe.literals.iter().map(|s| 32 + s.len()).sum::<usize>();
        if bytes <= 1024 * 1024 {
            self.recent.push_front((exe.clone(), handle.clone()));
            self.recent.truncate(4);
        }
        Ok(handle)
    }

    pub fn indexed_work(&self) -> (u64, u64) {
        (self.work.hits.load(Relaxed), self.work.executions.load(Relaxed))
    }

    pub fn clear_indexed(&mut self) {
        self.recent.clear();
        self.work = Arc::default();
        self.share = true;
    }

    pub(crate) fn uncached(&mut self, exe: &Lowered) -> Result<impl Fn(&str) -> Execution + use<>, String> {
        let prepared = self.prepare(exe)?;
        let work = self.work.clone();
        Ok(move |index: &str| {
            work.executions.fetch_add(1, Relaxed);
            prepared.execute(index)
        })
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
            let mut linker = Linker::new(&self.engine);
            for op in ABI {
                let f = guest.get_func(&mut s, op).ok_or("worker_failure")?;
                linker.define(&s, "oeis.big.v1", op, f).map_err(trap)?;
            }
            let inst = linker.instantiate(&mut s, &self.module).map_err(trap)?;
            let ans = inst
                .get_typed_func::<i32, i32>(&mut s, "compute")
                .map_err(trap)?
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
