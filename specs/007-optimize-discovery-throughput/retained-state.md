# Phase 21 · Live parents, collection and recovery

**Test the Rust parent pool on the workstation.** It reduces the number
of live Python objects and materializes one checkpoint block at a time.
It also adds a decoding cost on edits. Recovery and total training cost
need a representative measurement before adoption.

The [Phase 20 comparison](stalls.md) isolated a generation-2 collection
inside each long startup gap. The automatic arm spent 19.50 of 19.64 s
in that collection and the fixed arm 19.98 of 20.04 s. Neither measured
window contained a full collection. This identifies the pause and leaves
the contribution of individual objects open. A steady-state throughput
comparison alone can miss a material pause.

## Representation and recovery

The trial [Rust pool](../../crates/oeis-core/src/retained.rs) owns the
winner, exact hexadecimal error ratio, ordered position witnesses and
eight most recent distinct perfect alternatives for each entry. Ranks use
arbitrary precision cross multiplication. Aliases use shared references.
Dropping a witness releases the candidate once its last reference goes
away. This keeps storage proportional to the live candidates. There is
no append-only log of superseded parents.

- [The coordinator](../../src/oeis_learn/run.py) retains the entry map,
  origin and milestone policy, RNG, model, archive and deadlines. Each
  edit consumes the same Python choice on ordered records. Only the
  selected candidate needs decoding.
- [The adapter](../../src/oeis_learn/retained.py) encodes promoted
  candidates in the existing compact JSON representation. A probe fixes
  the binding and origin for all its recipients. Each distinct visible
  length needs at most one encoding of its perfect score, including
  recipients separated for priority scheduling. Rejected duplicates
  need none. No hidden catalog terms, cache writes or worker messages
  enter this path.
- At 512 entries or more the native path builds the current ordered
  `visible-parents/v1` rows directly, including integer witness references
  and tie aliases. It reuses the [format-6 compression and validation
  code](../../src/oeis_learn/training_snapshot.py). Smaller checkpoints
  keep the existing dictionaries. Every save reflects all updates. No
  dirty-bit protocol, reused stale block or new persistent type is needed.
- The [archive reader](../../src/oeis_learn/state.py) still checks the
  whole digest before deserializing. The native trial defers expansion
  until the usual prompt and parent checks can validate each block.
  Duplicate keys across blocks invalidate the generation. Capture,
  packing, byte counts, unpacking and restoration remain visible through
  the existing timing machinery.
- Ordinary runs use Python. Selecting the native pool requires the trial
  extension and `Run(..., native_parents=True)`. Omit this option to read
  its save with the reference implementation. The storage choice is local
  to the coordinator and independent of accelerator memory or APIs.

[Regression tests](../../tests/test_retained_parents.py) compare exact
ranks that round to the same float, tied rotation, weaker historical
witnesses, aliases, insertion order, milestone selection, RNG consumption,
separate visible lengths and bindings. They write with Python, restore
and update with Rust and resume with Python again. They check the next
edit and the weights after one optimizer update, interruption between
blocks and predecessor recovery after a duplicate in a later block.

## CPU measurements

Use separate CPython 3.12 processes pinned to one logical CPU on the
shared VM. Alternate three pairs, reversing which implementation goes
first. Each builds 32,768 entries with two alternating ten-position
witnesses. Half then receive a perfect winner and a tied alternative.
Keep the normal collector settings. Time three diagnostic full
collections after growth and three after restoration, separately from
natural collections. Compare identical random reads, repeated updates
and clean packing. Replace a partial winner in every tenth entry before
packing again. Restore the changed blocks through the regular score and
native assignment validator using in-memory prompt lengths to exclude
catalog I/O. Repack and compare every block. The measurement excludes
model and optimizer serialization, worker traffic, durable publication
and device work.

Across all pairs the compressed parent blocks were byte-identical
between implementations. The 64 blocks used 986,152 ASCII bytes
before changing 3,277 winners and 978,684 afterwards, including after
restoration and repacking. An additional seeded CPU differential check
covered 4,000 additions and edit choices with 400 intervening reloads,
at visible lengths 1, 2, 7, 13 and 20. Ordered choices, milestones,
perfect flags and the following RNG state all agreed.

The timing tables exclude an exploratory pair before adding the native
edit selector. The inspection row materializes the choices for 8,192
random entries. This is the slow debugging path. The separate edit
measurements below use the actual selector. No profiling code or forced
collection was added to training.

Resident memory above the 189 MiB process baseline grew by 177 MiB
in each Python run and 71, 72 and 71 MiB with Rust. After restore the
increases were 195 and 81 MiB respectively. Peak growth including
teardown was 198–199 MiB for Python and 81 MiB for Rust. Actual program
sizes, lengths and tie frequencies can differ from this synthetic mix.

