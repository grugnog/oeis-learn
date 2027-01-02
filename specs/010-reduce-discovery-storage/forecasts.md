# Measured migration and training forecasts

Run this diagnostic from the matching checkout and installed build. Keep estimates,
observations and progress logs in private scratch space. The [storage contract](contracts/storage.md#capacity-and-progress)
still governs reserves. A forecast cannot authorize a migration, change a save,
relax the free-space guard or qualify a timing result.

## Prepare matched observations

Use the stopped fixture and stage options from the [quickstart](quickstart.md).
Preserve the estimate from before the first preview.

```bash
oeis-learn migrate "${args[@]}" --estimate > "$scratch/estimate.json"
python -m scripts.storage_forecast "$scratch/estimate.json" --template > "$scratch/observations.json"
```

The template pins the run, generation, digest of the stopped receipt, build,
catalog, policy, reporting method, layout, group geometry, event count and device
roles. Keep those pins unchanged. Collect observations on matching devices and
record bytes as nonnegative integers. Leave unavailable measurements empty to
keep the corresponding review open.

- For each device, record the sampled `free` space and the simultaneous high
  water above that starting allocation for `conversion` and `next_save`.
  Include scratch copies, journals, the retained stage, installation, cold restore
  and the first routine save where applicable. Count the reserve once. Use zero
  only for a measured zero, such as an untouched read-only source.
- Under `duration.phases`, supply observed ranges of seconds for fixed work,
  for example `{"seconds":[10,12]}`. For rate-based work supply total and
  completed units plus measured early and late rates in units per second.
  A publication example is `{"total":1000,"completed":100,"early":[9,10],"late":[1,2]}`.
  Record a completed phase with `{"complete":true}` only when it will not recur.
  Include repeated authentication, preparation and restoration work on restart.
  Keep the full phase list through the first verified cold restore.
- Set `duration.resumed` to match the intended command. Include machine seconds
  already spent in `duration.spent`, even for abandoned work. Put approval wait
  and explicit operator pauses in `duration.excluded_operator_wait`. For a
  resumed stage use the verified committed ordinal as `publication.completed`.
- For `training`, record the expected `mix` and three or more consecutive
  retired saves from representative post-install training. Use
  `scripts.profile_capture.storage_snapshot` with the same run, policy, build,
  catalog, layout and mix. Include the retained stage. Store its results in
  `cuts`, adding the stopped receipt digest from `pins.source` as `source` on each
  matched cut. Pass cumulative work including `saves`, `active_seconds` and
  `events` for per-event rates. Each interval must contain one save.
- For each adjacent pair of cuts, supply one object per interval in both
  `training.peaks` and `training.bursts`, keyed by device. Peaks are absolute
  allocation at rotation. Bursts are extra transient work above retained growth
  and rotation. Count overlapping bytes only once. The default horizon is
  24 active hours.

## Review the projection

```bash
python -m scripts.storage_forecast "$scratch/estimate.json" \
  --observations "$scratch/observations.json" > "$scratch/forecast.json"
```

The migration section gives each device's remaining bytes through conversion
and the next save, residual phase ranges and whole machine hours including
prior work. The training section identifies the limiting device, projected
crossing in active hours, next-save margin and dominant growth category.
For example, with 3,200 free bytes, 200 reserved, a 50-byte rotation, a
50-byte extra burst and retained growth of 100 bytes per hour and per save,
the projected crossing is 29 hours and the next-save margin is 2,800 bytes.

Review missing or mismatched data, negative margins, unstable mixes, unresolved
duration or a machine-time upper estimate of **48 hours or more** with the
operator before a full conversion. An unknown training horizon cannot justify
continued training. The underlying stopped estimate and its uncertainty remain
available separately.

After authorization, attach the plan to a staged preview with progress enabled.

```bash
OEIS_MIGRATION_FORECAST="$scratch/forecast.json" \
  oeis-learn migrate "${args[@]}" --preview --progress 2> "$scratch/progress.jsonl"
```

For a restart, regenerate the plan with the updated prefix and clocks and add
`--resume` to the preview. The capacity progress record carries the measured
forecast. Later records show prior and running machine seconds, excluded wait
and the countdown or overrun against the initial upper estimate. A changed
prefix or material publication mix invalidates the countdown. Continue to
inspect actual per-device margins. Elapsed time alone never discards work.
