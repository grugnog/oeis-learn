"""Reconcile unfinished work against a signed visible projection without running it."""

from collections import Counter
from functools import lru_cache

from . import attribution, migration_capacity, retained, search_checkpoint, state
from .timing import CoordinatorTiming


def _same_prompt(index, entry, old):
    try:
        prompt = index.prompt(entry)
    except (KeyError, ValueError):
        return False
    return prompt and list(map(tuple, prompt)) == list(map(tuple, old))


def _pending_intents(source, target, search, cursor_state):
    """Reconcile only visible inputs of pending jobs."""
    blockers = Counter()

    def refresh(prompt, label):
        if not _same_prompt(target.index, prompt["entry"], prompt["terms"]):
            blockers[label] += 1
        else:
            prompt["revision"] = target.snapshot["revision"]

    blockers.update(migration_capacity.blockers(source))
    jobs = []
    fits = search.setdefault("ready_fits", [])
    seen = {fit.get("cursor") for fit in fits if isinstance(fit, dict)}
    for stage, job in search["jobs"]:
        if stage not in ("fast", "solver"):
            continue  # Already a mandatory blocker. Its schema is unknown.
        prompt, cursor, subset = job["prompt"], job["cursor"], job["subset"]
        position = job.get("retry_position")
        if (type(cursor) is not int or cursor in seen or not 0 < cursor <= cursor_state[2]
                or not isinstance(subset, list) or not subset
                or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                or sorted(set(subset)) != subset or type(job.get("fast_only", False)) is not bool
                or job.get("reserved", False) is not False
                or type(job.get("compare_rewrites", False)) is not bool
                or position is not None and (type(position) is not int or not 0 <= position < len(prompt["terms"])
                    or job.get("origin", {}).get("operation") != "stateful_mutation")):
            raise ValueError("incompatible pending job")
        seen.add(cursor)
        attribution.validate(job["origin"])
        refresh(job["prompt"], "pending_prompt_changed")
        if type(job.get("model_version")) is not int or not 0 <= job["model_version"] <= source.summary["model_version"]:
            raise ValueError("incompatible pending model version")
        search_checkpoint.program(job)
        jobs.append((stage, job))
    search["jobs"] = jobs

    def check_prompt(prompt, label):
        refresh(prompt, "pending_transfer_changed" if label == "transfer recipient" else "buffered_prompt_changed")

    continuation = cursor_state[3:]
    version = source.summary["model_version"] if continuation else None
    search_checkpoint.buffers(search, continuation, version, check_prompt)
    if source.receipt["snapshot"] != target.snapshot["snapshot"] and fits:
        blockers["drain_ready_fits"] = len(fits)
    return blockers


def convert(source, target):
    """Retain jobs that still reference the same visible input and solver."""
    bundle = source.bundle
    search = bundle["pending_search"]
    draws = search.get("pending_training_examples", 0)
    # An intent has no selected examples and has consumed no RNG. Reconcile it
    # to the same eligible population the first target restore will observe.
    available, = target.db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone() if draws else (0,)
    carried = state.reconcile_draws(draws, available)
    search["pending_training_examples"] = carried if len(carried) > 1 else sum(carried)
    blockers = _pending_intents(source, target, search, bundle["catalog_order_cursor"])
    jobs, fits = search["jobs"], search["ready_fits"]
    changed = (source.receipt["catalog_revision"] != target.snapshot["revision"]
               or source.receipt["snapshot"] != target.snapshot["snapshot"])
    # Retain visible correction candidates only under a proven unchanged split.
    # Parent snapshots without a prompt cannot establish that proof themselves.
    dropped = 0
    old_best = len(bundle.get("best_visible", {}))
    if changed:
        parents, timing = {}, CoordinatorTiming(False)

        @lru_cache(maxsize=None)
        def compatible(entry):
            try:
                old = source.visible.prompt(entry) if source.visible is not None else None
            except (KeyError, ValueError, OSError):
                return False
            return bool(old and _same_prompt(target.index, entry, old))

        for group in retained.batches(search, timing):
            for entry, values in group.items():
                if compatible(entry):
                    parents[entry] = retained.Parents.from_checkpoint(len(target.index.prompt(entry)), *values)
                else:
                    dropped += 1
        search.update(retained.capture(parents, timing))
        bundle["best_visible"] = {k: n for k, n in bundle.get("best_visible", {}).items() if compatible(k)}
        for field in ("milestones", "decoded_history"):
            search[field] = {k: v for k, v in search.get(field, {}).items() if compatible(k)}
    return dict(jobs=len(jobs), ready_fits=len(fits), blockers=dict(blockers),
                carried_draws=carried,
                discarded_draws=(draws if type(draws) is int else sum(draws))-sum(carried),
                dropped_parents=dropped, dropped_best=old_best-len(bundle.get("best_visible", {})),
                transfers=len(search.get("transfer_ready", [])))
