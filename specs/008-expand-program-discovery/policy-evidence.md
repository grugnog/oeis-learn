# Fitting and proposal allocation on CPU

**Keep the production controls.** The strongest follow-up is to use released
draws for related refits. On the mature panel that policy produced 54 first
entries across four replays against 33 for control at the same 272 attempts.
Deduplicating across seeds gives **17 versus 15**. One family accounts for
16 of the 21 paired gains. No mature timing passed isolation. These results
support a further comparison before changing a default.

## What the counts measure

[Fitting](study/fits.py) and [allocation](study/allocation.py) used a
deterministic sample of 24 entries in 13 family groups from the representative
development panel. Each has a recorded successful structure, a frozen visible
prompt and authenticated original bytes. The generation 29 writer
(version 13,852,446) generated proposals from visible inputs. The export
contains no arrival trace. The incoming population is a simulation, and
prior model exposure to these entries is possible.

Each replay starts with fresh search state and an identical copy of a
verified result cache. A separate cold control established 24 eligible ends
from 24 archived requests, 100,223 guest calls on original positions,
28,906,557,842 fuel and 24 additional extension calls. Six requests entered
the general solver. No pending checks remained. That priming work is outside
the timed comparisons. A cold **search** below still uses this verifier cache.

Every returned assignment was independently reconstructed and executed
against its intended visible constraints. A program already free of unknowns
can miss its origin and still find another recipient. Every grounded program
entered the common 24-entry evaluator. Credit requires complete authenticated
source coverage and current eligibility. Allocation counts one first per
entry within a replay, excluding the initial donor entries. Sums across seeds
count repeated rediscoveries. The union column counts each entry once across
those seeds. There were zero invalid assignments and zero pending obligations
at every retained endpoint.

### Receipt and timing checks

Each unit pairs all its arms on one workload and seed. Order alternated over
seeds **8, 19, 31, 53**. The manifests, unit hashes, schedule, expectations
and selected work records agree with the two final logs. The [replay
driver](study/replay.py) retried affected units once. Timing requires a clean
preflight and every arm clean, including the competing CPU and throttling
checks. The sole observed warning was other CPU activity. The study recorded
no quarantined units, unsafe arms or missing timing classifications.

| Workload | Complete units | Retried units | Usable timing seeds | Timed arm observations |
| --- | ---: | ---: | --- | ---: |
| Archived fits | 4 | 1 | 8, 19, 31, 53 | 12 of 12 |
| Incoming fits | 4 | 3 | 8, 31 | 6 of 12 |
| Cold allocation | 4 | 2 | 8, 19, 31 | 12 of 16 |
| Mature allocation | 4 | 4 | None | 0 of 58 |

This gives 6 of 8 usable fitter units and 3 of 8 allocation units. The
remaining units contribute completed work and outcomes only. All allocation
retries reproduced the counts, eligible sets and fit-block membership.
Fitting had two exceptions to repeatability, detailed below.

## T124 · Placement of the simple fitter

Control runs the existing fast path then the general solver. First tries the
simple fitter before both stages. Second tries it between them. All arms used
the same local solver work limit of 20,000. A fallback request can finish
during symbolic processing. Its CPU includes routing and conversion and does
not isolate Z3. Exhaustion here means the work limit, with no independent
wall-time timeout measurement.

The archived workload repeats the same 24 templates four times. Each incoming
seed supplies 24 model draws, 24 independent draws and 24 expression mutations.
The table sums the four retained units per population. Stage wins count
grounded results by the stage that returned them, in fast / simple / general
order. Different answers compare valid assignments on the same request to
control. Checks count recipient verdicts, including reuse.

