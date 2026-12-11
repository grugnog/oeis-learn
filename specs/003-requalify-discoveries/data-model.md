# Evidence and archive data model

## Qualification and rewrite evidence

| Record | Fields and relationships |
|---|---|
| Catalog source | Catalog revision, OEIS entry, offset/domain evidence, ordered visible index/value pairs and split boundary, projection receipt, pinned original identity, and verified coverage. Store exact signed integers. A local path locates bytes and the receipt identifies them. |
| Frozen program | Legal template, ordered fitted assignment, executable bytes, literal table, guest identity and execution rules including limits. Many original rows may name the same frozen executable. A canonical template can have several distinct fitted behaviors. |
| Rewrite comparison | Original and proposed frozen programs, surviving slot map, named rules and versions in application order, comparison policy, ordered input identity, published/supplemental counts, numerical agreements, equal language errors, resource improvements, and first difference with both outcomes and its index. |
| Qualification | Selected frozen program, catalog source, qualification policy, ordered checked indices or reproducible reference, matched/executed/held-out counts, band, terminal reason, source-end evidence and eligibility. A failing pair records its index, expected integer and actual value or execution error. |
| Threshold observation | Originating program and fitted binding, index comparison operator, threshold, visible prompt identity and number of consecutive constant runs in that prompt. Emit when a program tests an index threshold and the visible targets have one or two runs. The observation is report-only. |

A comparison starts with published indices. A documented domain can supply additional distinct inputs up to 10,001. Record finite exhaustion or unknown coverage when applicable. A changed integer, changed language error, or loss of a returned value rejects the proposal. Equal language errors contribute only to error agreement. Resource exhaustion in both programs makes the comparison inconclusive. An original that exhausts resources where the candidate returns a value records an improvement. On rejection or inconclusive comparison, qualify the original. On agreement or accepted improvement, qualify the selected candidate independently. Preserve both program references for replay.

In a qualification let `m` be the number of consecutive exact matches, `v` the number of visible pairs, and `h = max(0, m − v)`. Count the first attempted failing pair in executions only. Stop at that pair. Failure to obtain the next source pair records a source error at the completed execution count. Authenticate the source to distinguish a true end at 10,001 from a cap with more pairs. Supplemental comparison inputs contribute zero qualification matches.

| Consecutive matches | Stored band | Eligibility |
|---:|---|---|
| 0–19 | No band | Audit only |
| 20–99 | `20-99` | Requires verified source end or successful cap, and `h > 0` |
| 100–999 | `100-999` | Same rule |
| 1,000–10,001 | `1000-10001` | Same rule |

Keep mismatch, invalid operation, fuel limit, memory limit, worker interruption, source-limited, unavailable source and source conflict as distinct terminal reasons. At an eligible source end or cap the executed count equals `m`. A known-wrong prefix can retain its band and a visible-only correction candidate.

## Tested signatures and proposal history

| Stage | Exact reuse identity | Reusable result |
|---|---|---|
| Fit | Template, ordered selected visible index/value pairs and all effective fitting settings, including solver mode and deterministic limits | Assignment or completed deterministic negative for that fit |
| Visible execution | Frozen ground program, ordered visible inputs and target values, execution rules and guest | Visible answers and score. Each submission retains its own cursor, origin and recipient probe. |
| Catalog qualification | Frozen executable and literals, guest, execution rules, catalog revision, entry, authenticated source including split and relevant domain metadata, and qualification policy | The checked evidence, including a reproducible first failure |
| Rewrite comparison | Both frozen programs and bindings, matched guest and limits, rewrite rule sequence and version, comparison policy and exact ordered inputs | Completed agreement, improvement or first deterministic disagreement for that pair |
| Random novelty | Recipient, visible prompt, fitting opportunity, size budget, proposal policy and reusable canonical template | Exact repeat for the independent-draw trial. Preserve the selected raw tree for fitting and subsequent edits. |

