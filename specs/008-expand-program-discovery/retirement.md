# Cutover inventory

The [acceptance review](results.md#selection-and-trade-offs) records the
decision for each objective. The [final research checkout](https://github.com/grugnog/oeis-learn/tree/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery)
contains the collector, study drivers, temporary controls and original
instructions. Check out the particular build in each receipt to reproduce
a comparison. Script changes after a receipt can alter the population or
the timing controls. Use private inputs identified by the digests in
[measurements](measurements.md) and [results](results.md). No private
catalog, save, weights or profile data are required to run the shipped tests.

## Decisions

| Area | Retained and removed paths | Where to check | Historical control |
|---|---|---|---|
| Candidate discovery | Use signed visible ranges for all fitted programs, regardless of origin. Retire restricted layout sampling, rotations, fanout limits, fallback scanning and secondary dispatch. | `test_visible_index`, `test_universal_evaluation`, `test_worker_replay` | `f722d1cf`, `d96e5498` and [range comparisons](comparisons.md) |
| Lookups and proofs | Keep exact program execution with shared answers. Reject dense and Roaring postings, database joins, separate direct cutovers and conditional arithmetic for production. The [research oracle](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/crates/oeis-core/tests/visible_exclusion.rs) remains in history. The independent evaluator and signed, fuel, trap and alias regressions run against the selected engine. | `qualification.rs`, `test_shared_execution`, `test_tested_cache` | `7626ce9a`, `d96e5498`, [arithmetic limits](proofs.md) |
| Scheduling | Use one Rust worker pool and transactional publication. Remove optional admissions, recipient reservations, hit drops, alternate staging, cache and schedule experiments. Keep lease expiry, ordering, spill and actual storage failure handling. Parked items own durable pins without consuming runnable capacity. | `test_obligations`, `test_evaluation_recovery`, `test_worker_recovery` | `65c3299a`, `077135d5`, `4bbe9840` and `245386b0` |
| Verification and weight | Read original pairs to a terminal result, with independent eligibility, reuse and explicit repair. Retire capped windows, duplicate evidence and checked-index lists. Sparse probes can diagnose failure but cannot grant credit for a gap. | `test_extended_qualification`, `test_tiered_qualification`, `test_verification_receipts` | `d96e5498`, `585b2246` |
| Persistence | Keep paired recovery, compact proofs and model scoring by generation. Remove the predecessor writer, live readers, active bit ranking and cold archive commands. Retain a one-way importer and opt-in review. | `test_migration`, `test_paired_recovery`, `test_review_recovery`, `test_retirement` | `f722d1cf`, `a06bf2f9` |
| Simplification | Keep typed v6 and a full comparison when needed. Retire redundant dispatch and unsuccessful candidate rules. Preserve the actual bound original, the resource distinction and independent evidence. | `simplification.rs`, `test_comparison_rates`, `test_rewrite_failures` | `dc4c6981`, [paired results](rewrites.md) |
| Retrieval | Ship structure, encoder, writer and combined queries. Retain the incumbent eligible donor for live edits. Remove alternative live shortlists, reranking and adaptation controls. | `test_related`, `test_archive_transfer` | `f6b0645a`, [retrieval](related-evidence.md) |
| Fitting and proposal allocation | Keep fast fitting then Z3 with unchanged subset retries and proposal mix. Remove the extra fitter, adaptive floors, redirection, coordinated chains and policy selectors. | `fitting.rs`, `test_search`, `test_random_proposals`, `test_proposal_receipts` | `f6b0645a`, [policy evidence](policy-evidence.md) |
| Operation | Keep CPU and HIP, three device writers, automatic and fixed sizing, opt-in comparison diagnostics, monitoring and detailed profiling. Remove matching flags, temporary HIP wrappers, private exporters and study dependencies. | `test_status`, `test_progress_monitor`, `test_profile_runtime`, `test_trace_hip`, `test_installed_guest` | `25c1f2ab`, `077135d5` and `4bbe9840` |

The Python test names above denote files under `tests/`. Rust checks live
under `crates/oeis-core/tests/`.

## Deliberate format boundaries

* The format-6 importer checks the recorded band, cap, frozen execution
  policy, source and membership. A formerly capped match cannot establish
  the end of an extended source. Preserve the original archive and binary
  for historical replay. For rollback resume a separate copy with its
  producing build. Use `f722d1cf` for the baseline fixture. Never downgrade
  a new directory in place.
* The monitor and portable profile reader can display historical receipts
  and keep periods separate. They never run the old matcher. Direct and
  other-entry counters in solver buckets still identify distinct outcomes
  of one evaluation. Review reservations belong to opt-in maintenance.
* Immutable policy bytes in saved novelty keys, historical retry receipts
  and RNG state identify earlier decisions. Replacing these bytes would
  change duplicate detection or invent an unrecorded seed. They enable
  no alternate search behavior. Current model releases still authenticate
  the saved policy before continuing.
* The temporary comparisons are archived with their producing source.
  The discovery worker cannot select a losing arm. No additional run is
  required to choose optional defaults. Sustained yield and the long-run
  rate of disk growth remain operational questions.