| Population and arm | Requests | Fast / simple / general calls | Stage wins | Exact visible | Different answers | Work limit | Checks / reused | New pairs | Firsts / union |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Archived control | 96 | 96 / 0 / 24 | 72 / 0 / 24 | 96 | 0 | 0 | 96 / 94 | 20,002 | 96 / 24 |
| Archived first | 96 | 76 / 96 / 24 | 52 / 20 / 24 | 96 | 3 | 0 | 96 / 95 | 10,001 | 96 / 24 |
| Archived second | 96 | 96 / 24 / 24 | 72 / 0 / 24 | 96 | 2 | 0 | 96 / 92 | 40,004 | 96 / 24 |
| Incoming control | 288 | 288 / 0 / 95 | 136 / 0 / 15 | 46 | 0 | 5 | 49 / 5 | 200,656 | 40 / 21 |
| Incoming first | 288 | 273 / 288 / 95 | 121 / 15 / 15 | 46 | 1 | 4 | 49 / 5 | 200,656 | 40 / 21 |
| Incoming second | 288 | 288 / 95 / 95 | 136 / 0 / 15 | 46 | 1 | 4 | 49 / 5 | 200,656 | 40 / 21 |

Each arm grounded 96/96 archived requests, including 60 nonempty assignments.
Incoming grounding was 151/288 (52.4%). Of 172 requests with unknowns, 35
returned assignments (20.3%). Eleven of 116 already-ground programs matched
their origin. Incoming control recorded 102 inconsistent, 30 unsupported
and 5 exhausted requests. Both placements recorded 103, 30 and 4. The
retained eligible sets were identical within every seed. Incoming grounded
counts were 37, 38, 36, 40 and verified entry counts were 8, 9, 9, 14.

All differing valid answers came from general-solver responses on both
sides. First displaced only fast-path successes. Second solved no additional
requests itself. Even archived control varied in which valid assignment
reused the warm cache. On the archived seed 53 retry two arms changed
assignments, with unchanged eligibility. On incoming seed 19, second initially
grounded 39 requests and verified 10 entries. The retry hit a solver work
limit and retained 38 and 9. Both attempts failed timing isolation. This one
extra verified entry was not reproducible.

### Usable fitter costs

Each cell contains control / first / second. CPU and wall include the full
arm from scratch-state initialization through verification and close. Fit CPU
measures the fitting call. Fallback CPU is the subset for requests reaching
the general solver. The archived medians span four repetitions.

| Workload and seed | Fit CPU, ms | Fallback CPU, ms | Whole CPU, s | Whole wall, s |
| --- | ---: | ---: | ---: | ---: |
| Archived 8 | 68.8 / 29.8 / 44.4 | 66.1 / 27.5 / 42.6 | 0.933 / 0.673 / 1.387 | 1.037 / 0.823 / 1.567 |
| Archived 19 | 23.7 / 31.7 / 24.4 | 20.8 / 29.3 / 20.9 | 1.560 / 0.574 / 1.335 | 1.820 / 0.694 / 1.531 |
| Archived 31 | 23.1 / 22.7 / 23.1 | 21.6 / 20.8 / 21.3 | 0.547 / 1.312 / 1.281 | 0.655 / 1.516 / 1.490 |
| Archived 53 | 38.7 / 41.0 / 83.9 | 36.8 / 38.4 / 82.2 | 1.397 / 0.616 / 1.559 | 1.587 / 0.743 / 1.784 |
| Archived median | 31.2 / 30.7 / 34.4 | 29.2 / 28.4 / 31.9 | 1.165 / 0.644 / 1.361 | 1.312 / 0.783 / 1.549 |
| Incoming 8 | 1,429.0 / 36.2 / 47.1 | 1,424.8 / 32.3 / 43.0 | 4.532 / 2.915 / 3.167 | 4.873 / 3.213 / 3.492 |
| Incoming 31 | 186.8 / 176.5 / 196.7 | 182.4 / 173.7 / 191.4 | 5.750 / 5.120 / 5.474 | 6.355 / 5.605 / 5.995 |

