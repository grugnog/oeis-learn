# Running the test suites

Follow the [CPU setup](../specs/004-harden-discovery/quickstart.md#install-on-cpu)
and run the commands from the repository root. If you already have a development
install, refresh it with `python -m pip install -e '.[test,storage]'` to install pytest-xdist.

## CPU

Run these groups one after another on a single host. The [CPU workflow](../.github/workflows/cpu.yml)
uses separate runners so the groups can overlap. It builds one wheel for all
Python jobs and reuses the native compiler fixture built by Cargo.
The storage extra covers activated saves. The CPU wheel smoke test also
checks that a new run works without PyArrow.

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
guest and SQLite inventory bytes. Keep the paused-owner watchdog,
stalled checker and worker loss tests in this group. Their deadlines include
child startup, which can stall when other tests start worker pools.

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
* `test_checkpoint_publication.py` and `test_checkpoint_fallback.py` cover interrupted commits and recovery from either surviving image.
* `test_checkpoint_archives.py`, `test_checkpoint_readers.py` and `test_checkpoint_seals.py` cover range integrity, historical review, scoring and proof reuse.
* `test_checkpoint_repack.py` and `test_checkpoint_retirement.py` cover offline copies, reader pins, space accounting and cleanup.
* `test_work_ledger.py` and `test_native_storage.py` check scheduler debt, stored values and SQLite cursor behavior.
* `test_publication_queries.py`, `test_publication_updates.py` and `test_template_reporting.py` cover ordering, bounded seeks, withdrawal and template commitments.
* [Shard fixtures](fixtures/shards.py) compare imported records to the stopped producer and exercise private writes.
* `test_migration.py` checks that a repacked save remains portable after reactivation.
* `test_migration_fast.py` checks ordering, proof workers and interruption.
* `test_installed_evidence.py` interrupts shard publication, retries installation and checks independent recovery after relocation.
* `test_activation_launcher.py` checks read-only inputs, approval arguments and refusal of retired options without Podman.
* `test_universal_evaluation.py` checks the shared evaluator against independent executions.
* `test_obligations.py` exercises the production admission boundary and durable pins.
* `test_evaluation_recovery.py` covers interruption, repeated fuel gaps, explicit repair and the transfer of active work to background checks.
* `test_training_seal.py` compares current publication hashes with independent encodings.
* `test_extended_qualification.py` covers the late mismatch and the isolated long-source replay. Both use generated inputs.
* `test_profile_runtime.py` covers coordinator instrumentation and continuation.
* `test_progress_monitor.py` checks ordinary and detailed reports, including historical counters.
