if length != 2 then error("supply the before and after status files in order")
elif any(.[]; (.save_generation | type) != "number" or .save_generation <= 0
              or (.elapsed_seconds | type) != "number" or (.solved_full | type) != "number") then
  error("both status files must contain a completed checkpoint")
else . end
| .[0] as $before | .[1] as $after
| def delta(field): (($after | field) // 0) - (($before | field) // 0);
  def ratio($n; $d): if $d > 0 then $n / $d else null end;
  def draw_metrics:
    (reduce ("model", "independent", "edit") as $source ({};
      .[$source] = {
        submitted: delta(.proposal_sources[$source].submitted),
        first_full_solves: delta(.proposal_sources[$source].first_full_solves)
      })) as $known
    # Before origins were recorded, all previous work became unattributed on upgrade.
    | ($known + {unattributed: {
        submitted: (if $before.proposal_sources then delta(.proposal_sources.unattributed.submitted) else 0 end),
        first_full_solves: (delta(.solved_full) - ([$known[].first_full_solves] | add))
      }}) as $sources
    | (if $before.verified_structures != null and $after.verified_structures != null
       then delta(.verified_structures) else null end) as $structures
    | if any($sources[] | .[]; . < 0) or delta(.solved_short) < 0
         or ($structures != null and $structures < delta(.sequences_solved)) then
        error("checkpoint discovery or source counters went backwards")
      else {
        independent_draw_rate: $after.independent_draw_rate,
        proposal_sources: $sources,
        independent_per_model: ratio($sources.independent.submitted; $sources.model.submitted),
        skips_per_1000_submissions: ratio(1000 * delta(.solver_capacity_skips); ([$sources[].submitted] | add)),
        new_short: delta(.solved_short), new_structures: $structures,
        additional_structures: (if $structures != null then $structures - delta(.sequences_solved) else null end)
      } end;
  delta(.elapsed_seconds) as $seconds
| if $seconds <= 0 or delta(.save_generation) <= 0 then error("expected a later completed checkpoint")
  elif any((delta(.solved_full), delta(.decoded_tokens), delta(.decoder_steps), delta(.solver_capacity_skips),
            delta(.model_version), delta(.proposal_sources.model.submitted)); . < 0) then
    error("checkpoint counters went backwards")
  else
  {
    start_generation: $before.save_generation,
    end_generation: $after.save_generation,
    proposal_batch_size: $after.proposal_batch_size,
    solver_workers: $after.solver_workers,
    seconds: $seconds,
    new_full: delta(.solved_full),
    full_per_hour: (3600 * delta(.solved_full) / $seconds),
    tokens_per_second: (delta(.decoded_tokens) / $seconds),
    mean_active_rows: ratio(delta(.decoded_tokens); delta(.decoder_steps)),
    skips_per_second: (delta(.solver_capacity_skips) / $seconds),
    updates_per_1000_model_proposals: ratio(1000 * delta(.model_version); delta(.proposal_sources.model.submitted))
  } end
| if $after.independent_draw_rate != null then . + draw_metrics else . end
| if $ARGS.named.seconds != null then
    if .seconds < ($ARGS.named.seconds | tonumber) then
      error("trial stopped after \(.seconds)s before the requested \($ARGS.named.seconds)s")
    elif .proposal_batch_size != ($ARGS.named.width | tonumber) or .solver_workers != ($ARGS.named.workers | tonumber) then
      error("saved settings differ from the requested trial")
    else . end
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
