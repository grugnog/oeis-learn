# Visible-only exploration

## Registration

Keep the existing policy as the control. Use the CPU replay
[driver](../../tests/fixtures/exploration_study.py) and the [common
registration](trials.md). Compare three opt-in settings independently.

* After 512 model opportunities, reduce independent supply to
  max(0.25, 1 − preceding visible-parent availability). Update the
  availability estimate with smoothing 1/512 even on skipped draws.
  Preserve the search stream by drawing every budget and seed.
* Raise the stateful edit probability from 1/8 to 1/4.
* Attempt one additional expression edit on 5% of successful eligible
  non-transfer mutations. Preserve the first edit and retry position on
  failure. Retain both operator receipts on success.

Preserve transfer at 1/8 on eligible prompts. Reserve released draws for
no other strategy. Restoring a trial uses its saved policy. An explicit
conflicting setting is an error. No setting changes the writer grammar,
fit work limit or visible split.

### Sample and stopping rule

Use a frozen CPU writer initialized at seed 511. Precompute four legal
eight-prompt pages. Use paired search seeds 511–516 and alternate order.
Compare fresh runs with no parents to mature substitutes with visible
identity parents from real fitting and one verified seed, after 512
availability observations. Include one common identity control. For
each split take the first seven different non-identity powers by increasing
degree in the registered hash partition under keys `power/{degree}`.
Every source has 24 pairs starting at −9. Fit only the first 20. Compare
the full frozen program on all 24 to classify exact recipients separately
from fit success. Keep the unseen split closed until the driver works on
development. No tuning of shares or eligibility after registration.

The measured interval starts before releasing the first page and ends
after the last fit or retry and synchronous verification. Clear the fit
cache per leg. Use real native fast and solver work separately from fixed
solver-response isolation checks. Replay the ordered result prefixes at
the shorter elapsed time and separately at the smaller number of terminal
fit attempts, including failed full attempts before subset retries. Report
solver service, source, program and structure diversity, coverage and
remaining work. This is a small diagnostic. There is no changing writer,
learner or queue in this interval. Check these interfaces separately via
production checkpoint and publication tests. The prefix comparison cannot
support promotion alone. A proposed combined trial would need consistent
distinct unseeded gains without diversity loss across both stages on
development and holdout, followed by review with the maintainer.

## Results and decision

**Keep all three settings opt-in.** Reduced mature supply finished a fixed
model prefix sooner but lost diversity even at equal fit effort. Increasing
stateful edits moved work to the solver for fewer successful fits. Four
legal second steps per panel are insufficient evidence. No arm gained
a new distinct recipient. Do not combine or promote the settings.

Run `PYTHONPATH=tests:src python -m fixtures.exploration_study dev` and
then `holdout`. Each output row records a complete leg. An extra
`repeat=true` leg duplicates the control, with order reversed on alternate
seeds. A single page at seed 510 primes guest and solver outside each
stage. Every A/A pair agreed exactly on jobs, versions, subsets, outcomes,
assignments and recipients after removing clocks. All fresh variants
agreed exactly on these same fields. The [isolation
test](../../tests/test_search.py) varies hidden inputs while fixing
solver responses and checks transfer, retries, version, saved streams
and visible parent records.

### Work and diversity

Each row sums six complete prefixes of 32 opportunities. Programs count
distinct successful structure-and-assignment pairs within each leg.
Structures count distinct submitted shapes per leg, including failures.
Solver seconds include native solver-stage calls and cache hits. A
handoff does not count as a second fit attempt. A subset retry does.
Full prefixes all ended with zero unfinished fits.

