# Research and decisions for the discovery coordinator

**Reference** [Merged main at 8560932b](https://github.com/grugnog/oeis-learn/tree/8560932bcab895313e4ca36937fcb3b566aa7378) • 2026-12-25

The [previous workstation profile](scoping.md) motivates this work. Its
79.13 seconds of result handling included 75.26 seconds inside reply
transactions, of which 11.26 seconds were spent on final release. These
measurements overlap. They do not isolate the cost of Python or predict
the speedup from Rust. The final Spec 008 scheduler changes came later.

## Local observations before design

I ran the current reply acceptance path against captured replies on three
synthetic catalogs. These experiments locate repeated work and check that
the proposed comparison is feasible. They exclude child process transport,
model work, live refill, worker execution and checkpointing from the timer.
There is no candidate implementation or end-to-end speedup claim.

### Fixed replies

| Catalog | Replies / batches | Fresh verdicts / eligible | Pairs / guest calls | Thread CPU ms | Wall ms, median (range) | Outer release ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| One identity program, 1,000 recipients | 17 / 17 | 1,000 / 750 | 24,000 / 24 | 453.3 | 458.9 (458.4–479.7) | 30.5 |
| 96 short independent fits | 192 / 24 | 96 / 72 | 2,304 / 2,304 | 451.2 | 457.9 (449.5–482.0) | 18.7 |
| Eight 1,024-pair continuations | 40 / 5 | 8 / 6 | 8,192 / 8,192 | 57.4 | 57.4 (54.6–58.8) | 1.0 |

All three cases started with empty result stores. For each case I captured
one stream and replayed it five times with fresh destination directories.
Each replay reproduced every issued lease and the same verified evidence,
membership and learning roots as its capture. Pending owners ended at zero.
The 1,000-recipient case needed very little arithmetic. Its publication
time was close to the time for 96 independent fits, despite very different
reply counts. Per-reply throughput alone would have misidentified the cost.

**Reproduction recipe**

- Use the [catalog fixture](../../tests/fixtures/catalog.py) with its default
  revision. Entry A000001 has pairs `(k, k + (k == 3))` for k = 0…23.
  Number other entries from i = 1 through N with ID i + 1. Use indices from
  zero to length minus one. Return k for the wide case and k + i for the
  other two. Add one to the last value of every fourth recipient. Use lengths
  24, 24 and 1,024 in table order.
- Submit one `(program (return $index))` or N instances of
  `(program (return (add $index (param.get p0))))` with p0 = i.
  Use model origin, A000001, run `replay`, cursor i starting at 1, solver
  `fast`, model version 12, policy `standard`, random reference `seed/8/i`
  with the numeric cursor substituted. Enqueue once.
- Use [FittedReplay](../../src/oeis_learn/evaluation.py) with summary batch
  timing enabled, ordinary limits, and no detailed profiling. Claim up to
  eight leases with owner `check` inside one claim batch. Call `job` and
  `worker_slice` locally in order and retain the lease and frames. Apply
  `complete_batch` without refill. Repeat to empty. For each replay regenerate
  the claims, assert identical leases and inject only the recorded frames.
  Sum monotonic wall and thread CPU around the complete calls, with
  `sql_reply_commit_ns` reported separately. Verify roots outside timing.
- SHA-256 of sorted JSON from `Publisher.verify()` with default separators,
  in table order, starts with `d135007eea427ef4`, `337e2bf2a1fb8897` and
  `247cdb0f512b4704`. Compare complete roots in tests. Compressed frame sizes
  can vary across captures because stamped metadata varies.
- The local installed release wheel identified itself as `1c382c9e`. The
  source tree under `src/`, Rust crates, manifests and lockfile have zero
  differences to `8560932b`. All installed Python modules matched byte for
  byte. The guest SHA-256 was
  `df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
  CPython 3.12.14, SQLite 3.53.1, PyTorch 2.15.0+cpu, four-CPU quota,
  one thread per math library, Rayon limited to one, hash seed zero.
  No additional throttled cgroup periods during either timing series.
  This cannot rule out host interference. Use an exact pinned build, a
  reference repeat series and private inputs for the adoption study.

### Which work repeats?

I ran separate diagnostic passes with call profiling, SQL tracing and an
observer that compared the canonical arguments and result of every
`verdict_receipt` call in [validation and recording](../../src/oeis_learn/publication.py).
Across the three fixtures, **1,104 of 1,104** new verdicts had identical
inputs and outputs at both sites. On the wide case there were 15,204 calls
to the connection's `execute` method, 2,000 receipt validations and 750
`CREATE TABLE IF NOT EXISTS` trace events for optional extension observations.
For 96 small fits, 192 publications called binding identity 384 times.
Trace callbacks can also report trigger work. These counts come from separate
passes and do not allocate percentages of uninstrumented elapsed time.

### Existing controls, same logical results

| Change to the reference only | Median wall ms | Median release ms | Evidence |
| --- | ---: | ---: | --- |
| 96 fits, release each of 192 replies | 543.6 | 74.6 | Six runs |
| Same replies, 24 groups of eight | 449.0 | 22.5 | Six runs |
| Long checks, slice allowance 64, 136 replies | 143.4 | 3.0 | Four runs |
| Long checks, allowance 256, 40 replies | 58.2 | 1.1 | Four runs |
| Long checks, allowance 512, 24 replies | 45.7 | 0.7 | Four runs |

The first comparison split the same issued groups immediately before
publication. Alternate singleton-first and grouped-first. For the second,
capture a separate stream at each limit. Alternate ascending and descending
limits, holding the maximum claim group size at eight. All variants
matched the respective reference roots. The current
coordinator already groups available replies. Waiting to fill a group or
changing the default slice would affect latency and fairness. Neither was
tested here. Check real worker occupancy, cancellation, first feedback and
the cost of replay after failure before changing either.

### Random draws and recovery

Under CPython 3.12.14 I compared sampling a list of numeric positions with
sampling a range, then choosing one structure from a list versus a range
for each selected position. All 1,920 subdraws and post-draw random states
agreed. Use seeds 0…31 and four successive draws of min(8, N) for each
N in 1, 2, 5, 8, 9, 20, 21, 22, 64, 84, 85, 86, 1,000, 10,001 and 100,000.
Position j has 1 + (j mod 7) structures. This covers singletons and the
sample algorithm's change of strategy. It does not demonstrate portability
between Python versions or prove a new sampler. The [focused reference
tests](quickstart.md#check-the-existing-contracts) passed all 26 cases
in 29 seconds, after the timed probes.

The [two-entry CPU smoke test](quickstart.md#start-stop-resume-and-drain)
saved generation 1 with 129 verification obligations outstanding. A new
process drained them to zero and published generation 2. Model opportunities
and independent proposals both stayed at 198. Both status calls reported
zero worker failures and no recovery warnings. The model version remained
zero, so the separate learner tests are essential. This check validates the
reference command sequence only.

## Decisions

### 1. Move the whole acceptance boundary

**Decision** Keep one Rust owner of the mutable discovery state and one
ordered sequence of effects. Start with a synchronous engine. Deliver a
bounded set of results to the learner at the existing decision boundaries.
Reuse the [Rust supervisor](../../crates/oeis-core/src/workers/supervisor.rs)
for process isolation, deadlines and nonblocking I/O.

**Rationale** A lease, its input pins, evidence, retry position, usage and
successor have to agree. The existing [poll loop](../../src/oeis_learn/run.py)
also groups feedback and controls the timing of training. Releasing a
successor early can let it read uncommitted work.

**Alternatives considered** Translating individual functions behind repeated
Python calls leaves the per-recipient conversions in place. A second writer
or service introduces a distributed commit problem. A dedicated owner thread
is worth comparing after synchronous replay matches. It will use the same
engine, with preparation allowed ahead of the next publication boundary.

### 2. Verify immutable evidence once and keep the live checks

**Decision** Prepare an owned, immutable result per reply. Derive each
recipient's validated content, verdict ID and digest once. Pass that same
value to recording. Prepare reusable statements, handle whole recipient
pages, and create optional schema only at its first legitimate use.

**Rationale** The double validation and repeated setup were measurable
even when arithmetic was shared. Source validity, the current lease,
operator intent, support, conflicting evidence and policy still require
checks at acceptance. Preserve the independent reconstruction at recovery.

**Alternatives considered** A cross-run memo of evidence needs difficult
invalidation. Trusting a worker's checksum skips scientific checks.
Dropping repeated validation is safe only when both sites consume the
same immutable object and all mutable facts are checked again.

### 3. Keep current SQLite files and one library per live file per process

**Decision** Use the existing bundled `rusqlite` 0.43 with its
[backup feature](https://docs.rs/rusqlite/0.43.0/rusqlite/backup/index.html).
Keep the current WAL and NORMAL synchronous policy on reconstructible live
work. Keep the existing durable publication protocol for complete saves.
Perform all live reads, mutations, seals and backups through Rust after a
single ownership change. Use separate copies for comparisons.

**Rationale** [The existing seal implementation](../../crates/oeis-core/src/training_seal.rs)
warns about [two SQLite libraries in one process](https://www.sqlite.org/howtocorrupt.html#multiple_copies_of_sqlite_linked_into_the_same_application).
Independent locks and caches make it unsafe to hand a Python connection to
a second build. The work file also serves review, novelty and publication.
Separate processes can still read a committed snapshot. A sealed standalone
copy can be read with the existing offline tools.

**Alternatives considered** Switching databases, weakening durability or
replacing the ledger with a memory-only queue would obscure the primary
comparison. Use in-memory indexes only as rebuildable projections. Measure
the added memory traffic and cold recovery cost with their dependents.

### 4. Cut out extra copies before changing the worker format

**Decision** First deliver the existing frames directly from the
[supervisor transport](../../crates/oeis-core/src/workers/transport.rs)
to the native owner. Compare the same frames through batched Python handoff.
Then compare a length-delimited binary envelope for transient fields and
ordered chunks. Reuse the outer transport, worker processes, limits,
timeouts and coordinator-issued spill paths. Measure both ends.

**Rationale** A fast receiver can transfer work to a slower sender. The
outer transport already associates requests with a particular incarnation.
The worker's [current payload](../../src/oeis_learn/native_workers.py)
and the compressed pins stored in a checkpoint have different lifetimes.
[Stored identity](../../src/oeis_learn/tested.py) can depend on bytes
produced by sorted Python JSON and level-one zlib. Different escaping,
float spelling or a different deflater can change identity. Preserve old
blobs verbatim. Compare new encodings against byte fixtures including
non-ASCII strings, exponents, signed large integers and every obligation
format. Require compatible bytes wherever they participate in identity.
Keep the existing encoder at the originating boundary for opaque inputs
if necessary. Stop for review before any incompatible change.

**Alternatives considered** A new serializer throughout the archive changes
many more contracts. A second IPC runtime or shared writable memory adds
failure and lifetime concerns. Fixed fields and checked lengths suffice
for this comparison. Reject the new envelope if the existing one wins.

### 5. Keep the random streams and ordered learner decisions

**Decision** Maintain native ordered membership, donors, visible delivery,
pending draws and usage. Use CPython's existing random objects on the calling
thread to select positions in a stable view. Keep PyTorch and the existing
proposal and edit algorithms in Python initially. Time proposal scheduling
and mutation separately. Consider moving either only with a measurable
independent cost and exact replay.

**Rationale** [CurrentTraining](../../src/oeis_learn/training_snapshot.py)
samples distinct entries and then chooses one structure per entry. One
extra choice, a different tie break or an early refresh changes all subsequent
decisions. Use one boundary call per batch, a small immutable sample view
and [PyO3 detachment](https://docs.rs/pyo3/0.30.1/pyo3/marker/struct.Python.html#method.detach)
for blocking work. Keep the owner free of Python callbacks.

**Alternatives considered** A Rust generator with the same seed does not
guarantee CPython's consumption pattern. Continuous asynchronous updates,
prefetching future samples and merging ready draws change observable policy.
Keep an ordered decision record for differential replay instead.

### 6. Order withdrawals against optimizer completion

**Decision** Grant one single-use update permit after a final support
check. Defer conflicting publications until a definitive outcome. Verify
backend completion before acknowledging success. Keep exact ordered support
references for each successful step from cutover onward.

**Rationale** Today [application](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/training_snapshot.py#L100)
holds the writer across the optimizer. SQLite cannot undo changes to weights
or optimizer buffers. A successful launch can also precede a device error.
Serialize at the owner, release SQL locks before calling PyTorch, and discard
the working generation on an uncertain outcome. The existing
[usage aggregates](../../src/oeis_learn/compact.py) preserve counts and
endpoints but cannot recover the intervening batches.

**Alternatives considered** Cloning a full optimizer every step costs memory
traffic. Retrying on a possibly changed model risks double application. A
log of full tensors or prompts duplicates the archive. Compare compact
references with grouped compression, charge inserts, verification, backup
bytes and restart to the candidate, and preserve the historical precision
of old records. Never claim a previous step has exact support if it was
never recorded.

### 7. Share recovery selection and keep model work separate

**Decision** Use one non-mutating candidate evaluator for status, restore,
review and profile capture. Validate work and learner together before
installing a copy. Keep previous generations, historical readers and explicit
import. Start with a synchronous consistent save.

**Rationale** [Selecting files](../../src/oeis_learn/state.py) and
[reconstructing a trainable state](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/run.py#L185)
currently perform different checks. A valid digest does not prove that the
next draw, pending assignments and model agree. Propagate rejected generation
reasons through [profile capture](../../scripts/profile_capture.py).
Distinguish a bad generation from a temporary inability to load it.

**Alternatives considered** Repairing the source in place compromises
rollback. Background copies from a live model risk combining generations.
Expand overlap only when a frozen pair can be proved and its measured cost
warrants it.

### 8. Measure completed work under real pressure

**Decision** Preselect elapsed time for the same finite arrivals through
drain and final save. Establish the distribution of repeated reference
comparisons first. Change one factor at a time, then measure the retained
combination with each safe removal. Use [the comparison contract](contracts/validation.md).

**Rationale** An earlier capture ended with 138,727 more recipients
outstanding. Faster admission can simply move cost into a future interval.
The fixed-reply comparisons above exclude compute and contention. Reuse
the [previous endurance case](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279)
and add real fits, learner work and a replayable interruption.

**Alternatives considered** Throughput and time to first use are informative
secondary measures. Selecting whichever improves after seeing results biases
the decision. A long training run confounds policy and timing with changing
inputs. Reserve one short workstation comparison for a remaining decision
about device completion, overlap or bandwidth. No dedicated device time is
needed for the initial selection.
