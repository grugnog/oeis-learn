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

**Admission.** Freeze the executable and literal pool after visible search. The checker executes them afresh on all selected positions and compares length, indices and exact values with the catalog. A missing position, runtime failure or single mismatch prevents admission. Only a pass sends a discovery to the archive and learner. The dispatcher can retire any finished check. Search receives no admission verdict, reserved score or failure position. With the model and random choices fixed, the same visible evidence yields the same edit parents, priorities and next edit after either verdict.

## Visible score and training example

For each runnable candidate, `VisibleScore.match_mask` holds an exact-match bit for **each** visible position. For an integer output `p` and target `y`, let `d = max(1, abs(y))`. Store `min(abs(p − y), d) / d` in `VisibleScore.errors` for that position. Compute the bounded numerator in bigint arithmetic before converting the ratio for ranking. A missing or failed output scores the maximum error and never sets a match bit.

`SearchState.edit_parents` ranks candidates for the same entry first by descending exact visible match count and then by ascending mean capped error over **all** visible positions. Keep the incumbent when both values tie. Retain the overall winner and, for each visible position it misses, the best available parent that matched that position using the same ordering. Deduplicate by structure and assignment. This keeps a rare nonzero match available on an otherwise zero sequence. Across visits, `SearchState.best_visible` retains the largest **single-candidate** match count for the entry.

`TrainingExample.prompt` contains the visible prompt. `TrainingExample.target` is the verified canonical structure before substitution. Preserve each shared slot where present. A structure with zero slots is also a complete target and can supply the first update by itself. Set `TrainingExample.weight` to `reserved_count / 80`. A full check has weight 1 and a 6+6 short check has weight 0.075. Apply the weight to the example’s mean non-padding token loss before averaging over the batch. A partial or rejected match contributes no training example. Sample verified entries and their structures so repeated rediscovery does not change an entry’s sampling weight.

### Strategy tags

Each archived representative records its finishing operation, target route, immediate parent reference, distinct inherited operations and earlier visible milestones for this ID. A parent reference identifies its entry and the digest of its canonical structure and binding. Cross-target records also identify the source entry and cursor. A fresh model sample has no parent. Earlier milestones are frozen when the model decodes, when other proposals are made, or when matching identifies a recipient. A partial qualifies by raising the best exact count or supplying the first retained witness for a visible position. Keep one example per operation and ID.

The first representative freezes first-solve credit. A later verified structure gets its own tags. Passing an audit also counts toward that operation’s distinct full-ID coverage, including a repeat of an existing structure. Pre-tag representatives show unknown provenance. Archive format 4 publishes tags and the first-solution marker with the verified evidence. The companion checkpoint holds milestone history, coverage, buffered origins, ready edits, pending audits and counters.

## Run and progress

| Measure | Update | Summary fields |
|---|---|---|
| Visible terms matched | Sum the best single-program visible count for each entry. Update by the improvement over its previous best. | `Progress.visible_terms_matched` |
| Reserved terms verified | Add the reserved count once at the first verified solution for that entry. | `Progress.reserved_terms_verified` |
| Sequences solved | Count distinct verified IDs. Full and short counts partition that total. | `Progress.sequences_solved`, `Progress.solved_full`, `Progress.solved_short` |
| New full solves per elapsed workstation-hour | Divide newly solved full IDs by active run wall time in hours. Add time on the current session's monotonic clock to the total restored at startup. Include preparation, generation, fitting, checking, training, updates and save I/O. An in-process save does not reset the clock. Show the count and elapsed time used for the rate. | `Progress.new_full_solves_per_hour`, `Progress.elapsed_seconds` |

Every summary identifies its `Progress.model_version` and `Progress.save_generation`. The process emits batched live progress. A separate status reader sees only the last published save. Record `RunMetadata.code_revision` and `RunMetadata.image_digest` when available and again if they change. A compatible run can resume across such a change.

## Recovery and publication

Use a single writer for a state directory. Readers may inspect the last published generation while work continues. Keep ordinary updates, pending verified discoveries and active edit parents in memory.

When the catalog cursor has read ahead for a wide decode, its saved position also contains the remaining scheduling pages, each with its visible prompts and sampled structures. Resume validates and releases those pages in order using the recorded proposal model version. A cursor without pending pages uses the original three-part representation. Older runners reject a cursor with pending pages before changing the archive.

1. An hourly trigger or clean stop pauses proposals between batches. Finish any decode or optimizer update already in progress. If no update is active, capture the current model immediately at that boundary, including version zero with an empty archive. Complete or requeue unfinished work at its original cursor. Capture `Checkpoint.learner` (encoder, writer, optimizer and model version), `Checkpoint.rng`, `Checkpoint.catalog_order_cursor`, pending work and edit parents in `Checkpoint.pending_search`, and per-entry counts in `Checkpoint.best_visible`.
2. Write `Checkpoint.bundle` under a fresh generation name. Flush its contents, rename it into place and flush the parent directory. In one durable SQLite transaction commit the bundle pointer and its expected format version, `Checkpoint.generation`, counts and new discovery rows tagged with `Discovery.first_saved_generation`. Deduplicate by catalog revision, entry and canonical structure. Keep the previous complete generation available.
3. Measure save I/O through the return of that commit, including the time needed to flush the bundle, directory, archive and pointer. Then record the absolute cumulative time as `Checkpoint.elapsed_seconds` in `Checkpoint.summary` with one small update for that generation. This update marks it complete. Readers use only complete generations. A clean stop waits for this update. Live reporting keeps its session clock running. After restart, both the rate and the new clock baseline use the recorded total once.
4. On resume, check the catalog revision and the stored archive and bundle format versions before cleanup or rollback. An unsupported format, incompatible contents, permission error or ambiguous read failure stops resume with a diagnostic and preserves the state. A missing bundle or confirmed corruption in a **supported** generation permits fallback only after the previous complete generation has been read and validated. If there is no usable fallback, report the error and preserve both generations.
5. Use the latest complete generation's learner, archive, summary and elapsed total together. A crash between the pointer commit and the timing update leaves the previous complete generation visible. If the first save was interrupted and no complete generation exists, restart with fresh state. After compatibility checks, the writer restores the selected pointer and discards abandoned rows and files before reusing their keys. On confirmed fallback, roll back the pointer, later archive rows and summaries together. Keep shared records referenced by the restored generation. Rebuild learned caches and start a fresh session clock on resume.

This gives the learner, archive and counts the same recovery boundary without per-attempt disk writes or a replay log of the training run.
