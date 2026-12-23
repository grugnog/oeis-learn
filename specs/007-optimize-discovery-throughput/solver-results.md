# CPU solver replay on workstation data

**Keep the Rust fast pass and Z3 as the default.** cvc5 earned a trial
as the first general engine with Z3 fallback. Its speed advantage depends
on rare problems and it changes valid bindings. Using it alone lost too
many known successes. Trying it after Z3 exhausted its work limit
preserved all shared bindings on this capture but left the worst waits.

[Policies and calibration](solver-policies.md) · [Decision rule](contracts/solver.md) · [Short HIP results](short-results.md) · [Reproduction](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-17-cpu-solver-comparison)

On the original 4,076 assignments, 100 ms of cvc5 with Z3 fallback
used **46.00 / 46.34 service seconds** against the reference's
107.23 / 107.56 in the two orders. This reduced measured service by
57.1% / 56.9%, or 56.9% / 56.7% including setup, retirement and
verification. The 250 ms policy cut archived service by
38.4% / 42.3% and assigned service by 53.3% / 53.5%.

## Which questions the data answer

- **Can a second solver recover the same programs?** Both cvc5-first
  limits and Z3-first fallback verified all 606 archived successes,
  including the two that Z3 missed. Calibrated cvc5 on its own verified
  583. At the actual Z3 call boundary it kept just 138 of 161 Z3 wins.
- **Does it help on incoming work?** The cvc5-first combinations gained
  one verified subset fit on the originally assigned requests and lost
  none. No additional full visible fit resulted. The largest potential
  gain is spending less time on unsuccessful requests.
- **Can this change without affecting learning?** Different parameters
  can predict different terms and change scores, edits and pending work.
  Even the Z3 answer can depend on which earlier requests used Z3.
  A fixed replay cannot measure the resulting discovery trajectory.

## Provenance and protocol