Each Python growth run triggered five generation-2 collections. Rust
triggered zero over that interval. This does not establish a rate over
multiple natural cycles on the workstation. Forced collection after
restoration was cheaper in every pair, clearing 3% and the control
spread on thread and wall time.

Packing clean and changed rows required less thread CPU in all pairs,
clearing the corresponding spread. Elapsed time varied too widely to
claim a saving on publication. **Restoration cost more thread CPU in
every pair.** The native pool re-encodes the validated candidates and
reconstructs the exact ranks. This also avoids retaining the expanded
graph during subsequent training. For a changed save plus restoration,
the median paired CPU cost increased 3.9% and the wall cost decreased
10.5%. Both differences fall within control spread. Measure actual
restart latency and cumulative pauses before considering the trade-off
settled.

Each cell gives Python / Rust, then the paired cost reduction. Run order
was Rust first, Python first and Rust first. The control spread is the
Python range divided by its median. Natural GC time is included in
growth. Diagnostic collection rows use the median of three passes.

Per-thread CPU milliseconds follow.

| Operation | Pair 1 | Pair 2 | Pair 3 | Median reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Build history | 5049 / 3563 (+29.4%) | 8930 / 5119 (+42.7%) | 7369 / 5701 (+22.6%) | +29.4% | 52.7% |
| Full GC during growth | 2019 / 0 (+100.0%) | 3680 / 0 (+100.0%) | 3134 / 0 (+100.0%) | +100.0% | 53.0% |
| Forced collection | 532 / 106 (+80.1%) | 829 / 286 (+65.5%) | 882 / 310 (+64.9%) | +65.5% | 42.2% |
| Inspect choices | 85 / 269 (-217.4%) | 180 / 434 (-141.6%) | 171 / 986 (-476.0%) | -217.4% | 55.4% |
| Repeat existing scores | 466 / 166 (+64.5%) | 1418 / 373 (+73.7%) | 1212 / 543 (+55.2%) | +64.5% | 78.6% |
| Pack all blocks | 1162 / 163 (+85.9%) | 3448 / 387 (+88.8%) | 3430 / 391 (+88.6%) | +88.6% | 66.6% |
| Change 10% of entries | 193 / 72 (+62.7%) | 445 / 172 (+61.5%) | 329 / 204 (+37.9%) | +61.5% | 76.7% |
| Repack all blocks | 1638 / 147 (+91.0%) | 5284 / 309 (+94.2%) | 4578 / 380 (+91.7%) | +91.7% | 79.6% |
| Restore changed blocks | 5804 / 7581 (-30.6%) | 16795 / 23419 (-39.4%) | 20485 / 21219 (-3.6%) | -30.6% | 87.4% |
| Forced GC after restore | 1166 / 134 (+88.5%) | 1752 / 277 (+84.2%) | 1887 / 368 (+80.5%) | +84.2% | 41.2% |
| Release and collect | 311 / 167 (+46.2%) | 675 / 357 (+47.1%) | 693 / 332 (+52.1%) | +47.1% | 56.7% |

Elapsed milliseconds follow.

| Operation | Pair 1 | Pair 2 | Pair 3 | Median reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Build history | 5159 / 4087 (+20.8%) | 14044 / 7221 (+48.6%) | 7516 / 7338 (+2.4%) | +20.8% | 118.2% |
| Full GC during growth | 2116 / 0 (+100.0%) | 6278 / 0 (+100.0%) | 3137 / 0 (+100.0%) | +100.0% | 132.7% |
| Forced collection | 592 / 106 (+82.1%) | 1903 / 340 (+82.1%) | 890 / 393 (+55.8%) | +82.1% | 147.2% |
| Inspect choices | 85 / 269 (-217.4%) | 268 / 439 (-63.8%) | 199 / 1241 (-523.1%) | -217.4% | 92.0% |
| Repeat existing scores | 466 / 166 (+64.4%) | 4279 / 404 (+90.6%) | 1216 / 664 (+45.4%) | +64.4% | 313.5% |
| Pack all blocks | 1213 / 163 (+86.5%) | 8421 / 388 (+95.4%) | 4746 / 492 (+89.6%) | +89.6% | 151.9% |
| Change 10% of entries | 193 / 72 (+62.7%) | 1046 / 175 (+83.2%) | 464 / 257 (+44.6%) | +62.7% | 183.8% |
| Repack all blocks | 1695 / 147 (+91.3%) | 12174 / 309 (+97.5%) | 6064 / 636 (+89.5%) | +91.3% | 172.8% |
| Restore changed blocks | 5891 / 7909 (-34.3%) | 25490 / 33403 (-31.0%) | 24004 / 23827 (+0.7%) | -31.0% | 81.6% |
| Forced GC after restore | 1257 / 134 (+89.3%) | 2110 / 277 (+86.9%) | 2880 / 368 (+87.2%) | +87.2% | 76.9% |
| Release and collect | 311 / 167 (+46.2%) | 1690 / 358 (+78.8%) | 966 / 333 (+65.6%) | +65.6% | 142.9% |

