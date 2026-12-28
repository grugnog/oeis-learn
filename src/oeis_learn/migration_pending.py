"""Reconcile unfinished work against a signed visible projection without running it."""

import json
from collections import Counter
from functools import lru_cache

from . import _native, attribution, format6, matching, migration_capacity, retained, search_checkpoint, state
from .timing import CoordinatorTiming


def _same_prompt(index, entry, old):
    try:
        prompt = index.prompt(entry)
    except (KeyError, ValueError):
        return False
    return prompt and list(map(tuple, prompt)) == list(map(tuple, old))


def _pending_intents(source, target, search, cursor_state):
    """Reconcile only visible inputs. This also runs on a detached preflight queue."""
    inferred = 0
    blockers = Counter()

    def refresh(prompt, label):
        if not _same_prompt(target.index, prompt["entry"], prompt["terms"]):
            blockers[label] += 1
        else:
            prompt["revision"] = target.snapshot["revision"]

    blockers.update(migration_capacity.blockers(source))
    jobs = []
    fits = search.setdefault("ready_fits", [])
    previous = len(fits)
    seen = {fit.get("cursor") for fit in fits if isinstance(fit, dict)}
    for stage, job in search["jobs"]:
        if stage not in ("fast", "solver", "admit", "cross_admit", "visible"):
            continue  # Already a mandatory blocker. Its schema is unknown.
        prompt, cursor, subset = job["prompt"], job["cursor"], job["subset"]
        position = job.get("retry_position")
        if (type(cursor) is not int or cursor in seen or not 0 < cursor <= cursor_state[2]
                or not isinstance(subset, list) or not subset
                or any(type(i) is not int or not 0 <= i < len(prompt["terms"]) for i in subset)
                or sorted(set(subset)) != subset or type(job.get("fast_only", False)) is not bool
                or type(job.get("reserved", False)) is not bool or job.get("reserved") and stage != "cross_admit"
                or type(job.get("compare_rewrites", False)) is not bool
                or position is not None and (type(position) is not int or not 0 <= position < len(prompt["terms"])
                    or job.get("origin", {}).get("operation") != "stateful_mutation")):
            raise ValueError("incompatible pending job")
        seen.add(cursor)
        job.setdefault("origin", attribution.historical(job.get("proposal_source")))
        attribution.validate(job["origin"])
        refresh(job["prompt"], "pending_prompt_changed")
        if "model_version" not in job:
            # Legacy workers did not emit the proposing version. Preserve the
            # compatibility ceiling, and explicitly report this missing fact.
            inferred += 1
            job["model_version"] = source.summary["model_version"]
            job["origin"] = dict(job["origin"], model_version_unknown=True)
        if type(job["model_version"]) is not int or not 0 <= job["model_version"] <= source.summary["model_version"]:
            raise ValueError("incompatible pending model version")
        if stage in ("fast", "solver"):
            search_checkpoint.program(job)
            jobs.append((stage, job))
        elif stage in ("visible", "admit", "cross_admit"):
            fit = job["fit"]
            if (fit["outcome"] != "fitted" or not isinstance(fit["ground"], str)
                    or _native.tokens(fit["structure"]) != _native.tokens(job["structure"])):
                raise ValueError("incompatible pending fit")
            _native.validate_assignment(fit["structure"], fit["assignment"], fit["ground"],
                                        json.dumps(job["executable"]) if stage != "visible" else None)
            # Cross-admit contains the recipient's visible positions. The
            # producer did not serialize the source fit's subset on that job.
            origin = dict(job["origin"], converted=dict(
                stage=stage, subset=subset, retry_position=position, retry=job.get("fit_retry"),
                fast_only=job.get("fast_only", False), reserved=job.get("reserved", False),
                source_subset_known=stage != "cross_admit"))
            proposal = dict(run=source.receipt["run_id"], cursor=cursor, entry=prompt["entry"],
                            origin=origin, model_version=job["model_version"], solver=stage,
                            policy="converted-fit/v1", rng_ref=f'{source.receipt["run_id"]}/{job["cursor"]}',
                            structure=fit["structure"], assignment=fit["assignment"])
            if "executable" in job:
                proposal["executable"] = job["executable"]
            matching._validate_converted_fit(proposal, target.index)
            fits.append(proposal)
    search["jobs"] = jobs
    def check_prompt(prompt, label):
        refresh(prompt, "pending_transfer_changed" if label == "transfer recipient" else "buffered_prompt_changed")

    continuation = cursor_state[3:]
    version = source.summary["model_version"] if continuation else None
    search_checkpoint.buffers(search, continuation, version, check_prompt)
    if source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"] and previous:
        blockers["drain_ready_fits"] = previous
    return blockers, inferred, previous


