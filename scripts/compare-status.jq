if length != 2 then error("supply the before and after status files in order") else . end
| .[0] as $before | .[1] as $after
| def delta(field): (($after | field) // 0) - (($before | field) // 0);
  def ratio($n; $d): if $d > 0 then $n / $d else null end;
  delta(.elapsed_seconds) as $seconds
| if $seconds <= 0 or delta(.save_generation) <= 0 then error("expected a later completed checkpoint") else
  {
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
