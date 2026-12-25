# Second coordinator investigation

The baseline remains `8560932b`. The preserved Rust implementation at
`c1a8efa5` has the training code in the installed `01e783ab` release.
The first selection at `85828af6` retained the current coordinator.
Use the [archived replay and mixed drivers](results.md#reproduction-and-reversal)
at `b16194b3`. Keep the fixed 99 arrivals, resource limits, releases,
learner opportunities, drain, saves, verdict and membership checks and
[paired method](contracts/validation.md#before-comparing-candidates).

Before testing any proposed replacement, calibrate the reference against
itself with six fresh alternating pairs. Use the larger of the new order
and typical absolute changes and the earlier 4.39 log points as a noise
floor. Compare the optimized build with the merged reference in ten
alternating pairs. Extend to fourteen pairs if either order median is
within one log point of the floor or the interval spans zero. Require
both orders to clear the floor and a positive lower interval bound.
Report the improvement over the preserved Rust code separately. Do not
pool revisions, discard inconvenient observations or treat a missed
estimate as a reason to stop. Confirm any material post-selection change.

Run instrumented diagnostics separately from all selection timings. Compare
the clean installed builds on the same machine with private temporary
directories, fixed settings and seeds, one timed process tree at a time.
Record process and child CPU, load, steal, throttling, sizes and startup
separately from the primary elapsed time. Keep raw data local. No HIP
resources are part of this phase.
