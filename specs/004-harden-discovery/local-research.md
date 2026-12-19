# Local research after the G84 rehearsal

- [Recovery](#what-could-shorten-recovery) benefited most from grouping prompt
  reads and reusing validation of identical lists of indices.
- [Encoder sensitivity](encoder-sensitivity.md) supports retaining all four
  main inputs. The [generation tests](#can-occasional-masking-improve-coverage)
  explored why masking sometimes changed fitting success. Keep training
  and generation unchanged.

## What could shorten recovery?

**Prioritize batched prompt reads and bounded reuse of checked index lists.**
The two changes address different parts of the 9 min 34 s HIP restart.
The earlier measurements put 169.6 s in search restoration and left 163.9 s
between archive activation and novelty attachment. Loop restoration and
recovery worker shutdown shared the latter interval. The first save spent
182.4 s capturing state. On CPU, loop verification dominated both the gap
and capture. The workstation breakdown still needs measurement.

### Evidence from a disposable checkpoint

The test used 4,096 G52 structures and assignments with their original
20-term prompts, synthetic perfect parent scores, 1,024 synthetic loop
winners and 100,000 template digests. The loop records covered 3,098,624
checked positions in three lengths. The ordinary SQLite writer published
a format-6 checkpoint. All comparison runs opened that checkpoint read-only.
The G84 model export has no complete G85 database or parent graph.

The table gives median seconds over four runs per variant. The two paths
used the same CPU environment with a four-CPU quota. Other local checks
were active. These are directional measurements. Capture was timed separately
from restart. The individual medians need not sum to the total.

| Operation | Before integration | Prototype |
| --- | ---: | ---: |
| Visible parent restoration | 2.297 | 0.980 |
| Loop restoration | 3.096 | 0.646 |
| Recovery worker shutdown | 0.0034 | 0.0021 |
| Novelty membership check | 0.537 | 0.190 |
| Total opening time, before training | 6.396 | 2.161 |
| Capture loop records on save | 2.676 | 1.179 |

The prototype made 64 prompt requests of 64 entries each, kept parent
validation in order, and reused the result of checking strictly increasing
indices for up to 16 **exactly equal** lists. The cache was local to one
restore or capture. Each audit still passed its digest, prompt and eligibility
checks. The novelty test reused the constant part of the existing SHA-256
input for canonical template keys, falling back to the original encoding
otherwise. The checkpoint's membership commitment stayed identical.

Two additional variants used the compact direct reader for groups of 64
loop audits. With the same prompt and novelty changes, direct reads alone
took 2.794 s for loop restoration. Adding list reuse brought that to
1.299 s. The ordinary reader with list reuse was simpler and faster here.

Every one of the 16 runs matched the same signature for ordered winners,
statistics, future draws and RNG state, parent records, pending work, loop
records, template commitment, generation and model version. The baseline and
prototype readers both rejected a changed loop signature, wrong winner,
conflicting loop positions, changed template digest, invalid parent score
and missing catalog entry. The index check agreed on 1,200 variations
including duplicates, descending values, malformed integers and very large
indices. The integrated tests now cover cancellation inside a prompt batch
and a missing entry after 30 successful reads.

### How representative is the repetition?

Only three distinct index lists occur on the synthetic fixture. For an
independent estimate, the 15 G52 program archives contain 775,367 qualified
representatives. Of these, 120,524 loop representatives have 233 distinct
recorded index lengths and digests. In export order a 16-entry cache would
hit on 107,062 loop records and cover 313,226,848 of 339,059,286 positions
(92.4%). A 64-entry cache would cover 99.1%. Export order can differ from
startup order. Use the digests only to estimate repetition. Check the entire
list for equality before reusing a result in the reader.

### What about checkpoint decoding?

On the local checkpoint, unpacking the visible parents took 114 ms versus
49 ms for the weights-only PyTorch load. Those steps shared a 105.8 s
interval in the HIP report. Parent blocks occupied 1.22 GB there. The
4,096 perfect parents in this fixture compress unusually well.

An isolated test placed the 120,524 exported loop structures and audit IDs
in checkpoint records with synthetic signature strings and empty queue
positions. With the existing 512-row compression format, all three alternating
pairs round-tripped exactly using the weights-only loader. Median load and
decode fell from 1.82 s to 0.43 s. Size fell from 57.85 MB to 22.09 MB.
Median serialization rose from 0.54 s to 0.71 s. This smaller opportunity
adds a compatibility cost. Defer a format change until the workstation
timings identify the expensive part of loading.

### Workstation follow-up

T208 and T209 integrated all three optimizations without changing the checkpoint
format. Four further CPU openings matched the original signature on the same
fixture. Median opening time was 2.452 s, including 0.971 s for visible parents,
0.755 s for loops and 0.195 s for novelty. Median loop capture took 0.975 s.
The six corruptions above still failed. These measurements were taken separately
from the original four-arm experiment under different system load.

The opt-in recovery study splits
loop capture, loop restore, worker shutdown, parent validation, packing,
unpacking and PyTorch I/O. These spans nest inside the original totals.
The rehearsal retains the latest source and worker errors from its training
windows and up to eight new timeout receipts per window. The
[combined HIP run](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#short-post-g84-rehearsal) includes all these
measurements. No local result establishes the five-minute target.

## Which inputs should the model keep?

**Keep all four groups for training.** In the [paired G52 and G84 tests](encoder-sensitivity.md)
the frozen G84 model received 122,358 known token prefixes from 5,066 G52 programs.
Replacing one input group with the same group from a donor changed the next
token prediction and lowered accuracy in every case below. These averages
cover three donor pairings. The inputs overlap mathematically, so individual
losses cannot be added.

| Exchanged input | Top token changed | Accuracy loss, percentage points |
| --- | ---: | ---: |
| Exact byte tokens | 18.7% | 11.8 |
| Prime residue phases | 18.3% | 10.9 |
| Prime exponents | 14.9% | 8.8 |
| Signed log magnitude | 10.1% | 5.0 |

### Can occasional masking improve coverage?

Some mixed policies covered more familiar examples while increasing solver
demand. Success means one distinct sequence with at least one program matching all its
available terms. Each policy got four proposals per ID. The first comparison
uses a shared shuffled order and the intact solver allowance of 584 calls on
panel 1 and 553 on panel 2. All fast fits count. Proposals still needing a
solver after that panel's limit get no credit. Gained and lost IDs are relative
to intact. The final column relaxes the call cap for the same proposals.

| Sampling policy | Full IDs / 496 | Panel 1 / 252 | Panel 2 / 244 | Gained / lost | Calls requested | Full IDs uncapped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All intact | 231 | 116 | 115 | 0 / 0 | 1,137 | 231 |
| Mask residues for one draw | 232 | 114 | 118 | 13 / 12 | 1,229 | 236 |
| Mask residues for second seed | 247 | 129 | 118 | 31 / 15 | 1,289 | 255 |
| Mask residues for first seed | 244 | 121 | 123 | 33 / 20 | 1,315 | 249 |
| Mask residues for both seeds | 221 | 115 | 106 | 40 / 50 | 1,467 | 234 |
| Favor parameters for one draw | 241 | 121 | 120 | 16 / 6 | 1,293 | 247 |
| Favor parameters for second seed | 236 | 122 | 114 | 17 / 12 | 1,451 | 253 |
| Favor parameters for first seed | 230 | 114 | 116 | 16 / 17 | 1,447 | 242 |
| Favor parameters for both seeds | 221 | 113 | 108 | 27 / 37 | 1,761 | 254 |

The second-seed residue mix had fewer successful draws than intact (551
versus 637) but reached ten more quadratic and six more other IDs. Both
directions of this mix beat intact across all 256 shuffled service orders.
This advantage depends on the proposals selected. One fixed rotation masking
one draw per ID reached only 232 IDs in the first order.

### How does the budget change the result?

The three views in `OEIS-004-local-study.html` use the same 2,048
proposals per policy. The first view above limits solver calls. Without
that cap the policy can spend every requested call. A third view limits
each panel to the intact run's measured solver time, 40.151 and 14.405 s
respectively. The time simulation stops a panel's solver queue at the
first request that cannot fit, credits no partial work and keeps fast fits.

The table gives median IDs and the 5th–95th percentile across 256 common
queue orders for each cap. The other columns use the first order. Solver
seconds sum worker service across both panels, including accepted timeouts.
The remaining allowance can be substantial if the next job is expensive.

| Policy | Call cap IDs | Call cap s | Uncapped s | Time cap IDs | Time cap first order IDs | Calls | Solver s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Intact | 231 (231–231) | 54.56 | 54.56 | 231 (231–231) | 231 | 1,137 | 54.56 |
| Mask one draw | 234 (231–236) | 23.16 | 25.03 | 236 (236–236) | 236 | 1,229 | 25.03 |
| Mask second seed | 249 (245–252) | 22.15 | 24.71 | 255 (255–255) | 255 | 1,289 | 24.71 |
| Mask first seed | 242 (238–246) | 56.59 | 62.07 | 238 (228–245) | 236 | 1,020 | 25.22 |
| Mask both seeds | 223 (218–228) | 28.91 | 32.22 | 234 (234–234) | 234 | 1,467 | 32.22 |
| Favor parameters on one draw | 242 (239–246) | 24.58 | 28.98 | 245 (243–247) | 244 | 1,233 | 27.92 |
| Favor parameters on second seed | 242 (236–246) | 27.92 | 35.97 | 248 (243–251) | 243 | 1,280 | 31.67 |
| Favor parameters on first seed | 233 (229–238) | 54.57 | 61.22 | 234 (227–239) | 230 | 1,129 | 54.16 |
| Favor parameters on both seeds | 226 (217–233) | 28.63 | 42.64 | 239 (229–246) | 232 | 1,412 | 35.06 |

For example, favoring parameters on every draw covered 254 IDs uncapped,
221 at equal calls and 232 under the time limit in the first order.
All three results describe the same proposals. A single 30 s timeout
dominates the intact time allowance. These comparisons cannot establish
end-to-end throughput or justify a production sampling change.

### How sensitive is the choice of draws?

An additional check varied the changed draws per ID **and** the common
service order 256 times. Both interventions used the same draw choices and
solver priorities. The figures are medians, with the 5th and 95th
percentiles of distinct coverage in parentheses. All policies still spend
1,137 calls. These ranges describe scheduling and selection on the same
measured proposals. They cannot quantify uncertainty on unseen sequences.

| Changed draws per ID | Mask residues | Calls requested | Favor parameters | Calls requested |
| --- | ---: | ---: | ---: | ---: |
| One of four | 243 (237–249) | 1,220 | 236 (230–241) | 1,294 |
| Two of four | 244 (239–251) | 1,303 | 236 (229–243) | 1,451 |
| Three of four | 239 (231–246) | 1,384 | 233 (226–241) | 1,604.5 |

Changing one draw instead of two gave similar median coverage for masking
(243 versus 244), with solver demand rising 7.3% and 14.6% respectively.
The result for a single fixed rotation was much lower. The exploratory
suggestion in the interactive report to try 25% masking remains untested
on independent examples. **Use these results for sensitivity analysis
only.** No retraining or HIP test was needed.

### Methods and limits

- The [original 100-term comparison](encoder-sensitivity.md#earlier-100-term-screen-on-512-ids)
  describes panel selection and shared seeds. The one-draw schedule rotates
  the four slots evenly within each panel and family in hash order. The
  evidence archive `OEIS-004-local-evidence.zip` includes per-proposal
  results and both analyses. Queue seeds were 4052201–4052456. The second
  analysis permuted slots per ID with seeds 6412701–6412956.
- Each 256-ID panel had 128 quadratic tails and 128 without a polynomial fit
  through degree four over the last twelve visible terms. The model and fitter
  saw only the first 20 terms. Each of two seeds per panel generated one
  16-token and one 32-token proposal. Published terms beyond the prompt could
  have appeared during training. These are coverage tests on familiar IDs.
- Masking zeroes the residue channels only while generating. The control kept
  the inputs intact and added 4 to the logit for a new parameter. On a separate
  25-ID pilot this came closest among eight tested offsets to masked parameter
  use (69 versus 95 per 100). Across 2,048 proposals per condition, 1,462
  intact, 1,998 masked and 1,894 boosted programs used parameters. This
  control does not isolate the causal effect of residues.
- The G84 model digest matched before and after sampling. All 4,096 earlier
  intact and masked programs reproduced exactly. All three conditions used
  fresh native fits in separate worker pools. Compared with the prior run,
  41 fits had changed assignments and 12 changed outcome. Every comparison
  here uses the fresh fits.
- Worker wall time for the capped comparisons was 54.56 s intact, 22.15 s
  for second-seed masking and 56.59 s for first-seed masking. The one 30 s
  timeout on A013726 appears in the intact and first-seed policies. Excluding
  it gives 24.56, 22.15 and 26.59 s. The timing comparison is sensitive to a
  single job. These sums exclude generation and full-term checks.
- The 6,144 proposals yielded 2,587 fits, including 2,165 distinct combinations
  of ID, program and assignment. Each ran with 16M fuel per input until the
  first failure or reference end. No 100-term match failed later. Of the 512
  IDs, 25 had complete supplied terms and 471 more were reconstructed from
  historical programs or extrapolation and matched the exact file SHA-256 in
  the [pinned OEIS catalog](https://github.com/oeis/oeisdata/tree/57bbd254e161585873f56950ff19ba6dc4aeb66c).
  Those 496 references contain 2,204,132 terms. The remaining 16 had only
  historical program evidence for the full range. Their work still consumes
  budget, but they cannot contribute to primary coverage. OEIS data are from
  the OEIS Foundation under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
