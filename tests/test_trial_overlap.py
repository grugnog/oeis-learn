from collections import Counter
from types import SimpleNamespace

import pytest


def audits(count):
    for i in range(count):
        for stage in ("admit", "cross_admit"):
            # Each pair shares a cursor. Later bursts need the same reservations.
            yield (
                stage,
                {
                    "_trial": 2000 + 2 * i + (stage == "cross_admit"),
                    "cursor": i,
                    "prompt": {"entry": str(i % 8)},
                    "reserved": stage == "cross_admit" and i % 8 < 2,
                },
            )


class Pool:
    """Keep the first cross assignments active while the owner refills the direct queue."""

    catalog = None

    def __init__(self, workers, mode):
        self.mode = mode
        self.ordinary_since_optional = int(mode == "fair") * 8
        self.slots = [
            SimpleNamespace(lane="check", process=SimpleNamespace(pid=i), active=[])
            for i in range(workers)
        ]
        self.flow = Counter()
        self.timing = SimpleNamespace(
            handoffs=SimpleNamespace(
                observe=lambda *a: None, dispatched=lambda *a: None, reply=lambda *a: None
            )
        )
        self.pending = []
        self.queued = []
        self.reserved_recipients = set()
        self.tick = 0

    def depth(self, *stages):
        return sum(not stages or s in stages for s, _ in self.pending)

    def submit(self, stage, job):
        if job["reserved"]:
            entry = job["prompt"]["entry"]
            assert entry not in self.reserved_recipients
            self.reserved_recipients.add(entry)
        self.pending.append((stage, job))
        self.queued.append((stage, job))
        assert len(self.reserved_recipients) <= 2
        assert self.depth("cross_admit") - len(self.reserved_recipients) <= 6

    def poll(self, interval):
        probe = self.timing.handoffs
        self.tick += 100
        if self.tick == 100 and self.mode in ("fair", "starved"):
            # One fair optional assignment, or enough optional assignments
            # to leave the last eligible direct job waiting a full poll.
            ahead = 1 if self.mode == "fair" else len(self.slots) - 7
            self.queued.sort(key=lambda p: (p[0] == "admit" or p[1]["cursor"] >= ahead, p[0]))
        else:
            self.queued.sort(key=lambda p: p[0])
        for slot in self.slots:
            if slot.active or not self.queued:
                continue
            slot.stage, job = self.queued.pop(0)
            slot.active = [job]
            probe.dispatched(slot, slot.active)
            late = self.mode == "separate" and slot.stage == "cross_admit"
            slot.start = self.tick - (40 if late else 80)
            probe.reply(slot, "started", job["cursor"], slot.start)
        results = []
        for slot in self.slots:
            if not slot.active:
                continue
            stage = slot.stage
            if stage == "cross_admit" and (
                self.tick == 100
                or (self.mode == "starved" and self.tick == 200 and slot.active[0]["cursor"] == 0)
            ):
                continue
            end = self.tick - (20 if stage == "cross_admit" else 60)
            if self.mode == "separate" and slot.start < 100:
                end = slot.start + 20
            probe.reply(slot, "done", [None], end)
            probe.observe(stage, "native_ns", end - slot.start)
            (job,) = slot.active
            self.publish_audit(stage, job, {})
            slot.active = []
            self.pending.remove((stage, job))
            if job["reserved"]:
                self.reserved_recipients.remove(job["prompt"]["entry"])
            results.append((stage, job, None, None))
        return results


def run_load(monkeypatch, workers, mode, *, jobs=None, width=8):
    from assessment import trial_device
    from oeis_learn import _native

    pool = Pool(workers, mode)
    monkeypatch.setattr(trial_device, "time", SimpleNamespace(monotonic_ns=lambda: pool.tick))
    monkeypatch.setattr(_native, "CatalogReader", lambda catalog: None)
    monkeypatch.setattr(
        trial_device, "audit_check", lambda reader, stage, key, *a: ([key, stage], [0] * 3)
    )
    result = trial_device.audit_trial(pool, audits(16) if jobs is None else jobs, 16, width)
    assert not pool.pending and not pool.reserved_recipients
    return result


@pytest.mark.parametrize("workers", [12, 14])
@pytest.mark.parametrize(
    "mode, expected",
    [("together", "pass"), ("fair", "pass"), ("separate", "uncertain"), ("starved", "failed")],
)
def test_burst_load_uses_service_intersections_and_real_priority(monkeypatch, workers, mode, expected):
    audit = run_load(monkeypatch, workers, mode)
    from assessment.trial_overlap import overlap_guard

    assert overlap_guard(audit, 8, workers) == expected
    assert [k for k, _ in audit["checks"]] == list(range(2000, 2032))
    first, second = audit["overlap"]
    assert first["direct"] == second["direct"] == 8
    assert first["cross"] + second["cross"] == 16
    assert second["deferred"][1]
    if mode == "separate":
        # A reply in transit must not count as executing in parallel.
        assert first["overlap"] == second["overlap"] == 0
    else:
        assert first["overlap"] == second["overlap"] == 8
        assert second["carried"] > 0
    assert bool(first["bypass"][0]) == (mode == "starved")
    if mode == "starved":
        assert first["wait"][0] > second["wait"][0] and first["deferred"][0]


@pytest.mark.parametrize("width", [1, 8])
@pytest.mark.parametrize("stage", ["admit", "cross_admit", None])
def test_missing_routes_are_valid_but_cannot_support_load(monkeypatch, stage, width):
    from assessment.trial_overlap import overlap_guard

    jobs = [(s, j) for s, j in audits(12) if s == stage]
    audit = run_load(monkeypatch, 12, "together", jobs=jobs, width=width)
    assert overlap_guard(audit, width, 12) == "uncertain"
    assert len(audit["checks"]) == len(jobs)


