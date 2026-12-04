# Validate maintenance and the combined policy on the workstation

The CPU regressions use disposable state. The workstation handoff resumes the existing main run and mounts its catalog read-only. [Interface contract](contracts/workstation.md) · [CPU setup and Z3 build](../001-discover-oeis-programs/quickstart.md#build-and-exercise-the-cpu-path)

**The lab run has completed T015 and stopped at G81.** Use the continuation below for T023–T025. [Continue after a maintenance return](#continue-after-a-maintenance-return) · [Reviewed workstation evidence](tasks.md#t015-workstation-evidence)

## Exercise the failure and learning boundaries on CPU

Run these checks from the repository root in the project’s Python 3.12 environment with the pinned Z3 library, Rust WASM target and installed native extension.

```bash
cargo test --locked --workspace
OMP_NUM_THREADS=1 python -m pytest -q -m 'not hip'
```

The existing suites cover these outcomes.

| Exercise | Passing observation |
| --- | --- |
| Stall one solver before a query, during a check, and during result extraction with capture off. Race a valid completion with expiry. Save and resume during a batch. | One specific timeout for each interrupted started fit, a ready completion counted once, unstarted siblings recovered in order, and the next healthy job finishes. With capture off, the last confirmed stage is the acknowledged solver fit. Worker death and exhausted native work have distinct causes. |
| Use the [external fit replay commands](contracts/workstation.md#external-fit-replay) on selected requests. | A254294 at −9, −8, −7 with values 4, 5, 0 is inconsistent by the independent modulo-4 oracle. Replacing 5 with −22 is satisfiable. Any exact binding passes. A010034 gives the 173-bit slope `8936582237915716659950962253358945635793453256935559`. Test work exhaustion separately from wall expiry. |
| Open an older complete save, publish again, simulate an export failure and interrupt an external probe. | The full save resumes with learning and pending work. Validate the compact file against its source publication, then reproduce fixed CPU scores in a clean directory containing only the model and prompts. The failed export leaves the published generation usable. Completed probe rows survive interruption. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer when an update is neutralized after grounding the original binding and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Eight inherited general jobs drain in place. After one finishes, a reserved job can enter alongside seven general jobs. Resume restores pending jobs and reservations. Sampling remains uniform across solved IDs with their original full/short weights. |

The 30-second default leaves headroom over the CPU checks with the pinned build. The signed A254294 satisfiable control took up to 0.741 seconds, the 20-term loop with bounds 3,000–3,019 took about 0.09 seconds, and the recorded A010034 fit took under 0.004 seconds.

| Reviewed convergence commits | CPU evidence |
| --- | --- |
| Phase 7, T026–T039, through `151f9ed1` | The regressions cover partial solver frames, late receipts, supervised stateful witnesses, compact-weight integrity, both stopped collector modes and missing rate counters. [Commit range](https://github.com/grugnog/oeis-learn/compare/4e360b27...151f9ed1) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47363719931) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47363719915) |
| Phase 8, T040–T049, through `89e63074` | The regressions cover expiry during final publication, a worker’s empty exception, query commit receipts, interrupted frozen probes, historical model extraction, incomplete capture accounting and unavailable status deltas. [Commit range](https://github.com/grugnog/oeis-learn/compare/151f9ed1...89e63074) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47371730684) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47371730557) |

On the T038 fixed workload, all eight optional slots were occupied and each probe examined 16 hits. In Python 3.12 the median time per `accept_hits` call across seven sets of 25,000 calls fell from 11.56 µs to 7.67 µs. The before/after comparison preserved parent updates, visible counts, order and all 16 dispositions. T015 subsequently found that training occupied 160.707 ms of the longest fully joined queue wait. The capture times the whole optimizer update. The reviewed decision retains the tested trainer build. [Saturated-queue change](https://github.com/grugnog/oeis-learn/commit/c79ddb732c3edbfbfb04e4a12e42de2bda855615) · [T015 results](tasks.md#t015-workstation-evidence)

## One workstation handoff

For an initial rollout, leave the pre-Spec 002 trainer running while you prepare. Start the sequence below on `lab` as the account that owns the rootless Podman trainer. It builds the reviewed revision while that trainer continues, checks the installed wheel and HIP access, validates the G58 inputs, and reads the existing publication. It then checks the named container’s state and catalog mounts, sends one `SIGINT`, waits for exit code zero and the released writer lock, and reads the final completed save. The first updated start uses **baseline** on that same state. Allow the save and recovery to finish, including any late solver receipt. The script handles all subsequent starts and stops.

Run this from an existing `oeis-learn` checkout in a persistent terminal such as `tmux`. Have the reviewed 40-character commit and the path to either the G58 `core.tar.zst` or its extracted `assessment/panel-visible.jsonl` ready. The default lab paths are `/home/owen/oeis-state`, `/home/owen/oeis-corpus-001` and container `oeis-discovery`. For a different installation, export `OEIS_RUN`, `OEIS_CATALOG`, `OEIS_CONTAINER` or `OEIS_RENDER_NODE` before starting. If the old container retains its name after exit, set `OEIS_PREVIOUS_CONTAINER` to that name and `OEIS_CONTAINER` to a free name for the updated trainer. If the writer has already stopped cleanly, the sequence reads its latest complete save.

The host uses Bash, Git, rootless Podman with crun, Python 3, jq and the usual GNU tools including flock and tar with zstd. Model validation, replay and scoring use the built image on CPU. Reserve space outside the live state for one complete stopped copy. The report defaults to your home directory. Set `OEIS_REPORT_PARENT` to an existing directory on a larger disk if needed.

<!-- workstation-sequence:start -->
```bash
(
  set -euo pipefail
  if [[ -z ${SPEC002_COMMIT:-} ]]; then read -r -p 'Reviewed 40-character commit: ' SPEC002_COMMIT; fi
  [[ $SPEC002_COMMIT =~ ^[0-9a-f]{40}$ ]]
  export SPEC002_COMMIT
  git fetch origin refs/pull/79/head
  git merge-base --is-ancestor "$SPEC002_COMMIT" FETCH_HEAD
  checkout=$(mktemp -d "$HOME/oeis-spec002-XXXXXXXX")
  git worktree add --detach "$checkout" "$SPEC002_COMMIT"
  "$checkout/assessment/spec002-hip-handoff.sh"
)
```
<!-- workstation-sequence:end -->

The launcher and offline collector come from the reviewed checkout. The updated collector’s SHA-256 is `42963cb8c7614ac9f27ac6fa1084ad3eefd181bbb7364b71e9cd49a344ff01d4`. The G58 archive supplies the historical visible panel. The collector records its digest, excludes its IDs from the fresh panel, and runs after the training container exits. [Launcher](../../assessment/spec002-hip-handoff.sh) · [Collector](../../assessment/collector.py)

| Stop point | What to expect and do |
| --- | --- |
| T015, before the switch | The launcher verifies the historical rates below. The old process may publish at shutdown or have just finished an identical hourly save. `before-maintenance.json` identifies the exact recovery point. A different mount, occupied writer lock or failed image check stops the handoff. |
| T015, maintenance pause | The new baseline reports the same run, catalog and opening generation, then publishes a later clean generation with reconciled counts. Check `maintenance-progress.json`, `maintenance-end.json`, `maintenance-model.json` and `publications/` for outstanding work and timeout receipts. Expect A004972 to pass all 100 indices and A003860 to pass every saved short index. The single capture runs for at most 30 seconds or 16 MiB. Review its longest observed interval, the longest interval on a complete handoff and its coordinator overlap. Read sampled, complete and incomplete recipient probes, unexamined members, capacity-skip events, distinct skipped IDs and distinct unarchived 20/20 skips. A measured zero is valid. Keep the capture’s `status.json` with the cases for direct SMT replay. |
| Before either measured window | Type `proceed` only once the build is settled. If the capture identifies a potential speedup requiring a build change, type `hold`, keep the stopped state and return the partial archive. Benchmark that fixed workload with the same legal choices, order, outputs, fairness, malformed inputs and recovery. An accepted revision must pass the CPU gates and publish cleanly before panel freeze. Reuse the original bounded capture. |
| T023–T024, paired windows | Enter the meaningful gain or decline in overall full IDs/hour, tolerated original-route full IDs/hour loss, and tolerated older-target loss increase in nats/token. The launcher records these in `criteria.json` with the stopping rule and equal active durations. Defaults are 25,200 seconds per arm and 120 seconds of tolerance, configurable with `OEIS_WINDOW_SECONDS` and `OEIS_WINDOW_TOLERANCE_SECONDS` before launch. `panel.json` and its receipt identify the exact baseline-start publication. The launcher runs unprofiled baseline, preserves and checks its stopped state, then switches directly to the combined trial on the same image and settings. CPU scoring starts after the trial stops. |
| T025, decision and resume | Read `main-decision.json` for the raw rates and guardrails. Interrupted probes retain each completed fit, audit and witness observation. The launcher retries missing CPU work against the same saved models and keeps the first interrupted report. If the decision is inconclusive, press Enter to resume baseline. Type `match` only if one comparison could change the decision and additional HIP time has been approved. A qualifying main trial supplies one arm. An inconclusive matched result selects baseline. The final start uses the latest complete **main** save. |

**Return one file.** Send the printed `return.tar.gz` after the selected policy has resumed. It contains the bounded capture and summary, both archived replays, exact publication statuses and model receipts, historical and measured rates, frozen panel and endpoint probe results, decision, and first live status after resume. Keep `pre-trial-state/` and any matched state copies on the workstation. Send an earlier partial archive only when a failed gate or necessary build change blocks progress. If the capture status is missing, the launcher gives the log and capture path and leaves the updated baseline running.

## Continue after a maintenance return

For the reviewed G81 return, leave the learner stopped until the launcher opens the measured baseline. Use the original `oeis-policy-*` report directory on the workstation. It is the directory the first handoff printed beside `return.tar.gz`. Start in an existing repository checkout in `tmux` as the same rootless Podman user. The command pins the reviewed handoff tools. The launcher reads the trainer commit `434c18f353e4c10e3c29e391ef45ac40011e0a8f` and the original image ID from the report. Both windows and the final resume use that image. [Handoff tools](https://github.com/grugnog/oeis-learn/commit/0e41683aef77a65fc5e6de4c6da78c5b37aba705) · [Updated collector](https://github.com/grugnog/oeis-learn/blob/0e41683aef77a65fc5e6de4c6da78c5b37aba705/assessment/collector.py)

<!-- maintenance-continuation:start -->
```bash
(
  set -euo pipefail
  export SPEC002_COMMIT=0e41683aef77a65fc5e6de4c6da78c5b37aba705
  read -r -e -p 'Absolute path to the original G81 report directory: ' report
  jq -e '.save_generation == 81 and .checkpoint_digest == "54a4416c063481f08221cc38a22ca1b061ada83964d6b10980343f33167c227d"' \
    "$report/maintenance-end.json" >/dev/null
  git fetch origin refs/pull/79/head
  git merge-base --is-ancestor "$SPEC002_COMMIT" FETCH_HEAD
  checkout=$(mktemp -d "$HOME/oeis-spec002-XXXXXXXX")
  git worktree add --detach "$checkout" "$SPEC002_COMMIT"
  "$checkout/assessment/spec002-hip-handoff.sh" --continue-from "$report"
)
```
<!-- maintenance-continuation:end -->

| Stop point | Expected output and operator action |
| --- | --- |
| Verify the stopped G81 | The launcher requires the original state and catalog mounts, a free writer lock, an unused trainer name, the recorded image and wheel, and matching publication and compact-model receipts. It rechecks the saved G58 exclusions, archived replay results and bounded trace. `capture-summary-reviewed.json` preserves the incomplete coverage and identifies the observed majority training span. The original capture and summary remain in the return. An active writer, changed publication or previously prepared comparison stops the continuation for review. |
| Before measured training | Enter the meaningful full-IDs/hour margin, tolerated original-route full-IDs/hour loss and tolerated older-target loss increase in nats/token. `criteria.json` records both revisions, equal active durations and the stop rule. The defaults are **25,200 active seconds per arm** and **120 seconds tolerance**. Each arm stops on the first live report at or above its opening elapsed time plus the target. `panel.json` and `panel-receipt.json` freeze the inputs against G81 before the first measured launch. |
| Baseline end and trial end | The launcher checks the clean baseline publication, keeps the full `pre-trial-state/` locally and switches directly to the combined trial. Expect `baseline-end.json`, `trial-end.json`, both rate reports and both compact receipts. CPU endpoint probes begin after trial shutdown. Profiling, replay, panel preparation and scoring stay outside both measured windows. |
| SC-005 and resume | Read `main-decision.json`. The launcher retries missing probe rows on the saved endpoints. If prompted after an inconclusive result, press Enter for baseline. Use `match` only when one comparison could change the decision and the extra HIP time is approved. It reuses a qualifying main trial. `resumed-live.json` confirms the selected policy resumed from the latest complete main save. |

Return the one updated `return.tar.gz` printed at the end. It includes the bounded capture, replay results, publication statuses, historical and measured rates, probe results and decision. Keep the full pre-trial state on the workstation. T023–T025 remain open pending review of that return.

## Compare published windows

The historical G58 status deltas are the reference for the same collector calculation.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

The collector can validate a compact snapshot at its stopped source with `--validate-model MODEL --state STATE`. Save the resulting receipt before distributing the model. `--score-compact MODEL PROMPTS` accepts JSONL rows with `entry`, `visible` and `tokens` and needs only those two files in the compatible CPU runtime. For a legacy publication, `--extract-legacy COPIED_BUNDLE OUTPUT_MODEL --state STATE --baseline-status STATUS` checks the copied full bundle against that publication and extracts one compact model.
