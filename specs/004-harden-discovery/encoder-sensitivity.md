# What do the G52 and G84 encoders use?

[Study 11](spec.md#discovery-reporting-and-learning) · [G52 qualification pilot](results.md#g52-cpu-run) · [Full-term follow-up](local-research.md#can-occasional-masking-improve-coverage)

**Both frozen models use exact byte tokens, modular residues, prime
exponents and magnitude.** First and second differences also matter.
The two models give similar results on the same prompts. Keep these inputs
and ordinary proposal generation unchanged. Masking here measures sensitivity.
None of the experiments trained a model with features removed.

The evidence comes from `OEIS-G52-encoder-inputs.pdf`,
`OEIS-G84-rehearsal.pdf`, their feature tables and the paired pilot and
subgroup records in `OEIS-G84-rehearsal-evidence.zip`. These tests used the
[same run and catalog](spec.md#evidence-and-dependencies) at model versions
11,770,606 and 12,840,297. The G84 model was exported before the private
training window.

## Fixed target predictions

The panel used the shortest qualified G52 training representative per ID,
breaking ties by audit ID. Of 5,086 IDs, 13 lacked a usable catalog projection and
seven had short prompts. This leaves **5,066 twenty-term prompts and
122,358 target positions**. At every position the writer receives the
saved target prefix. The test used its most likely next token before grammar
filtering, sampling and fitting. It averaged positions within a program and
then weighted each ID equally. Intact agreement with the saved target was
88.82% at G52 and 88.40% at G84.

- **Swap** replaces one feature group with a donor's values, holding the
  other groups and the target prefix fixed. Three shuffles with seeds
  4052198–4052200 cyclically assigned donors in batches of up to 64. Both
  checkpoints used the same assignments. Single primes used only the first.
- **Mask** zeros the representation where it enters the encoder or omits
  position. This differs from presenting the number zero. Equal-length
  prompts share positions, so exchanging positions would provide no test.
- **Changed** is the percentage of top predictions differing from intact.
  **Loss** is the drop in accuracy against the target in percentage points
  for a swap. A dash means the intervention was unavailable. Effects
  overlap and cannot be summed.

| Input | G52 swap changed % | G84 swap changed % | G52 loss | G84 loss | G52 mask changed % | G84 mask changed % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact bytes together | 19.32 | 18.74 | 12.72 | 11.76 | 15.94 | 15.84 |
| Prime residue phases | 18.74 | 18.31 | 11.45 | 10.87 | 20.21 | 20.78 |
| Prime exponents | 14.78 | 14.89 | 8.87 | 8.76 | 14.28 | 14.38 |
| Signed log magnitude | 10.11 | 10.14 | 5.31 | 4.95 | 10.19 | 10.04 |
| Signed log differences | 18.92 | 18.39 | 12.83 | 11.77 | 20.02 | 18.88 |
| Prime residue phases and exponents | 21.83 | 21.75 | 14.39 | 14.04 | 22.38 | 22.69 |
| Exact bytes with signs and bit lengths | 20.83 | 20.51 | 13.86 | 13.34 | 27.78 | 25.05 |
| Index bytes | 5.81 | 5.76 | 3.42 | 3.20 | 9.74 | 9.66 |
| Value bytes | 13.38 | 12.72 | 7.89 | 6.82 | 9.85 | 9.25 |
| First-difference bytes | 14.52 | 14.04 | 8.92 | 8.09 | 10.25 | 9.93 |
| Signs | 2.75 | 2.71 | 1.09 | 0.95 | 11.53 | 11.63 |
| Bit lengths | 7.39 | 7.85 | 3.43 | 3.61 | 21.59 | 19.64 |
| Signed log first difference | 16.73 | 16.90 | 10.30 | 9.91 | 23.64 | 23.42 |
| Signed log second difference | 24.73 | 24.71 | 17.73 | 16.89 | 23.71 | 23.08 |
| Magnitude with signs and bit lengths | 14.30 | 14.11 | 8.30 | 7.96 | 24.92 | 22.33 |
| First-difference bytes and both log differences | 24.52 | 23.99 | 17.29 | 16.08 | 22.25 | 21.02 |
| Index bit length | 0.38 | 0.37 | 0.04 | 0.02 | 6.54 | 6.72 |
| Value bit length | 4.09 | 4.31 | 1.35 | 1.41 | 14.40 | 13.50 |
| First difference bit length | 4.56 | 5.14 | 1.90 | 2.17 | 12.48 | 11.66 |
| Index sign | 0.65 | 0.63 | 0.12 | 0.06 | 5.42 | 5.64 |
| Value sign | 0.84 | 0.90 | 0.20 | 0.24 | 3.16 | 3.38 |
| First difference sign | 2.05 | 2.04 | 0.90 | 0.81 | 7.70 | 7.67 |
| Residue phase, primes 3 to 19 | 14.25 | 13.68 | 8.12 | 7.34 | 11.89 | 11.21 |
| Residue phase, primes 23 to 59 | 15.61 | 15.14 | 8.99 | 8.29 | 13.39 | 12.90 |
| Prime exponent, primes 3 to 19 | 12.50 | 12.70 | 6.93 | 6.84 | 11.17 | 11.26 |
| Prime exponent, primes 23 to 59 | 5.98 | 5.97 | 2.51 | 2.30 | 3.66 | 3.69 |
| Residue phase and exponent, primes 3 to 19 | 17.25 | 17.18 | 10.61 | 10.30 | 15.30 | 14.89 |
| Residue phase and exponent, primes 23 to 59 | 16.34 | 15.81 | 9.60 | 8.86 | 13.66 | 13.30 |
| All sequence features | 34.32 | 34.46 | 25.42 | 24.98 | — | — |
| Sequence position | — | — | — | — | 28.50 | 30.22 |

The exact bytes represent index, value and first difference. Exchanging
their bytes while preserving signs and sizes still changed almost one
prediction in five. Most prompts start at zero or one. The small changes
for index sign and length give little evidence about negative or unusual
offsets.

Zeroing bit lengths changed almost three times as many G52 predictions as
exchanging them. Conversely, exchanging the second difference alone had
a larger effect than exchanging both differences. A zero mask can yield
an unfamiliar input and a donor can break algebraic relationships. A large
effect can therefore reflect the perturbation itself.

### Individual primes

The [encoder](../../src/oeis_learn/encoder.py) represents residues as sine
and cosine pairs and divisibility as exponents capped at 32, with zero
mapped to the cap. The low group has seven primes and the high group nine.
The larger primes still affect predictions through their residues even
though their exponents change less often. The table gives the percent of
top tokens changed when exchanging one prime on one path.

| Prime | G52 residue | G84 residue | G52 exponent | G84 exponent |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 4.62 | 4.56 | 6.25 | 6.55 |
| 5 | 5.55 | 5.39 | 5.69 | 5.64 |
| 7 | 6.22 | 6.02 | 4.42 | 4.31 |
| 11 | 5.91 | 5.68 | 3.20 | 3.29 |
| 13 | 6.04 | 6.01 | 3.13 | 3.44 |
| 17 | 6.00 | 5.90 | 2.84 | 2.97 |
| 19 | 5.74 | 5.63 | 3.61 | 3.67 |
| 23 | 5.39 | 5.24 | 1.55 | 1.68 |
| 29 | 4.92 | 4.88 | 1.54 | 1.52 |
| 31 | 5.42 | 5.21 | 1.79 | 1.91 |
| 37 | 5.59 | 5.54 | 1.38 | 1.56 |
| 41 | 5.72 | 5.42 | 1.46 | 1.41 |
| 43 | 4.40 | 4.46 | 1.02 | 1.12 |
| 47 | 6.54 | 6.22 | 1.10 | 1.01 |
| 53 | 5.35 | 5.04 | 0.80 | 0.89 |
| 59 | 5.54 | 5.49 | 0.94 | 0.93 |

### How the G84 results vary by target

Each pair of columns partitions the same panel separately. Polynomial
means degree zero through two over the final 12 visible terms. Parameters
and loops describe the archived target. Values are mean percentages of
changed top tokens across the three donor assignments.

| Swapped input | Polynomial (1,721) | Other (3,345) | Parameters (2,920) | None (2,146) | Loops (2,823) | None (2,243) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact bytes together | 14.0 | 21.2 | 15.6 | 23.0 | 20.3 | 16.7 |
| Prime residue phases | 14.9 | 20.0 | 14.4 | 23.6 | 19.3 | 17.0 |
| Prime exponents | 13.5 | 15.6 | 12.7 | 17.8 | 13.8 | 16.2 |
| Signed log magnitude | 8.2 | 11.1 | 7.9 | 13.2 | 10.9 | 9.2 |
| Signed log differences | 23.2 | 15.9 | 18.7 | 17.9 | 14.3 | 23.6 |

For example, changing the log differences affected 23.2% of predictions
on polynomial tails versus 15.9% elsewhere. The direction reversed for
exact bytes. The groups differ in many respects, so these comparisons
cannot attribute a causal effect to target structure.

## Generating programs on 25 known IDs

The earlier [G52 panel and family intervals](results.md#paired-family-comparisons)
use the same prompts, schedules and authenticated sources as this G84
repeat. Rechecking all 450 G52 target and condition combinations reproduced
their scores. Each condition has 25 IDs, two seeds (4052 and 4053) and
two draws per seed (16 and 32 tokens), giving 100 draws. There were 1,800
attempts per checkpoint. The fitter always used the intact prompt.

**Slots** counts proposals containing fitted parameters. **Qualified** counts
draws passing independent catalog qualification. **Tokens** counts correct
next tokens out of 534 on fixed targets. The G84 ID column gives distinct
solved IDs out of 25 on each seed. G52 used 10M fuel and G84 used 16M.
Compare interventions within a checkpoint. The fuel change confounds a
comparison of solution counts between checkpoints.

| Mask | G52 slots | G52 qualified | G52 tokens | G84 IDs by seed | G84 slots | G84 qualified | G84 tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intact | 21 | 19 | 385 | 8 / 7 | 25 | 20 | 386 |
| Index bytes | 30 | 16 | 363 | 12 / 6 | 36 | 25 | 371 |
| Value bytes | 26 | 21 | 387 | 8 / 7 | 24 | 21 | 385 |
| First-difference bytes | 21 | 12 | 372 | 7 / 6 | 23 | 17 | 378 |
| Signs | 35 | 18 | 367 | 8 / 11 | 47 | 25 | 369 |
| Bit lengths | 12 | 4 | 363 | 5 / 2 | 21 | 7 | 362 |
| Magnitude | 42 | 20 | 377 | 10 / 12 | 42 | 30 | 364 |
| Log differences | 30 | 10 | 356 | 4 / 3 | 30 | 8 | 357 |
| Residue phases | 87 | 48 | 331 | 18 / 15 | 95 | 52 | 328 |
| Prime exponents | 42 | 23 | 345 | 10 / 10 | 57 | 25 | 349 |
| Position | 93 | 32 | 296 | 15 / 14 | 92 | 44 | 274 |
| All bytes | 24 | 16 | 352 | 6 / 5 | 29 | 19 | 361 |
| Signs and lengths | 18 | 8 | 359 | 2 / 2 | 29 | 4 | 356 |
| Bytes, signs and lengths | 28 | 11 | 352 | 5 / 5 | 42 | 11 | 334 |
| Magnitude, signs and lengths | 38 | 5 | 339 | 6 / 4 | 53 | 12 | 350 |
| Delta bytes and log differences | 20 | 4 | 364 | 3 / 5 | 25 | 9 | 367 |
| Residues and exponents | 96 | 47 | 317 | 15 / 14 | 96 | 48 | 309 |
| Index bytes and position | 95 | 40 | 293 | 15 / 13 | 95 | 42 | 270 |

All 48 G52 and 52 G84 qualifying residue-masked draws used parameters.
At G84 the mask increased these successes while reducing target agreement
from 386 to 328 tokens. A fitter can solve a different proposal even when
the writer assigns less probability to the archived one. The four familiar
polynomial families fall short of the six-family minimum. This pilot
motivated a control that favors parameters with all inputs intact.

## Earlier 100-term screen on 512 IDs

These separate, previously represented IDs had at least 100 projected
terms. Half of each 256-ID panel had quadratic tails and half had no
polynomial fit through degree four on the last 12 visible terms. Each
stratum was ordered by the SHA-256 of `extra/residues/004/` plus ID.
The first 128 per stratum used seeds 4052 and 4053. The next 128 used
4054 and 4055 after the first panel was examined. Fitting saw 20 terms.
The next 80 were withheld from fitting but may have appeared in training.

| Residue mask | Panel 1 IDs | Panel 2 IDs | Distinct IDs / 512 | Draws matching 100 / 2,048 | Solver requests |
| --- | ---: | ---: | ---: | ---: | ---: |
| None | 117 | 119 | 236 | 652 | 1,137 |
| Both seeds | 123 | 116 | 239 | 567 | 1,467 |
| Second seed | 132 | 128 | 260 | 605 | 1,289 |
| First seed | 125 | 131 | 256 | 614 | 1,315 |

The second-seed mix gained 14 IDs and lost five on panel 2. Overall it
requested 13.4% more solver calls than intact. One timeout counted as
failure. The four policies share 4,096 underlying draws. These prefix
counts precede the [fresh fits and full-term checks](local-research.md#methods-and-limits)
on 496 independently verified references. They are separate observations.

## What the evidence supports

The sensitivity question has an answer for these frozen checkpoints.
The experiments leave the value of removing a feature **after retraining**
unknown. That would require matched training from initialization, comparable
compute and fitting budgets, independent families and held-out prediction
loss alongside qualified IDs. The observed generation differences alone
do not justify a change to training or inference. No such experiment is
required for this feature.

For context, [Dropout](https://jmlr.org/papers/v15/srivastava14a.html)
and [ModDrop](https://doi.org/10.1109/TPAMI.2015.2461544) study training
regularization. [Monte Carlo dropout](https://proceedings.mlr.press/v48/gal16.html)
studies uncertainty in models trained with dropout. [Hooker et al.](https://arxiv.org/abs/1806.10758)
discuss evaluating feature importance by removing inputs and retraining.
None establishes that masking a deterministic arithmetic feature improves
OEIS discovery.
