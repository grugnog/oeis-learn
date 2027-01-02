# Contract — Recovery and operation

These are proposed interfaces for implementation. [Quickstart](../quickstart.md)
separates current checks from future commands. Existing launcher behavior
is documented in the [README](../../../README.md#configuration).

## Reconcile the installed save

Use one explicit same-catalog command with two modes. Neither may rewrite
the source, replace a managed image pin, start training or invoke the
retired format-6 importer.

`oeis-learn consolidate --state SOURCE --catalog CATALOG --inspect`

Read a stopped, stable source with the same exclusion and integrity
requirements as recovery. Refuse active writers, unsafe path overlap,
inconsistent catalog or changing state. Read-only access must account for
WAL state and cannot manufacture sidecars on the original. Produce a
versioned JSON inventory and a digest of the inspected inputs. Include
the selected and fallback generations, roots, format, settings, history,
outstanding requests and review inbox. Report required and available
space, uncertainty and block reasons with remedies. Inspection reports
no permission to install.

Both modes emit a single JSON report on stdout with `schema`,
`operation` (`inspected` or `prepared` on completion), `digest`,
`source_revision`, `catalog`, `generations`, `dispositions`, `capacity`,
`blockers` and `unaccounted`. The digest binds source manifests, catalog,
inbox and transition settings. It excludes changing free-space estimates.
Use arrays for blockers and unaccounted items, with stable reason, owner
reference and suggested action. Store large maps in a sealed side report
owned by the destination, with totals and references in the summary.
During inspection stream large findings to caller-owned output only.
Send progress and bounded diagnostic context to stderr. A partial report
cannot claim a prepared disposition.

`oeis-learn consolidate --state SOURCE --catalog CATALOG --destination NEW --expect DIGEST`

Require the matching stopped source and independent destination. Repeat
the identical command to resume a compatible partial destination. Refuse
a different job, unsafe alias, stale source or change in policy. Never
overwrite unrelated files. Show phase, generation, scanned and committed
counts, pending conflicts, elapsed time and available space. Forecasts are
advisory. Stop safely on actual I/O failure or unmet integrity conditions.
Exit successfully for a complete inspection or a verified prepared copy
as requested. Always inspect the explicit disposition and blockers.
A blocked, interrupted or corrupt preparation returns nonzero with partial
progress retained.

### Conservation and cutover

1. Use `recovery_inventory.walk(Purpose.PORTABLE)`, the original checkpoint
   and continuation verifiers and both recovery pairs. Include `current.sqlite`,
   `recovery/` and pages, `prompts/`, `requests.sqlite`, `history/`,
   installation receipts, settings and rollback dependencies. Check the
   installed root and both saved generations independently. Do not infer
   current authority from whichever mutable database happens to open.
2. Build chunk manifests keyed by source root, generation, old owner range,
   policy and output digest. Preserve chronology, birth and service turn,
   fit attempts, visible deliveries, pending draws, audit and original
   fallback chains, review mode, repair and granted retries. Fence old
   leases, return interrupted work once and retain the last committed state.
3. Map each old request, page range, sparse observation, permission and
   promised effect to one validated retained receipt, shared live dependency,
   suspended duty or named conflict. Count many-to-one attachments on both
   sides. Independently expand and compare disjoint ordinal coverage,
   signed inputs, observations, retry limits, source stamps and policy.
   Never merge by maximum cursor. Keep incompatible duties separate and
   quarantine conflicting evidence. Report conflicts and affected owners.
   Prevent cutover on unresolved integrity or ownership conflicts.
4. Preserve settled evidence, order and historical scores. Retain distinct
   v1 obligations where v2 cannot prove equivalence. Materialize authenticated
   prefix imports with their original permissions. Require an explicit
   transition for future grants. Bound active owners separately from staged
   durable waiting work. Excess backlog remains visible and serviceable.
5. Commit each chunk and its progress atomically. Revalidate completed
   chunks on resume, verify roots and conservation after assembly and repeat
   independently for the predecessor. Record matching learner, optimizer,
   RNG, page order and work roots for each point. Recheck the stopped
   original before sealing the destination. No writes to immutable shards.
6. Exercise clean resume, predecessor fallback, scratch loss, continuation,
   save, fresh-process restart, replay and finite drain on disposable copies.
   Test rollback using the producing revision against an isolated copy of
   the untouched original. A working predecessor does not make an incomplete
   upgrade installable. Restore both independent recovery points first.
7. Cutover requires operator approval and a separate stopped-state action.
   Verify the selected path, catalog and image pin together. Retain the
   original and producing build. Rollback restores the original point
   and cannot merge later discoveries automatically. Never run two writers
   against the same state. Resume a converted or fresh run with the normal
   one-action launcher.

Report totals by original work kind and disposition, old and distinct
owner counts, attached occurrences, pending recipient ranges, comparison,
delivery and review counts, old and new grants, parked reasons, missing
and conflicting dependencies, generations, byte counts and an exact
unaccounted list. A zero sum without the ownership map is insufficient.

## Runtime behavior

Preserve `oeis-learn run`, `status`, `replay`, review, scoring, history,
`scripts/run-hip.sh`, `scripts/monitor-progress.py` and `scripts/profile-hip.py`.
Retain CPU reference operation and HIP `compiled`, `rust-expanded-graph`
and `triton-fused-graph`. Update README defaults and managed-image guidance
when implemented. Avoid per-proposal synchronous profiling or logging.

| Control | Behavior |
| --- | --- |
| Ordinary run, `OEIS_COMPARE_REWRITES=0` | New ordinary requests explicitly direct. Pending duties keep recorded behavior. |
| `--guard-rewrites`, `OEIS_COMPARE_REWRITES=matches` | Visible guard and full comparison of changed matches. |
| `--compare-rewrites`, `OEIS_COMPARE_REWRITES=1` | Full comparisons including misses. Reject conflicting mode choices. |
| `--drain` | Stop new arrivals, finish admitted fits, process owned work and ordered deliveries, save and report remaining suspensions. No recurring update loop during drain. |
| `--retry-verification`, `--extra-fuel-tiers N` | One pass over eligible opening suspensions. Validate repairs or increased authority. Preserve recorded history. Newly parked work waits for a later decision. |
| `--maintenance off/follow` and review controls | Respect saved state, explicit pause, assigned seats and byte budgets. Preserve disabled reviews without blocking unrelated work. |
| `--auto-workers` or fixed counts | Preserve mutual exclusion and existing fixed defaults. Any explicit count fixes the split. Report effective policy, limits and each movement. |

Calibration variants belong to the study harness. Promote only reviewed
policy versions. Preserve exact historical decoding and a fixed comparison
through versioned parameters on the same implementation.

## Pressure and service

- Maintain ready-unleased owners, runnable recipients, bytes, delivery
  slots, prepared fits, solver debt and outstanding reservations in the
  publisher. Charge pins and parked storage explicitly. Keep a path for
  retirement, successor handoff and ordered output even under overload.
  A compatible join bypasses the new-owner quota only when its own credit
  and delivery capacity fit. Bound the number and bytes of pending attachments.
- Reserve fitting and publication capacity before the next bounded intake
  unit. Keep an admitted solver request and its deterministic subset retry
  recoverable. On pressure hold a bounded prepared head, wait on the
  relevant capacity/version change, then wake promptly. Revalidate changed
  inputs. No repeated full preparation on idle polls. Report structural
  blockers that a wakeup alone cannot repair.
- Persist the six-turn cycle across successful claims. Reserve fresh,
  unfinished group, priority check, repair/audit, enabled review, oldest
  runnable. Alternate repair and audit on their shared turn. Reclaim a
  vacant turn for the oldest eligible head. In any six successful claims
  each continuously dispatchable top-level class has a turn, and each
  continuously dispatchable repair/audit subclass has one in twelve.
  Record blocking by a lease, operator hold, source or storage separately.
  Count failed claims and service completions independently.
- Within priority checks, prefer first support, scarce support, distinct
  additions or improvements, then routine alternatives. Use two independent
  signals. **Need** compares the best prior compatible consecutive match of
  another binding for an unsupported entry, in pairs and as a fraction of
  its known extent. Favor the shorter, less complete prior match when
  comparable. Record no prior attempt, observed zero, missing history and
  unknown extent distinctly. **Promise** tracks this candidate's confirmed
  progress, improvement over that best, proximity to the authenticated end
  and a possible distinct improvement. Protect strong ongoing candidates
  from displacement by repeated weak arrivals. Use compatible source and
  policy versions, exclude the entire current chain and its aliases, and
  refresh at dispatch, withdrawal, source repair and reopening.
- Among comparable contenders try least recent charged service and lower
  active concurrency per sequence across evaluations. Charge shared calls
  once, use stable wait and identity tie breaks and persist the decision
  inputs for replay. Trial soft shares with borrowing when alternatives
  cannot run. Release seats at safe turns. No cancellation, fuel penalty
  or permanent concurrency cap. Within an evaluation rotate recipients
  across pages. Treat a deferred ordered gap as an ordinary runnable
  continuation with its original age and oldest-turn protection.
  The independent oldest queue covers
  individual recipients across and within executions, including those
  outside the current page. Rotate a served continuation behind waiting
  peers. New work cannot repeatedly pass the same waiting recipient.
  Preserve birth, accumulated wait and remaining authority on yield.
- A continuously eligible recipient with N eligible predecessors can
  advance by the next N+1 oldest turns if service and leases complete.
  Expose skipped turns and blocked durations. Do not reset age on loss,
  reattachment or save. Stop a slice between inputs, honoring work,
  byte and resource caps. Adjust its next count from measured effort
  toward the frozen soft target. Allow a single authorized large input
  to complete or be interrupted by its separate hard protections.
- For dynamic sizing start with the current startup scaler. Continue
  measuring five-second windows. Trial one idle move after two clean
  windows of sustained wait and native service with spare donor capacity.
  Grow within total budget before borrowing. Preserve two fast fitters,
  at least one solver and checker, review limits and the current automatic
  budget `min(30, max(4, 2 + floor(cpu_capacity)))`. Retain the 16-seat
  per-pool ceiling in the initial comparison. Measure any relaxed ceiling
  separately at unchanged total capacity and seek approval before adoption.
- Collect replies before changing the incarnation-checked native lane and
  Python slot atomically. Do not cancel live jobs. Settle old capacity
  first. Skip disturbed or missing windows, wait through a cooldown, and
  check subsequent improvement before a further move. Recover loss via
  normal lease fencing. Previous policy, explicit counts and operator
  caps remain enforceable.

## Monitor and profile

At the default one-minute refresh show the five inclusive bands 20–99,
100–999, 1,000–9,999, 10,000–99,999 and 100,000+, with current distinct
entries, signed changes and rates. Keep historical versus current firsts,
restores, withdrawals, improvements, generation and model version.

Expose a concise reason and next action for intake waits, pending delivery,
source repair, fuel authority, worker or disk pressure. Show distinct
evaluations, unfinished recipients, links, repeats, new verdicts, unresolved
and parked counts, oldest waits, service turns, active bytes, effective
worker split, grants, spend and learning use. Persist detailed counts and
histograms in existing status and progress channels. Label unavailable
observations and previous-schema gaps. Integrate worker capacity over time.

Only opt-in profiling records per-slice stage and assignment timestamps,
execution and recipient keys, grant and retry data, observations, queue
at admission, support then and at service, publication and learning delays,
backpressure and shared-interval IDs. Bound samples and report omissions.
Record sequence need and candidate progress separately, including
concurrent owners for a sequence across programs, oldest-turn service,
gap debt, age at both boundaries and wait since last service. Join
invocations to all beneficiaries and preserve a shared cost bucket.
Separate diagnostic drops and unsupported fields from measured zeros.
Keep counter updates incremental. No hidden observations travel through
the search interface.
