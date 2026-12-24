# Cutover inventory

Nothing is retired yet. Each owner below must record the replacement revision,
evidence, affected settings and rollback revision at T144. Use f722d1cf for
the stopped format-6 control. Never downgrade an upgraded directory in place.

| Old responsibility | Replacement owner | Regression required before removal |
| --- | --- | --- |
| Rust matching.rs FORMAT 2, EXAMINE, layout rotations, Python matching.py and reserved recipient slots | T027–031, T037 universal projection and complete sets | Disjoint rare layouts, collisions, partial cache, origin miss, thousand survivors |
| workers.py, native_workers.py, handoffs.py, Rust workers/ restricted dispatch, pressure drops, callback and size limits | T038–046 joint work and publisher, T061–066 streams | Durable handoff, stale lease, ordered crash recovery, slow-drain and restart |
| Rust catalog.rs QUALIFICATION_CAP, score.rs windows, comparison.rs, Python qualification.py repeated indices and stop logic | T054–063 full-source verifier | Pre-offset files, interrupted gaps, long controls, late paired difference |
| tested.py, Rust tested_cache.rs and shared_execution.rs versioned caches | T025, T037, T062 identity and lifetime | Changed rules, collisions, independent admissions and bounded spill |
| state.py format 6, archive_reader.py, compact.py, evidence.py, training_snapshot.py, Rust training_seal.rs and retained projections | T072–083 migration, current supports and review | Restore stopped save, changed split, sibling support, replay prior copy |
| Python rewrite helpers, Rust simplify rules and conditional normalization | T088–097 selected rules and evidence | Original preservation, refit, full changed pair, revocation |
| donors.rs, attribution.py, novelty.py, retained.py, run.py transfer and edit defaults | T103–130 shared rankings and reviewed policy | Explanation parity, model epoch, parent lineage, bootstrap and resume |
| Old bands in listing, monitor, attribution, qualification, profile readers, CLI cross-target flags and launcher settings | T064–066, T128–129, T147 | Historical/current separation, signed intervals, configuration and profile restore |
| collect.py and study/ including inputs, panels, stopped fixture, sources, replay, workloads, oracle challengers, timing and test drivers | T149–150 keep reproducing revisions and sanitized results only | No dependencies on private data or external comparison engines in runtime or CI |

Keep the three device writers, CPU, auto and fixed counts, full monitoring,
profile-hip and opt-in rewrite comparison. Check consumer meaning before
deleting numerical matches in encoder features, residue fitting or catalog
projections. A projection limit is safe only if full verification bypasses it.