### Update and edit costs

A separate three-pair replay exercised 4,096 calls per case through
`Run.record_visible` or the edit draw on already prepared scores.
For perfect scores the replay starts a fresh encoder every 12 recipients. The
latest two windows recorded 2,419,606 matching entries across 197,152
probes with hits. Twelve is a representative average, with no claim
about the distribution or how often a new binding arrives. A full tie
pool contains the winner and eight alternatives. The draws produced
identical assignments and subsequent random state.

Draw and update costs in microseconds of thread CPU follow. Run order
was Python first, Rust first and Python first.

| Operation | Pair 1 | Pair 2 | Pair 3 | Median reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Repeat partial | 49.3 / 8.7 (+82.3%) | 33.4 / 9.0 (+73.1%) | 28.9 / 8.0 (+72.4%) | +73.1% | 61.2% |
| Draw partial | 28.9 / 19.8 (+31.3%) | 11.3 / 20.1 (-77.8%) | 6.2 / 21.7 (-247.6%) | -77.8% | 200.0% |
| Promote perfect | 57.0 / 11.7 (+79.5%) | 50.3 / 17.0 (+66.2%) | 23.3 / 19.4 (+16.8%) | +66.2% | 67.0% |
| Repeat perfect winner | 7.6 / 5.6 (+26.7%) | 6.4 / 7.4 (-16.0%) | 3.8 / 6.1 (-60.3%) | -16.0% | 59.8% |
| Evict oldest tie | 12.2 / 16.9 (-37.7%) | 6.8 / 12.9 (-89.0%) | 16.2 / 16.4 (-1.7%) | -37.7% | 76.1% |
| Repeat existing tie | 14.2 / 8.3 (+41.3%) | 11.7 / 7.8 (+33.1%) | 16.6 / 6.9 (+58.2%) | +41.3% | 34.4% |
| Draw with full ties | 9.6 / 19.8 (-106.8%) | 7.2 / 21.6 (-197.5%) | 9.7 / 16.2 (-66.9%) | -106.8% | 26.0% |

Elapsed microseconds follow.

| Operation | Pair 1 | Pair 2 | Pair 3 | Median reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Repeat partial | 54.9 / 8.7 (+84.1%) | 33.4 / 9.0 (+73.1%) | 37.8 / 8.0 (+78.9%) | +78.9% | 57.0% |
| Draw partial | 43.5 / 19.8 (+54.4%) | 11.3 / 20.1 (-77.8%) | 6.2 / 21.7 (-247.7%) | -77.8% | 329.1% |
| Promote perfect | 61.7 / 11.6 (+81.2%) | 50.3 / 17.0 (+66.2%) | 23.3 / 19.4 (+16.8%) | +66.2% | 76.3% |
| Repeat perfect winner | 7.6 / 5.6 (+26.7%) | 6.4 / 7.4 (-15.8%) | 3.8 / 6.1 (-60.4%) | -15.8% | 59.8% |
| Evict oldest tie | 12.2 / 16.9 (-37.7%) | 6.8 / 15.7 (-129.6%) | 21.4 / 16.4 (+23.0%) | -37.7% | 118.6% |
| Repeat existing tie | 14.2 / 8.3 (+41.3%) | 11.7 / 7.8 (+33.0%) | 20.5 / 6.9 (+66.3%) | +41.3% | 62.4% |
| Draw with full ties | 9.6 / 19.8 (-106.8%) | 7.2 / 21.6 (-197.6%) | 9.7 / 16.2 (-66.9%) | -106.8% | 26.0% |

Repeated partial scores and existing ties beat the control spread and
3% on thread time in this replay. Only the partial-score result also cleared the corresponding
wall-time spread. Repeated ties can benefit from native binding checks,
while edits require decoding the chosen record and ties require updating
the stored representation. Full-pool edits slowed in every pair. Treat
the other differences within control spread as inconclusive.

## Workstation decision

Measure real distributions of promotions, ties and edits, the total
pause and save costs and the cost to resume and continue a published
generation. Keep startup separate from steady state. The parent replay
does not measure other live graphs or memory bandwidth contention on
shared accelerator memory. The same host-only code works with separate
device memory. Keep the Python path until the combined control, coverage,
deadline, memory, save and continuation checks pass.