Cache misses on alternate assignments explain large differences in downstream
archived work. Incoming seed 8 had one control exhaustion where both other
arms returned inconsistent. The two clean incoming timings and unchanged
general-solver call counts cannot establish a placement advantage. Retain
fast plus general fitting and keep solver identity and selected assignments
in replay records.

## T125–T127 · Allocation

Each seed has 24 frozen model opportunities, with a paired grammar budget and
seed per position. The control adds one independent draw per opportunity.
Ordinary archive transfer and stateful edit choices each have probability
0.125 on their own eligible opportunities. The optimizer stays frozen.
The study captures the ordinary release path, fits each queued proposal using
the control fitter and drains verification in blocks of eight attempts.
Only complete blocks count at a cut. A lower rate can therefore reach more
model opportunities by a fixed fit budget.

### Cold bootstrap

With no parents or donors and a 512-opportunity bootstrap, all four policies
kept all 96 independent draws over four seeds. Each performed 192 attempts,
grounded 117, reached the general solver 43 times, exhausted three work
budgets and completed 37 recipient checks. Each earned **5, 5, 7, 7** firsts
at 48 attempts per seed, or 125 per 1,000 attempts and 14 distinct entries
across seeds. Each had 20 model and four independent first credits, 20
original-recipient and four other-recipient firsts, one alternative and no
improvement. The two breakdowns are separate dimensions.

The time cut is the shortest final completed-block time amongst the four
policies for the same seed. An arm closing or reporting after its last block
can have a slightly longer full wall time. Clean seeds are 8, 19 and 31.
Their cuts were 2.431, 2.797 and 3.793 seconds. Rates use **all 17 completed
firsts** in those seeds and the sum of full arm durations. Model generation,
cache initialization and initial donor preparation occurred before these
clocks. These short replay rates do not estimate sustained training yield.

| Released capacity policy | Firsts at cut by seed | Whole wall by seed, s | Total fit / fallback CPU, ms | Wall s per first | Firsts per replay hour |
| --- | ---: | ---: | ---: | ---: | ---: |
| Control | 5, 5, 6 | 2.945, 2.807, 3.848 | 505 / 497 | 0.565 | 6,375 |
| Stateful | 5, 4, 6 | 2.452, 2.850, 3.933 | 311 / 301 | 0.543 | 6,627 |
| Related | 5, 3, 7 | 2.439, 3.377, 3.804 | 286 / 278 | 0.566 | 6,362 |
| Both | 5, 3, 6 | 2.618, 3.220, 3.877 | 320 / 312 | 0.571 | 6,299 |

Nothing was released in bootstrap. At the common cuts, individual paired
differences ranged from −2 to +1 first. Within the four equal subdivisions
of each cut, differences ranged from −3 to +3. These fluctuations under
identical decisions illustrate block-boundary and runtime uncertainty.

### Mature search

Every fifth parent was withheld by opportunity order, leaving 20 visible
parents. Every fourth archived binding was independently checked and
supplied the same six initial donor entries per replay. Only the remaining
18 can earn first credit. The adaptive draw rate interpolates from 1.0 to
its floor using an exponentially smoothed fraction of opportunities with
a usable visible parent, with smoothing 1/8 in this screen.

Seed vectors use **8, 19, 31, 53**. Three-edit sensitivity uses only **8, 19**
and has its own two-seed control below. The common completed fit budget is
40 attempts per seed. The final column pools firsts over the actual number
of attempted fits, including failures. The union deduplicates the endpoint
across the row's seeds.

