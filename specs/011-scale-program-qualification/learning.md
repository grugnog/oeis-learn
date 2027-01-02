# Learner demand and successful use

Eligibility continues to require full current support. Validate a sampled
ticket against the live generation and commit it once after the update.
A canceled update has no use receipt. An interrupted or uncertain update
requires recovery. The snapshot and replay tests include renewed offers,
withdrawals after sampling, duplicate completion and use across a restart.
A change of live session invalidates only the idle polling counters.
Durable learning counters must still balance. Earlier use with unknown
timing remains unknown.

The detailed profile distinguishes entries present on opening from new
entries. Measure active eligible seconds, replacements, withdrawals and
restorations. A sample is counted separately from confirmed optimizer use.
A second successful step gives recurrence. A collection that starts after
the first offer cannot locate it on the observation clock. Keep the
completed distribution beside the population still waiting.

The optional rotation trial records the next due claim turn and the
last observed position count. Demand is a single bit shared with ordinary
page and publication demand. It can be set after a full rotation at the
observed owner count **and** an increase in work. Idle polls, failed turns
alone, drains and repeated observations cannot issue additional draws.
Reopen from the saved position without rewarding the completed rotation
twice. The setting does not change which examples the sampler favors.
It can change the number of draws, the RNG position, update timing and
later model versions. It stays off for ordinary runs and the first study.

## Productive rotations on a fixed CPU workload

Start a new CPU learner with seed 511 and one seat in each lane.
Replay 16 pages of three offers each, including identity twice and one
constant. All six arms used 389 checked pairs. A periodic save and its
verification ran after page eight. Four windows applied four ordinary
opportunities each. The rotation arm also replayed two productive
four-owner rotations per window, observing each turn twice. The real
optimizer and checkpoint machinery handled the additional demand.
The pressure clock in this arm was supplied by the driver.

| Detailed observation | Cumulative updates by window | Successful draws | First current / historical | First use, median ms | Entries with recurring use |
| --- | --- | ---: | ---: | ---: | ---: |
| Shared v1 | 4, 8, 12, 16 | 32 | 2 / 2 | 55 | 2 |
| Shared v2 | 4, 8, 12, 16 | 32 | 2 / 2 | 41 | 2 |
| Shared v2 and rotation | 6, 12, 18, 24 | 48 | 2 / 2 | 43 | 2 |

Every detailed window already showed recurring use for both new entries.
Both first uses were in one step. No withdrawal, restoration, replacement
or improvement occurred. Direct v1 and both less-instrumented sharing
controls ended at 16 updates and 32 uses with the same two firsts.
Rotation generated exactly eight extra steps. Compare 4.49 s with
rotation and 3.91 s without in these single v2 runs. The workload
could fit every eligible entry in every update, so there was no
displacement and no way to identify pressure on a long tail. More
draws by themselves are insufficient evidence of better learning.
Keep ordinary demand for the private trial. The [archived fits](integrated.md)
give a separate view of exposure when eligibility is broader.
