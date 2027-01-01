# Rust migration and efficient loading

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](../quickstart.md#current-command-map)
> and [results and outstanding evidence](../results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

## Boundary

Move the data-intensive migration loop into the existing Rust extension.
Keep the operator interface, file coordination and Torch bundle handling in
Python. The proposed path is a **batch engine**, with no Python object,
serialization round trip or language callback per event in the final hot loop.
The [reference implementation](../../../src/oeis_learn/migration.py) remains
a differential control on bounded copies of the same format-6 input.
Keep the producing reader separately for original evidence and rollback.

| Owner | Proposed responsibilities |
| --- | --- |
| Python control | Parse paths and policy, acquire stopped locks, check identities, load model and optimizer with existing Torch protections, supply immutable catalog and configuration, handle progress, pause and signals, approve, install, run independent restore and report. |
| Rust reader | Open pinned standalone source and lineage read-only, validate event order, assets, receipts and membership, map compact object IDs, fetch bounded pages and authenticate resolved bytes. |
| Rust checks | Validate frozen execution and source coverage, apply the same reuse rules, prepare detached proofs and pending or quarantine decisions. Enforce work, memory and cancellation limits. |
| Rust owner | Resolve IDs, write ordered events, support, evidence, obligations and chunk state atomically, maintain counts, build secondary indexes and reconcile roots. Return small phase reports. |

Use `crates/oeis-core/src/discovery/migration/` for the new engine and
`discovery/objects.rs` for the common resolver. Reuse the [store's ownership
checks](../../../crates/oeis-core/src/discovery/store.rs), [frozen identity
validation](../../../crates/oeis-core/src/identity.rs), [evidence verification](../../../crates/oeis-core/src/discovery/evidence.rs)
and [ordered publication](../../../crates/oeis-core/src/discovery/publication.rs).
Extract reusable Rust internals from PyO3 wrappers where necessary. The sole
owner thread calls the store. No live SQLite handle crosses a process boundary.

Expose an opaque migration session with open, bounded advance, finish and
cancel operations. Bind the session to immutable pins and the writer thread.
A call to advance releases the GIL, takes row and byte budgets, commits at
most one safe chunk, and returns counters, timing, current phase and durable
cursor. Idle Python can process signals between calls. A failure names the
phase, logical ordinal and cause, rolls back the uncommitted chunk and never
silently changes engine. Include the engine/version in stage identity.

Transfer ownership of each SQLite file explicitly. Use the bundled native
reader for the entire archive path once selected, including verification.
If an interim prototype uses Python for preflight, close all Python SQLite
connections to that file before the native open, retain the producer lock
and revalidate the file identity. Preserve the standalone, symlink, journal
and WAL checks in [archive_reader.py](../../../src/oeis_learn/archive_reader.py).
Use a separate process for the Python oracle. Keep mutable destination access
in the existing native store, including any compatibility SQL.

## Frozen analytical reads

Run optional DuckDB queries in an isolated process on a verified snapshot.
Use a pinned, locally available SQLite extension, attach the closed
database with `(TYPE SQLITE, READ_ONLY)` and give `read_parquet` the exact
file list from that cut's committed inventory. Skip the hybrid query on
the SQLite-only arm. No extension download or live attachment is needed.
Join by the verified store and stable occurrence keys. Check cardinality
before aggregating by generation, policy or coverage. Exercise repeated
recipients and revisions to catch accidental multiplication. Compare
counts, missing values and exact totals to the application reader.
Keep the same restrictions on withheld evidence. Report unavailable
tools or disagreements separately. The normal resolver must handle
point reads, verification and restart without a query engine.

## Candidate relational layout

Use narrow local integer primary and foreign keys on high-volume joins.
Keep stable public IDs once at their identity boundary. Store digests as
fixed-size binary values with exact old text rendering on export. Compare
index footprint, fan-out and page reads to the current schema. Limit the
number of joins on hot queries with measured projections. The table names
below describe possible replacements for the current physical representation.

| Relation | Stored once | References and high-value access |
| --- | --- | --- |
| `module`, `guest` | Exact raw bytes as BLOBs, kind, byte length and content digest. | Unique by kind and digest with exact byte comparison on a hit. Index digests, avoid indexing long code. |
| `rule_set`, `shape` | Rule bytes and guest ID, structure and validated target tokens respectively. | Lookup by public identity. Preserve ABI, fuel, lowering version and canonical ordering. |
| `binding` | Shape, module, rule set, assignment and literals. | Stable binding ID. Identical WASM can serve different constants, histories or guests. A module hit alone cannot establish equivalent execution. |
| `snapshot`, `source`, `prompt`, `layout` | Immutable catalog and split, authenticated source identity, exact ordered visible pairs and legacy checked positions. | Share identical layouts independently of entry. Retain entry-specific source proof. Preserve prior positions when a catalog changes. |
| `evaluation` | Binding, policy, rules, snapshot, epoch and cached searchable preference fields. | Index public identity and stable supplier preference. Keep canonical tie breakers equivalent to the former text ordering. |
| `attempt`, `selection` | Cursor, receipt, ordinal, evaluation, origin, prompt and selection references. Original, proposed and selected binding IDs may coincide. | Unique run/cursor, evaluation plus ordinal, rewrite version and dependencies. Preserve overlays, required originals, [versioned receipts](retention.md#failed-deliveries), donor inputs, tags and RNG references. |
| `verdict`, `proof` | Per-evaluation recipient decision with eligibility and coverage columns. Variable evidence in a shared proof. | Unique evaluation/entry and index the reverse lookup. Keep the first supplier, failures, exceptions, conflicts and supplements. |
| `audit`, `attested_link` | Ordered historical event with generation, entry, old proof, status, reason, matched and coverage counts, representative, owner and result links. | Index review status/entry, active verdicts and representatives. Preserve unique audit and verdict/proposal constraints. |
| `change`, `use`, `work` | Existing ordered membership events, training occurrences and active obligations. | Refer to parents by ID. Preserve individual step lookups and exact queue accounting. |

For imported history use the [occurrence as the owner](retention.md#one-event-one-record).
A proposal is a logical view of that event and its attestation. Verify
the original and derived bytes, keep exact exceptions and enforce the
same uniqueness and supplier constraints across imported and live rows.
Do not require five physical relations to express one support edge.
Only keep an additional projection when measured reads justify it.

Most fitted proposals and recipient verdicts relate **through evaluation**.
For 100 attempts and 1,000 recipients store the 100 and the 1,000 facts,
plus actual exceptional edges. Do not precompute 100,000 repeated payloads.
Use explicit re-attestation links, withdrawn support and comparison owners
where evaluation membership alone would overstate provenance. Reconstruct
a historical logical stream lazily in original order for policy activation.
Represent large repeated groups by validated ranges only if arbitrary
exceptions and review seek remain exact and bounded.

## Read and write path

1. **Read by need.** Status, monitoring, qualification totals, review ranking
   and ordinary listing read typed indexed columns only. Resolve details for
   the requested page. Donor sampling, replay and repair gather distinct IDs
   first, perform bounded batched lookups, reuse bytes and restore the caller's
   exact order and multiplicity. Keep a byte-bounded cache keyed by store,
   version and immutable identity. Verify after eviction. Never use a stale
   pointer across publication, withdrawal or checkpoint switches.
2. **Keep bytes binary.** Bind raw WASM and guest slices to SQLite and pass
   borrowed or shared immutable buffers to native validation and loading.
   Serialize byte arrays only at an old identity or export boundary that
   actually requires them. Avoid base64 and eager reconstruction of a binding
   dictionary. Do not persist engine-specific compiled code as authority.
3. **Resolve once per page.** Scan in source order with a continuation key
   on generation and original ordinal. Preserve broken references as errors,
   as [DIRECT_EVENTS](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/src/oeis_learn/format6.py) does with left joins.
   Batch-resolve distinct source IDs. Authenticate the raw canonical fields
   and the old seals before reusing any mapping. Preserve exact JSON escaping,
   floating-point spellings and unlimited decimal strings. Keep original
   tokens when normalization would change bytes.
4. **Separate fact from decision.** Cache immutable objects and validated
   frozen bindings within a byte limit. Recheck context including entry,
   prompt, source, rules, endorsements, extensions and revocation. Compare
   to [reassessment and proof preparation](../../../src/oeis_learn/migration_checks.py)
   for each status and reason. Validate detached results against the owner
   before publication. Dispatch independent reads or checks to bounded native
   workers only when profiling warrants it. Preserve process isolation for
   any fallible guest execution that requires it.
5. **Batch ordered writes.** Populate a bounded table of ordinals and distinct
   keys, resolve existing rows by join and insert genuinely new parents before
   children. Compare prepared statements with multi-row writes sized to SQLite
   parameters and a byte budget. Enforce foreign keys, logical uniqueness and
   duplicate-byte checks throughout. Defer only secondary indexes unused by
   ingestion. Re-evaluate query plans and update statistics after building them.
6. **Preserve order-dependent behavior.** Scan results at the writer in source
   order, splitting runs at conflicts, duplicate changes or withdrawals.
   Maintain offers, first-use history, counters, bands and tie breaks for
   every logical transition. A set-based final winner alone loses earlier
   changes. Validate summaries against an independent full rebuild. Avoid
   per-duplicate scans of all prior programs for a popular entry.

## Variety accounting

Keep [Variety](../data-model.md#variety) separate from [Screen](../data-model.md#screen).
The existing observer counts normalized independent submissions **before**
fitting, including unsuccessful ones. The bounded context sample measures
repeated draws under the same conditions. Neither is a seen-proposal
receipt. Keep the context version, invalid-draw fallback and sample order in
[novelty.py](../../../src/oeis_learn/novelty.py). Select a separate
reporting codec. Leave raw draws, work allocation and RNG untouched.

Proposed `hll-v1` uses the high 64 bits of the existing lowercase
64-hex-digit key in big-endian order. For other valid legacy text take
the high 64 bits of SHA-256 over ASCII `hll-v1/text`, a zero byte and
the original [canonical string encoding](../../../src/oeis_learn/tested.py).
Never fold case, normalize Unicode or use this mapping for legacy
authentication.
Reject malformed source types. Use 15 high bits for the register and one
plus the leading zeros of the remaining 49 bits for rank, at most 50.
Keep the maximum rank seen, with zero for unused registers. Combine
only matching periods and versions by register maxima. Pin test vectors
for empty, repeated, escaped, uppercase, Unicode and boundary inputs.

With `m = 32768` and `V` empty registers, use `m × ln(m/V)` when
`V >= 1024`. Otherwise use
`(0.7213 / (1 + 1.079/m)) × m² / sum(2^(-register))`.
Round to nearest integer with ties to even. Pin evaluation order,
version, register range, persisted length and checksum. Verify the same
result in the oracle and the native path. The [calibration](../research.md#estimator-calibration)
motivates this candidate. SC-010 governs selection.

The experimental codec encodes the seven bytes `hll-v1\0`, precision
byte 15, a two-byte big-endian UTF-8 period length, the nonempty period,
32,768 register bytes and the 32-byte SHA-256 of all preceding bytes.
Reject extra bytes, ranks above 50 or a different period. Sum the dense
denominator in integer units of 2⁻⁵⁰ before converting to binary64.
Multiply the correction factor by m² and divide by that denominator.
The observer also charges both metadata copies to the 64 KiB budget.
Only disposable trials can create this state until staged conversion
and recovery are qualified.

The owner updates the estimate once per observed draw. Snapshot it
with the exact sample, counters and RNG at the same frozen cut. In
estimated mode bypass both [per-key admission and promotion](../../../crates/oeis-core/src/discovery/admission.rs).
Avoid a register scan on every draw. Profile the normalization, update
and reporting costs separately. Seed conversion by streaming keys
through the existing exact verifier and estimator in the same read.
Retain the sealed historical keys independently of the live observer.
Commit the estimate only on successful authentication. On interruption
repeat the bounded-memory scan or resume from a verified boundary.

Compute [exact fitted variety](../data-model.md#object) at the point
where [publication](../../../src/oeis_learn/publication.py) currently
inserts into `fitted_shapes`. Update the shared structure's first-use
marker and aggregate in the same transaction as first publication.
Validate against distinct published structures after rollback, concurrent
retries, activation and same-policy compaction. Remove the duplicate set only after parity.

## Bound the cost of mature reads

- Bypass result materialization only for a pinned immutable scan. The
  current [store](../../../crates/oeis-core/src/discovery/store.rs) collects
  rows before yielding and can spill to a second database. Seek by source
  ordinal, fetch narrow keys first, and resolve payloads within the byte
  budget. One oversized record must use bounded chunks or a safe error.
  Preserve the existing snapshot boundary for cursors that can see writes.
- For historical review, verify [ReviewOrder](../data-model.md#revieworder)
  before paging. Use a source-bound cut for each ordering. A count that
  happens to equal a high-water mark is insufficient. Compare indexed
  paging with a single bounded sort per cut. Charge scratch files and
  review rebuilds to the measured operation.
- For an individual donor use the current entry and structure to select its
  verdict, then validate just that verdict's active support in the pinned
  transaction. Preserve first unrevoked supplier, historical link rules,
  generation and writer checks. Reject a stale or withdrawn donor. Batch
  distinct related-result queries and restore ties in canonical order.
  Count metadata reads separately from required image authentication.
- Test one immutable [learning boundary](../data-model.md#step) per covered
  history while keeping each draw and reference independently addressable.
  Check every existing row against the claimed boundary before conversion.
  Retain exact support IDs and the original step digest. Cross-check
  first, middle and final step reads, withdrawal, parent prefixes, a
  changed boundary and corrupt old support. Keep the original layout active
  while [awaiting operator direction](measurement.md#unresolved-thresholds)
  on persistent whole-run or load regressions.
- Time verification of each prior and new image separately at rotation.
  Compare a streaming or batched reader to full verification at constant
  new work. Keep full validation unless a reusable prefix is independently
  authenticated and changed earlier bytes are detected under every damage
  test. Never infer validity from a cursor alone.

## Adoption sequence

- Capture golden cases for every format-6 digest, canonical value, malformed
  input, error class, prefix, decision, history repair and current activation.
  Test exact local IDs being deliberately permuted to expose ordering bugs.
- Port the reader and verifier first in shadow tests. Next port reassessment
  and preparation. Port publication by sharing the native live primitives.
  Complete direct format-6 conversion first. Exercise compaction and
  later catalog activation on the resulting Spec 010 saves.
  Verify chunked and uninterrupted runs independently.
- Compare engines on a common layout first. Compare [SQLite and
  Parquet](measurement.md#sqlite-and-parquet) using the same reader,
  writer ownership, inputs and verification policies.
  Include conversion plus indexes, sealing, validation, installation and
  restore. Keep current binary and the original stopped input for rollback.
  Adopt the native path only on full parity and a repeatable time advantage.
  A slower port does not block independently proven storage improvements.
