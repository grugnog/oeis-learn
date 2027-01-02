# Physical cost of sharing

The publication experiment used real SQLite commits, WAL truncation
outside each interval, paired saves, and a new reader for each private
copy. See [the workload and paired controls](sharing.md). Sizes below
are medians of six runs per arm, in bytes. Peak here means the observed
file set immediately before truncation. It includes the WAL and shared
memory file. It is a lower bound on instantaneous peak. The opening
footprint before any publication was 539,536 bytes in both arms.

| Eight offers after seed | Control final | Shared final | Control with WAL | Shared with WAL | Save ms A/B | Restore ms A/B |
|---|---:|---:|---:|---:|---:|---:|
| Repeated five-recipient match | 573,440 | 569,344 | 4,430,080 | 1,331,816 | 66 / 86 | 55 / 62 |
| Repeated empty | 544,768 | 548,864 | 2,654,480 | 1,278,376 | 66 / 82 | 72 / 62 |
| Distinct empty results | 585,728 | 630,784 | 2,827,520 | 2,975,816 | 64 / 75 | 50 / 53 |

An extra distinct binding costs about 5 KiB here from a 45,056-byte
difference for nine distinct offers including the seed. Do not extrapolate
that number directly to a mature installation. First-allocation pages,
checkpointing and recycled space dominate tiny fixture differences.
For eight repeated offers the physical difference ranged from minus one
to plus one 4 KiB page. The reduction in repeated WAL traffic is much
larger. No repeat requires another permanent verdict. Delivery, routing,
attribution and legitimate origin scores still scale with requests.

The owner persists in the work image with its frozen identity, partition
and pending keys. A matching digest cannot override byte disagreement.
Only the delivery reference and occurrence-specific scores need to be
copied. Eligibility stays in the ordinary independent, revocable proof
tables. Screen state crosses the same continuation seal and two-generation
retention boundary as the work ledger. Profile the mature-copy growth
before deciding retention. A negative screen can be large when its
program or origin vector is large. There is no estimate-based disk gate.
