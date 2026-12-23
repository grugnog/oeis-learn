"""Full collections and page gaps must be on the same monotonic clock."""

import copy
import gc
import json
from time import monotonic_ns

import pytest

from assessment.short import stalls
from oeis_learn.timing import CoordinatorTiming


def event(start, end, owner=True):
    return dict(
        phase="sample",
        owner=owner,
        generation=2,
        native_tid=117,
        start_ns=start,
        end_ns=end,
        thread_cpu_ns=end - start,
        collected=0,
        uncollectable=0,
    )


def receipt(*events, missing=0):
    left = dict(counters={}, full_gc=dict(collections=7))
    right = dict(
        counters={},
        slow=[],
        full_gc=dict(collections=7 + len(events) + missing),
        recent_full_gc=list(events),
    )
    data = stalls.summary(left, right, 104, [4, 22, 10], 100, 150)
    m = dict(start_ns=100, end_ns=150, pages=3, page_ns=[3, 10, 22, 22, 22], stalls=data)
    stalls.validate(json.loads(json.dumps(m)))
    return m


def test_full_gc_window_excludes_setup_and_clips_both_edges():
    m = receipt(
        event(1, 80), event(96, 112), event(123, 135, False), event(149, 152), event(153, 164)
    )
    s = m["stalls"]
    assert s["collections"] == 3 and s["gc_ns"] == 25
    # The longest gap is [108, 130), including 4 + 7 ns. The rest is outside it.
    assert s["longest"] == dict(page=2, start_ns=108, ns=22, gc_ns=11, phase="sample", owner=False)
    assert "native_tid" not in json.dumps(s)
    no_gc = receipt()["stalls"]
    assert no_gc["gc_ns"] == 0 and no_gc["longest"]["phase"] is None


def test_ring_wrapping_before_the_window_is_harmless():
    left = dict(counters={}, full_gc=dict(collections=30))
    old = [event(i, i + 1) for i in range(15)]
    right = dict(
        counters={}, slow=[], full_gc=dict(collections=31), recent_full_gc=old + [event(21, 23)]
    )
    s = stalls.summary(left, right, 20, [5], 20, 25)
    assert s["collections"] == 1 and s["gc_ns"] == 2 and s["missing"] == 0
    with pytest.raises(ValueError):
        stalls.summary(left, right, 20, [6], 20, 25)


def test_impossible_gap_position_rejected_even_with_no_collection():
    m = receipt()
    m["stalls"]["longest"].update(start_ns=100)
    with pytest.raises(ValueError, match="stall"):
        stalls.validate(m)


def test_overwritten_events_are_unknown_not_zero():
    m = receipt(*(event(i, i + 1) for i in range(104, 120)), missing=1)["stalls"]
    assert len(m["events"]) == 16 and m["missing"] == 1
    assert m["collections"] is None and m["gc_ns"] is None
    assert m["longest"]["gc_ns"] is None and m["longest"]["owner"] is None


def test_offline_review_rechecks_order_overlap_totals_and_private_fields():
    sample = receipt(event(108, 121), event(121, 125))
    for change in (
        lambda s: s.update(gc_ns=1),
        lambda s: s.update(collections=True),
        lambda s: s["longest"].update(page=4),
        lambda s: s["longest"].update(ns=25),
        lambda s: s["longest"].update(start_ns=100),
        lambda s: s["longest"].update(gc_ns=1),
        lambda s: s["longest"].update(owner=1),
        lambda s: s["events"][0].update(end_ns=122),
        lambda s: s["events"][0].update(owner=0),
        lambda s: s["events"][0].update(phase="/tmp/private"),
        lambda s: s["events"][0].update(native_tid=123),
        lambda s: s.pop("events"),
        lambda s: s["events"].reverse(),
    ):
        m = copy.deepcopy(sample)
        change(m["stalls"])
        with pytest.raises(ValueError, match="stall"):
            stalls.validate(m)


def test_real_gc_matches_a_release_gap_and_no_callback_leaks():
    timing = CoordinatorTiming("summary")
    before = list(gc.callbacks)
    with timing.watch_stalls():
        left = timing.snapshot()
        start = monotonic_ns()
        with timing.span("catalog_read"):
            gc.collect(2)
        end = monotonic_ns()
        right = timing.snapshot()
    s = stalls.summary(left, right, start, [end - start], start, end)
    assert list(gc.callbacks) == before
    assert s["longest"]["phase"] == "catalog_read" and s["longest"]["owner"]
    assert 0 < s["longest"]["gc_ns"] == s["gc_ns"] <= end - start
    stalls.validate(
        dict(start_ns=start, end_ns=end, pages=1, page_ns=[1] + [end - start] * 4, stalls=s)
    )


def test_keep_slow_coordinator_phase_even_with_no_collection():
    sec = 10**9
    left = dict(counters={}, full_gc=dict(collections=0))
    slow = dict(start_ns=sec, end_ns=4 * sec, cpu_ns=123, phase="worker_select")
    right = dict(
        left,
        recent_full_gc=[],
        counters={"slow_spans": 10},
        slow=[
            dict(slow, phase="gc", native_tid=123),
            slow,
            dict(slow, start_ns=4 * sec, end_ns=5 * sec),
        ],
    )
    s = stalls.summary(left, right, 0, [sec, 3 * sec, sec], 0, 5 * sec)
    assert s["slow"] == [slow] and s["slow_missing"] == 7
    m = dict(
        start_ns=0, end_ns=5 * sec, pages=3, page_ns=[3, sec, 3 * sec, 3 * sec, 3 * sec], stalls=s
    )
    stalls.validate(m)
    s["slow"][0]["end_ns"] = sec + 1
    with pytest.raises(ValueError, match="stall"):
        stalls.validate(m)


def test_offline_peak_must_fit_the_recorded_release_distribution():
    m = receipt()
    m["pages"] = 4
    m["page_ns"] = [4, 10.5, 22, 22, 22]  # An interpolated median is valid.
    stalls.validate(m)
    m["page_ns"][2] = 23
    with pytest.raises(ValueError, match="stall"):
        stalls.validate(m)


def test_full_gc_observer_can_cover_sustained_runs():
    m = receipt(*(event(i, i + 1) for i in range(100, 140)))
    assert m["stalls"]["collections"] == 40 and m["stalls"]["missing"] == 0
    assert m["stalls"]["longest"]["gc_ns"] == 22
