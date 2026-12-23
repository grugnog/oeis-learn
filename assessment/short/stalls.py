"""Intersect the existing coordinator's full collections with real release gaps."""

import re
from collections import deque
from contextlib import contextmanager
from unittest.mock import patch

# Private controller only. Overflow still produces explicitly unknown overlap.
HISTORY = 4096


@contextmanager
def watch(timing, *, extended):
    if extended:
        with patch.object(timing, "full_events", deque(maxlen=HISTORY)), timing.watch_stalls():
            yield
    else:
        with timing.watch_stalls():
            yield


_SLOW = {"start_ns", "end_ns", "phase", "cpu_ns"}
_FIELDS = {"start_ns", "end_ns", "phase", "owner", "thread_cpu_ns", "collected", "uncollectable"}


def _overlap(event, start, end):
    return max(0, min(event["end_ns"], end) - max(event["start_ns"], start))


def _reduce(events, missing, start, end, page, at, length):
    longest = dict(page=page, start_ns=at, ns=length, gc_ns=None, phase=None, owner=None)
    result = dict(events=events, missing=missing, collections=None, gc_ns=None, longest=longest)
    if missing:
        # Lost intervals could intersect even the longest gap. Retain the
        # available records without inferring that no collection took place.
        return result
    result.update(collections=len(events), gc_ns=sum(_overlap(e, start, end) for e in events))
    spans = [_overlap(e, at, at + length) for e in events]
    longest["gc_ns"] = sum(spans)
    if longest["gc_ns"]:
        # The phase is where the coordinator was, possibly while another
        # thread ran GC. A time intersection alone cannot prove it blocked.
        event = events[spans.index(max(spans))]
        longest.update(phase=event["phase"], owner=event["owner"])
    return result


def summary(left, right, first, pages, start, end):
    """Use consecutive release intervals. The device drain is outside the last gap."""
    after = right["recent_full_gc"]
    delta = right["full_gc"]["collections"] - left["full_gc"]["collections"]
    if delta < 0 or not pages or first < start or first + sum(pages) > end:
        raise ValueError("inconsistent stall boundaries")
    # Snapshot work can itself trigger GC. Filter by the measured monotonic
    # interval rather than assuming every collection between snapshots counts.
    events = [{k: e[k] for k in _FIELDS} for e in after if _overlap(e, start, end)]
    length = max(pages)
    index = pages.index(length)
    at = first + sum(pages[:index])
    result = _reduce(events, max(0, delta - len(after)), start, end, index + 1, at, length)
    # Coordinator spans include any nested collection. Keep the thread clock
    # for the whole span, without prorating CPU time or counting it twice.
    slow = [
        {k: e[k] for k in _SLOW}
        for e in right["slow"]
        if e["phase"] != "gc" and _overlap(e, at, at + length)
    ]
    seen = right["counters"].get("slow_spans", 0) - left["counters"].get("slow_spans", 0)
    return dict(result, slow=slow, slow_missing=max(0, seen - len(right["slow"])))


def _check_events(events, fields, start, end):
    previous = 0
    for event in events:
        if (
            set(event) != fields
            or not re.fullmatch("[a-z][a-z0-9_]{0,63}", event["phase"])
            or any(type(event[k]) is not int or event[k] < 0 for k in fields - {"phase", "owner"})
            or previous > event["start_ns"]
            or not _overlap(event, start, end)
        ):
            raise ValueError("invalid stall event")
        previous = event["end_ns"]


def validate(metrics):
    """Check public fields and reconstruct overlap totals using only the standard library."""
    try:
        s = metrics["stalls"]
        events, missing, longest = s["events"], s["missing"], s["longest"]
        start, end = metrics["start_ns"], metrics["end_ns"]
        n, p50, p95, p99, peak = metrics["page_ns"]
        page, at, length = longest["page"], longest["start_ns"], longest["ns"]
        slow = s["slow"]
        counts = (
            missing,
            s["slow_missing"],
            start,
            end,
            n,
            p95,
            p99,
            peak,
            metrics["pages"],
            page,
            at,
            length,
        )
        if (
            any(type(v) is not int or v < 0 for v in counts)
            or not 1 <= page <= n == metrics["pages"]
            or type(p50) not in (int, float)
            or not 0 < p50 <= p95 <= p99 <= peak == length
            or not start + page - 1 <= at < at + length <= end - (n - page)
            or not isinstance(events, list)
            or len(events) > HISTORY
            or not isinstance(slow, list)
            or len(slow) > 8
            or any(
                v is not None and type(v) is not int
                for v in (s["collections"], s["gc_ns"], longest["gc_ns"])
            )
            or (longest["owner"] is not None and type(longest["owner"]) is not bool)
        ):
            raise ValueError("invalid stall window")
        _check_events(events, _FIELDS, start, end)
        _check_events(slow, _SLOW, at, at + length)
        if any(type(e["owner"]) is not bool for e in events) or any(
            e["phase"] == "gc" or e["end_ns"] - e["start_ns"] < 1_000_000_000 for e in slow
        ):
            raise ValueError("invalid stall span")
        expected = _reduce(events, missing, start, end, page, at, length)
        if s != dict(expected, slow=slow, slow_missing=s["slow_missing"]):
            raise ValueError("inconsistent stall overlap")
    except (TypeError, AttributeError, KeyError) as exc:
        raise ValueError("missing stall evidence") from exc
