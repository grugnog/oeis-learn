# Data model — Spec 004

[Plan](plan.md) · [Operator contract](contracts/operator.md) · [Measurements](contracts/measurements.md)

These are logical records. Keep the current format-6 objects, programs, results and events
in [compact.py](../../src/oeis_learn/compact.py). Extend the rebuild journal, versioned
rewrite payload and generation receipts where the existing fields fall short. Use
the recorded compatible revision to open retired formats after the maintenance cut.

## Identity and ownership

| Record | Fields and relationships | Invariant |
| --- | --- | --- |
| Publication | Run ID, completed generation, bundle SHA-256, model version, code and catalog revisions, membership and qualification digests, conversion origin and prior publication reference | The bundle, summaries and database describe one recovery point. Record the source identity even if the destination restarts numbering at G1. |
| Original | Source run, original generation and stable original audit or legacy input ID, entry, ordered visible prompt, structure, assignment, execution rule, prior history key, chronological ordinal | Carry the earliest recoverable origin through conversions. Later admissions with the same selected program cannot replace it. |
| Bound program | Canonical writer structure, ordered assignment and rule, verified WASM, literals, guest digest and limits, target tokens including EOS | Validate type, slot count and sharing. Recreate the executable from the structure and binding. A compact program ID is local to its database. |
| Rewrite attempt | Original and proposal references, rule version, ordered enabled rules, actual trace, guard and binding scope, slot map, comparison context, coverage decision, result and prior attempt | Multiple attempts may share a comparison. Their dispositions still belong to their own origins. |
| Qualification audit | Selected program, prompt, entry, catalog, authenticated source, ordered checked indices, exact counts, held-out count, band, eligibility, end/cap flags, first failure, stop reason, optional saved prediction | One verdict per candidate and source context. An extension has a separate unpublished index and value. |
| Active example | Entry and reusable template, winning audit, preference, target, weight inputs, shared prompt, origin and stateful witness status | Only an eligible audit can supply an example or donor. The first discovery marker and the current best binding can differ. |
| Rebuild ledger | Input pin, target rules and policies, per-origin attempt and selected audit references, qualification state, comparison retry state, group and winner, stage cursor, unresolved reason | Commit batch results and cursor together. A retry appends evidence and changes one current decision. |
| Study observation | Run or fixture identity, version, workload, arm, repeat, settings, clocks, counts, costs, coverage and reason for missing data | Kept outside training. A score points to a specific supporting audit and code version. |

Use signed decimal strings for unbounded integers in reports. Preserve array order.
Use the existing canonical evidence encoding for digests. Resolve index fingerprints by
exact content as in `compact.intern`. Hash the original canonical bytes when checking
an archived history key. Reject a mismatched key even if the entry and program look right.

## Reuse boundaries

A fingerprint narrows a lookup. Confirm the complete identity, validate the result and
bind it to data actually read. Include a schema and policy version per stage. On conflict,
isolate both records, repeat the affected check and report the inconsistency. A changed
source, unverified guest, interruption or ambiguous match cannot seed a successful hit.

| Stage | Exact dependencies | Reusable output |
| --- | --- | --- |
| Fit | Structure, visible request including original indices, ordered selected positions and pairs, solver settings, build and limits | Validated binding or deterministic failure. No hidden values. |
| Single execution | Bound program and ordered literals, guest, rules, runtime semantics, fuel and memory, one signed index | Integer or deterministic language/resource outcome. A worker fault is transient. |
| Pair comparison | Both ordered sides with bindings and execution dependencies, simplifier version and ordered rules, comparison policy, authenticated input source, domain, ordered index list and published/supplemental boundary | Agreement, rejection, observed recovery or exact dual exhaustion for fallback only. |
| Catalog audit | Selected bound program and execution dependencies, entry, visible split, revision, authenticated source content, qualifying window, index order, qualification policy | Completed verdict with its exact checked prefix and stop reason. Revalidate source identity around lookup. |
| Extension | Catalog context plus next-index policy and next valid index | Saved prediction or definitive absence. Transient failure leaves the published audit intact. |

