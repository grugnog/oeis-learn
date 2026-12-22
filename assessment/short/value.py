"""Observe what admissions add to training, using only the owner's live objects."""

from contextlib import ExitStack
from unittest.mock import patch

ROUTES = ("admit", "cross_admit")
ADDITIONS = ("first", "reactivated", "alternative")
ELIGIBLE = (*ADDITIONS, "replacement", "unchanged")
FIELDS = (
    *ELIGIBLE,
    "ineligible",
    "triggered",
    "weight_changes",
    "draws",
    "replacement_draws",
    "weight_draws",
    "repeat_draws",
)


class ValueWindow:
    """Private benchmark observer. Never retain a program, example or sequence ID."""

    def __init__(self, app):
        self.app = app
        self.begin()

    def begin(self):
        self.rows = {stage: dict.fromkeys(FIELDS, 0) for stage in ROUTES}
        self.installed = {}
        self.repeats = {}
        self.existing = 0
        self.fanout = [0] * 5

    def __enter__(self):
        app = self.app
        pool, archive = app.workers, app.archive
        publish, sample = pool.publish_audit, archive.sample_examples
        accept = app.accept_hits

        def publishing(stage, job, evidence):
            counts = self.rows[stage]
            if not evidence["qualification"]["eligible"]:
                counts["ineligible"] += 1
                return publish(stage, job, evidence)

            entry, structure = evidence["entry"], evidence["structure"]
            previous = archive.examples.get(entry)
            old = previous.get(structure) if previous else None
            known = entry in app.events.best
            due = app.learn_due
            result = publish(stage, job, evidence)
            new = archive.examples[entry][structure]
            # The archive uses object identity for both the ordinary and
            # stateful sample lists. A new binding can preserve all row values.
            if old is new:
                counts["unchanged"] += 1
                self.repeats.setdefault(id(new), set()).add(stage)
            else:
                replaced = old is not None
                weight = replaced and old[2] != new[2]
                if replaced:
                    self.installed.pop(id(old), None)
                    self.repeats.pop(id(old), None)
                    counts["replacement"] += 1
                    counts["weight_changes"] += weight
                elif previous is not None:
                    counts["alternative"] += 1
                else:
                    counts["reactivated" if known else "first"] += 1
                self.installed[id(new)] = (stage, replaced, weight)
            counts["triggered"] += int(not due and app.learn_due)
            return result

        def sampling(rng, limit):
            for entry, row in sample(rng, limit):
                owner = self.installed.get(id(row))
                if owner is None:
                    self.existing += 1
                else:
                    stage, replaced, weight = owner
                    counts = self.rows[stage]
                    counts["draws"] += 1
                    counts["replacement_draws"] += replaced
                    counts["weight_draws"] += weight
                # A repeat observes the row without becoming its producer.
                # Either or both routes can have observed the same example.
                for stage in self.repeats.get(id(row), ()):
                    self.rows[stage]["repeat_draws"] += 1
                yield entry, row

        def accepting(job, executable, probe, visible_counts):
            if not probe["hits"]:
                return accept(job, executable, probe, visible_counts)
            before = app.match_metrics["checks_submitted"]
            result = accept(job, executable, probe, visible_counts)
            self.fanout[app.match_metrics["checks_submitted"] - before] += 1
            return result

        with ExitStack() as stack:
            stack.enter_context(patch.object(pool, "publish_audit", publishing))
            stack.enter_context(patch.object(archive, "sample_examples", sampling))
            stack.enter_context(patch.object(app, "accept_hits", accepting))
            self.stack = stack.pop_all()
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def results(self):
        return dict(
            **{k: v.copy() for k, v in self.rows.items()},
            existing_draws=self.existing,
            fanout=self.fanout.copy(),
        )


def _count(n):
    return type(n) is int and n >= 0


def validate(metrics):
    """Join exposure with publications, and fan-out with submissions, separately."""
    try:
        v, coverage = metrics["value"], metrics["coverage"]
        bins = v["fanout"]
        probes = coverage["hit_probes"]
        submitted = coverage["matching"]["checks_submitted"]
        first = metrics["events"]["first_ids"]
        if (
            set(v) != {*ROUTES, "existing_draws", "fanout"}
            or type(bins) is not list
            or len(bins) != 5
            or not all(
                map(
                    _count,
                    [*bins, v["existing_draws"], metrics["examples"], first, probes, submitted],
                )
            )
            or sum(bins) != probes
            or sum(i * n for i, n in enumerate(bins)) != submitted
        ):
            raise ValueError("invalid training exposure or recipient counts")
        for stage in ROUTES:
            row = v[stage]
            work = coverage["work"][stage]
            if set(row) != set(FIELDS) or not all(map(_count, row.values())):
                raise ValueError("invalid training exposure fields")
            added = sum(row[k] for k in ADDITIONS)
            eligible = sum(row[k] for k in ELIGIBLE)
            if (
                not _count(work.get("eligible", 0))
                or not _count(work.get("published", 0))
                or eligible != work.get("eligible", 0)
                or eligible + row["ineligible"] != work.get("published", 0)
                or row["triggered"] > added
                or row["weight_changes"] > row["replacement"]
                or not row["weight_draws"] <= row["replacement_draws"] <= row["draws"]
                or (row["weight_draws"] and not row["weight_changes"])
                or (row["replacement_draws"] and not row["replacement"])
                or (row["draws"] > row["replacement_draws"] and not added)
                or row["repeat_draws"] > metrics["examples"]
                or (row["repeat_draws"] and not row["unchanged"])
            ):
                raise ValueError("inconsistent archive exposure")
        if (
            v["existing_draws"] + sum(v[k]["draws"] for k in ROUTES) != metrics["examples"]
            or sum(v[k]["first"] for k in ROUTES) != first
        ):
            raise ValueError("unreconciled training examples or first discoveries")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("missing archive exposure") from exc
