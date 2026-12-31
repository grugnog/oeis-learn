# Checkpoint verification during training

## Scope and recovery

The [installed workstation series](checkpoint-investigation.md#workstation-result-and-phase-28-baseline)
at `a79cfa9e` is the starting point. Its last two saves averaged 373.8 s.
This work changes scheduling, comparison of unchanged inputs, and how
often the writer has to read the occurrence index. It retains the public
roots, the backup format, and all validation required for publication.

The operator approved training on the live writer during verification.
A capture is private. Only a successful publication advances
`save_generation`. The writer can have one pending capture and must wait
before another. An eligible periodic save restarts its hourly timer after
capture. Explicit saves, the first save, range-based layouts and cuts that
still need to establish older receipts take the synchronous path. A clean
stop settles outstanding verification before saving any later work.

The verifier reads only immutable images and has its own connections,
digest observations and timing context. It reconstructs the proposed
metadata, checks the fallback, and prepares the older SQLite archive
while holding a shared reader pin. The original freeze can prepare only
one private marker. The coordinator rechecks the exact bytes, generation,
dependencies and learner at a batch boundary. Only that owner can publish.
A failed verification stops training at the next boundary and prevents an
exit save. A crash before the rename can lose all work since the previous
publication, including updates performed during verification. Recovery
does not adopt a completed private file. See the [states](data-model.md#periodic-checkpoint-states).

Retirement is separate. It reacquires an exclusive pin, checks ancestry,
retained pairs, scores and replacement identities, then unlinks only
verified originals. A pinned reader or a failed pack can leave extra files
for the existing offline cleanup procedure. The deferred byte counter
reports observed originals at each deferral. It is neither free space nor a
running total of unique outstanding files.

## Experiments on disposable CPU copies

### Live evidence pairing

Nine warm trials at each count used the same total payload, 8 MiB divided
into distinct files. We alternated the old and new loops inside a pinned
digest context. Values are medians in milliseconds. Path construction
and a fresh hash pass are separate from the two warm reuse columns.

| Files | Old reuse | New reuse | Build paths | New loop with cold digest cache |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.032 | 0.016 | 0.076 | 12.04 |
| 64 | 1.88 | 0.59 | 0.60 | 17.15 |
| 1,024 | 27.00 | 11.48 | 9.77 | 74.28 |

One initial lstat replaces repeated existence, type and size queries.
The file digest still checks identity under the pin. Missing files need
a validated source, conflicting files require ownership, and repairs
recheck the destination before replacement. Frozen verification checks
the complete inventory again. A synthetic one-million-ordinal SQLite
index took 8.44 ms for count, endpoints and the block count on warm
storage. The writer now pairs against the authenticated live manifest
and checks those bounds on the actual frozen database. We eliminated a
duplicate count. These measurements cannot attribute the workstation's
2.2–30.8 s variation to a particular filesystem or cache effect.

The panel and restart observations report inventory, bounds, paths,
metadata, digest time, hit and miss counts, file count, repairs, copy
time and bytes written or reused. These are nested observations. Do not
add them to the outer spans. Copy time includes verifying the new file
and syncing it. A digest hit means an unchanged verified file identity,
not a measured OS page-cache hit.

### Publication comparisons

We ran eight successive withdrawals against the 4,096-distinct-event
fixture. Each iteration computed live roots and verified a separate
SQLite backup, alternating full and cached order. The original wheel
`bcdf08ac` has identical application code to `a79cfa9e`. The old cached
median was 1,060 ms, versus 456 ms with separate input groups. Full
recomputation in those processes took 1,516 and 1,430 ms respectively.
The first cold expansion still took 1,057 ms. All eight roots matched
their independent computations and changed after every withdrawal.
The seven warm withdrawals reused all 21 eligible ordered digests.

Each lookup scans typed compact inputs, including the proposal view and
the dictionary. A binding change invalidates offers too. A change to
membership or supplements can leave binding, offer and verdict digests
intact. We still read actual membership and learning state, rebuild
winners after invalidation, verify references and run integrity checks.
Row counts and timestamps alone cannot establish equivalence.

### SQLite copy strategy

An isolated WAL database changed one 3,500-byte value before each of
eight rounds. We alternated backup order, closed and synced the output
and directory, checked integrity and ordered payloads, and compared both
fresh images byte for byte. The prior image stayed unchanged through
later writes. Damaging one final output left the other independently
readable. The harness peaked at 67,411,968 allocated bytes across the
source, WAL, previous image and competing outputs.

| Method | Median ms | Pages copied | Backup callbacks |
| --- | ---: | ---: | ---: |
| Fresh single step | 73.61 | 4,107 | 1 |
| Fresh, 128 pages per step | 71.93 | 4,107 | 33 |
| Reopen a disposable earlier target, 128 pages per step | 121.73 | 4,107 | 33 |

The close fresh timings overlap substantially. Stepping copied the entire
16,822,272-byte database. Overwriting a prior image would also risk a
trusted fallback and require journal space. A main-file-only read after
a committed update returned stale data without the WAL. Linux FICLONE
returned EOPNOTSUPP on this workspace. Even on a supporting filesystem
shared extents cannot count as independent recovery copies. Keep the
existing frozen SQLite backup and the sidecar refusal checks. No new
filesystem-dependent production path was added.

### How much work actually overlaps

Use an installed CPU wheel with the optional storage readers and the
single-thread environment in [the test guide](../../tests/README.md).
From the repository root on an otherwise idle machine, run

```sh
PYTHONPATH="tests:." python scripts/checkpoint_scale.py --events 256 \
  --shape distinct --saves 4 --overlap-updates 4 --repeat 4
```

Each arm starts from its own deterministic format-6 fixture migrated to
Parquet. The first update warms the learner. The timed region includes
four saves, four fast-worker submissions, 16 optimizer updates on 32
examples, draining and a final synchronous exit save. The 256 distinct
audit events belong to one sequence. Each of two draws per update
selects that one eligible entry, even though the requested draw size
is eight. The counts come from the actual training metrics. The fast
jobs are deterministic misses. This isolates overlap without changing the examples
available for learning. Generation 2 creates the second shard replica.
Generation 3 rotates the first image. Generations 4 and 5 include later
packs. We reopen generation 6 outside the timed region. Every arm checks
the complete training receipts, weights, optimizer, both random states
and the exact next update. The fixed-count panel alternates arm order
and fails on a mismatched proof, failed jobs or a missing pending cut.

Pause is the sum of capture and coordinator settlement, even when those
pauses occur in different batches. Background time runs from dispatch
through the independent checks. Verification lag runs from dispatch to
publication at a safe boundary. Wait is the blocking part of settlement.
These overlap and cannot be added to total wall time. Process CPU includes
the coordinator, sampler and verification thread, excluding separate
workers. Filesystem allocation is sampled every 50 ms and can miss short
peaks. Fresh open, audit and fixture preparation are outside the window.

#### Scheduling experiments

In the first four alternating pairs, doing PyTorch bundle loading and
scoring export on the verification thread reduced median pause from 450
to 285 ms. It also raised median wall time from 2.83 to 3.46 s and process
CPU from 2.45 to 3.56 s. Reject this split. In a separate diagnostic
on copies of the same migrated fixture, we reversed the order of five
schedules. Each number below includes all four saves and shutdown.

| Schedule | First pass s | Reverse pass s |
| --- | ---: | ---: |
| Synchronous | 2.75 | 3.07 |
| Both PyTorch operations on the worker | 3.55 | 2.95 |
| Both on the coordinator | 2.73 | 3.13 |
| Load on the coordinator, export on the worker | 2.90 | 3.00 |
| Export on the coordinator, load on the worker | 3.34 | 3.04 |

Keep both PyTorch operations on the coordinator. Concurrent Python and
PyTorch activity increased the time spent in training between saves.
These experiments do not isolate interpreter contention from library
or host scheduling effects. Loading the frozen CPU bundle under the
writer also leaves the worker with no responsibility for constructing
a model or manipulating the process-wide random generator. The worker
still handles independent SQL checks and historical SQLite packing.
The two synchronous replays with the earlier application measured 3.54
and 4.60 s and produced identical next-step proofs. Compare schedules
within the same build, given that spread.

#### Selected schedule

Four fresh, alternating pairs with this split gave the following results.
Rows report medians. Pause is measured per cut, and the whole-window,
restart and allocation observations are measured per arm.

| Measure | Synchronous | Periodic |
| --- | ---: | ---: |
| All pauses, 16 cuts per mode | 491 ms | 367 ms |
| First cut, second shard copy | 321 ms | 293 ms |
| First rotation | 548 ms | 402 ms |
| Later rotations | 502 ms | 378 ms |
| Fixed workload through shutdown | 3.103 s | 2.979 s |
| Process CPU | 2.710 s | 3.005 s |
| Clean shutdown | 556 ms | 471 ms |
| Reopen | 394 ms | 407 ms |
| Sampled peak allocation | 35.5 MB | 35.5 MB |

| Order | Synchronous s | Periodic s |
| --- | ---: | ---: |
| Synchronous first | 3.26 | 2.98 |
| Periodic first | 2.94 | 2.55 |
| Synchronous first | 3.63 | 3.17 |
| Periodic first | 2.87 | 2.98 |

The median pause fell 25.2%. The median whole workload took 4.0% less
time with 10.9% more process CPU. One pair lost time. Treat the throughput
difference as uncertain. The periodic median background duration was
192 ms, using 135 ms of thread CPU. Median coordinator settlement was
179 ms including 0.01 ms blocked on the future. Dispatch through
settlement took 396 ms in the timing build. The final counter stops at
marker publication so it excludes subsequent retirement. Median logical
bytes queued for verification were 5.35 MB and median historical inputs
were 5.27 MB, with no deferred originals in this panel. All arms completed
four fast jobs. Every paired run produced the same training proof and
next-step digest as the earlier application.

This fixture deliberately issues saves far more often than normal
training. It does not model sustained CPU saturation, HIP contention,
the installed data volume or time spent serving review queries. No
estimate here certifies the workstation pause target or permits a
release. T274, T375, T394 and SC-005–007 still require evidence. The
original migration build, installation and retirement decision are
unchanged.

## Local validation

The installed CPU release wheel identifies implementation commit
`bb8474f54d34d17e744eace60957d4a1451a1c81`. Its 64 Python files matched
the source tree. Rust formatting and the patch whitespace check passed.

| Suite | Passed |
| --- | ---: |
| Locked Rust workspace | 136 |
| Native Python bindings | 27 |
| Ordinary Python with four test processes, excluding worker transport | 1,806 |
| Ordinary worker transport, run in isolation | 49 |
| Serial CPU including 8,193 suspended jobs and restart | 45 |
| AMD compilation offline | 1 |
| Kernel interpreter on CPU | 5 |

There were 1,906 distinct Python cases in those groups. Focused reruns
are excluded from this count. The compiler warned about Triton's future
FP fusion default. No kernel settings changed.

A private CPU Docker rehearsal used the existing stopped 640-event
fixture with a local container adapter and the installed candidate
wheel. It exercised the synchronous verification procedure through five
saves, 10 optimizer updates, 313 examples, 633 fast jobs, 183 solver jobs
and 41 evaluations. Generation 2 wrote 122,274 shard bytes. Generations
3–6 reused all shards and retired their eligible older pair. A fresh
process restored generation 6 and verified all 640 imported events.
The original inventory matched before and after. The minimal CPU
container reported optional NumPy unavailable. The rehearsal completed
without it. The separate alternating CPU panel exercises concurrent
verification. No HIP or installed workstation state was used.

### Final wheel check

Two further pairs in opposite orders ran alone on the installed release
wheel after all other suites. The median pause was 455 ms synchronous
and 313 ms periodic. The complete windows took 2.79 versus 2.49 s and
2.50 versus 2.20 s. The updated dispatch-to-publication counter measured
282 ms at the median. We checked each recorded window against the two
earlier synchronous application controls. All 14 windows reopened
generation 6 at step offset 17 including warmup. Each completed four
fast jobs and used 32 measured examples. All training proofs, including
the next optimizer step, matched.

Across the four development pairs and two release-wheel pairs with the
selected split, median pause was 477 versus 354 ms (25.8% shorter, 24
cuts per mode). Periodic saves finished the workload faster in five of
six pairs. Median wall time was 2.906 versus 2.763 s (4.9% lower) and
process CPU 2.554 versus 2.775 s (8.6% higher). These are descriptive
results from short synthetic windows. The production throughput effect
remains unknown.
