# Local CPU validation

Linux x86-64, Rust 1.100.1, Python 3.12.14, maturin 1.16.0,
Z3 5.4.1.0, CPU torch 2.15.0, pyarrow 27.0.0, Triton 3.9.0,
pytest 9.2.0 and pytest-xdist 3.9.0. The native tests use the compiler
gate and the locked workspace. The release extension embeds the guest.
The CPU check uses the CI selectors with three ordinary workers, one
process for serial work and two interpreter workers. Each stateful
case owns a disposable directory. No timed finding uses the parallel
suite as its load generator.

## Build and boundaries

* Passed `cargo test --locked --workspace --no-fail-fast` with 148 tests.
  One earlier pass exhausted the existing fitting budget on a case
  expecting an inconsistent binding under concurrent load. The same
  binary passed alone, then all fitting cases passed with the full
  workspace and two Rust test threads. The final locked run used one
  Rust test thread. No solver settings changed.
* Built the locked release wheel and installed it in a separate environment
  with preinstalled dependencies. Passed `test_installed_guest.py` from
  outside the checkout under `python -I` without `LD_LIBRARY_PATH`.
  Compared the packaged Python sources with the working tree. The
  in-progress build used the checked-out planning revision as its build
  label. Workstation images must be built for the final pushed revision.
* Passed shell syntax for the HIP launcher and migration script,
  `--help` on the profile script and monitor, and the installed CLI
  and consolidation subcommand. The [real predecessor rehearsal](recovery.md)
  independently verifies the previous program's files and history.
* The additional seven final recovery, receipt and study checks passed.
  The private comparison exercised both independent clones on CPU,
  reuse with an identical manifest, refusal after changes to a completed
  result or settings, and byte-for-byte equality of all source files.
  Preparation and comparison on the workstation remain outstanding.
* The new 64 KiB scheduling regression first failed under rotation.
  Resuming a sibling after selecting its owner also failed the two-owner
  test. Filtering at candidate selection passed the full ledger suite
  and the wide spill and restart case on the rebuilt wheel (46 checks).
  The final build repeated the [two-generation rehearsal](recovery.md)
  from fresh predecessor state, including the old-reader rollback.

## Reused acceptance coverage

The trained writer and decoder checks already live in
[the decoder suite](../../tests/test_decoder_variants.py) and its
[replay fixture](../../tests/fixtures/decoder.py). Reuse them alongside
[the kernel cases](../../tests/test_writer_variants.py). They compare
the trained CPU fallback, RNG after a draw, legal scores and transitions,
buffered and fresh versions after an update, fault handling and restored
verification work for all three variants. The compiled branch runs
serially. Interpreter replay and offline compilation have separate
processes. Emulation checks explicit tensor movement and buffer
ownership. It cannot validate accelerator timing, a physical memory
transfer or HIP graph execution.

The real predecessor exercise and the end-to-end learner studies run
in separate processes from the pytest jobs. The prepared copies use
their own caches and database roots. No test relies on another test's
worker counters or the uploaded training state. Local comparisons
rebuild the guest from the locked sources. The [upload](inputs.md)
has a different guest digest and provides test cases only.

## CPU matrix outcome

All failures below passed on follow-up. This was a broad pass plus
targeted reruns during development. There was no single all-green
Python invocation of the final tree. Do not add the overlapping runs
to estimate the number of tests.

| Selector | Broad pass | Follow-up |
| --- | --- | --- |
| Ordinary CPU, three xdist workers | 1,497 passed, 25 failed | All 13 non-transport failures passed in the targeted group of 62. All 12 transport cases passed in the quiet group. |
| Serial CPU | 38 passed, 4 failed | The four stalled transport and recovery cases passed in the quiet group with their original deadlines. |
| Offline AMD compilation | 1 passed | Triton warned about its future FP fusion default. No setting changed. |
| CPU Triton interpreter, two workers | 5 passed | Includes switch after update, checkpoint preservation on fault and fused output checks. |

After changes during collection, a supplementary run of the affected
modules passed 255 and repeated six of the above failures. The fixes
covered original verified ends, opening work under pressure, holding
solver handoffs, reporting exposure across process changes and the
small-budget page regression. Several tests depended on a second
independent sweep or a specific grant. Select that control explicitly
when testing worker execution and keep a separate assertion for reuse.
Update the worker fixture's mock leases to carry the real allowance.
Check the sealed source from a stationary tree.

The original xdist and serial runs overlapped other development jobs,
including native builds. The quiet group passed all 16 cases in 135 s
without a build, profiler or competing pytest session. No watchdog,
worker count or startup window was relaxed to make the tests pass.
The long serial cases passed on their initial run, including the
8,193 parked owner recovery across checkpoints (1,162 s) and ordered
replay of the largest generated sources (120 s). The HIP device tests
remain outside CPU validation.
