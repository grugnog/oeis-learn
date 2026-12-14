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