| Panel and stage | Arm | Independent draws | Fits | Successful | Solver calls | Solver s | Programs | Structures | Seeded returns | Cross-target returns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development fresh | Control | 192 | 498 | 225 | 165 | 0.018 | 179 | 325 | 0 | 46 |
| Holdout fresh | Control | 192 | 477 | 246 | 146 | 0.029 | 199 | 324 | 0 | 129 |
| Development mature | Control | 192 | 752 | 333 | 287 | 0.029 | 220 | 432 | 72 | 67 |
| Development mature | Maturity | 50 | 575 | 252 | 212 | 0.023 | 150 | 307 | 55 | 51 |
| Development mature | Stateful | 192 | 771 | 318 | 333 | 0.039 | 218 | 440 | 73 | 66 |
| Development mature | Double | 192 | 752 | 332 | 288 | 0.036 | 220 | 433 | 71 | 66 |
| Holdout mature | Control | 192 | 719 | 365 | 251 | 0.028 | 248 | 428 | 92 | 194 |
| Holdout mature | Maturity | 50 | 548 | 282 | 184 | 0.019 | 176 | 304 | 72 | 161 |
| Holdout mature | Stateful | 192 | 737 | 352 | 294 | 0.028 | 246 | 432 | 92 | 184 |
| Holdout mature | Double | 192 | 719 | 364 | 252 | 0.025 | 248 | 429 | 91 | 193 |

All mature arms selected transfer 19 times in 168 eligible opportunities
on each split. Donor hits produced 9 and 12 refits respectively. Other
selected slots fell through to ordinary edits. Stateful selections rose
from 20 to 49 of 183 on development and 19 to 48 of 180 on holdout.
Double attempted eight coordinated changes on each split. Four succeeded
and four deterministically retained their first edit. No native fit
approached the 5 s limit. The slowest solver calls were 72.47 ms and
33.06 ms. The synchronous harness has no process timeout watchdog.
Live timeouts remain separate worker failures and never prove inconsistency.

### Source attribution

Cells show attempted fits / successful fits / solver milliseconds on
the full mature prefixes, rounded independently. A proposal gets one
operation even when it has a donor, two edits or a subset retry.
Released draws can move later cursor numbers and their retry subsets.

| Panel and arm | Model | Independent | Expression | Stateful | Transfer refit |
| --- | --- | --- | --- | --- | --- |
| Development control | 258 / 120 / 7 | 234 / 111 / 11 | 211 / 92 / 6 | 40 / 1 / 5 | 9 / 9 / <1 |
| Development maturity | 258 / 116 / 6 | 57 / 30 / 1 | 211 / 96 / 10 | 40 / 1 / 6 | 9 / 9 / <1 |
| Development stateful | 258 / 120 / 8 | 234 / 111 / 12 | 174 / 75 / 9 | 96 / 3 / 10 | 9 / 9 / <1 |
| Development double | 258 / 120 / 9 | 234 / 111 / 17 | 211 / 91 / 6 | 40 / 1 / 4 | 9 / 9 / <1 |
| Holdout control | 240 / 138 / 5 | 228 / 116 / 6 | 201 / 99 / 12 | 38 / 0 / 5 | 12 / 12 / <1 |
| Holdout maturity | 240 / 134 / 6 | 57 / 32 / 1 | 201 / 103 / 8 | 38 / 1 / 4 | 12 / 12 / <1 |
| Holdout stateful | 240 / 138 / 4 | 228 / 116 / 9 | 163 / 84 / 7 | 94 / 2 / 8 | 12 / 12 / <1 |
| Holdout double | 240 / 138 / 5 | 228 / 116 / 5 | 201 / 98 / 12 | 38 / 0 / 4 | 12 / 12 / <1 |

The development powers were 2 through 8. Only the shared identity
control was solved. Fresh first full returns came from independent
draws on five seeds and the model on one, at cursors 6–23. Fresh model
fits were 120 of 258 and independent fits 105 of 240. Holdout powers
were 0, 17, 20, 25, 32, 37 and 39. Every fresh holdout seed first solved
the constant at model cursor 3. Fresh model fits were 138 of 240 and
independent fits 108 of 237. All arms solved both easy holdout entries
on every seed. After removing the seed, mature holdout had one distinct
recipient per seed. In the control, model, independent and expression
sources supplied respectively 72, 37 and 41 exact returns to that same
recipient. Maturity reduced independent returns to 15. Stateful reduced
expression returns to 32. Double preserved all three counts. Removing
the single constant family leaves zero unseeded mature gains on either
panel. Counting shared returns as independent discoveries would conceal
this limitation. No learning draws or optimizer steps were issued in
these frozen comparisons. Actual learning benefit remains unmeasured.

