# Operator interfaces — Spec 004

[Plan](../plan.md) · [Data model](../data-model.md) · [Validation](../quickstart.md)

These are proposed additions. Through migration keep existing `run`, `status`,
`replay`, `requalify`, `clean-state`, listing, monitoring and profiling invocations
working. [Stopped maintenance](#stopped-maintenance) defines the transition. The current
[CLI](../../../src/oeis_learn/cli.py) remains the public entry point. Existing
`--rules` semantics, including an empty selection, stay intact.

## Inspect or build a separate clean destination

```text
oeis-learn requalify --catalog C --state S [--generation G] [--history-root H]...
    --report-only [--entry AID] [--rules RULES] [--sample N --seed K]

oeis-learn requalify --catalog C --state S --destination D --clean --history H
    [--history-root R]... [--rules RULES] [--rebuild-workers N]
    [--generation G | --advance-to G]
```

- `--report-only` never publishes. `--sample` selects a bounded, seeded set of original
  identities, reports population and strata, and cannot accompany a destination.
  A missing selection defaults to the complete pinned inventory. Scope `--entry` to
  one ID. Refuse a sample presented as exhaustive.
- `--clean` requests a format-6 destination with its own writable history. Existing
  destination mode remains available for historical workflows. Require separate,
  non-overlapping roots for new data, scratch and inputs. Check resolved paths,
  space, supported format, retained dependencies and the destination owner first.
- Resolve embedded and current history, recorded original paths, explicit earlier
  roots and the sealed conversion origin. Honor `OEIS_HISTORY_DIR` and
  `OEIS_CONVERSION_HISTORY`. Map repeated host roots to distinct read-only container
  paths. A matching digest identifies the record. Report busy, missing and corrupt
  references separately. Do not silently use a later visit to the entry.
- A new build pins the specified or latest completed generation once. Repeat the same
  request to resume or verify a completed receipt. Different worker counts are safe.
  Reject changed source identity, catalog, policy, evaluator or destination. A changed
  rule set starts a separate evaluation and can reuse independently valid evidence.
- Only `--advance-to` advances an existing compatible build. Verify ancestry, account
  for every intervening generation and reconcile affected groups, including retries.
  A repeated completed advance is idempotent. Never repoint a running trainer.
- Return stage progress and a final structured report. Include source and target
  identities, frontier, processed/total, unique programs and comparisons, dispositions,
  separate retry and unresolved counts, affected IDs, winners, cache use, elapsed and
  projected time, high-water bytes by volume and rollback location. Keep long lists
  in the output directory with count and digest. A partial report cannot be mistaken
  for a complete publication.

For new modes, exit 0 means a valid report or complete requested stage. A program
returning a wrong term is a normal outcome. Invalid options or incompatible inputs exit 2.
An operational failure or incomplete requested publication exits nonzero with stage,
cause, affected reference, last committed frontier and a safe resume instruction.
Serialize diagnostics separately from machine-readable output.

## Enrich either listing

```text
oeis-learn list sequences|programs --state S [--generation G]
    [--entry AID]... [--ids-file FILE] [--category CATEGORY] [--tier BAND]...
    [--catalog C] [--include-keyword WORD]... [--exclude-keyword WORD]...
    [--min-savings BITS] [--min-ratio R] [--rank savings|ratio]
    [--limit N] [--format table|jsonl|ids]
```

`ids` remains sequence-only. Require the selected publication's catalog revision for
keyword or score queries. Reject missing catalogs, revision conflicts, contradictory
keywords, nonfinite thresholds, negative ratios or unsupported cost versions before
emitting rows. Permit negative savings thresholds. Without enrichment, keep the
state-only indexed path, ordering, lazy limit, formats and saved predictions.

1. Begin one read snapshot and fix a completed generation. Union IDs and union tiers.
   Require the same audit to satisfy all filters. Tiers require active eligibility.
   Match exact normalized keyword tokens, all inclusions and no exclusions. Unknown
   or conflicting metadata cannot pass a keyword test. It does not affect other queries.
2. For scores, verify the entry, matched count, signed index sequence and source under
   the saved policy. Use authenticated published terms only. Apply inclusive minima to
   unrounded values. Omit unscored audits from score selection and give reason counts.
3. Reduce by entry or by entry and bound program. In ranked mode select the surviving
   audit with highest requested metric, then ascending entry ID, numeric archive
   program ID and audit ID. Use this same order across groups. The earliest row
   used by the plain listing is insufficient for ranked ties. Without ranking keep the current
   ordering and aggregate only survivors. Limit complete groups last.
4. Keep existing row fields. A scored result adds `program_id`, `audit_id`,
   `audit_generation`, `matched`, `index_hash`, `cost_version`, `magnitude_bits`,
   `program_bits`, `savings`, `ratio` and that witness's saved prediction. For sequence
   rows nest this evidence in `best_program` to distinguish it from group totals.
   Keep the bare-ID stream bare. Return coverage on stderr, including examined IDs,
   metadata unknown/conflicting, aligned, unscored by reason and selected before limit.
   Empty selections succeed with zero rows. Never execute a new prediction.

## Workstation validation

Extend [the existing wrapper](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/validate-requalification-hip.sh) with
a mutually exclusive candidate mode. Preserve the existing stopped-source workflow.

```text
scripts/validate-requalification-hip.sh --candidate --catalog C --source S
    --output O --run-seconds T --max-seconds W --max-extra-bytes B
    [--generation G] [--history-root H]... [--all-rules]
    [--worker-fix-for ENGINE_COMMIT [--engine-checkout ORIGINAL_CHECKOUT]]
```

The default candidate uses the installed defaults. The separate
[all-rules experiment](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#all-rules-together) checks the
entire ordered registry together. Require a distinct output for each
policy, reject arbitrary `--rules` overrides and refuse a withdrawal save.
Keep directed coverage, observed traces and failed comparisons separate.

**One invocation.** From a CPU-validated checkout, resolve or build the revision-matched
image, verify device and mounts, choose the completed pin and measure available space.
Use the host's SQLite reader to obtain a consistent copy when the writer is active.
Do not mount a writable live source in a test container. Keep the existing writer lock
and SQLite settings intact. Use read-only catalog and history inputs, writable disposable
state, separate caches and private logs under `O`. Do not run competing device timings
during production training. Mark interference and defer affected timings to a planned
idle interval. Bound each timed arm by T seconds and the whole run by W and B.

**Stages.** Preflight, capture, CPU parity and history checks, save and recovery,
recipient and worker comparisons, storage measurements, disposable HIP continuation,
save and reopen, summary. Use the existing stage receipts. Match code, image, source,
catalog, guest, rules, settings, input seals and checked output identities before reuse.
A repaired dependency invalidates affected stages and their dependants. Restart a
partly timed pair together. Never resume a timed trial from an already advanced copy.
Run the same command after interruption. Preflight, progress, repeats and packaging
require no operator polling or intermediate upload.

For an all-rules worker repair, the launcher supplies the original engine
commit. If the worker canary changed, require its clean original checkout for
every stage outside the worker benchmark. Record the corrected worker revision
and file digests separately. Require matching restoration, proposals, outcomes
and credit across all splits and repeats. A mismatch must leave the pair
incomplete and report the differences in the review.

**Return.** Write `summary.json` and at most one `review.zip` targeting 30 MiB or less.
Include input identities, stage status, commands and upload counts, timings, resource
peaks, comparisons, failed cases and recommendations. Preserve essential errors and
counts first. Keep full traces, archives, model and checkpoints local. If the summary
needs trimming, record omitted details with local references and digests. A failed
validation never authorizes cutover. Count setup, retry and follow-up actions explicitly.

## Live cutover is a separate decision

Only an authorized maintenance operation may select the new state. Prepare the candidate
and catch up before stopping. After the clean stop, acquire the source writer lock and
hold exclusive control of the launch selection. Read the final publication after worker
quiescence. Advance to that exact pin, verify the rebuilt state and run a single training
update, save and reopen on a disposable clone. Compare the untouched candidate with the
final source using [the continuation contract](../data-model.md#requalification-and-continuation).

Recheck the expected head, source ancestry, validation receipt, zero unresolved inputs,
free space and elapsed pause immediately before committing the selection. Select the
candidate, its writable history, retained roots, catalog and image as one launch
configuration. Preserve the previous selection durably. The existing `OEIS_RUN` path
and history overrides must still work for ordinary starts. Never promote the clone.

On a changed head, ambiguous identity, expired budget or failed check, keep the old
selection and resume it within the maintenance window. A new attempt needs a fresh
clean stop. Roll back before further learning by restoring the previous verified
selection. If the new run has advanced, preserve those saves and reconcile first.
Never discard intervening work by pointing the launcher at a stale checkpoint.

## Stopped maintenance

Planned for [FR-031–036](../spec.md#maintenance-after-the-rehearsal).
Use one pinned, resumable invocation for the compatible stages below. Return
one compact report at most. Never chain a switch or deletion to that invocation.

1. **Inspect.** Identify the clean head under exclusive control, catalog, guest,
   source and history roots, retained models, destination and scratch volumes.
   Reject a busy source, overlap or unsupported identity. Mount inputs read-only.
   Report available space, projected peak including temporary files and retained
   assets, and any missing model exports or history dependencies.
2. **Build.** Sample and project costs before committing the remaining work.
   Log phase, elapsed time, committed and total inputs, retries, throughputs,
   estimated time remaining when measurable, free space and peak allocation.
   On interruption or low space, leave a resumable incomplete destination.
   Reuse only verified compatible work. Refuse selection if the source advanced.
3. **Retrain and check.** Include the chosen training budget, progress and saved
   steps in the report. With old roots unavailable, verify replay, model scoring,
   normal start, one discovery update, save and reopen on a disposable copy.
   Keep the trained candidate unchanged by this check.
4. **Select separately.** Recheck the stopped source and candidate identities,
   approval, verification and rollback under the launch lock. Retain the source
   until a durable normal save and restart succeed on the new installation.
   For the approved stopped G84 switch, combine rollback rehearsal, older
   model inspection, live update and fresh restart in one invocation and one
   ZIP. Group active data, lineage, preserved weights and evidence under
   `~/oeis-state`. Keep the predecessor separate within `rollback/` and report
   any reviewed directory that could not be safely moved. Preserve prior
   path aliases and block ordinary starts while a selection is pending.
5. **Retire separately.** List exact paths and owned resources, dependencies,
   disposition and expected reclaimable bytes. Protect active jobs, models,
   evidence, shared resources and unresolved items. Allow earlier removal only
   of reviewed disposable tests after T213. Require explicit approval of the list,
   recheck identity and liveness, reject path substitution, and report actual
   freed bytes without counting hard links twice. Never prune globally. Record
   the compatible Git revision for old readers and historical experiment commands.
