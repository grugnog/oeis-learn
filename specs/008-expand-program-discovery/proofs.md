# Conditional arithmetic exclusions

These are archived experiments. Reproduce each run at its recorded revision.
The [driver inventory](retirement.md) identifies the final research checkout.

The [research checkout](https://github.com/grugnog/oeis-learn/tree/245386b04a1d011b78bbe9e54faa7c2d012cf84d) contains both the arithmetic
producer and the independent checker used by the commands below. The
last [test-only version](https://github.com/grugnog/oeis-learn/tree/f52c0b4b1f2f5342b75ecb7fb5872c0ff03bcdc5/crates/oeis-core/tests/support)
also contains the relocated producer. Current coverage lives in
[qualification tests](../../crates/oeis-core/tests/qualification.rs).

**Archived experiment.** The claim for one selected binding and
one required visible pair (i, y) of another recipient is that **if** the
pinned guest returns an integer at i, the integer differs from y. A witness
never says whether the guest returns. Origin scoring, verification, fitting,
every positive match and any unsupported case still require normal execution.
A stale, ambiguous, unreviewed or revoked witness has no authority.

## Allowlist and argument

The evidence key includes the entire selected binding under the
[identity codec](../../crates/oeis-core/src/identity.rs). Check the exact
structure, assignment, guest, ABI, limits and regenerated module with its
ordered literal pool. The argument concerns `oeis-wasm-lowering/v1` in
[lowering.rs](../../crates/oeis-core/src/lowering.rs), the bundled
[bigint guest](../../crates/oeis-bigint-guest/src/lib.rs) and
`oeis-wasmtime-51/v1`. Require fresh review on any semantic change.
Bind each certificate to the revision, fixed prompt identity, required
index, policy version and one divisor m in {2, 3, 5, 7}. Recheck the set
of origins at use. Never infer a claim for an omitted position.

1. Initially each bigint local denotes zero via `from_i64`. WASM control
   locals start at zero. Reduce the exact signed index and each literal
   modulo m into [0, m). Only bigint stores and the active counter phase
   may lose precision. All control bounds remain exact.
2. The guest uses immutable integer handles. For any returning execution,
   a local read denotes the most recent value. Addition, subtraction and
   multiplication commute with reduction. A conversion from an exact
   nonnegative control literal or local to bigint preserves the integer.
   Apply stores in source order, including aliases and repeated updates.
   The full ordered instruction sequence is in the bound ground program.
3. Outside a loop, an exact control may be a control literal, a control
   local, an in-range conversion of the index or a bigint literal, or an
   increment of an exact control below 2,147,483,647. Compute the trip
   count once **before** clearing the counter. Reject negative, out-of-range
   and inexact bounds. The lowered unsigned comparison visits counters
   0 through count minus one. The final increment cannot wrap. The counter
   exits at the full count even when the body never ran.
4. Each loop body is an unconditional list of bigint stores using the
   arithmetic in step 2. No changes to control inputs are permitted. The
   counter may be read through conversion to bigint, so its residue is
   sufficient for body arithmetic. Fix the input, binding, divisor, loop
   site and body throughout a jump. The ordered local vector includes each
   bigint residue, unchanged controls and the counter phase. Under these
   assumptions equal vectors give identical next vectors. In particular
   equal accumulators alone do not justify a jump.
5. Each loop witness records its ordinal, exact trip count, initial and
   final locals and optionally a prefix length p and positive period d.
   Replay p steps and the next d steps in order. Their endpoint vectors
   must agree, including phase. Induction on full periods leaves just
   (count − p) mod d more updates after the prefix. Restore the exact
   terminal counter before processing subsequent statements. A loop with
   no jump requires direct replay. An exhausted proof budget falls back.
6. The same expression induction applies to the return. A differing
   residue of y proves a contradiction at this position only. Equal
   residues leave the question open. No branch, equality, sign, overflow,
   trap or resource outcome is decided from a residue.

Unsupported operations include conditionals and eager selects, nested
loops, writes to control locals inside a loop and bigint-dependent control
other than the exact conversions above. Refuse unsupported bodies even
with zero trips. Safety also requires a trusted visible prompt and the
full origin set. Certificate mismatches, parser or lowering changes, and
incomplete evidence all require ordinary execution.

The [test checker](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/crates/oeis-core/tests/support/exclusion.rs)
shares the parser and frozen identity check. It replays witnesses with
arbitrary-precision integers and direct iteration, independent of the
producer's arithmetic helpers and cycle search. No proof policy has been
authorized for a live matcher or reusable verdict.

## Offline review panel

Run from the repository root with the locked CPU environment. Use a private
output directory. PACKED is the checked output of
[probe_inputs.py](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/probe_inputs.py), EXPORT the generation 29 export.
Capture the executable of the test target, including its native solver
library path. Only run the comparison in an isolated slot.

```bash
D=specs/008-expand-program-discovery/study
cargo test --release --locked -p oeis-core --test visible_exclusion
cargo test --release --locked -p oeis-core --test visible_exclusion \
  --no-run --message-format=json > "$PRIVATE/test-build.jsonl"
BIN=$(python -c 'import json,sys
print(next(r["executable"] for r in map(json.loads,sys.stdin)
           if r.get("executable") and r["target"]["name"]=="visible_exclusion"))' \
  < "$PRIVATE/test-build.jsonl")
python "$D/proofs.py" prepare "$EXPORT" "$PACKED" "$PRIVATE/loops.json"
python "$D/proofs.py" validate "$PRIVATE/loops.json" "$BIN" > "$PRIVATE/checked.json"
python "$D/proofs.py" compare "$PRIVATE/loops.json" "$BIN" \
  "$PRIVATE/checked.json" "$PRIVATE/times"
```

Seven release tests passed. For the signed differential, four programs,
seven assignments, nineteen inputs, fifteen targets and four moduli gave
31,920 decisions, including invalid conversions. More tests covered signed
wide inputs and repeated slots, sequential writes, count zero and the
control maximum, stale artifacts, wrong origins and tampered certificates.
The exploratory proof search admits at most 16,384 ground source bytes,
64 locals, 4,096 distinct states per loop and 65,536 direct body steps
plus stores across loops. These limits only decline a proof.

The [driver](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/crates/oeis-core/tests/support/proofs.rs) replays the first 64 distinct loop bindings
in the [historical exploration order](measurements.md#cpu-probes-and-controls).
Every arm begins in a fresh process and checks all 1,280 visible origin
pairs. Each demands the same 92 endpoint probes per binding. Only the
24 endpoints between 10,000 and the signed control maximum are candidates
for either filter. Each has one visible requirement in this export. Compute
exclusions before seeing the endpoints. The simple control checks whether
nonnegativity or evenness is invariant under every store. The candidate
tries 2, 3, 5, 7 in order and serializes each successful certificate.
The validation pass also checks every certificate independently and runs
each endpoint directly. The study compares ordered retained outcomes
and omitted positions against validation by digest.

| Method | Probes run | Wrong returns avoided | 16M exhaustions avoided | Of these, wrong returns at 64M | Still unknown at 64M |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 5,888 | 0 | 0 | 0 | 0 |
| Nonnegative or even | 5,846 | 3 | 39 | 2 | 37 |
| Conditional residues | 5,650 | 26 | 212 | 27 | 185 |

At 16 million fuel the direct pass returned 2,959 integers, 1,195 invalid
operations and 1,734 exhaustions. Retrying all exhaustions at 64 million
returned 297 integers and left 1,437 unresolved. No observed return
contradicted a rejection. All 238 certificates passed independent replay,
involving 215 cycle jumps and 1,328,215 bytes of uncompressed JSON. The
185 still-unknown exclusions have mathematical witnesses only. No
agreement, eligibility or first failure follows from them. The narrower
allowlist and full witnesses here differ from the planning prototype.

All four orders and four retries reproduced their observable outcomes.
The seeds 8, 19, 31, 53 label deterministic repetitions, alternating
direct/simple/proof with the reverse order. One test thread per process.
Every triplet exceeded the replay driver's background CPU threshold in
at least one arm. Observed other CPU was 0.005–0.206 seconds per arm
with zero reported throttling. CPU pressure and memory traffic counters
were unavailable. The diagnostic costs below include process startup,
compilation of guest programs, origin calls and serialization. The
offline checker and high-fuel retries ran separately. CPU sums driver
and child process time. Show medians and ranges over the eight runs.

| Method | CPU seconds | Elapsed seconds |
| --- | ---: | ---: |
| Direct | 5.724 (5.532–6.749) | 5.745 (5.542–6.757) |
| Nonnegative or even | 5.635 (5.294–6.147) | 5.656 (5.297–6.155) |
| Conditional residues | 5.289 (4.992–5.762) | 5.311 (4.998–5.784) |

**Decision.** Retain ordinary execution. No timing pair qualified for
selection, the panel is exploratory, and independent review and joint
evaluation evidence remain outstanding. Do not cache or publish these
proofs. The study import and both temporary drivers can retire with
the other comparisons after their reproducing revision is preserved.

* Input SHA-256 `e9706094e37d9f5ea812e659c5ea2b2891e52ec1610a79f1503ff7d2e8ac4bbd`
* Test binary SHA-256 `39dd8374c78ac0a38f14db2f59d10a6377a3cbc161d2583c8cb2130c4fa484d5`
* Paired study `93ccd5e628edd4790fb8333e6834853437193eb3667e8cbeddb419d66b76b9c9`
