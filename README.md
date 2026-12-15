# oeis-learn

oeis-learn trains a model to discover integer programs for OEIS sequences. It fits constants on visible terms, checks the selected program against indexed terms from a pinned OEIS catalog, and saves the program and its qualification evidence.

For CPU installation, offline studies, recovery checks and a disposable HIP run,
see the [Spec 004 quickstart](specs/004-harden-discovery/quickstart.md).
The [original training and conversion workflow](specs/003-requalify-discoveries/quickstart.md)
remains available. Ordinary starts use `scripts/run-hip.sh --detach` and
`scripts/run-hip.sh --monitor`. Keep the validated image with its matching checkout.

The [simplifier study](specs/004-harden-discovery/simplifier-exploration.md)
credits each upstream algorithm in [Third-party notices](THIRD_PARTY_NOTICES.md).
The notices link to the source of each Binaryen pass and egg algorithm and
include the corresponding licenses. The CPU experiments are separate from the learner.

## Track and replay simplifier failures

Regular CPU and HIP training record rewrite outcomes automatically. Use
`scripts/run-hip.sh --monitor` to see the saved and in-progress generations.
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
generation in one host command. For example, to start at G53, choose a new
output filename and run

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

## List solved sequences and programs

`oeis-learn list sequences` returns one row per OEIS ID. `oeis-learn list programs` returns one row per distinct saved bound program for each ID, with its fitted constants substituted into the code. Both read the latest completed generation of a clean state (archive format 6). You can run them while training continues. Add `--generation N` to reproduce a particular save across commands.

With the updated image running under the default workstation container name, list the IDs in the highest qualification tier.

```bash
podman exec oeis-discovery oeis-learn list sequences --state /state \
  --tier 1000-10001 --format ids
```

Show up to 25 programs that generated a term beyond the published listing, together with each recorded index, predicted value and audit ID.

```bash
podman exec oeis-discovery oeis-learn list programs --state /state \
  --category possible-extension --limit 25
```

Export full-match programs for two specific sequences using the locally installed CLI.

```bash
oeis-learn list programs --state "$HOME/oeis-state" \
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
oeis-learn list sequences --state "$STATE" --catalog "$CATALOG" \
  --tier 1000-10001 --exclude-keyword easy --min-ratio 1 --rank ratio --limit 10 --format jsonl
```

Both listings accept repeated `--include-keyword` and `--exclude-keyword`. All included tokens must be present and all excluded tokens absent. Missing or conflicting metadata fails either keyword test. Coverage counts go to stderr. Scoring checks the saved source and ordered indices against authenticated published terms. The magnitude proxy M sums log₂(|value| + 2). B is the reversible program cost in bits under [oeis-writer-bits/v1](specs/004-harden-discovery/contracts/measurements.md#studies-10-and-12--score-and-keyword-coverage), assuming the shared grammar, integer semantics and index schedule. Use `--min-savings` for M − B or `--min-ratio` for M / B. Both minima are inclusive.

`--rank savings` and `--rank ratio` sort highest first, then by entry, numeric program ID and audit ID. Sequence JSONL puts the supporting audit in `best_program`. Scores describe published matches and give no evidence of predictive accuracy.

### Building a catalog

Install Git and Git LFS. Copy `configs/catalog.json`, set `revision` to the OEIS
source commit (the `commit` in an existing catalog's `snapshot.json`), and set
`cache` to a new directory relative to the working directory. Then run
`oeis-learn build-catalog --config /path/to/catalog.json`. With a null revision,
the first invocation pins the upstream head. Rerun the same command after a
transfer interruption. A successful build prints a COMPLETE report after object
verification. Pass the resulting directory to the learner with `--catalog`.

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

Use [one candidate invocation](specs/004-harden-discovery/quickstart.md#workstation-validation)
in an idle window. Upload only its `review.zip`. It never selects a state.
The launcher maps colon-separated `OEIS_HISTORY_ROOTS` to distinct read-only
mounts alongside the writable companion and read-only conversion root.
[Authorized selection and rollback](specs/004-harden-discovery/quickstart.md#authorized-maintenance-only)
use a separate locked launch file. Ordinary starts retain `OEIS_RUN`.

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
