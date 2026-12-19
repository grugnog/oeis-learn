# Data model — Device-resident grammar

[Plan](plan.md) · [Research](research.md) · [Validation](quickstart.md)

## Proposal batch

One invocation of the sampler takes an ordered group of prompts, encoded memory
and padding, one budget per prompt and one joint encoder/writer version. The initial
candidate handles 1–64 real rows with budgets 4–128. The reference handles existing
settings outside that envelope. Assign each row a stable original index. The catalog
entry, prompt, budget, output and page position stay associated with that index.
The ordered active indices are a projection into these rows, with the same entries
at the same model positions as the reference. Existing coordinator read-ahead can
put several pages in a group. It releases the same pages in FIFO order.
[Coordinator](../../src/oeis_learn/run.py#L1230)

## Device state

Use fixed-capacity integer and Boolean tensors on the compute device. `B` is the
number of original rows and `T` is the supported maximum of 128 choices per row.
Use native token IDs and validate the complete 37-entry vocabulary before using the
tables. Keep the tables and all device state out of the parameter and checkpoint
schemas. [Vocabulary and prefix](../../crates/oeis-core/src/grammar.rs#L6)

| Field | Layout and invariant |
| --- | --- |
| Pending actions and depth | `[B, T]` and `[B]`. Store declarations, root body, nested body, loop body, typed expression, typed read/write reference, loop reference, slot reference and EOS. The deepest occupied index is the current action. Start with EOS below declarations. |
| Typed local counts | `[B, 3]` for Big, Control and Bool. Increase the matching count on a declaration. Rust assigns actual names in declaration order. |
| Active loop count | `[B]`. Increment when a loop reference consumes `use`, before its bound expression. Decrement when its tagged body consumes `end`. The count stays within the number of declared Control locals. |
| Slots and reference ordinal | Two `[B]` vectors. `new_slot` allocates the next slot. Start each reference at ordinal zero and increment on `next`. Only the active top action can be an in-progress reference, so a row needs one current ordinal. |
| Remaining and minimum completion | Two `[B]` vectors. Initialize with the budget and four respectively. The minimum counts all pending positive-cost actions, including EOS. Each real sample spends one token. |
| History and length | `[B, T]` raw IDs and `[B]` lengths in original-row order. Appending EOS completes a row. An unused position and a completed row contribute zero draws and zero tokens. |
| Active projection and faults | Ordered row IDs for the current live model input and a sticky, row-indexed invalid-state status. A valid row with zero minimum is complete. At a group boundary the host sees only the completion, fault and next-bound data needed to schedule the next group. |

The static mask table supplies the possible token IDs for each top action.
A small transition table supplies ordered replacement actions and effect flags.
For each live row, intersect the static mask with `minimum + extra[token] ≤ remaining`
and the applicable dynamic tests. Reads use all declared locals of the requested
type. Control writes and loop references have `declared_control − active_loops`
eligible ordinals. A slot reference requires an allocated slot. `next` requires
another eligible ordinal in the reference's declaration order. `pad` and `bos` are
invalid for a live row. A reachable live row has a nonempty mask. An empty live mask
is an invariant failure. [Native choices and costs](../../crates/oeis-core/src/grammar.rs#L132)

The initial declaration action costs three and EOS costs one. A root body or write
reference costs two, a loop reference costs three, and each other token action
costs one. After an accepted token update `minimum ← minimum − 1 + extra[token]`
and decrement the budget. Prove the update against the native stack after every
transition. Every stored action consumes at least one future token and
`depth ≤ minimum ≤ remaining ≤ T`. Empty depth occurs only after EOS with minimum
zero. Restoring a loop count on the matching body close encodes Rust's zero-cost
scope marker. Text frames are handled during Rust rendering.

### Transitions and materialization

- Opening an `if` schedules its Boolean condition, then two nested bodies. The
  enclosing body continuation keeps its original tag. Opening a loop schedules a
  control reference. Its `use` opens the counter scope, then schedules the control
  bound and a loop body. A nested branch or loop takes its own close before the
  enclosing loop closes.
- Expression operators schedule the exact argument types and order in Rust,
  including `Bool, t, t` for `select` and the conversion directions. A typed
  reference's `use` becomes its value, slot or assignment target as appropriate.
  A write schedules its typed right-hand side. `return` schedules a Big
  expression before EOS. [Native transition implementation](../../crates/oeis-core/src/grammar.rs#L235)
- Advance on a legal real token only. Guard table indices before gathering. A forced
  illegal token flags the row without committing the transition. At the receive boundary any fault blocks all
  publication from the group. The final native batch conversion consumes the
  original raw histories and their original budgets, resolves actual filtered
  ordinals and slot identities, checks each EOS and calls `Prefix::finish`.
  Its output is the ordered vector of canonical templates. A partial batch or
  render failure has no visible result.

## Phase 9 transient storage

The tensor and fused Triton paths share one integer state layout, rule tables
and history. The tensor grammar runs the same mask and transition functions
with or without compilation. The TorchInductor step receives a strided column view so the Python
position never becomes a per-step graph constant. The Triton step receives
the position and width as runtime scalars. Both produce two integers per live
row in current order, the committed minimum and cumulative fault. A boundary
can consume only the packet for its last group.

Compaction reuses batch-local pinned host and device index buffers. A blocking
completion read on the same stream precedes every upload, so the next reuse
follows completion of the previous copy and gathers. Captured feed-forward
work is keyed by layer, device, dtype, shape and stride. Replay copies the
current activation and reads the current model parameters. Storage changes
invalidate captured graphs. KV and cross-attention data remain scoped to a
single decode and model version. No kernel, graph, scratch buffer or launch
selection is needed to restore a checkpoint.

## Phase 10 decoder scratch

After prefill, the optional cross-attention bias has logical shape
`[live, 1, 1, memory length]` in the activation dtype. Zero denotes a visible
position and negative infinity denotes a hidden position. The same ordered
survivor indices select bias, cross K/V and self K/V. The bias belongs to one
decode. Expanded graph outputs hold the current residual and either the next
layer's projected QKV or the final logits. Consume both before reusing that
graph's static storage. Bind the following projection and normalization
parameters as well as the feed-forward parameters.

The fused grammar owns a byte mask and FP32 masked scores of shape `[B, 37]`
and an int64 safe-token vector of length `B`. Only the current live prefix is
read or written. State and history stay indexed by original row. Read logits
without modifying them. A forbidden token always receives negative infinity.
These tensors are transient and never enter an optimizer or checkpoint.

## Phase 11 runtime selection

The ordinary reference and `rust-expanded-graph` use the same Rust
grammar. Only the latter uses the transient expanded decoder and cached
bias. The fused writer shares that decoder. The compiled writer uses
the same incremental decoder with graph capture disabled. All three
opt-in writers reuse survivor index buffers. Progress records the selected
variant (null for the reference), actual grammar and cumulative execution
counters. Prior progress fields have no role in restoring a writer.

## Pending release and replay

The coordinator continues to store ordered `(prompt, program)` pages in the
existing catalog continuation and their origin `proposal_version` in pending
search. A cache belongs to one model version and one invocation. A training
update invalidates model-dependent memory for fresh work, while the pending FIFO
already contains validated programs. Existing save contents are sufficient in
either direction. A recoverable retry uses the same inputs after their budgets
were drawn and restores pre-sampler RNG state. A failed attempt commits no
programs, decoded-token or step counts, or saved progress. Its diagnostic and
fallback counts remain visible. [Capture](../../src/oeis_learn/run.py#L668) · [Restore](../../src/oeis_learn/run.py#L521) · [Version invalidation](../../src/oeis_learn/learning.py#L78)

A replay case identifies the checkpoint and weights, model version, device/build,
ordered prompt and page identities, inputs or their digests, budgets, fixture seed
and start states for the Python search and learning streams and Torch CPU and
device generators. Its result contains raw tokens by original row, canonical text,
EOS positions, ordered releases, counts, final states and the next draw from a
copy of those states. A first-difference receipt gives the original row, step, raw
prefix, remaining budget, attempted token, exact input scores, expected and actual
mask and probability values, RNG state at the mismatch and the replay case ID.
Typed stack snapshots, candidate extent and layout are available in diagnostic runs.
[Evidence contract](contracts/validation.md#receipts)
