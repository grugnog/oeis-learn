# Local research after the G84 rehearsal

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

| Operation | Current | Prototype |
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
records, template commitment, generation and model version. The current and
proposed readers both rejected a changed loop signature, wrong winner,
conflicting loop positions, changed template digest, invalid parent score
and missing catalog entry. The index check agreed on 1,200 variations
including duplicates, descending values, malformed integers and very large
indices. A production implementation should also test interruption inside
a prompt batch and identify the failing entry even midway through a batch.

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

Only the instrumentation is integrated. The opt-in recovery study now splits
loop capture, loop restore, worker shutdown, parent validation, packing,
unpacking and PyTorch I/O. These spans nest inside the original totals.
The rehearsal retains the latest source and worker errors from its training
window and up to eight new timeout receipts. Collect these during the next
combined HIP run. No local result establishes the five-minute target.
