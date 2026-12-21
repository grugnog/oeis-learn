# Upstream algorithms in the Spec 004 simplifier study

These notices cover the [typed simplifier](crates/oeis-core/src/simplify)
and the [isolated CPU experiment](specs/004-harden-discovery/experiments/simplifier).
The project implements its own typed rules, cost checks and safety tests.
The Python distribution includes this notice and the upstream license texts
in its distribution metadata.
The links identify algorithm sources and tools, with each license applying to
its respective upstream material. No Binaryen C++ implementation was copied
into the Rust normalizer. The production crate links neither Binaryen nor egg.

## Binaryen

Copyright WebAssembly Community Group participants, years per source below.
[Binaryen version 120](https://github.com/WebAssembly/binaryen/tree/690576cda63d59ae0cfc3906e1146a7a4278db43)
is licensed under [Apache-2.0](licenses/Binaryen-Apache-2.0.txt)
([upstream license](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/LICENSE)).
The CPU experiment invokes the separately installed `wasm-opt` CLI from
Debian binaryen 120-4. It neither bundles that executable nor uses optimized
modules for execution. Its [diagnostic runner](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/experiments/simplifier/binary.py)
tests the following passes independently.

| Pass and source | Year | Connection to the study |
|---|---:|---|
| [DeadCodeElimination](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/DeadCodeElimination.cpp) | 2016 | Diagnostic comparison with existing liveness pruning |
| [Vacuum](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/Vacuum.cpp) | 2016 | Empty statements and side-effect preservation |
| [SimplifyLocals](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/SimplifyLocals.cpp) | 2015 | Adjacent single-use sinking, copy propagation and invalidation |
| [RedundantSetElimination](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/RedundantSetElimination.cpp) | 2017 | Known initial values and redundant assignments |
| [CoalesceLocals](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/CoalesceLocals.cpp) | 2016 | Interference and local sharing, diagnostic only |
| [Precompute](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/Precompute.cpp) | 2016 | Constant propagation and meeting facts at joins, inspiration for typed control and range proofs |
| [CodeFolding](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/CodeFolding.cpp) | 2017 | Identical branch tails, isolated prototype only |
| [LocalCSE](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/LocalCSE.cpp) | 2017 | Repeated subexpressions and cost of an explicit temporary, diagnostic only |
| [ReorderLocals](https://github.com/WebAssembly/binaryen/blob/690576cda63d59ae0cfc3906e1146a7a4278db43/src/passes/ReorderLocals.cpp) | 2016 | Index ordering, diagnostic only |

The [wasm-opt Rust bindings 0.133.0](https://github.com/brson/wasm-opt-rs/tree/bc0b26f307732ec02cf4e542f1d00b9932de0f39/components/wasm-opt)
by the wasm-opt-rs contributors were consulted for the pass interface. They
are available under [MIT](licenses/wasm-opt-rs-MIT.txt) or
[Apache-2.0](licenses/wasm-opt-rs-Apache-2.0.txt). The bindings are not linked.

## egg

Copyright 2019 Max Willsey. [egg 0.11.0](https://github.com/egraphs-good/egg/tree/fb6167957beb5dd7c784121459e08ebd1ccb1a00)
is an [MIT-licensed](licenses/egg-MIT.txt) dependency of the **experiment only**.
The [prototype](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/experiments/simplifier/src/equal.rs)
uses egg's [e-graph and rebuilding](https://github.com/egraphs-good/egg/blob/fb6167957beb5dd7c784121459e08ebd1ccb1a00/src/egraph.rs),
[equality saturation runner](https://github.com/egraphs-good/egg/blob/fb6167957beb5dd7c784121459e08ebd1ccb1a00/src/run.rs),
[e-class analysis](https://github.com/egraphs-good/egg/blob/fb6167957beb5dd7c784121459e08ebd1ccb1a00/src/language.rs),
[conditional rewrites](https://github.com/egraphs-good/egg/blob/fb6167957beb5dd7c784121459e08ebd1ccb1a00/src/rewrite.rs)
and [minimum-cost extraction](https://github.com/egraphs-good/egg/blob/fb6167957beb5dd7c784121459e08ebd1ccb1a00/src/extract.rs).
See Willsey, Nandi, Wang, Flatt, Tatlock and Panchekha,
[egg: Fast and Extensible Equality Saturation](https://doi.org/10.1145/3434304), POPL 2021.
Keep the MIT notice with copies or substantial portions of egg.

The direct matcher uses elementary integer cancellation, associativity and
distributivity. The experiment motivated looking across a bounded number
of terms. The direct rules, interval transfer functions, guards for evaluation
errors, slot provenance and writer cost were written here. They do not implement
egg's graph algorithms. The repository's existing liveness, default-value and
empty-control rules predate this study.

## Optional Spec 007 cache trial

The `cache-trial` Cargo feature uses the Apache-2.0
[lmdb and lmdb-sys 0.8 bindings](https://github.com/danburkert/lmdb-rs)
([license](licenses/Binaryen-Apache-2.0.txt)). The bundled
[LMDB library](https://www.openldap.org/software/repo.html) is
copyright 2011–2017 Howard Chu, Symas Corp. The
[OpenLDAP Public License and notice](licenses/LMDB-OpenLDAP-2.8.txt)
apply. The default build excludes these dependencies.
