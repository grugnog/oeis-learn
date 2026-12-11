if length != 2 then error("supply the before and after status files in order")
elif any(.[]; (.save_generation | type) != "number" or .save_generation <= 0) then
  error("both status files must contain a completed checkpoint")
else . end
| .[0] as $before | .[1] as $after
| def delta(field): (($after | field) // 0) - (($before | field) // 0);
  def observed_delta(field):
    if ($before | field | type) == "number" and ($after | field | type) == "number"
    then delta(field) else null end;
  def ratio($n; $d; $scale):
    if ($n | type) == "number" and ($d | type) == "number" and $d > 0 then $n * $scale / $d else null end;
  def ratio($n; $d): ratio($n; $d; 1);
  def source_names: "model", "independent", "edit", "archive_transfer";
  def submissions:
    [(source_names, "unattributed") as $source | .proposal_sources[$source].submitted]
    | if all(.[]; type == "number" and . >= 0) then add else null end;
  def initial_sources:
    if $before.proposal_sources != null or ($after.proposal_sources.model.submitted | type) != "number" then false
    else observed_delta(.solved_full) as $full
      | ($after.proposal_sources.unattributed.first_full_solves // $before.solved_full) as $unattributed
      | [source_names as $source | $after.proposal_sources[$source].first_full_solves // 0] as $known
      # When tracking starts, the existing full discoveries sit in the unattributed bucket.
      | $full != null and ($unattributed | type) == "number" and $unattributed >= $before.solved_full
          and all($known[]; type == "number") and ($known | add) <= $full
    end;
  def source_delta(field; $initial):
    if $initial then ($after | field) // 0 else observed_delta(field) end;
  def deferral_delta(field):
    if $before.proposal_deferrals_from_generation != null
       and $before.proposal_deferrals_from_generation == $after.proposal_deferrals_from_generation
       and ($before | field | type) == "number" and ($after | field | type) == "number" then
      delta(field) | if . < 0 then error("proposal deferral counters went backwards") else . end
    else null end;
  def draw_metrics($submitted):
    initial_sources as $initial
    | (reduce source_names as $source ({};
      .[$source] = {
        submitted: source_delta(.proposal_sources[$source].submitted; $initial),
        first_full_solves: source_delta(.proposal_sources[$source].first_full_solves; $initial)
      })) as $known
    # Before origins were recorded, all previous work became unattributed on upgrade.
    | ($known + {unattributed: {
        submitted: (if $initial then 0 else observed_delta(.proposal_sources.unattributed.submitted) end),
        first_full_solves: (observed_delta(.solved_full) as $full
          | if $full != null and all($known[]; .first_full_solves != null)
            then $full - ([$known[].first_full_solves] | add) else null end)
      }}) as $sources
    | observed_delta(.verified_structures) as $structures
    | observed_delta(.sequences_solved) as $solved
    | if any($sources[] | .[]; . != null and . < 0)
         or ($structures != null and $solved != null and $structures < $solved) then
        error("checkpoint discovery or source counters went backwards")
      else {
        independent_draw_rate: $after.independent_draw_rate,
        proposal_sources: $sources,
        independent_per_model: ratio($sources.independent.submitted; $sources.model.submitted),
        skips_per_1000_submissions: ratio(observed_delta(.solver_capacity_skips); $submitted; 1000),
        recoveries_per_1000_submissions: ratio(observed_delta(.solver_capacity_recoveries); $submitted; 1000),
        new_structures: $structures,
        additional_structures: (if $structures != null and $solved != null then $structures - $solved else null end)
      } end;
  def counters($old; $new; $default):
    ($new // {}) | with_entries(
      ($old[.key] // $default) as $start
      | .value |= if type == "number" and ($start | type) == "number" then . - $start else null end)
    | if any(.[]; . != null and . < 0) then error("checkpoint counters went backwards") else . end;
  def measured_counters($field; $lane):
    $before[$field] as $old | $after[$field] as $new
    | if ($new.from_generation | type) == "number" and ($old.from_generation == $new.from_generation
          or ($old == null and $new.from_generation == $before.save_generation + 1)) then
        (if $lane == null then [$old, $new] | map(del(.from_generation)) else [$old[$lane], $new[$lane]] end) as $arms
        | if ($arms[1] | type) == "object" and ($old == null or ($arms[0] | type) == "object")
          then counters($arms[0]; $arms[1]; if $old == null then 0 else null end) else null end
      else null end;
  def deferral_depths:
    def measured: (.from_generation | type) == "number" and (.samples | type) == "number"
      and (.totals | [.fast, .visible, .admit] | all(type == "number"));
    $before.proposal_deferral_depths as $old | $after.proposal_deferral_depths as $new
    | if ($new | measured) and ((($old | measured) and $old.from_generation == $new.from_generation)
           or ($old == null and $new.from_generation == $before.save_generation + 1)) then
        counters($old.totals + {samples: $old.samples}; $new.totals + {samples: $new.samples}; 0) as $diff
        | {samples: $diff.samples, mean: ($diff | del(.samples) | map_values(ratio(.; $diff.samples)))}
      else null end;
  def training($seconds):
    $before.training_metrics as $old | $after.training_metrics as $new
    | if $old.from_generation == null or $old.from_generation != $new.from_generation
         or any(("examples", "optimizer_steps", "released_pages", "result_cpu_seconds", "proposal_cpu_seconds",
                 "feature_prep_cpu_seconds"); ($old[.] | type) != "number" or ($new[.] | type) != "number")
      then null
      else counters($old; $new | del(.from_generation); null)
        | . + {examples_per_second: ratio(.examples; $seconds),
               examples_per_page: ratio(.examples; .released_pages),
               examples_per_step: ratio(.examples; .optimizer_steps),
               optimizer_steps_per_second: ratio(.optimizer_steps; $seconds)}
      end;
  def contributions($seconds):
    ($before.strategy_metrics // {}) as $prior
    | $after.strategy_metrics as $now
    | ($prior.start_generation == null and $now.start_generation == ($before.save_generation + 1)) as $initial
    | ({first_full: $before.solved_full, first_full_unknown: $before.solved_full,
        first_short: ($before.solved_short // 0), structures: ($before.verified_structures // 0),
        alternatives: ([0, (($before.verified_structures // 0) - ($before.sequences_solved // 0))] | max)}) as $legacy
    | (($now.by_strategy // {}) | with_entries(
        .key as $op
        | ($prior.by_strategy[$op] // (if $initial and $op == "unknown" then $legacy else {} end)) as $start
        | .value = (counters($start; .value; if $initial then 0 else null end)
          | . + {first_full_per_million_submissions:
                   (ratio(.first_full; .submitted) | if . != null then . * 1000000 else null end),
                 original_20_per_submission: ratio(.hits_20; .submitted_20),
                 original_20_per_completed_score: ratio(.hits_20; .scored_20)}))) as $ops
    | ([("original", "cross_target", "unknown") as $route
        | {key: $route, value: observed_delta(.strategy_metrics.first_full_by_route[$route])}]
        | from_entries) as $routes
    | (($now.start_generation | type) == "number" and $now.start_generation <= ($before.save_generation + 1)) as $tagged
    | ($tagged and observed_delta(.solved_full) != null and all($routes[]; type == "number" and . >= 0)
        and $routes.unknown == 0 and ([$routes[]] | add) == observed_delta(.solved_full)) as $routes_complete
    | counters($before.matching_metrics; $after.matching_metrics; null) as $matches
    | observed_delta(.matching_metrics.checks_completed) as $audits
    | (($after.settings_history // []) | map(.settings.discovery_policy //= "baseline")) as $settings
    | ([$settings[] | select(.from_generation <= ($before.save_generation + 1))][-1:] +
       [$settings[] | select(.from_generation > ($before.save_generation + 1))]) as $active
    | {
        tagging_from_generation: $now.start_generation,
        tagged_entire_interval: $tagged, route_attribution_complete: $routes_complete,
        settings: $active, mixed_settings: (if ($active | length) > 1 then true
          elif $active[0].from_generation != null and $active[0].from_generation <= ($before.save_generation + 1)
          then false else null end),
        strategies: $ops, first_full_by_route: $routes, lifetime_example_full_ids: $now.example_full_ids,
        lifetime_example_earlier_full_ids: $now.example_earlier_full_ids,
        original_full_per_hour: (if $routes_complete then ratio(3600 * $routes.original; $seconds) else null end),
        recipient_full_per_hour: (if $routes_complete then ratio(3600 * $routes.cross_target; $seconds) else null end),
        model_proposals_per_second: ratio(observed_delta(.proposal_sources.model.submitted); $seconds),
        updates_per_second: ratio(observed_delta(.model_version); $seconds),
        transfer: counters($before.transfer_metrics; $after.transfer_metrics; null),
        matching: ($matches + {
          checks_completed: $audits,
          checks_completed_per_second: ratio($audits; $seconds),
          exact_hits_per_probe: (if $matches.same_probes != null and $matches.alternate_probes != null
            then ratio($matches.exact_hits; ($matches.same_probes + $matches.alternate_probes)) else null end),
          first_full_per_completed_audit: (if $routes_complete then ratio($routes.cross_target; $audits) else null end),
          indexed_id_coverage: ratio($after.indexed_ids_in_probed_layouts; $after.visible_index.indexed_ids)
        }),
        visible_index: $after.visible_index
      } + (if $after.catalog_revision != null then {catalog_revision: $after.catalog_revision} else {} end);
  observed_delta(.elapsed_seconds) as $seconds
| observed_delta(.solved_full) as $full
| observed_delta(.solved_short) as $short
| observed_delta(submissions) as $submissions
| deferral_delta(.proposal_deferral_seconds) as $deferred
| if $before.catalog_revision and $after.catalog_revision and $before.catalog_revision != $after.catalog_revision then error("catalog revisions differ")
  elif $before.run_id and $after.run_id and $before.run_id != $after.run_id then error("training runs differ")
  elif $before.clean_source != $after.clean_source then error("clean checkpoint origins differ")
  elif ($seconds != null and $seconds < 0) or delta(.save_generation) <= 0 then error("expected a later completed checkpoint")
  elif any(($full, $short, $submissions, observed_delta(.decoded_tokens), observed_delta(.decoder_steps),
            observed_delta(.solver_capacity_skips), observed_delta(.solver_capacity_recoveries),
            observed_delta(.model_version), observed_delta(.proposal_sources.model.submitted)); . != null and . < 0) then
    error("checkpoint counters went backwards")
  else
  {
    start_generation: $before.save_generation,
    end_generation: $after.save_generation,
    proposal_batch_size: $after.proposal_batch_size,
    training_batch_size: ($after.training_batch_size // 8),
    training: training($seconds),
    fast_workers: ($after.fast_workers // 1),
    solver_workers: $after.solver_workers,
    check_workers: ($after.check_workers // 2),
    seconds: $seconds,
    proposal_deferrals: deferral_delta(.proposal_deferrals),
    proposal_deferral_seconds: $deferred,
    proposal_deferral_fraction: ratio($deferred; $seconds),
    proposal_deferral_depths: deferral_depths,
    new_full: $full, new_short: $short, submissions: $submissions,
    full_per_hour: ratio((if $full != null then 3600 * $full else null end); $seconds),
    full_per_million_submissions: ratio((if $full != null then 1000000 * $full else null end); $submissions),
    tokens_per_second: ratio(observed_delta(.decoded_tokens); $seconds),
    mean_active_rows: ratio(observed_delta(.decoded_tokens); observed_delta(.decoder_steps)),
    worker_failures: observed_delta(.worker_failures),
    solver_capacity_recoveries: observed_delta(.solver_capacity_recoveries),
    skips_per_second: ratio(observed_delta(.solver_capacity_skips); $seconds),
    updates_per_1000_model_proposals: ratio(observed_delta(.model_version); observed_delta(.proposal_sources.model.submitted); 1000)
  } end
| if $after.independent_draw_rate != null then . + draw_metrics($submissions) else . end
| . + contributions(.seconds)
| if $after.worker_failure_causes then .worker_failure_causes = measured_counters("worker_failure_causes"; null) else . end
| if $after.recipient_audits then
    .recipient_audits = (["general","reserved"] | map(. as $lane | measured_counters("recipient_audits"; $lane) as $row
      | {key: $lane, value: (if $row == null then null else $row +
          {first_full_per_1000_audits: ratio($row.first_full; $row.completed; 1000)} end)}) | from_entries)
  else . end
| if $ARGS.named.seconds != null then
    if .seconds < ($ARGS.named.seconds | tonumber) then
      error("trial stopped after \(.seconds)s before the requested \($ARGS.named.seconds)s")
    elif .proposal_batch_size != ($ARGS.named.width | tonumber) or .solver_workers != ($ARGS.named.workers | tonumber) then
      error("saved settings differ from the requested trial")
    else . end
  else . end
| if $ARGS.named.fast != null and (.fast_workers != ($ARGS.named.fast | tonumber) or .mixed_settings != false) then
    error("checkpoint interval does not match the requested fast-worker settings")
  else . end
| if $ARGS.named.checkers != null and (.check_workers != ($ARGS.named.checkers | tonumber) or .mixed_settings != false) then
    error("checkpoint interval does not match the requested checker settings")
  else . end
| if $ARGS.named.training != null and
     (.training_batch_size != ($ARGS.named.training | tonumber) or .mixed_settings != false or .training == null) then
    error("checkpoint interval does not match the measured training settings")
  else . end
| if $ARGS.named.rate != null then
    .proposal_sources.model.submitted as $m | .proposal_sources.independent.submitted as $i
    | (2 * ($i // 0) - ($m // 0)) as $deviation
    | if .independent_draw_rate != ($ARGS.named.rate | tonumber) then error("saved independent draw rate differs")
      elif .additional_structures == null or $m == null or $m <= 0 then error("missing structure count or model submissions")
      elif .independent_draw_rate == 1 and $i != $m then error("expected one independent draw per model proposal")
      elif .independent_draw_rate == 0.5 and $deviation * $deviation > 25 * $m then
        error("independent draw count is more than five binomial standard deviations from half")
      else . end
  else . end
