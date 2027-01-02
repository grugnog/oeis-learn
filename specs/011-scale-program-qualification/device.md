# First workstation decision

**No run or cutover has been performed by the implementation team.**
Use one stopped source, the same release image and the same catalog for
both passes. This is a capacity and compatibility check. Six active
minutes cannot resolve a close change in yield or forgetting.

## Question

Can the installed training backlog actually be reconstructed for both
generations, and while serving that backlog does sharing new work leave
enough room for the higher prospective grants, continuing intake and
successful updates on the Strix Halo system?

| Story | Remaining uncertainty and scope of this run |
| --- | --- |
| 1. Sharing | Measure how often fresh requests actually attach, residual screen and origin work, feedback and work on disk. The earlier foreground result came from a few extremely common programs. |
| 2. Loops | No device arm. The [proof and resource study](loop-proofs.md) does not establish safety for every unseen family. Keep ordinary rules. |
| 3. Resume | The uploaded catalog and sample cannot prove ownership on the stopped installation. Inspect both real recovery pairs and rebuild their work in private before measuring. Do not install. |
| 4. Fuel | Vary v2 for new checks with sharing. Look for extra conclusions, fuel, waits, unfinished work and time to release service. The [separate CPU study](fuel.md) isolates authority from reuse. |
| 5. Service and learning | Use the same scheduler on each side. Check service concentration and oldest progress, firsts and recurring successful use, with prior history counted separately. Do not add draws. |
| 6. Flow | Compare real worker and coordinator pressure, feedback, updates, saves, durable growth and tail ages. A smaller closing queue alone cannot establish benefit. |
| 7. Later probes | No device arm. [Mandatory ordered settlement](probes.md) erased the apparent saving on the controls. |
| 8. Capacity | Fix 2 fast, 12 solver and 16 checker workers on both sides. [Simulations](workers.md) do not establish an advantage for reallocating seats in the live workload. |
| 9. Exploration | Hold proposal and fitting policies fixed. [The component trials](exploration.md) do not support changing defaults. |

Direct uses one screen per new intake group and direct v1 grants.
Integrated uses shared compatible screens and prospective v2 grants.
Both disable new simplification comparisons, retain inherited comparisons
and unresolved work, and start from the **same reconciled backlog**.
The new ordering, worker transport and storage changes are common.
This contrast cannot isolate backlog consolidation, compare all changes
to main, or separate fuel effects from new sharing. It is intentionally
small. Revisit individual effects using local replay if the result is mixed.

## Workstation

Stop training cleanly first. Keep it stopped until the command exits.
Use a clean checkout and a fresh output directory on a local filesystem
that supports the same regular files and extended attributes as the
source. Keep the working catalog unchanged. From the repository root run

```bash
git switch 011-scale-program-qualification &&
git pull --ff-only origin 011-scale-program-qualification &&
OEIS_COMPARE_REWRITES=0 python3 scripts/profile-hip.py --qualification-study \
  --state "$HOME/oeis-state" --catalog "$HOME/oeis-corpus-001" \
  --output "$HOME/oeis-011-qualification"
```

If the branch exists only on the remote, first fetch it with
`git fetch origin 011-scale-program-qualification`. Leave
`OEIS_HIP_IMAGE` unset unless it identifies an image built for this
exact revision. Podman builds or verifies the image on the host.
The container receives the source, catalog and scripts as read-only
mounts. Only the report volume receives the private preparation and
a temporary training clone. The clone is refreshed for the second arm.

## Time, storage and resumption

Allow **about 1–2 hours**. Earlier local-to-this-workstation measurements
on the two saved evaluation intervals gave 13–34 s copying, 368–372 s
to first live progress and 456–568 s between stop and exit per arm.
With 90 s warmup and 360 active seconds per arm, these components alone
give about 43–48 minutes total. The additional image build, full source
verification, preparing both restart points, reconstructing memberships
and cold validation are uncertain. A much larger backlog or slow storage
can extend the run. The range is for scheduling and imposes no deadline.

Keep room for the prepared portable files and one additional full clone
at once, plus transient work images, SQLite journals, new checkpoints,
profiling and container build space. Reflinks can help. For planning,
budget twice the portable bytes plus several times the largest unpacked
work image. The inventory reports actual copy bytes and an advisory
single-preparation estimate. See [recovery](recovery.md) for what the
CPU scale fixture includes. File sizes and free space from a past training
run cannot guarantee a peak bound here.

To request a stop, create `STOP` inside the study output directory.
After exit, remove that marker before repeating the same command.
Verified chunks, a matching preparation and verified completed arms can
be reused with the same inputs and settings. The interrupted arm starts
again from a clean clone. Keep a failed output directory for diagnosis.
Use a different output directory if the source or code has changed.

Inspect and return only `$HOME/oeis-011-qualification/review.zip`.
It contains `study.json`. Keep raw traces, errors, program text, model
and checkpoint contents local. Check `matched`, generation advancement,
intervals, unfinished work, errors, coverage and omissions before
interpreting speeds. Review each story under [the decision rules](contracts/measurements.md#device-decision)
before retirement or rollout.
