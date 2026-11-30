# Local command contract

The installed program is `oeis-learn`. It exposes a single workstation run, a read-only status view and independent replay. These are planned interfaces.

| Command | Inputs | Observable result |
|---|---|---|
| `oeis-learn run --catalog PATH --state DIR --device hip` | An existing read-only OEIS cache, a writable run directory and the HIP device. `cpu` is also supported for small development fixtures. | A new directory starts with fresh weights. The same command and a compatible saved state resume. Print periodic progress, model version, and example solved IDs as work advances. An orderly interrupt publishes one complete save. |
| `oeis-learn status --state DIR` | A state directory | Return a JSON summary of the latest durable generation, readable while the run is active. Before the first save report that there is no saved generation. |
| `oeis-learn replay --catalog PATH --state DIR --entry Axxxxxx` | Matching catalog revision and an archived OEIS ID | Re-execute each stored structure’s WASM with its literal table and rules. Return a result per structure with its checked indices, full/short classification and exact pass/fail. Replay runs on CPU and leaves training state untouched. |

## Progress fields

The live and saved summaries use the same field names. Include `model_version`, `save_generation`, `visible_terms_matched`, `reserved_terms_verified`, `sequences_solved`, `solved_full`, `solved_short`, `elapsed_seconds` and `new_full_solves_per_hour`. A saved summary identifies its generation. A live summary may include work since that save. [Counting rules](../data-model.md#run-and-progress)

## Failure behavior

- A missing or unreadable catalog, mismatched catalog revision, incompatible checkpoint contents or unavailable requested device produces an actionable error. A code/image hash difference alone permits a compatible resume.
- A malformed entry or failed candidate has a local outcome. Other entries can proceed. A failed or blocked native solver worker can be cancelled and replaced. Recovery returns interrupted work to ordinary search. Slow, healthy work has no default elapsed-time cutoff.
- A second writer to an active state directory gets a clear error. Status and replay use a consistent read-only view.
- Replay returns a failing exit status for a mismatching executable, missing evidence or an unknown entry. A numeric mismatch is reported separately from unavailable catalog data or exhausted guest resources.
