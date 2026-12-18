# oeis-learn

oeis-learn explores whether a model can learn the *mathematical structure* behind integer sequences from their terms alone. It searches for short programs that generate sequences from the [On-Line Encyclopedia of Integer Sequences (OEIS)](https://oeis.org/). Different programs for the same sequence could suggest new mathematical explanations. We could also uncover unexpected links between sequences by comparing their program structures or the vectors the model uses to represent each sequence.

Learning is fully unsupervised. The model starts from scratch, with no formulas or example WebAssembly programs to imitate. It learns from programs the search discovers and checks against the published terms. The program writer can add, subtract, multiply, compare, branch and loop. It has no built-in instructions for division, modulo or factorial. To compute a factorial, for example, it has to discover how to multiply successive integers in a loop.

To run a search on an AMD GPU, see [Getting started](#getting-started). For CPU installation, offline studies and checkpoint recovery, see the [Spec 004 quickstart](specs/004-harden-discovery/quickstart.md).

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

The system [compares both versions](src/oeis_learn/rewrite.py) on the same inputs under the same limits. A rewrite must preserve every answer and agree on invalid operations. It can also recover an answer where the original ran out of resources. If the comparison fails or is inconclusive, the system keeps the original.

On the 004 branch, new programs use 16 million fuel per input and a 64 MiB memory limit. The default policy enables all 27 simplification rules and compares every changed proposal. Replay and pending admissions retain the limits recorded for their executables.

See [Track and replay simplifier failures](#track-and-replay-simplifier-failures) to inspect a comparison.

The [simplifier study](specs/004-harden-discovery/simplifier-exploration.md)
credits each upstream algorithm in [Third-party notices](THIRD_PARTY_NOTICES.md).
The notices link to the source of each Binaryen pass and egg algorithm and
include the corresponding licenses. The CPU experiments are separate from the learner.

### Checking against the catalog

Two versions can agree and still be wrong. An independent checker runs the selected program as WebAssembly against a fixed version of the OEIS catalog. To qualify for training, the program must match every term through the verified end of the published list or the 10,001-term limit. It needs at least 20 exact matches in total, including at least one term held back from the search.

The [learner](src/oeis_learn/learning.py) updates the encoder and writer together during the run, giving more weight to examples that match more held-back terms. The updated model can suggest programs on the next pass through the catalog.

The archive records how many terms matched and why the check stopped. Two programs can agree on every published term and still predict different values for the next one.

## Getting started

These commands assume Linux, Docker Engine and a HIP-compatible AMD GPU with the AMD driver installed. From the repository root, build the image.

```bash
docker build --build-arg OEIS_CODE_REVISION="$(git rev-parse HEAD)" -t oeis-learn:hip .
```

For a first run, [build a catalog](#building-a-catalog) below, then return here. If you already have one, set `OEIS_CATALOG` to the directory containing `snapshot.json` and `inventory.sqlite`. Set `OEIS_RENDER_NODE` if your GPU uses a different device from `/dev/dri/renderD128`.

Start training in the foreground.

```bash
catalog="${OEIS_CATALOG:-$HOME/oeis-data/oeis-corpus-001}"
render_node="${OEIS_RENDER_NODE:-/dev/dri/renderD128}"
mkdir -p "$HOME/oeis-state" "$HOME/oeis-state.history"
docker run --rm --init --name oeis-discovery \
  --user "$(id -u):$(id -g)" \
  --device /dev/kfd --device "$render_node" \
  --group-add "$(stat -c %g /dev/kfd)" --group-add "$(stat -c %g "$render_node")" \
  --mount "type=bind,src=$(realpath "$catalog"),dst=/catalog,readonly" \
  --mount "type=bind,src=$HOME/oeis-state,dst=/state" \
  --mount "type=bind,src=$HOME/oeis-state.history,dst=/history" \
  -e OEIS_HISTORY_DIR=/history \
  oeis-learn:hip run --device hip --catalog /catalog --state /state \
  --archive-transfer --cross-target-matching --log-progress
```

The trainer prints progress and saves roughly once an hour. Press Ctrl+C once and wait for the final save to finish. Run the same block again to resume. Keep both `~/oeis-state` and `~/oeis-state.history` on the host.

[Automatic startup sizing](specs/004-harden-discovery/quickstart.md#automatic-worker-counts)
is the default. The trainer keeps two fast workers, can add solvers and checkers
during startup, then holds the split until restart. For fixed counts use
`OEIS_AUTO_WORKERS=0 scripts/run-hip.sh --detach` (2 fast, 16 solver, 12 check)
or `oeis-learn run --no-auto-workers` with the usual arguments. Specifying any
worker count also selects fixed sizing.

### Building a catalog

The image includes Git and Git LFS. Run this from the repository root to download and verify the OEIS data. In addition to the files to download, the default configuration reserves 16 GiB for processing and leaves 32 GiB free.

```bash
mkdir -p "$HOME/oeis-data"
docker run --rm --init --user "$(id -u):$(id -g)" --workdir /work \
  --mount "type=bind,src=$HOME/oeis-data,dst=/work/data" \
  --mount "type=bind,src=$PWD/configs/catalog.json,dst=/catalog.json,readonly" \
  oeis-learn:hip build-catalog --config /catalog.json
```

The default [catalog configuration](configs/catalog.json) pins the current OEIS revision on the first download. To reproduce a particular snapshot, set `revision` to its OEIS commit hash before building in a fresh directory. If the transfer stops, rerun the command to resume. When the report says `COMPLETE`, the catalog is ready at `~/oeis-data/oeis-corpus-001`.

### List solved sequences and programs

After the first save, open a second terminal while training continues. `oeis-learn list sequences` returns one row per OEIS ID. `oeis-learn list programs` returns one row per distinct saved program for each ID, with its fitted constants substituted into the code. Both read the latest completed save (archive format 6). Add `--generation N` to query the same save across commands.

Show the first ten solved sequences.

```bash
docker exec oeis-discovery oeis-learn list sequences --state /state --limit 10
```

List the IDs in the highest qualification tier.

```bash
docker exec oeis-discovery oeis-learn list sequences --state /state \
  --tier 1000-10001 --format ids
```

Show up to 25 programs that generated a term beyond the published listing, together with each recorded index, predicted value and audit ID.

```bash
docker exec oeis-discovery oeis-learn list programs --state /state \
  --category possible-extension --limit 25
```

Export full-match programs for two specific sequences as JSON Lines.

```bash
docker exec oeis-discovery oeis-learn list programs --state /state \
  --entry A055642 --entry A004925 --category full-match --format jsonl
```

To read a host file containing one OEIS ID per line, pass it through standard input. This works with a running container and keeps the output on the host.

```bash
docker exec -i oeis-discovery oeis-learn list programs --state /state \
  --category full-match --ids-file - --format jsonl < oeis-ids.txt > programs.jsonl
```

| Category | Which saved programs appear |
|---|---|
| `qualified` (default) | Programs that passed qualification against an authenticated source, with at least 20 published matches and held-out evidence. The sequence count corresponds to **Sequences solved**. |
| `full-match` | Programs that matched every available published term up to 10,001. This includes short and main-listing-only sequences. |
| `possible-extension` | Programs with a full match on fewer than 10,001 published terms and a saved integer prediction at the next unpublished index. |

For example, a program matching all 234 published terms earns a full match. If those indices are 1 through 234 and the program also produced a saved prediction at 235, it earns a possible extension. A match through 10,001 terms earns a full match. Older receipts can establish full coverage even when they contain no prediction.

| Filter or output | Behavior |
|---|---|
| `--tier 20-99`, `100-999`, `1000-10001` | Include qualified programs in any requested tier. Repeat the flag for multiple tiers. Combining it with a category requires the same audit to satisfy both. |
| `--entry A000045`, `--ids-file FILE` | Search the union of repeated IDs and file entries. Use uppercase A and six digits, one ID per file line. Blank lines and duplicates are ignored. An empty file alone selects zero entries. |
| `--limit N` | Return at most N complete output rows after filtering and deduplication. By default rows are ordered by OEIS ID, then by the archive’s bound-program ID. |
| `--format table\|jsonl\|ids` | The default is a table. JSONL emits one object per row. Sequence listings also accept `ids`, one bare OEIS ID per line. |

Sequence rows report the strongest qualifying tier, the maximum number of published terms matched, the count of distinct matching programs, and whether any matching receipt earned each coverage flag. An entry that qualifies only for full coverage or a prediction can have a null tier. To compare counts with the monitor, count sequence IDs at the same save. Live training can move ahead of that save.

Program JSONL includes the selected ground code in `program`, the ordered fitted constants in `assignment`, the execution rule, the matched count, tier and stop reason, plus the supporting `audit_id` and `audit_generation`. `generation` identifies the save you queried. `possible_extension` is either null or an object containing `index` and `value` as exact decimal strings. Different bindings and their predictions remain visible. Repeated audits of one bound program yield a single row. Listings use the recorded evidence and run no new probes.

For a ranked listing, supply the catalog at the save's revision.

```bash
docker exec oeis-discovery oeis-learn list sequences --state /state --catalog /catalog \
  --tier 1000-10001 --exclude-keyword easy --min-ratio 1 --rank ratio --limit 10 --format jsonl
```

Both listings accept repeated `--include-keyword` and `--exclude-keyword`. All included tokens must be present and all excluded tokens absent. Missing or conflicting metadata fails either keyword test. Coverage counts go to stderr. Scoring checks the saved source and ordered indices against authenticated published terms. The magnitude proxy M sums log₂(|value| + 2). B is the reversible program cost in bits under [oeis-writer-bits/v1](specs/004-harden-discovery/contracts/measurements.md#studies-10-and-12--score-and-keyword-coverage), assuming the shared grammar, integer semantics and index schedule. Use `--min-savings` for M − B or `--min-ratio` for M / B. Both minima are inclusive.

`--rank savings` and `--rank ratio` sort highest first, then by entry, numeric program ID and audit ID. Sequence JSONL puts the supporting audit in `best_program`. Scores describe published matches and give no evidence of predictive accuracy.

## Track and replay simplifier failures

CPU and HIP training record rewrite outcomes automatically. On the Podman
workstation, use `scripts/run-hip.sh --monitor` to see the saved and in-progress
generations. For the Docker setup above, run
`docker logs --follow --tail 1 oeis-discovery | python3 scripts/monitor-progress.py`.
Numeric disagreements and resource exhaustion have separate alerts. A rejected
proposal or an inconclusive comparison leaves the original program subject to
its own qualification check.

`oeis-learn status --state STATE` reports the latest save in `rewrite_metrics`.
Live JSON reports also include `pending_rewrite_metrics` for the next save.
Each newly recorded audit counts once, including attempts that earned no
training example. For each generation, `comparisons` counts decisions backed by
fresh or reused evidence. `attempts` also counts inconclusive attempts without
a comparison result. Identical executables and unchecked proposals are separate.
`by_reason` describes failures. Each rule in `by_rule` counts once per trace,
even if repeated. A multi-rule trace alone cannot establish which rule caused a failure.

With the updated image running, export every failure **after** a completed
generation in one host command. For Docker, replace `podman` with `docker`.
To start at G53, choose a new output filename and run

```bash
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn export-rewrite-failures \
  --state /state --since-generation 52 --output - > rewrite-failures.zip
```

Training can continue. The command pins the latest completed save and reports
`through_generation` on stderr. Use that number as the next cutoff, or use
`--since-generation 0` for all saves in this state. After a clean conversion,
use the new state's generation numbers. A local installation also accepts
`--output PATH` for a new ZIP file. Missing history or a damaged record fails the
export. Provide any relocated history with repeatable `--history-root DIR`.
Only transfer the ZIP after the command succeeds.

On a CPU machine with OEIS Learn installed, replay a trusted export without
the training state, model, catalog or GPU.

```bash
oeis-learn replay-rewrite-failures --input rewrite-failures.zip
```

Replay rebuilds both programs with the saved bindings, checks their bytes,
and runs them at the first differing index with the archived guest and limits.
It compares both exact outcomes, including error kinds. A mismatch returns
a nonzero exit code. Interruptions without a deterministic result are counted
as `diagnostic_only` and excluded from `reproduced`. Replay checks the recorded
difference. Full qualification still requires the pinned catalog.

The ZIP contains a manifest, guest binaries and three JSONL files.

| File | Contents |
|---|---|
| `cases.jsonl` | One reproducer per distinct bound pair, runtime, policy and first difference in the requested window. Stable case IDs link recurrences across exports. |
| `occurrences.jsonl` | Every matching audit ID, generation, entry, source context and rule trace, linked by case ID. |
| `generations.jsonl` | Checkpoint and code revisions, failure totals and any saved comparison metrics. Older saves can lack metrics. |

## Workstation operations

For the [selected HIP installation](specs/004-harden-discovery/quickstart.md#resume-the-selected-installation),
start training with `~/oeis-state/operations/scripts/run-hip.sh --detach`
and follow it with `~/oeis-state/operations/scripts/run-hip.sh --monitor`.
The installed launcher uses the image and paths recorded in `launch.json`.
The monitor samples each progress report. For each pool, **Slots** shows
workers with assigned work out of the total. **Queued** jobs await dispatch.
**In batch** jobs are already assigned, including replies awaiting collection.
**Total** counts both. **Avg slots** shows the share of sampled slots with work
across the window, and **Peak queued** is the highest sampled queue length.
These snapshots do not measure CPU utilization. **Proposal waits** counts
backlog deferrals and their share of elapsed time. Older logs show a dash for
unavailable queue measurements. The monitor needs no diagnostic timing flags.

For a disposable HIP run, follow the [short 004 rehearsal](specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal).

Current format-6 saves include an ordered training snapshot. Startup verifies the
checkpoint, membership and underlying SQLite rows. Old saves and incompatible
snapshots use the direct archive reader. Check `archive_recovery_path` in progress
reports. Preserve a complete pre-upgrade copy and its compatible image for rollback.
Use a separate writable history for each training copy. The 004 writer uses
`tested-v2.sqlite` and leaves existing `tested.sqlite` files untouched.

### Workstation state layout

After the [004 switch](specs/004-harden-discovery/quickstart.md#switch-the-stopped-installation),
`~/oeis-state/` is the backup root. Stop training cleanly before copying it.

| Inside `~/oeis-state/` | Contents |
|---|---|
| `archive.sqlite`, `generation-*.pt`, `model-*.pt` | Live programs, recovery checkpoints and scoring weights |
| `history/` | Writable lineage for the active archive |
| `models/` and `models.json` | Preserved scoring weights indexed by checkpoint digest |
| `cold/` | Compressed earlier evidence and its checksum manifest |
| `rollback/` | Previous G84 installation and older installations until each passes its retirement checks |
| `launch.json`, `operations/` and `records/` | Selected image and paths, launcher and verification reports |
| `records/retired-004/` | Logs, diagnostics and review archives preserved during cleanup, with original paths and SHA-256 manifests |

The `~/oeis-state.history` link points to the live `history/`. Back up the real
directories once. [Cleanup](specs/004-harden-discovery/quickstart.md#apply-the-approved-cleanup)
unlinks the two older installation names only after their targets are retired.
Keep the separate catalog at `~/oeis-corpus-001`, the pinned Podman image and
any paths the switch or cleanup reports as left in place. The maintenance
directory retains logs and the review and cleanup ZIPs.

### Inspect or rebuild on CPU

Point `STATE` and `CATALOG` at the source and its pinned catalog. Supply the
writable companion via `OEIS_HISTORY_DIR` and the sealed conversion history via
`OEIS_CONVERSION_HISTORY`. Repeat `--history-root` for relocated earlier history.
Use a fresh directory outside all inputs for `WORK`.

```bash
base=(oeis-learn requalify --state "$STATE" --catalog "$CATALOG" --history-root "$EARLIER")
"${base[@]}" --report-only --sample 1000 --seed 4052
"${base[@]}" --destination "$WORK/candidate" --clean --history "$WORK/history" --rebuild-workers 2
```

The sample inspects a subset. The second command builds a separate format-6
state. Repeat it to resume at the same pin. Add `--advance-to N` only to
reconcile an existing build with a later completed save. A pending comparison
retains its independently qualified fallback. Unresolved originals prevent
publication. Keep the original state, bundles and histories for rollback.
[Measured CPU costs and troubleshooting](specs/004-harden-discovery/quickstart.md#recovery-and-troubleshooting)
cover busy histories, interrupted writes and a damaged head.

### Workstation validation and maintenance

The [one-time Spec 004 conversion](specs/004-harden-discovery/quickstart.md#stopped-maintenance)
produced a [verified candidate](specs/004-harden-discovery/workstation-results.md#stopped-maintenance-review).
Keep the old installation and all models pending selection and retention
checks. The existing launch still uses `OEIS_RUN` or the selected installation.

The [earlier workstation studies](specs/004-harden-discovery/quickstart.md#workstation-validation)
and [selection rehearsal](specs/004-harden-discovery/quickstart.md#authorized-maintenance-only)
use their own revisions and layouts. Their selection commands do not apply
to this candidate.

### Re-evaluating an existing run

Use a stopped copy for conversion. For a relocated state set `OEIS_HISTORY_DIR`
to its live companion (for example `~/oeis-state.history`) and
`OEIS_CONVERSION_HISTORY` to the previous conversion's cold root
(for example `~/oeis-clean-105/history`). Requalification uses the sealed
qualified snapshot there to recover the original inputs behind the compact
baseline, then processes admissions from later generations.

Run `oeis-learn requalify --catalog CATALOG --state SOURCE --destination REBUILT
--rebuild-workers N`, then `oeis-learn clean-state --catalog CATALOG --state
REBUILT --original-state SOURCE --destination NEW_STATE --history NEW_HISTORY`.
Use fresh, separate destinations. To evaluate a rule subset, pass the same
`--rules` selection to both commands. Use `--dry-run` to inspect the packing
request and `--verify-only` to check the completed conversion. When launching
the new state, point `OEIS_HISTORY_DIR` at its own writable companion and
`OEIS_CONVERSION_HISTORY` at NEW_HISTORY. For the
HIP packing wrapper, set `OEIS_REQUALIFICATION` to the handoff containing
`rebuilt/`, `OEIS_CLEAN_ROOT` to a separate output directory and
`OEIS_ORIGINAL` to the original state when supplying it. A canary requires
only the clean output and the catalog. For the generation-105 canary, set `OEIS_CANARY_MANIFEST=configs/generation-105-canary.json`
before running `scripts/clean-state-hip.sh --canary`.

The CPU and HIP trainers use the same discovery strategy and make one raw
independent draw per usable visit. Historical baseline, half-rate and redraw
experiments can be reproduced with the code at `45ec8bf9`. The trace script's
default collection starts after 30 minutes. Select an explicit delay when the
copied checkpoint has a different recovery time.
