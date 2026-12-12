# Operator contracts

Status, replay and requalification operate on local discovery states. The random-proposal trial is opt-in. Commands emit machine-readable JSON. The [data model](../data-model.md) defines evidence identities and the [quickstart](../quickstart.md) gives validation scenarios.

## Inspect, rebuild and replay

| Command | Operator-visible behavior |
|---|---|
| `oeis-learn requalify --catalog CATALOG --state SOURCE --report-only [--entry AID]` | Evaluate the selected source generation read-only and report input dispositions and coverage. The optional entry filter supports inspecting one sequence. |
| `oeis-learn requalify --catalog CATALOG --state SOURCE --destination DEST` | Rebuild all entries into a separate destination. Repeating the command with matching identities resumes an interrupted run or reports its completed publication. |
| `oeis-learn status --state DEST [--entry AID]` | Show published totals or per-entry records, including partial evidence, eligible representatives, and original lineage. |
| `oeis-learn replay --catalog CATALOG --state STATE --entry AID` | Re-execute the selected entry’s frozen evidence under its recorded policy, guest and limits. Historical short/full records replay their historical indices. Use `--generation N` to select a completed generation. |

The standalone `python scripts/requalify.py` accepts the same arguments and produces the same report as `oeis-learn requalify`. Both requalification modes accept `--generation N` and `--rules NAME[,NAME...]`. Omission of the generation selects the latest complete source save at the start of the operation. A resume uses the original selection even if the source has advanced. The report identifies the pinned generation, catalog revision, and policy versions. Conflicting inputs, an invalid rule or an incompatible destination cause a command error. An individual program mismatch is a successful audit with an ineligible result.

Each input has a stable origin and one final disposition. Summaries count original rows, distinct canonical templates within each entry, distinct fitted executables audited, and eligible representatives. Counts by band and stop reason include partial evidence. Disposition totals reconcile to the original row count, including aliases, original fallbacks and unresolved inputs. For the reported A055642 archive, 391 input rows must be accounted for. The number of distinct templates and eligible representatives comes from the run.

## Qualification evidence and diagnostics

This excerpt illustrates the digit-length shortcut. Index and value strings preserve signed integer precision. The complete record also binds the catalog revision, checked positions, frozen executable, assignment, guest, limits and policy.

```json
{
  "entry": "A055642",
  "source_id": "sha256:25db98a312992d131ca31c629d0a615cda7dc6f712b5b028ba02f668029ecd2b",
  "matched": 100,
  "executed": 101,
  "held_out": 80,
  "band": "100-999",
  "stop_reason": "mismatch",
  "eligible": false,
  "first_failure": {"index": "100", "expected": "3", "actual": "2", "error": null}
}
```

The associated diagnostic reports the decision `index <= 9` and two constant runs in the visible target. It is informational. Only a program that finishes its qualifying window at verified source end or the cap, earns a band and matches a held-out position can become a positive example. Below 20 matches the band is null. At 10,001, report whether the source also ended or further published pairs exist.

A language error or fuel/memory limit records the failing index and its execution outcome. A missing or conflicting source, or an interrupted worker, records an operational outcome and the coverage achieved so far. Retrying can add a fresh audit linked to the earlier diagnostic. Only a returned integer differing from the expected one is a numerical mismatch.

### Reading Phase 3 status and replay

| Field | Meaning |
|---|---|
| `qualifications[].qualification` | Immutable result of that attempt, including the ordered `checked_indices`, `matched`, `executed`, `held_out`, `band`, `stop_reason`, `first_failure`, `source_end` and `eligible`. A receipted projection also records `projection_receipt`. |
| `qualifications[].qualification.possible_extension` | When present, `index` and `value` are exact signed decimal strings from one successful unpublished execution of this binding. The published `checked_indices`, `matched`, `executed` and `held_out` describe only the catalog audit. |
| `representative` | The selected eligible binding for this entry and template in the reported generation. Duplicate receipts for the same binding preserve its first provenance. |
| `audit_id`, `audit_context` | The ID identifies a saved receipt. The context groups attempts with the same frozen program, binding, entry, prompt, guest, rules and policy so a retry can be compared with its earlier diagnostic. Check the source identity and projection receipt on each result. |
| `attempt` | Interrupted jobs record the supervisor's submission cursor and audit stage. Matched positions run through the last acknowledged progress report. |
| Replay `outcome`, `recorded`, `replay_changed` | The top-level result describes this execution. When operational conditions changed, `recorded` contains the saved result and `replay_changed` is true. Repairing an object preserves the original attempt. |

The current policy is `oeis-indexed-prefix/v2`. Only a complete authenticated b-file supplies a verified end or capped pass. A main-only `%K full` entry remains source-limited. Tiered v1 receipts replay under their earlier policy, including its main-entry completeness check. Historical short/full rows use their original checked positions, guest and execution limits.

## List saved solutions

`oeis-learn list sequences|programs --state STATE [--generation N] [--category qualified|full-match|possible-extension] [--tier BAND] [--entry AID] [--ids-file FILE|-] [--limit N] [--format FORMAT]` reads a single completed format-6 publication. All filters apply to saved receipts through that generation. Repeated tiers and repeated or file-supplied IDs form unions within their respective filters. A tier requires active qualification eligibility.

Sequence rows group matching receipts by OEIS ID. Program rows group by OEIS ID and normalized bound program, including independently fitted assignments. Among matching receipts for one program, prefer more published matches, then qualification eligibility, then a recorded prediction. The smaller normalized result ID breaks ties. Each row identifies one supporting audit for the selected result. JSONL preserves decimal strings for predictions and fitted constants. The default table and the sequence-only `ids` format support interactive use and shell pipelines. Apply row limits after grouping.

