# Phase 20 · Investigating the J solver loss (T274)

**One assignment ended without a usable reply. Its cause remains unknown.**
The Phase 19 review at `ab1650f4` records 180,665 solver exits in
`app-1-J`. They reconcile to 180,649 completed, 15 watchdog timeouts,
one lost and zero reported handler failures. Nine solver jobs were
outstanding at each boundary, counting queued and active work. The
five peer requeues across the window cannot be assigned
to particular incidents. Nine slots changed PIDs since activation.
Repeated replacements in one slot count once.

The second J window had 177,337 completions, 11 watchdog timeouts and
zero losses. Across all 15 windows, 2,671,688 solver exits included
202 watchdog timeouts and only this one loss. The 20.007 s longest page
in the first J window has no recorded alignment with the worker event.

## What the counters mean

- A cooperative cvc5 overrun can lead to Z3 fallback. Even a returned
  solver outcome of `timeout` counts as a completed reply. J1 had 523
  cvc5 overruns and one returned timeout among its completions.
- The [Rust supervisor](../../crates/oeis-core/src/workers/supervisor.rs)
  enforces the transport deadline (300 s before start) and replaces it
  with the 30 s fit budget on start. It services sockets independently
  of Python owner polling. [The endpoint](../../src/oeis_learn/native_workers.py)
  distinguishes these causes. Both contribute to the same stage timeout
  count in this archive.
- [Retirement](../../src/oeis_learn/workers.py) drains completed replies.
  If a started assignment is still active without a watchdog receipt,
  the owner counts one loss and returns `worker_failure`. Possibilities
  include an abrupt exit, a broken connection or an invalid reply.
  Untouched peers return to the queue. A reported handler failure has
  its own counter.

## CPU replay

We replayed the [earlier visible panel](solver-downstream.md) in export
order through the historical J adapter (`cv100_z3`, cvc5 1.4.0) and
real Rust-managed workers. Each pass submitted all 4,076 assigned
requests once and checked every returned fit by independent execution.
The worker mix and input differ from the live 12-solver J window. The
panel contains no held-out terms and cannot identify the lost request.

| Solver workers | Owner behavior | Completed | Fit watchdog | Requeued peers | Lost |
| ---: | --- | ---: | ---: | ---: | ---: |
| 3 | Normal polling | 4,075 | 1 | 4 | 0 |
| 2 | Full collection and 21 s sleep after dispatch | 4,075 | 1 | 4 | 0 |
| 3 | Normal polling, repeat | 4,075 | 1 | 4 | 0 |
| 2 | Full collection and 31 s sleep after a costly job started | 4,074 | 2 | 8 | 0 |

Every pass delivered exactly one terminal result per assignment. All
262 returned fits passed their requested subsets and 51 passed the
whole visible prompt each time. One request hit the fit deadline in
all four passes. In the last pass both deadlines fired near 30 s while
the owner was paused. This exercise checks independent enforcement.
The different counts do not establish that pausing caused a timeout.

In a separate injection, stopping a worker before its second start
with a shortened 2 s transport budget produced one `transport_timeout`,
two completions and one requeue. The
[regression test](../../tests/test_worker_transport.py) runs two
workers concurrently, one exiting abruptly mid-job and the other
stalling after start. With owner polling withheld, it reproduces one
loss and one watchdog timeout, preserves both completed prefixes,
replaces both workers and delivers both requeued peers exactly once.
It covers the solver and stateful lanes without the experimental solver.

## Decision

Keep Z3. The replay found no spontaneous loss and provides no basis for
changing retry or deadline policy. For the original incident, the private
`attempts/app-1-J/0001/guest.log` and host crash or OOM records may
contain evidence. A recurrence would need a monotonic timestamp,
child exit status or signal and transport rejection reason to separate
these possibilities. Keep logs local and share only aggregate counts.
