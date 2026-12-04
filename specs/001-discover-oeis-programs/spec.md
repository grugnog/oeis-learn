# Feature Specification — Discover OEIS programs

**Feature branch** `001-discover-oeis-programs`

**Created** 2026-11-29

**Status** Draft

## User Scenarios & Testing

### User Story 1 — Discover a program from catalog terms (P1)

A researcher starts with the cached OEIS catalog and fresh model weights. The system
generates a program from an entry’s visible terms and fills in its unknown constants.
The program takes an original catalog index and returns an integer. A program that passes
the exact check becomes a replayable result and a training example.

**Independent test** Start with an empty archive and check a candidate for an entry with a
nonzero starting index. Compare the final executable’s answers with the indexed catalog terms.

1. Given at least 100 terms, when the program matches the first 20 and all 80 reserved
   terms exactly, record a full discovery. A single wrong reserved answer disqualifies it.
2. Given a shorter entry, when the program passes its entire fixed check, record how many
   terms were reserved and give the example less weight than a full discovery.
3. If ordinary search later finds a different program structure for the same entry and it
   passes the same check, both solutions can be replayed. The entry counts as solved once.

### User Story 2 — Learn from discoveries during search (P2)

The researcher can revisit the entire catalog over multiple passes. The encoder and writer
learn together from verified discoveries. Search can also build on promising partial matches.

**Independent test** Use a verified discovery in a learning update, then generate another
proposal during the same run with the updated model.

1. If the first verified program simply returns its index, that example alone can update the
   encoder and writer. A verified structure keeps any constant slots in its training target.
   Its saved executable carries the fitted values.
2. On a mostly zero entry, a candidate that gets rare nonzero terms right remains eligible
   for edits even if it missed an earlier position. An independent check that rejects the
   candidate has no effect on its edit priority.

### User Story 3 — See progress and resume work (P3)

The researcher can see how many terms and entries the run has solved and resume the run
after a stop. Ordinary proposals, checks, and learning updates stay in memory between saves.

**Independent test** Stop after a complete save, resume with one action, and check the
recovered discoveries and counts before continuing search.

1. An interrupted save leaves the previous complete recovery point usable.
2. Revisiting a saved solution, including after a restart, leaves it with one archive
   record and counts its entry once. A saved program can be checked on its own.
3. If an hour passes or the researcher stops the run before its first solve, resuming restores
   the initial model, catalog position, unfinished search and best visible matches.

### Edge Cases

- With fewer than two terms there is no independent continuation. Such an entry cannot yield
  a verified example. Preserve negative or nonzero starting indices and large signed integers.
- A stalled native solver or checker, including one stuck compiling WASM before guest execution,
  can be replaced while other candidates proceed. Record a worker failure separately from a
  wrong integer or exhausted guest fuel or memory.
- A slow but progressing stage can finish. An unavailable image digest or a different code
  hash alone does not prevent resuming a compatible save.
- Opening a save made with an unsupported format reports the incompatibility and preserves
  the saved discoveries. Recovery can use the previous complete save when a supported
  generation's bundle is missing or demonstrably corrupt.

## Requirements

### Functional Requirements

- **FR-001** Learn from the available OEIS catalog on one workstation, with repeated visits
  allowed. Start the encoder and writer with fresh weights. Keep the encoder’s exact signed
  values, size, differences, remainders, and divisibility by small primes.
- **FR-002** Generate legal arithmetic, decisions, and loops that carry state. Mix independent
  draws, learned proposals, and small edits. The solver fits unknown constants from visible terms.
- **FR-003** Fix the split before search and keep it across visits and restarts. Use the first
  20 terms for search and the next 80 for the full check. Only visible terms may guide proposals,
  fitting, edits, model inputs, or near-miss scoring. The checker sends verified examples
  to learning. A reserved rejection supplies no feedback to search.
- **FR-004** Independently execute the final WASM at the original indices. Only exact agreement
  on all visible terms and a nonempty reserved continuation qualifies a training example. Give
  shorter exact checks less training weight.
