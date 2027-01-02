# Measurement boundaries

Use `profile-hip.py` for both ordinary profiles and the private two-arm
study. The new mode calls the same capture, recovery, footprint, process
sampling, window and exit verification code. It needs no stack sampler,
performance-counter access or full GPU kernel trace. Each arm owns a
fresh training process. Matching depends on the study identity, initial
generation, initial model and worker split. Keep startup and closing
work even on a poor or interrupted interval.

## Interpreting the report

* Recovery runs through the first matching progress report. Warmup
  begins there. The two study arms fix worker counts and start measuring
  after warmup even if no new pages or updates have completed. Otherwise
  the worst starvation case would disappear from the comparison.
* Measure actual endpoints on the monotonic clock. Active time includes
  routine publication and waits. Preserve publication identifiers when
  verification finishes during shutdown. Keep clean drain, exit saves and
  stop-to-exit time out of the active rate. The final publication must
  advance the expected chain. The recovery rehearsal tests later opens
  separately. A clean exit alone is insufficient evidence of a restart.
* Compare input, output and remaining work together. Keep the held
  obligations, oldest waits, assignments, attachments, partial deliveries
  and resource suspensions visible. Read opening and closing storage
  beside WAL and free-space observations. Reused pages and private copy
  allocation make a change in directory size a poor proxy for bytes
  written. The existing storage sampler remains suitable for the same
  work image, journals and recovery directories.
* The completed-slice view uses commit timestamps in the open-left,
  closed-right interval. The worker-service view intersects actual
  busy intervals with the observation window. It omits unreturned
  work and has its own denominator. Queue wait, worker time, return
  lag and storage are overlapping views. Do not add them to wall time.
  Logical wait ticks and measured nanoseconds have different units.
* A lease, epoch, cursor and send time identify a traced invocation.
  Reject inconsistent duplicates. Split a joint charge across distinct
  active entries with deterministic remainder, count its time once and
  record the shared subset and unattributed service. Priority cohorts
  describe the lead recipient. They cannot classify every beneficiary.
  A first turn at zero depth and an existing prefix have separate
  queue waits. The compact report excludes raw bindings and job IDs.
* The private trace requests up to eight attempts per slice. Record
  omitted, unobserved and crossing-boundary attempts separately.
  Detailed analysis retains at most 32,768 overlapping slice records
  and reports additional drops. Concentration and fuel samples can
  therefore be biased toward early completions. Use cumulative counters
  for totals. A missing late interval does not imply zero activity.
  Partial captures keep readable numeric endpoints and count broken
  records. A subsequent attempt starts from a clean private copy.
* Inspect [exposure](learning.md) separately from deliveries, admissions
  and total training steps. The observation clock starts on the private
  copy, so earlier use is censored. Sampling and eligibility do not
  establish successful use.

The profile tests exercise clipping, omitted records, clock overlap,
duplicate delivery, incomplete windows, pinned source recovery, private
copy ownership, storage, mismatched settings, tamper rejection and
resumption. The installed production source is never a trial target.

## On-host observation cost

The [four-window learner](learning.md) used disjoint state and one
worker per lane. The measured interval includes worker startup on
first use, a periodic save and settlement. It excludes construction
and final shutdown. Times and maximum RSS are from one process running
the arms in this order. RSS is the cumulative parent high-water mark. It includes the
previous arms and cannot isolate instrumentation memory.

| Sharing v1 | Elapsed s | Parent high-water KiB | Compressed slice bytes | Attachments | Steps / confirmed draws |
| --- | ---: | ---: | ---: | ---: | ---: |
| Timing off | 4.45 | 398,556 | 0 | 46 | 16 / 32 |
| Summary counters | 4.83 | 404,096 | 0 | 46 | 16 / 32 |
| Detailed capture | 4.53 | 404,224 | 1,053 | 45 | 16 / 32 |

The apparent changes of +8.5% for summary and +1.8% for detail against
off cannot establish the cost of instrumentation. Even within the same
input trace, completions change which offers can be grouped together.
Keep both sides of the private comparison equally instrumented. The
direct v1 off control took 6.23 s and had zero attachments. This is
a different amount of work.

All three detailed traces (v1, v2 and v2 with rotation) retained three
service intervals each with no clipped or dropped interval, 210,548
fuel each, 24 individual attempts recorded and 90 omitted per trace.
Only 21% of attempts are visible in detail. Never extrapolate failure
or fuel totals from that sample. The respective service totals were
341, 355 and 383 ms. Of those, 304, 325 and 338 ms did not have named
active recipients. Keep this startup and screening time unattributed.
The remaining 37, 30 and 45 ms were shared. The two v2 captures took
1,056 and 1,055 bytes. These are compressed traces only.

The whole controlled replay plus learner block used 34.12 parent CPU
seconds over 69.52 s and peaked at 412,612 KiB. There were no throttled
quota periods. Host-wide steal rose by 3,377 ticks and one-minute load
fell from 2.15 to 1.52. The sequential order, shared VM, single pass,
tiny number of returns and parent-only accounting all limit the timing
comparison. The isolated CPU and HIP measurements have separate scopes.