Store large shared identities once by checked reference. Distinguish stable content
identity from file path and timestamp. The single-execution cache is local to a worker,
bounded by bytes, and never supplies an entry's qualification verdict. A reusable pair
verdict is independent of the experimental rate. Rate, selection and attempt metadata
remain outside the comparison identity. A changed comparison policy invalidates reuse.

### Decision order

1. Validate the original fit and reconstruct the proposed executable. If identical,
   record identity. Preserve the original on failed preparation and record the reason.
2. Honor exact prior evidence before any rate decision. Keep new, changed, untrusted,
   regression, binding-sensitive and exposed cases mandatory. Store the reason for each.
3. Compare in order at equal limits. Count matching integers, equal errors and recovered
   integers separately. Record the first decisive difference with both outcomes and
   original index. A shared catalog error does not end comparison. A later rejection
   overrides earlier recoveries. Record actual coverage.
4. Select the proposal only on identity, successful comparison, observed improvement
   without a later failure, or a permitted experimental skip. Record `fresh`, `reused`
   or `unchecked` separately from the outcome. A skip never creates comparison evidence.
5. Qualify the selection independently. An interrupted qualification leaves the input
   unresolved. Only published exact pairs count. A verified end or cap, at least one
   held-out match and 20 or more matches are all required for eligibility. Keep bands
   20–99, 100–999 and 1,000–10,001 independent of stop reason.

| Comparison | Selection | Pending comparison | After completed qualification |
| --- | --- | --- | --- |
| Different values, changed invalid operation or lost value | Original | No | Settled fallback |
| Both hit deterministic limits at the same index | Original | No, for the same exact inputs | Settled inconclusive fallback |
| Interrupted or missing comparison input | Original | Yes | Settled fallback with retry |
| Completed agreement or improvement | Proposal | No | Settled by its own verdict |

A missing original, source conflict, missing required source or incomplete qualification
blocks complete replacement. A conclusive catalog mismatch settles an ineligible input.
Retain historic retry labels. Reclassify only from checked underlying evidence in a new
attempt. If a comparison retry changes selection, qualify the new selection and update
both affected groups before publishing a successor.

## Requalification and continuation

**Pin.** Record the immutable source publication, catalog snapshot, requested rules,
policy versions, execution dependencies, journal version and destination. Retain the
matching bundle and the history roots needed by the source. Paths can change when
the verified contents move. Keep the converted origin distinct from writable and
earlier histories. A busy database is retryable. An absent key and a corrupt record
have separate diagnostics.

**Build.** For a clean converted run, enumerate sealed predecessor originals first,
then post-conversion events in generation and source insertion order. Follow prior
conversion receipts recursively with cycle detection. Keep distinct origin keys even
when executable results coalesce. Evaluate newly applicable rules on originals. Reuse
only provably unaffected stages. Group by catalog, entry and canonical template.
Apply `qualification.preference` and `preferred` to eligible bindings in source order.
Prefer more coverage, shorter target, then stable ordered binding. An identical binding
keeps first provenance. Keep selection, eligibility and representative/alias status
separate so a fallback can win.

**Seal.** Update the unpublished compact destination in bounded batches. Retain one
current result per original and a separate chain of past attempts. Exclude retired
attempts from the active event stream. Reconcile membership, first-solve tags,
representatives, per-band counts, lineage references and unresolved/pending totals.
Compare logical records in stable origin order, independent of local row IDs or paths.
A later requalification must still be able to enumerate every original from this output.

**Advance.** Ordinary resume keeps its pin. Explicit catch-up proves continuity under
the original run and catalog through the old generation, checks parent receipts or
the full legacy prefix, then stages the next verified interval. Include retries and
changed dependencies from earlier intervals. Keep the last committed frontier until
the interval and affected groups reconcile. If the same prior publication cannot be
proved, withhold the switch. A generation number alone is insufficient.

