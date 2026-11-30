# Local command contract

The installed program is `oeis-learn`. It exposes a single workstation run, a read-only status view and independent replay.

| Command | Inputs | Observable result |
|---|---|---|
| `oeis-learn run --catalog PATH --state DIR --device hip` | An existing read-only OEIS cache, a writable run directory and the HIP device. `cpu` is also supported for small development fixtures. | A new directory starts with fresh weights. The same command resumes a compatible save. Print periodic progress, model version, and example solved IDs as work advances. Hourly saves and an orderly interrupt publish complete search and learner state even before the first solve. |
| `oeis-learn status --state DIR` | A state directory | Return JSON for the latest complete generation, readable while the run is active. During a save, readers see the previous generation until the new summary contains its elapsed total. Before the first complete save report that there is no saved generation. |
| `oeis-learn replay --catalog PATH --state DIR --entry Axxxxxx` | Matching catalog revision and an archived OEIS ID | Re-execute each stored structure’s WASM with its literal table and rules. Return a result per structure with its checked indices, full/short classification and exact pass/fail. Replay runs on CPU and leaves training state untouched. |

## Progress fields

The live and saved summaries use the same field names. Include `model_version`, `save_generation`, `visible_terms_matched`, `reserved_terms_verified`, `sequences_solved`, `solved_full`, `solved_short`, `elapsed_seconds` and `new_full_solves_per_hour`. The first admission records `first_verified_entry` and `first_verified_model_version`. The first subsequent proposal from newer weights sets `later_proposal_model_version`. These values survive resume. Older generations can have an unknown first model version. `proposal_model_version` tracks the latest proposal batch. `execution_failures` aggregates operational categories, while `source_errors` and `last_source_error` describe excluded catalog rows. A saved summary identifies its generation and includes time through its durable bundle and archive writes. Resume starts from that elapsed total. A live summary may include work since the save. [Counting rules](../data-model.md#run-and-progress)

## Failure behavior

- An unsupported archive or bundle format, incompatible checkpoint contents or mismatched catalog revision produces an actionable error and preserves every generation. A missing or confirmed corrupt bundle in a supported generation permits fallback to a validated complete predecessor. A permission error or an uncertain read failure stops resume without rollback. A missing or unreadable catalog or unavailable requested device also produces an actionable error. A code/image hash difference alone permits a compatible resume.
- A malformed entry or failed candidate has a local outcome. A blocked solver or checker, including one stuck compiling WASM, can be cancelled and replaced while other candidates proceed. Report an interrupted check as a worker failure and return its queued work to ordinary search. Slow, healthy work has no default elapsed-time cutoff.
- When the solver backlog is full, new proposals can still complete an ordinary fast fit. `solver_capacity_skips` counts new proposals that also required the saturated solver. Queued solver cursors retain their place across saves and worker replacement.
- Affine fits accumulate exact coefficients for each visible index. Nonlinear fits retain at most 100,000 expression nodes across the fit. Each index has a one-million-iteration work budget, including nested loops, and symbolic integer intermediates have a 1,048,576-bit guard. These bounds contain native work and allocation. A guard hit reports `resource_exhausted`; solver uncertainty reports `indeterminate`.
- A second writer to an active state directory gets a clear error. Status and replay use a consistent read-only view.
- Replay returns a failing exit status for a mismatching executable, missing evidence or an unknown entry. A numeric mismatch is reported separately from unavailable catalog data or exhausted guest resources.