The [workstation export](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#export-visible-problems-on-the-workstation)
SHA-256 was `2fba03c08217396624d3e82c28ea3ff2be26a8992f96bc2c7312fe0c21b44ba7`.
The CPU replay used `5b9c6ed76fe7f367dc21fd87f5f9eac13b07c709` on Linux,
Python 3.12.14, Xeon Platinum 8573C, logical CPU 2, the trial extension,
Z3 5.4.1.0 and cvc5 1.4.0. The local study identity was
`750540e469f415adcbf6f5056a1f1a70c34f8217a882096e8763c1a4034f427a`.
Both workstation reviews passed the repository reader at the same
workstation revision, `cd7e17d7`. Counts below reconcile to those reviews.
The visible projection does not carry a signed link to the private
databases or saved witnesses. Witness validation ran at export.

| Population | Cases | Entry groups | Templates | Full / proper subset | Retry requests |
|---|---:|---:|---:|---:|---:|
| Calibration | 512 | 451 | 477 | 512 / 0 | 0 |
| Published successes | 606 | 525 | 533 | 606 / 0 | 0 |
| All parameterized requests | 6,098 | 1,923 | 2,670 | 3,108 / 2,990 | 2,384 |
| Originally assigned requests | 4,076 | 1,617 | 2,244 | 2,197 / 1,879 | 1,575 |

The archived sample drew 2,048 of 516,964 published pairs. The original
forms of 1,442 had no fit parameters. Recovered successes are selected
for prior success and use the whole visible prompt. The incoming capture
included both regions of the 256-page HIP run. Of 8,522 requests,
2,424 had no parameters. The remaining 6,098 include all 4,076 original
assignments, 1,964 other requests and 58 capacity skips. A replay on
skipped work estimates hypothetical coverage. The 58 included three
verified subset fits and no full fit with the reference. The two
incoming rows describe overlapping populations and must never be added.

Workers received the source and visible terms with the exact selected
positions. Only those positions entered the equations. We verified
each binding independently by executing the program on the visible
prompt. No hidden terms, archived assignment or live solver results
were available to a fitter. Each arm ran in its own process, in forward
and reverse **policy** order. Cases retained their original order,
including repeats. Assigned results select the same rows from those
passes. They include the fast pass, and engine history may include
work that was never dispatched in the application.

The shared 30-second started-fit limit remained active. Z3 retained
1,000,000 work units per check. cvc5 uses different units and a cooperative
time limit. We charged late replies and discarded late answers. A late
proof of inconsistency does not trigger fallback. A worker killed by
the outer watchdog cannot supply exact call counts or continue to a
second engine. Each arm keeps those cases in its denominator.

### Prior workstation archive control

The original CPU screen on the workstation recorded 604 verified
fits, 163 Z3 calls and 10.72 service seconds. Replacing or supplementing
the fast pass with the bounded Rust fitter kept 604, avoided just two
Z3 calls, changed 18 bindings and took 11.90 / 11.93 s. The combined
exact rules without a general engine recovered 445. The original cvc5
substitution recovered 596 in 52.90 s. Ten unsuccessful requests took
49.49 s. These different hardware timings motivate the experiment.
All cost comparisons below use the new local control.

### Calibration

We excluded every pilot entry and template present in either evaluation
population and checked that both intersections were empty. The reference
solved 510 of 512 in 14.44 service seconds, with 121 actual Z3 calls.
Under a 250 ms cooperative ceiling, 10,000 / 50,000 / 200,000 cvc5 units
verified 468 / 490 / 492 in 1.89 / 4.56 / 7.66 s. Highest coverage
selected 200,000 units for the standalone challenger. Structural routing
sent one-slot templates to that challenger and all others to Z3.
Only five archived and three assigned cvc5 checks resulted. The two
cvc5-first combinations kept their independent 1,000,000-unit limits.

## Why the ordering matters

The current route settled 443 of the archived programs before calling
Z3. Z3 fitted 161 and exhausted its limit twice. With 250 ms first,
cvc5 supplied 140 answers and the 23 second attempts supplied the rest.
The 100 ms policy required 25 and 26 Z3 rescues in the two orders.
The same one-case shift changed a verified binding between passes.
The longer cap was more efficient on these archived successes.
The cvc5-only policy lost 19 Z3 wins in straight-line multi-slot
programs and four in control flow, while gaining one in each family.

On incoming assignments, the reference settled 90 of its 261 fits
before an actual Z3 check. Of 278 confirmed Z3 checks, 171 fitted,
104 proved inconsistency and three exhausted the limit. Three additional
attempts hit the outer deadline. Both cvc5-first combinations kept the
171 verified Z3 wins. The Z3-first backup only runs on resource
exhaustion, so it cannot rescue the three wall timeouts.

### A small number of expensive requests

Four of 4,076 assignments consumed about 93% of reference service in
the first pass. All four used loops. Two were related requests for
the same entry and template, leaving just three entry groups. This is
a post hoc sensitivity calculation. The primary comparison retains all
four and their full costs. Each cell reports pass 1 / pass 2.

| Policy | Assigned service s | Four cases s | Other service s | Other total s |
| --- | ---: | ---: | ---: | ---: |
| Reference | 107.23 / 107.56 | 100.01 / 100.32 | 7.22 / 7.24 | 8.12 / 8.20 |
| cvc5 100 → Z3 | 46.00 / 46.34 | 40.59 / 40.72 | 5.41 / 5.62 | 6.04 / 6.25 |
| cvc5 250 → Z3 | 50.08 / 50.06 | 40.87 / 41.33 | 9.21 / 8.73 | 9.88 / 9.38 |
| Z3 → cvc5 100 | 107.91 / 108.95 | 100.18 / 100.56 | 7.73 / 8.38 | 8.73 / 9.38 |
| cvc5 alone | 7.80 / 7.88 | 0.85 / 0.87 | 6.95 / 7.01 | 7.57 / 7.68 |
| Structural | 109.42 / 108.84 | 101.80 / 100.92 | 7.62 / 7.92 | 8.61 / 9.00 |

- One subset retry exhausted the reference wall limit. Both cvc5-first
  policies exhausted their short first attempt, then **Z3** proved
  inconsistency in under a second. Routing changed Z3's prior work.
  Crediting cvc5 with the proof would be incorrect.
- A full fit hit the 30-second watchdog in both fallback directions.
  Its related subset retry took about 10 seconds to reject with Z3.
  The fixed stream includes that retry even if the corresponding
  replayed full fit would no longer generate it.
- On the other full fit, cvc5 proved inconsistency in roughly 23 ms
  where Z3 repeatedly ran into the 30-second limit. This is a direct
  engine advantage on one hard problem.

Changing a few unsuccessful cases dominates the mean. The 100 ms
policy also lowered the remaining service cost. The 250 ms policy
spent more on remaining assignments than the reference in both passes.
Even the 99th percentile of assigned service time excludes the four
most expensive cases.
Neither outcome measures parallel learner throughput.

### What changes in learning

The extra verified assignment came from a retry. It matched only
the two selected terms of a 20-term visible prompt. The reference and
both cvc5-first policies matched all visible terms on the same 51
assigned problems. On 83 shared solves with changed bindings in the
first pass, we independently re-ran both programs and the repository's
[visible score](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/crates/oeis-core/src/score.rs#L281-L335).

- Seven already matched the full prompt. Among the 83 cases, 73
  predicted different outcomes at one or more unselected visible
  positions. The two programs disagreed on 674 of the 720 unselected
  positions. Reference bindings matched two of those 720 positions
  exactly, and the cvc5-first routes matched six.
- Four programs matched more terms, 79 matched the same number, and
  none matched fewer. With the 100 ms policy the exact error ratio
  improved on 47 problems, worsened on 13 and tied on 23. At 250 ms
  the counts were 48, 12 and 23. The comparison uses visible data
  only. It cannot establish generalization or archive yield.
- Counts alone hide changed retries. A full-prompt inconsistency can
  trigger [a subset attempt](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/run.py#L941-L957).
  On the assigned full prompts the 100 ms policy made one request
  eligible for a retry and removed eligibility from another. The
  250 ms policy added one eligible request. On one full request a
  cvc5 proof arrived about 147 ms into the 100 ms attempt. Discarding
  it changed the status to timeout. The longer policy kept the proof.
  The 100 and 250 ms settings are cooperative limits, with an independent
  outer watchdog. Late work and repeated preparation count in elapsed
  time. A 100 ms cap cannot bound the actual service to 100 ms.

### A controlled check of Z3 history

The structural rule sent only three assigned checks to cvc5, yet all
15 alternate bindings on the assigned subset came from Z3. Its 27
archived alternate bindings came from Z3 as well. We isolated the
first archived difference by replaying the same prefix in four fresh
processes, in include, omit, omit, include order. Each process used
the same Rust Z3 entry point, selected inputs and limits. Omitting
the one earlier Z3 call routed away by the structural policy changed
the later answer each time. Including the call reproduced the reference
binding twice, omitting it reproduced the structural binding twice.
Both answers passed independent execution. This demonstrates sensitivity
to earlier calls, without establishing the internal cause of any timeout.
Identical input to the same engine is insufficient for binding replay
if the sequence of calls changes.

## Can the bounded Rust pass replace or supplement the fast fitter?

**Keep the current fast pass.** A separate coverage check stopped
before either general engine. We used the same private worker, deadline,
independent verifier and positions. Each of five stage combinations
ran in forward and reverse order on both populations. All per-case
statuses and bindings repeated. This exploratory check isolates fast
coverage and presolve cost. It excludes downstream queueing and general
solver time.

| Stages on 6,098 requests | Verified | Inconsistent | Needs next engine | Service ms, 1 / 2 |
|---|---:|---:|---:|---:|
| Current fast | 75 | 1,889 | 4,134 | 514 / 506 |
| Bounded replacement | 62 | 1,141 | 4,895 | 448 / 444 |
| Fast then bounded | 75 | 1,915 | 4,108 | 652 / 635 |
| Fast then current presolve | 165 | 5,005 | 285 | 1,004 / 928 |
| Fast, bounded, presolve | 165 | 5,005 | 285 | 1,122 / 1,047 |

Both presolve rows also returned 632 unsupported and 11 invalid-operation
outcomes. The replacement was slightly cheaper up front but deferred
761 more requests. Supplementing the fast pass moved 26 inconsistency
proofs earlier without adding a fit. All 26 were originally assigned
and the current presolver handled every one. The same 281 assigned
problems still required a general engine. On the archive, adding the
bounded pass before presolve increased verified fits from 443 to 445
and reduced general-engine demand from 163 to 161. The earlier full
workstation screen showed no net speedup there either. The evidence
favors keeping the existing exact rules and directing solver work at
the expensive remaining requests.

### Validation and repeatability

All 82,496 primary case results reconciled across the 512-case pilot
with four strategies and two passes of six policies on 606 archived
and 6,098 incoming cases. The assigned subset appears only once per
incoming pass. Independently checked receipts showed no invalid binding,
oracle failure, infrastructure failure or proof contradicting a known
or verified witness across either order. Resuming on the same data
and code reproduced the aggregate summary byte for byte. The primary
replay took 19 min 34 s including checkpoints. Summary SHA-256 was
`1a9bebc0804f9cedc5ec3da6c324d50a3ef4d1c176fc9ce5e733512fb518773d`.
All 83 focused solver and short comparison tests passed on CPU.
Private inputs and per-case outputs remain outside the repository.

## Decision and next experiment

1. **Advance cvc5 first with Z3 fallback for development.** Prefer
   100 ms for incoming throughput and use 250 ms as the recovery and
   latency comparison. Keep the exact presolver. No first-pass
   replacement follows from this test.
2. **Keep Z3 first as the lower-disruption comparison.** Resource
   exhaustion triggered two cvc5 calls on the archive and three on
   assigned work. This recovered the same extra fits without changing
   a shared binding in this replay. It still changes terminal outcomes,
   and it offers little protection from long native checks.
3. **Do not switch to cvc5 alone or the pilot split.** The standalone
   result trades time for more unresolved cases. One control-flow
   retry that solved in about 208 ms in pass 1 took 274 ms and missed
   its cap in pass 2. The split has too little coverage and no
   demonstrated advantage.
4. Before a change in training, agree on loss margins, a held-out
   population, independent blocks and a stopping rule. Replay selected
   policies against the same new solver arrivals with isolated
   worker histories and the same number of seats. Compare queue waits,
   timeout and replacement cost, subset decisions, RNG consumption,
   full scores and downstream admission. Require comparable discovery
   time and fitting work and explicit review of the changed bindings.
   Do not spend a HIP run on solver selection alone.

These are exploratory CPU measurements on two selected catalog regions
and a success-biased archive. Reversing policy order is a repeat on
the same cases. It does not create independent evidence for a confidence
interval. No held-out threshold, equivalence claim or production solver
decision follows from this data.

## Detailed results

A verified fit matches all selected positions. Full counts require
every visible position. Wins, losses and alternate valid bindings are
paired with the reference. Unknown counts are interrupted cases whose
final stage did not return an engine count. Rescues count verified
fits among second general-engine attempts. Timeout includes cooperative
expiry as well as the outer watchdog. Limit counts resource exhaustion.
Overruns count reported attempts that exceeded their individual limits.
Outcomes common to both orders occupy one row.

Service measures request transport and fitting through the final reply
or cutoff. Total adds process startup and retirement, local validation
and independent execution. CPU includes the owner and child. Unsolved
service includes proofs of inconsistency. Per-case costs divide by
all cases, including failures. The assigned subset charges setup only
when the corresponding request started a worker. The full stream
contains every restart. Times exclude report preparation and checkpoint
writes by the experiment controller.

### Archived successes

| Policy | Verified | Wins / losses | Other binding | Full | Z3 / cvc5 / unknown | Rescued / second attempts | Timeout / limit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 604 | +0 / −0 | 0 | 604 | 163 / 0 / 0 | 0 / 0 | 0 / 2 |
| cvc5 100 → Z3 (1) | 606 | +2 / −0 | 48 | 606 | 25 / 163 / 0 | 25 / 25 | 0 / 0 |
| cvc5 100 → Z3 (2) | 606 | +2 / −0 | 49 | 606 | 26 / 163 / 0 | 26 / 26 | 0 / 0 |
| cvc5 250 → Z3 | 606 | +2 / −0 | 47 | 606 | 23 / 163 / 0 | 23 / 23 | 0 / 0 |
| Z3 → cvc5 100 | 606 | +2 / −0 | 0 | 606 | 163 / 2 / 0 | 2 / 2 | 0 / 0 |
| cvc5 alone | 583 | +2 / −23 | 42 | 583 | 0 / 163 / 0 | 0 / 0 | 22 / 1 |
| Structural | 603 | +0 / −1 | 27 | 603 | 158 / 5 / 0 | 0 / 0 | 0 / 3 |

| Policy (pass) | Service s | Total s | CPU s | Unsolved service s | Total ms/case | Service p50 / p95 / p99 / max ms | Overruns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference (1) | 22.33 | 24.17 | 24.06 | 0.41 | 39.883 | 0.345 / 281.337 / 568.833 / 2,640.953 | 0 |
| Reference (2) | 23.83 | 25.89 | 25.57 | 0.41 | 42.723 | 0.391 / 282.668 / 608.436 / 2,625.441 | 0 |
| cvc5 100 → Z3 (1) | 17.09 | 18.94 | 18.86 | 0.00 | 31.249 | 0.350 / 50.802 / 621.266 / 2,723.808 | 25 |
| cvc5 100 → Z3 (2) | 17.87 | 19.74 | 19.65 | 0.00 | 32.581 | 0.361 / 61.149 / 588.607 / 2,797.656 | 26 |
| cvc5 250 → Z3 (1) | 13.75 | 15.57 | 15.52 | 0.00 | 25.686 | 0.347 / 50.614 / 431.490 / 2,595.236 | 23 |
| cvc5 250 → Z3 (2) | 13.74 | 15.59 | 15.55 | 0.00 | 25.729 | 0.371 / 54.182 / 432.613 / 2,663.333 | 23 |
| Z3 → cvc5 100 (1) | 22.92 | 24.85 | 24.70 | 0.00 | 41.011 | 0.382 / 308.285 / 557.012 / 2,598.437 | 0 |
| Z3 → cvc5 100 (2) | 22.52 | 24.41 | 24.31 | 0.00 | 40.284 | 0.376 / 280.450 / 538.855 / 2,620.056 | 0 |
| cvc5 alone (1) | 9.78 | 11.68 | 11.55 | 7.20 | 19.266 | 0.368 / 48.342 / 300.112 / 707.002 | 22 |
| cvc5 alone (2) | 9.88 | 11.67 | 11.59 | 7.38 | 19.265 | 0.358 / 55.356 / 318.549 / 737.535 | 22 |
| Structural (1) | 22.68 | 24.47 | 24.37 | 1.01 | 40.371 | 0.386 / 272.812 / 585.482 / 2,762.154 | 0 |
| Structural (2) | 22.71 | 24.71 | 24.61 | 1.03 | 40.778 | 0.373 / 273.658 / 556.352 / 2,650.692 | 0 |

### Assigned requests

| Policy | Verified | Wins / losses | Other binding | Full | Z3 / cvc5 / unknown | Rescued / second attempts | Timeout / limit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 261 | +0 / −0 | 0 | 51 | 278 / 0 / 3 | 0 / 0 | 3 / 3 |
| cvc5 100 → Z3 | 262 | +1 / −0 | 83 | 51 | 15 / 280 / 1 | 2 / 15 | 2 / 2 |
| cvc5 250 → Z3 | 262 | +1 / −0 | 83 | 51 | 14 / 280 / 1 | 1 / 14 | 1 / 2 |
| Z3 → cvc5 100 | 262 | +1 / −0 | 0 | 51 | 278 / 3 / 3 | 1 / 3 | 5 / 0 |
| cvc5 alone (1) | 261 | +1 / −1 | 83 | 51 | 0 / 281 / 0 | 0 / 0 | 15 / 0 |
| cvc5 alone (2) | 260 | +1 / −2 | 82 | 51 | 0 / 281 / 0 | 0 / 0 | 16 / 0 |
| Structural | 261 | +0 / −0 | 15 | 51 | 275 / 3 / 3 | 0 / 0 | 3 / 3 |

| Policy (pass) | Service s | Total s | CPU s | Unsolved service s | Total ms/case | Service p50 / p95 / p99 / max ms | Overruns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference (1) | 107.23 | 108.16 | 107.72 | 105.08 | 26.535 | 0.160 / 2.512 / 11.056 / 30,088.360 | 0 |
| Reference (2) | 107.56 | 108.54 | 108.08 | 105.34 | 26.630 | 0.153 / 2.572 / 11.021 / 30,032.003 | 0 |
| cvc5 100 → Z3 (1) | 46.00 | 46.63 | 46.42 | 44.42 | 11.441 | 0.176 / 2.881 / 9.068 / 30,033.343 | 16 |
| cvc5 100 → Z3 (2) | 46.34 | 46.98 | 46.73 | 44.58 | 11.525 | 0.174 / 2.931 / 10.183 / 30,029.679 | 16 |
| cvc5 250 → Z3 (1) | 50.08 | 50.76 | 50.53 | 48.06 | 12.453 | 0.174 / 3.004 / 9.940 / 30,032.654 | 14 |
| cvc5 250 → Z3 (2) | 50.06 | 50.72 | 50.43 | 48.02 | 12.445 | 0.176 / 2.978 / 9.896 / 30,034.123 | 14 |
| Z3 → cvc5 100 (1) | 107.91 | 108.98 | 108.54 | 105.46 | 26.738 | 0.169 / 2.594 / 11.292 / 30,032.060 | 2 |
| Z3 → cvc5 100 (2) | 108.95 | 109.98 | 109.54 | 106.30 | 26.981 | 0.183 / 2.683 / 12.696 / 30,031.189 | 2 |
| cvc5 alone (1) | 7.80 | 8.43 | 8.38 | 6.97 | 2.067 | 0.163 / 2.724 / 8.458 / 885.833 | 15 |
| cvc5 alone (2) | 7.88 | 8.54 | 8.29 | 7.16 | 2.096 | 0.175 / 2.900 / 10.890 / 888.442 | 16 |
| Structural (1) | 109.42 | 110.44 | 110.12 | 107.21 | 27.094 | 0.173 / 2.680 / 10.809 / 30,031.558 | 0 |
| Structural (2) | 108.84 | 109.95 | 109.45 | 106.41 | 26.976 | 0.196 / 2.730 / 13.057 / 30,032.968 | 0 |

### All parameterized requests

| Policy | Verified | Wins / losses | Other binding | Full | Z3 / cvc5 / unknown | Rescued / second attempts | Timeout / limit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 339 | +0 / −0 | 0 | 78 | 282 / 0 / 3 | 0 / 0 | 3 / 3 |
| cvc5 100 → Z3 | 340 | +1 / −0 | 85 | 78 | 16 / 284 / 1 | 2 / 16 | 2 / 2 |
| cvc5 250 → Z3 | 340 | +1 / −0 | 85 | 78 | 15 / 284 / 1 | 1 / 15 | 1 / 2 |
| Z3 → cvc5 100 | 340 | +1 / −0 | 0 | 78 | 282 / 3 / 3 | 1 / 3 | 5 / 0 |
| cvc5 alone (1) | 339 | +1 / −1 | 85 | 78 | 0 / 285 / 0 | 0 / 0 | 16 / 0 |
| cvc5 alone (2) | 338 | +1 / −2 | 84 | 78 | 0 / 285 / 0 | 0 / 0 | 17 / 0 |
| Structural | 339 | +0 / −0 | 15 | 78 | 279 / 3 / 3 | 0 / 0 | 3 / 3 |

| Policy (pass) | Service s | Total s | CPU s | Unsolved service s | Total ms/case | Service p50 / p95 / p99 / max ms | Overruns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference (1) | 107.50 | 109.01 | 108.56 | 105.30 | 17.877 | 0.133 / 0.667 / 6.530 / 30,088.360 | 0 |
| Reference (2) | 107.81 | 109.38 | 108.92 | 105.55 | 17.937 | 0.127 / 1.158 / 6.828 / 30,032.003 | 0 |
| cvc5 100 → Z3 (1) | 46.35 | 47.61 | 47.40 | 44.75 | 7.807 | 0.145 / 0.716 / 7.086 / 30,033.343 | 17 |
| cvc5 100 → Z3 (2) | 46.69 | 47.93 | 47.69 | 44.91 | 7.860 | 0.142 / 0.758 / 7.053 / 30,029.679 | 17 |
| cvc5 250 → Z3 (1) | 50.62 | 51.93 | 51.71 | 48.58 | 8.516 | 0.144 / 0.952 / 7.392 / 30,032.654 | 15 |
| cvc5 250 → Z3 (2) | 50.60 | 51.89 | 51.59 | 48.54 | 8.509 | 0.144 / 1.119 / 7.606 / 30,034.123 | 15 |
| Z3 → cvc5 100 (1) | 108.19 | 109.99 | 109.53 | 105.69 | 18.038 | 0.139 / 0.814 / 6.646 / 30,032.060 | 2 |
| Z3 → cvc5 100 (2) | 109.25 | 110.93 | 110.48 | 106.55 | 18.191 | 0.151 / 1.015 / 7.781 / 30,031.189 | 2 |
| cvc5 alone (1) | 8.28 | 9.35 | 9.30 | 7.43 | 1.533 | 0.136 / 0.863 / 6.921 / 885.833 | 16 |
| cvc5 alone (2) | 8.48 | 9.69 | 9.40 | 7.74 | 1.588 | 0.144 / 1.659 / 7.590 / 888.442 | 17 |
| Structural (1) | 109.67 | 111.33 | 111.00 | 107.44 | 18.256 | 0.144 / 0.811 / 6.339 / 30,031.558 | 0 |
| Structural (2) | 109.22 | 111.11 | 110.58 | 106.66 | 18.221 | 0.162 / 1.108 / 7.688 / 30,032.968 | 0 |

## Family and recovery checks

A control-flow program uses a local, conditional or loop. Remaining
programs split into single and multiple parameter slots. In count columns
an arrow marks a change from pass 1 to pass 2. Parentheses show paired
wins and losses. Time includes all cases in the family.

### Families in the archive

| Policy | Family | n | Verified (gain, loss) | Other binding | Timeouts | Total s, 1 / 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | control | 139 | 138 (+0 −0) | 0 | 0 | 7.74 / 7.53 |
| Reference | multiple | 433 | 432 (+0 −0) | 0 | 0 | 16.34 / 18.26 |
| Reference | single | 34 | 34 (+0 −0) | 0 | 0 | 0.10 / 0.10 |
| cvc5 100 → Z3 | control | 139 | 139 (+1 −0) | 8 | 0 | 8.11 / 8.04 |
| cvc5 100 → Z3 | multiple | 433 | 433 (+1 −0) | 40 → 41 | 0 | 10.74 / 11.61 |
| cvc5 100 → Z3 | single | 34 | 34 (+0 −0) | 0 | 0 | 0.09 / 0.09 |
| cvc5 250 → Z3 | control | 139 | 139 (+1 −0) | 8 | 0 | 5.46 / 5.62 |
| cvc5 250 → Z3 | multiple | 433 | 433 (+1 −0) | 39 | 0 | 10.01 / 9.88 |
| cvc5 250 → Z3 | single | 34 | 34 (+0 −0) | 0 | 0 | 0.09 / 0.10 |
| Z3 → cvc5 100 | control | 139 | 139 (+1 −0) | 0 | 0 | 7.52 / 7.47 |
| Z3 → cvc5 100 | multiple | 433 | 433 (+1 −0) | 0 | 0 | 17.24 / 16.85 |
| Z3 → cvc5 100 | single | 34 | 34 (+0 −0) | 0 | 0 | 0.10 / 0.10 |
| cvc5 alone | control | 139 | 135 (+1 −4) | 7 | 4 | 2.71 / 2.71 |
| cvc5 alone | multiple | 433 | 414 (+1 −19) | 35 | 18 | 8.78 / 8.87 |
| cvc5 alone | single | 34 | 34 (+0 −0) | 0 | 0 | 0.18 / 0.09 |
| Structural | control | 139 | 138 (+0 −0) | 9 | 0 | 7.65 / 7.70 |
| Structural | multiple | 433 | 431 (+0 −1) | 18 | 0 | 16.72 / 16.92 |
| Structural | single | 34 | 34 (+0 −0) | 0 | 0 | 0.09 / 0.09 |

### Families in the assignment cohort

| Policy | Family | n | Verified (gain, loss) | Other binding | Timeouts | Total s, 1 / 2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | control | 3181 | 134 (+0 −0) | 0 | 3 | 103.11 / 103.33 |
| Reference | multiple | 639 | 112 (+0 −0) | 0 | 0 | 4.98 / 5.14 |
| Reference | single | 256 | 15 (+0 −0) | 0 | 0 | 0.07 / 0.08 |
| cvc5 100 → Z3 | control | 3181 | 134 (+0 −0) | 21 | 2 | 44.25 / 44.35 |
| cvc5 100 → Z3 | multiple | 639 | 113 (+1 −0) | 62 | 0 | 2.31 / 2.56 |
| cvc5 100 → Z3 | single | 256 | 15 (+0 −0) | 0 | 0 | 0.08 / 0.08 |
| cvc5 250 → Z3 | control | 3181 | 134 (+0 −0) | 21 | 1 | 47.69 / 47.65 |
| cvc5 250 → Z3 | multiple | 639 | 113 (+1 −0) | 62 | 0 | 2.99 / 2.99 |
| cvc5 250 → Z3 | single | 256 | 15 (+0 −0) | 0 | 0 | 0.08 / 0.08 |
| Z3 → cvc5 100 | control | 3181 | 134 (+0 −0) | 0 | 4 | 103.38 / 104.03 |
| Z3 → cvc5 100 | multiple | 639 | 113 (+1 −0) | 0 | 1 | 5.51 / 5.86 |
| Z3 → cvc5 100 | single | 256 | 15 (+0 −0) | 0 | 0 | 0.09 / 0.08 |
| cvc5 alone | control | 3181 | 134 (+0 −0) → 133 (+0 −1) | 21 → 20 | 12 → 13 | 6.62 / 6.63 |
| cvc5 alone | multiple | 639 | 112 (+1 −1) | 62 | 3 | 1.73 / 1.83 |
| cvc5 alone | single | 256 | 15 (+0 −0) | 0 | 0 | 0.07 / 0.08 |
| Structural | control | 3181 | 134 (+0 −0) | 10 | 3 | 104.95 / 104.28 |
| Structural | multiple | 639 | 112 (+0 −0) | 5 | 0 | 5.41 / 5.59 |
| Structural | single | 256 | 15 (+0 −0) | 0 | 0 | 0.08 / 0.09 |

### Incoming retries and process costs

The first three columns after policy describe the 1,575 assigned
subset retries. Inconsistency counts span all 4,076 assignments. Worker
starts, setup and retirement cover the full 6,098-case stream, including
the initial process launch and final close. A subsequent launch is
charged on the next row, which can be outside the assigned subset.

| Policy | Retry verified | Retry alternate | Retry timeouts | Inconsistent | Starts | Setup ms | Retire ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 145 | 0 | 1 | 3178 | 4 | 534.103 / 596.992 | 39.497 / 22.097 |
| cvc5 100 → Z3 | 146 | 27 | 0 | 3179 | 2 | 305.638 / 294.844 | 14.411 / 11.935 |
| cvc5 250 → Z3 | 146 | 27 | 0 | 3180 | 2 | 311.135 / 295.987 | 14.703 / 15.485 |
| Z3 → cvc5 100 | 146 | 0 | 2 | 3178 | 4 | 657.532 / 649.185 | 83.420 / 32.874 |
| cvc5 alone | 146 → 145 | 27 → 26 | 8 → 9 | 3169 | 1 | 134.337 / 152.502 | 2.873 / 4.164 |
| Structural | 145 | 7 | 1 | 3178 | 4 | 686.343 / 778.559 | 28.191 / 41.362 |
