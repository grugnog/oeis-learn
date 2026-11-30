# OEIS Learn Constitution

**Draft for maintainer review.** The project learns short WebAssembly (WASM) programs from the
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
Define integer operations and record a failure if an operation is invalid or exceeds a limit.
Fix each entry’s split before searching and keep it across visits. Where available, use the first
20 terms for search and reserve the next 80 for the full check. For shorter entries, reserve
a later portion up front and record its size. The independent checker compares the program’s
answers directly to the reserved catalog values. Generation, fitting, scoring near misses, and
choosing edits must use only visible terms.

A verified program must run in its final WASM form and reproduce every visible and reserved
term exactly. Save the catalog revision, entry, checked positions, runnable program, and execution
rules so the result can be checked again. Report the finite agreement observed. Claims of a
general proof or mathematical novelty require separate evidence.

### III. Give training examples the weight their evidence supports

An exact match on a short reserved continuation earns less training weight than a full check.
Record the number of later terms matched. Only programs that pass an independent check may
enter training as examples. For every other candidate, only its performance on visible terms
may guide further search.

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

Bound each candidate’s execution time, work, and memory. A stalled or failed worker must be
recoverable, and its outcome recorded separately from an incorrect integer answer.

A run must start or resume with one action. Keep ordinary updates in memory. Save roughly hourly
and on a clean stop. Save the encoder and writer weights, optimizer state, random and data-order
state, search progress, and the discoveries used for training as one recovery point. Keep the
previous complete save until its replacement is durable. Repeating work after an interruption
must count each discovery only once.

## First-version scope

Reuse or adapt the catalog reader, encoder design, syntax-guided token selector, constant
solver, WASM runner, and independent checker. Build the writer and learning loop afresh.
Legacy weights, synthetic training sequences, supplied solutions, hand-written program
patterns, and the old campaign schedules, approval gates, and budget ledgers are out of scope.

## Measurement and review

Measure distinct, previously unsolved entries passing the full check per elapsed workstation-hour.
Include preparation, search, fitting, checking, training, weight updates, and I/O. Report cumulative
coverage, shorter exact checks, and solutions whose answers depend on a decision or loop.
Support speed claims with measurements on the target workstation. The reference machine is the
Ryzen AI Max+ 395 with 128 GB of shared memory.

The first milestone compares a search–train–search cycle with continued sampling of legal programs
from the same starting set of unsolved entries and with the same total time. Specs, plans, and
reviews must identify the principles a change affects. Test changes to exact arithmetic, hidden
terms, program acceptance, in-memory updates, or recovery against those contracts.

## Governance

This draft starts the new project’s version history. The maintainer adopts a version explicitly
and records its ratification date here. Propose amendments with the reason and any effect on
existing discoveries or saved runs. Use a major version for incompatible changes to principles,
a minor version for compatible additions, and a patch for clarifications. The previous project’s
rules remain available in the [legacy constitution](https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/.specify/memory/constitution.md).

**Version**: 1.0.0-draft.1 | **Ratified**: Pending | **Last Amended**: 2026-11-29
