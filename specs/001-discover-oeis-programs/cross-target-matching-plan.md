# Find other OEIS sequences a generated program matches

**Proposed option** `oeis-learn run --cross-target-matching`, off by default.

A program fitted for entry A can miss A and still reproduce entry B. Look up its actual outputs among the catalog's visible prompts. When every visible pair agrees for B, send the same frozen executable to B's ordinary checker. A successful check trains on B's visible prompt and the canonical program structure. Gauthier and Urban used discoveries for targets other than the one under search in their OEIS synthesis work. [Learning Program Synthesis for Integer Sequences from Scratch, section 5](https://arxiv.org/pdf/2202.11908#page=5)

## Implementation order

### 1. Index exact visible pairs once per catalog revision

Stream the existing catalog reader's visible projection in Rust. Each usable ID contributes its complete visible prompt, including short entries. Group by the exact ordered vector of signed original **indices** (its layout). Hash the canonical length-prefixed signed integer **values** with SHA-256 and index `(layout_id, value_digest, OEIS ID)`. Keep every ID sharing a key. Re-read each candidate recipient's visible prompt and compare every original index and value before scheduling a check. Reserved values, reserved counts and audit results stay out of the index. [Catalog split and reader](../../crates/oeis-core/src/catalog.rs)

Build one derived SQLite file under writable run state. Write to a temporary file, record the catalog revision and split/index format, then atomically publish a complete index. Use a streaming scan that releases pages and shares parsing/error rules with the reader. Workers open the same file read-only. Count invalid catalog rows and distinguish retryable read failures from completed coverage. Interrupting a build leaves it rebuildable on resume. Reuse a compatible complete file and rebuild a stale one. The source catalog remains read-only.

### 2. Reuse the outputs the visible worker already computed

Extend the native visible batch at the point where it has the lowered executable and all indexed outputs. First probe the source layout for every grounded candidate with a complete vector of integer answers, even if its values missed the source. Two entries with the same values at different original indices need different probes. In a second implementation slice, sample one additional distinct layout per 64 grounded candidates, using a reproducible choice across catalog layouts. Reuse answers at shared indices and execute only missing indices under the existing WASM limits. A failure rules out layouts requiring that position. Record the fraction of IDs covered by the layouts actually probed. Both slices preserve negative indices and gaps. [Visible worker binding](../../crates/oeis-core/src/binding.rs) · [Runtime](../../crates/oeis-core/src/runtime.rs)

Return a compact list of matching recipients. Today `visible_batch(perfect_only=True)` returns an executable only for a perfect source score. Also return the package for a confirmed off-target hit. Bound common-prefix work with an indexed seek and a rotating, cursor-based start among tied recipients. As initial limits, examine up to 16 IDs and submit at most four off-target checks per source candidate across its probes. Count truncation.

Give the existing check workers a bounded optional queue, initially eight jobs outstanding across the run. When both kinds of work stay ready, serve one optional job after eight ordinary checks. Idle workers can drain the queue. Count excess work skipped at capacity. This gives hits a chance to finish while reserving most check capacity for ordinary discovery.

### 3. Verify and count the recipient independently

Exclude the source ID. Choose recipients using visible evidence and the cursor-based ordering. Keep the originating cursor, proposal source, structure with slots, fitted assignment, WASM, literal table and execution rules together. Any cached outputs must distinguish literal bindings, rules and indices. The compiled-module cache can still share identical WASM. Each recipient gets its own visible prompt.

Apply the ordinary visible score and parent update to each recipient using the outputs already compared. At admission, skip a recipient/structure pair that already has an archived representative. Deduplicate pending checks by recipient, canonical structure **and** frozen binding so two assignments can compete. Each remaining recipient gets its own `audit_batch`/`score::admit` job on its original visible and reserved indices. A pass goes through `Run.verified` and `Archive.accept` for that recipient. A reserved mismatch supplies no signal to retrieval or edit selection. A matched recipient does not launch another lookup for the same job. [Admission and binding validation](../../crates/oeis-core/src/score.rs) · [Worker dispatch](../../src/oeis_learn/workers.py)

### 4. Preserve proposal accounting and pending work

Allocate a unique work cursor to every recipient check. Today `Run.ordinal` also supplies the lifetime submission total. Split work-cursor allocation from generated-proposal counting, initializing both totals from the old ordinal on upgrade. An off-target audit consumes a work cursor only. On the recipient's archived solution, tag the original producer and its actual parent contributors, and give cross-target matching the “found the target” role. Take the recipient's earlier-progress snapshot before applying the visible hit. Carry the route forward if a later mutation or model completion consumes that recipient parent. Count probes, exact visible hits, audits scheduled and completed, suppressed work and alternative structures. Report original-prompt 20/20 matches separately. [Strategy tagging plan](strategy-tagging-plan.md#what-a-tag-means)

Capture pending recipient jobs and counters in the normal generation. On restore validate the recipient prompt and revision, frozen structure/assignment/package, routing tag and cursor bounds before requeueing. Finish queued audits even if new probes are switched off. The immutable catalog index is derived data. Rebuilding it must leave the selected archive generation, training examples and counts intact. [Recovery contract](data-model.md#recovery-and-publication)

## CPU acceptance

- Generate a grounded program that misses its source yet exactly solves a second full entry. Include a third entry with the same 20 visible pairs and a different reserved term. Both visible matches produce the same search feedback. Only the passing recipient trains, contributes one first full solve and replays on CPU.
- Exercise a short entry, wide signed integers, negative starts, different offsets and gapped indices. Include identical values at different indices, a forced hash collision and an execution failure at a required index. Use a second-layout case that really needs another index evaluated.
- Run two packages with the same WASM and different literals. Keep distinct verified structures for a recipient, deduplicate repeat admissions and exercise an all-zero prefix with more matching IDs than the fan-out limit. Check direct admissions still make progress when optional checks are saturated.
- Interrupt index construction, resume from an older checkpoint, and stop with two recipient checks from one source in flight. Verify unique cursors, unchanged generated-proposal totals, attribution and replay. Repeat after worker replacement and generation fallback. Extend the existing [catalog](../../crates/oeis-core/tests/catalog.rs), [discovery](../../tests/test_discovery.py) and [recovery](../../tests/test_recovery.py) tests.

## Continuous-run readout

Enable matching on the continuing main state after CPU acceptance. Record the index build's time, size, indexed IDs and layout coverage. Show same-layout probes reusing outputs, extra indices executed, other-target visible hits, recipient audits completed and checks skipped at capacity. Break down distinct first full IDs by generator and route, and show later solves that inherited a matched parent. Inspect a representative recipient's tags and replay its program from a completed save. [Continuous-run review](plan.md#review-the-continuous-run)
