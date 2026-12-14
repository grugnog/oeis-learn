# oeis-learn

oeis-learn trains a model to discover integer programs for OEIS sequences. It fits constants on visible terms, checks the selected program against indexed terms from a pinned OEIS catalog, and saves the program and its qualification evidence.

For CPU installation, HIP training and checkpoint recovery, see the [operator quickstart](specs/003-requalify-discoveries/quickstart.md).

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
