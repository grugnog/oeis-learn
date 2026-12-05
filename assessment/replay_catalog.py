"""Time fixed, ordered catalog reads on CPU. No learner or saved state is opened."""

import argparse
import hashlib
import json
import statistics
import time

from oeis_learn import CATALOG_PAGE_SIZE, DEFAULT_PROPOSAL_BATCH_SIZE, _native


def scan(reader, after, limit, width):
    digest = hashlib.sha256()
    cursor, rows, errors, calls, wall, cpu = after, 0, 0, 0, 0, 0
    while rows < limit:
        size = min(width, limit - rows)
        started, thread = time.monotonic_ns(), time.thread_time_ns()
        batch = json.loads(reader.page(cursor, size))
        cpu += time.thread_time_ns() - thread
        wall += time.monotonic_ns() - started
        calls += 1
        for offset in range(0, len(batch), CATALOG_PAGE_SIZE):
            page = batch[offset:offset + CATALOG_PAGE_SIZE]
            digest.update(json.dumps(page, separators=(",", ":")).encode() + b"\n")
        if batch:
            cursor = batch[-1]["entry"]
        rows += len(batch)
        errors += sum(row["prompt"] is None for row in batch)
        if len(batch) < size:
            break
    if not rows:
        raise ValueError("the selected catalog slice is empty")
    identity = dict(rows=rows, last_cursor=cursor, invalid=errors, ordered_page_sha256=digest.hexdigest())
    return identity, dict(calls=calls, wall_ns=wall, thread_cpu_ns=cpu)


def compare(catalog, after, pages, rounds):
    widths = (CATALOG_PAGE_SIZE, DEFAULT_PROPOSAL_BATCH_SIZE)
    limit = pages * CATALOG_PAGE_SIZE
    reader = _native.CatalogReader(catalog)
    reader.validate_cursor(after)
    expected, _ = scan(reader, after, limit, widths[0])  # Warm the filesystem before either measurement.
    samples = []
    for repeat in range(rounds):
        for width in (widths if repeat % 2 == 0 else reversed(widths)):
            reader = _native.CatalogReader(catalog)
            for cache in ("fresh_reader", "warm_reader"):
                observed, measurement = scan(reader, after, limit, width)
                if observed != expected:
                    raise ValueError(f"catalog results changed at width {width}: {observed} != {expected}")
                samples.append(dict(round=repeat + 1, read_rows=width, cache=cache, **measurement))
    medians = []
    for cache in ("fresh_reader", "warm_reader"):
        for width in widths:
            rows = [r for r in samples if r["cache"] == cache and r["read_rows"] == width]
            medians.append(dict(cache=cache, read_rows=width,
                                wall_ms=statistics.median(r["wall_ns"] for r in rows) / 1e6,
                                thread_cpu_ms=statistics.median(r["thread_cpu_ns"] for r in rows) / 1e6))
    return dict(catalog_revision=reader.revision, after=after, **expected, samples=samples, medians=medians)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--after", default="", help="exclusive starting catalog cursor")
    parser.add_argument("--pages", type=int, default=1024, help="maximum eight-row pages per pass")
    parser.add_argument("--rounds", type=int, default=4, help="paired rounds, alternating the order")
    args = parser.parse_args()
    if min(args.pages, args.rounds) < 1:
        parser.error("pages and rounds must be positive")
    print(json.dumps(compare(args.catalog, args.after, args.pages, args.rounds), indent=2))
