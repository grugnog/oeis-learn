# What occupies the disk?

The first import target is **repeated positive evidence**. In live
training the leading candidates are repeated attempt payloads and
unbounded variety accounting. Measure them separately on a mature save.
Retaining only the catalog time and verified winners would lose work and
would leave much of the import unchanged. Confirm the ranking with the
[measurement contract](contracts/measurement.md) before changing a format.

## Retention decisions

**Measure the right store.** The stopped legacy archive, the rebuilding
destination and the small new-layout replay measure different things.
Inspect event and index pages together, then separate nested occurrence
metadata, template membership and already-shared results and programs.
The original sampler took a prefix of each table. The [later position
sample](capacity.md#checked-positions-in-the-stopped-source) uses seeks
across the source and remains sensitive to gaps in row IDs.
Consecutive events can share one entry and generation,
and sorted template keys can share a period. Use stratified windows and
measure repeated subfields. Never multiply a prefix mean by the full row
count or infer a missed check from an event count. Keep private profiles
off the branch.

**Separate two growth mechanisms.** The [importer](../../src/oeis_learn/migration.py)
expands evidence in the rebuild. It copies template keys later in
pending-work transfer. Eliminating that copy cannot explain or fix a
slow publication loop. Preserve object sharing and profile the duplicate
path even if variety accounting becomes cheap.

**Bound one diagnostic.** [Run](../../src/oeis_learn/run.py) submits the
original independent draw after [observation](../../src/oeis_learn/novelty.py).
Only the distinct canonical submission total needs the unbounded key set.
Keep the bounded context sample, including its existing version in each
key. A count or digest alone cannot distinguish an old draw from a new
one. Use an independently versioned HyperLogLog estimate for new periods
or an approved transition. Seed it with the verified existing keys.
Adding an old exact total to an estimate of later draws double counts
overlap. Exact reporting remains the fallback.

As an exact control, a synthetic in-memory SQLite comparison of 100,000
ordered unique lowercase hex keys in one period used about 229 bytes per
key for the current destination table and primary index, 117 with
`WITHOUT ROWID`, 82 with binary digests too, and 45 with a shared integer
period as well. These page counts exclude the schema page. A separate
five-generation exercise checked the original membership commitment.
The alternatives still grow with unique draws. Test unsorted admission,
noncanonical keys, point checks, packing cost, restore and old exports
before adopting any exact-layout optimization. These figures describe
synthetic tables only.

### Estimator calibration

The [candidate](contracts/native.md#variety-accounting) uses 32,768
one-byte registers. A local calibration using NumPy 2.3.5 PCG64 raw
64-bit words, seeds 24000–24099, exposed bias near the switch from
linear counting to the raw estimate. Switching at a raw estimate of
2.5 times the register count passed the 3% error check in only 81 of
100 trials at 80,000 distinct inputs. Using linear counting while at
least 1,024 registers remain empty passed 100 of 100 there. Keep that
transition region in regression tests.

For a separate check, use the first eight bytes of SHA-256 over the
big-endian 32-bit seed followed by the big-endian 32-bit ordinal starting
at zero. For each seed 26000–26099, measure at 100, 1,000, 10,000,
80,000, 100,000, 110,000, 113,500, 115,000, 120,000, 131,072, 160,000
and 200,000 values. Each size passed 100 of 100 with the revised switch.
The largest error was 2.388% at 110,000. Combining successive chunks
matched a reversed pass. These are synthetic calibration results. They
exercise neither the installed writer nor legacy transition and cannot
qualify SC-010. Reserve other seeds for confirmation.

### Evidence and recovery

**Keep exact evidence.** [Publication](../../src/oeis_learn/publication.py)
counts a structure on its first published evaluation, including a
re-attestation. Use that transition on the shared structure record.
Counting dictionary rows would include historical objects loaded in
advance. Counting current winners would lose withdrawn structures.
[Admission](../../crates/oeis-core/src/discovery/admission.rs) compares
failed delivery bytes as well as their digest. Keep that guarantee
for existing receipts. The [Phase 12 decision](contracts/retention.md#failed-deliveries)
changes what future terminal no-assignment attempts retain. A digest
cannot recover an arbitrary failed input. Keep the actual inputs of
any evidence, unresolved work or policy review.

The [latest measured import](capacity.md#marginal-cost-of-another-occurrence)
is entirely positive. Its dominant costs are repeated origin, proposal,
selection, link and audit rows. A shorter diagnostic window cannot
resolve that problem. Measure one occurrence with derived links first.

**Reuse immutable history.** First consolidate inside the compact
database. Then benchmark independently replicated, sealed history against
the compact standalone backup. The extra copies and cold reads can erase
save gains. A single shared file would couple the two recent recovery
points. Protect archived dependencies and reused learners on review-only
saves as well as new training generations. See the
[lifecycle](contracts/storage.md#save-and-reclamation-experiments).

## Two observations from the stopped format-6 preview

The operator reported about 35 GiB of source data and 29,970,545 events.
These are readings from the revised preview, before Spec 009 merged.
The operator confirmed that migration never completed. The production
save remains on Spec 007 format 6. Use [matched format-6 storage](contracts/measurement.md#format-6-comparison)
for future comparisons. The pinned merged build supplies target decisions
and a timing control on safe subsets. The operator's near-month estimate
is historical context. The two readings alone cannot predict completion.

| Rebuild counter | First sample | Second sample | Change |
| --- | ---: | ---: | ---: |
| Seconds in phase | 10,012.50 | 11,907.89 | 1,895.39 |
| Events | 396,189 | 436,289 | 40,100 |
| Reusable | 363,224 | 402,842 | 39,618 |
| Pending | 32,965 | 33,447 | 482 |
| Prefix pairs | 1,996,475,693 | 2,197,343,680 | 200,867,987 |
| Working bytes | 22,586,910,136 | 24,939,197,448 | 2,352,287,312 |
| Free bytes | 890,977,656,832 | 888,625,369,088 | −2,352,287,744 |
| Publication seconds | 9,632.124 | 11,492.940 | 1,860.816 |
| Worker wait seconds | 2.181 | 2.194 | 0.013 |

- 21.16 events/s and 57.29 KiB/event over the interval. Only 1.46% of
  events had finished at the second sample. Prefix pairs sum lengths
  of compatible prefixes. Publication accounted for 98.18% of the interval.
  It includes Python preparation, serialization, hashing and queries.
  Extra proof workers alone have little opportunity here. Timers can overlap.
- [Reassessment](../../src/oeis_learn/evidence.py) grants reuse only for
  complete, eligible, authenticated agreement. 98.8% of this interval
  consisted of such re-attestations. They need not be distinct discoveries.
  The other 482 were pending. Neither group is a set of visible non-matches.
- [Progress](../../src/oeis_learn/migration_io.py) sums logical sizes of
  `current.sqlite*` including sidecars. At a constant marginal rate the
  working files alone would reach **1.60 TiB**. This stress case excludes
  later index construction, staging, copies, recovery and restore. It
  is unsuitable as a final size, ETA or live training growth estimate.
- At the second sample, 888,625,369,088 free bytes divided by 29,534,256
  remaining events leaves **29.38 KiB/event** before any additional
  copies or reserve. Even a 75% saving on a single component may fail
  the whole-device test. Recompute from the actual starting point.
  Never assume an unsealed old preview can continue.

### How small must the replacement be?

For a **fresh** preview, suppose the same 888,625,369,088 bytes are free,
reserve 10% and allow 35 GiB for an extra rollback copy. That leaves
709.8 GiB for everything else. If the only remaining cost were equally sized
images of the 29,970,545 events, these would be optimistic upper limits.

| Images present at the same time | Maximum GiB per image | Maximum KiB per event per image |
| ---: | ---: | ---: |
| 1 | 709.8 | 24.83 |
| 2 | 354.9 | 12.42 |
| 3 | 236.6 | 8.28 |
| 4 | 177.5 | 6.21 |

Three images can arise from a retained stage, working copy and first backup.
Restore can require additional scratch. Subtract all other assets, journals,
sorts and growth before setting a real budget. The reported 35 GiB may
exclude other rollback assets. Use actual per-device peaks to decide whether
to shrink rows further or reduce simultaneous copies. The prior interval
included transient bytes, so these ceilings cannot establish a reduction
factor for the final database.

## Isolating one repeated field

[The layout experiment](https://github.com/grugnog/oeis-learn/blob/76d89fb978bcb17f6697cbdec8c919e954a21fac/specs/010-reduce-discovery-storage/probe.py) used Python 3.12 and SQLite 3.55.0. It wrote
256 events with 5,000 signed decimal index strings each in separate
in-memory databases. Each variant reads all 256 occurrences in order and
checks byte equality. The shared case uses 0 through 4,999. The unique case
varies the negative start, includes gaps and ends beyond 64 bits.

The four historical probes here ran on synthetic data or committed timings.
To reproduce them, extract the original scripts and their CSV in a private
directory. Use Python 3.12 or later and the standard library.

```bash
scratch=$(mktemp -d)
git archive 76d89fb978bcb17f6697cbdec8c919e954a21fac \
  specs/010-reduce-discovery-storage specs/009-migrate-coordinator-to-rust/phase-9-pairs.csv |
  tar -x -C "$scratch"
for probe in probe wasm_probe step_probe timing_probe; do
  python3 "$scratch/specs/010-reduce-discovery-storage/$probe.py"
done
```

| Inputs | Inline bytes | Dictionary + occurrence bytes | Dictionary + level-1 zlib bytes |
| --- | ---: | ---: | ---: |
| Same index list | 8,749,056 | 49,152 | 24,576 |
| All lists distinct | 8,749,056 | 8,769,536 | 3,174,400 |

One repeated list is 33,891 bytes before page overhead. This measures
`page_count × page_size` including schema, a unique digest index in the
dictionary cases and one reference per event. It isolates the index list.
It excludes other evidence, WAL, fsync, secondary production indexes,
lookup latency and recovery. Neither the length distribution nor reuse
ratio is known for the real archive. Measure both. Sharing can cost space
on unique data. The probe makes **no performance claim**.

## Binary WASM and load cost

[wasm_probe.py](https://github.com/grugnog/oeis-learn/blob/76d89fb978bcb17f6697cbdec8c919e954a21fac/specs/010-reduce-discovery-storage/wasm_probe.py) stores 4,096 attempt IDs referring to 64
small valid WASM modules. Each exports a function returning a different
integer. Every pass materializes the same ordered array of IDs and exact
module bytes. One warm-up precedes 12 alternating passes in separate
in-memory SQLite 3.55.0 databases. Two local runs used Python 3.12 and
4 KiB pages, including schema and a unique module constraint in the shared
case. Each time is the median process CPU for all 4,096 reads.

| Representation | Bytes | Run 1 | Run 2 |
| --- | ---: | ---: | ---: |
| Integer array in JSON per attempt | 393,216 | 15.571 ms | 14.539 ms |
| Binary BLOB per attempt | 184,320 | 1.435 ms | 1.480 ms |
| Binary BLOB per program, integer reference per attempt and one join | 53,248 | 1.696 ms | 1.422 ms |

The shared form saved 86.5% of this synthetic field and read faster than
JSON. The ordering of the two binary variants reversed. Benchmark both
on real data, especially for small unique values.
The probe measures a Python scan to bytes, including JSON decoding. It excludes
hashes, real program metadata, cold I/O, compilation, training, write costs
and native migration. Production already shares some evaluation data.
Do not extrapolate these ratios to the full archive. The [native design](contracts/native.md)
uses one batched lookup of distinct IDs for pages and avoids fetching code
during metadata scans.

## Decisions and alternatives

### 1. Use exact catalog coverage for visible screening

[Range matching](../../crates/oeis-core/src/matching/ranges.rs) returns
survivors and aggregate counts. [Evaluation](../../crates/oeis-core/src/matching/evaluation.rs)
already caches complete visible results, including empty sets, under
restricted conditions. Origin scores still need their own work.
[Work retirement](../../crates/oeis-core/src/discovery/work.sql) clears
temporary pages and gaps. The current design avoids a negative row per
excluded entry.

Use the pinned catalog manifest, visible projection and exact semantics
to identify a completed screen. Store survivors in a compact ordered form,
including an explicit empty result when retained. Retain gaps and active
cursors separately. A timestamp or catalog label cannot detect an edited
input or indicate that a run reached the end. A list of verified winners
cannot distinguish visible exclusion from a survivor that failed a hidden
check. Keep the latter's evidence. Start with the existing bounded cache.
Test durable reuse only if cross-restart hits repay its disk and CPU cost.

### 2. Keep the old archive compact across conversion

[DirectReader](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/src/oeis_learn/format6.py) verifies compact source
objects. [Migration](../../src/oeis_learn/migration.py) expands WASM into
integer lists, resolves history and carries the old qualification including
`checked_indices` into `historical_audits.data`. Publication can also emit
selection history, proposal, evaluation, verdict and link rows. The
`original_ref` optimization shares some originals on later activations.
It does not deduplicate every legacy record. Current [qualification
tests](../../tests/test_tiered_qualification.py) guard against copying
these index arrays into ordinary live receipts.

Map authenticated source IDs to immutable objects. Preserve canonical bytes,
history and recipient-specific facts. Use compact layouts for common exact
runs only when lossless. Keep point lookups and ordering indexed. Compare
this to inline storage and selectively compressed cold fields. Keeping a
path into OLD would tie every future recovery to a mutable external tree.

The current [audit writer](../../src/oeis_learn/migration_io.py) already
batches up to 64 rows subject to byte and variable limits. Some indexes
are deferred. Duplicate publication flushes the batch and can revisit
[band aggregates](../../src/oeis_learn/qualification.py). Measure repeated
support for the same entry at increasing fan-out and query plans before
attributing the slowdown. Test ordered bulk lookup, streaming hashes and
transactional summaries with exact before/after transitions. Dropping
uniqueness checks or reducing intermediate changes to a final total
would invalidate replay.

### 3. Factor live attempts and preserve query performance

[Admission](../../crates/oeis-core/src/discovery/admission.rs) stores
a receipt per run/cursor and also compressed payloads for failed fits.
[Publication schema](../../src/oeis_learn/compact.py) keeps a binding
per evaluation, full proposal data and origin summary per fit, source per
entry and verdict per settled evaluation/entry. Repeated attempts can
therefore grow storage even for an empty screen. Membership and support
already avoid materializing many repeated links. In a [prior run](../008-expand-program-discovery/convergence.md)
200 attempts across 64 recipients needed 128 membership events despite
12,736 repeat links. Preserve this property on re-import as well.

Intern repeated executable, prompt, rewrite, origin and decision components
before testing compression. Preserve individual admission and learning
receipts. Maintain indexed projections for [review](../../crates/oeis-core/src/discovery/review.rs),
[donors](../../crates/oeis-core/src/discovery/learning.rs),
[membership](../../crates/oeis-core/src/discovery/membership.rs) and
[quarantine](../../src/oeis_learn/rewrite_failures.py). Keep cursor order
explicit through any rewrite. Whole-blob compression is risky.

- [Spec 008](../008-expand-program-discovery/results.md) tested 1,024
  proposals. Inline, interned and compressed cases took 5.20, 3.37 and
  1.81 MB, but write/read times were 122/195, 133/313 and 182/208 ms.
- [Spec 009](../009-migrate-coordinator-to-rust/results.md) grouped
  learning receipts. Its smaller format cost roughly 5–7× append CPU
  and 17–25× lookup time. Leave hot step receipts individually accessible.
- [Selected coordinator](../009-migrate-coordinator-to-rust/phase-9.md)
  reduced state by 15.46% on its mixed fixture while increasing restore
  time by 25.29% and routine save time by 5.87%. Use that selected
  implementation on merged main as the new reference. Time each phase.

### 4. Reduce the working set before changing recovery

[RecoveryPoints](../../src/oeis_learn/state.py) freezes the writer, backs
up the work image and commits a paired marker before retirement. With
distinct similarly sized images, live work plus two recent backups can
occupy about three images, temporarily four during save. [Older images](../../src/oeis_learn/checkpoint_pages.py)
already share compressed 64 KiB ranges. At save five the earlier small
fixture saved 44.4% on historical work images. Learner, current work,
temporary restore and other files were outside that comparison.

First shrink what is copied. Then evaluate immutable history outside the
mutable image, with independently verified recovery copies. Only test
incremental image construction if backups still dominate. Avoid parent
chains and unverified changed-page guesses. Account separately for models,
prompts, requests, history, logs, retired files, free pages and rebuildable
stores. The [tested cache](../../src/oeis_learn/tested.py) defaults to
256 MiB of logical durable payload. [Execution pages](../../src/oeis_learn/evaluation.py)
target 128 MiB with pinned overage possible. Neither is a physical disk cap.
No automatic expiry of evidence or weakening of pending-work guarantees.

## Research for the performance review

### Separate storage gains from changes in useful throughput

[Replaying the earlier paired data](https://github.com/grugnog/oeis-learn/blob/76d89fb978bcb17f6697cbdec8c919e954a21fac/specs/010-reduce-discovery-storage/timing_probe.py) exercises the proposed
scalar estimator against the [Spec 009 CSV](../009-migrate-coordinator-to-rust/phase-9-pairs.csv).
It also checks a tie, a 6% delay, missing and duplicate arms, a changed
membership root and a non-finite time. Ratios below divide the second arm's
metric by the reference metric within each pair, regardless of run order.
The two order columns are medians. The upper bound comes from 10,000
order-stratified bootstrap draws on log ratios.

| Historical comparison | Pairs | Ratio of geometric means | Reference first | Other arm first | One-sided upper 95% |
| --- | ---: | ---: | ---: | ---: | ---: |
| Same build, elapsed | 6 | 0.9888 | 1.0354 | 1.1051 | 1.0921 |
| Optimized build, elapsed | 10 | 0.8448 | 0.8468 | 0.8467 | 0.8724 |
| Optimized build, routine save | 10 | 0.9607 | 1.0631 | 1.0542 | 1.0655 |
| Optimized build, restore | 10 | 1.2606 | 1.2383 | 1.2921 | 1.3306 |

**Decision** Calibrate reference against reference before attempting to
resolve a 3% change. Compare both run orders and late windows. Measure load
tails, save and restore separately. In the same-build trial an apparent
1.1% saving still allowed a 9.2% slowdown at the upper bound. An overall
elapsed-time win also coexisted with slower restores. A pooled average or
absence of a significant difference cannot settle these questions.

The [previous study](../009-migrate-coordinator-to-rust/phase-9.md) used
different selection criteria and reported a paired median. This check uses
the new estimator for illustration. The CSV lacks the raw tail samples,
full work manifests and current-release measurements needed for adoption.
No historical row establishes the performance of Spec 010.

### Keep one learning boundary per covered history

[Learning history](../../crates/oeis-core/src/discovery/history.rs) writes
the same snapshot and epoch with every step and verifies both against
the boundary. [step_probe.py](https://github.com/grugnog/oeis-learn/blob/76d89fb978bcb17f6697cbdec8c919e954a21fac/specs/010-reduce-discovery-storage/step_probe.py) keeps individual receipts and
moves just these fields to a single header. It reconstructs every column
of 65,536 two-draw steps, including the same 8-byte support IDs, and checks
4,096 seeded point reads. Each run uses one warm-up and eight alternating
rounds, private in-memory SQLite 3.55.0 databases, and 4 KiB pages.

| Synthetic step table | Bytes | Median insert CPU, runs 1 / 2 | Median point-read CPU, runs 1 / 2 |
| --- | ---: | ---: | ---: |
| Repeated boundary | 6,995,968 | 62.762 / 76.303 ms | 15.330 / 18.719 ms |
| One header | 2,449,408 | 56.356 / 68.163 ms | 13.676 / 19.496 ms |

**Decision** Try the header on the real learning path. The reduction was
65.0% of this table. Read timings reversed between runs. These synthetic
writes used a single transaction and precomputed input tuples. They
exclude support lookups, model updates, digest checks, journals, backups
and fsync. Keep direct step access. The earlier grouped compression trial
made reads expensive. The existing step chain covers snapshot, epoch and
raw ordered support references, so renumbering references during a repack
can invalidate history even if the displayed verdicts look identical.

### Avoid work that grows with unrelated history

| Observation | Decision and alternative considered | Discriminating test |
| --- | --- | --- |
| [Current activation](../../src/oeis_learn/migration.py) calls `_pending` after rebuilding and indexing. It also mutates pending state. | Add a pure early check of definitely blocking requests, active reviews and queued work. Keep the authoritative later check for prompt compatibility and races. Avoid using the mutating transfer routine as a preflight. | Known blocker yields a reason before any rebuild or stage allocation. Changing the inbox after a clean check still stops apply. A storage-only conversion preserves the queue. |
| [Active audit scan](../../src/oeis_learn/migration.py) requests all old rows including payload. [Rust result collection](../../crates/oeis-core/src/discovery/store.rs) can spool the rest of a query after about 1 MiB to a temporary database before returning. | Stream the pinned immutable history by stable ordinal with row and byte limits. Retain snapshot collection for mutable cursors where Python may issue writes. A smaller fetch from an already materialized result cannot remove this cost. | Scale source by 10×, record first-row delay, temporary-device use, open unlinked bytes, time and exact export. |
| [Review ordering](../../crates/oeis-core/src/discovery/review.rs) compares maximum rank to the last row ID for a full cut. Sparse ordinals or partial cuts can rerun ranking for each page. | Bind cached order to the verified cut, mode, count and ranking rules. Exclude reusable events **before** ranking the qualification queue. Compare a bounded per-cut order with repeated sorting. | Seek 1, 10 and 100 pages on skewed sparse ordinals. Check rank order and restart, count full sorts, writes and peak scratch. |
| [Donor lookup](../../crates/oeis-core/src/discovery/learning.rs) builds the entry's projection to locate one structure. [Membership](../../crates/oeis-core/src/discovery/membership.rs) can restrict verification to verdict IDs. | Resolve the current entry and structure first, then verify just the relevant verdicts and their support. Preserve narrow metadata reads through [listing](../../src/oeis_learn/listing.py) and batch the per-evaluation queries in [related](../../src/oeis_learn/related.py). | Hold the requested program fixed with 1, 100 and 10,000 alternatives for that same entry. Check first supplier, revocations, stale generations, output order and p95. |
| [Save rotation and opening](../../src/oeis_learn/state.py) can verify multiple images. Step verification walks prior receipts. | Measure full verification per image before trying bounded batched resolution or authenticated reuse of immutable history. Retain independent verification of each pair. | Hold new work constant, grow prior history, corrupt an older step and its support independently. Compare full and optimized verification including the cold open. |

These are candidates for isolated experiments. Their relative contribution
on the workstation remains unmeasured.