def census(source, catalog):
    from copy import deepcopy
    from types import SimpleNamespace

    reader = _native.CatalogReader(str(catalog))
    class Visible:
        def prompt(self, entry):
            return json.loads(reader.prompt(entry))["terms"]

    target = SimpleNamespace(index=Visible(), snapshot=dict(revision=reader.revision))
    frozen = source.bundle["pending_search"]
    search = deepcopy({key: frozen.get(key, []) for key in ("jobs", "ready_fits", "transfer_ready")})
    search["proposal_version"] = frozen.get("proposal_version")
    cursor = deepcopy(source.bundle["catalog_order_cursor"])
    blockers, inferred, prior = _pending_intents(source, target, search, cursor)
    return dict(unknown_versions=inferred, prior_ready=prior, converted=len(search["ready_fits"])-prior,
                pending_fits=len(search["jobs"]), buffered_pages=sum(len(pages) for pages in cursor[3:]),
                blockers=dict(blockers))


def convert(source, target):
    """Retain jobs that still reference the same visible input and solver."""
    bundle = source.bundle
    search = bundle["pending_search"]
    for field in ("coverage", "ordinary_since_optional", "probed_layouts"):
        search.pop(field, None)
    draws = search.get("pending_training_examples", 0)
    # An intent has no selected examples and has consumed no RNG. Reconcile it
    # to the same eligible population the first target restore will observe.
    available, = target.db.execute("SELECT count(DISTINCT entry) FROM current_examples").fetchone() if draws else (0,)
    carried = state.reconcile_draws(draws, available)
    search["pending_training_examples"] = carried if len(carried) > 1 else sum(carried)
    blockers, inferred, previous = _pending_intents(source, target, search, bundle["catalog_order_cursor"])
    jobs, fits = search["jobs"], search["ready_fits"]
    # No revision label can prove identical signed inputs for a saved parent.
    # Current epochs have an immutable projection. The legacy archive can
    # prove entries with sealed prompts, including when only the suffix changed.
    changed = not source.publisher or source.receipt["catalog_revision"] != target.snapshot["revision"]
    changed |= bool(source.publisher and source.receipt["snapshot"] != target.snapshot["snapshot"])
    # Retain visible correction candidates only under a proven unchanged split.
    # Parent snapshots without a prompt cannot establish that proof themselves.
    dropped = 0
    old_best = len(bundle.get("best_visible", {}))
    inline = source.publisher is None and "parent_format" not in search
    if changed or inline:
        parents, timing = {}, CoordinatorTiming(False)
        @lru_cache(maxsize=512)
        def predecessor(entry):
            # Near misses have no verdict. An arbitrary historical prompt
            # can refer to an older split than the saved parent score.
            try:
                if source.publisher:
                    return source.visible.prompt(entry) if source.visible is not None else None
                row = source.db.execute("""SELECT p.value FROM clean_events e
                    JOIN clean_results r ON r.id=e.result JOIN clean_objects p ON p.id=r.prompt
                    WHERE e.entry=? AND e.generation<=? ORDER BY e.generation,e.rowid LIMIT 1""",
                    (entry, source.receipt["generation"])).fetchone()
                if row and source.previous is not None:
                    terms = json.loads(source.previous.prompt(entry))["terms"]
                    if list(map(tuple, json.loads(row[0]))) == list(map(tuple, terms)):
                        return terms
            except (KeyError, ValueError, OSError):
                pass
            return None

        if inline and "parent_blocks" in search:
            raise ValueError("missing visible parent format")
        groups = [format6.inline_batch(search)] if inline else retained.batches(search, timing)
        for group in groups:
            for entry, values in group.items():
                if changed:
                    prompt = predecessor(entry)
                    if not prompt or not _same_prompt(target.index, entry, prompt):
                        dropped += 1
                        continue
                else:
                    prompt = target.index.prompt(entry)
                parents[entry] = retained.Parents.from_checkpoint(len(prompt), *values)
        for key in ("parents", "tied_parents"):
            search.pop(key, None)
        search.update(retained.capture(parents, timing))
        if changed:
            @lru_cache(maxsize=None)
            def compatible(key):
                return key in parents or bool((old := predecessor(key)) and _same_prompt(target.index, key, old))
            bundle["best_visible"] = {k: n for k, n in bundle.get("best_visible", {}).items() if compatible(k)}
            for field in ("milestones", "decoded_history"):
                search[field] = {k: v for k, v in search.get(field, {}).items() if compatible(k)}
    return dict(jobs=len(jobs), converted=len(fits)-previous, ready_fits=len(fits), blockers=dict(blockers),
                loop_probes=getattr(source, "loop_probes", None),
                carried_draws=carried, legacy_version_unknown=inferred,
                discarded_draws=(draws if type(draws) is int else sum(draws))-sum(carried),
                dropped_parents=dropped, dropped_best=old_best-len(bundle.get("best_visible", {})),
                transfers=len(search.get("transfer_ready", [])))
