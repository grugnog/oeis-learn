# Publication and backlog controls

A reservation follows one accepted fit. A solver handoff already owed
by that fit can no longer be skipped because another worker finished
first. Before releasing another page the coordinator checks outstanding
work. A blocked head remembers its prepared input and a small capacity
snapshot. The pressure test polls 20 times, does one preparation and
waits for both worker retirement and the visible delivery before admitting
the same head. A policy, identity, epoch or rule change invalidates that
preparation. Repeated polls do not enumerate runnable owners.

The indexed projection counts mutually exclusive executions separately
from queue rows. The ledger and enabled work, index and priority witnesses
are checked on recovery. A worker response is still tied to its lease,
cursor and incarnation. Keep existing ordered group and reply transactions.
They already batch the native writes and withhold callbacks until commit.
Attachments include the founder link first when needed. They cannot sign
a verdict or report a successful optimizer draw. Deliveries preserve the
producer order across disjoint replies and rollback.

The [publication experiment](sharing.md) gives measured dispatch and
commit effects including misses. Compare growth and pressure beside
[storage](storage.md) and [the integrated waves](integrated.md).
No independent speedup is claimed for a larger native publication batch.
The scheduler's higher-level grouping is only justified when it preserves
the same entry, model, policy and evidence ordering. The private profile
keeps traces of the capture, save and remaining duty counts.

## Cost of waiting

On a one-slot fixture, offer a second binding to an occupied queue.
Repeat twenty times without changing capacity. Finish the worker,
poll with the previous feedback undelivered, deliver it and admit the
pending head. Group A clears the prepared head before each repeated
poll. Group B keeps it. Drain both controls and check that the final
visible cursor is 2. Use six A/A pairs followed by six balanced pairs
on the release build. Times are per-arm medians in milliseconds.
The middle column aggregates the twenty retries.

| Mode | First refusal | Repeated polls | Admission after release | First refusal to admission | Full pressure observations |
| --- | ---: | ---: | ---: | ---: | ---: |
| Clear on poll | 1.91 | 52.29 | 1.42 | 96.20 | 22 |
| Retain preparation | 4.15 | 0.18 | 2.01 | 49.47 | 2 |

The paired retry time ratio was 0.00360, AB 0.00356 and BA 0.00364.
The whole-pair 95% interval was 0.00237–0.01011. A/A gave 0.964
(0.921–1.052). One prepared head served the unchanged polls. The
second full pressure observation matters since releasing the execution
alone did not free the delivery. Initial refusal and admission alone
show no saving. Waiting for the worker costs real time in either case.
The full block used 3.66 CPU seconds over 5.82 s with zero quota
throttling and a 238 tick increase in host-wide steal time.

## Ordered release

Use eight different signed programs, each with 48 matching inputs.
One intake of eight and four claims of four produced 16 replies.
A commits one at a time and B commits each group of four together.
Measure from intake through ordered visible delivery. Check every
pair's feedback and verdict digest after the interval. Worker advance
is synchronous. Subtracting that duration from wall time estimates
elapsed coordinator work, including waits. It does not measure worker
occupancy on a live run.

| First six balanced pairs, median | Individual | Four together |
| --- | ---: | ---: |
| Intake including reservation, ms | 20.33 | 18.16 |
| Claim including indexed lookup, ms | 17.45 | 18.41 |
| Worker advance, ms | 196.92 | 207.95 |
| Reply validation and effects excluding commit, ms | 116.09 | 108.26 |
| Reply commits, ms | 9.93 | 2.34 |
| Total elapsed less worker advance, ms | 204.45 | 167.93 |
| Total thread CPU, ms | 360.44 | 337.12 |
| Total elapsed, ms | 401.43 | 378.28 |
| WAL bytes before closing | 3,885,192 | 1,619,192 |

These medians overlap and need not sum. The WAL measures the file
after a pre-run truncate. The block used 10.42 CPU seconds over 13.50 s,
zero quota throttling and 705 ticks of host-wide steal. The paired
elapsed ratio was 0.973 (0.644–1.166), AB 0.700 and BA 0.989. Even
A/A gave 0.883 (0.608–1.027). This motivated two more balanced blocks.

The two additional runs used the same command and were isolated from
the replay and test processes. They produced elapsed ratios 0.999
(0.901–1.868) and 0.906 (0.884–0.957). The host recorded 715 and 563
additional steal ticks respectively and no throttled periods. Combining
all 18 paired trials, preserving order within each pair, gave the
following results.

| Quantity | Median A | Median B | Paired B/A | AB / BA | 95% paired interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Total elapsed ms | 397.07 | 371.45 | 0.956 | 0.894 / 0.958 | 0.894–0.999 |
| Coordinator proxy ms | 191.09 | 166.79 | 0.897 | 0.899 / 0.895 | 0.803–0.937 |
| Reply commits ms | 9.99 | 3.15 | 0.281 | 0.361 / 0.266 | 0.196–0.402 |
| WAL bytes | 3,885,192 | 1,619,192 | 0.417 | 0.417 / 0.417 | 0.417–0.417 |

All ordered results matched. The 18 same-build elapsed pairs gave
0.995 (0.816–1.069), AB 0.810 and BA 1.012. Grouped commits reduced
WAL growth by 58% with a consistent coordinator effect. The total
elapsed estimate was much closer to ordinary variation. Retain grouping
of replies already available together. Waiting to fill a larger batch
could delay delivery and was not measured.
