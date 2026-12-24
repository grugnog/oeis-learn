# Local implementation evidence

## Baseline and inputs

The reference is f722d1cf. Its src, crates and tests are identical to the
locked d3454acb build used for the six [baseline groups](quickstart.md#setup-and-baseline).
85 passed in 57.06 s. Python 3.12.14, CPU Torch 2.15.0, Z3 5.4.1.0,
Rust 1.100.1 with wasm32-unknown-unknown. Four-CPU quota, one thread per
numerical library, default fixture workers 1/2/2 unless overridden by a test.
Source trees 00cb2a8ecfc0ea2ae7c8dd71dabb0be64dfb2444 (src) and
9567530dc448976f86af401975f486989502ab05 (crates). Guest SHA-256
df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2.
Cargo.lock SHA-256 3383240f4289b8752824210e890008dfb112b63083d1ec0e851c54efbafaa7bf.

Run from this directory with the reference learner on the import path.

```bash
python study/inputs.py "$EXPORT" "$RECEIPT" --earlier "$EARLIER"
python study/panels.py "$EXPORT" "$PRIVATE/panels.json"
PYTHONPATH="../../tests:$PYTHONPATH" python study/stopped.py "$PRIVATE/frozen" > "$PRIVATE/manifest.json"
cp -a "$PRIVATE/frozen" "$PRIVATE/replay"
PYTHONPATH="../../tests:$PYTHONPATH" python study/stopped.py --restore "$PRIVATE/replay"
```

Export, catalog and compact models passed the receipt checks. The additional
model versions are 12,840,297 and 13,370,914. Weight digests agree with the
saved summaries. Only generation 29 has a separate checkpoint digest in the
manifest. Full optimizer snapshots are unavailable for this historical run.
The 451 unavailable prompt rows are accounted for by the exporter's failed
projection recovery. Their IDs were omitted. Never infer an empty result for
those IDs. The settled interval reproduced 45,446,913 submissions and 333
first entries. No per-binding arrival trace was exported.

The read-only stopped copy has manifest digest
8aa49ee633155ba48e9249733805d3b89e8f9516ec9d168d174b8cca684843e0.
A fresh process restored generation 2, writer version 2, optimizer, outstanding
work and the pending training draw. Regeneration reproduces the cases, not
timestamps, random run identifiers or physical SQLite bytes.

Panel SHA-256 9f2da370543f5dad58e44f170592169b3c08b9dd592253b8bb19ce3f5be01250.
Connected by entry, named family and original/selected/proposed structure,
17,324 rows are exploratory and 9,609 uniform development controls. Exclude
5,661 mixed holdouts. The independent reserve has 410 rows on 363 entries,
none with complete raw files in the first export. Do not inspect outcomes
until the rewrite candidates are frozen. Family IDs group dependencies,
without claiming mathematical kinship. For chronological retrieval hide
all solutions, clones and later records after generations 1 and 18. Exclude
inspected families, leaving 788 and 335 queries respectively before further
exposure checks. The two cuts overlap. Use clean synthetic families as a
separate control. Neither archive scores nor these splits certify unseen families.

## Comparison protocol before implementation

Use the controls, independent oracles and interventions in the
[validation contract](contracts/validation.md). Fix prompt split, executable,
verifier policy and budgets within each pair. Use cold empty state and warm
repeated keys separately. Pair on identical inputs and seeds 8, 19, 31, 53.
Start with both orders and repeat both when noisy. End after the declared panel,
or retain completed pairs on an operator stop. Never stop for a slow estimate
or zero gains. Run timed units exclusively, outside builds, tests and other
comparisons. Record CPU and elapsed time, cgroup competition, throttling,
cache conditions, input and source receipts, missing signals and limitations.
Report deterministic counts separately. Re-run contaminated units before selection.

| Decision | Pair and fixed baseline | Primary evidence and risk |
| --- | --- | --- |
| Index, probing and arithmetic | Same synthetic and archived binding, exhaustive oracle and direct calls | Exact IDs and residuals, CPU per resolved program, calls saved versus witness and build costs |
| Joint work and storage | Same arrivals and full coverage, independent ordered checks | Recovered ends, first failures, age, drain, spill, bandwidth, saves and fairness |
| Migration and review | Same stopped copy and edits, independent rebuild | Reconciled support, stale work, unchanged input, rollback and cold restore cost |
| Rewrites | Same bound originals, existing rules and equal limits | All outcomes, bits, saved work and deliberate fallback |
| Retrieval and fitting | Same eligible family, current donor and fast plus Z3 | Verified rediscoveries at matched fit and time, different valid answers and refresh cost |
| Allocation, balancing and system changes | Fixed controls in contract, identical opportunities, optimizer work and seeds | Distinct gains per active hour and per 1,000 fits, diversity, exposure and combined cost |

No device time requested or consumed. Pending evidence does not authorize
a live policy change.

### Supplemental data for the sealed reserve

The standard-library collector `python3 study/sources.py` uses the exact
generation 29 ZIPs and an unchanged read-only pinned catalog. If they moved,
supply `--export DIR --catalog DIR`. It selects 811 distinct IDs before consulting
source availability, including the 363 held-back IDs, the 335 later queries
and a seeded sample of 128 uniform development IDs, with overlaps removed.
Keep all numbered parts private. ZIP size controls segmentation only. It
reports main-only, unavailable and conflicting sources independently. Test
coverage includes reconstructed multi-part data and refusal to replace an
existing output. Collection is for verification only.

## Foundations

- The public serial oracle reopens the original, authenticates the entire
  stream, and executes the supplied frozen WASM independently per recipient.
  The Rust projection builder accepts only the visible view. Its publication
  is addressed by exact projected bytes, with separate inventory and snapshot
  receipts for the owner. Missing prompts get explicit reasons. The generation
  29 export lacks identifiers for its 451 omissions, so it can only supply
  geometry and partial coverage. Do not use it as a production snapshot.
- With a fixed learner and donor, swapping hidden sentinels and lengths left
  the projection, decoded tokens and subsequent RNG unchanged across cache
  temperatures. The serial oracle distinguished the hidden mismatch and
  changed credit. The corruption, interruption and incomplete-source tests
  preserve unknowns. These checks cover the isolated inputs. Repeat after
  integration with completion and recovery ordering varied.
- For correctness only, run `python -m pytest -q study` here and the
  repository admission, provenance and visible-index groups. Synthetic
  fault injection uses a lock per test. The study runner uses one shared
  advisory lock across output directories. It records per-arm and preflight
  cgroup deltas, flags competing CPU and quota throttling, rechecks noisy
  pairs and keeps all receipts. With Rust compiling, an idle 300 ms negative
  control saw 0.896 other CPU seconds and was flagged. No performance
  inference uses this control. CPU pressure and bandwidth counters may be
  unavailable, and host-level interference can remain undetected.

On the locked release build the Rust runtime contract passed 13 cases.
The public study, admission and visible-index checks passed 32 cases using
two independent pytest workers. The stopped-publication replay and historical
receipt checks use external inputs. Ordinary tests do not require them.
For supplemental verification, pass the original ZIP directory and all
numbered source parts to `python study/verification.py`. Check the ID set,
part sequence and digests before consuming original bytes. The supplied
digest is an export receipt, not an independent full inventory replay.
The five provenance checks passed against the rebuilt Python extension.
