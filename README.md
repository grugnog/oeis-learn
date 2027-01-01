# oeis-learn

oeis-learn explores whether a model can learn the *mathematical structure* behind integer sequences from their terms alone. It searches for short programs that generate sequences from the [On-Line Encyclopedia of Integer Sequences (OEIS)](https://oeis.org/). Different programs for the same sequence could suggest new mathematical explanations. We could also uncover unexpected links between sequences by comparing their program structures or the vectors the model uses to represent each sequence.

Learning is fully unsupervised. The model starts from scratch, with no formulas or example WebAssembly programs to imitate. It learns from programs the search discovers and checks against the published terms. The program writer can add, subtract, multiply, compare, branch and loop. It has no built-in instructions for division, modulo or factorial. To compute a factorial, for example, it has to discover how to multiply successive integers in a loop.

[Get started on CPU or HIP](#getting-started) · [Configuration](#configuration) · [Resume the workstation](#workstation-operations) · [Profile a stopped run](#profiling-a-stopped-run)

## What the model learns

Each program takes an index `n` and returns the integer at that position. When the gap between terms is constant, the model might suggest `a * n + b`. It leaves two blanks, `a` and `b`, for a separate solver to fill in.

| First terms, starting at `n = 0` | Constants the solver finds | Program after fitting |
|---|---|---|
| `5, 7, 9, 11, …` | `a = 2`, `b = 5` | `2 * n + 5` |
| `7, 10, 13, 16, …` | `a = 3`, `b = 7` | `3 * n + 7` |

Both examples teach the model the same pattern, `a * n + b`. The archive keeps each runnable program with its own constants.

## How the model works

The default model is a small Transformer built in PyTorch. Its **282,725 trainable parameters** are split between two parts that learn together.

### How the encoder reads a number

The [sequence encoder](src/oeis_learn/encoder.py) (160,832 parameters) reads up to the first 20 terms at their original indices. Consider the `9` in `5, 7, 9, 11, …`. The encoder combines three [views of that term](crates/oeis-core/src/features.rs).

- **Exact integers.** The index is `2`, the value is `9` and the change from the previous value is `+2`. The encoder reads all three integers in chunks of up to eight bytes, keeping their signs and sizes separately. It learns a four-number representation for each possible byte. An attention layer relates the chunks to one another, then the encoder averages their outputs to summarize each integer.
- **Size and growth.** The encoder uses a logarithmic scale to compare values of very different sizes. It also tracks how the gap between terms changes. The steps from `5` to `7` and from `7` to `9` are both `+2`, so the change in the gap is `0`.
- **Divisibility.** For each of 16 small primes, the encoder gets the remainder and a count of repeated factors, capped at 32. For example, `9` contains two factors of `3` and leaves a remainder of `4` when divided by `5`. The encoder places remainders around a circle so that `4` and `0` are neighbors in the cycle for `5`.

The encoder learns how much weight to give the byte-level details and the arithmetic clues. It combines them into a vector of 64 numbers per term. A second attention layer lets each term draw on the other visible terms before the writer sees it.

### How the writer builds a program

The [program writer](src/oeis_learn/writer.py) (121,893 parameters) builds a program one piece, or token, at a time. Its two decoder layers look at both the encoder’s output and the program written so far. The [grammar](crates/oeis-core/src/grammar.rs) limits each choice to tokens that fit at that point. The writer can combine arithmetic, conditions and loops.

## How discoveries become training examples

A new model starts with random weights. Randomly generated programs can supply the first training examples while the writer is still learning. The search also tries small edits to promising programs. The search and the solver see only the terms shown to the encoder. Later terms stay hidden for an independent check.

### How WebAssembly handles large integers

WebAssembly (WASM) has built-in 32-bit and 64-bit integers. To handle larger values, we compile a [small Rust library](crates/oeis-bigint-guest/src/lib.rs) into its own WASM module. It uses `dashu-int` to add, subtract, multiply and compare signed integers with arbitrary precision.

For each index, the module stores the index, constants and intermediate results in a fresh table. The program refers to each integer by its 32-bit row number, called a *handle*. To compute `n + 1`, it passes two handles to `add` and gets back a handle to the exact sum, even [when `n` is 2¹⁰⁰](tests/test_installed_guest.py). The [runtime](crates/oeis-core/src/runtime.rs) limits how much work and memory each evaluation can use.

### Simplifying a fitted program

If the solver sets `b = 0` in `a * n + b`, the [simplifier](crates/oeis-core/src/simplify/mod.rs) can drop the addition. The writer can then learn `a * n`. With `b = 5`, the addition stays.

The learner [simplifies each fitted program](src/oeis_learn/rewrite.py) and independently checks the selected executable against each matching sequence. New programs start with 16 million fuel per input and a 64 MiB memory limit. Replay and pending admissions retain the limits recorded for their executables.

The current discovery path uses `typed-rewrite/v6`. It can remove a redundant assignment after the same calculation succeeded on every path, remove unused control and boolean locals in loops, and omit a round trip through a control value when both bounds are proven. It also skips a redundant literal pass. New runs use universal matching with background review off. Use the [direct migration procedure](#format-boundary) for a stopped older save.

See [Track and replay simplifier failures](#track-and-replay-simplifier-failures) to inspect a comparison.

The [simplifier study](specs/004-harden-discovery/simplifier-exploration.md) drew on
[Binaryen](https://github.com/WebAssembly/binaryen) for ideas about tracking constants
and removing redundant assignments. We tested individual `wasm-opt` passes and consulted
[wasm-opt-rs](https://github.com/brson/wasm-opt-rs) for their interface. We also used
[egg](https://github.com/egraphs-good/egg) to explore equivalent expressions and
find shorter ways to write them. The learner applies its own rules and runs without
these tools. The [third-party notices](THIRD_PARTY_NOTICES.md) identify the algorithms
and include the upstream MIT and Apache 2.0 licenses.
The [experiment records](specs/004-harden-discovery/experiments/simplifier/) include the revision used for the CPU probes.

### Checking against the catalog

Two versions can agree and still be wrong. An independent checker runs the selected program as WebAssembly against a fixed version of the OEIS catalog. To qualify for training, the program must match every term through the verified end of the authenticated b-file. It needs at least 20 exact matches in total, including at least one term held back from the search.

The [learner](src/oeis_learn/learning.py) updates the encoder and writer together during the run, giving more weight to examples that match more held-back terms. The updated model can suggest programs on the next pass through the catalog.

The archive records how many terms matched and why the check stopped. Two programs can agree on every published term and still predict different values for the next one.

## Licenses

| Material | License |
|---|---|
| Original oeis-learn source code | [GNU General Public License, version 3 or later](LICENSE) (`GPL-3.0-or-later`) |
| Model weights released by this project | [Creative Commons Attribution-ShareAlike 4.0](licenses/CC-BY-SA-4.0.txt) (CC BY-SA 4.0) |
| The project's original research papers and reports | [Creative Commons Attribution 4.0](licenses/CC-BY-4.0.txt) (CC BY 4.0) |
| Sequence data from [The On-Line Encyclopedia of Integer Sequences](https://oeis.org/) | [CC BY-SA 4.0](licenses/CC-BY-SA-4.0.txt) under the [OEIS terms](https://oeis.org/wiki/The_OEIS_End-User_License_Agreement) |

When sharing OEIS data, credit The On-Line Encyclopedia of Integer Sequences, link to [oeis.org](https://oeis.org/) or the relevant sequence, link to [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and identify any changes. These terms also apply to OEIS data reproduced in research reports.

[Python dependencies](pyproject.toml), [Rust dependencies](Cargo.lock) and other third-party materials retain their own licenses and notices.

## Getting started

CPU and HIP share one training path. Rust owns the live work database,
schedules isolated workers and checks their replies in order. Python
drives search, PyTorch training and operator commands. The learner
checks its examples against current evidence before each update and
records the examples used with the resulting model version. Older saves
keep their aggregate counts. On resume, the coordinator verifies the saved
generation before upgrading a private copy. Pending results from earlier
queues stay ahead of newer work. Keep the original save for rollback.

Use Linux with `/proc`, `pidfd_open` and `memfd_create`. Source builds
also need the zlib development files (`zlib1g-dev` on Debian and Ubuntu).
On HIP, the GPU handles the model and CPU workers fit and check programs.
A new run needs a pinned [catalog](#building-a-catalog) and a writable state directory.
Use a separate state directory for each independent run. The examples below
use `~/oeis-smoke` so they leave the selected workstation installation alone.
For development, see [running the test suites](tests/README.md).

**CPU.** Follow the [installation steps](specs/004-harden-discovery/quickstart.md#install-on-cpu).
From the repository root, start a one-minute run.

```bash
export OEIS_CATALOG="$HOME/data/oeis-corpus-001"
export OEIS_RUN="$HOME/oeis-smoke"
oeis-learn run --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --device cpu \
  --archive-transfer --log-progress --run-seconds 60
```

Omit `--run-seconds 60` for continuous training. Pipe the JSON lines into
`python3 scripts/monitor-progress.py` for a terminal view.

**HIP.** On Linux with an AMD driver, access to `/dev/kfd` and a render node,
Podman and crun, use the [launcher](scripts/run-hip.sh). For a new run it builds
the [workstation image](Dockerfile) from this checkout and verifies its revision.

```bash
export OEIS_CATALOG="$HOME/data/oeis-corpus-001"
export OEIS_RUN="$HOME/oeis-smoke"
scripts/run-hip.sh --detach
scripts/run-hip.sh --monitor
```

Exit the attached monitor with Ctrl+C. To stop a detached run, use
`podman stop --time -1 "${OEIS_CONTAINER:-oeis-discovery}"` and allow the final save to complete.
For foreground training run `scripts/run-hip.sh` and press Ctrl+C once to stop.
Training saves roughly hourly. After the first save, training can continue
while one periodic checkpoint is verified. During that interval
`pending_generation` identifies the capture and `save_generation` stays at
the last verified save. A clean stop waits for verification and saves any
later work. A verification error stops training. Check the reported error
before restarting with the same command. Recovery uses a verified save,
so work since that save, including training during verification, can be lost.

### Configuration

These defaults apply to this checkout. Pass flags to `oeis-learn run`
on either CPU or HIP. Set environment variables in the shell that starts
`scripts/run-hip.sh`. The [profiler](#profiling-a-stopped-run) shares
the launcher's training settings. A [managed installation](#workstation-operations)
can pin an older image with different defaults.

| Setting | Direct CLI and default | HIP launcher and default |
|---|---|---|
| Writable state | `--state PATH` required | `OEIS_RUN=$HOME/oeis-state` |
| Read-only catalog | `--catalog PATH` required | `OEIS_CATALOG=$HOME/oeis-corpus-001` unless selected by `launch.json` |
| Device | `--device cpu` or `--device hip` required | HIP with `/dev/kfd` and `OEIS_RENDER_NODE=/dev/dri/renderD128` |
| Worker sizing | `--auto-workers` by default, `--no-auto-workers` for fixed counts | `OEIS_AUTO_WORKERS=1` by default, `0` for fixed counts |
| Fast fitters, fixed | `--fast-workers 1` | `OEIS_FAST_WORKERS=2` |
| Solver processes, fixed | `--solver-workers 2` | `OEIS_SOLVER_WORKERS=16` |
| Check workers, fixed | `--check-workers 2` | `OEIS_CHECK_WORKERS=12` |
| Seconds per started solver fit | `--solver-fit-seconds 5` | `OEIS_SOLVER_FIT_SECONDS=5` |
| Keep examples of fits with no assignment | `--attempt-sample-hours 24`, set to `0` to disable collection | `OEIS_ATTEMPT_SAMPLE_HOURS=24` or pass `--attempt-sample-hours H` |
| Maximum programs sampled together | `--proposal-batch-size 64` | `OEIS_PROPOSAL_BATCH_SIZE=64` |
| Maximum examples per update (8, 16 or 32) | `--training-batch-size 8` | `OEIS_TRAINING_BATCH_SIZE=32` |
| [Matching other sequences](#matching-other-sequences) | Every fit against all visible prompts | Same |
| Background review | `--maintenance off` for new runs, `follow` to opt in | `OEIS_MAINTENANCE`, saved choice on resume |
| Review limits | `--review-workers 1`, `--review-bytes 67108864` on a new save | `OEIS_REVIEW_WORKERS`, `OEIS_REVIEW_BYTES` |
| Finish queued work without new pages | `--drain` | `--drain` |
| Retry suspended checks | `--retry-verification` or `--extra-fuel-tiers N` (1 to 3) | Same flags, per invocation |
| Use verified donors for edits | `--archive-transfer` off by default | On for new runs. Both interfaces keep the saved choice on resume. |
| [Compare original and simplified programs](#track-and-replay-simplifier-failures) | Current runs check rewritten matches and re-simplifications automatically. `--compare-rewrites` extends full checks to misses. | `OEIS_COMPARE_REWRITES=0`, set to `1` for testing |
| [Program writer](specs/005-device-resident-grammar/quickstart.md#select-a-writer) | `--writer-backend reference` | Rust reference |
| Save JSONL reports in `STATE/progress/` | `--log-progress` off by default | On |
| Training duration | Continuous unless given `--run-seconds N` | Continuous until stopped |
| Podman container name | — | `OEIS_CONTAINER=oeis-discovery` |
| Podman image | — | Use the managed pin if present. Otherwise build the checkout or set `OEIS_HIP_IMAGE` to a matching image. |

[Automatic sizing](specs/004-harden-discovery/quickstart.md#automatic-worker-counts)
keeps two fast fitters, adds solvers and checkers under pressure during
startup, then holds the split until restart. **Any explicit worker count
fixes all three pools.** Unspecified counts take the fixed defaults above.
For example, `OEIS_CHECK_WORKERS=14 scripts/run-hip.sh` starts 2 fast
fitters, 16 solvers and 14 checkers. Explicitly requesting automatic
sizing together with a count is an error.

The solver deadline accepts positive, finite seconds. Queue time,
transport timeouts and Z3's internal work limit are separate. Changing
the deadline on resume starts a new settings period and can change
future fits and retries. Existing solutions stay in the archive.

To select a HIP decoder directly, use `--writer-backend device` with
`--writer-variant compiled` (the device default), `rust-expanded-graph`
or `triton-fused-graph`. CPU runs use the Rust reference.

### Matching other sequences

Each fitted program is screened against every visible sequence, even if it
misses the original prompt. The checker shares calculations across matching
sequences. Each recipient needs its own authenticated check before it can
earn training credit. This includes matches outside the original prompt.
With `h` verified held-out terms, an eligible program receives a factor
of `h / (h + 80)`. An unverified gap earns no credit.

When a check runs out of fuel or needs a repaired input, the learner
saves its exact position and releases the active slot. New programs can
proceed. Suspended work still costs disk space. In the monitor compare
**admitted** and **retired** work with completed programs, runnable
work and parking. A retirement can hand off a continuation. Growth in
parked checks alone does not indicate a stopped worker pool.

The monitor shows coordinator activity and fits waiting for admission.
During a drain, check that outstanding work and undelivered results reach
zero. If work is suspended, read its reason in `oeis-learn status`, restore
missing sources or free space, then repeat the run with
`--drain --retry-verification`. A retry covers the jobs suspended when
the pass began. Further suspensions remain visible for the next decision.

Use the producing revision to finish outstanding checks before
[migration](#format-boundary). Recheck the publication and take a fresh
backup after any drain that saves new work.

### Profiling a stopped run

Stop the learner and wait for a complete current save. Use the same
environment and catalog as the launcher. On the HIP host, use a clean
checkout with Podman, crun, access to KFD and the selected render node,
and room for a private state copy, new saves, WAL growth and raw traces.
Choose a stable output directory outside the state and catalog trees.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-profile"
```

The profiler uses the [launcher settings](#configuration) for workers,
batches, rewrite comparisons and solver deadlines. It repeats the
settled worker counts in the trace passes. On HIP it checks the image
against the checkout revision even when the state has a pinned image.
Use `--state`, `--catalog` and `--render-node` to supply paths directly.
A managed catalog must match `launch.json`.

The solver tables in `review.md` show how much worker time fell above
each shorter deadline and which replies produced fits, full visible
matches, eligible programs and first solutions. The last two counts
separate direct and cross-target checks. `summary.json` includes the
duration buckets and outcomes.

For current verification, `offers_first_used` counts distinct proofs on
their first successful optimizer step during the measured interval. This
includes older offers. `new_offers_used` counts only proofs both offered
and first used in the interval. `new_alternatives_offered` and
`new_alternatives_used` show the same breakdown for alternatives to known
solutions. A proof offered near the end has little time to be sampled.
These measures describe training use. Check learning quality separately
on held-back work.

For a **short solver profile**, run just the system pass with two minutes
of warm-up and ten minutes of measurement. The 30-second override lets
you observe fits beyond the normal five-second deadline. Omit the override
to measure the current default.

```bash
OEIS_SOLVER_FIT_SECONDS=30 python3 scripts/profile-hip.py \
  --mode system --warmup-seconds 120 --system-seconds 600 \
  --output "$HOME/oeis-profile-solver-short"
```

Allow extra time for setup, recovery and saving. Expect `limited` for
this short interval. It skips the stack and device traces and may miss
periodic saves. Keep the default `--ordinary-timing summary` for solver
data. The deadline estimates hold requests fixed and count checks published
by the end of the window. They cannot predict changes in retries or
scheduling, or what would have happened after a timeout.

Read the ordinary pass for sustained throughput, qualification rates per
second and per page, and checkpoint costs. Later training draws count
only rows installed during the measured window. Detailed worker latency
and Wasmtime timings come from the separate Python pass. Worker service
times overlap. Shared cache transfers are logical bytes, and SQLite
off-CPU time can include scheduling and storage waits. The normal
launcher leaves the extra collectors off.

On HIP, the learner waits for the current PyTorch stream to finish each
optimizer step before recording a successful model update. The
`optimizer_completion` span measures that wait when timing is enabled.
It can include earlier work on the same stream.

The profile records the selected save and, when available, why newer
generations were skipped. Process CPU already includes coordinator helper
threads. Combine it with separately attributed worker effort only when
both are present. Missing timing or incomplete coverage leaves a gap in
the report. Keep the stopped source and local capture for recovery.

The work timeline pairs verification queue depths and checkpoint activity
with interval counts of positions, guest calls, fuel, verdicts and SQL
work. When a save settles during shutdown the timeline includes its final
outcome. Detailed pass reports distinguish capture, concurrent verification
and settlement. Live samples include the current database and WAL.
Complete inventories of the recovery tree run on stage changes and about
once per minute. An absent inventory means no measurement at that tick.

The Python pass alone writes a private `python/evaluation.csv.gz` under
its numbered attempt. The rows give dispatch time, queue delay, worker
service and commit time in monotonic nanoseconds. Within this file an
anonymous ID links successive slices of the same work. A slice can serve
several recipients and a qualification can require many slices. The
portable review includes queue totals and maxima without identifiers.
Normal training collects no such trace.

The **full profile** measures at least 65 active minutes in the ordinary
pass. Separate copies collect idle-inclusive Python stacks, native user
CPU samples, ROCm activity and a PyTorch training trace. Each learner
warms up for five minutes after recovery. Allow about 98 minutes of scheduled intervals and
default calibration, plus image preparation, copying, recovery, settling,
saves and analysis. Host `perf` and `py-spy` are optional. Missing tools
or permissions limit attribution. No extra host privileges are required.

Repeat the same command to resume interrupted work or regenerate the
report from verified attempts. Use a fresh directory when inputs or
settings change. Read `review.md` and the pass statuses before sharing
only `review.zip`. The archive retains workload and machine fingerprints.
Keep the raw attempt directories private. Rebuild offline with Python's
standard library in a checkout, using a new destination.

```bash
python3 scripts/profile-hip.py --review "$HOME/oeis-profile/review.zip" --output review-local
```

To reanalyze a completed profile with the improved device attribution, use
the original directory containing both the raw traces and the review ZIP.
This verifies the trace inputs and writes a separate review without
starting training or requiring GPU access.

```bash
python3 scripts/profile-hip.py --regroup "$HOME/oeis-profile" --output "$HOME/oeis-regrouped"
```

If the system pass failed after measurement began, keep the profile
directory. Recover the observed interval offline into a fresh directory.
This leaves the failed attempt and its resume state intact.

```bash
python3 scripts/profile-hip.py --recover "$HOME/oeis-profile" --output "$HOME/oeis-recovered"
```

See the [whole-system profiling guide](specs/006-profile-whole-system/quickstart.md)
for CPU checks, controls, failure recovery and interpretation. See the
[earlier three-pass guide](specs/004-harden-discovery/profiling.md) for historical captures.

### Building a catalog

Skip this step if you have a verified catalog containing `snapshot.json` and
`inventory.sqlite`. The [default configuration](configs/catalog.json) pins
the OEIS revision on the first download. It reserves 16 GiB for processing
and leaves 32 GiB free, in addition to the download. From a CPU installation
with Git and Git LFS, run the following from the repository root.

```bash
config="$PWD/configs/catalog.json"
(cd "$HOME" && oeis-learn build-catalog --config "$config")
```

The default `cache` is `data/oeis-corpus-001` relative to the working
directory. This command builds `$HOME/data/oeis-corpus-001`, the path
exported in the [getting started examples](#getting-started).
Wait for `COMPLETE`. Rerun the same command after an interruption. To pin a
specific OEIS commit, set `revision` before building into a fresh directory.

### List solved sequences and programs

After the first save, open a second terminal while training continues. These
examples use the running Podman container. For a local CPU installation omit
`podman exec oeis-discovery` and replace `/state` and `/catalog` with the host paths.
`oeis-learn list sequences` returns one row per OEIS ID. `oeis-learn list programs` returns one row per distinct saved program for each ID, with its fitted constants substituted into the code. Both read the latest completed save. Add `--generation N` to query the same save across commands.

Show the first ten solved sequences.

```bash
podman exec oeis-discovery oeis-learn list sequences --state /state --limit 10
```

List the IDs in the highest qualification tier.

```bash
podman exec oeis-discovery oeis-learn list sequences --state /state \
  --tier 100000+ --format ids
```

Show up to 25 programs that generated a term beyond the published listing, together with each recorded index, predicted value and audit ID.

```bash
podman exec oeis-discovery oeis-learn list programs --state /state \
  --category possible-extension --limit 25
```

Export full-match programs for two specific sequences as JSON Lines.

```bash
podman exec oeis-discovery oeis-learn list programs --state /state \
  --entry A055642 --entry A004925 --category full-match --format jsonl
```

To read a host file containing one OEIS ID per line, pass it through standard input. This works with a running container and keeps the output on the host.

```bash
podman exec -i oeis-discovery oeis-learn list programs --state /state \
  --category full-match --ids-file - --format jsonl < oeis-ids.txt > programs.jsonl
```

| Category | Which saved programs appear |
|---|---|
| `qualified` (default) | Programs that passed qualification against an authenticated source, with at least 20 published matches and held-out evidence. The sequence count corresponds to **Sequences solved**. |
| `full-match` | Includes verified ends, short ends and main-only listings. Main-only rows carry `source_limited` and `full_match=false`. |
| `possible-extension` | Programs with a verified end and a saved integer prediction at the next unpublished index. |

For example, a program matching all 234 published terms earns a full match. If those indices are 1 through 234 and the program also produced a saved prediction at 235, it earns a possible extension. A match through a short b-file can still lack sufficient held-out evidence for training.

| Filter or output | Behavior |
|---|---|
| `--tier 20-99`, `100-999`, `1000-9999`, `10000-99999`, `100000+` | Include qualified programs in any requested tier. Repeat the flag for multiple tiers. Combining it with a category requires the same audit to satisfy both. |
| `--entry A000045`, `--ids-file FILE` | Search the union of repeated IDs and file entries. Use uppercase A and six digits, one ID per file line. Blank lines and duplicates are ignored. An empty file alone selects zero entries. |
| `--limit N` | Return at most N complete output rows after filtering and deduplication. By default rows are ordered by OEIS ID, then by the archive’s bound-program ID. |
| `--format table\|jsonl\|ids` | The default is a table. JSONL emits one object per row. Sequence listings also accept `ids`, one bare OEIS ID per line. |

Sequence rows report the strongest qualifying tier, the maximum number of published terms matched, the count of distinct matching programs, and whether any matching receipt earned each coverage flag. An entry that qualifies only for full coverage or a prediction can have a null tier. To compare counts with the monitor, count sequence IDs at the same save. Live training can move ahead of that save.

Program JSONL includes the selected ground code in `program`, the ordered fitted constants in `assignment`, the execution rule, the matched count, tier and stop reason, plus the supporting `audit_id` and `source_id`. `generation` identifies the save you queried. `possible_extension` is either null or an object containing `index` and `value` as exact decimal strings. Different bindings and their predictions remain visible. Repeated audits of one bound program yield a single row. Listings use the recorded evidence and run no new probes.

Use `score-model --state PATH --generation N` to check the saved weights.
Keyword filters require the matching catalog. Both listings accept repeated
`--include-keyword` and `--exclude-keyword`. An entry must contain every
included keyword and none of the excluded ones.

Use [related](specs/008-expand-program-discovery/quickstart.md#4-inspect-relatives-and-test-transfer)
to find related entries or programs using structure, encoder and writer
signals. The command ranks the eligible donors in a saved generation.
During training, archive transfer selects a live donor and refits its
constants for the new prompt. Every fitted child goes through the ordinary
independent checks.

## Track and replay simplifier failures

Current CPU and HIP runs compare changed bindings with their originals
under equal limits. A visible match triggers checks at every published
position for the origin and matching sequences. A replacement needs a
complete successful comparison before independent qualification. Once a
comparison rules it out, training immediately queues the original for
catalog-wide evaluation. The remaining checks continue in the background
even with maintenance off. Saves preserve unfinished audits. The monitor
shows their count separately from pending recipient checks.

Both kinds of re-simplification wait for the comparisons to finish. A
simplify-only job stages its choice without granting credit. A training miss normally compares only
the visible inputs used in matching. Pass `--compare-rewrites` or set
`OEIS_COMPARE_REWRITES=1` to check the full origin file even on a miss.
This can add considerable work on long files.

A different integer or a change between an integer and an invalid operation
raises an alert. The publisher reproduces the error, disables the rules in
the suspect trace and withdraws dependent evidence. If a replacement runs
out of fuel where the original returned, the original is retained for that
case. Other uses of the rule stay enabled. An unresolved comparison also
keeps its original. Recovering a value still requires independent qualification.

Use `scripts/run-hip.sh --monitor` or pipe CPU progress to
`scripts/monitor-progress.py`. Live JSON and `oeis-learn status --state STATE`
include cumulative `rewrite_checks.training` and `rewrite_checks.maintenance`.

* `comparisons` counts completed proposal and recipient windows. `fresh`,
  `reused` and `unavailable` distinguish new checks, exact reuse and missing
  evidence. `visible_events` counts additional visible comparisons with an effect.
* `effects` counts affected positions and `windows` counts comparisons showing
  each effect. `reused_effects` identifies the cached subset. See
  `numeric_disagreement`, `invalid_change`, `fuel_triggered`, `fuel_resolved`
  and `dual_fuel`. Memory limits and transitions involving invalid operations
  are separate. These counts include outcomes in later rejected windows.
* `by_rule` counts each rule once per trace. Several rules can participate in
  one change. Inspect the reproducer before attributing the cause to a rule.

Format-6 runs keep the previous opt-in comparison policy. They report
`rewrite_metrics` for the latest save and `pending_rewrite_metrics` during
training. A changed pair without a comparison is marked `unchecked`.

To capture recorded failures and current-run recoveries, choose a fresh
output filename and run the following while the container is running.

```bash
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn export-rewrite-failures \
  --state /state --since-generation 0 --output - > rewrite-failures.zip
```

Training can continue. The command pins the latest completed save and reports
`through_generation` on stderr. Use that number as the next cutoff, or use
`--since-generation 0` for all saves in this state. A local installation also accepts
`--output PATH` for a new ZIP file. Missing history or a damaged record fails the
export. Keep `history/lineage.sqlite` together with the archive.
Only transfer the ZIP after the command succeeds.

On a CPU machine with OEIS Learn installed, replay a trusted export without
the training state, model, catalog or GPU.

```bash
oeis-learn replay-rewrite-failures --input rewrite-failures.zip
```

Replay rebuilds both programs with the saved bindings, checks their bytes,
and runs them at the first recorded index for each effect with the archived guest and limits.
It compares both exact outcomes, including error kinds. A mismatch returns
a nonzero exit code. Interruptions without a deterministic result are counted
as `diagnostic_only` and excluded from `reproduced`. Replay checks the recorded
difference. Full qualification still requires the pinned catalog.

The ZIP contains a manifest, guest binaries and three JSONL files.

| File | Contents |
|---|---|
| `cases.jsonl` | One reproducer per distinct bound pair, runtime, policy and first difference in the requested window. Stable case IDs link recurrences across exports. |
| `occurrences.jsonl` | Every matching audit and trace, linked by case ID. Current records include the channel, job, scope, effect and number of affected positions. |
| `generations.jsonl` | Saved generation and publication identity. Format-6 records also include failure totals and any saved comparison metrics. |

## Workstation operations

For a new run or a migrated save, point `OEIS_RUN` at the destination and
`OEIS_CATALOG` at its authenticated catalog. Run `scripts/run-hip.sh --detach`
and follow it with `scripts/run-hip.sh --monitor`. A managed installation
uses the image and paths in `launch.json`. Use `--rebuild` to build the
checkout for one invocation. The launcher checks the image revision and
leaves the pinned selection intact.

The monitor needs no diagnostic flags. **Slots** shows workers with assigned
work at the latest report. **Queued** jobs await dispatch. **In batch** includes
assigned jobs and replies awaiting collection. **Total** counts both. **Peak
queued** is the highest sampled queue length. **Proposal waits** counts backlog
deferrals and their share of elapsed time.

**Assigned** and **Service** show shares of available worker time over the
window, accounting for pool growth and worker replacements. Assignment lasts
from dispatch to collection. Service covers time inside individual jobs,
including waits and interrupted work. A large gap can reflect transport,
batch preparation or delays collecting replies. A worker can finish between
reports and show zero current assignments despite substantial service. Use
the system profile for CPU utilization. Older logs show **Sampled** assignment
instead. A dash indicates unavailable data or a missing baseline.

**Worker failures to date** includes earlier generations. The lines below
show cumulative counts by cause, new occurrences in this window and their
hourly rate. **Deadline** means a job hit a wall-clock limit, such as a solver
fit reaching its default of 5 seconds. **Error** covers handler exceptions, worker loss
and transport timeouts. Rewrite fuel alerts have separate counters.

For throughput use `oeis-learn benchmark --state "$OEIS_RUN" --start 1 --end 2`
with two completed saves from one settings period. It reports proposal, token
and optimizer step rates over active time. [Performance checks](specs/004-harden-discovery/quickstart.md#performance-checks)
cover worker handoffs, phase timing and bounded ROCm traces.

Startup validates the paired work and learner images, active membership
and saved policy. A damaged latest
checkpoint can fall back to the complete predecessor. Keep the entire state
directory and its matching catalog for recovery. The current format keeps
the latest two usable training checkpoints. Older generations can share
compressed database ranges and compact scoring weights. They support
historical inspection, replay and scoring. Training restart requires one
of the two recent complete pairs. When offline reviews keep the learner
unchanged, consecutive saves alternate two independent files with the same
verified digest. The first repeat copies the learner once. Keep both files,
including any `.replica` file, when moving the archive.

Before upgrading, stop training and copy the complete state and matching
catalog. For rollback use the previous wheel or image with that untouched
copy. Keep any later training in a separate directory. A suspended drain
saves completed fits that could not enter the queue. The counts for active qualified
entries include retained proofs. The rate of new full solves counts fresh
discoveries in the current epoch, excluding migration and review catch-up.

### Workstation state layout

The selected workstation uses `~/oeis-state/` as its backup root. Stop training
cleanly before copying it. Current runs store the working database in
`current.sqlite`, paired saves and indexed historical packs in `recovery/`,
index inputs in `prompts/` and review controls in `requests.sqlite`.
Preserve the whole stopped directory, including `recovery/pages/`.
`cache.sqlite` and `executions.sqlite` are disposable. Progress logs go in
`progress/` when enabled.

The optional `attempt-samples/` directory contains private diagnostic
examples. Only visible inputs are sampled, at most once per solver and
failure reason per UTC minute, including restarts on the same state.
All lifetimes share a 1 MiB budget per UTC hour. Each sweep checks the
current hour and up to eight due buckets. A changed file, an uncertain
clock or an oversized directory can defer cleanup. The writer reports
the backlog and training can continue.
Each example keeps its original expiry when you change the setting.
Cleanup runs while the writer is active. Disabling collection leaves
durable counts, replay and checkpoints intact. You can omit this
directory when copying a stopped run.

### Format boundary

For the stopped format-6 workstation save, use the
[read-only preflight](specs/010-reduce-discovery-storage/quickstart.md#read-only-format-6-preflight)
with `./scripts/migrate-storage.sh --preflight`. It checks the source,
catalog and capacity for SQLite working state with sharded Parquet
history. Keep the original, producer and independent backup intact.
For a reviewed rehearsal, [guarded preparation](specs/010-reduce-discovery-storage/quickstart.md#guarded-preparation)
runs the preflight and starts a private build if the checks pass.
`OEIS_CHECKERS` sets the number of verification workers on a fresh
scan or guarded start. The default is one. The workspace records the
count for retries. Installation requires a separate decision.
Do not chain conversions through an intermediate archive.

The [completed checker study](specs/010-reduce-discovery-storage/quickstart.md#workstation-checker-study)
selected four workers for the original workstation. Keep the pinned
checkout and installation for that run. The private restart trial uses a
separate copy and does not require another conversion. The
[stopped directory exchange](specs/010-reduce-discovery-storage/quickstart.md#use-the-default-state-directory)
puts the approved run at `~/oeis-state` and preserves the entire original
at the former installation path. Keep both directories.

A blocked scan may list optional legacy loop probes. Inspect the waiting
and dispatched counts. If you choose to retire **only** the authenticated
sampling work, add `--retire-loop-probes` to `--preflight` or
`--prepare-if-ready` in either order. The wrapper pins the choice.
A sampler can wait indefinitely. Pending comparisons, genuine checks and malformed
records still require attention. Changing this decision requires a new
preflight. Keep the original, all checkpoints, history, catalogs, matching
reader and independent backup until a separate cutover decision.

For local operation, use the same staged workflow for a fresh current
run or a later catalog activation. Choose the paths once. `--stage` must be a private
sibling on the destination filesystem. Use the installed `storage` extra
for Parquet. The workstation image includes it. Select `--layout parquet`
explicitly while the SQLite-only comparison is still available.

```bash
args=(--state "$OLD" --catalog "$CATALOG" --destination "$NEW" --stage "$STAGE" --layout parquet --workers 1)
oeis-learn migrate "${args[@]}" --estimate
oeis-learn migrate "${args[@]}" --preview
```

For the direct CLI, include any `--retire-loop-probes` choice and
`--previous-catalog "$PREVIOUS"` in `args` from the beginning. Repeat
the same arguments on resume and apply. A matching catalog revision
authenticates the previous prompts directly. Supply the prior catalog
when changing revisions to check which visible search state survives.

Inspect the estimates, the preview digest, the membership changes and any
blockers. Resume an interrupted private preview with the same options and
`--preview --resume`. After a separate decision, `--apply "$REVIEWED_DIGEST"`
uses the sealed stage. Keep both on the same build. Progress goes to stderr.
Review [storage estimates and uncertainty](specs/010-reduce-discovery-storage/capacity.md)
and the [complete restart procedure](specs/010-reduce-discovery-storage/quickstart.md#later-operator-decisions).

Use `oeis-learn history --state "$NEW"` to authenticate the original
epochs and locate the producing readers. Preserve the matching external
catalog separately. For a stopped save, `oeis-learn cleanup --state "$NEW"`
inspects reclaimable recovery files. Add `--apply` to remove only verified,
unreferenced files. Use `oeis-learn repack --state "$NEW" --destination "$COPY"`
to build an independent copy. Check its page sizes, skipped images and
required catalog before use.
