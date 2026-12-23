# Validating Spec 007

[Plan](plan.md) · [Replay and timing](contracts/trials.md) · [Solver agreement](contracts/solver.md) · [Round contract](contracts/workstation.md)

Run from the checkout root on Linux. [Local evidence and build
revisions](results.md) cover the CPU stage. The [Spec 006 refresh](../006-profile-whole-system/refresh.md)
was round one. The [completed screen](results.md#phase-11--first-workstation-screen)
was round two. The [short diagnostic](results.md#round-three-on-hip-t225)
completed round three. The [Phase 16 comparisons](#phase-16-comparisons)
are separate, approved follow-ups to the [Phase 15 CPU checks](#phase-15-cpu-checks).
[Phase 17](#phase-17-cpu-solver-comparison) reuses the existing data on CPU.
Ordinary training still uses the existing Python worker manager, automatic
startup sizing, writer, Z3 and format-6 saves. No screen result changes
those defaults. The [visible-prompt cache correction](results.md#phase-8-correctness-and-review)
is a separate change on the review branch. Review its behavioral scope before
using this branch for ordinary training.

## Phase 22 short latency study

[Decision and controls](results.md#phase-22-local-evidence) · [Workstation contract](contracts/workstation.md#phase-22-latency-screen-and-single-sustained-follow-up) · [Check dispatch](dispatch-latency.md) · [Recipient reuse](qualification-costs.md) · [Loop checkpoints](loop-checkpoints.md)

Keep training stopped, leave the original catalog, history and caches in
place and keep other heavy work off the workstation. Use the existing
`007-optimize-discovery-throughput` checkout with the original reference
commit `f44cd6b86818a9b5d16122113c5531be424a2a7a` available locally.
Run only the short study now.

```bash
git pull --ff-only && ./scripts/benchmark-007.py latency
```

* The command checks both wheels before copying. Every arm uses a new
  private copy of the same publication. It warms up for 4,096 pages and
  measures 20,480 more with fixed 2/12/14 workers. Each measured window
  should take roughly 7–9 minutes at the previous rates. Restores,
  warm-up, builds, copy and input checks are additional. These estimates
  impose no deadline. The five short arms skip publication and restart.
* R is the previous Python reference. S uses Rust workers, pooled
  execution, shared execution pages and native parents and loops. D
  adds earlier check dispatch. C adds recipient input reuse. P runs C
  with execution sharing off. Keep full matching and Z3 throughout.
* The default output is `~/oeis-007-latency`. Set `OEIS_RUN` for a
  nonstandard stopped save or specify `--state`, `--catalog` and
  `--output`. Each output must be independent of the training files.
  Follow progress in the terminal and in the printed guest log.
  Ctrl-C stops safely. Repeat **the same command without pulling**
  on the same revision and inputs. Completed receipts are reused.
  An interrupted arm starts again on a fresh copy.
* Share just **`~/oeis-007-latency/review.zip`**. The offline reader
  checks identities, active measurements and comparisons. A partial
  review exits nonzero. Add `--json` for interval and worker detail.

```bash
./scripts/benchmark-007.py review ~/oeis-007-latency/review.zip
```

### Sustained validation after review

Wait for selection before doing this. Keep the earlier
`~/oeis-007-matched` directory intact, including both `manifest.json`
and `review.zip`. With the original stopped inputs, test **only the
selected candidate** against the first complete historical reference.

```bash
./scripts/benchmark-007.py confirm --reference ~/oeis-007-matched
```

The controller checks the old manifest and review against the current
source seal and device before building. It never imports an old
candidate. If the source changed, the old files are unavailable, or a
contemporary control is preferred, use one new A/B instead.

```bash
./scripts/benchmark-007.py confirm
```

At this revision both approaches test C. Choose one approach after reviewing the short screen. Both use `~/oeis-007-confirm/review.zip` and the
same resume rules. Use a new output directory if changing approaches
after collecting data. Each new observation includes the 24,000-page
startup prefix, 3,900 active seconds with ordinary saves, exit
publication and a separate fresh-process restart. A single observation
cannot measure repeatability. Neither command changes ordinary training.

## Phase 21 matched comparison

This six-arm run is complete. The instructions below document the original schedule.

[Local results](results.md#phase-21--retained-state-and-shared-execution) · [Live parents](retained-state.md) · [Cross-target value](repeat-value.md) · [Execution sharing](shared-execution.md) · [Visible matching](visible-index.md) · [Rewrite safety](deferred-comparison.md)

Stop training and other heavy work. Keep the existing catalog, history
and save in place. On the HIP workstation use a clean checkout of
`007-optimize-discovery-throughput` with the original control commit
`f44cd6b86818a9b5d16122113c5531be424a2a7a` available locally.

```bash
git pull --ff-only && ./scripts/benchmark-007.py matched
```

Allow **roughly 9–11 hours**, plus initial image preparation. Six
65-minute measurements account for 6½ hours. Each stage also copies
the save, restores twice, warms up, publishes on exit and verifies
continued training in a fresh guest. The estimate uses the last
workstation run's restore and release times. The retained-state
experiment can change both. There is no total time limit.

Use the same `OEIS_RUN`, `OEIS_CATALOG` and `OEIS_RENDER_NODE` as for
the previous comparison, or supply `--state` and `--catalog`. Keep the
output directory outside those trees and the checkout. The default
is `~/oeis-007-matched`. Only one private learner copy is live at once.
Leave space for two images, the copy and its new generations.

- Before copying the save the controller checks the installed native library
  in both images, including cached images. The check needs no GPU or state
  mounts. If it fails, `failure.log` includes the image ID and probe output.
  A wheel mismatch lists expected and observed revisions, trial features
  and solver work limits. Keep the failed directory for diagnosis.
- Expect R/C, C/R, R/C on independent copies of the same sealed opening.
  R is the unchanged control wheel. C uses the current trial wheel,
  Rust worker management, pooled Wasmtime, shared execution pages and
  native parent storage. Both use 2 fast, 12 solver and 14 check workers,
  Z3, full matching and the same observer. This isolates the combination
  at the split previously selected by automatic sizing.
- Progress includes the stage, attempt, elapsed time, free space,
  last completion and path to the guest log. Follow that file for
  release counts, active seconds, depth, failures and saves. Restart
  logs are in the same attempt under `restart/guest.log`.
- After an interruption repeat **only** `./scripts/benchmark-007.py matched`
  from the same revision, with unchanged inputs and options. Completed
  stages are reused. An unfinished stage, including an interrupted
  restart, starts from a new copy. For changed inputs, images or code,
  use a fresh `--output`.

Share only **`~/oeis-007-matched/review.zip`**. Read it offline with

```bash
./scripts/benchmark-007.py review ~/oeis-007-matched/review.zip
```

Append `--json` for counters and coordinates. A partial archive is
readable and exits nonzero. Review all pairs, guard flags, qualification
and training rates, worker losses, memory, save and restore times. This
comparison informs the decision to keep or remove experimental code.
The [qualification contract](contracts/workstation.md#qualification)
still applies before making a sustained production claim.

## Phase 20 finalist

[Decision and evidence](finalist.md) · [Repeated qualifications](qualification-reuse.md) · [Release stalls](stalls.md) · [Solver loss](solver-loss.md)

Stop training and other heavy jobs. From the clean
`007-optimize-discovery-throughput` checkout on the HIP workstation run

```bash
git pull --ff-only && ./scripts/benchmark-007.py finalist
```

Allow roughly **an hour plus image preparation**, with substantial
uncertainty in copy, restore and publication times. The two previous
fixed I stages took 19 minutes each, including about four minutes of
steady training each. The new comparison adds a second restore and a
private save in each stage. There is no overall time limit.

Both stages use a separate copy of the same stopped save with the Rust
manager, pooled Wasmtime and Z3. U uses ordinary automatic sizing. Once
it settles, U warms up for 1,200 more pages. I uses 2 fast, 12 solver
and 14 check workers from startup and excludes as many pages as U.
Each measures 12,000 releases. A periodic save, 32 more releases, a
fresh guest restoring that publication and 32 resumed releases follow
outside the measured interval. Only the copies receive writes.

Use the [same overrides as Phase 18](#phase-18-combined-screen). Keep the
state, catalog, output and checkout separate. Leave the input stopped.
For an interruption run `./scripts/benchmark-007.py finalist` again
**without pulling**, from the same revision with the same inputs and
options. A completed stage is reused. Even an interrupted restart
retries the entire unfinished stage on a fresh copy. Private logs
are in `attempts/app-1-{U,I}/NNNN/guest.log` and `restart/guest.log`
beneath the attempt directory. For changed inputs or revision supply
a fresh `--output`.

Share only **`~/oeis-007-finalist/review.zip`**. To check it locally run

```bash
./scripts/benchmark-007.py review ~/oeis-007-finalist/review.zip
```

Read U/I as the change from fixed to automatic. Inspect the actual
allocation and reason, per-second and per-page work, failures, and
the largest measured gap's full GC overlap. Use `review ARCHIVE --json`
for the scaling history, SQL timings, counters, slow phases and
checkpoint evidence. A partial review can be read but exits nonzero.
This screen cannot authorize adoption or a sizing policy change.

## Phase 19 combined screen with solvers

The [17-stage experiment](solver-screen.md) finished at
`ab1650f48c041f8cb066edb2e0154bce66c248cb`.
Its `combined --compare-solvers` launcher and live J implementation
are retired. Use that exact checkout for reproduction. The current
reader still verifies the original evidence.

```bash
./scripts/benchmark-007.py review ~/oeis-007-combined-solvers/review.zip
```

See the [paired qualifications and live results](finalist.md#solver-decision).
Keep normal training on Z3.

## Phase 18 combined screen

[Evidence and six variants](combined-results.md) · [Writer](writer-results.md) · [Solver](solver-downstream.md)

Stop training and leave other heavy jobs idle. From the existing
`007-optimize-discovery-throughput` branch on the HIP workstation run

```bash
git pull --ff-only && ./scripts/benchmark-007.py combined
```

This control screen remains available without cvc5. Skip it for Phase 20. It makes fresh copies of the
same stopped save for 13 windows. Each runs 1,200 warm-up and 12,000
measured pages. Allow **about four hours plus initial image preparation
and checks**, extrapolating 13 × 18,636 / 17 seconds from the previous
application stages. Only about an hour of that is steady-state timing.
Copy speed and the new observations can change the total. No time
estimate stops the run. No new case export is required.

The command honors `OEIS_RUN` (default `~/oeis-state`),
`OEIS_RENDER_NODE`, `--state`, `--catalog` and `--output`. Keep the
output separate from the checkout, state and catalog. To resume after
Ctrl-C rerun `./scripts/benchmark-007.py combined` with the original
arguments, code and inputs. It reuses completed receipts and starts a
partial window over on a fresh copy. Use a new output directory if
anything changes. See [progress and logs](#stop-resume-and-review).

Review locally with the standard library and upload only
`~/oeis-007-combined/review.zip`.

```bash
./scripts/benchmark-007.py review ~/oeis-007-combined/review.zip
```

Inspect both orders, coverage and queue tails. Positive p95 changes
indicate longer waits. A completed screen leaves training unchanged.

## Phase 17 CPU solver comparison

[Results](solver-results.md) · [Design and calibration](solver-policies.md) · [Solver agreement](contracts/solver.md) · [Local checks](results.md#phase-17--cpu-solver-replay)

Use the already completed Phase 16 solver image, the same stopped
publication and the selected capture from the short HIP study. Finish
any timed windows first so database reads and verification cannot
interfere. No new GPU collection or image build is required.

### Export visible problems on the workstation

From the repository root at Phase 17 or later run

```bash
./scripts/export-007-solver.py
```

On the original Phase 16 checkout this also works without a branch switch.

```bash
git fetch origin 007-optimize-discovery-throughput &&
git show 5a8b3a9c:scripts/export-007-solver.py | python3 -
```

The exporter reads the selected successful capture, checks its digest
and verifies the stopped publication. It reads the original template and
checks its archived assignment inside the existing CPU container. The
state and study directories stay unchanged. Overrides are `--state`,
`--solver`, `--hip` and `--output`. A new run requires an unused output
path. The original studies default to `~/oeis-007-solver` and
`~/oeis-007-short`.

**Opt-in data sharing.** `~/solver-007-visible.zip` is an input bundle.
It includes generated program templates, visible index/value pairs, the
selected positions, opaque grouping and request routing flags. A template
can itself contain literals. Grouping obscures entry names, but visible
values may identify sequences. No saved bindings, held-out terms, model
weights, complete jobs, logs or databases are included. Only share this
file when intended. Keep `cases.json`, the source and all receipts private.
The earlier `review.zip` files contain aggregates and cannot be replayed.

### Run the CPU study where the export is available

Use Linux, Python 3.12, a trial wheel built with `pyo3,cache-trial`,
`z3-solver==5.4.1.0` and `cvc5==1.4.0`. From the checkout root run

```bash
python -m assessment.solver.compare ~/solver-007-visible.zip --output ~/comparison-007
```

Ctrl-C and repeat unchanged to resume. Use a new output if the data,
environment or measured code changes. `progress.json` records completed
panels. `summary.json` contains the aggregate results. The private
subdirectories include individual answers. No solver setting is installed
or selected for training. Inspect both orders and use the original
assignment cohort for the incoming solver decision. The pre-routing
population also contains hypothetical attempts on skipped work. Do not
add these denominators together.

## Phase 16 comparisons

[HIP results](short-results.md) · [Design and limits](short-comparisons.md) · [CPU rehearsal](results.md#phase-16--short-comparisons)

Use a clean checkout, a stopped format-6 save and the normal Linux
x86-64 Podman/crun host. Each command builds a pinned private trial
image. The solver image uses CPython 3.12 and a hash-pinned cvc5 1.4.0
wheel. It needs neither Torch nor access to an accelerator. The HIP image
contains the same trial extension without cvc5. Ordinary wheels and
launcher defaults stay unchanged.

### Recover successful database fits

```bash
./scripts/benchmark-007.py solver
```

This is the shortest route to the solver question. It samples up to
2,048 published entry/template pairs before filtering, using seed 731.
Use `--templates N` with a fresh output to vary that count. It checks the
original archived assignments privately, then gives each strategy only
the structure and visible input pairs. A row with no parameters is
counted outside the fitting denominator. No full training run or catalog
is needed. The solver guest tries to keep all strategies on one allowed
logical CPU. If affinity is unavailable it reports that and continues.
Read the table printed on completion or share
`~/oeis-007-solver/review.zip`.

| Row | First pass | If unresolved |
| --- | --- | --- |
| reference | Current fast fitter | Existing presolve and Z3 |
| replace | Bounded Rust fitter | Existing presolve and Z3 |
| supplement | Current fast fitter, then bounded Rust | Existing presolve and Z3 |
| no_z3 | Both first passes | Existing presolve only |
| challenger | Current fast fitter | Existing presolve and cvc5 |

Read the **verified** count first. Every archived case has a known
witness. Compare **Z3 wins recovered before fallback** with **retained
Z3 wins**. A first pass can retain every Z3 win by forwarding every
request. Check how many it solves directly and how much time it saves.
A time ratio of 0.8 means 20% less total service time on mutually
solved cases. A missing ratio means no usable intersection.
Compare aggregate milliseconds per verified solution as well. This
charges attempts that finish without a solution. In the full JSON,
`first_pass` measures independent Rust and incumbent coverage, overlap
and time on shared wins. Per-strategy `z3_avoided`, `fallback`,
`engine_calls`, `alternate`, `known_coverage`, `known_templates_solved`,
`reference_wins` and `z3_wins` separate fast-path benefits, actual engine
calls and recovery of successes. Treat any unsafe arm as unusable.

For a second, distinct population pass `--requests /absolute/path/to/cases.json`
with a fresh output. The optional file is the private capture from the
same stopped publication, for example
`~/oeis-007-short/attempts/capture/0001/result/cases.json` on first-attempt
success. Use the selected attempt number in `attempts/capture/selected.json`.
This replays an ordered prefix up to the same sample count, preserving the
actual visible subsets, repeats, failures and capacity skips as inputs.
Keep it local. Neither population estimates the effect on live retries,
learning or queue pressure.

### Compare the application and isolated components on HIP

This historical launcher requires the Phase 16 checkout at `cd7e17d70172`.
The current review reader accepts its archive. Use [the finalist](#phase-20-finalist)
for the next workstation comparison.

```bash
./scripts/benchmark-007.py hip
```

Run separately from the CPU solver study. Use the ordinary stopped
workstation save, an idle HIP render node and the matching catalog.
The first stage captures 256 pages across two registered regions.
Eight component stages cover two worker splits with both managers,
compilation sharing, cache sizing and dedicated writes, and ordered
admission and reuse. Each runs once on idle hardware and once with a
separate fixed sampler and optimizer load. The admission profile is
isolated from application timing. No code is loaded from a stored
machine-code cache.

| Application rows | Python manager | Rust manager | Check workers |
| --- | --- | --- | ---: |
| Current execution | A | B | 12 |
| Indexed execution, resolved imports | C | D | 12 |
| Same, with allocation pooling | E | F | 12 |
| Current execution, alternate allocation | G | H | 14 |

Fast and solver counts stay at 2 and 12. After an extra A control, the
matrix runs in forward and reverse order. Each arm starts on its own copy
of the same stopped save, releases 1,200 warm-up pages, then measures
12,000 pages. That targets about 85 minutes of **measured application**
work at the refreshed rate. Copying, image setup, recovery, warm-up,
component runs and rechecks are additional. Filesystem support for
reflinks matters. Use `--pages 24000` with a different output for roughly
ten minutes per arm. There is no study wall-clock cutoff.

Review submissions/s and pages/s together with proposal mix, stage
completions and backlogs, deferrals, errors, replacements, optimizer
steps, phase timings, cache counters and one-second system telemetry.
A gain of 0.05 is 5% against the named within-order control. Queue peaks
are sampled at page boundaries. Deferral quantiles measure coordinator
backpressure. Per-route delivery tails are in the isolated allocation
comparison. Hardware counters appear only where available. Share
`~/oeis-007-short/review.zip`.

### Stop, resume and review

Both commands accept `--state PATH` (default `OEIS_RUN` or `~/oeis-state`)
and `--output PATH`. The HIP command also accepts `--catalog PATH` and
honors `OEIS_RENDER_NODE`. Keep the output disjoint from the stopped
state, catalog and checkout. Press Ctrl-C and rerun unchanged to resume.
Completed attempts have content-checked receipts. A partial application
window restarts from its original state. Solver replay saves private
batches. Use a fresh output for changed inputs, code or settings.
Inspect `progress.log`, `failure.log` and `attempts/*/*/guest.log`
locally. Do not upload private snapshots, requests, receipts or logs.

```bash
./scripts/benchmark-007.py review ~/oeis-007-solver/review.zip
./scripts/benchmark-007.py review ~/oeis-007-short/review.zip --json
```

The offline reader uses the Python standard library. A partial report
returns a nonzero exit status. Neither report selects a production change.

## Existing CPU controls

Follow [Install on CPU](../004-harden-discovery/quickstart.md#install-on-cpu)
for Python 3.12+, CPU PyTorch, Rust and the WASM target, pinned Z3, the
editable native extension and pytest. Activate that environment and use
one thread per numerical library for repeatable local controls.

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
cargo test --locked -p oeis-core --test runtime_contract --test comparison \
  --test qualification --test fitting
python -m pytest -q -m 'not hip' \
  tests/test_autoscale.py tests/test_dispatch_counts.py tests/test_search.py \
  tests/test_cross_target.py \
  tests/test_comparison_rates.py tests/test_worker_signature_reuse.py \
  tests/test_rewrite_failures.py tests/test_random_proposals.py \
  tests/test_tested_cache.py tests/test_learning.py tests/test_training_snapshot.py \
  tests/test_recovery.py tests/test_writer_replay.py
```

These controls check the reference, including failure paths. They cannot
establish the performance of a new implementation. Run timing in release
builds on an idle host outside parallel test execution. Exercise all
relevant regression suites before selecting the workstation shortlist.

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
```

To verify either retained profile offline, use its original archive and a
new output path. This does not start a learner or access a GPU.

```bash
report_root="$(mktemp -d)"
python3 scripts/profile-hip.py --review review.zip --output "$report_root/report"
```

Expect the [documented identities](../006-profile-whole-system/refresh.md#evidence-quality).
The refresh reports 924.04 submissions/s, 967.33 between pauses and
2/12/12 workers. Native decoding and measured traffic remain limited.
Withhold these sources and verify the queue and exact-comparison priorities
still follow from the stage, handoff and diagnostic evidence.

## Phase 15 CPU checks

The [nine experiments](cpu-experiments.md) used a private 40-page CPU
fixture and independent stress cases. The permanent generated controls
need no saved state or workstation. Use the CPU environment above.

```bash
cargo test --locked --workspace
python -m pytest -q tests/test_admission_cases.py
```

This exercises signed and sparse positions, wide integers, loops, a
failure at either end, the 10,001 cap and both worker managers on the
same private catalog. It compares independent admission calls with cold,
partially populated and reopened worker databases, including the exact
durable bytes. Test the optional build separately in the [Phase 12
environment](#phase-12-cpu-checks).

```bash
cargo test --locked --workspace --features cache-trial
python -m pytest -q tests/test_cache_trial.py tests/test_admission_cases.py
python -m pytest -q -m 'not hip'
```

For a direct control under that optional build, run the following
from the repository root. This runs both policies on one generated
catalog. Pooling is confined to a 64-bit worker using the built-in
guest. The second argument keeps imports resolved in both arms.
The third argument controls allocation. Each arm uses the same ordered
inputs and starts with its own runtime and empty database.

```bash
python - <<'PY'
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from assessment.cache_trial.admission_cases import check, panel
from oeis_learn import _native
from oeis_learn.tested import TestedStore
from oeis_learn.workers import audit_job

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    catalog, jobs = panel(root)
    results = []
    for pooled in (False, True):
        _native.configure_indexed(32, True, pooled=pooled)
        reader = _native.CatalogReader(str(catalog))
        answers = []
        with closing(TestedStore(root / f"{pooled}.sqlite")) as store:
            for name, job in jobs.items():
                evidence, errors = audit_job(reader, job, cache=store)
                assert not errors
                check(name, evidence)
                answers.append(evidence)
            rows = store.db.execute(
                "SELECT * FROM completed ORDER BY fingerprint, identity"
            ).fetchall()
        results.append((answers, rows, _native.indexed_work()))
    assert results[0] == results[1]
    print(len(answers), "admissions and", len(rows), "durable records agreed")
PY
```

Use `indexed=(32, True, True)` only on the private
[`pool`](../../assessment/cache_trial/pool.py) adapter to exercise
allocation pooling in a spawned trial worker. Omitting the third
argument preserves the Phase 12 control. No training setting selects
this allocator. The historical archive check below is offline. The
decision [remains local](results.md#phases-1315--nine-local-experiments).

## Phase 12 CPU checks

Use a disposable checkout and virtual environment with the CPU prerequisites
above. The [cache trial](cache-architecture.md) uses Linux worker processes
and private test databases. Run from the repository root.

```bash
cargo test --locked --workspace --features cache-trial
python -m pip install -e '.[test]' --config-settings='maturin.build-args=--features pyo3,cache-trial'
python -c 'from oeis_learn._native import CacheBatch, configure_indexed'
python -m pytest -q tests/test_cache_trial.py tests/test_tested_cache.py tests/test_worker_signature_reuse.py
```

The import check catches accidental testing against a default wheel.
The focused tests exercise both managers, independent reopen, eviction,
repair, overlapping misses, interrupted callers and failed owners. For
timings and fixture details see [the local comparison](results.md#phase-12--local-cache-and-execution).
Discard the checkout and environment after testing. Standard builds omit
the trial feature. Ordinary training needs no database migration or service.

## CPU rehearsal after implementation

Run in an empty directory outside all input trees. The CPU rehearsal
includes a format-6 save, reopen and comparison of pending work,
credit, model, optimizer, random streams and the next fresh proposals.
Each of 18 arms executes the same signed requests using scalar, memoized
or grouped execution. The second invocation should reuse all 18 receipts.
The fixture checks the decision procedure. Its timings say nothing about
workstation throughput. Pytest also covers two resumes after disruption.

```bash
trial="$(mktemp -d)"
python scripts/validate-007.py cpu --output "$trial/cpu"
python scripts/validate-007.py cpu --output "$trial/cpu"
python scripts/validate-007.py review "$trial/cpu/review.zip" --output "$trial/report"
```

| Exercise | Expected result |
| --- | --- |
| Replay a fixed schedule twice, then alter one legal choice or evidence record | Reference repeats agree. Locate the first difference and block the altered candidate. |
| Drive direct bursts over background verification and sparse workers | Both routes complete under normal conditions. Detect an injected p99 refill regression even if CPU/job improves. |
| Replay startup windows, add a worker, lose it and reopen the save | Match the [sizing policy](contracts/trials.md#automatic-sizing), preserve pending work and verify fixed overrides bypass scaling. |
| Process old and current reports through the monitor, benchmark and profile readers | Match [Python behavior](contracts/trials.md#python-compatibility) in each mode. Fail on a lost metric, changed unit or wrong reset. |
| Deliver complete and partial replies around the deadline with a suspended relay | Match existing cutoff behavior, account for every sibling and reject retired-incarnation replies. |
| Change source revision, weight version, assignment, index order or execution limits | Reject stale reuse. Demonstrate fresh evidence and unchanged valid hits. |
| Test mixed-length updates and inputs without optional hardware | Identical features, masks, RNG, gradients, model and optimizer. Reuse no in-flight buffer. |
| Interrupt save, kill a worker, recover an earlier format-6 checkpoint and resume buffered pages | Preserve the durable head, previous evidence, next fresh batch and once-only credit. |
| Reopen the right generation but stall before the first completion | Reject the arm despite a valid opening identity. |
| Replay identical [first-pass](contracts/solver.md#two-stage-fitting) requests on each side of dispatch with spare and full solver queues | Count each request once, including skips. A miss defers without an extra retry or deadline. Detect any change in bindings, novelty history or subsequent draws. |
| Remove the easy cases from a candidate's general solver input | Reject the comparison against the original assignment set. Keep first-pass and solver evidence separate. |
| Change which proposals reach fitting without matching discovery time and fitting work | Withhold adoption pending the [selection comparison](contracts/solver.md#downstream-decisions). |
| Use two solver fixtures with different winners and one invalid binding | Account for all results. Reject invalid answers. Equal point estimates alone remain inconclusive. |
| Reverse pair order, inject drift, reset a counter or leave a growing queue | Withhold gains on insufficient or confounded evidence. |
| Replay stable full updates at 100 ms for the reference, 104 ms with extra preparation and 85 ms when it also saves copies. Then supply a simpler 84 ms alternative. | With all guards passing, credit the 15% time reduction only to the combination. Once the 84 ms path is available, choose it and drop the extra preparation. |
| Interrupt, resume twice, corrupt a dependency, crash a candidate and change the source | Reuse independent work. Repeat externally disrupted pairs in full. Retain the candidate failure. Refuse incompatible resume. |
| Rebuild with no private files, then corrupt the ZIP or rehash it with an omitted arm | Reproduce the original totals using the reviewed checkout. Reject malformed evidence and withhold eligibility for a changed schedule. |

Check that successful negative outcomes are reported as completed and
keep the reference. Make no solver eligibility claim before the agreement
in [the solver contract](contracts/solver.md#proposed-decision-rule).

## Workstation rounds after CPU review

These procedures document the completed rounds and their original build
pins. Use the collecting revision for offline review. A new round,
including qualification, requires a separate decision.

Use a clean checkout with the round's frozen builds and manifest settings,
a stopped format-6 installation and an idle Strix Halo device. Follow the
[existing workstation prerequisites](../006-profile-whole-system/quickstart.md#single-hip-profile)
for Podman/crun, the catalog, state and render node. No profiler stack is
required for ordinary timings. Use one fresh, disjoint output directory per
round. The examples use the managed source and the default catalog selection.

### Short diagnostic

Round three used the controller at `6d5e1673`.
Use the same stopped state, catalog and cached KB image as the completed
screen. Keep the original `$HOME/oeis-007-screen-v2` directory intact,
including the private cases and ZIP. Use an idle device. From a clean
checkout of that controller the invocation was

```bash
python3 scripts/diagnose-007.py
```

The [diagnostic](contracts/workstation.md#short-diagnostic) reuses the
fixed model, jobs and one existing wheel. It copies only the tested
cache and its SQLite sidecars once, in the first of ten blocks. It skips
capture, pressure sweeps, new images and repeated full save copies.
All training inputs are mounted read-only. The output defaults to
`$HOME/oeis-007-focus`. For nonstandard directories use `--screen`,
`--state`, `--catalog` and `--output` with disjoint paths.

Follow the terminal or `tail -f "$HOME/oeis-007-focus/progress.log"`.
Ctrl-C stops after cleanup and rechecking. For a resume keep the same
checkout, inputs and paths. Rerun just `python3 scripts/diagnose-007.py`
with the original options. A clean interrupted block restarts from its
beginning. Earlier completed blocks and observed failures are retained.
Check the local failure and guest logs on an error. A changed source or
damaged completed receipt requires investigation before any fresh run.

**Share only** `$HOME/oeis-007-focus/review.zip`. To inspect it offline
on the collecting revision use

```bash
python3 -IS scripts/diagnose-007.py --review "$HOME/oeis-007-focus/review.zip"
```

The JSON reports observations, matched cost savings, missing data and
failures. `complete` describes collection. `clean` also requires valid
evidence. Adoption is always disabled. This is round three. Consult the
maintainer before any additional workstation round.

### Screen finalists together

This section records the completed round-two procedure. Skip it for the diagnostic.

Use a full Git checkout of `007-optimize-discovery-throughput` including
its ancestors. Keep the source stopped until the command exits. The
controller checks the selected state, catalog, history and caches
before and after the run. Use Python 3.12+, Git, tar, cp and the usual
HIP launcher prerequisites. PyTorch runs in the images. The controller
builds any missing images.

Use an absent output path for a new round. If the initial size estimate
stopped the previous controller with only `{"pending": "screen"}` in
`manifest.json` and no attempts, keep that directory and run the command
below. A directory already sealed by an older controller needs a fresh path.

```bash
git switch 007-optimize-discovery-throughput &&
git pull --ff-only origin 007-optimize-discovery-throughput &&
python3 scripts/validate-007.py screen --output "$HOME/oeis-007-screen-v2"
```

Pull before the first attempt only. Leave the checkout on that exact
commit for any resume. Use just the Python line to continue. The
[build table](results.md#frozen-workstation-screen) lists the unchanged
reference and the four refreshed candidates. The controller checks
the installed code, solver, writer, device and build settings in all
five images before capture.

### Monitoring the screen

The operator decides when to stop. The runner has no wall, copy, panel,
arm or scratch quota. It prints the selected state and extra cache sizes.
Allow space for a private copy, four extra tested caches including side
files, temporary writes, retained results and five Podman images. Reflinks
can reduce copy space. Watch the reported free space, including separate
Podman storage if applicable. Actual I/O errors can still interrupt work.

Follow the terminal or open a second shell on the workstation.

```bash
tail -f "$HOME/oeis-007-screen-v2/progress.log"
```

The local log records transitions and a heartbeat every 30 seconds through
the final source check. Look for the current run number, pair, role, build,
attempt, stage and elapsed times, last completion and free GiB. Capture
reports pages and jobs. The replay reports cache preparation, warm-up,
summary, timing off, handoff and admission tests. Check the printed
`guest.log` path for details if a stage stalls. A heartbeat confirms the
controller is running. Unchanged counters may warrant investigation.
A busy GPU waits for idle readings. Stop with Ctrl-C if the GPU cannot
be made available.

Expect a private reference capture, a pressure panel and 24
paired arms, rising to 36 only if the allocation trigger fires. Every
arm starts a fresh process on a verified private copy. Summary timing,
timing off and detailed diagnostics use independent copies of the opening
tested cache. The mixed replay and the separate admission tests are
component evidence. Look for the frozen tail coverage line after capture.
A rare or missing route can leave individual comparisons undecided. A
completed screen cannot establish sustained discovery throughput or approve
behavior changes. The exact HIP images and hardware trace remain open in
[T136](results.md#cpu-validation-record).

### Stopping and resuming

Use Ctrl-C once and let the final check finish. Read the last valid stage,
local failure log and suggested recovery action. Keep the source stopped
and unchanged for a resume. Keep private cases, programs, models and raw
logs on the workstation.

| Exit | Action |
|---|---|
| 0 | Collection finished. A measured rejection or failed candidate is a valid negative result. Keep the reference. |
| 1 | Check `failure.log`, the attempt's `guest.log` and the receipt. Use the same command for a recoverable external interruption. |
| 2 | Correct a usage, input or archive error. Use a fresh directory for a different manifest. |
| 130 | Collection was interrupted. Reuse only verified pairs. The controller checks for owned copies and guests under the locks. |

On each manual resume, the controller repeats the entire interrupted pair
on fresh copies and reuses complete independent results. There is no
retry quota or automatic retry loop. A regenerated capture or pressure
panel invalidates only measurements that depend on its changed signature.
An interrupted closing check can resume. A confirmed digest mismatch,
missing input or changed controller invalidates the round even if restored.
A lost verdict, ambiguous hard stop or interrupted pair with a measured
failure also requires fresh output.
Retain the old record. Never retry a measured failure to improve a result.
If guest ownership is unresolved, check Podman before retrying. The
command stops only recorded containers with the matching output label.

**Share only** `$HOME/oeis-007-screen-v2/review.zip` when available,
including for a blocked run. No separate profiler run is needed.

To review, use the same controller revision with just the archive and
a fresh output path. This requires only the standard library.

```bash
python3 scripts/validate-007.py review review.zip --output review-007-screen
```

Read `review.md` for paired gains, control spread, actual splits, route
counts, build factors and the guards behind each verdict. Check the
individual pair costs and timing-off sensitivity in `summary.json`. A
writer discrepancy ID points to the private `writer/<id>.json` on the
workstation. Leave those files local.

K, B and KB against R include the prompt-key correction and worker
recovery. Attribute those gains to the measured bundles. The inputs
and allocationKB comparisons use KB as their direct control. A whole
gain relative to R for these two is a derived estimate for screening.
Review matched regions and both routes. A faster fixed kernel
or changed worker mix cannot establish a discovery speedup. Review trade-offs,
remove rejected paths and select the combination before scheduling qualification.

### Qualify the selected combination only when warranted

This future command currently exits with a usage error. A reviewed
screen, selected and cleaned implementation and explicit frozen schedule
are required before full discovery runs. The numerical window and
shadow restart checks can already be exercised on CPU fixtures.

```bash
python3 scripts/validate-007.py qualify --output "$HOME/oeis-007-qualify"
```

Review this round's archive separately using its own pinned controller.

```bash
python3 scripts/validate-007.py review review.zip --output review-007-qualify
```

Require the [full-window evidence](contracts/workstation.md#qualification)
for each arm. Check the raw paired calculations, useful-work guards, routine
save, post-save update, verified exit and new work on the shadow restart.
Report the median gain versus the 25% goal. On rejection or uncertainty
keep the reference for the affected change.
Confirm ordinary operation still uses the documented launcher with no trial
configuration. Do not promote a different behavior without approval.
