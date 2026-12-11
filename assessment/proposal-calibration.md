# Fitted proposal calibration

**Recommendation.** For a checkpoint pilot with spare CPU, test one additional current-budget fresh draw on one-third of visits. The larger-budget arm produced fewer working proposals on both synthetic panels, with little change in useful target coverage. Keep the current ordinary edit size and the existing stateful and refit opportunities. Use a broader panel of real, repeatedly unsolved parents before changing either default.

[Calibration script](../scripts/calibrate_proposals.py) · [Summary by policy and panel](proposal-calibration-summary.json) · [CI execution and per-attempt artifact](https://github.com/grugnog/oeis-learn/actions/runs/48887601273)

## Design and interpretation

The run scored 10,560 sampled proposals with the native CPU fitter, simplifier, executable comparison and Wasm runtime. Each panel has eight synthetic functions covering affine, quadratic, step, hinge, absolute-value, linear recurrence, accumulator-sum and offset cases. Confirmation changes the coefficients, offsets and random seeds within the same families. Each target has 20 visible inputs and 28 unseen inputs, including interleaved positions and extrapolation. Only visible terms are available to the fitter and retry selector. For nonnegative domains the extra negative-index stress probes are reported separately from working status.

Each arm gets 96 opportunities per target. The first independent draw is common to all fresh policies. On exactly one-third of visits, the volume control adds another mean-16 draw and the size challenger adds a paired mean-32 draw. Both keep the 128-token ceiling. Both ordinary mutation arms use the same parent and seed, with a replacement ceiling of 16 or 32 tokens. Stateful edits use refinement on a partially matching loop and insertion otherwise. Intentional refits use the same source and a sampled subset, and apply only to the seven slotted parents. Policy mixtures use balanced randomized slots independent of outcomes.

Fast fits escalate to the native solver when needed. A failed full fit with a retryable outcome gets one proper-subset retry, with a missed-position retry for eligible loop refinements. The solver has a 30-second wall deadline. Each fitted proposal is shadow-normalized with its fitted assignment. A native execution comparison on the panel binds the rewrite to the original and accepts or falls back to the original without using target values. This shadow review also covers partial visible matches. Live training normally performs full review at admission. There is no live queue pressure, model update, or OEIS qualification in this experiment.

A **working** proposal fitted successfully and returned an integer at every in-domain visible and held-out index. A **gain** fixes at least one missed held-out term and preserves all held-out terms the reference already got right. The reference is the saved parent for edits, or the best of zero, one, identity and a fitted constant chosen on visible terms for fresh draws. A **full solve** matches every visible and unseen term of the fixture. Multiple proposals can improve or solve the same target. A **leaf** returns zero, one, the index or one fitted parameter. A working **nontrivial** result varies with the index for fresh draws or differs numerically from the existing parent for edits.

## Policy results

Each pair below is development / confirmation. The last two columns count distinct targets out of eight on each panel.

| Policy | Attempts per panel | Working | Working nontrivial | Gain proposals | Targets improved | Targets fully solved |
|---|---:|---:|---:|---:|---:|---:|
| One current fresh draw per visit | 768 | 424 / 451 | 104 / 144 | 80 / 59 | 4 / 3 | 1 / 1 |
| Add current-size fresh draws | 1,024 | 580 / 602 | 148 / 200 | 107 / 80 | 4 / 3 | 1 / 1 |
| Add larger fresh draws | 1,024 | 541 / 580 | 136 / 189 | 96 / 77 | 4 / 3 | 1 / 1 |
| Structural edits, 87.5% ordinary and 12.5% stateful | 768 | 223 / 252 | 204 / 245 | 77 / 66 | 6 / 5 | 6 / 5 |
| Replace 12.5 points of ordinary with longer edits | 768 | 223 / 250 | 204 / 243 | 77 / 65 | 6 / 5 | 6 / 5 |
| Replace 25 points of ordinary with longer edits | 768 | 220 / 248 | 201 / 241 | 76 / 64 | 6 / 5 | 6 / 5 |

## Where the attempts went

- **Fitting dominated fresh losses.** On the full confirmation sample of 768 paired extra draws per size, 433 current and 379 larger draws fitted. Of those, 424 and 369 worked everywhere. Unsupported fits rose from 134 to 233 while inconsistent fits fell from 201 to 154. There were nine versus ten fitted candidates with an execution error. Development likewise had 480 versus 373 fits, yielding 472 versus 365 working programs. No solver wall timeout occurred.
- **Structural collapse and usefulness overlap.** In those same confirmation arms, 250 current and 208 larger draws went from more than four tokens to a working leaf. Of them, 32 in *each* arm still improved held-out terms. Among ordinary 16-token edits, 47 confirmation children collapsed to working leaves, 46 differed numerically from their parent and six earned gains. A leaf gate would discard actual improvements here. Across all 4,529 fits, 2,987 rewrites were accepted by agreement and 1,542 were classified identical. The retained and original programs agreed on every measured input.
- **A larger edit ceiling often produces exactly the same mutation.** On identical seeds, 589 of 768 development pairs and 616 of 768 confirmation pairs had identical raw source. Among confirmation pairs, 59 produced gains at both sizes, three only at size 16, and two only at size 32. The sample gives little reason to prioritize a larger ceiling for this parent mix.
- **Preserve targeted lanes.** The stateful-only sample fully solved four target families on each panel, including the accumulator sum. Constant refits fully solved three on each. These figures reflect deliberately chosen near-miss parents, and are not estimates of live discovery rates.

## Input weights versus working output

The 25% larger fresh input mix delivered **117/541 (21.6%)** and **129/580 (22.2%)** of working outputs from larger draws. On confirmation, **449/580 (77.4%)** of working outputs were structural leaves, while **189/580 (32.6%)** varied with the input. Those properties overlap, particularly for identity programs.

Use the measured per-attempt working yields of the two paired arms to estimate the input share for any desired output share. For a larger-draw working-output share of 25%, the inferred larger-input share is **30.1% on development and 27.7% on confirmation**. This is a calibration for this panel and fitting policy. It is not evidence that forcing a quota produces better solutions.

The 12.5% longer structural-edit input mix produced **21/223 (9.4%)** and **29/250 (11.6%)** of working edits from that lane. Holding the stateful allocation at 12.5%, the full-arm estimates suggest roughly **12.5–13.1% longer-edit inputs** for 12.5% working-output share. The realized mixtures fluctuate with the assigned slots.

Repeated gains and even exact solutions are concentrated on a few targets. These data distinguish fitting losses, harmless simplifications and useful mutations. They do not resolve a difference in distinct hard targets reached, live solves per hour, or the optimal allocation on workstation parents.
