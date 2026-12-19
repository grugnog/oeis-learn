# Research decisions for improving discovery yield

The design uses the published G58 evidence and the code on the feature branch. Each decision below resolves an implementation choice for the continuing run. [Workstation assessment](../001-discover-oeis-programs/strategic-assessment.md) · [Original improvement plan](../001-discover-oeis-programs/improvement-plan.md)

### 1. Put elapsed-time enforcement around the whole solver fit

**Decision.** Keep the affine fitter, the 16,384-unit residue budget and the 1,000,000-unit Z3 check limit. Start a separate wall-clock deadline at the worker’s per-cursor start acknowledgement. Let the existing solver relay monitor it while the coordinator is decoding, training or saving. Send one member of its assigned solver batch across the pipe at a time. Keep later members in their assigned order until the current member has a terminal result.

**Rationale.** A254294 occupied a solver for at least 11½ hours. Symbolic construction and extraction happen on opposite sides of the Z3 check. The relay already blocks on that worker’s pipe and the pool already replaces failed workers. At expiry it can check for a ready completion, stop dispatching successors, interrupt that worker and wake the owner. The owner drains complete replies, reconciles the specific attempt, then requeues only unstarted peers. Check healthy solver durations on a representative sample and choose a finite default with headroom before deployment.

**Alternatives considered.** A Z3-only timeout leaves native work outside the bound. Timing a whole dispatched batch charges queue or sibling time to healthy jobs. A second solver and additional residue rules would add maintenance without locating this stall. [Worker transport](../../src/oeis_learn/workers.py) · [Native fit](../../crates/oeis-core/src/fit/mod.rs) · [Z3 boundary](../../crates/oeis-core/src/fit/smt.rs)

### 2. Capture a replayable request and the query actually submitted

**Decision.** During a bounded capture, save the canonical request before dispatch. For a selected fit reaching Z3 inside the capture limits, atomically save its complete SMT-LIB, variable mapping and effective settings before the check. Record a missed capture when the shared time or byte budget runs out. Label any offline reconstruction separately. Keep the request through pre-query failures. Use one external replay script with a fresh process for each case, an elapsed-time deadline and a finite Linux address-space limit. Validate any returned integers by exact execution on the recorded pairs.

**Rationale.** The A254294 modulo-4 oracle and its satisfiable neighbor distinguish a sound rejection from a broken filter. A010034 exercises a 173-bit slope. A small work limit and a forced wall timeout exercise different inconclusive outcomes. The production request can also finish in the affine or residue path before it constructs a query.

**Alternatives considered.** Reconstructing assertions only after a worker dies loses what the worker actually submitted. Historical WASM replay verifies archived discoveries and has a different input contract. Direct Z3 replay is an additional mode of the same external script. [Replay fixtures](../001-discover-oeis-programs/improvement-plan.md#z3-operational-limits-and-external-replay) · [Linux replay limit in Python](https://docs.python.org/3.12/library/resource.html#resource.RLIMIT_AS)

### 3. Join timestamps on one workstation to choose a throughput change

**Decision.** Sample whole fast batches and whole recipient probes during one short opt-in capture. Retain bounded enqueue times before whole-batch selection. Follow the last sibling through the next dispatch while that worker is free with eligible work. Use worker receipt and the existing native per-cursor callbacks, join to coordinator events on the same monotonic clock, and record short decode, training and polling intervals. Aggregate distinct skipped IDs off the training process. Only consider a speedup once the joined sample identifies where elapsed time goes.

**Rationale.** The two fast fitters were assigned in 96.7% of reports while each used about 3.4% of one CPU core. A native callback starts after its batch arrives. A cursor can also wait for its siblings or for the coordinator to collect its result. Existing thread-CPU totals cannot distinguish those waits.

**Alternatives considered.** Continuous tracing would tax the high-rate path. A utilization graph or independent stack sample lacks the cursor and batch join. Use a short external profiler for deeper attribution only when the resulting distinction would change the next benchmark. [Fast-fit callbacks](../../crates/oeis-core/src/binding.rs) · [Coordinator](../../src/oeis_learn/run.py) · [Monotonic clock](https://docs.python.org/3.12/library/time.html#time.monotonic_ns)

### 4. Export the joint model at the existing publication boundary

**Decision.** Reuse the captured encoder and writer plus the computed checkpoint digest. Write a compact model atomically once the generation summary has committed. Load one snapshot at a time in the external probe. For a legacy generation use an existing verified extraction or read one digest-checked copy of the full bundle offline.

**Rationale.** G58 held about 1.13 MB of model tensors in a 2.344 GB recovery file. The owner already captures both modules at one model version. A publication failure or fallback can reuse a generation number, so consumers also match the run and source digest. Verify that specific publication in the source state. The validated compact model and fixed prompts suffice for scoring on the same CPU implementation and precision as the reference.

**Alternatives considered.** Loading two whole recovery files into the workstation probe repeats the costly failure mode. Changing the recovery format would add upgrade risk. Preserve completed output rows if a probe stops, and use available memory-event evidence to interpret exit 137. [Learner capture](../../src/oeis_learn/learning.py) · [Generation publication](../../src/oeis_learn/state.py)

### 5. Make the stateful edit productive and teach from verified alternatives

**Decision.** Extend the typed native editor. Assemble an initializer, a bounded loop with typed updates, and a return that reads the updated state. Reuse this operation on a parent with locals to express coupled updates. Use a seeded production edit in the A003462 fixture. For example, summing three reads of the accumulator and fitting an additive slot expresses the witness with the writer’s existing vocabulary. The fixture chooses its structure and binding using visible terms.

**Rationale.** The current editor can replace an expression but cannot insert a statement into a return-only parent. All 212 recent first full programs had empty bodies. The solver lane can handle parameterized loops with parameter-independent control. On a signed index, generate a valid guard or offset before conversion to control. Ground the original binding before cloning and neutralizing an update. Require different successful integer results at the same visible index and limits. A loop token alone gives no such evidence.

**Alternatives considered.** Shipping a recurrence catalogue would make the 11 diagnostic examples training priors. Giving more weight to IDs with many structures would change the learning population. Keep the uniform ID draw and bias only the selection of a verified alternative within that ID. [Typed editor](../../crates/oeis-core/src/grammar.rs) · [Parameterized loop fitting](../../crates/oeis-core/src/fit/symbolic.rs) · [Archive sampling](../../src/oeis_learn/state.py)

### 6. Reserve optional checks inside the current capacity and try one bundle

**Decision.** Start the trial with one eighth of eligible local mutation slots for structural edits, one quarter of within-ID choices for verified stateful alternatives when available, and two of eight outstanding optional audit slots reserved for distinct unarchived recipients with a 20/20 visible match. These are initial allocations behind one switch. Apply the six-general/two-reserved split to new admissions while inherited jobs drain under the total cap of eight. Keep the four-per-producer fanout cap and existing ordinary checker scheduling. Measure distinct capacity-skipped recipients once before the switch.

**Rationale.** Cross-target checks found 92 of 212 new full IDs. Repeated hits inflate the estimated opportunity. Each allocation could displace a productive expression, training example or audit. The joint effect is the first decision the operator needs. Reconcile route counts and measure both throughput and yield from published status deltas.

**Alternatives considered.** More workers or a higher audit cap would change total work and confound selection. Independent A/Bs for all three settings would consume several main-run windows. Use one matched comparison only when it could change the combined decision. Leave the other opportunities on their existing evidence-based triggers. [Recipient admission](../../src/oeis_learn/run.py) · [Status comparison](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/compare-status.jq) · [Follow-up triggers](spec.md#when-to-take-the-remaining-improvements)
