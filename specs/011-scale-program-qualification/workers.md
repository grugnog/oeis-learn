# Worker capacity

## Registered comparison

Retain startup as the default automatic policy. Use an opt-in CPU study
and compare equal total budgets of 30 with two protected fast workers,
a fixed 14/14 solver/check split, existing startup sizing and continuing
sizing. Use the same five-second arrivals and deterministic service,
including alternating pressure and steady demand. Compare checker
ceilings 16, 20 and 24 separately. Keep the solver ceiling 16. Count
worker-seconds by the actual split throughout a window, completed jobs,
waiting tails, open queues and lost service. Run one full trace per
deterministic scenario. No duration claim follows from counts alone.

Require useful completions or reduced waits with no loss of mandatory
ownership before considering a policy change. Disturb an observation
with delayed collection, unavailable memory, missing samples, garbage
collection, a blocked publisher or worker loss. Test failure between an
idle move request and acknowledgment and restoration from a saved split.
Hold all explicit counts and review limits fixed. Keep startup if the
tradeoff reverses across phases or physical resource evidence is missing.

## Mechanism

The trial first runs the startup controller. Subsequent moves require
two consecutive clean five-second windows. The recipient must have at
least 75% native occupancy and a p95 dispatch wait above both 1 ms and
median native service. Fill an available budget slot first when CPU and
memory permit. Otherwise the potential donor must have a spare seat,
no queue, at most half native occupancy and sufficient slack in assigned
time. Never transfer fast seats or reduce the solver/checker pools below
one. Review work keeps its separate operator cap. A missing sample,
overlong window, full collection, blocked publication, storage pressure,
slow collection, resource shortage or failure breaks the streak.

Collect replies first. The native scheduler checks the process token,
old lane, idle state and donor depth together. Rejecting a move leaves
both accounting and assignment unchanged. Acknowledgment settles the
old worker-seconds before reusing the same process and caches. Restart
preserves the last acknowledged split for the same policy, budget and
ceiling. A changed configuration gets a new settings period. No movement
is possible through a fixed-count invocation.

After a change leave a complete window for cooldown. Before expanding
again require more completions, a shorter queue wait or evidence
the original demand has gone away. Movement decisions and observations
are separate from the current split. Record cumulative reasons and retain
the latest 90 continuing observations.

## Exact event replay

The synthetic model in `tests/fixtures/service_study.py` lasts 120
windows of 100 service ticks. Each seat completes one job per 50 ms
tick. Each arrival is a new job with FIFO service, so completion counts
cannot identify real verified coverage. This controlled load assumes
ample RAM, four spare CPU equivalents and instantaneous publication.
The alternating trace requests solver/check jobs per tick in successive
phases of 5/22 for 24 windows, 4/4 for 20, 18/4 for 24, 4/4 for 20,
then 5/22 for 32. It starts with an idle set, reaches the full automatic
budget and ends under pressure. All counts below include startup.

| Policy | Effective final solver/check | Integrated seat s | Moves to solver/check | Completed solver/check | Peak solver queue | Pending checks | Solver/check wait p95 s |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| Fixed | 14/14 | 8,400/8,400 | 0/0 | 87,200/123,200 | 9,600 | 25,600 | 31.10/61.60 |
| Startup | 12/16 | 7,200/9,450 | 0/0 | 87,200/129,600 | 14,400 | 19,200 | 54.80/49.30 |
| Continue 16 | 12/16 | 8,080/8,570 | 4/4 | 87,200/127,000 | 7,400 | 21,800 | 21.65/49.50 |
| Continue 20 | 9/19 | 7,005/9,645 | 8/11 | 87,200/131,500 | 14,800 | 17,300 | 44.80/38.55 |
| Continue 24 | 9/19 | 6,800/9,850 | 9/12 | 87,200/131,500 | 17,200 | 17,300 | 52.90/38.40 |

Every automatic arm adds four workers during startup. The two fast
fitters account for another 1,200 seat seconds. All solver queues end
empty. Multiplying completed jobs by 0.05 gives native service seconds.
Every run conserved admitted jobs as completed plus still pending.

| Scenario | Fixed | Startup | Continue 16 | Continue 20 | Continue 24 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Alternating completions | 210,400 | 216,800 | 214,200 | 218,700 | 218,700 |
| Disturbed completions | 210,400 | 216,800 | 213,600 | 217,500 | 217,500 |
| Sustained 2/24 completions | 192,000 | 213,000 | 213,000 | 253,200 | 288,600 |
| Sustained pending checks | 120,000 | 99,000 | 99,000 | 58,800 | 23,400 |
| Stable 12/12 completions | 288,000 | 288,000 | 288,000 | 288,000 | 288,000 |

The disturbed run flags a collector pause, blocked publisher, unavailable
storage, missed sample and late collection. It removes a checker for a
window, rejects the first transfer and restores a saved split. The
continuing arms retain their movement counts and record one rejected
move each. No automatic arm changes the stable 12/12 split. On sustained
2/24 pressure, raising the ceiling from 16 to 24 increases check seat
seconds from 9,450 to 13,230 and reduces checker wait p95 from 196.40
to 48.75 simulated seconds. That load offers only two solver jobs per
tick and gives no basis for extrapolating to a solver burst.

## Decision

Continue 16 improves solver waiting in the alternating model but finishes
2,600 fewer checks than startup. Continue 24 makes two more transfers than
20 in that trace, raises peak solver debt and gains no extra completions.
Keep automatic startup and all explicit settings unchanged. The modeled
load cannot establish actual image memory, cache loss, publisher throughput,
qualified coverage or accelerator interference. The operator must review
those tradeoffs before adopting continuing sizing or increasing any ceiling.
