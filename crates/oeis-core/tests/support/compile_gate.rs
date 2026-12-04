//! Loaded only by the process-cancellation test. Pause Wasmtime while it is
//! publishing compiled candidate code, before an execution store or fuel exists.
use oeis_core::{language::parse, lowering::lower, runtime::compile_candidate};
use std::{fs, path::PathBuf, sync::Arc, thread};
use wasmtime::{Config, CustomCodeMemory, Engine};
struct Gate(PathBuf);
impl CustomCodeMemory for Gate {
    fn required_alignment(&self) -> usize {
        4096
    }
    fn publish_executable(&self, _: *const u8, _: usize) -> wasmtime::Result<()> {
        fs::write(&self.0, b"compiling").unwrap();
        loop {
            thread::park();
        }
    }
    fn unpublish_executable(&self, _: *const u8, _: usize) -> wasmtime::Result<()> {
        Ok(())
    }
}
#[no_mangle]
pub extern "C" fn blocked_candidate() {
    let mut config = Config::new();
    config.consume_fuel(true);
    config.with_custom_code_memory(Some(Arc::new(Gate(
        std::env::var_os("OEIS_TEST_READY").unwrap().into(),
    ))));
    let engine = Engine::new(&config).unwrap();
    let candidate =
        lower(&parse("(program (return (add $index (int 7))))", false).unwrap()).unwrap();
    compile_candidate(&engine, &candidate.wasm).unwrap();
}
