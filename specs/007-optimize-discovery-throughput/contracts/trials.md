# Replay, timing and adoption contract

The following contract describes evidence from the study revisions.
[Phase 23](../quickstart.md#historical-studies) retires the one-off runners
and readers. Their acceptance rules still apply to the results they produced.

[Plan](../plan.md) · [Data model](../data-model.md) · [Solver trials](solver.md) · [Workstation rounds](workstation.md)

## Choose the smallest sufficient test

| Question | Evidence that can settle it | Escalate when |
| --- | --- | --- |
| Does an isolated operation improve? | Identical outputs and repeated net cost on representative inputs including setup, conversion, maintenance and release | It affects scheduling, another stage's cache, bandwidth, durable state or device work |
| Does the queue or pipeline improve? | Equal input and service schedules, real process replay, comparable completions and route tails through the owner, then natural completion runs | CPU demand can affect concurrent GPU work or a production rate is claimed |
| Is a state change safe and valuable? | Full save stall, repeat cycles, interruption matrix and compatible restart, including old-reader rollback | Device timing, production-size state or combined throughput remains material |
| Does more early fitting help? | [Same requests before routing](solver.md#two-stage-fitting), fixed general solver, both placements and all fallback costs | Changed admission, worker load, retries, bindings or history require pipeline replay and review |
| Can a solver replace the incumbent? | [Separate paired assessment](solver.md), verified outputs and explicit approval | Changed outcomes affect downstream work or a system claim is sought |
| Did the learner improve? | [Matched full windows](workstation.md#qualification) with all useful-work, recovery and approval gates | Inconclusive or failed evidence keeps the reference |

Small CPU tests can reject an idea immediately. Record a component-only gain
when all affected work fits the test. A microbenchmark alone cannot explain
the 006 baseline. Use no live trainer, user catalog or HIP device in routine CI.

## Reference and inputs

Use the pre-optimization revision `f44cd6b86818a9b5d16122113c5531be424a2a7a`
(the runtime matches `a7d03d9f`) or a new **explicitly frozen** equivalent
control if unrelated code has changed. Verify differences outside the named
factors. Use the same toolchain, wheel, configuration and hardware for each
pair except the code or dependency under study. A disabled variant in a
modified build must first match the untouched build in output and timing.
Use the untouched build as the final control.

Start with seeded small catalogs, existing language and failure fixtures,
ordered pages and known solutions. Include ordinary shapes and boundary
cases separately. Derive representative load from [the refresh](../../006-profile-whole-system/refresh-measurements.md).
If real jobs are required, freeze a bounded slice of **attempts** from a
private reference replay. Preserve source mix, queue order, cache history,
duplicates, misses, failures and limits. Include predeclared ordinary regions
and repeated congested regions. Keep stress results separate. An archive of
winners or a ZIP of aggregates cannot reconstruct this stream.

## Differential checks

Run controlled schedules twice through the baseline to establish determinism.
Feed the same inputs, recorded completion order and logical times into
reference and candidate. On any difference retain the first mismatching
case, inputs, state and event locally and report an opaque ID. Inject a
known wrong result to verify the comparator. Live throughput runs allow
natural order variation under identical scheduling rules.

| Boundary | Required agreement on fixed replay |
| --- | --- |
| Pages and fitting | Page grouping and cursor including empty pages, source errors, prompts, order, budgets, origin, edits, exact subset, capacities, bindings, RNG streams and next draws. Perturb held-out values and require identical search inputs. |
| Admission | Same executable, bindings, rewrite traces and limits. Compare ordered published and permitted supplemental positions, first differences, invalid operations, dual exhaustion, value recovery followed by later loss and interrupted checks. Verify 100% of changed pairs with fresh or exactly reusable evidence. Keep the original on rejection or uncertainty. |
| Qualification | Execute frozen WASM independently on ordered published indices. Match counts, stop reason, bands, source support, full-window and held-out eligibility, donor and training weight, visible-only parent scoring, prior provenance and once-only discovery credit. Exercise missing/truncated data and the 10,001 boundary. |
| Writer | Same device and scores, every legal mask and sampling probability, RNG consumption, ordered programs, model versions and next draw. Cover partial batches, last survivor, full batch, resumed buffered pages and the next fresh batch. |
| Training and packing | Compare typed features, masks, targets, sample order and weights, valid logits, loss, gradients, parameters, optimizer moments, updates and RNG across multiple steps. Exercise non-contiguous shapes, immediate first update and partially filled pending draws. Preserve exact continuation. |
| Save and recovery | Recover semantic state in the [data model](../data-model.md#persistence-boundaries) after old→new and new→old restart on copies. Check historical audits independently. Ignore clocks, PIDs and storage layout only. Distinguish cache hits from results. |

Performance-only changes have zero tolerance for semantic differences. For
reuse experiments the declared reuse mode or hit count may change, with the
same valid underlying evidence. In an isolated [fitting trial](solver.md)
report changed routing, wins, bindings and consequential differences
separately. Verify each candidate's own answers, downstream work and
continuation. A difference cannot be waived as timing noise or silently
carried into a performance-only comparison. FR-012 governs adoption.

## Python compatibility

Use the unmodified Python build as the oracle. Replay the same startup,
dispatch, progress, save and shutdown events with timing off, summary,
full detail and the supported handoff and trace combinations. Include
automatic sizing before and after settlement. Verify the same operations
through the installed command, the launcher and existing Python callers.

Compare field sets, types, units, optional omissions, cadence, resets,
counter deltas, callbacks, failures and saved versus live reports. Run
the existing monitor, benchmark, capture, recovery, regroup and review
readers on historical fixtures and new output. Test markers and hooks
without a device first. For native work, reconcile actual frames, thread
roles and times against an independent event record. Never synthesize
Python stack samples or report unavailable measurements as zero. Check
that disabling diagnostics leaves ordinary monitoring intact and starts
no trial collection. Repeat these checks on the retained implementation.

## Isolation and deadlines

Use both a deterministic byte and event schedule and the real spawned workers.
Run sparse singletons, bursts, deep queues around the 96-job release gate,
mixed job sizes, direct surges with eight pending cross jobs and simultaneous
ready slots. Replay solver and stateful work separately from the check pool.

- Keep per-slot FIFO, visit order, fast-only refill point, initial dispatch,
  direct precedence, existing optional fairness and reservations. Preserve
  start, audit selection and partial progress receipts. Exercise wake during
  clear/drain, idle death, an error after a completed sibling, stale
  incarnation, partial dispatch, dropped wake, shutdown and replacement.
- Use controlled complete frames just before, at and after the nominal cutoff,
  a partial length header, stalled payload, owner pause, relay pause and
  both pauses together. Drive an explicit GC overlap. Freeze the reference's
  observation schedule. [Read semantics](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/workers.py#L84-L107)
  allow bytes already buffered when the relay next runs. Preserve the
  [started-fit deadline](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/workers.py#L330-L375)
  separately from transport. Record availability only if known. Test late
  delivery after retirement. No resurrected outcome or double credit.
- Kill a worker during comparison and while saving. Preserve completed
  siblings, record one typed failure for the affected job, requeue untouched
  members once in order, and verify the pending state on restart. Exercise
  quiescence requiring a second exit publication. A stricter timeout counts
  as a behavior proposal even if it reduces wasted work.
- Test the child codec against the parent with split and coalesced frames,
  malformed or oversized lengths, a version mismatch and abrupt closure.
  Match the reference for failures before a start stamp, during service
  and during shutdown. Include a transport timeout before the first
  started event, stateful timeouts and the isolated recovery worker's own
  stop and wall checks. A partial delivery cannot settle the next member.
- Compare the Python reference and Rust scheduler after every submit, poll,
  refill, collect, growth, replacement and snapshot on a frozen event stream.
  Check active and queued order, fairness counter, depth, reservations,
  pending probes and actual callback order. Pause the caller, saturate one
  socket, deliver a large progress reply and expire a different slot. Check
  bounded memory, watchdog progress and no leaked descriptors or children.
  Include shutdown during startup and interruption of isolated recovery.

### Automatic sizing

Replay [startup sizing](../../../tests/test_autoscale.py) with identical
resource readings and complete windows. Compare every requested addition,
actual split, settlement reason, settings history and monitor output.
Include small CPU quotas, memory pressure, missing windows, simultaneous
pressure, failed additions, in-flight replies at settlement and explicit
worker counts. Check native window values independently against the
reference event trace, including long services crossing boundaries.

Run real processes through growth, ordinary worker loss, save and reopen.
Only successful growth changes capacity. Keep the startup diagnostics off
after settlement unless explicitly requested. Live runs may settle at
different sizes under different loads. Record those outcomes separately.
Time scheduler alternatives with the same fixed split to isolate their cost.

## Timing and claims

Declare the scope, single primary metric, workloads, weighting, tolerances,
number and order of pairs, allowed external disruptions and stopping rule
before starting. Defaults below implement the [004 contract](../../004-harden-discovery/contracts/measurements.md#timing-and-acceptance)
with Spec 007's scope, memory and solver rules.

1. Use release builds, comparable fresh copies, explicit thread and worker
   counts, fixed work and matched cold or prewarmed state. Start with three
   pairs in reference-first, candidate-first, reference-first order. Keep
   diagnostic timers outside the timed repetitions. Report all attempts.
   An external disruption invalidates both arms. Repeat the full pair in
   its assigned order on manual resume. Never replace a slow
   result because it is slow.
2. Use monotonic wall time. Synchronize at the boundaries of device blocks.
   Report host issue separately. Charge copying, setup, traffic, eviction,
   conversion, compilation, cleanup and resets attributable to an alternative.
   State one-time and amortized costs and the measured lifetime used.
3. For pair i, gain = (candidate − reference) / reference for rates,
   (reference − candidate) / reference for costs. Require median paired
   gain **strictly above both 3% and the reference range divided by its
   median**. Display raw values, order and paired gains. Withhold a claim
   on a zero denominator, missing control or incomplete required pair.
   Lower-is-better reductions are distinct from reciprocal speedups.
4. Compare the median of per-arm p95 direct waits (arrival to service
   start, as in [handoffs](../../../src/oeis_learn/handoffs.py)) and the
   median of per-arm routine save stalls separately. If an arm can
   contain multiple routine saves, freeze the common aggregation rule
   before timing and show each individual stall. The default maximum
   increase is 5% for each applicable guard. For performance-only changes
   on fixed work require no new failure, timeout, lost job, duplicate,
   starvation or weakened coverage.
   In an engine comparison account for changed solve and timeout outcomes
   under the [solver rule](solver.md#proposed-decision-rule). Never relax
   isolation, verification, coverage or recovery.
   Report p50/p95/p99 and maximum by stage and route. Use exact samples
   for close decisions or withhold when bin bounds overlap the threshold.
   Report footprint, peak and growth over cycles, faults, bytes moved or
   modeled, pressure and maintenance cost. Allow bounded memory growth with
   a measured net benefit. Require safe per-job and machine bounds.
5. If work moves to another phase, expand the measurement to include it.
   For interacting changes compare the reference, each viable change alone
   and the combination on identical work. Where all can run, compare the
   effect of adding one change with and without the other. If a change
   cannot run alone, explain why and test the best feasible simpler path.
   An unmeasured subset earns no combined result.
6. A change that misses its speed target or runs slower alone can still
   advance to a combined trial. Before timing, name the improvement it
   enables and explain the dependency. Report the local cost. Retain
   both only if the combination clears the applicable gain threshold against
   the reference and improves on the best simpler path beyond variation.
   Prefer the simpler path on a tie. Keep all regression limits, correctness,
   recovery, portability and approval requirements in force.

For the grouped screen, R is untouched. Label every treatment that
includes the visible-prompt correction and worker recovery. Attribute
only the whole bundle against R. Require common results, exact training
and ordered sampling evidence across repetitions and every use of a
build. Bind each admission to its captured position, route and opaque
job identity. Keep only the first discrepancy ID in the export.

Compare KB with its measured K and B alternatives. For inputs and
allocationKB the direct comparison uses KB. Derive the corresponding
R-relative cost by multiplying the two measured cost ratios at equal
work and pair order. Use at least the larger control spread and the
range over median across all common KB observations. Report the estimate
separately from a direct comparison. Require advantage over each measured
simpler path in both timing modes, including allocation on R when
assessing allocationKB. A failed correctness or load guard, a missing
control or a tie with a simpler path withholds the combined claim.
A standalone speed loss alone permits the combined test. Qualification
still requires a direct comparison to the untouched reference.

### Screens specific to the opportunities

Use the [006 priorities](../../006-profile-whole-system/refresh.md#revised-action-register)
to choose experiments. “Confirm” sets a condition for starting that
experiment. “Seek” gives a screening target. Missing a target is a reason
to review the evidence, including dependent changes under rule 6.
The timing, correctness and regression requirements still govern adoption.
The 25% whole-system goal is separate.

For each required route and load, compute the p99 in each arm from the
same event definition. Compare the medians across arms of each build.
A no-regression limit permits equality. Predeclare minimum sample counts,
completion tolerances for live work and the rule for noisy estimates.
Require equal completed work on fixed streams. Missing observations,
insufficient counts or uncertainty spanning a limit cannot establish a
pass. Never pool a sparse or slower route into a better performing one.

| Group | What moves forward |
| --- | --- |
| K | Confirm comparison ≥25% of admission service under repeated pressure before investing in execution. Require cheaper whole-route service, no increase in p99 arrival-to-owner completion time, no starvation on either route and comparable completions. |
| B | Seek ≥10% lower coordinator CPU per logical completion, charge all helper CPU and report throughput. No p99 refill regression in any required load, measured from continuous eligibility to assignment. |
| L | Require a net gain over all requests for an early fitting speed claim. Keep general solver selection subject to the [paired decision rule](solver.md#proposed-decision-rule). Review changed behavior independently. |
| D | Confirm novelty exceeds a quarter of release on relevant pages before optimizing it. Require a whole-page gain including ordered history maintenance. |
| I | Require net benefit per cache workload including validation, insertion, contention, repeated expensive misses and eviction. |
| C, H | Seek half the full-collection pause time per fixed work over successive natural cycles or ≥20 s less per representative publication, respectively. Measure both stalls and recovery, including dirty blocks. Never credit one pause twice. |
| F, G | Seek ≥10% reduction in synchronized full-step or pack-through-consumption time respectively with identical updates and ordinary copy fallback. |
| E | Only with specific residual writer evidence. Apply [all 005 checks](../../005-device-resident-grammar/spec.md#measurable-outcomes), including ≥2 successive choices without round trips, fewer waits, five warmed pairs, both restart directions, no unexpected fallback and every full discovery pair positive. Isolate the writer effect and apply the stronger 3% plus spread margin. |
| A, M, J | Use bracketed drift and matched allocation tests in [round two](workstation.md#screen). Only pursue another trace or counter when the result could change a named decision. |

## Durability and cleanup

Interrupt before and after lineage flush, bundle write, archive commit,
training seal and publication. Test corrupt or stale receipts, full storage,
history mismatch and a late worker timeout. Exercise a replacement winner,
unchanged and changed parent blocks, tied references, consumed loop probes
and interrupted visible-index reuse. Ensure the prior complete save remains
usable until the replacement is durable. Confirm continued training and
historical replay on an independent clone.

Keep the accepted code, necessary fallback, shared validation and regression
fixtures. Remove prototype paths, trial dependencies, one-off scripts and
toggles. Recheck the cleaned build against the measured code. If cleanup
touches a measured hot path, qualify the actual retained path at the scope
of the claim. A changed build cannot inherit an unverified timing result.