Use a bounded in-memory hash index for high-volume fits and visible executions. Enforce byte and entry budgets; oversize items can bypass memoization. When full, evict completed items and allow normal recomputation. A persistent frozen-audit lookup selects a fingerprint group and checks full, versioned identities within that group. Use an indexed 128-bit fingerprint to keep the lookup small and transactionally insert completed records. The group may contain multiple distinct identities. Concurrent writers publishing the same identity converge on a single reusable result. Validate the source needed for the cached evidence before reuse. Wall-clock interruption, missing/conflicting evidence and inconclusive outcomes stay retryable. A completed cache hit returns through the ordinary attribution and eligibility path. Track hits, misses, work avoided and records examined independently of the scientific evidence.

## Rebuild and publication

| Record | Identity and contents |
|---|---|
| Rebuild receipt | Source archive and completed generation, bundle and membership digests, pinned catalog revision, qualification and rewrite policies, selected rules, destination state and publication status |
| Input disposition | Receipt plus original discovery identity and generation. Retain origin, original program, comparison, selected program, qualification, unresolved detail or prior retry records, and optional alias/representative link. Every input has one current disposition. |
| Representative | Within each catalog revision, entry and canonical template, choose the eligible candidate with the most matched pairs, then the shortest legal target, then a stable source identity. Preserve all other input links. |
| Published generation | Checkpoint digest, sealed evidence and membership, selected representatives, input dispositions, counts by band and stopping reason, and source learning provenance |
| Trial report | Common starting checkpoint, policy and size budget, active time, fits, raw draws, repeats, redraws, cap fallbacks, distinct templates, unique verified entries and eligible bands, and structure diversity including output-affecting loops |

Pin the source receipt and checkpoint before scanning. Stage per-input dispositions durably so interruption resumes against the same receipt. Record unresolved inputs and preserve earlier attempts on retry. After all inputs have dispositions, select representatives and publish a complete destination using the generation writer and membership checks. Reopening reconstructs the eligible set from the published generation. Historical short/full rows retain their original policy, checked positions, guest, rules and seals.

Training draws entries first, then samples from a pool containing one representative per eligible canonical template in that entry. Weight its loss by `h / (h + 80)`. Reconstruct the verified donor index from the same eligible set. The checkpoint retains historical learning provenance, while restored future draws and visible-only correction parents use their respective current policies. A repeated audit, alias or resumed row creates no duplicate positive example.

## Clean active state and checkpoint continuation

Archive format 6 is the default for new training states. `clean_objects` interns the selected structure, Wasm, literals, assignment, writer target, visible prompt and qualification. A fingerprint narrows the lookup and exact value equality decides reuse. `clean_programs` binds those objects to the execution rules and guest. `clean_results` binds an entry, program, prompt and verdict. `clean_events` keeps the generation, provenance, comparison reference and attempt. The qualification includes the catalog revision, source identity, policy, positions checked and stop reason. Generation membership, evidence digests and first-solution tags remain independently verifiable. `discoveries` and `qualification_audits` are read-only projections over this representation.

The active executable is the one the comparison selected. Original fallbacks, distinct eligible bindings, partials and visible-only edit parents retain their meaning. Training and donor sampling choose eligible bindings by matched terms descending, target length ascending and canonical assignment ascending. An exact tie retains its first provenance. Current status and replay can operate with the original historical volume offline.

The sibling writeable history stores new full comparison records and the exact-key tested cache. An imported comparison can refer to its sealed source audit in the archived qualified snapshot. Historical comparisons use the recorded inputs, guest and execution limits. The history manifest also identifies the original checkpoint, the qualified rebuild, per-original dispositions and retries. These two SQLite snapshots use separate namespaces. Formats 1–5 and their evidence policies remain accessible for historical replay and requalification.

The clean baseline starts at generation 1. Its publication records `clean_source`, and its own checkpoint digest binds the new memberships. The learner keeps its model version, weights, optimizer, RNG states, valid search queues, cursor and visible edit parents. The compact export carries the same weights and identifies its new publication. Proposal-window measurement restarts at the new baseline.
