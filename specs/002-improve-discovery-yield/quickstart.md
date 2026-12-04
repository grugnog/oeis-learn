# Validate maintenance and the combined policy on the workstation

The examples assume the proposed implementation is installed. The build and CPU test commands exist today. The new run options, fit replay script and the two compact-probe modes in the **external** collector are implementation deliverables. Use the existing read-only catalog and a disposable state for forced failures. [Interface contract](contracts/workstation.md) · [CPU setup and Z3 build](../001-discover-oeis-programs/quickstart.md#build-and-exercise-the-cpu-path)

## Exercise the failure and learning boundaries on CPU

Run these checks from the repository root in the project’s Python 3.12 environment with the pinned Z3 library, Rust WASM target and installed native extension.

```bash
cargo test --locked --workspace
OMP_NUM_THREADS=1 python -m pytest -q -m 'not hip'
```

Extend the existing search, recovery, learning and cross-target fixtures for the following outcomes. They run as part of the commands above.

| Exercise | Passing observation |
| --- | --- |
| Stall one solver before a query, during a check, and during result extraction with capture off. Race a valid completion with expiry. Save and resume during a batch. | One specific timeout for each interrupted started fit, a ready completion counted once, unstarted siblings recovered in order, and the next healthy job finishes. With capture off, the last confirmed stage is the acknowledged solver fit. Worker death and exhausted native work have distinct causes. |
| Use the [external fit replay commands](contracts/workstation.md#external-fit-replay) on selected requests. | A254294 at −9, −8, −7 with values 4, 5, 0 is inconsistent by the independent modulo-4 oracle. Replacing 5 with −22 is satisfiable. Any exact binding passes. A010034 gives the 173-bit slope `8936582237915716659950962253358945635793453256935559`. Test work exhaustion separately from wall expiry. |
| Open an older complete save, publish again, simulate an export failure and interrupt an external probe. | The full save resumes with learning and pending work. Validate the compact file against its source publication, then reproduce fixed CPU scores in a clean directory containing only the model and prompts. The failed export leaves the published generation usable. Completed probe rows survive interruption. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer when an update is neutralized after grounding the original binding and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Eight inherited general jobs drain in place. After one finishes, a reserved job can enter alongside seven general jobs. Resume restores pending jobs and reservations. Sampling remains uniform across solved IDs with their original full/short weights. |

The 30-second default leaves headroom over the CPU checks with the pinned build. The signed A254294 satisfiable control took up to 0.741 seconds, the 20-term loop with bounds 3,000–3,019 took about 0.09 seconds, and the recorded A010034 fit took under 0.004 seconds.

## Resume with maintenance and take one short capture

Use the continuing run’s `OEIS_RUN` and `OEIS_CATALOG` mounts and its usual worker counts, batch sizes, draw rate and transfer settings. Choose `OEIS_SOLVER_FIT_SECONDS` from measured healthy fits, including a slow valid one, with headroom. Use the same limit throughout. Run host-side `oeis-learn` commands in the matching CPU build and set `COLLECTOR` to the supplied assessment script with the compact modes implemented.

```bash
set -euo pipefail
export OEIS_CONTAINER="${OEIS_CONTAINER:-oeis-discovery}"
REPORT=$(mktemp -d "$HOME/oeis-policy-XXXXXX")
: "${OEIS_RUN:?set the state mount}" "${OEIS_CATALOG:?set the catalog mount}"
: "${OEIS_SOLVER_FIT_SECONDS:?set the calibrated deadline}" "${COLLECTOR:?set the collector path}"
export OEIS_RUN OEIS_CATALOG OEIS_SOLVER_FIT_SECONDS

stop_and_save() (
  local opening=$1 out=$2 cid waiter
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER") || exit 1
  [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]] || exit 1
  podman wait "$cid" > "$out.exit" & waiter=$!
  if ! podman kill --signal INT "$cid" >/dev/null; then
    kill "$waiter" 2>/dev/null || true
    wait "$waiter" || true
    exit 1
  fi
  wait "$waiter" && [[ $(<"$out.exit") == 0 ]] || exit 1
  oeis-learn status --state "$OEIS_RUN" > "$out.pending" || exit 1
  jq -es '.[0] as $b | .[1] as $a |
    length == 2 and all(.[]; (.run_id | type) == "string" and (.run_id | length) > 0 and
      (.catalog_revision | type) == "string" and (.catalog_revision | length) > 0 and (.save_generation | type) == "number"
      and .save_generation > 0 and (.elapsed_seconds | type) == "number") and
    $a.run_id == $b.run_id and $a.catalog_revision == $b.catalog_revision and
    $a.save_generation > $b.save_generation and $a.elapsed_seconds > $b.elapsed_seconds' \
    "$opening" "$out.pending" >/dev/null || exit 1
  while podman container exists "$cid"; do sleep 1; done
  mv -- "$out.pending" "$out"
)
```

Use the opening status of the container’s run as the lower bound. That also accepts an hourly publication completed on its last iteration. For an already-running container without a recorded opening, take the conservative pre-stop status shown below. A missed exit observation, nonzero exit or stale publication leaves the boundary unconfirmed. Recover it from independent clean-exit and publication evidence for that invocation, or repeat the boundary from a verified save before switching policies. [Podman wait](https://docs.podman.io/en/latest/markdown/podman-wait.1.html)

```bash
oeis-learn status --state "$OEIS_RUN" > "$REPORT/prior-status.json"
stop_and_save "$REPORT/prior-status.json" "$REPORT/before-maintenance.json"
export OEIS_DISCOVERY_POLICY=baseline
export OEIS_ASSESSMENT_DIR="/state/assessment-$(date -u +%Y%m%dT%H%M%SZ)"
git rev-parse HEAD > "$REPORT/maintenance-revision"
scripts/run-hip.sh --detach
```

Inspect `$OEIS_RUN/${OEIS_ASSESSMENT_DIR##*/}`. Join one complete fast batch through the next dispatch while its worker is free with work waiting. Record the largest observed interval and concurrent coordinator activity. Count capacity-skip events, distinct skipped IDs and distinct unarchived 20/20 IDs in complete sampled probes. Benchmark a speedup only on the path implicated by the trace. Include it with maintenance if it improves fixed-workload time and preserves choices, order, outputs, malformed-input handling, fairness and recovery.

After the capture, stop the maintenance run. Replay one archived full example and one short example while the writer is stopped. Both measured windows use the same integrated build.

```bash
stop_and_save "$REPORT/before-maintenance.json" "$REPORT/maintenance-end.json"
unset OEIS_ASSESSMENT_DIR
for entry in A004972 A003860; do
  oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$entry" > "$REPORT/$entry.json"
  jq -e --arg entry "$entry" 'length > 0 and all(.[];
    (.checked_indices | length) as $n | .outcome == "pass" and
    (if $entry == "A004972" then .kind == "full" and $n == 100
     else .kind == "short" and $n > 0 and $n < 100 end))' "$REPORT/$entry.json" >/dev/null
done
git rev-parse HEAD > "$REPORT/source-revision"
if cmp -s "$REPORT/maintenance-revision" "$REPORT/source-revision"; then
  cp "$REPORT/maintenance-end.json" "$REPORT/baseline-start.json"
else
  scripts/run-hip.sh --detach
fi
```

If that last command launched an updated build, wait for its first ordinary progress report and run `stop_and_save "$REPORT/maintenance-end.json" "$REPORT/baseline-start.json"`. The earlier publication is the lower bound. Complete this step before freezing the panel.

Before either window, record in `$REPORT/decision.md` the equal target active duration, how the live progress counter triggers each stop, and the allowed timing tolerance. Roughly seven active hours matches the historical scale. Record a nonnegative margin for the overall difference in distinct full IDs/hour, a tolerated drop in original-route full IDs/hour and a tolerated increase in mean per-ID old-target token loss. Both loss limits are nonnegative. Fix the panel size, draws per ID, token and fitting budgets and reference precision here too. Use a fresh seed, exclude the 11 known witnesses and A019482, and freeze membership against the exact opening status. The panel receipt includes the checkpoint digest and chosen budgets.

```bash
PANEL_SEED=$(python -c 'import secrets; print(secrets.token_hex(16))')
: "${PANEL_SIZE:?set the preselected panel size}"
python "$COLLECTOR" --freeze-panel "$REPORT/panel.json" --state "$OEIS_RUN" \
  --baseline-status "$REPORT/baseline-start.json" --seed "$PANEL_SEED" \
  --panel-size "$PANEL_SIZE" --out "$REPORT"
export OEIS_DISCOVERY_POLICY=baseline
scripts/run-hip.sh --detach
podman inspect --format '{{.Image}}' "$OEIS_CONTAINER" > "$REPORT/baseline.image"
```

## Compare published windows

At the preselected baseline stop, verify its publication. Preserve this one stopped state outside the live directory before checkpoint rotation so a matched comparison remains possible. The baseline end is the trial start. Use the same stopping rule, image and unrelated settings. Record actual active and wall times, generations, model versions, startup costs and interruptions. A build mismatch disqualifies that comparison.

```bash
stop_and_save "$REPORT/baseline-start.json" "$REPORT/baseline-end.json"
ANCHOR="$REPORT/pre-trial-state"
mkdir "$ANCHOR"
cp -a --reflink=auto "$OEIS_RUN/." "$ANCHOR/"
export OEIS_DISCOVERY_POLICY=trial
scripts/run-hip.sh --detach
podman inspect --format '{{.Image}}' "$OEIS_CONTAINER" > "$REPORT/trial.image"
cmp "$REPORT/baseline.image" "$REPORT/trial.image"
```

At the trial stop, capture its publication. The existing comparer supplies the settings and complete attribution report for each measured window. For rates, subtract only counters present at both raw endpoints. This matters for legacy statuses where a missing starting counter can look like zero in the detailed report.

```bash
stop_and_save "$REPORT/baseline-end.json" "$REPORT/trial-end.json"

window() {
  jq -es '
    .[0] as $b | .[1] as $a |
    def delta($p):
      ($b | getpath($p)) as $x | ($a | getpath($p)) as $y |
      if ($x|type) != "number" or ($y|type) != "number" then null
      elif $y < $x then error("counter decreased: " + ($p|join("."))) else $y - $x end;
    def rate($n;$d;$k): if $n != null and $d != null and $d > 0 then $k*$n/$d else null end;
    delta(["save_generation"]) as $generations | delta(["elapsed_seconds"]) as $seconds |
    delta(["solved_full"]) as $full |
    if length != 2 or ($b.run_id // "") == "" or $b.run_id != $a.run_id
      or ($b.catalog_revision // "") == "" or $b.catalog_revision != $a.catalog_revision
      or ($b.save_generation // 0) <= 0 or ($generations // 0) <= 0
      or ($seconds // 0) <= 0 or $full == null then error("incompatible interval") else . end |
    [("model","independent","edit","archive_transfer","unattributed") as $s |
      delta(["proposal_sources",$s,"submitted"])] as $source_counts |
    ($source_counts | if any(.[]; . == null) then null else add end) as $submitted |
    delta(["matching_metrics","checks_completed"]) as $audits |
    def route($r): delta(["strategy_metrics","first_full_by_route",$r]);
    {original:route("original"),cross_target:route("cross_target"),unknown:route("unknown")} as $routes |
    ($a.strategy_metrics.start_generation) as $tag |
    (($tag|type) == "number" and $tag == $b.strategy_metrics.start_generation
      and $tag <= $b.save_generation+1 and ($routes | all(.[]; . != null))
      and $routes.unknown == 0 and $routes.original+$routes.cross_target == $full) as $attributed |
    delta(["verified_structures"]) as $structures | delta(["sequences_solved"]) as $ids |
    {start_generation:$b.save_generation, end_generation:$a.save_generation, seconds:$seconds,
     new_full:$full, new_short:delta(["solved_short"]), first_full_by_route:$routes,
     additional_structures:(if $structures != null and $ids != null then $structures-$ids else null end),
     submissions:$submitted, completed_recipient_audits:$audits, fully_attributed:$attributed,
     full_per_hour:rate($full;$seconds;3600), full_per_million:rate($full;$submitted;1000000),
     original_full_per_hour:(if $attributed then rate($routes.original;$seconds;3600) else null end),
     recipient_full_per_hour:(if $attributed then rate($routes.cross_target;$seconds;3600) else null end),
     recipient_full_per_1000_audits:(if $attributed then rate($routes.cross_target;$audits;1000) else null end)}
  ' "$1" "$2"
}
for arm in baseline trial; do
  start="$REPORT/baseline-start.json"
  [[ $arm == baseline ]] || start="$REPORT/baseline-end.json"
  end="$REPORT/$arm-end.json"
  window "$start" "$end" > "$REPORT/$arm-rates.json"
  jq -s -f scripts/compare-status.jq "$start" "$end" > "$REPORT/$arm-interval.json"
done
```

Check that each interval reports `mixed_settings == false` and the intended policy throughout. Compare the two settings histories, image, catalog, active durations and interruptions. A mixed, insufficiently identified or materially disrupted window cannot support a keep decision. Preserve a zero-solve interval and show a missing input or zero denominator as unavailable for that rate.

With both windows closed, compare their exact models. Use the preserved baseline state for its endpoint and the stopped main state for the trial. Validate each digest against that state’s completed source row, even if the filename matches. Compact weights and saved prompts suffice for standalone score reproduction. Generation and verification of new programs also use the read-only catalog and independent checker.

```bash
model_at() { printf '%s/model-%08d.pt' "$1" "$(jq -er '.save_generation' "$2")"; }
python "$COLLECTOR" --compare-frozen "$REPORT/panel.json" \
  "$(model_at "$ANCHOR" "$REPORT/baseline-end.json")" "$(model_at "$OEIS_RUN" "$REPORT/trial-end.json")" \
  --state "$OEIS_RUN" --baseline-state "$ANCHOR" --out "$REPORT"
```

Report mean old-target loss with equal weight per target ID. On the fresh panel, fit on identical visible prompts with paired choices and budgets, freeze each candidate, then independently verify it. Report distinct verified IDs and draws whose grounded update changes a visible return. Show eligibility for verified training by each endpoint and the subset unarchived at both endpoints. Keep attempted/completed denominators and failures per model and cohort. A completed probe with zero discoveries is a result. A missing probe row is unknown.

Historical statuses give a reference calculation for `window`. A read-only archive check is `python scripts/compare-full-solves.py "$OEIS_RUN" 44 58`.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

Apply the recorded limits to comparable endpoints. Overall gain is trial minus baseline full IDs/hour. Original-route loss is baseline minus trial original full IDs/hour. Retention loss is trial minus baseline mean old-target token loss on the complete fixed target set.

| Decision | Evidence |
| --- | --- |
| Revert | The overall decline exceeds the meaningful margin, or either observed loss exceeds its limit. A measured breach suffices even if an unrelated secondary measure is unavailable. |
| Keep | Overall gain strictly exceeds the margin and both losses are measured and at or below their limits. |
| Inconclusive | Windows are incomparable, the difference falls within or on the margin without a breach, or a necessary guardrail is missing. |

If the uncertainty could change the decision, use at most one matched comparison from the preserved pre-trial state. Reuse the live trial arm when it qualifies and run only baseline from an independent writable copy for the same target duration. If both arms need rerunning, use separate copies sequentially, reversing the original order where practical. Share the read-only catalog. Supply each fork’s source state to the collector. Reuse completed probe rows only for an identical endpoint digest, panel, choices, build and budgets. Score the missing rows for the endpoints actually being compared. If the evidence remains inconclusive, choose baseline. Resume the chosen policy from the **latest complete main save** with `OEIS_DISCOVERY_POLICY` and `scripts/run-hip.sh --detach`. A component comparison is warranted only to explain a specific regression.
