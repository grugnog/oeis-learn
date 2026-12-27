# Reference freeze

## Production source and comparison roles

**2026-12-27.** The operator confirmed that production is still on
Spec 007 format 6. Use its authenticated source cut, required lineage
and exact representation as the [storage reference](contracts/measurement.md#format-6-comparison).
Keep its producing revision and binaries with the source for rollback.
No Spec 008 or 009 upgrade completed. The interrupted preview provides
diagnostic observations only. The [layout sample](capacity.md#checked-positions-in-the-stopped-source)
supplies calibration data, separate from held-out acceptance.

The build below supplies the newer verification behavior, subset
importer control and matched live training reference. Its database is
never an input to production migration or the denominator for SC-002.

## Original CPU control, 2026-12-25

T001–T007 at `66e4d8e8` and the subsequent calibration recorded the
following historical fixture and pilot. The source baseline, the CI
merge wheel and the later workstation builds have distinct identities.
For new deployment comparisons use an installed release built directly
at the pinned revision, with matching guest and runtime on both sides.
A wheel from the merge or the development branch can support diagnosis.

Use main `14ddde5e363f8194d209e4d03cd57ccc47c42614`. There is no
difference in src, crates or tests at the pre-implementation branch
`ba37d86cbf3a0c1ac5e916b8d54349f68b865aea`. Both arms of that calibration
used its [Linux CPU workflow](https://github.com/grugnog/oeis-learn/actions/runs/51894913336)
wheel, `oeis_learn-0.1.0-cp312-abi3-linux_x86_64.whl`, SHA-256
`2dd81cac39b728205042ec032f3b561935a473f0759e464df6cb94e30f578d1b`.
The native module reports merge `eb138f6e397df31997d89c473fd265e55b4058fe`.
Locally the module was unpacked alongside the identical Python sources.
The guest SHA-256 is `a959c1844ab803c2f1210a4a1c6254e0aaa63ffb60d1eddd5abd6db55365a21c`.
Use rustc 1.100.1, wasm32-unknown-unknown, locked libsqlite3-sys 0.40.0,
Z3 5.4.1.0, Python 3.12.16 and Torch 2.15.0+cpu.
The Python inspection library is SQLite 3.55.0. A future candidate must
freeze its own installed wheel and revision before any comparison.

## Inputs

The Spec 009 driver comes from `b16194b3139a22e64af2e2d8f91ec440da4e59fa`.
Use the current test-only drain driver and the selected coordinator,
fixture catalog revision `pinned-fixture`, mixed 99 arrivals, seed 8181,
one fast, one solver and two check workers, CPU reference writer,
no autoscaling. Set OMP, MKL, OpenBLAS and Rayon threads to one and
PYTHONHASHSEED to 0. Use a private disk directory on the same device
for both arms. Keep the OS page cache unmanaged and start each arm in
a fresh process. Include first enqueue through final durable stop.
Measure restart separately. The routine save follows cursor 32.
Paced inputs and schedule hash to
`47581328197cf89c0e87a9d02ecab3a6dcdda45e48d49fd15f4108f8fc4963a7`.

The control yielded 99 admissions and releases, 1,098 recipients, 2,004
reuses, 823 eligible entries, three applied updates and zero pending.
Sorted verdict root `6f52ccbe473e46fd7f85db49119cafdfba317c6ba4f2c2cba286f2faa8dc4738`
and membership `3ef8d989e9255060986927aec382ac6522a4b044b4c516c4fdb8461b2c704720`
are order independent. Evidence and learner roots depend on delivery
order. Compare each against its own deterministic replay.

Fixture seed 10 is for calibration and seed 11 is held out. A 40,100-row
legacy block has 39,618 reusable and 482 pending occurrences. A 65,536-row
mixed run has 49,152 eligible, 8,192 misses and 8,192 failed fits.
Use 40 and 5,000 signed pairs for live layouts. Reserve the independent
five-event, two-generation format-6 control for correctness tests.

## Workstation

The stopped run, home and scratch share one ext4 NVMe volume with
about 851 GiB available, 124 GiB RAM and no swap in the supplied
snapshot. No local HIP run was made. Record actual GPU, ROCm build,
power mode, writer, thread and worker settings and the approved source
manifest at the workstation before matching arms. Do not infer runtime
flags from the absence of environment overrides.

## Paced reference calibration

Run `PYTHONPATH=tests python -m scripts.profile_storage "$NEW_DIRECTORY"`
against the installed wheel. Keep the private JSONL output outside
the repository. The first six pairs ran on shared Linux x86-64 storage
with nine visible CPUs. The driver SHA-256 was
`a39a7f2426145e50eaead4f0585301e00e6c7f4a61c2dfb2be5b1d94fbacf956`.
All twelve observations had the counts and stable roots above.

| Metric in seconds | Median | Geometric ratio | AB median | BA median | 5th and 95th percentile bounds |
| --- | ---: | ---: | ---: | ---: | ---: |
| End to end | 12.743 | 0.8961 | 0.9898 | 0.7825 | 0.8361 to 0.9646 |
| Coordinator CPU | 3.448 | 0.9182 | 1.0897 | 0.7777 | 0.8525 to 0.9958 |
| Whole process tree including startup and reopen | 18.879 | 0.9124 | 0.9616 | 0.8356 | 0.8375 to 0.9975 |

Use the paired estimator with 10,000 draws and seed 10. The order effect
fails calibration. One routine save and restore per arm is insufficient
for p95. Keep this as a pilot only. Retest with restricted CPU affinity
and two independent blocks per arm. The original proposal of 48 pairs
predates the longer HIP control. Follow the [sizing review](validation.md#sizing-a-new-study)
before preselecting any new count. Qualify bursts, mature cuts, timed
rates, tails and HIP individually.

## Changes since the freeze

| Date | Evidence | Scope |
| --- | --- | --- |
| 2026-12-25 | T011 at `c65c4d19` | Initial table sample used a prefix. Treat the observed values as local to that range. |
| 2026-12-26 | T079 at `24720e72` and [field coverage](capacity.md) | Indexed groups and field samples supplement page counts. Coverage limits still apply. |
| 2026-12-26 | T071–T072 at `bb619cab` and T077 at `67962793` | Disposable variety observer and isolated trials. Exact reporting remains active. |
| 2026-12-26 | T021 at `c3b9dd4b`, T022 at `536ec91b` | The 36-second paired HIP diagnostic supersedes the five-second sizing probe. Calibration remains open. |
| 2026-12-26 | `cad7e1bd` | Consecutive learner tickets can share a replay view until another publication. This reduces post-stop work only. |

Keep the original build with each result. Rebuild all comparison pins
after changing a driver, fixture, installer or shared optimization.
