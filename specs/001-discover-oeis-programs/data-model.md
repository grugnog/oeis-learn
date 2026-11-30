# Data model — Discover and verify OEIS programs

## Catalog and split

`CatalogEntry.key` pairs the OEIS ID and catalog revision. `CatalogEntry.terms` contains ordered pairs of original signed index and exact integer value. Use arbitrary-precision integers in native code, and decimal strings or signed magnitude bytes at serialization boundaries. Require unique, increasing indices. Preserve gaps. Neither array offsets nor floating-point approximations may supply an index or a verification value.

| Usable positions in the entry | Visible to search | Reserved for the independent check |
|---|---|---|
| 100 or more | First 20 pairs | Next 80 pairs. Later pairs are outside this fixed check. |
| 2–99 | First `min(20, floor(count / 2))` pairs | All remaining pairs |
| 0–1 | Insufficient for a discovery | No verified example |

The catalog adapter fixes `Split.visible` and `Split.reserved` before returning the first prompt. The search, encoder and fitter receive only the visible pairs in `VisiblePrompt.terms`. The independent checker can resolve the full split by ID and revision. Short entries with 12 terms use 6+6. The revision and split rules must identify the same indexed values on resume and replay.

## Structure, provisional fit and executable

| Record | Fields and invariants | Field names |
|---|---|---|
| Proposed structure | A complete typed program with locals, operations, control flow, shared constant slots and an end token. Keep its canonical ungrounded structure as the writer target. Structural zero/one and control tokens have explicit semantics. | `Structure.tokens`, `Structure.slots` |
| Fit result | The structure plus an exact integer for each used slot, or a typed outcome such as unsupported, inconsistent or indeterminate. Fit inputs contain only visible pairs. A ground program needs no solver. | `FitResult.structure`, `FitResult.assignment`, `FitResult.outcome` |
| Executable | Parameter-free WASM bytes, the ordered exact literal table and a reference to the matching guest ABI and execution rules. Keep the guest module or an immutable copy in the run once per rules version. Rules include fuel and memory. A compatible binary can be cached independently of its literal bindings. | `Executable.wasm`, `Executable.literals`, `Executable.rules` |
| Execution result | At each requested index, an exact integer or a distinct outcome for an invalid operation, fuel exhaustion, memory exhaustion or worker failure. Fresh guest state separates indices. A failed visible position does not discard later matches. | `ExecutionResult.index`, `ExecutionResult.value`, `ExecutionResult.outcome` |
| Verified discovery | Catalog revision and ID, canonical structure, fitted executable, checked visible and reserved indices, and full/short result. Reference values come from that catalog revision. For an entry use one verified representative per distinct canonical structure. Preserve differently structured programs even when their checked outputs agree. | `Discovery.entry`, `Discovery.structure`, `Discovery.executable`, `Discovery.checked_indices`, `Discovery.kind` |

The integer operations use exact signed addition, subtraction, multiplication and comparisons. An original index remains a bigint. Conversion to a loop count requires a nonnegative representable control value. An invalid conversion produces an execution failure. Loop bodies can update typed locals, which start fresh at each index.

**Admission.** Freeze the executable and literal pool after visible search. The checker executes them afresh on all selected positions and compares length, indices and exact values with the catalog. A missing position, runtime failure or single mismatch prevents admission. The checker returns the accepted discovery to the archive or a rejection without reserved-term detail to search. Only admission can create a training example. The saved evidence establishes agreement on the recorded positions.

## Visible score and training example

For each runnable candidate, `VisibleScore.match_mask` holds an exact-match bit for **each** visible position. For an integer output `p` and target `y`, let `d = max(1, abs(y))`. Store `min(abs(p − y), d) / d` in `VisibleScore.errors` for that position. Compute the bounded numerator in bigint arithmetic before converting the ratio for ranking. A missing or failed output scores the maximum error and never sets a match bit.

`SearchState.edit_parents` retains the best overall edit parent and, for positions it misses, a parent that matched that position when one exists. Deduplicate parents with the same structure and assignment. This keeps a rare nonzero match available on an otherwise zero sequence. Across visits, `SearchState.best_visible` retains the largest **single-candidate** match count for the entry. Combining several parents’ masks would inflate progress.

`TrainingExample.prompt` contains the visible prompt and `TrainingExample.target` is the ungrounded structure. Set `TrainingExample.weight` to `reserved_count / 80`. A full check has weight 1 and a 6+6 short check has weight 0.075. Apply the weight to the example’s mean non-padding token loss before averaging over the batch. A partial or rejected match contributes no training example. Sample verified entries and their structures so repeated rediscovery does not change an entry’s sampling weight.

## Run and progress

| Measure | Update | Summary fields |
|---|---|---|
| Visible terms matched | Sum the best single-program visible count for each entry. Update by the improvement over its previous best. | `Progress.visible_terms_matched` |
| Reserved terms verified | Add the reserved count once at the first verified solution for that entry. | `Progress.reserved_terms_verified` |
| Sequences solved | Count distinct verified IDs. Full and short counts partition that total. | `Progress.sequences_solved`, `Progress.solved_full`, `Progress.solved_short` |
| New full solves per elapsed workstation-hour | Divide newly solved full IDs by active run wall time in hours. Include preparation, generation, fitting, checking, training, updates and saves. Carry completed elapsed time across restarts. Show the contributing count and elapsed time. | `Progress.new_full_solves_per_hour`, `Progress.elapsed_seconds` |

Every summary identifies its `Progress.model_version` and `Progress.save_generation`. The process emits batched live progress. A separate status reader sees only the last published save. Record `RunMetadata.code_revision` and `RunMetadata.image_digest` when available and again if they change. A compatible run can resume across such a change.

## Recovery and publication

Use a single writer for a state directory. Readers may inspect the last published generation while work continues. Keep ordinary updates, pending verified discoveries and active edit parents in memory.

1. At the next save boundary, finish the current model update and stop issuing new proposals. Complete or requeue unfinished work at its original catalog cursor. Save `Checkpoint.learner` (encoder and writer weights, optimizer and model version), the random generators in `Checkpoint.rng`, the catalog order and cursor in `Checkpoint.catalog_order_cursor`, pending work and edit parents in `Checkpoint.pending_search`, per-entry counts in `Checkpoint.best_visible` and cumulative active time in `Checkpoint.elapsed_seconds`.
2. Write `Checkpoint.bundle` under a fresh generation name in the state directory. Flush its contents, rename into place and flush the parent directory. Keep the previous bundle.
3. In one durable SQLite transaction insert newly verified discoveries with their `Discovery.first_saved_generation`, write the progress summary in `Checkpoint.summary` and publish the bundle name and `Checkpoint.generation`. Ordinary saves write only new archive rows. The training set is the admitted rows through that generation. Deduplication uses catalog revision, entry and canonical structure.
4. Resume from the published complete generation. An interruption before the transaction commits leaves the old bundle and archive view usable. After commit, both the new bundle and its rows exist. An unreferenced staged file is ignored. If the newest bundle is unreadable, restore the previous complete generation and roll back later archive rows and summaries together before writing again. Keep older discoveries referenced by either save. Rebuild learned caches after restore.

This gives the learner, archive and counts the same recovery boundary without per-attempt disk writes or a replay log of the training run.
