# Logical records and invariants

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

These names describe logical records. Physical layouts compete under the
[measurement contract](contracts/measurement.md). Reconstruct every original
field, including absent versus null, decimal strings and ordered arrays.
Keep public identities stable across storage changes. Optional samples
are outside the authoritative record. New terminal failure receipts
commit to the delivery without promising reconstruction of raw inputs.
Ordinary compaction never discards a recorded fact. Only a separately
approved variety transition may change the precision of a statistic.
References are local to a verified store. Index and cache contents are
never authority for proof.

## Capacity

| Field | Invariant |
| --- | --- |
| `Capacity.scope` | Identify run, build, storage and policy versions, devices, measured phase, time window, inputs, sample strata, counts and excluded data. |
| `Capacity.bytes` | Per device and phase, record logical, allocated, reclaimable, reserved, temporary, retained and extra peak bytes with bounds and confidence limitations. Unknown remains explicit. |
| `Capacity.import` | Pin the format-6 occurrence range and dependencies, the layout and the matching empty images. Keep D6, D10, the evidence and bound for E, both [ratios](contracts/measurement.md#format-6-comparison) and raw totals. Record elapsed hours by phase, forecast ranges and observed peak through the next save separately. |
| `Capacity.work` | Record attempts by fit and origin, unique evaluations, screens, recipients resolved or reused, pending work, pairs, updates, saves, active and wall time. Use consistent start and end cuts. |
| `Capacity.horizon` | Report immediate conversion, next save and continued training separately. Record duration, observed growth, overhead at rotation, reserve, first limiting volume and uncertainty. An unsupported forecast stays unknown. |
| `Capacity.blockers` | Give the requested operation, definite early blockers and checks deferred to authenticated inputs. Queue drain requirements apply to policy activation. Compaction within Spec 010 must carry that work unchanged. |

## Object

| Field | Invariant |
| --- | --- |
| `Object.identity` | Domain, schema version, canonical length and digest over exact logical content. A duplicate must resolve identically. Conflicting content, type or length fails closed. Map a source ID only after authenticating its owner and scope. |
| `Object.payload` | Versioned lossless representation, decoded length, checksum and bounded reader. Support raw bytes, shared values and optional compression. Preserve originals, WASM bytes, assignments, rules, prompts, targets, histories and retries. |
| `Object.layout` | Exact checked index strings in original order. For canonical contiguous positions compare inline signed start and count with a reference to the same exact layout. Use original strings for gaps, extremes or unsupported runs. Never assume zero start, fixed width or the current catalog. Match original canonical bytes and digest on expansion. |
| `Object.shape` | Exact structure identity and first published use per epoch. Count once on publishing the first evaluation, including re-attestation. Loading history, repeated bindings and withdrawal cannot add or subtract a first use. Rebuild independently from all published evaluations. |

Use one immutable object per identical value selected for sharing. Map local
integer IDs to objects with indexed uniqueness. Process oversized values in
bounded pieces. A declared size never authorizes an unbounded allocation.
Eviction of a decoded value discards its trust state. Revalidate contextual
claims such as prompt, revision, source and policy on reuse.

## Variety

| Field | Invariant |
| --- | --- |
| `Variety.context` | Keep the original normalization version, pre-fit context bytes, bounded repeat sample and counters. Feed the identical original draw to fitting. No diagnostic read may change RNG, selection, assignment, attribution or credit. |
| `Variety.method` | Separate method version, period, deterministic key encoding, precision, rounding and update rules. Exact saves keep their original membership and commitment. In estimated mode retain bounded registers, count estimate and accuracy description. The committed estimator state and metadata together meet SC-010. No growing set of per-draw keys for this metric. |
| `Variety.transition` | For an approved exact-to-estimated change retain the original period, generation, verified distinct total, original exact keys and membership commitment. Bind source, target method, result state and change report to stage approval and recovery. Include only that period through the committed cut. An initialized new period has no inherited members. |
| `Variety.report` | Scope, method version, estimate flag, value, validation limits and optional exact value at transition. Keep historical exact values distinct. Never silently place an estimate in an exact field. Reports and checkpoints agree at the same cut. |

Exact → verified staged estimate → approved estimated period. Reopening
or compaction preserves the method. Reprocessing an estimated period
preserves the exact register state. Missing, malformed or altered state
blocks activation or selects a valid fallback. Recover exact historical
reporting from the producing save. An estimate cannot recreate membership.

## Screen

| Field | Invariant |
| --- | --- |
| `Screen.key` | Frozen runnable program and binding, guest, execution semantics, fuel and allowance, matching rules, policy and epoch, authenticated catalog snapshot, ordered visible projection, split and exact domain identity. A time or revision string alone is insufficient. |
| `Screen.coverage` | Domain size, completed portion, terminal flag, excluded totals by reason, outstanding pages, gaps, cursors, retry tiers and owners. Certify a complete visible set only when every domain member is classified and no visible gap remains. |
| `Screen.survivors` | Exact visible hits including an explicit empty set, tied to the pinned ordering and emitted in the original stable order. No per-entry row for a routine visible miss. No hidden data in this projection. |

**State transitions** Unseen → scanning → complete, or scanning → suspended →
scanning. Only a completed matching key supports inference by set difference.
For example, with domain A, B, C, hits B and unknown C, A may have been
rejected by the scan but an incomplete cache cannot answer by complement.
If C subsequently fails visibly, the now-complete set B implies visible
misses for A and C. If B later fails verification, its visible hit and failed
verdict both remain true. A missing, corrupt or evicted cache entry causes a
fresh screen. A damaged authoritative record blocks restore or uses a valid
predecessor. Never invent a completed screen from old verdicts. A screen
alone neither settles an origin nor completes recipient checks.

## Attempt

| Field | Invariant |
| --- | --- |
| `Attempt.delivery` | One authenticated run/cursor, stable ID, outcome, ordering and versioned commitment. Compare compressed bytes and digest for old failures. For a new terminal no-assignment receipt bind codec, encoded length and delivery digest. Preserve all active retry inputs. Identical redelivery adds nothing, changed delivery fails. See [failed deliveries](contracts/retention.md#failed-deliveries). |
| `Attempt.order` | Immutable insertion ordinal and generation per receipt. For fitted attempts retain model version, RNG reference, origin, solver, tags and visible score including match mask and errors after the first mismatch. Preserve independent attempts sharing a program, including zero-hit outcomes. |
| `Attempt.lineage` | Original, proposed and selected bindings, rewrite version, trace, disposition and scopes, comparison owner, donor, optional history overlay and missing-original state. Keep separate reasons and permissions. |
| `Attempt.evaluation` | Link successful fits to the evaluation identity shared across origins. Track failed fits and solver handoffs separately. Retain all per-origin receipts and pending scores, including on screen reuse. |

Keep any failed input referenced by a review or active owner, irrespective
of sampling. The existing delivery digest covers compressed canonical
bytes. Preserve the old verifier for old attempts. New digest domains must declare their encoding.
An indexed projection must reproduce solver, origin, rewrite dependencies,
selection and supplier order without a full decode during routine queries.

## Occurrence

| Field | Invariant |
| --- | --- |
| `Occurrence.order` | Stable source event ID, explicit monotone ordinal, generation, epoch, recipient, historical representative and predecessor. Retain original order and review watermarks across rebuilds. |
| `Occurrence.evidence` | References to the authenticated original, prompt, source identity, policy, layout, previous qualification, selection history, comparison owner and any overlay. Preserve unavailable and revoked states explicitly. Keep the original format-6 finding intact even if the target policy requires further work or withdraws credit. |
| `Occurrence.decision` | Reuse status and reason, compatible prefix, coverage count and digest, next checkpoint, retries, obligations, repair and attestation links. Store searchable fields without duplicating nested originals. |

Many occurrences may reference one object. Preserve provenance and cardinality
even for identical values. Factor shared evaluation-to-origin and evaluation-to-
recipient sets on activation only with a deterministic expansion order and
explicit exceptions for re-attestations, revocations and conflicts. Preserve
each logical event in export, counts and roots.

## Verdict

| Field | Invariant |
| --- | --- |
| `Verdict.identity` | One settled record per evaluation and entry under fixed source, split and qualification policy. Preserve alternate evidence, digest conflicts and supplements. Each unresolved check remains a separate owned obligation. |
| `Verdict.check` | Exact executed positions or authenticated reconstruction, source and pair digests, matched and held-out counts, first failure or unresolved position, reason, source end, retries, sparse state, eligibility and weight. Ineligible survivors stay reviewable. |
| `Verdict.support` | Ordered proposal links, supplier preference, membership and withdrawal events, review cursor, independent support, band transitions and generation changes. Preserve first offers, sampling, use, step history and credit exactly once. |

A settled verdict is immutable. Withdrawal changes support through an event.
Quarantine restores originals and queues required repairs. A complete verified
end, at least 20 consecutive published pairs and one held-out pair are necessary
for credit. A limited source, old cap, interrupted execution or unresolved
extension cannot satisfy this test. Only the visible projection reaches edits.

## Step

| Field | Invariant |
| --- | --- |
| `Step.boundary` | One authenticated snapshot and epoch per covered history. No step may refer across that boundary. Preserve the old baseline and the first and last covered step. |
| `Step.receipt` | Preserve step, input and output versions, generation, ordered draw sizes and the exact 8-byte support IDs in their original order. Reconstruct each logical row before extending the original chain. Never synthesize missing early steps. |

## ReviewOrder

| Field | Invariant |
| --- | --- |
| `ReviewOrder.cut` | Snapshot, epoch, immutable source root, exclusive start, inclusive end, count, ranking version and mode must match before reusing a rank. An ordinal gap is valid. |
| `ReviewOrder.page` | Retain the position-to-event mapping and cursor separately for all and qualification-only reviews. Rebuild a missing derived order from the verified cut. No reusable event consumes a turn in qualification-only mode. |

## Stage

| Field | Invariant |
| --- | --- |
| `Stage.pins` | Domain version, operation, source format, receipt, frozen dependency inventory, builds, destination, policy, current and predecessor catalog inventories and originals, inbox, options and storage layout. Direct import requires a format-6 publication. Revalidate on resume and apply. |
| `Stage.chunk` | Phase, source key and ordinal range, durable high-water mark, append eligibility, dependency state, counts, byte totals, object references and logical digest. Commit atomically with the corresponding rows and the inventory of any durable external segments. Checkpoints occur at deterministic safe boundaries. |
| `Stage.seal` | Complete ordered logical roots and immutable file manifest including sizes and hashes, bound to pins, operator report and approval domain. Exclude rate samples and incidental timing. Only a verified complete stage can be installed. |

**State transitions** Private → building → indexed → reconciled → restore-tested
→ sealed → approved → installed. Only verified incomplete new stages can resume.
Interruption during installation follows the existing destination retry protocol.
See [storage contract](contracts/storage.md).

## Recovery

| Field | Invariant |
| --- | --- |
| `Recovery.pair` | Generation, parent identity, policy, frozen work image digest, logical evidence, membership and learning roots, learner and optimizer, RNG, model version, search, pending checks, leases, delivery, repair, review and step coverage. |
| `Recovery.assets` | Versioned transitive file inventory, ordered ranges and hashes where applicable, independent verified copies for the two latest complete pairs and durable reader pins. Preserve historic roots and export dependencies. |
| `Recovery.commit` | Publish a synced marker only after all referenced bytes are durable. Retire only after verification and atomic publication. An unreadable marker, object or inventory cannot authorize deletion. |

## Retention

| Field | Invariant |
| --- | --- |
| `Retention.location` | A stable logical ID resolves via a verified inventory to kind, codec, length, digest and ordered segments. For external files include schema, ordinal bounds and row-group locations in the verified cut. Distinguish active work, sealed evidence, replicas, diagnostics, disposable cache and scratch. Never infer authority from a path or age. |
| `Retention.replicas` | Each recent pair has a complete independently readable copy of every dependency, including reused learner bytes and any required failed payloads. No shared failure of one stored component can invalidate both. Preserve reachability of earlier generations and readers. |
| `Retention.retirement` | A durable cut binds outcomes, outstanding owners and pins. Under exclusive inventory access recheck reachability from all saves, readers, stages, exports and running work before retirement. A missing, corrupt or stale inventory defers deletion. Repeating cleanup is idempotent. |
| `Retention.accounting` | Per class and device record before and after allocation, referenced and replicated bytes, new writes, reclaimed versus reusable space, over-budget pinned bytes, deferred work and observed recomputation. Include maintenance through durable cleanup and the next cold read. |

Active → settled and verified → sealed and referenced. Release operational
scratch only after durable settlement or transfer of every obligation.
Optional samples expire independently. A failed qualification is evidence.
An incomplete screen cannot be retired as a miss.

Every retained generation remains reconstructible without walking a
chain of mutable parents. Same-policy compaction preserves exact chronological
state. Policy activation deliberately creates a new epoch after reassessment.

## Diagnostic

| Field | Invariant |
| --- | --- |
| `Diagnostic.totals` | Once per committed event, retain exact counts by generation and bounded categories, with defined units, denominators and an unknown category. Distinguish attempts, fits, checks, retries, errors and dropped observations. Sampling cannot feed scientific counters. |
| `Diagnostic.window` | Per invocation, a nonnegative integer number of hours, default 24. Zero disables capture. Record UTC expiry at capture. A restart cannot renew the deadline or reset the hourly budget. |
| `Diagnostic.sample` | Optional allowlisted visible context only, outside the authoritative state. Apply the [shared hourly byte budget](contracts/retention.md#optional-runtime-capture), expose omissions and drop expired samples. No dependencies, training RNG or eligibility decisions. |

## Comparison

| Field | Invariant |
| --- | --- |
| `Comparison.source` | Distinguish original format-6 facts, independent target decisions and matched live controls. Bind both import layouts to the same authenticated cut, ordered occurrences and target catalog. Reject an expanded intermediate as an input or storage denominator. |
| `Comparison.design` | Freeze workload and starting-state identity, host, builds, settings, units, repetition count, required metrics and margins before candidate timing. Identify pair, arm and actual order uniquely. |
| `Comparison.work` | Keep each run's inputs, offered and completed work, queue balance, outcomes, learning steps, save identities, maintenance and final reconciliation. Record mismatches before computing ratios. |
| `Comparison.samples` | Preserve raw positive monotonic durations per operation, wall and CPU clocks, counter deltas and cache state with their parent run. Missing, reset or non-finite values cannot be treated as zero. A measured zero completion count remains visible. |
| `Comparison.decision` | Per workload and metric retain direction, paired estimate, order medians, confidence bound, sample size, exclusions and disposition from the [decision rules](contracts/measurement.md#decision-rules). No pooling across machines or workload classes. |

The sequence is design locked → calibrated → collected → reconciled →
evaluated. An invalid comparison is held with an explanation. A semantic
discrepancy rejects the change even if its measured time improves.

## Periodic checkpoint states

| State | Owner and visible result |
| --- | --- |
| Capturing | The writer freezes one generation and pairs its learner, work, roots, evidence, clocks and pending work. |
| Pending | A private authorization binds those bytes, including the compact input digests for any deferred evidence root. Training may advance against the captured generation. Status and readers still see the last published generation. |
| Verified | The worker returns file dependencies and independent logical checks. Only the coordinator finishes the learner probe, resolves the authenticated evidence digest and rechecks the exact capture, parent and dependencies. |
| Published | A single marker rename and directory sync advance recovery. Only now may cleanup retire an older complete image under an exclusive pin. |
| Failed or interrupted | Before the rename, the candidate has no authority. Stop on failure and resume from a verified publication. After a rename, recovery examines the durable inventory even if acknowledgement failed. |

A pending capture has no restart path of its own. There is no second
writer, extra recoverable generation, new on-disk format or replay of
speculative work. An interruption can cost the interval since the last
complete checkpoint, including any training during verification.
