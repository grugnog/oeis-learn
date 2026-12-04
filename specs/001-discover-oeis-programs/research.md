# Research and legacy port map

Donor revision [`9e066e3`](https://github.com/grugnog/oeis-learn/tree/9e066e3198d190a3436075d93d22456ee73298ea). Each linked file is pinned to that revision. The destinations below are proposed files in the new project. Move only the named behavior and its necessary helpers. Test fixtures stay in the test tree.

## 1. Catalog and input features

| Donor file and symbols | Destination and adaptation |
|---|---|
| [`fresh/corpus.py`][corpus] · `process`, `summarize`, `inspect_bfile` | **Read its output format.** Write `crates/oeis-core/src/catalog.rs` to open the existing cache read-only. Read the revision in `snapshot.json`, enumerate `inventory.sqlite` entries and their `processed.result` JSON. Use the paired decimal `indices` and `values` for sound rows. The `indexed/manifest.json` export filters on `eligible100` and loses short, finite and table entries. [Legacy cache location][cacheconfig] |
| [`fresh/bulk.py`][bulk] · `metadata`, `indexed_terms` · [`fresh/corpus.py`][corpus] · `main_terms` | **Adapt the parsing rules** in `catalog.rs`. Keep the stated offset, exact signed integers, b-file index/value pairing and source-disagreement check. Older projections retain a window of 120 index positions. If the row has fewer than 100 pairs and reports further terms, fill from its already-cached original at `raw_path`, respecting real gaps. Use sound main-entry terms with their declared offset when they are the source. An old width/window exclusion can be resolved from an unambiguous cached original. Report genuinely missing or conflicting data separately. A truncated projection with an unavailable original cannot masquerade as a shorter independent check. |
| [`encoder/large_integer_features.py`][features] · `PRIMES`, `signed_log`, `valuation`, `features` · [`encoder/integer_chunks.py`][chunks] · `encode_chunks`, `ChunkBatch` | **Translate deterministic preparation** into `crates/oeis-core/src/features.rs`. Batch sign, size, little-endian eight-byte chunks, adjacent observed differences, residues and prime valuations. Preserve zero, length and padding separately. Use magnitude-leading bits for logs and mathematical nonnegative residues for negatives. Keep the valuation bucket as a feature. Remove the 4,096-bit input rejection and Python per-term device allocations. |
| [`encoder/integer_chunks.py`][chunks] · `GrowingPosition`, `ChunkEncoder.pool` · [`magnitude_stream.py`][magnitude] · `MagnitudeStream.forward_scalars` · [`modulo_stream.py`][modulo] · `ModuloSpectrumStream.forward_vectors` · [`difference_stream.py`][difference] · `DifferenceStream.forward_features` · [`film_fusion.py`][film] · `HierarchicalFilmFusion` | **Port the trainable layers** into `src/oeis_learn/encoder.py`. Adapt the fusion path in [`ChunkHybridEncoder.forward_from_sequences`][hybrid] and sequence encoder in [`TriStreamEncoder`][tri]. Feed batched tensors, including a learned projection of the original signed index chunks, into the sequence encoder. Allocate fresh weights. Omit the old ablation masks, shape registry, checkpoint checks and fixed-width variant. |

**Decision.** Read one cached catalog revision and select actual ordered pairs. For 100 or more terms take the first 100. For 2–99, expose `min(20, floor(k/2))` and reserve the rest. Page rows in batches and reuse prepared visible features over repeated visits. Only learned encodings expire on model updates. The old [`_batch_loss`][worker] passed values alone. Two identical lists at different offsets need distinguishable inputs. The unindexed stripped listing and the old downloadable corpus pipeline cannot supply this interface on their own.

## 2. Legal structures and the trainable writer

| Donor file and symbols | Destination and adaptation |
|---|---|
| [`language.rs`][language] · `Type`, `Expr`, `Statement`, `Program`, `parse`, `canonical_source` | **Port the typed bigint language** into `crates/oeis-core/src/language.rs`. Preserve local types, scoped counters, branches, counted loops with carried state and slot sharing. Normalize local/slot names by binding or first use for structural identity. The old codec names only `p0` through `p7` and the AST stores a `u8`. Use canonical slot ordinals consistently in the prefix state, AST and fitter. Encode slot references structurally and drop the old eight-slot policy. |
| [`decoder/bigint_grammar.py`][grammar] · `Reader.expr`, `Reader.statement`, `BodyState.allowed`, `BodyState.consume` · [`decoder/bigint_codec.py`][codec] · `VOCABULARY`, `encode_body`, `decode_body` | **Translate the legal-next rules and round trip** into `crates/oeis-core/src/grammar.rs`. Advance a typed prefix state per active candidate and return masks for the batch. The Python version reparses the prefix. Keep the token forms for structural literals such as zero and one, local references and explicit slots. Nontrivial bigint literals belong to the fitted executable. |
| [`decoder/wat_decoder.py`][writer] · `WatTransformerDecoder.forward`, `WatTransformerDecoder.prefill`, `WatTransformerDecoder.decode_step` · [`decoder/inference_cache.py`][kv] · `DecoderCache`, `create_cache`, `decode_step` | **Adapt the decoder and its batched attention cache** into `src/oeis_learn/writer.py`. Use a fresh structure vocabulary, output head and weights. Match cached and full-prefix logits. Carry prompt padding through cross-attention. Batch the mask transfer, sampling and selected token IDs across rows. |
| [`rl/sft_trainer.py`][teacher] · `teacher_forced_logits` · [`rl/token_loss.py`][loss] · `token_cross_entropy` | **Port the loss and adapt the wiring** into `src/oeis_learn/learning.py`. Predict the original structure including its end token from visible indexed terms. Mask target and prompt padding. Average over each example’s real target tokens, multiply by its reserved-term weight, then average across sampled examples. Both encoder and writer receive gradients. An identical short example must contribute less even in a batch of one. |

**Decision.** Use one resident trainable model. Switch the same parameters between inference and gradient updates. Finish the active decode batch before an optimizer step, advance one shared version, then clear encoded-prompt and attention caches. Native fits already submitted can finish. Replacing a model on disk for each update would add I/O and make version ownership harder. A dedicated inference server is deferred. The [fixed template bank][bank], [finished-program ranker][ranker], [timed batch sampling wrapper][batch] and [experiment model factory][construct] are reference-only. None supplies the new cold-start search. [PyTorch HIP semantics](https://docs.pytorch.org/docs/stable/notes/hip.html)

A CPU spot check against the pinned donor accepted all 83 successive token choices of a program containing a conditional, a state-carrying loop and an explicit constant slot. The independent source parser accepted the decoded program, with slot `p7` normalized to `p0`. A separate cache-reader check retained the actual indices `-2`, `-1` and `1` across a gap.

## 3. D3 constant fitting

These donor files live under `crates/oeis_synthesis_core/src/`. Their destination is `crates/oeis-core/src/fit/`.

| Donor file and symbols | What to port or change |
|---|---|
| [`dependence.rs`][dep] · `validate` · [`symbolic.rs`][symbolic] · `Problem::build` | **Adapt** control-dependency analysis and the symbolic bigint expression graph. Build constraints from explicit visible index/value pairs. Branch conditions and loop counts that can be evaluated for each visible index are supported, including fits inside their bodies. A slot that controls a comparison or loop bound, even through a local, is an unsupported fit in v1. Slot-free executable control flow still runs normally. |
| [`affine.rs`][affine] · `solve` · [`smt.rs`][smt] · `search` | **Port** the exact integer elimination and exact Z3 model extraction. Try the affine result first. On an underdetermined or nonlinear problem, use an interruptible solver worker and accept a provisional integer assignment. Replace fixed coefficient tiers, uniqueness searches, absolute phase deadlines and result envelopes. Distinguish unavailable/unknown from a proved inconsistency in the supplied constraints. |
| [`substitute.rs`][sub] · `substitute` · [`fit.rs`][fit] · `fit` | **Port** typed substitution and the parameter-free reparse. **Rewrite** the orchestration around visible pairs and a typed provisional result. Bypass fitting for a slot-free program. A visible fit never admits a discovery. Leave the signed-256 adapter, automatic literal abstraction, certificate solver and `fit_budget.rs` on legacy. |

**Decision.** Use the same fitter for full-visible fitting and, as an ordinary edit, for a sampled nonempty subset of visible positions. Execute a provisional assignment over **all** visible positions before scoring. An all-visible-only fitter would discard useful partial matches with slots. A slot in an unvisited branch can take an arbitrary provisional value. Freeze that value before verification. The reserved terms never choose an assignment. The legacy Python [`admit`][admit] only checks visible evidence.

## 4. Final WASM, exact comparison and search feedback

| Donor file and symbols | Destination and adaptation |
|---|---|
| [`crates/oeis_bigint_runtime/src/lib.rs`][guest] · `Arena`, `host_begin_load`, `host_load_byte`, `host_finish_load`, `host_seal`, `host_serialize` | **Port the guest bigint arena and ABI** to `crates/oeis-bigint-guest/src/lib.rs`, with its Dashu arithmetic and the operations used by the new language. Build the guest once for `wasm32-unknown-unknown` and package it with the native extension. The [old build script][build] shows the guest build step. |
| [`lowering.rs`][lower] · `lower`, `Lowered`, `ABI`, `validate_candidate` | **Port** to `crates/oeis-core/src/lowering.rs`. Keep the closed candidate module, typed instructions, allowed imports and ordered literal pool. Factor out historical loop quotas while preserving checked control conversions. The exported index and result are guest handles to big integers. |
| [`runtime.rs`][runtime] · `BigintRuntime::new`, `BigintRuntime::run`, `Limits`, `HostCalls`, `load`, `check` | **Adapt the actual executor** in `crates/oeis-core/src/runtime.rs`. Compile by module bytes, bind the supplied literal table, and use a fresh isolated store/arena per real index. Reuse the guest module and compiled candidate across positions. Return an outcome for each requested visible position, including positions after a failure. Replace the per-term clock/thread, aggregate deadline, profiling and catch-all failure that clears prior outputs. Keep deterministic fuel and a linear-memory ceiling. Keep required handle/conversion checks. [Old resource settings][rules] · [engine settings][engine] |
| [`fresh/synthesis_policy.py`][transfer] · `transfer_success` · [`evaluation/search.py`][pointwise] · `SearchSession._execute` | **Use only as references. Write** `crates/oeis-core/src/score.rs`. Check indices, output length and exact values against the fixed catalog split. The search API takes only visible pairs. The independent checker re-executes the frozen package on both halves and alone admits a result. Replace the historical fixed 100/20 positions and positional zip. |

**Decision.** Store the executable **and** its ordered literal table. Two different constants can produce the same WASM bytes because both are loaded via literal slot zero. Bind the guest ABI/rules and literal pool on every execution. Tests can use hand-calculated answers. Catalog terms are the authority in a real run. Leave the [fixed-width sandbox][checked], [prefix reward][reward], machine qualification, and the Python reference interpreter out of the production path. Fuel covers the candidate and the bigint guest. The donor compiles each new candidate module before installing guest fuel. Put that call in the checker's replaceable worker so the same supervisor can recover a blocked checker or solver. [Wasmtime fuel](https://docs.wasmtime.dev/examples-deterministic-wasm-execution.html)

## 5. Archive, progress and recovery

| Donor file and symbols | Destination and adaptation |
|---|---|
| [`discovery/program_archive.py`][archive] · `ProgramArchive.admit` · [`fresh/candidate_archive.py`][alternatives] · `retain_alternatives` | **Reference only. Write** `src/oeis_learn/state.py` for the new archive. Keep one independently verified representative per canonical structure, entry and catalog revision. Distinct structures coexist. The old program archive rebases indices and uses signed-256 terms. The alternatives helper caps retention at eight and ranks by experiment cost. |
| [`tracking/foundation_metrics.py`][atomic] · `fsync_directory`, `replace_json` · [`tracking/training_checkpoint.py`][checkpoint] · `capture_learning_state`, `restore_learning_state` | **Copy** the directory-flush helper and **adapt** the temp-file/flush/rename ordering to an immutable checkpoint bundle in `state.py`. Use learning-state capture/restore as a field reference. Commit the new archive rows and bundle pointer together. Sample elapsed time after that commit and mark the generation complete with its timed summary. [Recovery protocol](data-model.md#recovery-and-publication) |

**Decision.** Keep the best visible count per entry and insert newly verified structures in batches at the save boundary. A stored checkpoint can name a complete archive generation without copying old program bytes every hour. Recompute the solved counts by distinct entry when checking recovery. A report assembled from per-attempt receipts would reintroduce the old I/O cost. [SQLite transaction durability](https://www.sqlite.org/atomiccommit.html)

## Test cases to bring across

Port assertions and their smallest inputs through the new interfaces. Add the v1 case in the last column where the donor did not cover the behavior. Test-only programs never enter the live training archive.

| Area | Exact donor cases | v1 regression to demonstrate |
|---|---|---|
| Catalog | [`test_authoritative_metadata_and_explicit_offset`, `test_indexed_horizon_preserves_negative_offsets_signs_and_gaps`][catalogTest] · [`test_pinned_value_disagreement_is_explicit_ineligible_exclusion`][conflictTest] | Preserve gaps and negatives, include a short entry omitted by the manifest, refuse conflicting terms. |
| Encoder | [`test_chunk_boundaries_sign_zero_and_padding`, `test_full_hybrid_finite_update_and_frozen_feature_constants`][encTest] | Zero differs from padding, very large signed input survives preparation, distinct offsets reach the encoder, gradients reach both model halves. |
| Grammar and writer | [`test_control_flow_codec_matches_independent_source_parser`][langTest] · [`test_many_legal_prefix_walks_never_reach_a_grammar_dead_end`][grammarTest] · [`test_cached_logits_match_full_prefix`][cacheTest] · [`test_per_program_loss_preserves_equal_weight_padding_and_eos`][tokenTest] | Cold grammar can build a branch and a stateful loop, edits preserve types, padded batching preserves logits, and an encoder-only update invalidates old memory. Adapt the loss expectation to full/short weighting. |
| Fitting | [`exact_elimination_and_integer_feasibility`, `tainted_control_is_semantic_and_intermediate_guards_survive`][fittingTest] · [`test_prompt_is_strict_and_has_no_hidden_field`][nativeFitTest] | Fit a shared slot at signed indices, handle an unseen branch and distinguish an unsupported control-dependent fit from a wrong answer. |
| Execution and checker | [`closed_lowering_with_complete_types`, `forbidden_memory_table_start_and_privileged_imports`][abiTest] · [`test_full_product_and_signed_offset_indices`, `test_memory_limiter_is_classified_not_guessed_from_trap`][bigTest] · [`test_visible_selection_sealed_before_full_horizon_scoring`][scoreTest] | Swap literal tables under identical WASM bytes, check a 6+6 split, reject a single last-term mismatch, and keep matches after a failed visible position. |
| Archive and recovery | [`test_alternatives_structure_tradeoffs_cap_and_omission_ledger`][alternativeTest] · [`test_atomic_publication_interruptions`][recoveryTest] | Retain the distinct-structure and interrupted-publication assertions. Check both programs replay after resume and the entry counts once. Drop cap, budget and ledger assertions. |

[corpus]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/corpus.py
[bulk]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/bulk.py
[cacheconfig]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/configs/foundation/oeis_corpus.json
[features]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/large_integer_features.py
[chunks]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/integer_chunks.py
[magnitude]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/magnitude_stream.py
[modulo]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/modulo_stream.py
[difference]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/difference_stream.py
[film]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/film_fusion.py
[hybrid]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/hybrid.py
[tri]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/encoder/tri_stream_encoder.py
[worker]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/bigint_worker.py
[language]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/language.rs
[grammar]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/decoder/bigint_grammar.py
[codec]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/decoder/bigint_codec.py
[writer]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/decoder/wat_decoder.py
[kv]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/decoder/inference_cache.py
[teacher]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/rl/sft_trainer.py
[loss]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/rl/token_loss.py
[dep]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/dependence.rs
[symbolic]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/symbolic.rs
[affine]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/affine.rs
[smt]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/smt.rs
[sub]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/substitute.rs
[fit]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/fit.rs
[admit]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/synthesis/admission.py
[guest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_bigint_runtime/src/lib.rs
[build]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/docker/dev/build-synthesis.sh
[lower]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/lowering.rs
[runtime]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/runtime.rs
[rules]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/src/value.rs
[engine]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/synthesis/engine-policy.json
[checked]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_wasm_evaluator/src/sandbox.rs
[transfer]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/synthesis_policy.py
[pointwise]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/evaluation/search.py
[reward]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/rl/reward.py
[archive]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/discovery/program_archive.py
[alternatives]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/candidate_archive.py
[atomic]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/tracking/foundation_metrics.py
[checkpoint]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/tracking/training_checkpoint.py
[bank]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/fresh/template_baseline.py
[batch]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/decoder/bigint_generation.py
[ranker]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/generalization/progressive/program_search_selector.py
[construct]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/src/oeis_learn/generalization/progressive/models.py
[catalogTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_fresh_bulk.py
[conflictTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_oeis_corpus.py
[encTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_bigint_encoder.py
[langTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/contract/test_bigint_language.py
[grammarTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_bigint_grammar_feasibility.py
[fittingTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/tests/fitting.rs
[nativeFitTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/contract/test_native_fitting.py
[abiTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/crates/oeis_synthesis_core/tests/runtime_contract.rs
[bigTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/integration/test_bigint_runtime.py
[cacheTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_foundation_cache.py
[tokenTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_token_loss.py
[scoreTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_bigint_search_policy.py
[recoveryTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/integration/test_foundation_resume.py
[alternativeTest]: https://github.com/grugnog/oeis-learn/blob/9e066e3198d190a3436075d93d22456ee73298ea/tests/unit/test_synthesis_archive.py
