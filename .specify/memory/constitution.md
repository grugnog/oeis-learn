# OEIS Learn Constitution

The project learns short WebAssembly (WASM) programs from the
OEIS catalog. Each program takes an original sequence index and returns an integer.

## Core Principles

### I. Learn program structure from the catalog

The full catalog is available for repeated passes. The number encoder and program writer must
start with fresh weights and learn together. Keep the encoder’s inputs, including exact signed
values, their size, differences between terms, remainders, and divisibility by small primes.

Generation must follow the legal next instructions of the program language. From the first pass,
search must be able to assemble arithmetic, decisions, and loops that carry values between steps.
Keep trying fresh, independently sampled programs as well as model proposals and small edits.
The writer proposes a structure with slots for unknown constants. The solver fits those constants
from visible terms. Train the writer on the structure and save the runnable program with the
constants filled in.

### II. Check exact answers at their original positions

Preserve source indices and exact integer values through fitting, execution, and comparison.
Define integer operations. Record invalid operations and resource limits as distinct outcomes.
Fix the visible split before search and keep it across visits. Use up to the first 20 terms for
search. For shorter entries, reserve a later portion up front and record its size. Generation,
fitting, scoring near misses and choosing edits must use only visible evidence.

Execute the frozen WASM and independently check each entry against **every published pair**
in its authenticated b-file at the pinned catalog revision. A program can match a long
prefix and fail later. Full agreement requires reaching the verified end of that file,
with no term-count ceiling. Use original signed indices in source order. Count consecutive
matching pairs, including visible terms. Never omit a published pair or fill gaps with
values from another source. Reuse an execution result only for the same frozen program,
index and compatible execution rules and limits.

Stop ordered verification at the first wrong value, definitive execution failure or verified
end. Record the exact match count, held-out count, first failure when known and stop reason
for each entry. Out-of-order probes can disprove agreement. They advance the consecutive
count only when all preceding pairs match. Keep a later counterexample distinct from the
first failure until earlier checks settle it.

Authenticate the complete source. A truncated projection, missing or conflicting file,
unreadable term or interrupted check leaves coverage unresolved. When the catalog supplies
no b-file, report agreement with the main entry separately as limited evidence.

Refresh the monitor regularly during training, by default once a minute. Show totals,
changes and rates for distinct currently qualified entries in the inclusive bands 20–99,
100–999, 1,000–9,999, 10,000–99,999 and 100,000 or more matched terms. Count each entry
once regardless of how many programs qualify. Show work in progress separately, including
pending checks and terms checked during the interval. Keep partial and below-20 results in
the audit report. Crossing a reporting boundary never ends verification or earns credit.

Save the catalog revision and source identity, entry, checked positions, frozen program and
execution rules, and qualification policy so an independent replay can reproduce the result.
Keep historical evidence and checkpoints replayable under their original policies. Before
counting an older result under a new policy, establish complete coverage under that policy.
Resume from an authenticated compatible prefix when possible. A check stopped at the former
cap still needs proof of the source end. Report historical and current counts separately.
Report the finite agreement observed. Claims of a general proof or mathematical novelty require
separate evidence.

### III. Give training examples the weight their evidence supports

Training examples and verified donors must match the entire authenticated b-file, including
at least 20 consecutive published pairs and at least one held-out position. Determine this
independently for each program and entry. A mismatch, limited source or pending check earns
no verified credit. Give a short exact continuation less weight than a long one.
Report partial matches and keep their programs available as candidates for
correction. Their eligibility for edits, priority and fitted constants must depend only on
visible evidence. Held-out values, failure positions and match bands belong to independent
qualification and reporting.

For an imperfect attempt, record which visible positions match, including those after the first
mistake. Scale numerical error to the size of each target and cap each term’s influence. Retain
candidates that succeed on different positions. A program that finds two rare nonzero terms can
deserve another edit even when returning zero matches the other eighteen.

### IV. Spend workstation time on discovery

Batch proposals across entries and overlap generation with CPU fitting and verification. Keep
frequent CPU work in Rust, especially legal-instruction checks, constant fitting, execution,
and comparison. Reuse prepared data and batch transfers and disk writes.

Learning and generation must exchange updates in memory. Start with one shared trainable model.
A dedicated inference engine is an option if it can receive live updates and enforce the same
program rules. Each proposal must use one consistent version of the encoder and writer.
Recompute model-dependent cached results when the weights change.

### V. Contain failures and resume from a complete save

Bound each execution attempt’s time, work and memory. A stalled or failed worker must be
recoverable. Distinguish resource exhaustion and interruption from an incorrect answer.
Preserve the verified prefix, remaining checks and execution allowances across saves.
An exhausted allowance leaves unfinished work resumable and cannot certify a source end.

A run must start or resume with one action. Keep ordinary updates in memory. Save roughly hourly
and on a clean stop. Save the encoder and writer weights, optimizer state, random and data-order
state, search progress, and the discoveries used for training as one recovery point. Keep the
previous complete save until its replacement is durable. Repeating work after an interruption
must count each discovery only once.

## Evidence for a simplified program

Retain the original program, its fitted constants, the replacement and the rules and policy
that produced it. A simplification justified for one binding applies only to that binding.
A reusable rewrite must preserve meaning across its permitted bindings or establish its
preconditions again after each fit. Always qualify the selected executable independently
against published catalog pairs. Only those pairs contribute to a qualification band.

Ordinary training qualifies the simplified executable directly. Record unchecked pairs
separately from fresh comparisons and exact reuse of prior evidence. An unchecked pair
supplies no evidence of agreement or improvement. Qualification alone cannot detect every
regression or recover an original that would have qualified. Keep the
[decision and rollback](../../specs/007-optimize-discovery-throughput/deferred-comparison.md#post-profile-policy)
with the evidence for the change.

When testing simplification changes, compare every changed pair of bound programs over
the full comparison window under the same execution rules and limits. Include all published
b-file positions, however long the file. Supplemental probes earn no credit. Reject a changed
integer, changed invalid-operation behavior or loss of a returned value. Keep the original
on rejection or inconclusive evidence. Record recovery of a value from resource exhaustion
as an improvement only when observed.

Require rule review, regression tests, seeded differential tests and full comparisons on
representative and held-back programs for new or changed rules. Do not rely on an
unchecked comparison to justify a binding. Changes affecting behavior invalidate trust.
On contrary evidence, restore full checking, disable the suspect rules, fall back to
originals and identify and requalify affected discoveries. Preserve earlier results and
checkpoints under the policies that produced them.

## Review of search policies

Keep an independent random source of legal programs. Evaluate changes to proposal selection
against the existing policy with comparable discovery time and fitting work. Report both the
variety of programs explored and the distinct verified entries gained. Preserve reproducible
inputs for investigating a changed result.

## Governance

This draft starts the new project’s version history. The maintainer adopts a version explicitly
and records its ratification date here. Propose amendments with the reason and any effect on
existing discoveries or saved runs. Review each feature specification against these principles
and identify how historical evidence and checkpoints can be replayed. Use a major version for
incompatible changes to principles, a minor version for compatible additions, and a patch for
clarifications. The previous project’s
rules remain available in the [legacy constitution](https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/.specify/memory/constitution.md).

**Version**: 4.0.0-draft.1 | **Ratified**: Pending | **Last Amended**: 2026-12-24
