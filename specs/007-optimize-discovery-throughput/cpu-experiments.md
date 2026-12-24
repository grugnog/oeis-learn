# Additional CPU experiments for Spec 007

[Tasks](tasks.md#phase-13--establish-independent-cpu-controls) · [Criteria](contracts/trials.md) · [Phase 12](cache-architecture.md)

[Decision summary](results.md#phases-1315--nine-local-experiments) · [Repeat the controls](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-15-cpu-checks)

## Frozen design

Use `77323c52` as the starting point. Keep the ordinary wheel as an
independent oracle and the Phase 12 optional wheel for isolated comparisons.
Use one numerical thread. Measure release builds separately from tests and
compilation. For each comparison start with three fixed-work pairs in
AB, BA, AB order, or forward, reverse, forward in a larger matrix.
Use elapsed cost for fixed work except where noted below. Compare median
paired reduction with both 3% and reference range divided by its median.
Time setup and maintenance separately when excluded, retain failed runs
and treat a missing guard as inconclusive. No component can grant a
whole-system speedup. Keep a slower prerequisite only with a stronger
qualifying combination. Keep the reference on a tie.

| Experiment | Main measure and comparison |
| --- | --- |
| 1. Exact execution reuse | Time through verified results for repeated, partially overlapping and distinct positions. Compare local, transferred and shared work. |
| 2. Fresh Wasmtime | Time per fixed sequence with cold and hot preparation separated. Preserve fresh instances and charged calls. |
| 3. Compilation | Wall through first results and repeated use across independent workers with setup and eviction. |
| 4. Native admission | Time through evidence on identical ordered direct and cross checks. Preserve progress and publication cut points. |
| 5. Identities | Construction through lookup or publication, including serialization and validation. |
| 6. Cache service | Time to last synchronous reply on identical private records. Check read/write tails and restart. |
| 7. Fitting | Time per original development request, verified assignments and binding differences. No held-out scoring or change of incumbent. |
| 8. Memory traffic | Time through delivery and logical bytes copied. Count CPU and resident memory separately. |
| 9. Worker scheduling | Coordinator and helper CPU per completion with throughput and per-route refill tails. |

The prior CPU publication tape had 111 complete comparisons on one vector
of 38 indices, 64 distinct pairs and seven proposed executables. Even
the 47 qualification records all covered 38 positions. Test larger and
adverse cases independently. Vary the length, sign, gaps, computation
cost, stopping point, degree of overlap and state of the durable cache.
Use immutable exact program results only with matching guest, bindings,
limits and signed positions. Keep source and policy checks, ordered
coverage, independent qualification and once-only credit. Never make
held-out answers visible to generation. Keep evidence for failures.

Integrate only locally credible options on the same private 40-page CPU
fixture with both managers. The generated panels measure sensitivity.
Neither corpus represents the workstation distribution. Preserve original
builds and archived results. Never attach probes to ordinary training.

### Scope and provenance

All nine experiments ran locally on Linux with four logical CPUs and a
16 GiB memory limit. Use the [Phase 12 build and inputs](results.md#phase-12--local-cache-and-execution).
The frozen code at `77323c52` matches the runtime in `16c7fe00`. Recheck
the 206 publications, 111 comparisons and the existing output and
database signatures before comparing new arms. The word *captured*
here means a private CPU replay of the 40-page fixture. The HIP review
contains aggregate counts, insufficient to recreate that request stream.

Run timed schedules one at a time. The VM still shows considerable
variation. Unless stated otherwise each percentage summarizes three
within-pair differences and each tail is the median of per-run tails.
The tests and the measurements have separate purposes. A matching result
on every replay supports correctness on those inputs. A faster isolated
loop only warrants a downstream test.

## Component evidence

### Visible execution reuse (T236)

Reconstruct the 111 completed changed comparisons from the T219 tape.
The Rust release pilot used the Phase 12 trial runtime with 32 programs,
resolved imports and compiled modules ready. Replay the original program
on the recipient's 19 visible positions, then compare the two frozen
programs over 38 positions. Match every reported comparison field.
Separately test 48 pairs of equivalent additions with distinct literals
on sparse signed indices. Use visible positions `3i − 21` for i from
0 to 19. Start the 40 comparison positions at i = 0, 10 or 20. These
stress panels vary overlap independently of catalog admission policy.

Each timed arm starts with empty visible and indexed answers. Include
scoring, the worker's 32-entry visible cache, any additional serialization
and transfer, comparison and output checking. One process either runs
both stages normally (S) or passes a typed answer directly (L). Two
processes use a synchronous Unix socket for lookup IDs with no answer
transfer (D), a checked answer packet on that socket (T), or immutable
records in a private 64 MiB LMDB map (M). Both processes already have
the jobs. The reader checks the full identity, answer and checksum.
Compare L with S and T/M with D. Run S L D T M, reverse, then forward
for each row. Elapsed milliseconds follow in repetition order.

| Workload | S | L | D | T | M |
| --- | --- | --- | --- | --- | --- |
| Captured | 287 / 193 / 219 | 152 / 164 / 141 | 227 / 235 / 198 | 179 / 145 / 150 | 194 / 174 / 145 |
| 20 overlaps | 219 / 216 / 194 | 144 / 206 / 178 | 262 / 229 / 209 | 199 / 179 / 181 | 214 / 175 / 257 |
| 10 overlaps | 222 / 289 / 212 | 218 / 210 / 184 | 231 / 211 / 236 | 195 / 269 / 212 | 192 / 200 / 196 |
| No overlap | 254 / 241 / 315 | 273 / 249 / 229 | 227 / 302 / 231 | 287 / 253 / 234 | 235 / 268 / 226 |

- All 3,825 comparisons agreed. Of 2,109 visible positions in the
  captured comparisons, 798 already hit the comparison cache. Actual
  comparison executions fell from 3,002 to 1,691. Transferred and shared
  records each used 376,704 additional payload bytes per pass. Median
  paired savings were 35.51% locally against 43.07% spread and 24.46%
  transferred or 25.72% shared against 16.11% spread. Setup outside the
  clock for the captured panel was 306 ms for one process and 608 ms for
  both including the map, with 4 ms for child shutdown.
- With ten overlaps the map saved 16.86% against 10.90% spread. No
  candidate cleared both thresholds on either other generated panel.
  Zero overlap saved zero executions. Three independent Rust probes
  covered stale scope, changed program, guest, binding and limits,
  interrupted answers, corrupt packets, first loss, partial reuse and
  independent qualification on all 38 positions.
- This pilot assumes an immediately available successful visible result
  for every comparison. Actual queueing, competing work and fan-out can
  remove that advantage. In a separate model, assign visible and both
  admission routes round-robin to twelve workers in the original
  submission order with a 32-entry FIFO per worker and reset at each
  catalog region. Only 24 of the 111 comparisons found matching ground
  and prompt pairs locally, eight if also requiring the same entry ID.
  The model ignores in-flight work. It cannot predict actual hit rates.
- Drop the cross-process prototypes. They would impose copy or map
  costs even on jobs that later hit durable evidence. The integrated
  trial instead consults the existing worker's visible results when the
  comparison actually runs. Require an exact visible score, ordered
  prefix, ground, full executable and limits under the built-in guest.
  Seed only the original program's bounded answer cache. Charge indexed
  hits on actual calls, leave visible scoring counters untouched and
  preserve the caller's source checks and independent qualification.
  No result flows back to scoring from a held-out check.

### Fresh Wasmtime execution (T237)

Use a stand-alone release harness derived from the runtime and candidate
validator at `77323c52`, Wasmtime 51 and the frozen guest from the Phase 12
trial wheel. Compile all controls with pooling support but select the
allocator separately. Compare every index, outcome and value against the
ordinary fresh linker using this guest. The harness first rejected a
deliberately changed outcome. Include low and zero fuel, denied memory
even when fuel is zero, an invalid index, a reordered import pair, a zero
literal, wide signed products and rejection of malformed modules.

On the captured panel execute both programs in each of the 111 completed
comparisons, 8,436 fresh positions. The generated panel adds 11,305
positions. Evaluate a large negative literal at lengths
20, 100, 1,000 and 10,001 with indices starting at −17 and stepping by three,
a loop across −10 through 109 and a square on 64 negative indices near −2⁶⁰⁰.
Use a new runtime per arm. Time engine and guest startup, then all
preparations and executions twice, in milliseconds. The second pass reuses
compiled candidates. No result memoization on either pass. The primary
metric is the fixed second pass. Rows in order, reverse, then forward.

The control uses Phase 12 resolved imports. Compare the ordinary linker,
resolving guest export positions by module, pre-encoding literal magnitudes
and signs without changing a charged call, both changes, collecting each
ordered vector via `Runtime::run`, the pooling allocator (four core slots,
two memories, two tables), Cranelift optimization levels None and
SpeedAndSize versus Speed, and pooling with both preparation changes.
Each evaluation creates its own Store and guest and observes the original
limits. Vector collection for the timing test never authorizes running past
the stopping point of a real comparison or qualification.

**Recorded programs**

| Arm | Startup | First | Repeat | Repeat saving |
| --- | ---: | ---: | ---: | --- |
| pre | 507.4 / 234.9 / 211.3 | 547.9 / 711.1 / 480.2 | 467.4 / 365.9 / 355.7 | Spread 30.5% |
| default | 207.2 / 215.8 / 368.5 | 546.3 / 508.8 / 601.7 | 623.3 / 386.0 / 434.9 | −33.3 / −5.5 / −22.3% |
| host | 219.2 / 189.5 / 212.5 | 525.8 / 712.4 / 473.9 | 468.1 / 366.0 / 492.1 | −0.1 / −0.0 / −38.4% |
| literal | 245.7 / 192.2 / 211.8 | 702.2 / 428.5 / 442.7 | 414.1 / 319.8 / 360.1 | 11.4 / 12.6 / −1.3% |
| both | 229.0 / 210.6 / 188.5 | 472.1 / 639.9 / 458.5 | 373.8 / 388.8 / 431.9 | 20.0 / −6.3 / −21.4% |
| batch | 226.0 / 259.0 / 204.1 | 684.0 / 565.2 / 440.7 | 358.3 / 373.3 / 322.2 | 23.3 / −2.0 / 9.4% |
| pool | 192.7 / 218.2 / 183.5 | 358.4 / 642.6 / 352.8 | 462.5 / 309.1 / 288.7 | 1.1 / 15.5 / 18.8% |
| none | 146.3 / 162.4 / 128.8 | 732.9 / 497.7 / 680.7 | 401.8 / 413.4 / 455.4 | 14.0 / −13.0 / −28.0% |
| size | 221.1 / 186.8 / 252.5 | 465.5 / 666.7 / 490.2 | 362.4 / 371.8 / 473.8 | 22.5 / −1.6 / −33.2% |
| combo | 386.3 / 183.1 / 222.0 | 381.7 / 353.2 / 441.5 | 274.2 / 264.0 / 302.7 | 41.3 / 27.9 / 14.9% |

**Generated stress**

| Arm | Startup | First | Repeat | Repeat saving |
| --- | ---: | ---: | ---: | --- |
| pre | 296.1 / 211.1 / 224.0 | 601.0 / 640.0 / 516.7 | 513.3 / 525.4 / 519.7 | Spread 2.3% |
| default | 220.4 / 219.8 / 210.4 | 742.7 / 562.2 / 573.1 | 793.5 / 572.3 / 603.8 | −54.6 / −8.9 / −16.2% |
| host | 259.9 / 247.7 / 208.5 | 543.4 / 546.7 / 544.0 | 559.8 / 555.0 / 517.0 | −9.1 / −5.6 / 0.5% |
| literal | 199.4 / 206.3 / 304.3 | 508.1 / 609.5 / 574.9 | 528.9 / 725.4 / 536.4 | −3.0 / −38.1 / −3.2% |
| both | 212.9 / 185.3 / 214.8 | 589.7 / 452.0 / 515.0 | 586.5 / 593.3 / 600.3 | −14.3 / −12.9 / −15.5% |
| batch | 229.3 / 242.3 / 210.9 | 529.2 / 768.6 / 549.5 | 620.8 / 835.4 / 516.3 | −20.9 / −59.0 / 0.7% |
| pool | 559.7 / 183.7 / 246.3 | 622.6 / 534.3 / 441.0 | 517.3 / 506.5 / 430.9 | −0.8 / 3.6 / 17.1% |
| none | 175.0 / 138.5 / 138.9 | 779.5 / 473.4 / 493.0 | 636.2 / 498.3 / 484.4 | −23.9 / 5.2 / 6.8% |
| size | 271.3 / 256.4 / 187.2 | 660.9 / 660.7 / 585.8 | 967.7 / 522.4 / 562.5 | −88.5 / 0.6 / −8.2% |
| combo | 368.4 / 329.6 / 226.1 | 829.8 / 581.1 / 445.1 | 464.3 / 485.0 / 448.1 | 9.6 / 7.7 / 13.8% |

Every arm agreed with the oracle. Across the two panels, ten arms,
three repetitions and two passes this covers 1,184,460 fresh positions,
including repeated work. Pre-resolving guest exports or pre-encoding
literals separately, collecting a vector and changing Cranelift settings
failed to give a consistent warm improvement. The combination of pooling
and both preparation changes saved a paired median 27.9% on the recorded
programs against 30.5% spread. On the generated tasks it saved 9.6%
against 2.3%. Pooling alone saved 15.5% and 3.6% respectively. Cold
startup costs vary substantially. Keep the primary findings separate from
a longer follow-up with the setup amortized.

#### Sustained execution check

The short recorded panel left pooling ambiguous. For a separate duration
test pin one worker to logical CPU 2. Run both panels back to back
(19,741 positions), then repeat that sequence five times in the same
runtime. Compare all 98,705 results per warmed arm against the oracle.
Include result verification and disposal in the warm interval. Record
startup and cold execution separately. Check malformed guests and a
well-formed guest missing the ABI with the reference fallback for
nonstandard guests. Keep the previous order convention and clocks.
This follow-up tests amortization in a steady worker, leaving the
earlier cold and warm evidence unchanged.

| Arm | Startup | Cold | Five warm passes | Warm saving |
| --- | --- | --- | --- | --- |
| pre | 312.5 / 239.9 / 261.1 | 1023.8 / 1031.6 / 1118.7 | 4932.6 / 5282.9 / 4861.5 | Spread 8.5% |
| pool | 233.6 / 251.0 / 262.7 | 894.8 / 862.2 / 871.0 | 4337.0 / 4437.6 / 4096.3 | 12.1 / 16.0 / 15.7% |
| combo | 312.8 / 241.6 / 254.0 | 931.6 / 932.8 / 884.8 | 4363.7 / 4217.0 / 4399.5 | 11.5 / 20.2 / 9.5% |

The pooled allocator saved 15.7% of warm time against 8.5% spread.
The combination saved 11.5% against the same control. Relative to
pooling alone its changes were −0.6%, +5.0%, −7.4% against 7.9% spread.
Drop the extra preparation changes. Median teardown costs were 2.0,
1.4 and 2.4 ms respectively in table order. The combined cold and
warm passes matched all 1,066,014 positions across these nine arms.

On 64-bit Linux the post-pass process sizes from `/proc/self/status`
were 31.3, 8319.6 and 8319.6 MiB of virtual address space at the median.
Resident sizes were 24.5, 24.5 and 24.4 MiB. These snapshots exclude
the transient memory peak. Wasmtime reserves address space to support
the full wasm32 limits. Avoid imposing an artificial smaller guest
limit. Four core instance slots, two memories and two tables suffice
for the private worker's sequential calls. One live Store uses two
instances, the guest and the validated candidate. Each index receives
new instances and independent fuel and memory limits.

Advance only pooled allocation to a downstream control. Require a
64-bit host, the built-in guest and explicit opt-in from the optional
worker. Keep the old allocator for historical guests and the earlier
two-argument control. Sharing the allocator with arbitrary concurrent
callers could exhaust its fixed slots and introduce spurious failures.
Do not extend this measurement to such a configuration.

### Compiled code reuse (T238)

Use a single-threaded Linux parent with no active evaluations. Compare
four independent cold runtimes with inheriting a compiled guest, then
with inheriting both guest and candidate modules. Inheritance uses
fork and copy-on-write pages only within the same process family.
The parent prepares valid modules using the ordinary validator. There
is no storage or deserialization of native code. Check incompatible
ABI and invalid bytes, kill a child and verify that the parent can
still execute the original module correctly.

Process 222 requests for the first index of each captured executable,
twice per arm. Use either every fourth request per worker or every
request in every worker. The second stress case deliberately maximizes
sharing. Start with the same requests resident in every arm. Include
parent compilation, worker startup, contention, result checks, teardown
and final wait in the total. Report setup separately, already included
in that total. Training threads, Python and HIP are absent. Order follows
the tables, then reverse, then forward. All times are milliseconds.

**Striped requests**

| Arm | Setup | Full | Full saving |
| --- | ---: | ---: | --- |
| independent | 0.0 / 0.0 / 0.0 | 373.4 / 421.2 / 426.6 | Spread 12.6% |
| guest | 243.7 / 238.2 / 254.2 | 313.1 / 304.3 / 338.6 | 16.2 / 27.8 / 20.6% |
| full | 369.9 / 354.8 / 402.1 | 392.0 / 382.7 / 420.6 | −5.0 / 9.2 / 1.4% |

**Duplicated requests**

| Arm | Setup | Full | Full saving |
| --- | ---: | ---: | --- |
| independent | 0.0 / 0.0 / 0.0 | 447.6 / 609.4 / 482.7 | Spread 33.5% |
| guest | 219.8 / 217.7 / 217.7 | 366.3 / 401.0 / 381.3 | 18.2 / 34.2 / 21.0% |
| full | 297.7 / 303.0 / 301.2 | 334.0 / 351.0 / 342.1 | 25.4 / 42.4 / 29.1% |

For the per-worker module LRU compare 128, 32 and 256 compiled entries.
Use one runtime with an already compiled guest. Exercise the 222 recorded
requests and, separately, a deliberate eviction cliff with 192 valid,
distinct custom sections of the same module. Each pass includes one fresh
execution and an answer check per request. The second pass is primary.

**Recorded modules**

| Capacity | First | Repeat | Repeat saving |
| --- | ---: | ---: | --- |
| 128 | 96.2 / 114.3 / 126.7 | 9.5 / 9.7 / 16.3 | Spread 70.1% |
| 32 | 131.2 / 124.9 / 129.8 | 127.9 / 164.3 / 114.6 | −1245.8 / −1590.2 / −602.4% |
| 256 | 105.5 / 107.2 / 111.9 | 10.3 / 9.5 / 11.0 | −7.9 / 2.7 / 32.8% |

**Eviction cliff**

| Capacity | First | Repeat | Repeat saving |
| --- | ---: | ---: | --- |
| 128 | 231.9 / 244.0 / 357.9 | 265.3 / 296.0 / 286.8 | Spread 10.7% |
| 32 | 323.5 / 227.9 / 265.8 | 286.6 / 249.2 / 206.1 | −8.0 / 15.8 / 28.1% |
| 256 | 232.4 / 232.5 / 224.3 | 19.1 / 9.7 / 13.1 | 92.8 / 96.7 / 95.4% |

All replies matched, including after capacity pressure and worker
interruption. Sharing just the guest reduced striped cold wall time by
20.6% against 12.6% spread. Compiling all modules before launch saved
only 1.4%. On duplicated requests, corresponding reductions of 21.0%
and 29.1% fell within 33.5% spread. Median per-child repeat passes on
striped work took 2.8, 3.2 and 3.1 ms respectively. The opportunity is
primarily at startup. Forking a live multithreaded Python or accelerator
process is unsafe. Adding a single-threaded launcher to preserve only a
fraction of a second at startup has little value in steady training.
A trusted launch service would also need revision pinning, operator
visibility and reliable replacement. Drop this prototype.

The 256-entry variant improved the deliberately oversubscribed case
by more than 90%. The observed corpus has only 70 distinct modules.
It gave no convincing benefit there. A 32-entry cap incurred repeated
compilation. Keep 128 entries pending observed churn across more than
128 live modules. No persistent or deserialized native code was added.

### Typed admission (T239)

The [measurement revision](https://github.com/grugnog/oeis-learn/commit/8ac48dbe9c96f9ccf2446043f21378fc29f774ac)
contains the optional Rust path and its comparison tests. Validate the
grounding and package, normalize once, and keep both typed programs
through comparison and the independent qualification of the selected
program. Return tokens and thresholds to Python for publication. Keep
Python in charge of durable identities, stale-source checks, progress,
observer transitions and retry. Falling back before the first selection
is safe. Replaying an already published event could award credit twice.

Start each arm with an empty private store and a fresh runtime configured
for the existing four programs and ordinary imports. Run the Phase 11
ordered 160 direct and 86 cross jobs, repeat on the populated store,
then close and reopen the database in the same process and repeat.
Separately run the eleven generated cases. Measure first call through
last return including callback collection. Check complete outputs, event
order, cumulative counters, database integrity and sorted durable bytes
outside the timed interval. Compare with the original captured receipts
and the generated formulas. The table shows elapsed milliseconds in
order, median thread CPU, reference spread and median paired savings.

| Panel | State | Python | Typed | CPU Python / typed | Spread | Saving |
| --- | --- | --- | --- | --- | ---: | ---: |
| Captured | Empty | 1128 / 1196 / 1090 | 1207 / 1398 / 1101 | 999 / 1083 | 9.45% | −7.01% |
| Captured | Warm | 366 / 311 / 325 | 294 / 340 / 263 | 325 / 294 | 16.86% | 19.16% |
| Captured | Reopened | 360 / 349 / 313 | 388 / 372 / 279 | 349 / 372 | 13.55% | −6.61% |
| Generated | Empty | 1548 / 1420 / 1392 | 1427 / 1415 / 1378 | 1388 / 1370 | 11.00% | 0.97% |
| Generated | Warm | 34.6 / 36.8 / 30.4 | 34.8 / 41.3 / 33.7 | 34.7 / 34.8 | 18.43% | −10.64% |
| Generated | Reopened | 39.4 / 40.9 / 37.7 | 36.7 / 46.1 / 33.1 | 39.5 / 36.7 | 8.27% | 7.05% |

All 4,626 admissions matched across both arms and all passes. The
captured sequence produced 324 then 230 and 230 callbacks and 206 rows.
It consumed 6,080 indexed hits and 4,142 executions. The generated
sequence gave 122 then 22 and 22 callbacks and 30 rows, with 45,605
hits and 21,682 executions. Indexed counts are cumulative. Durable
repeats did no further indexed work. Focused checks included stale
packages, historical budgets, missing source, interrupted rewrite,
observer order, original and simplified programs and changed prompts.

The warm saving did not transfer to the reopened store. On empty
captured data the median within-run direct p99 rose from 19.9 to
26.7 ms. Keeping typed programs still incurs Python calls, canonical
serialization and independent publication. The integrated comparison
tests whether the extra path earns its cost through visible reuse.

### Compact identities and decoded results (T240)

Use all 111 exact comparison records in a release Rust process. Start
from the two compiled byte arrays and the canonical spans around them.
Compare decimal JSON construction, two length-prefixed byte strings,
and five interned spans with equality on the complete bytes. In the
last arm retain the immutable decoded result too. Recreate and verify
the original canonical bytes at insert. On every hit require the right
row, recheck SHA-256 over the canonical identity and original payload
and check coverage, stop reason and recovery fields.
Each arm looks up every key 100 times, with 421,800 covered positions.

| Representation | Logical bytes | Fill ms | 11,100 hits ms | Paired hit saving |
| --- | ---: | --- | --- | ---: |
| Canonical | 389,496 | 2.30 / 1.17 / 1.44 | 98.74 / 97.35 / 94.46 | Spread 4.40% |
| Binary | 241,578 | 0.86 / 0.81 / 1.11 | 60.17 / 57.24 / 64.28 | 39.06% |
| Interned | 92,668 | 0.83 / 0.77 / 1.10 | 61.89 / 59.85 / 59.31 | 37.32% |
| Interned and decoded | 92,668 | 0.75 / 0.90 / 0.66 | 43.57 / 44.00 / 44.08 | 54.80% |

These logical key bytes include the interned data once. They exclude
the canonical copy, hash tables, allocator overhead and decoded values.
The best saving is about 4.8 µs per hit in this deliberately hot loop.
This excludes Python conversion, preparing inputs and durable I/O.

For the full boundary, use all 206 publications with the Phase 12
broker, a 256 MiB private map, no duplicate wait, one client and
30 populated passes. Test canonical encoding on demand, a bounded
256-entry pool with full equality after hashing, and an immutable
prepared handle built before publication. Include handle construction
and validate each of the 6,180 hits. Reopen and check every record with
the existing SQLite reader. All nine runs agreed. Forced collisions,
mutation of the caller's input, changed stage and eviction also passed.

| Key | Prepare ms | Publish ms | Hits ms | Total ms |
| --- | --- | --- | --- | --- |
| On demand | 0.11 / 0.87 / 0.05 | 194 / 202 / 198 | 321 / 638 / 402 | 515 / 840 / 600 |
| Pool | 0.06 / 0.11 / 0.11 | 198 / 207 / 474 | 319 / 331 / 894 | 517 / 538 / 1368 |
| Fixed | 7.76 / 10.00 / 8.67 | 174 / 199 / 297 | 90 / 87 / 175 | 272 / 296 / 481 |

Interning after reconstructing a key cost 0.52% more overall. Even a
perfectly reused handle saved 47.23% against 54.24% reference spread.
In normal admission the package, source and ordered positions must
first be validated. Retain the Phase 12 prepared handle for a known
request. Drop the additional pool and private binary formats. No
canonical key, fingerprint, receipt or recovery format changes.

### Native owner and direct WAL reads (T241)

The release Rust pilot replaced the Python event loop with one process
polling nonblocking Unix sockets. It used the T231 transaction code,
the same framing and one in-flight operation per peer. Rotate the first
peer each poll, allow 64 peers and batch up to 32 complete frames with
at most 16 MiB of payload. Keep the caller's full-key validation, WAL,
FULL synchronous commit before reply and conditional repair. Disable
duplicate suppression on both sides. The two LMDB arms also used the
same 256 MiB map and invalidation order. Only the direct-read pilot used
ordinary WAL locking so workers could open private read-only connections.
It kept no mirror. Every write still went through the Rust owner.

Reuse the 206 T219 records, striped over one or twelve clients. Time
first call through last return on a new database, then ten complete
read passes. In a separate new database mix a miss, a put and two hits
per record. Every call checked its expected reply. Run rows in order,
reverse, forward at each client count. P and N denote Python and Rust
owners without a map, D uses direct reads and +L adds LMDB. Times are
milliseconds. The last column reports median per-run mixed p99 read and
write times. Summed mixed CPU includes the helper at OS tick resolution.

| Clients | Owner | Write | Warm | Mixed | Mixed CPU | Read / write p99 |
| ---: | --- | --- | --- | --- | ---: | ---: |
| 1 | P | 167.8 / 252.9 / 132.0 | 464.8 / 333.4 / 332.9 | 338.0 / 385.7 / 390.1 | 265.6 | 1.25 / 2.61 |
| 1 | N | 344.8 / 397.7 / 136.6 | 156.3 / 407.0 / 307.5 | 259.8 / 276.1 / 273.8 | 126.8 | 0.54 / 2.04 |
| 1 | D | 312.4 / 197.3 / 174.6 | 152.5 / 146.7 / 151.6 | 292.4 / 388.7 / 209.3 | 119.6 | 0.34 / 3.48 |
| 1 | P+L | 202.6 / 265.4 / 178.6 | 125.3 / 118.7 / 124.0 | 409.7 / 525.0 / 358.7 | 270.0 | 1.35 / 5.18 |
| 1 | N+L | 190.4 / 181.2 / 184.0 | 121.4 / 248.1 / 120.6 | 307.0 / 279.0 / 239.2 | 142.1 | 0.51 / 2.61 |
| 12 | P | 123.7 / 67.1 / 103.7 | 149.1 / 113.7 / 186.1 | 227.8 / 175.5 / 154.1 | 223.9 | 8.44 / 6.96 |
| 12 | N | 48.8 / 37.1 / 38.8 | 79.6 / 97.6 / 85.5 | 139.8 / 131.5 / 131.0 | 174.6 | 3.94 / 4.66 |
| 12 | D | 66.8 / 44.2 / 62.3 | 68.3 / 57.5 / 60.4 | 65.5 / 189.7 / 74.2 | 143.0 | 0.69 / 7.17 |
| 12 | P+L | 91.3 / 99.9 / 100.6 | 57.0 / 52.0 / 59.5 | 142.3 / 115.3 / 136.2 | 182.8 | 4.84 / 6.65 |
| 12 | N+L | 43.8 / 55.5 / 45.5 | 49.2 / 59.2 / 52.8 | 112.7 / 94.9 / 127.4 | 162.8 | 5.33 / 5.88 |

- At twelve clients the native owner saved 60.53% on writes versus
  54.67% control spread. With LMDB the saving was 52.02% versus 9.26%.
  Write p99 fell from 12.24 to 3.82 ms and from 8.02 to 4.03 ms
  respectively. One-client writes without a map cost 57.24% more by
  paired median and p99 rose from 2.65 to 4.73 ms.
- The native owner saved 28.42% on one-client mixed work versus 13.49%
  spread. At twelve clients, mixed savings were 25.05% without a map
  and 17.69% with one, both smaller than control spreads of 42.04% and
  19.84%. Direct WAL saved 51.85% versus P in twelve-client mixed work
  but its own range was 167.36% of its median. Its mixed write p99
  increased. The cheaper read path also relinquishes SQLite's exclusive
  writer fence, so it requires strict ownership of a private file.
- Median mixed setup ranged from 141 to 298 ms with one client, 611 to
  756 ms with twelve. Median shutdown was 40–86 and 133–190 ms.
  Setup includes spawning workers. The standalone Rust binary avoided
  the Python owner interpreter. These costs are outside the table.
- All 60 independent SQLite reopens matched integrity, fingerprints,
  identities, values and the expected database digest. Separate tests
  checked partial and oversized frames, a slow peer, large replies,
  forced collisions, conflicting repairs, malformed values, writer death
  after acknowledgement and restart in all three native arrangements.

**Integration check.** Repeat T233 on the Phase 12 release trial wheel
with the Rust worker manager, original indexed execution, detailed probes
and the same 1/1/4 split. R is the existing worker-local reference.
The first attempt stopped in D warm-up. The private direct-read adapter
expected a path object and received a string from the worker. Earlier
mixed / burst / repeat times for R, P and N were 778 / 610 / 231,
693 / 714 / 385 and 712 / 578 / 318 ms. Exclude the incomplete schedule.
Normalize the worker path, repeat the failure tests with strings, then
run all six arms in order, reverse and forward. All 18 groups matched
the existing signatures, 9,144 independent checks and 220-row reopen
digest. The last two columns are median burst p99 arrival through owner
collection by route and median setup through shutdown. All times in ms.

| Owner | Mixed | Burst | Repeat | Direct / cross p99 | Total |
| --- | --- | --- | --- | --- | ---: |
| R | 685 / 678 / 639 | 584 / 645 / 682 | 301 / 289 / 230 | 88.0 / 91.7 | 2180 |
| P | 818 / 637 / 784 | 628 / 646 / 630 | 315 / 305 / 298 | 77.8 / 72.4 | 2780 |
| N | 688 / 763 / 646 | 651 / 1019 / 863 | 290 / 264 / 278 | 305.1 / 88.4 | 2725 |
| D | 635 / 613 / 653 | 514 / 571 / 601 | 448 / 441 / 256 | 76.9 / 58.3 | 2398 |
| P+L | 680 / 755 / 741 | 545 / 581 / 602 | 286 / 226 / 531 | 69.5 / 82.6 | 2549 |
| N+L | 892 / 757 / 737 | 510 / 865 / 570 | 285 / 224 / 243 | 80.3 / 57.4 | 2431 |

D saved 7.30% in mixed work versus 6.68% R spread. Its burst saving
of 11.85% missed the 15.24% spread and the populated repeat cost 49.21%
more. Direct repeat p99 increased from 35.75 to 48.45 ms. N took 36.83%
longer than P on bursts and direct p99 rose to 305 ms. N+L saved 5.33%
on bursts versus 9.83% P+L spread. All service arrangements cost more
than R over these short pool lifetimes, including setup and shutdown.
The standalone binary did not include the optional duplicate wait.

Keep T231 as the comparison control and remove these additional pilots.
Reopen a dedicated native writer with direct reads if a longer capture
shows sustained concurrent writes and few repeat hits. Require a safe
single-writer fence, matched full lifetimes, unchanged recovery, and
separate sparse and burst tails before recommending the deployment cost.

### Bounded fitting (T242)

Built a local release-mode Rust extension from the current fit, typed
parser, substitution, evidence cache and PyO3 fitting code. Count actual
`Solver::check` calls after presolve. Keep the existing 1,000,000-unit
check and 30-second started-fit deadline. The new pass forms a polynomial
of degree at most two over the first one or two slots. It handles shifted
squares, linear and quadratic combinations with index-dependent
coefficients, and a second slot that can be eliminated linearly. It
detects contradictory rows even for products. Require an exact integer
discriminant, divisibility and agreement with every selected row. Return
only a unique solution. Ambiguity, an underdetermined slot or an exceeded limit
falls through to the existing route.

Cap the pass at 20 positions, 63 visited nodes per position, 4 KiB of
canonical source, 27-bit inputs, coefficients and roots, with signed
128-bit intermediates. Reject unsupported shapes from the pass. An
optional 128-entry, 2 MiB FIFO stores immutable coefficient rows by
complete source and ordered selected indices. Apply targets afresh on
every use. The ordinary scoped result cache remains separate.

The negative control deferred a shifted square with a unique solution.
With and without coefficient reuse, 39 directed cases per mode yielded
26 bindings, five contradictions and eight deferrals. Check every binding
by reconstructing and executing the frozen program. Include swapped
slots, changed targets, large integers, differing index sets, ambiguity
and signed roots. Preserve the incumbent solver and routing for training.

Use a fresh Python worker manager per arm with one fast, one solver and
one check worker. Warm each fitting lane once. Measure first submission
through last receipt with width two or release all at once. Include
serialization, queueing, the existing cache and callbacks, and check
every parameterized solution independently with `trial_fitting.verify`
outside timing. Compare **B** (incumbent), **F** (first pass before
deferring non-fast work), **S** (first pass in the solver worker), and
**M** (S with coefficient reuse). Run forward, reverse, forward.

Keep these development panels distinct.

- Freeze all 822 pre-routing requests from the 40-page CPU replay. There
  are 135 subset retries including 74 entering directly at the solver,
  254 repeated request identities and 380 no-slot proposals. Include
  those proposals in time and exclude them from the solve denominator.
  Replay existing subsets unchanged independently of earlier results.
- Generate eight variations of each of ten stress families. Use signed
  indices, shifted squares, index-dependent quadratics, linear elimination,
  inconsistent variants, products, ambiguous roots, 23/25-node affine
  programs and unsupported control. All 80 requests start in the fast lane.

All times are milliseconds. Elapsed is ordered by pair. The reference
column gives spread for B and median paired time saved for each alternative.
Per input gives median elapsed and CPU summed across owner and worker
tasks. Tails use median per-run p95 and p99
from submission to collection in each lane. Setup includes warm-up.

| Panel and width | Arm | Elapsed | Reference | Wall / CPU per input | Fast p95 / p99 | Solver p95 / p99 | Setup / close |
| --- | --- | --- | ---: | ---: | --- | --- | --- |
| Fixture 2 | B | 535.1 / 529.5 / 378.1 | 29.7% spread | 0.644 / 0.747 | 1.13 / 2.50 | 2.33 / 5.70 | 179 / 8 |
| Fixture 2 | F | 412.0 / 594.3 / 431.1 | -12.2% | 0.524 / 0.620 | 1.01 / 3.18 | 2.12 / 5.91 | 184 / 10 |
| Fixture 2 | S | 421.1 / 396.6 / 460.3 | 21.3% | 0.512 / 0.600 | 0.87 / 1.96 | 2.24 / 6.22 | 186 / 8 |
| Fixture 2 | M | 385.8 / 416.6 / 436.2 | 21.3% | 0.507 / 0.574 | 0.88 / 1.27 | 1.93 / 6.70 | 200 / 8 |
| Fixture 822 | B | 311.7 / 201.5 / 218.0 | 50.6% spread | 0.265 / 0.485 | 149.69 / 154.29 | 87.79 / 91.17 | 183 / 10 |
| Fixture 822 | F | 296.2 / 194.8 / 242.6 | 3.3% | 0.295 / 0.534 | 207.97 / 212.05 | 82.05 / 84.03 | 173 / 7 |
| Fixture 822 | S | 242.7 / 290.4 / 247.8 | -13.7% | 0.301 / 0.532 | 157.77 / 166.94 | 96.67 / 98.10 | 172 / 9 |
| Fixture 822 | M | 258.5 / 217.9 / 211.0 | 3.2% | 0.265 / 0.513 | 161.80 / 172.97 | 69.01 / 71.32 | 158 / 9 |
| Stress 2 | B | 300.6 / 302.4 / 355.1 | 18.0% spread | 3.780 / 4.078 | 1.06 / 3.68 | 23.92 / 43.83 | 167 / 7 |
| Stress 2 | F | 116.7 / 193.9 / 108.9 | 61.2% | 1.458 / 1.533 | 1.73 / 3.21 | 20.90 / 20.90 | 186 / 8 |
| Stress 2 | S | 146.4 / 173.5 / 123.2 | 51.3% | 1.830 / 2.003 | 1.29 / 4.59 | 8.70 / 39.19 | 177 / 11 |
| Stress 2 | M | 138.3 / 121.4 / 181.7 | 54.0% | 1.729 / 1.972 | 1.49 / 2.76 | 9.47 / 24.63 | 186 / 6 |
| Stress 80 | B | 239.8 / 216.6 / 227.9 | 10.2% spread | 2.849 / 3.371 | 15.12 / 15.51 | 207.69 / 212.32 | 132 / 7 |
| Stress 80 | F | 155.8 / 82.3 / 65.8 | 62.0% | 1.028 / 2.019 | 8.90 / 12.63 | 73.41 / 73.41 | 136 / 7 |
| Stress 80 | S | 230.0 / 94.5 / 171.6 | 24.7% | 2.145 / 2.343 | 11.66 / 12.06 | 144.95 / 150.80 | 191 / 7 |
| Stress 80 | M | 227.8 / 105.8 / 94.7 | 51.1% | 1.323 / 1.627 | 13.08 / 13.56 | 86.93 / 92.12 | 186 / 8 |

**Reject on coverage and behavior.** The fixture had 748 fast starts
with 238 deferrals and 74 direct solver starts. F deferred 236. All
arms completed all requests, with 73 verified parameterized solutions
(66 also matched the full prompt), 253 inconsistencies, 106 unsupported
and ten invalid operations. The original 312-assignment solver cohort
retained 63 verified solutions, 133 inconsistencies and the same 116
unsupported or invalid cases. All 24 fixture runs agreed on every
outcome and binding. F proved just two contradictions in 233 attempts.
S and M proved four in 308. None supplied a new binding or avoided any
of the 25 Z3 checks. The ordinary cache answered 258 stage requests per
run. M had zero coefficient hits. No placement cleared fixture spread.
The wide F run also raised fast p99 from 154 to 212 ms.
Both eliminated dispatches were constant products, `p0*p1` and
`p0*p1+1`, with conflicting targets. All 106 unsupported fixture
requests had 19 positions. Of those, 84 contained a select and 12
contained a loop. These categories can overlap.

The generated panel had 48 verified solutions (40 on the original 72
solver requests), 24 contradictions and eight unsupported conditionals
in each arm. F resolved 32 unique roots and 24 contradictions before
dispatch, leaving 16 solver assignments. S and M handled the same 56
inside the solver lane. Each reduced 32 Z3 checks to eight. M had 58
coefficient hits. F saved 61.2% and 62.0% at the two widths. This mix
deliberately concentrates favorable algebra.

The specialist deferred every ambiguous square. **Even so, changing
earlier queries changed later valid bindings.** In all 18 variant stress
runs, the ambiguous answers at zero-based rows 6, 16, 36 and 76 flipped
from negative to positive with magnitudes 1, 2, 4 and 8. A fresh
unmodified solver process replaying all 72 assigned requests gave
`−1 −2 3 −4 −5 −6 7 −8`. Removing the 32 earlier unique solves,
keeping only the 16 fallback cases, or running the eight ambiguous
cases alone each yielded `1 2 3 4 −5 −6 7 8`. Every root passed
independent WebAssembly execution. Solver history matters even with a
fixed engine, check limit and current ambiguous request.

A fresh unmodified process replaying the fixture directly matched
all six worker controls exactly. Running the stress cases first, then
clearing the ordinary result cache without restarting the solver, kept
assignment membership identical and changed one fixture binding.
Solver-only retry 760 moved from `(0, −6)` to `(−63, 314)`. Both verified
on its single selected position and both failed the full prompt.
Compare controls with matching query history.

The 512 generated signed-coefficient checks produced 328 independently
verified fits, 142 contradictions with no witness in the enumerated
parameter range [−512, 512], and 42 deferrals. Enumeration challenges
a rejection. The algebraic decision still needs its own proof.

A separate template control kept the same shifted-square structure
and 20 ordered indices, changing the expected terms across 512 distinct
slot values from −256 through 255. Run one cold and one exact repeat per arm.
Batch fitting without coefficient reuse took 59.10 / 50.90 / 48.48 ms.
Reuse achieved 511 coefficient hits per arm and took
43.88 / 41.69 / 91.22 ms. The median paired saving of 18.09% missed
20.87% control spread. Exact repeat took 3.48 / 2.70 / 2.84 ms and
3.09 / 3.18 / 7.36 ms respectively. All 6,144 answers matched and
all 512 distinct bindings passed independent execution. The ordinary
exact-result cache already resolved every immediate repeat.

No deadlines expired or recovery occurred. Replaying assigned work
bypasses live capacity admission. Burst pressure measures queued work
only. These development cases cannot establish workstation mix, natural
admission loss, restart behavior or end-to-end benefit. Stop before
pipeline replay, held-out comparison, budget changes or any HIP arm.
Keep all specialist code, counters and experiment drivers outside
production. Preserve Z3, cache policy, routing and existing limits.

### Worker traffic and scheduling (T243–T244)

The Rust supervisor visits every live slot after each poll. The optimized
baseline assembly for `Slot::service` still zeroed **65,536 bytes** before
each attempted read, including idle streams. Six live streams therefore
requested 384 KiB of clearing per pass over the full set. This is a count
of stores in the program. Reuse of cache lines makes it unsuitable as a
DRAM traffic estimate.

Use four private arms built from the same worker modules at `77323c52`
with Rust 1.100.1 and `rustc -O`, the same PyO3 and rustix dependencies,
and the release trial wheel at `16c7fe00` for real fits. Keep queue order,
credits, priority, deadlines, failure handling and the wire header fixed.
Measure in the order below, reverse, then forward, separately with probes
off and with handoff instrumentation.

| Arm | Implementation |
| --- | --- |
| R | Original Rust supervisor and Python owner with packing disabled. Use the same wrapper in all arms. |
| Z | R with level-one zlib packing for pickle bodies of at least 4 KiB when the packed frame body, including its marker, is smaller than seven eighths of the original body. Use the ordinary copy on the other frames. Bound decoded length and reject truncation and trailing data. |
| S | R with one reusable buffer local to the polling thread. Each decoder receives only the bytes its own read returned. |
| P | S with readiness from the latest poll. Service a slot when ready, newly added, given work, or at its deadline. Keep service before expiration and the one-chunk rotation. |

Use a four-core Linux quota and one fast, one solver and four check
processes per pool. Measure
submission through owner collection for one route at a time.
Sparse releases 160 single jobs, burst releases 32 waves of 32, and
sustained releases 1,024 at once. The fast worker executes native fitting,
cycling through the 748 captured fast jobs in order. Check answers against
direct native fits. Use a separate pool with the normal custom handler
interface to return captured solver, visible, direct and cross payloads,
including the assigned cursor and route. This measures transport and
refill without solve or verification cost. The long stress case adds an
ordered vector of 10,001 signed positions to each of 96 direct and 96
cross payloads in waves of 32. Check each result after timing, in job
order for fast fits and by unique cursor for echo replies. Completion
order across concurrent children remains free.
Require exact work, no errors, empty queues and the same healthy child
processes on return. Aggregate CPU includes the owner and Rust relay from
process clocks. Worker CPU uses separate Linux scheduler counters. Measure
refill from continuous eligibility to assignment, separately with probes
enabled. Check wire lengths through the existing frame counters. No route
can compensate for a slower required tail.

All 269,568 deliveries passed these checks, including repeated inputs
and both probe modes.
Elapsed times are raw milliseconds in pair order with probes off.
Savings are median paired reductions versus R. Positive indicates lower cost. The R column
of savings shows control range divided by median. CPU values are separate median
microseconds per job. The wire column gives median MiB sent and received
with probes enabled. These are totals over a fixed workload by route
family, with the long stress panel separate. The relay is already included
in owner CPU. The child column sums the worker processes.

| Work | Arm | Elapsed ms | Saving or spread % | CPU owner + relay | Relay | Children | Wire MiB |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| fit | R | 328.9/301.8/334.2 | 9.84 | 119.81 | 45.99 | 96.16 | 2.28 |
| fit | Z | 307.5/429.4/336.6 | -0.73 | 136.82 | 51.12 | 114.13 | 2.21 |
| fit | S | 361.7/288.0/334.2 | -0.01 | 113.11 | 37.26 | 111.39 | 2.28 |
| fit | P | 274.0/555.4/407.3 | -21.88 | 124.42 | 37.74 | 149.36 | 2.28 |
| echo | R | 1186.5/1098.5/1161.5 | 7.57 | 142.33 | 44.82 | 61.52 | 23.92 |
| echo | Z | 1203.3/1080.4/1043.9 | 1.66 | 154.08 | 46.3 | 66.08 | 22.59 |
| echo | S | 969.8/1164.6/918.7 | 18.26 | 120.56 | 32.4 | 58.75 | 23.92 |
| echo | P | 1080.5/899.1/844.0 | 18.16 | 113.15 | 29.16 | 60.68 | 23.92 |
| long | R | 417.8/481.6/354.3 | 30.46 | 2504.61 | 336.11 | 1555.6 | 26.24 |
| long | Z | 626.4/737.3/654.6 | -53.11 | 3511.81 | 139.07 | 2789.88 | 9.17 |
| long | S | 461.8/334.6/322.4 | 8.98 | 1894.21 | 215.98 | 1645.56 | 26.24 |
| long | P | 400.6/322.3/319.2 | 9.89 | 1956.82 | 214.03 | 1494.28 | 26.24 |

Off-probe setup, including warm-up and a 40 ms settling interval, ranged
from 154 to 332 ms per pool. Shutdown took 10–36 ms. End-of-panel
summed RSS ranged from 196 to 280 MiB and may count shared pages
more than once. Charge these separately from the steady-state panel.
Each regular cell had at least 128 observed refills per arm.
Keep the long stress case out of tail decisions. The next table gives process CPU
by repetition and median within-run p99 for each route. CPU savings
use probes off.

| Load and route | R CPU µs/job | P CPU µs/job | R / Z / S / P refill p99 µs | S CPU saving % | P CPU saving % |
| --- | --- | --- | --- | ---: | ---: |
| sparse fast | 244.5/187.1/306.7 | 251.9/244.7/287.2 | 310.5/316.9/297.0/127.9 | 5.9 | -3.05 |
| sparse solver | 192.4/228.5/279.5 | 148.1/220.6/182.9 | 250.5/271.9/158.5/146.8 | 22.13 | 23.01 |
| sparse visible | 204.1/145.4/207.1 | 241.2/195.6/195.4 | 202.6/159.5/174.2/222.0 | 1.08 | -18.16 |
| sparse admit | 230.1/207.7/293.0 | 232.8/269.6/217.9 | 184.0/212.8/131.0/161.6 | 3.52 | -1.18 |
| sparse cross_admit | 219.9/212.8/281.6 | 259.5/284.4/175.9 | 180.6/370.9/148.0/207.6 | 14.99 | -18.01 |
| burst fast | 127.7/114.7/117.4 | 91.1/151.2/139.8 | 702.5/918.3/768.8/731.4 | 20.85 | -19.07 |
| burst solver | 159.8/224.0/226.4 | 142.5/135.8/81.8 | 716.5/1235.4/1089.9/724.6 | 37.99 | 39.38 |
| burst visible | 90.2/62.3/66.8 | 64.3/79.6/67.2 | 2297.0/4218.2/4193.5/1547.4 | -5.19 | -0.72 |
| burst admit | 109.8/133.8/157.5 | 135.8/116.5/112.8 | 2620.3/1965.1/5274.2/1783.1 | -7.02 | 12.89 |
| burst cross_admit | 144.0/160.3/138.8 | 150.1/104.0/162.1 | 3567.2/2891.1/7009.4/4098.2 | 9.09 | -4.24 |
| sustained fast | 92.5/104.4/95.4 | 86.4/141.3/83.6 | 255.3/428.2/328.2/1321.0 | -2.21 | 6.5 |
| sustained solver | 202.3/171.9/237.2 | 155.0/96.7/79.6 | 544.9/501.9/426.5/370.9 | 28.4 | 43.75 |
| sustained visible | 67.8/60.9/63.6 | 114.6/54.3/57.5 | 14942.2/24123.6/26263.3/17899.5 | 10.51 | 9.64 |
| sustained admit | 163.0/154.7/140.7 | 145.3/115.0/139.5 | 17263.5/25659.3/15254.5/21832.8 | 14.91 | 10.86 |
| sustained cross_admit | 139.7/135.7/161.5 | 127.2/122.4/116.4 | 15073.3/14803.2/14395.8/14131.4 | 30.05 | 9.76 |

**Traffic decision.** Count request framing and copying received bytes
into the decoder once each as a conservative measure of logical copy
traffic. For example, long R copied at least 13.096 MiB outbound plus
13.146 MiB inbound versus 4.558 plus 4.616 with Z. These exclude extracting
each body, Python conversions, allocation, system calls, buffer clearing
and codec passes over the original bytes. Instrumented sizes include
framing and timing fields. No physical bandwidth or device transfer is
inferred. S and P leave lengths unchanged and avoid repeated buffer
clearing. The polling thread initializes its buffer once.

Reject Z. Even the favorable 65% reduction in long wire volume cost
53% more elapsed time and 55% more total CPU. On ordinary fits and echo,
the small change in volume did not clear elapsed noise. A per-frame
decoded limit also leaves the existing per-batch byte ceiling accounting
for packed data. Deployment would require a decoded aggregate bound.

**Scheduler decision.** Filtered polling cut median credited echo read
attempts from 66,773 to 19,997. These counts are attributed to replies
and may charge intervening idle work to the next reply. Relative to S,
P saved 7.68% of echo coordinator CPU and 8.12% of echo elapsed time in
paired runs. Against R, S and P saved 13.98% and 20.51% of echo
coordinator CPU respectively, above the 12.18% control spread. Including
worker CPU leaves 14.92% and 14.15%. The apparent benefit depends on
the workload. On real fast fits, coordinator savings were 6.43% and
−2.92% against 4.79% control spread, below the 10% target. Including
children, CPU increased 11.45% and 21.59%. Seven of 15 regular refill
tails were worse with S, eight with P. In particular, burst direct
refill doubled with S and sustained fast refill rose from 0.26 to
1.32 ms with P. These three-pair results are noisy. Neither candidate
establishes a safe refill improvement. An echo improvement alone cannot
justify a change. Drop both variants, preserve both managers and keep
the existing Rust manager eligible for integrated retest. No added
workstation arm, dependency or permanent probe.

**Validation.** Two private Python tests and four Rust tests passed.
They cover bounded decompression, malformed and trailing data, fallback
on incompressible bytes, preserving shared objects, split and adjacent
frames, stale IDs, isolation between slots sharing a scratch buffer,
readiness and servicing buffered data before expiry.

P also passed 29 selected worker transport, replay and observability
tests, including the 97-job mixed fairness oracle, prefix recovery,
watchdogs, backpressure, growth and replacement. Eight broader tests
were outside this focused run. The first private pytest launcher ran
recursively under Python spawn and was interrupted. Guarding its entry
point fixed the harness. With packing enabled, the original 2 MiB
repeated-byte fixture fit in the socket and failed to induce its required
70 ms send stall. The focused check passed with the same length of
incompressible bytes. The production test remains unchanged.

## Integration

### Generated admission controls (T245)

The [generated panel](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py) uses a
private signed catalog and the actual frozen WASM guest. Eleven
synthetic jobs all have a changed pair requiring a full comparison.
Their frequencies are stress controls. Only each visible prompt
enters the worker job. Python integer formulas and canonical index
digests check every returned position, the comparison count, source,
first wrong value, support, band, eligibility and extension.

| Jobs | Source and arithmetic | Expected qualification |
| --- | --- | --- |
| Three at 20 | Consecutive inputs starting at −13, −3 and 300 with ten positions shared by the first two | Three full matches |
| Four at 100 | Signed stride three, multiplication by −(2²⁵⁶ + 1), a counted loop and a wrong first term | Three full matches and a first-position stop |
| Two at 1,000 | Identical signed coordinates with a changed final value in the second source | Full match and an ineligible 999-term match |
| Two at the 10,001 cap | Consecutive positions from 0 with 10,001 terms and from −100 with 10,002 terms | Source end and cap respectively |

Five separate adverse comparisons use genuine WASM including two
deliberately wrong proposals, recovery after fuel exhaustion, a
recovery followed by a later difference, and dual exhaustion.
The last case cannot justify a rewrite. These pairs are direct
verification controls, excluded from the generated admission totals.

On the Phase 12 trial wheel at `16c7fe00`, the direct Python worker
entry point and frozen native guest agreed with the formulas across
22,462 comparison positions, 22,363 qualification checks and 22,361
matches. All five adverse comparisons stopped as expected after
1, 100, 1, 2 and 1 positions. Nine generated admissions were eligible.
An initial manager rehearsal omitted the worker cursor in the generated
fixture. That caused a worker to fail before service and triggered
repeated replacements. Interrupted that attempt, added the cursor to
every job and verified its order in the small regression test. The
revised local harness also rejects any replacement or stalled pool.
This fixture issue yielded no measurement.

A second rehearsal found the existing loop witness is a tuple on an
uncached call and a list after durable JSON encoding. Confirmed this
was the only change across the eleven direct receipts and compared
each manager against the cache-enabled direct control.
For each manager with one fast, one solver and two check workers, run
six cold jobs, reopen for all eleven on partially populated state and
reopen again for all eleven in reverse. Alternate direct and cross
admissions on each pass. All 56 receipts agreed after checking expected
comparison reuse and normalizing that flag. Neither manager lost a
worker or a job. Both databases passed integrity checks. All 30 rows
matched direct publication byte for byte after each complete pass.
The ordinary wheel passed the same eleven direct admissions and five
adverse controls. These are correctness checks without timing claims.

Reuse one catalog across compared arms. The source context includes
the file stamp, so separately generated catalogs can have different
receipt digests even when the signed inputs and answers agree.

### Matched worker schedules (T245)

Repeat [T233](results.md#phase-12--local-cache-and-execution) with one
fast worker, one solver, four verification workers and 64 warm-up jobs
per private pool. Release 48, 128, 48 and 128 jobs. Check 270 fast,
28 solver, 38 visible, six direct, ten cross, 2,064 program tokens,
four updates and the model and optimizer signature. Then run 160 direct
and 86 cross admissions at width twelve and repeat on the populated
store. Use separate pools for width one and for mixed work with detailed
timing and handoff instrumentation disabled. Measure through collection
before the independent checks. Preserve all runs including long tails.

For each build run each schedule in the order shown, reversed, then
forward. Times are ms. The first table in each block uses detailed probes.
The last column sums setup with warm-up, the three timed stages and
shutdown per pool, then takes the median. It excludes external checking.
The second table gives sparse elapsed time, median per-run p99 from
submission to owner collection for direct / cross jobs, then mixed wall
time with probes off and its median coordination, worker and helper CPU.
The last two include all worker processes and the cache helper if present.
There are fewer than 100 cross-route observations per repetition, so their
p99 is descriptive. These CPU replays have no routine save window.

- P and N use the Python and Rust managers. R retains the four-program
  runtime and worker-local SQLite. I uses 32 programs and resolved imports.
- A adds typed admission. V uses A and allows the worker to reuse its
  own previously verified visible prefix. The typed package is required
  to transfer that answer to the comparison. C combines I with the Phase
  12 writer, LMDB and duplicate suppression.
- U adds pooled allocation to I. Compare with I in the same build and
  manager. Each build has its own control. Full-replay changes cannot
  be attributed to the allocator by comparing U to R alone.

#### Admission and reuse

The first matrix used the optional [typed worker](https://github.com/grugnog/oeis-learn/commit/8ac48dbe9c96f9ccf2446043f21378fc29f774ac).

| Arm | Mixed | Burst | Populated repeat | Setup through shutdown |
| --- | --- | --- | --- | ---: |
| P-R | 696 / 718 / 671 | 616 / 628 / 602 | 380 / 521 / 391 | 2679 |
| N-R | 712 / 641 / 717 | 839 / 657 / 670 | 228 / 231 / 269 | 2284 |
| N-AR | 642 / 724 / 806 | 740 / 767 / 867 | 277 / 220 / 321 | 2518 |
| N-VR | 656 / 773 / 851 | 556 / 651 / 706 | 225 / 251 / 320 | 2425 |
| N-I | 786 / 793 / 732 | 633 / 579 / 659 | 218 / 271 / 293 | 2405 |
| N-VI | 592 / 694 / 725 | 529 / 574 / 721 | 221 / 236 / 270 | 2253 |
| N-VC | 686 / 778 / 791 | 526 / 521 / 640 | 223 / 217 / 256 | 2654 |

| Arm | Sparse | Sparse p99 | Burst p99 | Mixed with timing off | Off coordinator / workers / helper CPU |
| --- | --- | --- | --- | --- | --- |
| P-R | 1235 / 1047 / 1191 | 19.77 / 17.40 | 92.88 / 62.00 | 752 / 768 / 697 | 78.4 / 316.5 / 0.0 |
| N-R | 1192 / 1093 / 1121 | 19.48 / 17.63 | 156.34 / 111.74 | 626 / 555 / 644 | 47.6 / 297.0 / 0.0 |
| N-AR | 1176 / 1129 / 1014 | 16.84 / 17.17 | 169.83 / 93.38 | 704 / 658 / 727 | 55.7 / 301.7 / 0.0 |
| N-VR | 1178 / 1328 / 1413 | 19.54 / 29.66 | 73.47 / 80.24 | 665 / 698 / 701 | 50.1 / 328.4 / 0.0 |
| N-I | 1182 / 965 / 1096 | 17.97 / 36.12 | 99.36 / 63.87 | 655 / 664 / 608 | 51.0 / 247.5 / 0.0 |
| N-VI | 1140 / 1008 / 900 | 19.15 / 17.62 | 73.84 / 95.74 | 594 / 678 / 775 | 54.1 / 291.7 / 0.0 |
| N-VC | 1212 / 1168 / 1103 | 19.36 / 18.19 | 66.05 / 64.88 | 651 / 691 / 706 | 52.0 / 304.8 / 21.4 |

- The plain Rust manager saved 16.78% of mixed time with probes off
  against 9.37% spread. Median coordination CPU fell from 78.4 to
  47.6 ms. With probes on, mixed time increased 2.20% and burst p99
  rose on both routes. The populated repeat saved 40.06%. Retain both
  managers for comparison. This short run gives no evidence for
  changing the ordinary supervisor.
- Adding typed admission to the Rust manager cost 12.89% on mixed work
  with probes off and 16.78% on bursts. Adding visible reuse to A saved
  18.62% on bursts, but cost 17.70% in sparse work and raised cross p99
  from 17.17 to 29.66 ms. The proposed transfer has no benefit when the
  worker already holds the required comparison results.
- N-VC saved 14.56% on bursts against P-R, with 4.23% reference spread.
  Compared with the simpler N-R, it cost 9.78% extra with timing off and
  increased the median total by 370 ms. N-VI saved 12.48% against N-I
  on instrumented mixed work but took 2.15% longer with probes off.
  These comparisons offer no evidence for retaining the extra callbacks
  and second implementation.

#### Pooled allocation

Use [the optional allocator](https://github.com/grugnog/oeis-learn/commit/0c8a60cb94b7401a704f72ffbcc18e30d5387944).
The interruption control killed a worker while executing a long
sequence. A fresh invocation returned the original signed answers.
The first different value stopped after two executions on one index.
Switching to a malformed guest failed. A guest missing the arithmetic
ABI returned a worker failure. Switching back gave the original results.

| Arm | Mixed | Burst | Populated repeat | Setup through shutdown |
| --- | --- | --- | --- | ---: |
| P-R | 793 / 632 / 736 | 586 / 588 / 761 | 321 / 334 / 309 | 2606 |
| P-I | 797 / 821 / 756 | 818 / 589 / 595 | 329 / 307 / 362 | 2536 |
| P-U | 687 / 695 / 976 | 533 / 513 / 674 | 311 / 357 / 382 | 2350 |
| N-I | 820 / 693 / 814 | 503 / 533 / 594 | 480 / 224 / 218 | 2515 |
| N-U | 611 / 694 / 689 | 510 / 549 / 794 | 226 / 265 / 232 | 2467 |
| N-VU | 695 / 734 / 850 | 586 / 806 / 519 | 244 / 224 / 210 | 2337 |

| Arm | Sparse | Sparse p99 | Burst p99 | Mixed with timing off | Off coordinator / workers / helper CPU |
| --- | --- | --- | --- | --- | --- |
| P-R | 1079 / 1038 / 1139 | 18.65 / 16.31 | 81.47 / 76.45 | 689 / 721 / 671 | 72.9 / 284.4 / 0.0 |
| P-I | 965 / 1208 / 994 | 17.25 / 16.18 | 87.31 / 116.88 | 612 / 656 / 629 | 80.2 / 256.6 / 0.0 |
| P-U | 975 / 980 / 1171 | 19.13 / 26.28 | 67.16 / 63.94 | 608 / 646 / 642 | 73.4 / 220.7 / 0.0 |
| N-I | 955 / 1086 / 1038 | 18.44 / 19.72 | 72.05 / 63.86 | 677 / 631 / 676 | 52.0 / 281.5 / 0.0 |
| N-U | 958 / 968 / 989 | 15.74 / 16.62 | 74.69 / 68.39 | 688 / 687 / 573 | 52.8 / 298.2 / 0.0 |
| N-VU | 1095 / 1068 / 1364 | 25.36 / 48.06 | 82.03 / 82.71 | 617 / 583 / 631 | 53.9 / 240.7 / 0.0 |

- With probes off, P-I and P-U saved 9.06% and 10.42% against P-R,
  both above 7.38% spread. Isolating the allocator, P-U saved just
  0.70% versus P-I with 7.01% spread. Sparse direct / cross p99 rose
  to 19.13 / 26.28 ms. N-U cost 1.71% more than N-I with probes off.
  Its sparse time fell by 4.72% against 12.66% spread. Its burst p99
  rose on both routes.
- Compared with N-U, N-VU saved 10.39% on mixed work with probes off,
  inside 16.86% control spread. It cost 14.21% extra on sparse work
  and 15.04% on bursts and raised both sparse tails. The combination
  does not justify retaining typed admission and visible transfer as
  prerequisites.
- All 117 pools matched the original Phase 12 signatures by schedule,
  including 29,406 admission checks across the two detailed matrices.
  Reopens matched the complete sorted row digests for 220 records on
  mixed plus burst and repeat, 214 on sparse and 44 on mixed alone.
  No job failed or required a replacement. No work remained pending.

#### Does allocation help on longer admissions?

Use T239's single-process procedure with Python admission, 32 indexed
programs and resolved imports on both sides. Toggle only pooling. Timings
below include publication and callbacks. No observation is discarded.

| Panel | State | Default allocator ms | Pool ms | Spread | Saving |
| --- | --- | --- | --- | ---: | ---: |
| Captured | Empty | 1054 / 1062 / 2526 | 1076 / 998 / 1304 | 138.73% | 5.97% |
| Captured | Warm | 326 / 321 / 425 | 330 / 312 / 344 | 31.96% | 2.70% |
| Captured | Reopened | 437 / 363 / 401 | 448 / 324 / 367 | 18.53% | 8.42% |
| Generated | Empty | 1390 / 1307 / 1306 | 1223 / 1072 / 1265 | 6.48% | 12.03% |
| Generated | Warm | 35.5 / 34.6 / 36.2 | 33.1 / 33.9 / 92.1 | 4.34% | 1.98% |
| Generated | Reopened | 41.7 / 39.9 / 37.0 | 39.3 / 36.9 / 44.0 | 11.91% | 5.78% |

All 4,626 outcomes, callbacks and database comparisons agreed. The
captured pass used 7,258 indexed hits and 2,964 executions, the generated
pass 45,885 hits and 21,402 executions. Only fresh generated work cleared
both thresholds. This distinction matters when durable hits are common.

Keep the allocator as a small opt-in control for long fresh requests
on the existing private trial. No pooling in ordinary builds or in the
two-argument trial. Remove the candidate admission and additional reuse
paths from the branch tip, including experimental selectors and tests.
The earlier commits retain the code for review. Other rejected drivers
and binaries stayed in the private CPU workspace.

#### Supplementary timing checks

Each saving below is paired with the same repetition. Percentage
triples compare the mixed work with probes off. The reference for
each control is P-R in the same matrix. The additional rows isolate
a specific change. Use unrounded times in all calculations.

| Matrix | Arm vs control | Paired time saved % | Control spread % |
| --- | --- | --- | ---: |
| Admission | N-R vs P-R | 16.78 / 27.68 / 7.68 | 9.37 |
| Admission | N-AR vs P-R | 6.47 / 14.29 / -4.22 | 9.37 |
| Admission | N-VR vs P-R | 11.61 / 9.02 / -0.55 | 9.37 |
| Admission | N-I vs P-R | 12.98 / 13.52 / 12.84 | 9.37 |
| Admission | N-VI vs P-R | 21.02 / 11.66 / -11.24 | 9.37 |
| Admission | N-VC vs P-R | 13.51 / 10.00 / -1.35 | 9.37 |
| Admission | N-AR vs N-R | -12.39 / -18.51 / -12.89 | 14.12 |
| Admission | N-VR vs N-AR | 5.50 / -6.15 / 3.53 | 9.75 |
| Admission | N-VI vs N-I | 9.24 / -2.15 / -27.64 | 8.59 |
| Admission | N-VC vs N-R | -3.93 / -24.45 / -9.78 | 14.12 |
| Pool | P-I vs P-R | 11.13 / 9.06 / 6.24 | 7.38 |
| Pool | P-U vs P-R | 11.75 / 10.42 / 4.28 | 7.38 |
| Pool | N-I vs P-R | 1.72 / 12.60 / -0.77 | 7.38 |
| Pool | N-U vs P-R | 0.04 / 4.82 / 14.63 | 7.38 |
| Pool | N-VU vs P-R | 10.43 / 19.16 / 5.89 | 7.38 |
| Pool | P-U vs P-I | 0.70 / 1.49 / -2.08 | 7.01 |
| Pool | N-U vs N-I | -1.71 / -8.90 / 15.28 | 6.84 |
| Pool | N-VU vs N-U | 10.39 / 15.07 / -10.23 | 16.86 |

The following distributions are submission to owner collection in ms.
Each cell gives p50 / p95 / p99 / maximum, each summarized by the median
of its three run values. Width one and twelve both have 160 direct jobs
and 86 cross jobs. Keep these completion latencies separate from time
to service start. The original CPU recording did not retain separate
per-job service starts for this matrix. No adoption inference is possible
from these tails.

| Matrix | Arm | Sparse direct | Sparse cross | Burst direct | Burst cross |
| --- | --- | --- | --- | --- | --- |
| Admission | P-R | 5.00 / 15.40 / 19.77 / 34.98 | 5.63 / 12.54 / 17.40 / 17.40 | 20.29 / 57.85 / 92.88 / 97.58 | 19.08 / 55.21 / 62.00 / 62.00 |
| Admission | N-R | 4.10 / 13.03 / 19.48 / 20.71 | 6.47 / 13.61 / 17.63 / 17.63 | 20.67 / 102.56 / 156.34 / 162.21 | 18.13 / 70.05 / 111.74 / 111.74 |
| Admission | N-AR | 3.76 / 13.24 / 16.84 / 19.50 | 5.56 / 13.63 / 17.17 / 17.17 | 22.38 / 66.10 / 169.83 / 187.32 | 18.61 / 68.54 / 93.38 / 93.38 |
| Admission | N-VR | 4.96 / 13.08 / 19.54 / 249.53 | 5.97 / 15.32 / 29.66 / 29.66 | 19.94 / 56.86 / 73.47 / 74.61 | 17.36 / 60.30 / 80.24 / 80.24 |
| Admission | N-I | 3.59 / 13.03 / 17.97 / 20.33 | 4.76 / 15.59 / 36.12 / 36.12 | 22.09 / 60.74 / 99.36 / 115.25 | 16.25 / 56.73 / 63.87 / 63.87 |
| Admission | N-VI | 3.93 / 12.48 / 19.15 / 31.37 | 4.99 / 11.68 / 17.62 / 17.62 | 17.04 / 50.81 / 73.84 / 80.05 | 15.85 / 53.57 / 95.74 / 95.74 |
| Admission | N-VC | 4.47 / 15.02 / 19.36 / 39.67 | 5.13 / 14.96 / 18.19 / 18.19 | 19.18 / 47.69 / 66.05 / 67.26 | 18.27 / 52.64 / 64.88 / 64.88 |
| Pool | P-R | 3.78 / 12.39 / 18.65 / 19.18 | 5.35 / 11.88 / 16.31 / 16.31 | 19.54 / 55.07 / 81.47 / 87.50 | 21.87 / 62.87 / 76.45 / 76.45 |
| Pool | P-I | 3.35 / 11.49 / 17.25 / 19.91 | 4.77 / 10.53 / 16.18 / 16.18 | 19.04 / 59.01 / 87.31 / 114.15 | 17.76 / 62.89 / 116.88 / 116.88 |
| Pool | P-U | 3.77 / 12.41 / 19.13 / 24.70 | 4.99 / 11.14 / 26.28 / 26.28 | 16.42 / 53.14 / 67.16 / 71.37 | 18.55 / 49.39 / 63.94 / 63.94 |
| Pool | N-I | 3.69 / 12.27 / 18.44 / 19.18 | 4.69 / 11.64 / 19.72 / 19.72 | 18.72 / 48.23 / 72.05 / 72.94 | 16.90 / 54.79 / 63.86 / 63.86 |
| Pool | N-U | 3.87 / 10.79 / 15.74 / 16.97 | 5.24 / 11.57 / 16.62 / 16.62 | 18.73 / 48.83 / 74.69 / 78.42 | 15.77 / 47.08 / 68.39 / 68.39 |
| Pool | N-VU | 3.78 / 13.40 / 25.36 / 39.54 | 5.12 / 14.49 / 48.06 / 48.06 | 16.32 / 57.16 / 82.03 / 96.70 | 16.20 / 71.04 / 82.71 / 82.71 |
