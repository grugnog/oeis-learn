# Local trial registration

Seed 511. Keep the two positive cross targets, the six repeated bindings,
A000027, A001477, A317439, A317440 and the four constructed deep variants
as named controls. For the remaining panels keep overlapping source and
program families together. Use their least stable identifier in lexical
order as the cluster key. Reserve clusters with SHA-256 of UTF-8
`holdout/v1/` followed by the key, interpreted as a big-endian integer
modulo five equal to zero. Report any departures or insufficient independent
families. Use alternative samples only as labeled sensitivity exercises.

Use the [nine comparisons](contracts/measurements.md#experiments).
Prioritize exact outcomes, then actual calls, fuel and time through
settlement, waits by need, verified gains and completed learning.
Report absolute totals, workload and family summaries. Include cold
and warm reuse, unresolved debt, publication, storage and restart.
An extra probe must recover its cost through the end of ordered work.
Prefer the simpler policy for a timing change within ordinary variation.

For close CPU timings start with six same-build pairs and six alternating
AB/BA pairs on release code. Keep timing exclusive of builds and other
tests. Report order medians, paired log ratios, 95% paired bootstrap
intervals over whole trials and contention. Add balanced blocks if order
changes the conclusion. After two further blocks report any remaining
noise explicitly. A budget for experiments never invalidates a run.
Use exact integer counts for deterministic comparisons. Only claim sustained
gains with sufficient independent discovery observations.

## Trial map and reproduction

Use the locked release extension, storage and test dependencies from
[the CPU guide](quickstart.md#planned-cpu-acceptance). Run these from
the repository root in an isolated temporary directory for the outputs.
Set `EVALUATION`, `VISIBLE` and `PREVIOUS` to the private paired capture,
current visible archive and older visible archive respectively. Set
`PANEL` to the read-only source sample, `panel.zip`. Keep
detailed logs and execution identifiers local.

```bash
export PYTHONPATH="$PWD/tests:$PWD/scripts:$PWD${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python tests/qualification_bench.py screen --panel "$EVALUATION" \
    --visible "$VISIBLE" --previous "$PREVIOUS" --runs 2
python tests/qualification_study.py "$EVALUATION"
python tests/fixtures/loop_study.py control --capture "$EVALUATION"
python tests/fixtures/service_study.py "$EVALUATION"
for split in dev holdout; do
    python tests/fixtures/loop_study.py "$split"
    python tests/fixtures/exploration_study.py "$split"
done
python tests/qualification_bench.py publish --size 8 --runs 6
python tests/qualification_bench.py pressure --size 20 --runs 6
python tests/qualification_bench.py release --size 8 --runs 6
python tests/qualification_flow.py
python tests/qualification_flow.py --panel "$PANEL"
```

Use [the upgrade procedure](recovery.md) separately with the original
and new interpreters. The [inventory](inputs.md) distinguishes real
source data from derivative snapshots. No driver reconstructs unobserved
admissions from a pending-work sample.

| Question | Evidence |
| --- | --- |
| Can intake reuse a binding, including an exclusion or a new origin? | [Sharing](sharing.md), [screening](screening.md), [storage](storage.md) |
| Can an expensive loop be removed safely? | [Proofs and independent review](loop-proofs.md) |
| What happens to outstanding duties and previous saves? | [Recovery](recovery.md), [compatibility](compatibility.md) |
| Which deeper checks can finish? | [Fuel](fuel.md), [turn boundaries](turns.md) |
| Who receives service and who actually learns? | [Service](service.md), [learning](learning.md) |
| Does the system recover from overload? | [Publication](publication.md), [integrated replay](integrated.md) |
| Do speculative probes save ordered execution? | [Later probes](probes.md) |
| Should the worker split change? | [Worker allocation](workers.md) |
| Should exploration change on mature saves? | [Proposal experiments](exploration.md) |
| What is still unknown? | [Measurement limits](profiling.md), [validation](validation.md), [device decision](device.md) |

The registration above is the intended design. The real source clusters
overlap, and synthetic controls are named deliberately. The studies
describe the split actually available, including held-out sources and
generated families. Cold plateaus, single mixed-load passes and fixed
CPU learner traces are descriptive only. They cannot supply independent
family-level intervals for a new discovery rate. Close effects on these
workloads receive no speed or adoption claim.
