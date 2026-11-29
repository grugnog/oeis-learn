# Round029 comparative exploration

The donor completed the authorized one-seed development screen. Independent replay returned `VERIFIED` with scientific verdict `inconclusive`. D remains the operational reference. The spending action is `review_unfunded_branch`.

## Matched training looks

The registration froze ordinary (00), smaller batch (04), weight decay (05) and both changes together (06). Recipes 01–03 were excluded before scoring, so the composition-by-matching interaction is unavailable. The four eligible recipes shared the initialization and reached all three common looks plus the full endpoint. The schedule also included one full endpoint each for D and the three conventional controls. [Accepted preparation and launch estimate](checkpoints.md#returned-hip-initialization-and-supported-wave-publication)

The common probe allowed one attempt per case on 101 development cases. All outcomes at initialization were unresolved. The following counts show exact structural solves over the same 64 cases at each trained look. All four recipes recorded 32 resolved OEIS misses at both trained looks.

| Recipe | Batch | Weight decay | Useful tokens at 1M | Structural solves at 1M | Useful tokens at 4M | Structural solves at 4M |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 00 ordinary | 32 | 0 | 1,001,469 | 2 | 4,000,117 | 2 |
| 04 | 16 | 0 | 1,000,030 | 2 | 4,000,117 | 2 |
| 05 | 32 | 0.01 | 1,001,469 | 2 | 4,000,117 | 2 |
| 06 | 16 | 0.01 | 1,000,030 | 2 | 4,000,117 | 4 |

At the 4M common look the batch-by-decay interaction on structural yield was +3.125 percentage points. Assigning unresolved outcomes adversely or favorably gave a range of −3.125 to +18.75 points.

## Full endpoints

The full profile allowed eight attempts per case. It covered 128 development cases and 32 retention cases. The table gives case counts. Each OEIS, composition and unseen-structure case represented one family in its stratum. Parameter transfer and retention each covered five families, so their family-weighted yields can differ from their case proportions.

| Method | OEIS solves / 32 | OEIS unresolved / 32 | Parameter solves / 32 | Composition solves / 32 | Unseen-structure solves / 32 | Retention solves / 32 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 00 ordinary | 0 | 2 | 5 | 1 | 1 | 8 |
| 04 smaller batch | 0 | 1 | 4 | 1 | 2 | 6 |
| 05 weight decay | 0 | 1 | 4 | 1 | 1 | 7 |
| 06 smaller batch and weight decay | 0 | 1 | 5 | 2 | 2 | 6 |
| D | 0 | 3 | 6 | 5 | 2 | 16 |
| Template | 0 | 0 | 13 | 5 | 6 | 19 |
| Polynomial | 0 | 32 | 13 | 12 | 23 | 19 |
| Linear recurrence | 1 | 31 | 6 | 1 | 1 | 13 |

Relative to ordinary, recipes 04, 05 and 06 gained one, zero and two structural solves respectively. All three had an observed OEIS difference of zero, with missing-outcome bounds of −6.25 to +3.125 percentage points. Their family-weighted retention yields fell by 6.19, 3.33 and 6.19 points respectively.

Polynomial solved 35/64 structural cases against D’s 7/64. Its observed advantage was +43.75 points, with missing-outcome bounds of +35.9375 to +57.8125 points. Linear recurrence produced the only observed OEIS solve. With its other 31 cases unresolved, its direct OEIS difference against D ranged from −6.25 to +100 points under the missing-outcome assignments. The nine true-versus-shuffled input comparisons recorded zero paired gains or losses on samples of two cases per development stratum. The full-bank diagnostic recorded zero dispatches.

## Costs and next decision

The exploration grant charged 14,842.801479 workstation seconds (4 h 7 min 23 s rounded) and 16,000,468 training tokens across 85 settled dispatches, including publication and delivery. Of the 28 authorized hours, 85,957.198521 seconds remained, including the 101.545884-second protected follow-up reserve.

| Full-profile reference or control | Inference seconds | End-to-end charged seconds |
| --- | ---: | ---: |
| D | 866.789 | 868.390 |
| Template | 13.238 | 14.629 |
| Polynomial | 3.413 | 5.075 |
| Linear recurrence | 19.173 | 20.646 |

The report shortlists 04, 05 and 06 for resolving missing outcomes against ordinary. All three conventional controls qualify for consideration for a matched repeat on both cost measures. The marginal price for each proposed branch is unknown and the grant lists no next dispatch. Independent confirmation requires its own grant. The final assessment is sealed.

## Worker qualification and replay

Controller `885e0df7761196cb0b6bfdfc89f96177fe60550f` used the accepted science wheel from `3c954c15a93a3ba08264910a038efb926e38bfeb`. Before issuing the exploration grant, the donor checked an installed HIP parameter update and checkpoint restore, then polynomial search and native selected scoring on the exposed affine witness. This separate qualification charged 13.459337 seconds and 2,916 tokens. The returned qualification matches the worker binding computed from that revision, including the accepted hardware, image and wheel. Its train, search and score operation identities match the disposable qualification coordinates. The pre-score controller record names this exact receipt.

| Evidence | SHA-256 |
| --- | --- |
| Accepted preparation identity | `e7512055233ed8547357f01a1a8f0f59337707d0808f0952fbd5a9cedb9964ed` |
| Worker qualification receipt identity | `8352ebf1829113f6d84f432facf4de8aa057e3eda8bcb9a5465e164ed1ed5f7f` |
| Copied pre-score ZIP bytes | `089000cabf8e17f643a93961f2f6a2573194486b39e207f8949ec34686254f04` |
| Copied report ZIP bytes | `6186e14ef41a9159d135443199485ad586b25d173d4aeeb3e8e0c7bdd8c3ace6` |
| Recomputed report identity | `f91f3e65266292daf3d4d2277d422895ff411b06e3c803793501d6ddce4f5ba2` |

To reproduce the read-only check, set `ROUND029_CHECKOUT` to the controller checkout at the revision above and run from the directory holding the two extracted ZIPs. The reader recomputes the decision from the anonymous paired observations and verifies the final settlement without the donor’s run state.

```bash
grant=f0e93822dceeee377c255467ae20c19ffe0a750b6e7f5343046043303c9d8cd1
python3 -S -B "$ROUND029_CHECKOUT/scripts/foundation_run.py" --engine podman \
  discovery round029 --action verify --archive "$PWD/round029-report.zip" \
  --qualification-archive "$PWD/${grant}-prescore.zip"
```
