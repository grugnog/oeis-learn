# Cooperative service between bounded calls

Keep a 500 ms cooperative target on CPU. It leaves room for cheap turns
to reach the existing lease ceiling, while an expensive single call can
finish. The process supervisor independently bounds a stuck worker.
There is no evidence here for introducing multiple simultaneous owners of
one execution.

## Mixed workload

Use the same [release guest and controls](fuel.md) with two arrivals in
a fresh archive. Disable rewriting. One program returns the index plus
an initially false bit. It toggles the bit 45,000,000 times at inputs
10,000 and higher. Two recipients share every input from 0 through 10,015.
The other program returns the index plus one on 0 through 15,999.
Submit both before claiming the first lease, keep 1,000 positions per
lease and give the owner one worker. Call the real reader and commit
each reply before the next claim. Drain through all three publications.
Use a fresh directory for each combination.

The leftmost target is the existing position and invocation cap with no
time target. For v1 run in descending target order. Reverse for v2.
These are single-pass diagnostic observations. CPU service, cache
warming and ambient contention can move individual wall times
substantially. There is insufficient replication to rank throughput from
small differences.

| Grants | Target ms | Turns | Total s | Worker s | Commit s | Cheap pairs/s | Largest worker turn ms | Cheap gap ms | Heavy gap ms | Residual ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | None | 29 | 3.682 | 3.495 | 0.131 | 11,427 | 1,282 | 1,294 | 103 | 261 |
| v1 | 500 | 31 | 3.641 | 3.459 | 0.117 | 12,023 | 551 | 557 | 91 | 119 |
| v1 | 250 | 45 | 8.228 | 7.544 | 0.475 | 4,397 | 595 | 391 | 641 | 131 |
| v1 | 100 | 50 | 4.134 | 3.869 | 0.149 | 9,873 | 164 | 248 | 193 | 47 |
| v2 | None | 29 | 3.512 | 3.349 | 0.102 | 13,424 | 1,298 | 1,311 | 95 | 276 |
| v2 | 500 | 31 | 3.350 | 3.196 | 0.099 | 12,940 | 536 | 540 | 110 | 114 |
| v2 | 250 | 34 | 3.469 | 3.294 | 0.107 | 12,740 | 264 | 275 | 154 | 69 |
| v2 | 100 | 46 | 4.598 | 4.326 | 0.149 | 10,538 | 326 | 334 | 192 | 59 |

Every arm settled 36,032 pairs in 26,016 actual guest calls and consumed
11,615,928,142 fuel with zero ordered retries. There were 10,056 compatible
verification hits, including the paid visible inputs. Both distinct
successor predictions were separate. With either policy 500 ms added
two commits and reduced the longest delay for the cheap binding from
about 1.3 s to at most 0.56 s. At 100 ms there were 21 and 17 extra
commits. The shorter target did not consistently improve the largest gap
over 250 ms. Cheap throughput fell in both 100 ms trials against their
uncapped controls.

Worker covers advancement including verification and serialization.
Commit covers receipt and publication. Total includes claim and loop
overhead. Cheap rate divides 16,000 by the cheap binding's own accumulated
claim-to-commit service seconds. Gaps run from start or previous commit
to the next claim for that binding. Report each binding's maximum gap.
Residual is the sum of squared observed turn durations divided by twice
the sum of durations. This measures residual busy time for a uniform
arrival during observed service. It is distinct from the measured gaps.

The 250 ms v1 trial was slow even on the cheap work. Keep that outlier
in the results. At 100 ms one extra position was visited across a yield.
An initial driver check stopped after the v1 rows because it also compared
indexed positions. The repeated position did not execute a second call
or earn another pair. The v2 block was restarted separately with the
same pair, invocation, spend and result checks. A subsequent change also
guards the deadline between siblings after the first physical demand on
an index, avoiding an empty visit at a boundary.

The release v1 block took 20.65 wall and 19.76 CPU seconds. The
prospective block took 15.76 and 15.13 respectively. Peak RSS reached
270 MiB and 237 MiB. One-minute host load started at 3.16 and 1.18,
respectively. Host-wide steal rose by 1,338 and 817 ticks. The machine
had a four-core quota. These separately run blocks cannot estimate
the relative speed of the two policies.

## Hard supervision

For a calibration independent of queue dispatch, execute three successive
2,000,000,000-iteration Boolean-toggle loops at one input. Check the same
signed input in a fresh store at each exact budget. Each call exhausted.
The process envelope uses a 300 s transport allowance plus one second
per 256M authorized units, rounded up, for the largest indivisible
verification call at that explicit tier. Qualification memory remains
64 MiB. The soft target is never passed as the process deadline.

| Extra tiers | Maximum fuel | Observed single call s | Process bound s |
| --- | ---: | ---: | ---: |
| 0 | 2,048,000,000 | 0.231 | 308 |
| 1 | 4,096,000,000 | 0.449 | 316 |
| 2 | 16,384,000,000 | 2.024 | 364 |
| 3 | 65,536,000,000 | 7.331 | 556 |

The calibration block consumed 9.99 CPU seconds over 10.05 elapsed
seconds. These observed costs are guest-specific and are not upper
bounds on host latency. A stop, timeout or lost reply returns to the
last committed cursor. Such a failure never becomes mathematical
evidence or proof of exhausted fuel. The
[worker tests](../../tests/test_tiered_qualification.py) stop a real
child and exercise replacement separately from the deadline arithmetic.
