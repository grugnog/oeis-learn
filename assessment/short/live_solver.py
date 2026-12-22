"""cvc5-first application adapter for the opt-in comparison on private copies."""

from collections import Counter
from contextlib import contextmanager
from unittest.mock import patch

from ..solver import policies

CANDIDATE = "cv100_z3"
CONFIG = policies.plans()[CANDIDATE][1]
SECONDS = 30
COUNTS = {"completed", "cvc5_calls", "z3_calls", "fallbacks", "rescued", "cvc5_overruns"}


def fit(job):
    """Use only the visible subset. The slot watchdog owns the hard deadline."""
    source = job["structure"]
    selected = [job["prompt"]["terms"][i] for i in job["subset"]]
    result = policies.fit(CONFIG, source, selected, SECONDS)
    first, *fallback = result["attempts"]
    fitted = result["outcome"] == "fitted"
    if fitted and first["calls"] and not fallback:
        # A new engine's model must actually solve the selected indices before
        # it can reach the learner. Normal scoring and qualification follow.
        from ..trial_fitting import verify

        case = dict(structure=source, terms=selected, subset=list(range(len(selected))))
        if verify(case, result["assignment"])["status"] != "verified":
            raise ValueError("invalid cvc5 binding")
    answer = dict(
        outcome=result["outcome"],
        structure=result.get("structure", source),
        assignment=result["assignment"] if fitted else [],
        ground=result["ground"] if fitted else None,
    )
    return answer, dict(
        cvc5_calls=first["calls"],
        z3_calls=fallback[0]["calls"] if fallback else 0,
        fallbacks=int(bool(fallback)),
        rescued=int(bool(fallback) and fitted),
        cvc5_overruns=int(first["overrun_ns"] > 0),
    )


def worker(pipe, catalog, handler, *, indexed):
    """Installed only inside a fresh benchmark worker, including replacements."""
    from oeis_learn import workers

    from ..cache_trial.pool import _worker

    if handler is not workers.native_stage:
        return _worker(pipe, catalog, handler, config=None, indexed=indexed)

    def stage(reader, name, jobs):
        if name != "solver":
            return handler(reader, name, jobs)
        # Charge first import to this worker, outside the cooperative 100 ms.
        import cvc5  # noqa: F401

        return [fit(job) for job in jobs]

    # Preserve the native handler identity used to select fast batch callbacks,
    # indexed visible scoring, independent audits and stateful verification.
    with patch.object(workers, "native_stage", stage):
        _worker(pipe, catalog, stage, config=None, indexed=indexed)


class Activity:
    """Count only received completions. Killed jobs remain in stage failures."""

    def __init__(self):
        self.begin()

    def begin(self):
        self.counts = Counter({k: 0 for k in COUNTS})
        self.outcomes = Counter()

    @contextmanager
    def observe(self, pool):
        receive = pool.receive

        def receiving(slot, event, data, error):
            if event == "done" and slot.stage == "solver" and slot.active:
                if not isinstance(data[0], tuple):
                    raise ValueError(f"missing solver policy receipt ({error})")
                # Strip diagnostics before any owner callback or downstream job.
                answer, counts = data[0]
                data[0] = answer
                self.outcomes[answer["outcome"]] += 1
                self.counts["completed"] += 1
                self.counts.update(counts)
            return receive(slot, event, data, error)

        with patch.object(pool, "receive", receiving):
            yield

    def results(self):
        return dict(self.counts, outcomes=dict(self.outcomes))


def validate_activity(metrics):
    """Check solver evidence without importing the learner or either engine."""
    from ..trial_fitting import FIT_OUTCOMES

    if metrics.get("solver", "z3") == "z3":
        if "solver_activity" in metrics:
            raise ValueError("unexpected solver challenger activity")
        return
    try:
        s = metrics["solver_activity"]
        outcomes = s["outcomes"]
        stage = metrics["stages"]["solver"]
        if (
            metrics["solver"] != CANDIDATE
            or set(s) != COUNTS | {"outcomes"}
            or set(outcomes) - (FIT_OUTCOMES - {"needs_solver"} | {"timeout"})
            or any(
                type(v) is not int or v < 0 for v in [*(s[k] for k in COUNTS), *outcomes.values()]
            )
            or stage["failed"]
            or s["completed"] != stage["completed"]
            or sum(outcomes.values()) != s["completed"]
            or max(s["cvc5_calls"], s["fallbacks"], s["cvc5_overruns"]) > s["completed"]
            or s["z3_calls"] > s["fallbacks"]
            or s["rescued"] > min(s["fallbacks"], outcomes.get("fitted", 0))
        ):
            raise ValueError("inconsistent solver activity")
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("missing solver activity") from exc
