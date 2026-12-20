# Validating Spec 007

[Plan](plan.md) · [Replay and timing](contracts/trials.md) · [Solver agreement](contracts/solver.md) · [Round contract](contracts/workstation.md)

Run from the checkout root on Linux. The existing controls below are
available now. The `validate-007.py` commands describe the planned
interface for implementation. **No workstation command is needed during
planning.** The [Spec 006 refresh](../006-profile-whole-system/refresh.md)
already counts as the first workstation round.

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

```bash
python3 scripts/validate-007.py screen --output "$HOME/oeis-007-screen"
```

Expect per-contrast progress, a closed attempt ledger, start and end source
checks and `review.zip`. Repeat the identical invocation to resume. Share
only the compact archive after review. Retain the local directory for
investigation. On the review machine, use the same pinned controller
revision to check the schedule and run

```bash
python3 scripts/validate-007.py review review.zip --output review-007-screen
```

Check the control spread, contribution of each candidate and interaction,
actual worker counts, matched regions and both routes. A faster fixed kernel
or changed worker mix cannot establish a discovery speedup. Review trade-offs,
remove rejected paths and select the combination before scheduling qualification.

### Qualify the selected combination only when warranted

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