| Policy | Attempts by seed | Firsts at 40 by seed | Endpoint firsts by seed | Sum / union | Per 1,000 attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Control | 68, 68, 68, 68 | 5, 3, 7, 4 | 7, 6, 11, 9 | 33 / 15 | 121.3 |
| Fixed 0.25 | 49, 52, 48, 45 | 5, 3, 10, 6 | 7, 6, 11, 9 | 33 / 15 | 170.1 |
| Adaptive 0.25 | 52, 54, 50, 49 | 5, 3, 9, 6 | 7, 6, 11, 9 | 33 / 15 | 161.0 |
| Fixed 0.05 | 45, 45, 45, 44 | 5, 5, 10, 7 | 7, 6, 11, 9 | 33 / 15 | 184.4 |
| Adaptive 0.05 | 49, 50, 48, 46 | 5, 5, 10, 6 | 7, 6, 11, 9 | 33 / 15 | 171.0 |
| Stateful 0.25 | 68, 68, 68, 68 | 5, 3, 7, 4 | 7, 6, 11, 8 | 32 / 15 | 117.6 |
| Stateful 0.50 | 67, 67, 68, 68 | 5, 4, 7, 4 | 6, 7, 10, 8 | 31 / 14 | 114.8 |
| Two refinements | 68, 68, 68, 68 | 6, 4, 7, 4 | 8, 7, 12, 9 | 36 / 15 | 132.4 |
| Two mixed | 68, 67, 67, 68 | 5, 3, 7, 4 | 7, 6, 11, 9 | 33 / 15 | 122.2 |
| Two insertions | 68, 68, 67, 68 | 5, 3, 7, 4 | 7, 6, 11, 9 | 33 / 15 | 121.8 |
| Release to stateful | 64, 66, 64, 63 | 7, 5, 7, 5 | 9, 9, 11, 9 | 38 / 16 | 147.9 |
| Release to related | 68, 68, 68, 68 | 8, 6, 8, 7 | 13, 11, 15, 15 | 54 / 17 | 198.5 |
| Release to both | 68, 68, 65, 65 | 8, 4, 8, 7 | 13, 9, 13, 13 | 48 / 17 | 180.5 |
| Control, first two seeds | 68, 68 | 5, 3 | 7, 6 | 13 / 11 | 95.6 |
| Three refinements | 68, 68 | 6, 4 | 8, 7 | 15 / 13 | 110.3 |
| Three mixed | 68, 67 | 5, 3 | 7, 6 | 13 / 11 | 96.3 |
| Three insertions | 67, 68 | 5, 3 | 7, 6 | 13 / 11 | 96.3 |

**No mature time match is available.** Both attempts for every seed had CPU
interference somewhere in the unit. Mature worker seconds recovered, solver
CPU, cost per entry, hourly rates and time-window differences remain unknown.
Fewer calls alone cannot establish the time saved.

### Work, diversity and credit

These are sums over the same seeds as above. Structures are distinct
submitted structures within each seed, with singletons occurring once.
Behaviors count additional distinct recorded visible behaviors above the
initial state. An alternative is a newly supported alternative recorded by
the publisher. Indirect counts mark a first with prior ancestry, which overlaps
its direct strategy. All such historical parents had unknown strategy.
Every mature first went to the proposal's own destination. There were no
retry firsts, recorded improvements or invalid assignments. All four-seed
arms exhausted three work budgets each. The two-seed rows exhausted one.

