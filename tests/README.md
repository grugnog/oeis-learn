# Running the test suites

Follow the [CPU setup](../specs/004-harden-discovery/quickstart.md#install-on-cpu)
and run the commands from the repository root. If you already have a development
install, refresh it with `python -m pip install -e '.[test]'` to install pytest-xdist.

## CPU

Run these groups one after another on a single host. The [CPU workflow](../.github/workflows/cpu.yml)
uses separate runners so the groups can overlap. It builds one wheel for all
Python jobs and reuses the native compiler fixture built by Cargo.
The parallel job also installs the optional storage readers so that
Parquet and DuckDB checks run. To include them locally, install the
wheel with `[test,test-storage]` or run
`python -m pip install -e '.[test,test-storage]'` in a development environment.

Run `rustup toolchain install` from the repository root to use the same
[compiler and WebAssembly target](../rust-toolchain.toml) as CI and the workstation
image. Changes to the compiled guest can shift the fuel required by a program.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cargo test --locked --workspace
python -m pytest -q -m 'not hip and not (serial or triton or triton_jit)' \
  -n auto --maxprocesses=4 --dist=worksteal
python -m pytest -q -m 'serial and not hip' -n 0
```

The serial group includes a long recovery test with 8,193 suspended jobs.
It checks fixed work counts and feedback, then compares the recovered
evidence, membership and learning hashes with an uninterrupted run using
the same wheel and catalog. The hashes depend on the exact WebAssembly
guest and SQLite inventory bytes. Keep the paused-owner watchdog test in
this group too. Its deadline includes child startup, which can stall when
other tests are starting their own worker pools.

Run endurance and performance comparisons on an otherwise idle
machine. Give each attempt its own state, worker metrics and writable
caches. Keep the offline compiler checks separate from interpreter mode.

The parallel group uses up to four workers because individual tests also launch
worker pools. Add ordinary tests without a marker. Use `serial` for tests that
stress the host or reuse PyTorch's in-process compiler cache. Mark just the
affected parameter when a test exercises several backends.

For debugging, `python -m pytest tests/test_worker_recovery.py -x` runs one file
in one process. Plain pytest leaves distribution off.

## Kernel tests on CPU

Use a separate Linux environment with CPU PyTorch and install the kernel
dependencies. Run offline AMD compilation and the interpreter in separate
Python processes because Triton reads its mode at import time.

```bash
python -m pip install -e '.[test,test-kernels]'
env -u TRITON_INTERPRET python -m pytest -q -m 'triton_jit and not hip'
TRITON_INTERPRET=1 python -m pytest -q -m 'triton and not hip' \
  -n auto --maxprocesses=4 --dist=worksteal
```

Tests marked `hip` require accelerator hardware. Run them separately with
`python -m pytest -q -m hip -n 0` on a suitable workstation.

## Test layout

Keep fixtures local to their test file unless several modules need them.
Shared pytest fixtures live in `conftest.py`. Import reusable builders and
assertions from `fixtures/`. Worker entry points live in `worker_fixture.py`
and `worker_interrupt.py` so subprocesses can import them.
Use [the test drivers](fixtures/drivers.py) to run a single page, deliver
a worker reply or drain a fixture synchronously. They use the installed
archive, worker and learner. [Receipt queries](fixtures/receipts.py) and
[seal oracles](fixtures/seals.py) inspect the resulting evidence separately.
The standalone guest check runs outside the checkout without those helpers.

* `test_search.py` covers proposal selection and scheduling.
* `test_worker_recovery.py` covers worker cancellation, transport and deadlines.
* `test_checkpoint_timing.py` covers timed saves and shutdown.
* `test_recovery.py` covers paired archive integrity, fallback and recovery.
* `test_migration.py` imports a stopped format-6 publication built by `fixtures/format6.py`.
* `test_migration_fast.py` compares serial and parallel imports, checks SQL ordering and rollback, and exercises sealed preview recovery.
* `test_installed_evidence.py` interrupts shard publication, retries installation and checks independent recovery after relocation.
* `test_storage_read_mix.py` compares [training reads](../specs/010-reduce-discovery-storage/quickstart.md#count-historical-reads-during-training) on both installed layouts. Keep its worker replay separate from timed benchmarks.
* `test_universal_evaluation.py` checks the shared evaluator against independent executions.
* `test_obligations.py` exercises the production admission boundary and durable pins.
* `test_evaluation_recovery.py` covers interruption, repeated fuel gaps, explicit repair and the transfer of active work to background checks.
* `test_training_seal.py` compares current and format-6 hashes with independent encodings.
* `test_extended_qualification.py` covers the late mismatch and the isolated long-source replay. Both use generated inputs.
* `test_profile_runtime.py` covers coordinator instrumentation and continuation.
* `test_progress_monitor.py` checks ordinary and detailed reports, including historical counters.