def test_sparse_control_does_not_require_carry(monkeypatch):
    from assessment.trial_overlap import overlap_guard

    audit = run_load(monkeypatch, 12, "separate", width=1)
    assert overlap_guard(audit, 1, 12) == "pass"
    assert all(r["carried"] == 0 for r in audit["overlap"])


def test_stale_owner_receipt_and_isolated_overlaps_do_not_establish_sustained_load():
    from assessment.trial_overlap import AuditOverlap, overlap_guard

    probe = AuditOverlap(8, 0)
    for i in (0, 100):
        batch = [("cross_admit", {"_trial": i})]
        batch.extend(("admit", {"_trial": i + j}) for j in range(1, 9))
        probe.release(batch, 1, 0, False, False)
        probe.start(i, i + 10, i)
        # In the second offer the previous receipt is pending at the owner.
        # Its work finishes before any direct request in that burst arrives.
        probe.finish(i, i + 110)
        for _, item in batch[1:]:
            key = item["_trial"]
            probe.start(key, i + 40, i + 20)
            probe.finish(key, i + 60)
    rows = probe.evidence()
    assert [r["overlap"] for r in rows] == [8, 8]
    assert [r["carried"] for r in rows] == [0, 0]
    audit = {
        "errors": 0,
        "overlap": rows,
        "samples": {
            "admit.arrival_ns": [16],
            "cross_admit.arrival_ns": [2],
            "admit.wait_ns": [16, 20, 20, 20, 20],
            "cross_admit.wait_ns": [2, 10, 10, 10, 10],
        },
    }
    assert overlap_guard(audit, 8, 12) == "uncertain"


def test_partial_last_burst_cannot_support_the_load_alone(monkeypatch):
    from assessment.trial_overlap import overlap_guard

    audit = run_load(monkeypatch, 12, "together", jobs=audits(15))
    assert [r["direct"] for r in audit["overlap"]] == [8, 7]
    assert overlap_guard(audit, 8, 12) == "uncertain"


@pytest.mark.parametrize(
    "changes",
    [
        {"direct": 7},
        {"cross": 0},
        {"reserved": 3},
        {"general": 7},
        {"overlap": 9},
        {"carried": 1},
        {"wait": [9999, 9999]},
        {"deferred": [-1, 0]},
        {"bypass": [True, 0]},
    ],
)
def test_impossible_load_evidence_fails_closed(monkeypatch, changes):
    from assessment.trial_overlap import overlap_guard

    audit = run_load(monkeypatch, 14, "together")
    audit["overlap"][0].update(changes)
    with pytest.raises(ValueError):
        overlap_guard(audit, 8, 14)


@pytest.mark.parametrize("native", [False, True])
def test_admission_probe_reconciles_real_batches_and_reused_recipients(catalog, monkeypatch, native):
    import json
    from contextlib import closing

    from assessment.trial_device import audit_trial
    from assessment.trial_overlap import overlap_guard
    from assessment.trial_replay import expected_attempts
    from assessment.trial_review import verify_checks
    from oeis_learn import _native
    from oeis_learn.native_workers import NativeWorkers
    from oeis_learn.timing import CoordinatorTiming
    from oeis_learn.workers import Workers

    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    root = catalog({"A000001": [(n, n) for n in range(-3, 24)]})
    reader = _native.CatalogReader(str(root))
    structure = "(program (return $index))"
    prompt = json.loads(reader.prompt("A000001"))
    executable = json.loads(_native.frozen_package(structure, []))
    fit = {"structure": structure, "assignment": []}
    tape = [(s, dict(j, prompt=prompt, executable=executable, fit=fit)) for s, j in audits(17)]
    original = [(s, {k: v for k, v in j.items() if k != "_trial"}) for s, j in tape]
    expected = expected_attempts(
        [("fast", {})] * 2000 + original, {"waves": [2000], "warm_jobs": 0, "audit_count": 17}
    )["suffix"]
    cls = NativeWorkers if native else Workers
    with closing(
        cls(
            str(root),
            fast_workers=1,
            solver_workers=1,
            check_workers=2,
            timing=CoordinatorTiming(True),
        )
    ) as pool:
        audit = audit_trial(pool, tape, 17, 8)
        assert not pool.depth() and not pool.reserved_recipients
    verify_checks(audit["checks"], expected)
    assert overlap_guard(audit, 8, 2) in ("uncertain", "pass")
    assert sum(r["deferred"][1] for r in audit["overlap"]) > 0


def test_diagnostic_interval_includes_owner_collection_but_excludes_oracle(monkeypatch):
    from assessment import trial_device
    from oeis_learn import _native

    pool = Pool(2, "together")
    finished = []

    def clock():
        # The owner is descheduled between the last poll and reading its reply.
        return pool.tick + (1_000 if pool.tick >= 200 else 0)

    def verify(reader, stage, key, *args):
        assert finished == [1_200]
        pool.tick += 10_000
        return [key, stage], [0] * 3

    monkeypatch.setattr(trial_device, "time", SimpleNamespace(monotonic_ns=clock))
    monkeypatch.setattr(_native, "CatalogReader", lambda catalog: None)
    monkeypatch.setattr(trial_device, "audit_check", verify)
    result = trial_device.audit_trial(
        pool, audits(1), 1, 8, on_collected=lambda: finished.append(clock())
    )
    assert result["samples"]["cross_admit.arrival_ns"][-1] == finished[0] == 1_200
    assert pool.tick == 20_200
