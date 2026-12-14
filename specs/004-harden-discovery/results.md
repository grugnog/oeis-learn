# Spec 004 · CPU evidence

## T001–T002 · Baseline

At `d20b764c` on Linux with Python 3.12.14 and Rust 1.100.1 the
[focused commands](quickstart.md#2-establish-the-cpu-baseline) passed 18 Rust
and 55 Python tests. Existing warnings reported unused Rust catalog members and
missing optional NumPy. The installed guest SHA-256 is
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Use the separate verified G52 guest for historical replay.

The [input checks](quickstart.md#3-check-the-g52-inputs) verified the 19 parts,
v4 review, model publication and tensor digest against the [receipts](research.md).
The compact weights support inference. Complete qualification requires the pinned
catalog and continuation requires a full save and reachable histories. The selected
success and failure extracts cannot measure prevalence or training draw weights.
No HIP commands or uploads.

## T003–T010 · Study 9 throughput baseline

Use the [quickstart](quickstart.md#3-check-the-g52-inputs) evidence directory.
Run each command in a new output directory.

```bash
python scripts/discovery-study.py inventory --evidence "$EVIDENCE" --output "$WORK/inventory"
python scripts/discovery-study.py windows --evidence "$EVIDENCE" --output "$WORK/windows"
```

The saved endpoints reconcile to 706 first qualifications (10 / 292 / 404 by
increasing band), 66,490,692 submissions and 702,911 optimizer steps. Active
time was 67,223.807 seconds including saves versus 67,328.048 seconds elapsed.
The historical receipts cannot isolate save stalls. This gives 989.09 proposals
and 10.46 steps per active second, 10.62 IDs per million, 0.001004 per step
and 37.8 per active hour. The 85 cross-target and 611 direct first events
have route information. The ten short events lack that breakdown. The overlapping
live log adds 29 IDs beyond G52, excluded from the saved comparison.

**Decision.** Keep the saved window as a counter reconciliation test. Freeze
the [paired timing defaults](contracts/measurements.md#timing-and-acceptance)
and matched inputs before comparing any change. No inference of adaptation
follows from the totals.

For a new save use `windows --state PATH --from-generation N --generation M`
with `--output`. Use endpoints within one run, settings period and clock scope.
The new clock starts after recovery and measures through generation commit.
The time spent finishing publication and export is included at the next sample
if the session continues. Offline conversion starts a new timing period.