| Policy | Grounded / attempts | General calls | Checks | Structures / singletons | Behaviors | Alternatives | Indirect |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Control | 158 / 272 | 85 | 72 | 257 / 247 | 75 | 16 | 17 |
| Fixed 0.25 | 108 / 194 | 66 | 59 | 186 / 180 | 64 | 14 | 20 |
| Adaptive 0.25 | 114 / 205 | 71 | 61 | 197 / 191 | 67 | 14 | 18 |
| Fixed 0.05 | 99 / 179 | 63 | 57 | 172 / 167 | 63 | 13 | 20 |
| Adaptive 0.05 | 106 / 193 | 69 | 59 | 185 / 179 | 64 | 14 | 19 |
| Stateful 0.25 | 157 / 272 | 86 | 71 | 257 / 247 | 74 | 16 | 16 |
| Stateful 0.50 | 153 / 270 | 91 | 70 | 255 / 245 | 72 | 17 | 15 |
| Two refinements | 160 / 272 | 86 | 75 | 257 / 247 | 78 | 16 | 20 |
| Two mixed | 157 / 270 | 84 | 73 | 255 / 245 | 75 | 16 | 18 |
| Two insertions | 157 / 271 | 85 | 72 | 256 / 246 | 75 | 16 | 18 |
| Release to stateful | 124 / 257 | 129 | 76 | 249 / 243 | 69 | 25 | 24 |
| Release to related | 171 / 272 | 74 | 119 | 196 / 177 | 87 | 35 | 39 |
| Release to both | 149 / 266 | 98 | 98 | 224 / 210 | 81 | 30 | 33 |
| Control, first two seeds | 76 / 136 | 41 | 35 | 129 / 124 | 31 | 8 | 7 |
| Three refinements | 77 / 136 | 42 | 37 | 129 / 124 | 33 | 8 | 9 |
| Three mixed | 75 / 135 | 41 | 36 | 128 / 123 | 31 | 8 | 7 |
| Three insertions | 75 / 135 | 41 | 35 | 128 / 123 | 31 | 8 | 7 |

### Which opportunities changed

**Independent draws (T125).** Out of 96 opportunities, control drew 96.
Fixed 0.25 drew 18 (18.8%) and adaptive 0.25 drew 29 (30.2%). Fixed 0.05
drew three (3.1%), including zero in seed 53. Adaptive 0.05 drew 17 (17.7%).
The four reductions left 78, 67, 93 and 79 slots unused respectively.
The ordinary edits and transfers were held fixed. All four retained exactly
the same endpoint entries within each seed as control, reaching more of them
by the 40-attempt cut. Fixed 0.05 lost 80 singleton structures and 12
behaviors relative to control. No mature first was credited to an independent
draw, whereas cold search had four. Keep the cold rate and protect exploration.

**Edits (T126).** Of 80 ordinary donor opportunities, ten went to transfer.
Sixteen constant refits left 54 eligible edit opportunities. The control,
0.25 and 0.50 stateful policies selected 8, 12 and 27 stateful edits, with
8, 12 and 25 submitted. The two increases reduced endpoint firsts and
increased general-solver load. Keep 0.125.

At the 5% coordinated setting, each two-edit policy attempted three chains in
54 opportunities. Refinement accepted all three and received three first
credits. Mixed and repeated insertion accepted one and two, rejecting two
and one respectively, with zero first credits. The three-edit screen had
two attempts in 25 opportunities per policy. Refinement accepted both and
received two first credits. Mixed and repeated insertion each accepted one
and rejected one, with zero first credits. Rejections were invalid children.
No duplicate or unchanged chain was counted. Refinements warrant replication.
The two-step effect amounts to three proposals and no increase in the
four-seed union. Leave coordinated edits disabled by default.

**Redirection (T127).** All three policies used the same fixed 0.25 draw
decisions. Stateful redirection used 63 of 78 released slots, with 12
unavailable and three unsuccessful edits. Related redirection used all 78.
The mixture used 43 related and 29 stateful slots, with five unavailable
and one unsuccessful edit. Ordinary transfer accounted for ten additional
submissions in every row. Strategy credits below refer to the first receipt
for an entry, including ordinary and redirected work. A successful donor
refit can earn original-recipient credit at its destination.

| Policy | Model | Constant refit | Expression | Stateful | Transfer refit | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Control | 16 | 8 | 7 | 2 | 0 | 33 |
| Fixed 0.25 with unused slots | 13 | 11 | 7 | 2 | 0 | 33 |
| Release to stateful | 14 | 10 | 7 | 7 | 0 | 38 |
| Release to related | 15 | 9 | 7 | 2 | 21 | 54 |
| Release to both | 15 | 9 | 7 | 4 | 13 | 48 |

