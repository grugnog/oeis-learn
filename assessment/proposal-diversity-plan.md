# Draft plan for proposal diversity on harder OEIS entries

**Decision to make.** Which change, if any, produces more first qualified solutions on previously unsolved entries per active training hour? A longer program, a smaller rewrite, and a different sequence of outputs each answer different questions.

## What the disposable probe measured

The experiment uses the production Rust sampler, typed edit functions, simplifier and Wasm executor from Spec 003 at `21cab11b`. It runs on CPU with seed `20261211`. The two fresh-draw arms use paired proposal seeds and size draws, comparing `min(128, 4 + floor(Exp(mean=16)))` with mean 32 under the same cap. The ordinary and accumulator arms cycle through six synthetic parents. The refined arm uses one synthetic loop parent. The refit arm samples visible-position subsets. Separate arm totals do not estimate the proportions of operations in live training.

| Measured outcome | Current fresh budget | Larger fresh budget |
|---|---:|---:|
| Minimal templates before simplification, out of 3,072 | 377 (12.3%) | 274 (8.9%) |
| Additional draws reduced to a minimal template | 1,580 (51.4%) | 1,331 (43.3%) |
| Minimal templates after simplification | 1,957 (63.7%) | 1,605 (52.2%) |
| Distinct normalized templates | 769 | 1,159 |
| Median normalized tokens / 90th percentile | 4 / 16 | 4 / 32 |
| Distinct output and error signatures among 384 probed | 40 | 63 |

The larger budget extends the upper end of the size distribution. Its median result is still minimal. In the behavioral subset, 287/384 current draws and 263/384 larger draws returned an index-independent integer on this panel under each tested binding. Across the probe arms we saw no original-versus-rewritten difference on the sampled inputs and bindings.

Of 3,072 ordinary expression mutations, 277 produced the original source and 330 matched their parent after normalization. Normalizing therefore identified only 53 additional parent matches (1.7% of attempts). On the 384 behavior-probed edits, 325 (84.6%) produced a different integer at least once, 57 (14.8%) matched the parent across the probes, and two differed only in outcomes such as success versus error. The parent-equality and output counts have different denominators.

Both accumulator arms produced numeric changes for all 384 probed edits in their respective samples. Refined edits of the single loop parent produced only four distinct templates in 3,072 attempts. This is an example of a different issue: many siblings can repeat one another even when every sibling changes its parent. All 3,072 deliberate refits retained their parent template, and 2,928 selected a proper subset of the visible positions. Whether a refit yields a different fitted function requires actual sequence data.

A minimal template is a program that returns literal zero, literal one, the input index, or a single fitted parameter. Token counts refer to the writer's grammar. The structural comparison uses the full unbound normalizer. Production's early repeat detector uses fewer rules. The behavioral sample uses ten signed indices and controlled slot values. Child–parent comparisons use uniform bindings to avoid accidental differences from slot renumbering. Equal observed outputs are evidence for a possible duplicate. One different numeric output witnesses a real difference at that binding. Errors, including bounded-execution failures, are tracked separately. The probe used synthetic parents and fixed bindings. Actual fits and qualification yield require the checkpoint replay below.

[Disposable probe](../scripts/probe_proposals.py) · [Full machine-readable results](proposal-probe-results.json) · [Actions run](https://github.com/grugnog/oeis-learn/actions/runs/48883299012)

## Why the two proposal routes need different decisions

Independent programs can stop well before their token cap and can spend tokens on unused declarations. The production repeat key includes a pre-fit canonical form, fitting opportunity, prompt, subset, size budget and fast-fit eligibility. The default observe policy submits the original. Full bound simplification happens later on admission, with an execution comparison when necessary and fallback to the original. An accepted simplification can reveal that an elaborate program already computed a simple function.

Ordinary structural edits replace one typed expression with a budget of 16. An eligible fitted parent also has a 50% chance of a constant refit on its ordinary edit opportunity. That operation deliberately retains the template and can fit a new function. Trial accumulator edits and cross-entry transfers have different objectives. The parent pool retains raw fitted proposals from visible scoring before admission and simplification. A parent-equality gate applied across all operations would suppress legitimate refits. The earlier one-hour observe/redraw comparison recorded 38 versus 35 new entries and only 12 replacements, with unreconciled fitting work at cutoff. It leaves the effect on hard-entry discovery unresolved.

[Proposal scheduling](../src/oeis_learn/run.py) · [Repeat detection](../src/oeis_learn/novelty.py) · [Typed edits](../crates/oeis-core/src/grammar.rs) · [Admission](../src/oeis_learn/rewrite.py) · [Previous workstation comparison](../specs/003-requalify-discoveries/tasks.md#t069-workstation-acceptance--source-generation-105)

## Proposed trials

1. **Replay actual opportunities from one pinned clean checkpoint.** Use disposable state copies. Freeze a panel before comparing policies. Include repeatedly visited unsolved entries, stratified by best visible score and visit count, plus solved controls. Keep a second panel for confirmation. Sample fresh draws and actual edit parents, bindings and fitting subsets. Record operation, seed, raw and normalized token counts, raw fast-fit eligibility, fit outcome and cost. For fitted edits compare with the saved bound parent at the same visible indices. Count changed numeric values, identical numeric evidence and failures separately. Compare outcomes again through ordinary independent qualification when a candidate passes the visible prompt. Keep held-out OEIS terms out of proposal selection.
2. **Test a larger-budget mixture for fresh draws first.** A proposed starting arm draws 25% of independent proposals at mean 32 and the rest at mean 16, keeping the 128-token ceiling. Use a dedicated budget setting for independent draws because the current method also supplies model decoding. Keep model budgets, edit allocation, workers, solver limits and raw fitting paths fixed. Compare the distribution of accepted sizes, fast versus solver fits, timeouts and distinct improved IDs per worker-hour. The pure mean-32 probe diagnoses the effect of size. The mixed arm tests whether some of the diversity gain survives at a smaller throughput cost.
3. **Measure an edit filter in shadow before allowing it to redraw.** For ordinary structural mutations, record whether a proposed repeat rule would flag the edit. Run the normal fit and scoring anyway. Cross-tab flagged/unflagged against changed fitted outputs, improved visible matches, and newly qualified entries. Pay particular attention to a normalized alias with different raw fast-fit eligibility, previously missed positions, and changes visible only beyond the fitting subset. Exclude intentional refits and transfers. If measurement supports a filter, start with a single bounded redraw for a proven same-context duplicate, preserve the original on exhaustion, and retain a random sample of flagged proposals for continued measurement. Keep finite-panel output agreement as a diagnostic.
4. **Decide by discovery yield and throughput.** Compare each surviving arm against baseline on separate copies with the same checkpoint, proposal opportunity stream where possible, and paired seeds across multiple active-time windows. Report first qualified IDs per active hour among entries unsolved at the start, their qualification tiers, and gains on the frozen hard panel. Include fits per hour, CPU cost, backlog/deferrals, timeouts and improvements per uncached fit. Reconcile in-flight fits and cutoff work. Recommend a default only if the hard-entry gain repeats on the confirmation cohort and the throughput cost is acceptable. If discoveries are too sparse, report the result as inconclusive and keep the baseline.

The first deliverable for implementation would be the bounded offline replay from step 1 and a baseline report on the hard panel. A permanent training-path change can wait for that result.

[Completed fitted synthetic calibration and results](proposal-calibration.md)