**Continue.** Use the final stopped bundle and its matching summary. Preserve encoder,
writer, optimizer, model version, CPU and HIP random state, search and learning random
streams, cursor and decoded pages, visible and tied parents, best visible counts, queued
draw sizes, learning due flag, pending job order, transfer and probe state, fairness
counters, milestones and attribution. Carry the novelty period, history and matching
`proposal_templates`. Only restart policy-dependent admission progress from the
original fit. Preserve job identities, completed work and prior learning history.
Recompute eligible membership and weights under the target policy. If pending work
cannot be represented safely, block the switch and report the incompatible item.

## Publication and recovery

A staged generation progresses through durable dependencies, checksummed bundle,
committed membership and complete summary. Only then may it become current. Preserve
the last complete predecessor, including every required history asset. Keep optional
model export and recomputable test caches outside the critical recovery dependency set.

The optional `ordered-training/v1` view sits inside the SHA-256-checked bundle
alongside its generation, membership roots, catalog revision, admission order,
loop receipts and pending work. Compressed JSON blocks preserve the order of
first admission, with the winning rank, binding, target, prompt, origin and audit
in each slot. Keep all-event band and stop counts plus the full match and extension
sets. Version the view whenever preference, pool construction or sampling changes.
The independent `visible-parents/v1` encoding preserves integer positions and shared
candidate references for large search pools. Both encodings use the existing
weights-only loader.

The complete publication's `training_seal` binds the bundle digest to SHA-256
digests of typed, length-delimited rows in rowid order. Include guests, rules,
interned objects, programs, results, events, members, tags, evidence seals and
qualification manifests. Verify through the same pinned SQLite connection as
activation. The locked writer can carry one verified prefix per table in memory
at 16,384-row boundaries, rehashing the final partial block and appended rows.
Every restart hashes from the beginning. Rebuilds and conversions discard the
view. An absent, stale or inconsistent view requires verified archive activation.
A damaged checkpoint requires independent predecessor selection. Both reader
paths retain the membership, admission order, search, loop and novelty checks.

Validate a candidate fully before activating it, pruning future rows or dispatching
jobs. Check the actual bytes used to reconstruct the training view. Authenticate
deferred evidence before use in donor selection, stateful checks, duplicate admission
and replay. Invalidate changed or unverifiable dependencies. Rebuild from independently
verified authoritative evidence or reject the candidate. When the scope is unknown,
verify the whole generation. If validation fails, try the intact predecessor without
combining generations. Preserve the failed candidate for diagnosis. With no valid save,
report failure and leave the installation untouched.

## Maintenance records

Use existing receipts, compact tables and checkpoint fields where possible.
The stopped pass replaces the exhaustive enumeration and advance steps above
for this operation. Historical inputs keep their original policies.

| Logical field | Constraint |
| --- | --- |
| `MaintenanceInput.winner` | One stable ordinal per eligible entry and canonical template in the pinned admission order. Bind the current winning audit to its fitted program, ordered assignment, prompt, source and lineage. Reject gaps, duplicates and stale winners. |
| `MaintenanceInput.outcome` | Link each ordinal to the checked pair or identity, selection, qualification and resulting group or exclusion. Keep all origins on a merge. Advance the durable cursor only across committed outcomes. |
| `TrainingBlock.progress` | Bind the sealed winner set and fixed positive draw budget to completed draws, optimizer steps, learning RNG and the same saved learner and optimizer. Transition from ready to training to complete only at durable boundaries. An empty pool blocks training. |
| `ModelCopy.publication` | Keep run, generation, model version, checkpoint digest, catalog, code revision and verified weights identity together. Preserve separate receipts even for identical weights. An unverified or missing export cannot justify deleting the last recoverable copy. |
| `Retirement.item` | Bind each proposed action to a resolved owned path or exact container resource, identity, allocated bytes, dependencies, reason and disposition. Changed or ambiguous items stay protected. |
| `ProposalObservation.outcome` | Use the [study definitions](contracts/measurements.md#loss-of-random-variation) with operation, seed, opportunity, raw and normalized forms, parent where applicable, and fitting outcome or unknown. Offline only. |