See the [workstation and local examples](../../../README.md#list-solved-sequences-and-programs).

## Rule isolation and rewrite comparison

With no rule selection, use every enabled pattern in deterministic order. For example, `--rules add-zero` isolates an identity rule and `--rules add-zero,cast-round-trip` exercises their interaction. Record the rule version, ordered trace, original and proposed structures and assignments, slot mapping, input selection, coverage, and both outcomes at the first difference. Independent report-only runs can evaluate rule subsets concurrently against the same source.

Compare up to 10,001 distinct valid inputs, continuing past an earlier shared catalog mismatch. Record numeric agreement, matching language errors and resource improvements separately. A changed value or error behavior rejects the rewrite. Shared resource exhaustion or interruption makes the comparison inconclusive. In either case, qualify the original and retain the comparison for diagnosis.

The enabled rule names in registry order are `compare`, `branch`, `select`, `add-zero`, `multiply`, `cancel`, `commute`, `cast-round-trip`, `dead-store`, `identity-store`, `dead-loop` and `compact`. Pass `--rules ""` for identity-only review. A comparison reports its domain, published and supplemental counts, input digest, and both executions at a counterexample. The qualification records only published evidence.

A rebuild keeps its pinned source copy and per-input journal in the sibling directory `.DEST.requalify`. Use the same destination to resume. The first generation appears at the destination after validation. A later run retries unresolved rows, preserves earlier diagnostics, and checks that the destination still belongs to this rebuild before publishing a new generation. Entry status exposes `rebuild_inputs` and the saved generation binds their inventory digest.

Both requalification entry points accept `--rebuild-workers N` (default 1). Evaluation
uses the pinned source snapshot and a single journal writer. Worker count may change on resume.
Publications store the original generation in each sealed `rebuild_inputs.data` record and
a compact report in `rebuild_receipts`. The JSON destination response includes `inputs`
through 1,024 originals, and identifies the row store with `input_storage: rebuild_inputs/v2`.
Report-only mode retains the requested individual details. Older publications whose report
contains the original generations can still be reopened and requalified.

## Tested-program and random-proposal reports

For each fitting, visible-check, rewrite-comparison or qualification stage that uses completed results, report lookup hits, misses and work avoided. Distinguish worker-memory hits from durable hits after eviction or restart. Count transient retries separately from reproducible negative results. Validation reports cold and warm lookup throughput on the same stream, history size, exact-identity comparisons per fingerprint group, and duplicate fitting, execution and positive training counts. Repeat at ten times the unrelated history size. Forced collisions must preserve both results, and probes must examine zero records outside the selected fingerprint group.

`oeis-learn run --random-proposal-policy observe` is the default and preserves ordinary independent draws. The opt-in value `redraw` allows up to three additional draws at the same size budget. If all repeat, submit the original raw draw. Compare runs from equivalent checkpoints and report active time, fit workload, raw draws, exact repeats, redraws, fallbacks, distinct canonical submissions per fitting workload, and new verified entries per active hour by band. Count each new entry in its strongest eligible band. Include distinct verified structures and structures with a demonstrated output-affecting loop.

Report-only output includes `inputs[].rewrite_evidence` for each reviewed input. It contains the validated original, the selected rules and the available rewrite trace. Successful candidate preparation adds the proposed package and binding. A failed preparation records a diagnostic and qualifies the original. A completed comparison records its inputs and any first differing outcomes.

Pass `--trial-generation N` to both timed arms to start their measurements from the same published generation. A restart with that argument and the same settings continues the saved measurement. The report compares started, completed, aborted and uncached fitting work. A fitting call interrupted at the active-time boundary is counted under `cutoff_fits` and its cursor is saved for retry. A cutoff or unreconciled start makes the comparison inconclusive.

Novelty retains a bounded sample of exact proposal-context keys ranked by a deterministic hash. `retained_contexts` is the current sample size. `draws_outside_sample` counts draws that bypassed retention at capacity. Exact repeats refer to that sample. Distinct canonical submissions cover the whole measurement period and are checkpointed in SQLite.

Comparison input records include `published_coverage` (source end, cap or limited source) and `domain_exhausted`. The workstation summary lists unresolved input IDs, entries and diagnostics under `rebuild.unresolved_inputs`.

The workstation validates fresh replay for each active representative of A055642 and A004925
against its archived audit ID, matched count and stop reason. A missing or changed verdict
fails the rebuilt replay stage. Historical partial and unresolved inputs stay in the inventory.
Before timing begins, the device RNG stage compares the first model draws of the two HIP arms
restored from CPU- and HIP-origin checkpoints. Both origins appear in the summary.

## Convert a completed publication

`oeis-learn clean-state --catalog CATALOG --state QUALIFIED --generation N --original-state ORIGINAL --destination NEW --history HISTORY` continues the selected checkpoint. Catalog, input, destination and history paths must be disjoint. The converter can recover a rotated original from the sibling requalification journal after checking its publication. An input with historical policy is requalified on a separate path. For an already qualified publication the converter reuses sealed comparisons and verdicts.

Use `--dry-run` for counts and space references. Run with the same arguments to start or resume. Progress is JSON in `.<destination>.cleaning/progress.json`. Each committed import batch advances its durable cursor. Conversion archives and verifies the input publications before exposing the clean state by rename. Repeating the command returns its receipt. `--verify-only` checks archived file hashes and the current checkpoint through read-only recovery. A damaged current bundle fails verification without selecting an older generation for repair. Compact states use `OEIS_HISTORY_DIR` or the state path with a `.history` suffix for new history. `OEIS_CONVERSION_HISTORY` locates the original history at a different mount point. An optional read-only `OEIS_TESTED_SEED` database supplies completed cache hits under full versioned identities.
