# Validating Spec 007

[Plan](plan.md) · [Replay and timing](contracts/trials.md) · [Solver agreement](contracts/solver.md) · [Round contract](contracts/workstation.md)

Run from the checkout root on Linux. [Local evidence and build
revisions](results.md) cover the CPU stage. The [Spec 006 refresh](../006-profile-whole-system/refresh.md)
was round one. The next workstation action is the [grouped screen](#screen-finalists-together).
Ordinary training still uses the existing Python worker manager, automatic
startup sizing, writer, Z3 and format-6 saves. No screen result changes
those defaults.

## Existing CPU controls

Follow [Install on CPU](../004-harden-discovery/quickstart.md#install-on-cpu)
for Python 3.12+, CPU PyTorch, Rust and the WASM target, pinned Z3, the
editable native extension and pytest. Activate that environment and use
one thread per numerical library for repeatable local controls.

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
cargo test --locked -p oeis-core --test runtime_contract --test comparison \
  --test qualification --test fitting
python -m pytest -q -m 'not hip' \
  tests/test_autoscale.py tests/test_dispatch_counts.py tests/test_search.py \
  tests/test_cross_target.py \
  tests/test_comparison_rates.py tests/test_worker_signature_reuse.py \
  tests/test_rewrite_failures.py tests/test_random_proposals.py \
  tests/test_tested_cache.py tests/test_learning.py tests/test_training_snapshot.py \
  tests/test_recovery.py tests/test_writer_replay.py
```

These controls check the reference, including failure paths. They cannot
establish the performance of a new implementation. Run timing in release
builds on an idle host outside parallel test execution. Exercise all
relevant regression suites before selecting the workstation shortlist.

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
```

To verify either retained profile offline, use its original archive and a
new output path. This does not start a learner or access a GPU.

```bash
report_root="$(mktemp -d)"
python3 scripts/profile-hip.py --review review.zip --output "$report_root/report"
```

Expect the [documented identities](../006-profile-whole-system/refresh.md#evidence-quality).
The refresh reports 924.04 submissions/s, 967.33 between pauses and
2/12/12 workers. Native decoding and measured traffic remain limited.
Withhold these sources and verify the queue and exact-comparison priorities
still follow from the stage, handoff and diagnostic evidence.

## CPU rehearsal after implementation

Use a fresh directory outside all input trees. Run the CPU command once
and repeat it unchanged to verify reuse. The schedule includes competing
alternatives, a compatible change and a measured rejection. In pytest
also inject an interruption and exercise two consecutive resumes.

```bash
trial="$(mktemp -d)"
python scripts/validate-007.py cpu --output "$trial/cpu"
python scripts/validate-007.py cpu --output "$trial/cpu"
python scripts/validate-007.py review "$trial/cpu/review.zip" --output "$trial/report"
```

| Exercise | Expected result |
| --- | --- |
| Replay a fixed schedule twice, then alter one legal choice or evidence record | Reference repeats agree. Locate the first difference and block the altered candidate. |
| Drive direct bursts over background verification and sparse workers | Both routes complete under normal conditions. Detect an injected p99 refill regression even if CPU/job improves. |
| Replay startup windows, add a worker, lose it and reopen the save | Match the [sizing policy](contracts/trials.md#automatic-sizing), preserve pending work and verify fixed overrides bypass scaling. |
| Process old and current reports through the monitor, benchmark and profile readers | Match [Python behavior](contracts/trials.md#python-compatibility) in each mode. Fail on a lost metric, changed unit or wrong reset. |
| Deliver complete and partial replies around the deadline with a suspended relay | Match existing cutoff behavior, account for every sibling and reject retired-incarnation replies. |
| Change source revision, weight version, assignment, index order or execution limits | Reject stale reuse. Demonstrate fresh evidence and unchanged valid hits. |
| Test mixed-length updates and inputs without optional hardware | Identical features, masks, RNG, gradients, model and optimizer. Reuse no in-flight buffer. |
| Interrupt save, kill a worker, recover an earlier format-6 checkpoint and resume buffered pages | Preserve the durable head, previous evidence, next fresh batch and once-only credit. |
| Reopen the right generation but stall before the first completion | Reject the arm despite a valid opening identity. |
| Replay identical [first-pass](contracts/solver.md#two-stage-fitting) requests on each side of dispatch with spare and full solver queues | Count each request once, including skips. A miss defers without an extra retry or deadline. Detect any change in bindings, novelty history or subsequent draws. |
| Remove the easy cases from a candidate's general solver input | Reject the comparison against the original assignment set. Keep first-pass and solver evidence separate. |
| Change which proposals reach fitting without matching discovery time and fitting work | Withhold adoption pending the [selection comparison](contracts/solver.md#downstream-decisions). |
| Use two solver fixtures with different winners and one invalid binding | Account for all results. Reject invalid answers. Equal point estimates alone remain inconclusive. |
| Reverse pair order, inject drift, reset a counter or leave a growing queue | Withhold gains on insufficient or confounded evidence. |
| Replay stable full updates at 100 ms for the reference, 104 ms with extra preparation and 85 ms when it also saves copies. Then supply a simpler 84 ms alternative. | With all guards passing, credit the 15% time reduction only to the combination. Once the 84 ms path is available, choose it and drop the extra preparation. |
| Interrupt, resume twice, corrupt a dependency, crash a candidate and change the source | Reuse independent work. Repeat externally disrupted pairs in full. Retain the candidate failure. Refuse incompatible resume. |
| Rebuild with no private files, then corrupt the ZIP or rehash it with an omitted arm | Reproduce the original totals using the reviewed checkout. Reject malformed evidence and withhold eligibility for a changed schedule. |

Check that successful negative outcomes are reported as completed and
keep the reference. Make no solver eligibility claim before the agreement
in [the solver contract](contracts/solver.md#proposed-decision-rule).

## Workstation rounds after CPU review

Use a clean checkout with the round's frozen builds and manifest settings,
a stopped format-6 installation and an idle Strix Halo device. Follow the
[existing workstation prerequisites](../006-profile-whole-system/quickstart.md#single-hip-profile)
for Podman/crun, the catalog, state and render node. No profiler stack is
required for ordinary timings. Use one fresh, disjoint output directory per
round. The examples use the managed source and the default catalog selection.

### Screen finalists together

Use a full Git checkout of `007-optimize-discovery-throughput` including
its ancestors. Keep the source stopped until the command exits. The
controller checks the selected state, catalog, history and caches
before and after the run. Keep space for two copies of the state plus
4 GiB reserve and room in Podman storage for five pinned images. The
controller builds missing images. The host needs Python 3.12+, Git,
tar, cp and the usual HIP launcher prerequisites. PyTorch runs in the
images. Leave the output path absent for a new round.

```bash
python3 scripts/validate-007.py screen --output "$HOME/oeis-007-screen"
```

The command prints the plan, the estimate and a 12-hour hard limit.
The 43,020-second estimate budgets all conditional work and replacement
pairs. Actual time depends on image reuse, copying and captured job costs.
Expect a private reference capture, a pressure panel and 24
paired arms, rising to 36 only if the allocation trigger fires. Every
arm starts a fresh process on a verified private copy. Summary timing,
timing off and detailed diagnostics use independent copies of the opening
tested cache. The mixed replay and the separate admission tests are
component evidence. They cannot establish sustained discovery throughput.

Repeat the identical invocation in the same clean checkout to resume
after an interruption. Unchanged pairs are reused. A measured crash or
rejection cannot be rerun to select a better result. Inspect `failure.log`
in the round or attempt directory and `guest.log` in a guest attempt
when present. Keep the directory for investigation. **Share only**
`$HOME/oeis-007-screen/review.zip`, including on a blocked run when
available. The private cases, programs, state and logs stay local.

To review, use the same controller revision with just the archive and
a fresh output path. This requires only the standard library.

```bash
python3 scripts/validate-007.py review review.zip --output review-007-screen
```

Check the control spread, contribution of each candidate and interaction,
actual worker counts, matched regions and both routes. A faster fixed kernel
or changed worker mix cannot establish a discovery speedup. Review trade-offs,
remove rejected paths and select the combination before scheduling qualification.

### Qualify the selected combination only when warranted

This future command currently exits with a usage error. A reviewed
screen, selected and cleaned implementation and explicit frozen schedule
are required before full discovery runs. The numerical window and
shadow restart checks can already be exercised on CPU fixtures.

```bash
python3 scripts/validate-007.py qualify --output "$HOME/oeis-007-qualify"
```

Review this round's archive separately using its own pinned controller.

```bash
python3 scripts/validate-007.py review review.zip --output review-007-qualify
```

Require the [full-window evidence](contracts/workstation.md#qualification)
for each arm. Check the raw paired calculations, useful-work guards, routine
save, post-save update, verified exit and new work on the shadow restart.
Report the median gain versus the 25% goal. On rejection or uncertainty
keep the reference for the affected change.
Confirm ordinary operation still uses the documented launcher with no trial
configuration. Do not promote a different behavior without approval.