### Supplier overlap and uncertainty

Count each cursor once for a legal submission. No invalid source or
timeout outcome was observed. Each cell reports submissions / distinct
programs / distinct structures / same-origin returns / cross-target
returns. Distinct counts are local to a source and seed. Multiple
sources can supply the same program or structure. For instance the 96
model and 100 independent fresh development programs cover a union of
179 across seeds. Use the union for overall diversity. Rows other than
fresh measure mature supply.

| Panel and arm | Model | Independent | Expression | Stateful | Transfer refit |
| --- | --- | --- | --- | --- | --- |
| Development fresh | 192 / 96 / 162 / 0 / 18 | 192 / 100 / 185 / 2 / 28 | — | — | — |
| Development control | 192 / 96 / 162 / 0 / 18 | 192 / 106 / 187 / 1 / 24 | 163 / 49 / 108 / 4 / 16 | 20 / 1 / 18 / 0 / 0 | 9 / 5 / 5 / 0 / 9 |
| Development maturity | 192 / 92 / 162 / 0 / 18 | 50 / 30 / 50 / 0 / 8 | 163 / 52 / 108 / 4 / 16 | 20 / 1 / 18 / 0 / 0 | 9 / 5 / 5 / 0 / 9 |
| Development stateful | 192 / 96 / 162 / 0 / 18 | 192 / 106 / 187 / 1 / 24 | 134 / 43 / 93 / 4 / 15 | 49 / 3 / 39 / 2 / 0 | 9 / 5 / 5 / 0 / 9 |
| Development double | 192 / 96 / 162 / 0 / 18 | 192 / 106 / 187 / 1 / 24 | 163 / 49 / 109 / 4 / 15 | 20 / 1 / 18 / 0 / 0 | 9 / 5 / 5 / 0 / 9 |
| Holdout fresh | 192 / 108 / 156 / 18 / 84 | 192 / 103 / 185 / 10 / 45 | — | — | — |
| Holdout control | 192 / 108 / 156 / 18 / 84 | 192 / 111 / 186 / 15 / 51 | 161 / 55 / 105 / 15 / 47 | 19 / 0 / 18 / 0 / 0 | 12 / 5 / 5 / 0 / 12 |
| Holdout maturity | 192 / 104 / 156 / 18 / 84 | 50 / 32 / 50 / 6 / 18 | 161 / 58 / 105 / 15 / 47 | 19 / 1 / 18 / 0 / 0 | 12 / 5 / 5 / 0 / 12 |
| Holdout stateful | 192 / 108 / 156 / 18 / 84 | 192 / 111 / 186 / 15 / 51 | 132 / 48 / 87 / 14 / 37 | 48 / 2 / 37 / 2 / 0 | 12 / 5 / 5 / 0 / 12 |
| Holdout double | 192 / 108 / 156 / 18 / 84 | 192 / 111 / 186 / 15 / 51 | 161 / 55 / 106 / 15 / 46 | 19 / 0 / 18 / 0 / 0 | 12 / 5 / 5 / 0 / 12 |

For each source the following 95% bootstrap intervals measure the
**mean change in successful fits per seed** on the complete mature
prefix. Resample the six paired seed differences as for elapsed time.
Zero indicates identical success counts on every seed. These intervals
condition on the frozen writer and prompts. They describe individual
contrasts without any adjustment for multiple comparisons.

| Panel and arm | Model | Independent | Expression | Stateful | Transfer refit |
| --- | --- | --- | --- | --- | --- |
| Development maturity | -1.0 to -0.3 | -16.5 to -10.5 | 0.2 to 1.3 | -0.5 to 0.5 | 0 |
| Development stateful | 0 | 0 | -3.8 to -1.8 | 0.0 to 0.7 | 0 |
| Development double | 0 | 0 | -0.5 to 0.0 | 0 | 0 |
| Holdout maturity | -1.0 to -0.3 | -17.2 to -11.0 | 0.2 to 1.3 | 0.0 to 0.5 | 0 |
| Holdout stateful | 0 | 0 | -3.0 to -1.8 | 0.0 to 0.7 | 0 |
| Holdout double | 0 | 0 | -0.5 to 0.0 | 0 | 0 |

