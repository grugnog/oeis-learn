# Completed workstation comparison of the independent-draw rate

The lab completed this comparison. At checkpoint A the full and half rates produced 9 and 19 new full IDs respectively. At checkpoint B they produced 11 and 10. The launcher selected 1.0 and resumed ordinary training on the original state. The procedure below records how those results were obtained. Current strategy evaluation uses tags collected during continuous training. [Strategy contributions](quickstart.md#review-strategy-contributions)

The original controller and selection rule are in the [archived workstation trials](../002-improve-discovery-yield/workstation-performance-review.md#archived-workstation-trials).

Does generating fewer independent grammar draws increase new distinct full solves per workstation-hour? In the width-64 training log, each source submitted 11,392,432 candidates. Of 557 new full solves, the model received first-admission credit for 548, edits for nine and independent draws for zero. Independent draws can also supply edit parents and alternative verified structures.

## Change to test

The `run --independent-draw-rate` option selects the policy for the trial. Its default, `1.0`, submits one independent draw per usable prompt. The treatment, `0.5`, gives each usable prompt visit a fresh 50% chance of an independent draw. Both arms generate a model proposal for every usable prompt and attempt an edit whenever a parent is available.

Make the choice in `Run.batch` before calling `_native.draws`. Keep the selected row indices so each returned structure goes to its own prompt. Use checkpointed randomness for the choice and bypass it at full rate. Record the requested rate in live and saved status. Older checkpoints represent the full-rate policy. On resume, finish previously submitted jobs with their recorded sources and apply the requested rate to new submissions.

Exercise the ordinary CPU path first. Use controlled choices to check a partially selected page and a page with no independent draws. Check model and edit submissions on skipped rows, full-rate behavior, and a timed stop and resume with queued jobs and buffered model proposals. Verify that an older checkpoint opens with the default rate.

## Overnight comparison on lab

Build one rootless Podman image and pin its ID and the read-only catalog revision. Use the same HIP device, 64-wide proposal batches, eight-entry scheduling pages and eight solver workers throughout. Stop the main trainer cleanly. For each pair, hold the writer lock while copying one completed main checkpoint into two private state directories, including its weights, cursor, pending jobs and archive. Run the copies sequentially with `--run-seconds 3600`.

| Order | Starting state | First hour | Second hour |
| --- | --- | --- | --- |
| Pair A | Two copies of the current main checkpoint | Full rate | Half rate |
| Pair B | Two copies of a later main checkpoint | Half rate | Full rate |

Between pairs, run ordinary training on the original state for one timed hour at full rate to produce checkpoint B. This gives a single overnight launch with four measured hours and one production hour. Exclude the production hour from the comparison.

Adapt the snapshot, signal forwarding and handoff logic from the previous launcher. Use `nohup` and record build and launch output in `${OEIS_RUN}-draw-rate-overnight.log`. Give this experiment its own `${OEIS_RUN}-draw-rate-trials/latest/` directory. Save the checkpoint generation, image ID, settings, before/after status, progress and stderr for each arm. Append each outcome to `results.jsonl` and write the final decision to `selection.json`. A cancellation stops the launcher and lets the active trainer checkpoint. [Previous lab launcher](https://github.com/grugnog/oeis-learn/blob/639056d51f6fa614a95aa3a7101c69fe6d4573a5/scripts/compare-batches.sh)

## Readout and decision

- Rank by **new distinct full solves per hour across all sources**. Use `3600 × Δsolved_full / Δelapsed_seconds` between completed saves, including startup and save time. Exclude failed or shortened arms and mismatched settings. A completed arm with zero new solves is a valid observation. [Status comparison](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/compare-status.jq)
- Check that `Δindependent.submitted / Δmodel.submitted` under `proposal_sources` is 1 in the control and near 0.5 in the treatment. Report model and edit submissions, first full solves by source, new short solves, solver capacity skips per 1,000 submissions, and model updates per 1,000 model proposals. To count additional verified structures beyond the first for each ID, count new `discoveries` rows between the two saved generations and subtract `Δsequences_solved`.
- Use half rate for the overnight handoff if both valid pairs favor it and its pooled solve rate is at least 10% higher. Pool by dividing total new full solves by total measured hours for each rate. The 10% margin is a proposed operational threshold. A tie, mixed results or an incomplete pair keeps full rate. Resume continuous training on the original main state and write its progress to `latest/training.jsonl`.
