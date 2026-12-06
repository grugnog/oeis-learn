# First program-sampling experiment

Test whether a reusable legal-token mask for live rows reduces the cost of `Writer.sample` and increases submissions per second on G95. The Rust grammar still chooses which tokens are legal. PyTorch still samples from the same probabilities. [Start the complete trial with one command](quickstart.md#run-the-entire-program-sampling-trial)

## What the capture prices

Sampling took about 93 of 291 ordinary seconds per arm before the catalog pause (32%). That includes model forward passes, grammar work, token selection and row compaction. In the separate 10.001-second ROCm trace, each token readback matched the preceding stream copy on the same thread and stream. All 2,572 pairs uploaded 37 mask bytes and returned eight token-index bytes per live row, covering 56,128 decisions. The mask-upload calls totaled 132.2 ms on the host and the token-readback calls 41.6 ms. From upload entry through readback return the pairs spanned 747.3 ms in total, including intervening sampling work and waits. Python mask construction precedes the upload. [Ordinary timings](workstation-performance-review.md#what-usually-fills-the-gap) · [GPU trace](workstation-performance-review.md#a-short-kernel-can-cost-a-whole-round-trip)

The native binding builds a Boolean list for every original row at every step. Python selects the live lists, then PyTorch constructs a tensor from them. In the trace, 1,050 steps had eight or fewer live rows, including 372 with one. [Grammar binding](../../crates/oeis-core/src/binding.rs) · [Writer.sample](../../src/oeis_learn/writer.py)

## Change the mask handoff

1. Have `GrammarBatch` fill a dense byte buffer from `Prefix::allowed()` for unfinished rows in original order. Overwrite every active byte with zero or one. Check that the writer supplied exactly one native vocabulary width per live row. Retain full-row `masks()` for the `choices=` callback and as the reference for tests.
2. Allocate the host buffer once per `Writer.sample` call and view it as a Boolean tensor with `torch.frombuffer`. CPU uses the live slice directly. HIP copies that slice into a reusable device tensor on the current stream. Use a blocking copy so the host buffer can be overwritten safely. Keep detached native work on Rust-owned memory. [PyTorch buffer views](https://docs.pytorch.org/docs/2.15/generated/torch.frombuffer.html) · [Tensor copies](https://docs.pytorch.org/docs/2.15/generated/torch.Tensor.copy_.html)
3. Keep the existing masked softmax, `torch.multinomial` call shape and order, and token readback, even with one legal choice. Feed `GrammarBatch.step` PAD for finished rows. EOS compaction, cache ownership and page release follow the existing code. Expect one upload and one readback per HIP step. The predicted saving is in preparing the mask.

## Verify and time the actual sampler

1. **Compare every legal choice.** Drive two native batches with the same token sequence. Before each step compare every candidate byte with the corresponding live row of the reference mask. Cover mixed budgets from 4 to 128, typed locals and slots, staggered and simultaneous EOS, and a lone survivor from the middle of a batch. Check PAD handling and rejection of an illegal token.
2. **Replay real draws.** Freeze the G95 weights, ordered visible prompts, budgets and starting RNG states. Run the production multinomial path twice on the reference, then on the candidate. Compare CPU with CPU and HIP with HIP. Require identical tokens by original row, ordered programs, decoded-token and decoder-step counts, and final Python and Torch CPU/device RNG states. Include partial and 64-row batches. After a save/resume, compare buffered page releases and the first freshly sampled batch by entry, program and model version. [Writer tests](../../tests/test_model.py) · [Page and resume test](../../tests/test_search.py)
3. **Time fixed work.** Add a replay under `assessment/` with the same pre-encoded inputs in both builds. Warm both arms and run five paired rounds, alternating which goes first and resetting starting states. Time whole `Writer.sample` calls, including buffer setup. Add HIP synchronization only at timing boundaries. Collect token digests and live-row counts outside the timed pass. Report median paired wall-time change, tokens/s and thread CPU time for ordinary batches and the long-tail fixture. If the timing is ambiguous, measure mask preparation, upload and readback by live-row count in a separate diagnostic pass.

## Compare ordinary G95 runs

After the GC comparison, pin its selected archive representation in **both** sampler builds. Use `360d6c0` if the compact archive is retained, or `a4000c9` if the original representation is retained. Both include grouped catalog reads and the same GC counters. Build the sampler candidate on that reference. [GC comparison builds](quickstart.md#compare-garbage-collection-from-the-stopped-g95-save)

Run reference then candidate on fresh copies of the same stopped G95 save. Use one collector with `--mode system --warmup-seconds 300 --system-seconds 1800` and a separate `--learner-checkout` per build. Verify the G95 checkpoint digest, catalog revision, intended image and settings in each report. Use the trial policy, proposal batch 64, training batch 32 and existing worker settings. The launcher automatically runs the pair in reverse order as well whenever the fixed replay qualifies. [Starting G95 digest](workstation-performance-review.md#evidence-register-and-calculation-notes)

The primary outcome is **whole-window submissions/s**, including GC and publications. Show each run, its five-minute blocks, and the time associated with pauses. Report model proposals/s, decoded tokens/s, optimizer updates/s, sample wall ns per decoded token and mean live rows (decoded tokens divided by decoder steps), all from endpoint deltas. Track verified full IDs/hour and per million submissions, plus worker failures, as context for these short asynchronous runs. [Collector](../../scripts/profile-hip.py)

## When to keep the change

Advance to the workstation pair when all fixed outputs match and fixed HIP sampler time falls consistently. A 10% reduction in the entire sampling phase would imply about 3.3% higher throughput if other work stayed fixed. The proposed target is at least 2% higher submissions/s (total submissions divided by total measured seconds for each build), positive gains in both run orders and lower sample time per token. A gain driven by one GC or save pause is inconclusive.

If cheaper masks leave ordinary throughput flat, investigate polling and dispatch next. Moving the grammar to the GPU or batching survivors across pages warrants a separate spec for legal transitions, row ordering, RNG consumption, model versions and checkpoint replay.
