# First program-sampling experiment

Spec 002 adopted a reusable legal-token mask for live rows in `Writer.sample`. It cleared the 2% workstation target in both run orders. [Completed G95 trial](#completed-g95-sampler-trial) · [Repeat the trial](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#run-the-entire-program-sampling-trial)

## What the capture prices

Sampling took about 93 of 291 ordinary seconds per arm before the catalog pause (32%). That includes model forward passes, grammar work, token selection and row compaction. In the separate 10.001-second ROCm trace, each token readback matched the preceding stream copy on the same thread and stream. All 2,572 pairs uploaded 37 mask bytes and returned eight token-index bytes per live row, covering 56,128 decisions. The mask-upload calls totaled 132.2 ms on the host and the token-readback calls 41.6 ms. From upload entry through readback return the pairs spanned 747.3 ms in total, including intervening sampling work and waits. Python mask construction precedes the upload. [Ordinary timings](workstation-performance-review.md#what-usually-fills-the-gap) · [GPU trace](workstation-performance-review.md#a-short-kernel-can-cost-a-whole-round-trip)

The reference binding built a Boolean list for every original row at every step. Python selected the live lists, then PyTorch constructed a tensor from them. In the trace, 1,050 steps had eight or fewer live rows, including 372 with one. [Reference grammar binding](https://github.com/grugnog/oeis-learn/blob/360d6c0d69f123a896b44a2fbc5a02b81f6877a9/crates/oeis-core/src/binding.rs) · [Reference sampler](https://github.com/grugnog/oeis-learn/blob/360d6c0d69f123a896b44a2fbc5a02b81f6877a9/src/oeis_learn/writer.py)

## Change the mask handoff

1. Have `GrammarBatch` fill a dense byte buffer from `Prefix::allowed()` for unfinished rows in original order. Overwrite every active byte with zero or one. Check that the writer supplied exactly one native vocabulary width per live row. Retain full-row `masks()` for the `choices=` callback and as the reference for tests.
2. Allocate the host buffer once per `Writer.sample` call and view it as a Boolean tensor with `torch.frombuffer`. CPU uses the live slice directly. HIP copies that slice into a reusable device tensor on the current stream. Use a blocking copy so the host buffer can be overwritten safely. Keep detached native work on Rust-owned memory. [PyTorch buffer views](https://docs.pytorch.org/docs/2.15/generated/torch.frombuffer.html) · [Tensor copies](https://docs.pytorch.org/docs/2.15/generated/torch.Tensor.copy_.html)
3. Keep the existing masked softmax, `torch.multinomial` call shape and order, and token readback, even with one legal choice. Feed `GrammarBatch.step` PAD for finished rows. EOS compaction, cache ownership and page release follow the existing code. Expect one upload and one readback per HIP step. The predicted saving is in preparing the mask.

## Verify and time the actual sampler

1. **Compare every legal choice.** Drive two native batches with the same token sequence. Before each step compare every candidate byte with the corresponding live row of the reference mask. Cover mixed budgets from 4 to 128, typed locals and slots, staggered and simultaneous EOS, and a lone survivor from the middle of a batch. Check PAD handling and rejection of an illegal token.
2. **Replay real draws.** Freeze the G95 weights, ordered visible prompts, budgets and starting RNG states. Run the production multinomial path twice on the reference, then on the candidate. Compare CPU with CPU and HIP with HIP. Require identical tokens by original row, ordered programs, decoded-token and decoder-step counts, and final Python and Torch CPU/device RNG states. Include partial and 64-row batches. After a save/resume, compare buffered page releases and the first freshly sampled batch by entry, program and model version. [Writer tests](../../tests/test_model.py) · [Page and resume test](../../tests/test_search.py)
3. **Time fixed work.** Add a replay under `assessment/` with the same pre-encoded inputs in both builds. Warm both arms and run five paired rounds, alternating which goes first and resetting starting states. Time whole `Writer.sample` calls, including buffer setup. Add HIP synchronization only at timing boundaries. Collect token digests and live-row counts outside the timed pass. Report median paired wall-time change, tokens/s and thread CPU time for ordinary batches and the long-tail fixture. If the timing is ambiguous, measure mask preparation, upload and readback by live-row count in a separate diagnostic pass.

## Compare ordinary G95 runs

The G95 comparison selected the compact archive. The launcher pins reference `360d6c0` and sampler candidate `2293549`. Both builds use that archive representation, grouped catalog reads and the same GC counters. [G95 compact archive results](workstation-performance-review.md#g95-compact-archive-workstation-results)

Run reference then candidate on fresh copies of the same stopped G95 save. Use one collector with `--mode system --warmup-seconds 300 --system-seconds 1800` and a separate `--learner-checkout` per build. Verify the G95 checkpoint digest, catalog revision, intended image and settings in each report. Use the trial policy, proposal batch 64, training batch 32 and existing worker settings. The launcher automatically runs the pair in reverse order as well whenever the fixed replay qualifies. [Starting G95 digest](workstation-performance-review.md#evidence-register-and-calculation-notes)

The primary outcome is **whole-window submissions/s**, including GC and publications. Show each run, its five-minute blocks, and the time associated with pauses. Report model proposals/s, decoded tokens/s, optimizer updates/s, sample wall ns per decoded token and mean live rows (decoded tokens divided by decoder steps), all from endpoint deltas. Track verified full IDs/hour and per million submissions, plus worker failures, as context for these short asynchronous runs. [Collector](../../scripts/profile-hip.py)

## When to keep the change

The workstation trial required matching fixed outputs and consistently lower fixed HIP sampler time. The adoption target was at least 2% higher submissions/s (total submissions divided by total measured seconds for each build), positive gains in both run orders and lower sampling time per token. The 2% margin also had to survive the pause exclusions. Both candidate copies and at least one reference had to publish and exit cleanly.

Polling and dispatch are the next throughput experiment. Moving the grammar to the GPU or batching survivors across pages warrants a separate spec for legal transitions, row ordering, RNG consumption, model versions and checkpoint replay.

## First workstation sampler result

The candidate passed the per-step legal-mask check. On CPU and HIP separately, both reference receipts matched the candidate byte for byte, including token and program order, RNG state and buffered-page resume. In all five paired HIP rounds the candidate finished the four ordinary 64-row batches sooner. The median paired reduction in wall time was **15.54%** for those batches, **4.79%** for the partial batch and **9.39%** for the long-tail batch. The median total time for the four ordinary batches was 158.05 ms on the reference and 135.92 ms on the candidate.

The first reference window submitted 2,719,597 proposals in 1,803.79 seconds (1,507.71/s) and found 72 new full IDs. Rebuilding the system summary from its 903 host samples and 357 progress records reproduced every field. The collector then requested a save and stop. Ten seconds after the last progress heartbeat, the watchdog dumped the Python stacks. Its main-thread output ended with `<interpreter trampoline>` and `File ???`. The container exited with status 139 and the collector could not verify a final publication. The failing native instruction is unknown. The resumed trial reused the fixed receipts and this measured window.

Source archive `oeis-sampler-3g9oykdp.tar.gz`, SHA-256 `4e26a8b07460f84de1205f4edf3a71c8d8aa5569318b50a2b5f5e3cebdc6f768`. Collector `2f85fd39`, reference `360d6c0`, candidate `2293549`. Subsequent captures record the workload exit code and whether the collector signaled a running container. They also enable Python fatal-signal tracebacks.

## Completed G95 sampler trial

Collector `9183b8f9` imported the first reference and measured the remaining candidate, candidate and reference windows. All four used the same GPU, catalog revision and byte-identical starting publication. Both comparisons favored the reusable mask, including the reverse-order pair run entirely by the updated collector. [Pooled rates and adoption decision](workstation-performance-review.md#g95-program-sampling-workstation-results)

| Window | Measured seconds | Submissions/s | Sampling µs/token | New full IDs | Solver timeouts | Final stop |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 · Reference | 1,803.79 | 1,507.71 | 44.55 | 72 | 6 | Exit 139 after measurement |
| 2 · Candidate | 1,803.74 | 1,573.92 | 37.95 | 91 | 18 | Published G96 |
| 3 · Candidate | 1,804.24 | 1,579.33 | 37.42 | 79 | 16 | Published G96 |
| 4 · Reference | 1,802.23 | 1,508.97 | 42.87 | 61 | 14 | Published G96 |

Every corresponding five-minute block favored the candidate. Rates below are submissions/s, rounded to the nearest whole proposal. A block closes at a progress report, so its duration can differ slightly from five minutes. Every run had its full GC in the fifth block.

| Window | First 5 min | Second | Third | Fourth | Fifth | Sixth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 · Reference | 1,479 | 1,484 | 1,558 | 1,542 | 1,436 | 1,549 |
| 2 · Candidate | 1,546 | 1,565 | 1,629 | 1,609 | 1,486 | 1,610 |
| 3 · Candidate | 1,542 | 1,565 | 1,632 | 1,604 | 1,510 | 1,623 |
| 4 · Reference | 1,481 | 1,496 | 1,560 | 1,538 | 1,436 | 1,543 |

The complete archive is `oeis-sampler-xclf3f1j.tar.gz`, SHA-256 `59e17dc85e877c4a5866a86ace3d60387d25add8c9cbdd27dd763dd6c9c1cf44`. Its `builds.json` pins both image digests and the G95 checkpoint. Replaying the checks over the fixed receipts reproduced `fixed-summary.json`. Recomputing the four nested system summaries from their raw samples, then rebuilding `windows.json` and `result.json` from the progress records, reproduced every field, including the first reference's shutdown failure and the final `met_target` verdict. [Collector used to complete the trial](https://github.com/grugnog/oeis-learn/blob/9183b8f900f7f3c5ed9d5bf683a478c65370b4df/scripts/trial-program-sampling.py) · [Reproduce or resume the trial](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#run-the-entire-program-sampling-trial)
