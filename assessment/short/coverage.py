"""Owner-only audit observations for the combined screen, with no new wire messages."""

from collections import Counter
from contextlib import contextmanager
from time import monotonic_ns
from unittest.mock import patch

from oeis_learn import OPTIONAL_AUDIT_CAPACITY
from scripts.profile_report import delta

from ..trial_device import summary_ns

AUDITS = ("admit", "cross_admit")
LANES = ("general", "reserved")


class AuditWindow:
    def __init__(self, *, delay=False):
        self.delay = delay
        self.pending = {}
        self.begin()

    def begin(self, stamp=None, depth=0):
        # Keep actual arrivals and starts across the warm-up cut. Bucket waits
        # by owner exit, so every observed audit has a known denominator.
        self.waits = {stage: [] for stage in AUDITS}
        self.unknown = Counter()
        self.parts = {stage: [] for stage in AUDITS}
        self.blocked = Counter()
        self.published = Counter()
        self.hit_probes = 0
        self.work = {stage: Counter() for stage in AUDITS}
        self.depth_ns = [0] * (OPTIONAL_AUDIT_CAPACITY + 1)
        self.since, self.depth = stamp, depth

    def advance(self, stamp, change):
        # Track queued plus assigned work at the only points it changes.
        # A dispatch or an untouched requeue does not release capacity.
        if self.since is not None:
            # A replacement audit can return after another job took the
            # opening. The last bin records full or higher, without
            # imposing a second admission policy on failure recovery.
            self.depth_ns[min(self.depth, OPTIONAL_AUDIT_CAPACITY)] += stamp - self.since
            self.since = stamp
            self.depth += change
            if self.depth < 0:
                raise ValueError("unexpected cross audit depth")

    @contextmanager
    def observe(self, app):
        pool = app.workers
        track, receive, publish = pool.track_audit, pool.receive, pool.publish_audit
        accept = app.accept_hits

        def tracking(stage, job, change):
            track(stage, job, change)
            if stage not in AUDITS:
                return
            stamp = monotonic_ns()
            if stage == "cross_admit":
                self.advance(stamp, change)
            key = (stage, id(job))
            if change > 0:
                self.pending[key] = (stamp, None, None)
            else:
                _, wait, queued = self.pending.pop(key, (None, None, None))
                if wait is None:
                    # A restored audit or a failure before its first start.
                    self.unknown[stage] += 1
                else:
                    self.waits[stage].append(wait)
                    if queued is not None:
                        self.parts[stage].append((queued, wait - queued))

        def receiving(slot, event, data, error):
            if event == "started" and slot.stage in AUDITS and slot.active:
                key = (slot.stage, id(slot.active[0]))
                if key in self.pending:
                    arrival, _, _ = self.pending[key]
                    # 'started' already carries the child's monotonic timestamp.
                    # assigned_at belongs to the entire batch. Waiting for
                    # earlier siblings is part of assignment-to-start.
                    assigned = slot.assigned_at if self.delay else None
                    queued = (
                        assigned - arrival
                        if assigned is not None and arrival <= assigned <= error
                        else None
                    )
                    self.pending[key] = (arrival, error - arrival, queued)
            return receive(slot, event, data, error)

        def publishing(stage, job, evidence):
            work = self.work[stage]
            work["published"] += 1
            work["checked_positions"] += len(evidence["checked_indices"])
            work["eligible"] += int(evidence["qualification"]["eligible"])
            comparison = evidence["rewrite"]["coverage"]
            if comparison["mode"] in ("fresh", "reused"):
                work[comparison["mode"] + "_positions"] += (
                    comparison["published"] + comparison["supplemental"]
                )
            publish(stage, job, evidence)
            if stage == "cross_admit":
                self.published["reserved" if job.get("reserved") else "general"] += 1

        def accepting(job, executable, probe, visible_counts):
            hits = probe["hits"]
            if not hits:
                return accept(job, executable, probe, visible_counts)
            self.hit_probes += 1
            before = app.match_metrics["capacity_skips"]
            accept(job, executable, probe, visible_counts)
            skips = app.match_metrics["capacity_skips"] - before
            if not skips:
                return
            # The owner schedules priority recipients first. Once capacity
            # rejects a hit, no later recipient can enter in this call. No
            # completion interleaves, and admitted hits are now pending.
            depth = self.depth if self.since is not None else pool.depth("cross_admit")
            full = depth >= OPTIONAL_AUDIT_CAPACITY
            self.blocked["full" if full else "general_only"] += skips
            self.blocked["reserve_eligible"] += sum(
                entry not in app.archive.examples
                and entry not in pool.reserved_recipients
                and pool.audit_key(entry, job["fit"]) not in pool.pending_audits
                for terms, entries in hits
                if len(terms) == 20
                for entry in entries
            )

        with (
            patch.object(pool, "track_audit", tracking),
            patch.object(pool, "receive", receiving),
            patch.object(pool, "publish_audit", publishing),
            patch.object(app, "accept_hits", accepting),
        ):
            yield self

    def _delay(self, stage, waits):
        parts = self.parts[stage]
        # Split the same slow jobs. Adding two independent p95s would be wrong.
        tail = [pair for pair in parts if sum(pair) >= waits[2]]
        return dict(
            queue_ns=summary_ns([a for a, _ in parts]),
            assigned_ns=summary_ns([b for _, b in parts]),
            unknown=waits[0] - len(parts),
            tail=[len(tail), sum(a for a, _ in tail), sum(b for _, b in tail)],
        )

    def results(self, left, right, summary, end):
        self.advance(end, 0)
        if self.depth != right["pending_by_stage"]["cross_admit"]:
            raise ValueError("unreconciled cross audit depth")
        matching = {
            k: v - left["matching_metrics"][k] for k, v in right["matching_metrics"].items()
        }
        waits = {k: summary_ns(self.waits[k]) for k in AUDITS}
        return dict(
            **({"delay": {k: self._delay(k, waits[k]) for k in AUDITS}} if self.delay else {}),
            matching=matching,
            cross_depth_ns=self.depth_ns,
            work={k: dict(v) for k, v in self.work.items()},
            hit_probes=self.hit_probes,
            blocked={k: self.blocked[k] for k in ("general_only", "full", "reserve_eligible")},
            lanes={
                k: dict(
                    delta(left["recipient_audits"][k], right["recipient_audits"][k]),
                    published=self.published[k],
                )
                for k in LANES
            },
            wait_ns=waits,
            unknown_waits={k: self.unknown[k] for k in AUDITS},
            retries={
                k: summary["retries"].get("proposal.subset_retry." + k, 0)
                for k in ("fast", "solver")
            },
        )
