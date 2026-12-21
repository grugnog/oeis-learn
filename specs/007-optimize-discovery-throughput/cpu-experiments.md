# Additional CPU experiments for Spec 007

[Tasks](tasks.md#phase-13--establish-independent-cpu-controls) · [Criteria](contracts/trials.md) · [Phase 12](cache-architecture.md)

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