Removing redirection while keeping the reduced rate gave 24 firsts by the
common 40-attempt cut and 33 at completion. Stateful, related and combined
redirection gave 24, 29 and 27 at the cut, then 38, 54 and 48. In the full
related arm the number of firsts in the 1,000–9,999 and 10,000–99,999
bands rose from 23 and 10 to 34 and 20. No other band contributed firsts.
The mixture changes the number of opportunities for each route, so it cannot
identify a separate interaction between the two.

## T130 · Sensitivity and recommendation

Paired differences use the same seed's control. The last column recomputes
the mean endpoint difference after omitting each of the 13 family groups in
turn. The ranges are descriptive. Repeated entries and related structures
make individual fits dependent.

| Mature arm | Firsts gained at 40, mean | Endpoint gains by seed | Mean endpoint gain | Mean range omitting one family |
| --- | ---: | ---: | ---: | ---: |
| Stateful 0.25 | 0 | 0, 0, 0, −1 | −0.25 | −0.25 to 0 |
| Stateful 0.50 | 0.25 | −1, +1, −1, −1 | −0.50 | −0.75 to 0 |
| Two refinements | 0.50 | +1, +1, +1, 0 | 0.75 | 0.50 to 0.75 |
| Three refinements | 1.00 | +1, +1 | 1.00 | 0.50 to 1.00 |
| Release to stateful | 1.25 | +2, +3, 0, 0 | 1.25 | 0.50 to 1.25 |
| Release to related | 2.50 | +6, +5, +4, +6 | 5.25 | 1.25 to 5.25 |
| Release to both | 2.00 | +6, +3, +2, +4 | 3.75 | 1.25 to 3.75 |

All released-capacity policies retained every control entry at completion
within each seed. Related gains were concentrated in three family groups
with 16, 3 and 2 gains. The related arm covered eight groups against seven
for control and had 12 more visible behaviors but 70 fewer singleton
structures. It also required 119 recipient checks against 72. Fewer general
solver calls therefore do not settle end-to-end cost.

Retain the current defaults pending a clean mature time comparison on
independent families. Prioritize the related-refit arm, then replication of
the refinement result. Use the fixed reduced-rate arm to separate the effect
of removing independent work. A held-back comparison must measure sustained
discovery, optimizer uptake and diversity with the proposed components
removed individually. These runs did not change the optimizer, combine
experimental fitters with allocation, or establish a held-back training or
storage benefit. They provide partial evidence for T130. No policy change
is justified by this screen alone.

### Reproduction references

Use the [pinned private inputs](results.md) and the CPU reference build.
Run the scripts sequentially from this directory, with one thread each for
OpenMP, MKL, OpenBLAS and Rayon. The measured process had affinity to three
CPUs and used Python 3.12.14. Keep raw receipts and logs private.

```bash
python study/fits.py freeze "$EXPORT" "$PRIVATE/panels.json" "$SOURCES" "$PANEL" --size 24
python study/fits.py prime "$PANEL"
python study/fits.py time "$PANEL" "$PRIVATE/policy-fit-timing" > "$PRIVATE/policy-fit.log"
python study/allocation.py time "$PANEL" "$EXPORT" "$PRIVATE/policy-allocation-timing" > "$PRIVATE/policy-allocation.log"
```

| Receipt | SHA-256 |
| --- | --- |
| Fitting study | `e21d7f86c27493258ee06844c95bf80ee5c964ac26fd3047ae0a252340416de4` |
| Allocation study | `83a50daf62a7ac55f54537b7777c1b123e7ef2b6eefa488b61ef04166f5067b0` |
| Frozen inputs before priming | `a156daaf7e7bfc9e8366f212d9702efc9bc818fdebae12ea892e3275d716e0b7` |
| Primed cache | `9f47b02eb479f0e982415f1e1dfcc72abd1473f16c231db786ab7846756ba51c` |
| Native extension | `5474e79867c766d8af154c763cc6fb0512e2f3b17bd92fb600ec9e471a038a1a` |