### Paired prefixes

The driver's `summary` function cuts each pair at the smaller per-seed
attempt count or shorter active time. Cells show control / candidate
totals. Pending counts submitted jobs still unfinished at the last
recorded event. Elapsed time includes synchronous verification. Distinct
unseeded mature coverage stayed at zero on development and one per seed
on holdout at all these cuts.

| Panel and arm | Cut | Attempts | Successful | Programs | Structures | Pending |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Development maturity | Effort | 575 / 575 | 251 / 252 | 168 / 150 | 332 / 307 | 89 / 0 |
| Development maturity | Time | 528 / 575 | 251 / 252 | 170 / 150 | 335 / 307 | 99 / 0 |
| Development stateful | Effort | 752 / 752 | 333 / 318 | 220 / 218 | 432 / 440 | 0 / 19 |
| Development stateful | Time | 680 / 714 | 309 / 299 | 206 / 204 | 410 / 416 | 29 / 17 |
| Development double | Effort | 752 / 752 | 333 / 332 | 220 / 220 | 432 / 433 | 0 / 0 |
| Development double | Time | 723 / 639 | 328 / 300 | 219 / 200 | 431 / 395 | 20 / 58 |
| Holdout maturity | Effort | 548 / 548 | 270 / 282 | 187 / 176 | 327 / 304 | 70 / 0 |
| Holdout maturity | Time | 534 / 548 | 276 / 282 | 193 / 176 | 342 / 304 | 78 / 0 |
| Holdout stateful | Effort | 719 / 719 | 365 / 352 | 248 / 246 | 428 / 432 | 0 / 18 |
| Holdout stateful | Time | 673 / 706 | 351 / 349 | 239 / 245 | 416 / 429 | 36 / 21 |
| Holdout double | Effort | 719 / 719 | 365 / 364 | 248 / 248 | 428 / 429 | 0 / 0 |
| Holdout double | Time | 699 / 637 | 357 / 329 | 243 / 224 | 422 / 392 | 16 / 64 |

### Timing uncertainty

On the CPU release build with a four-CPU quota on Xeon Platinum 8573C,
development and holdout took 20.63 s and 19.89 s including setup. Peak
RSS was 401,104 and 402,284 KiB. Across these runs two throttled periods
cost 4.6 ms, one-minute load moved from 1.28 to 1.55 and steal counters
advanced. Use the natural log of each seed's elapsed ratio, the median
of those logs and its exponential. The interval uses ranks 25 and 975
from 1,000 paired seed resamples with replacement using Random(511).
AB and BA show the exponentiated medians by relative order.

| Mature panel and contrast | Median ms A / B | Log ratio | Ratio | 95% interval | AB / BA |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development A/A | 123.7 / 161.7 | 0.193 | 1.213 | 0.995–1.513 | 1.332 / 1.014 |
| Development maturity | 123.7 / 90.5 | −0.255 | 0.775 | 0.714–0.855 | 0.720 / 0.828 |
| Development stateful | 123.7 / 116.1 | 0.000 | 1.000 | 0.785–1.189 | 0.999 / 1.085 |
| Development double | 123.7 / 126.4 | 0.022 | 1.022 | 0.957–1.411 | 1.013 / 1.205 |
| Holdout A/A | 124.8 / 153.3 | 0.175 | 1.191 | 1.039–1.296 | 1.230 / 1.058 |
| Holdout maturity | 124.8 / 97.7 | −0.252 | 0.778 | 0.690–0.865 | 0.773 / 0.840 |
| Holdout stateful | 124.8 / 123.4 | −0.012 | 0.988 | 0.927–1.023 | 0.981 / 1.017 |
| Holdout double | 124.8 / 130.4 | 0.077 | 1.080 | 0.957–1.284 | 0.997 / 1.222 |

Fresh control medians were 96.4 and 89.8 ms with A/A ratios of 1.063
and 1.130. The magnitude and order dependence of same-build shifts
preclude a speed claim. Shorter mature runs also performed less work.