- **FR-005** Track which visible positions match, including after the first error. Scale each
  miss to its target’s size, use a nonzero scale at zero, and cap each term’s influence.
  Prefer more exact visible matches, then lower mean capped error. Keep the current parent
  on a tie and retain other parents that cover positions it misses.
- **FR-006** Batch proposals across entries while earlier programs are fitted and checked. Reuse
  prepared data and batch writes. Begin with one shared model. Apply learning updates in memory.
  Each proposal uses one version of the encoder, writer, and model-dependent cached results.
- **FR-007** Start or resume with one action. Save roughly hourly and on a clean stop, including
  before the first learning update. Retain the previous recovery point until the new one is durable.
- **FR-008** For each entry and catalog revision, retain the structurally different solutions
  found during ordinary search that pass the independent check. Reuse the record when the
  same solution is rediscovered.
- **FR-009** Use WASM fuel to stop runaway execution and a sandbox memory ceiling to contain
  allocations. Add a timeout or other operational limit only for a concrete failure that
  existing safeguards cannot contain, such as a worker stuck in a native call. Ordinary search,
  fitting, validation, and training have no default wall-clock deadlines or run budgets.
- **FR-010** For run provenance, record the code revision and image digest when available,
  once per run and again if either changes on resume. Rechecking an accepted program and
  resuming learning from a complete save are the reproducibility requirements.

### Key Entities

- **Catalog entry** — OEIS ID, revision, indexed terms, and fixed split.
- **Discovery** — entry and catalog revision, generated structure, executable with fitted
  constants, original visible and reserved positions checked, execution rules, and full or
  short result. The referenced catalog revision supplies the exact values for replay.
- **Recovery point** — encoder and writer weights, optimizer, random state and data order,
  search progress (including each entry’s best term count), and verified discoveries,
  including alternative structures and the examples used for training.

## Success Criteria

### Measurable Outcomes

**SC-001** Use ordinary search and verification results to show these cumulative counts during
one run and after resuming.

| Measure | Counting rule |
|---|---|
| Visible terms matched | For each entry, count the most visible positions matched exactly by any one runnable candidate. Sum those best counts across entries. |
| Reserved terms verified | Sum the reserved positions for entries that passed their entire independent check, once per entry. |
| Sequences solved | Count distinct OEIS IDs with a verified executable. Show full and short checks separately. |

**SC-002** After the first verified example, the run can complete a search–train–search cycle
and use the updated model for new proposals. Report new full solves per elapsed workstation-hour,
including preparation, generation, fitting, checking, training, updates, and I/O. After a clean
stop and resume, the denominator includes the final save's I/O once and excludes downtime.

**SC-003** Every reported full discovery replays with 100 exact answers. A restart recovers the
last complete save in one action, with zero duplicate discoveries.

## Assumptions

- Reuse or adapt the legacy catalog reader, encoder design, syntax-guided selector, solver,
  WASM runner, and checker. Port only code called by a current feature and its necessary
  dependencies. Bring over a test or fixture only if it exercises a v1 requirement through
  the new code.
  Leave unused paths, helpers, and fixtures on the legacy branch. The constitution places
  frequently repeated CPU work in Rust. [Project constitution](../../.specify/memory/constitution.md)
- For 2–99 terms, the proposed default is to show the first half, rounded down and capped at 20,
  and reserve the rest. A 12-term entry therefore uses six to search and six to check.
- Conjecture detection, proof, and novelty assessment are deferred. This release keeps the
  finite evidence produced by ordinary discovery.
- Comparative runs, benchmark infrastructure, per-attempt provenance manifests, and
  bit-for-bit reproduction of a training run are outside this release. Independent random
  draws are part of ordinary search. Older weights, synthetic demonstrations, supplied program
  patterns, and the old budget machinery stay out of scope. An optional dedicated inference
  engine must support the same legal instructions and live weight updates on the single GPU.
