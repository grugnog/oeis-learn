# Visible index experiment

Keep the existing shared-index order. On both projections, every origin
result, exact hit, unresolved count and exclusion count agreed across
the six native builds on both passes, including after immediate reuse.
That is 70 captured bindings on each projection, including six named hot
bindings. The old and current projections were tested independently.
Their hit totals differ legitimately (25,944 and 25,974).

The current projection took 63.08 seconds cold including origin scoring
and execution, 24,294 calls and 279,914,539,273 fuel. The older one took
63.07 seconds, 24,284 calls and 279,914,392,410 fuel. A preliminary cold
current-order repeat took 72.39 seconds then 64.32 seconds. The second
pass was still expensive because unresolved screens cannot be cached as
complete. The five slowest cold bindings took 3.51–4.44 seconds each.

For an isolated index comparison, seed each binding's genuine execution
ledger from the cold run. Restore only the authenticated calls, never the
membership. Traverse in the order below, then reverse. A newly requested
position is executed and joins that binding's paid ledger for later
passes. These **incremental** call counts are relative to the preceding
union, not total cold calls for each order. Historical data is separate
and never supplies evidence for the newer catalog.

| Order | Build s, current / older | Extra calls, current / older | Second traversal ms, current / older | Immediate reuse ms, current / older |
|---|---|---|---|---|
| Current | 7.75 / 7.82 | 0 / 0 | 152 / 256 | 95 / 136 |
| Sequential | 7.53 / 7.71 | 10,889 / 10,899 | 232 / 232 | 133 / 175 |
| Last and split | 8.16 / 7.90 | 2,228 / 2,228 | 313 / 184 | 157 / 136 |
| Lowest collision | 9.06 / 8.32 | 0 / 0 | 144 / 353 | 99 / 127 |
| Shared first, then collision | 8.17 / 8.11 | 0 / 0 | 203 / 160 | 137 / 118 |
| Common origin positions first | 8.12 / 9.61 | 0 / 0 | 182 / 219 | 201 / 112 |

Current sequential added 2.506 billion fuel, split another 562 million.
Subsequent orders added none. The origin strategy is a static proxy for
common positions 0–19. A per-origin layout would need independent indexes
and stable mapping for saved spans. Do not promote the proxy. On the 16
source-hash held-out bindings the current and collision traversal took
34.9 and 31.3 ms on the newer data versus 70.9 and 165.5 on the older.
Each build occupied 50,063,984 or 50,026,392 bytes. Mapping on pass one
cost 227–425 ms and 261–426 ms respectively. Process peak RSS was
579 MiB including input and preparation. The timing units are paired
panels, not 140 independent workloads. Close order differences are
inconclusive. Source overlap also limits holdout inference.

Reproduce with `python tests/qualification_bench.py screen --panel
evaluation.zip --visible visible.zip --previous 04-visible-001.zip
--runs 2` on the study revision. The driver separates cold, restored and
warm passes, keeps per-binding times, fuel, hits, call counts and exact
output digests private. It does not instrument individual range-tree
memory reads. The existing order wins on simplicity and robustness,
with no evidence to justify a device experiment on index permutations.
