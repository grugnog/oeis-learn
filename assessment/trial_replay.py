"""Ordered, private inputs and first divergent field for controlled comparisons."""

from pathlib import Path
from random import Random

from .sampler_files import atomic_output
from .trial_records import canonical, digest

CONGESTED = ((14000, 20000), (45000, 51000), (155000, 162000))
SPLIT = (2, 12, 12)


def workload(inputs, *, source="fixture", split=SPLIT, diagnostic=False, **settings):
    return dict(
        source=source,
        ordered=digest(inputs),
        split=list(split),
        batches=[64, 32],
        regions=[list(pair) for pair in CONGESTED],
        seeds=[731],
        cache="fresh copy",
        writer="reference",
        fitting="z3",
        clock="diagnostic" if diagnostic else "active",
        tolerance=0,
        changes=[],
        **settings,
    )


def _first(a, b, path):
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        for k in sorted(a.keys() | b.keys(), key=canonical):
            child = f"{path}.{k}"
            if k not in a or k not in b:
                return child
            if (field := _first(a[k], b[k], child)) is not None:
                return field
        if canonical(list(a.keys())) != canonical(list(b.keys())) and canonical(a) != canonical(b):
            return path
    elif isinstance(a, (list, tuple)):
        for i, (left, right) in enumerate(zip(a, b)):
            if (field := _first(left, right, f"{path}[{i}]")) is not None:
                return field
        if len(a) != len(b):
            return f"{path}[{min(len(a), len(b))}]"
    elif canonical(a) != canonical(b):
        return path


def compare(a, b, directory=None):
    field = _first(a, b, "")
    if field is None:
        return None
    case = digest([a, b])
    if directory:
        with atomic_output(Path(directory) / case) as stream:
            stream.write(canonical([a, b]))
    return dict(field=field, case=case)


def fixed_replay():
    """Fixed signed positions, legal programs, duplicates and external completion order."""
    from oeis_learn import _native

    rng = Random(731)
    page = ["$index", "(int 0)", "(add $index (int 1))", "$index"] * 2
    pending = list(range(len(page)))
    events = []
    for tick, cursor in enumerate((1, 0, 2, 4, 3, 7, 6, 5)):
        draw = rng.randrange(len(page))
        program = f"(program (return {page[draw]}))"
        pending.remove(cursor)
        result = _native.execute(program, [str(cursor - 3)])
        events.append(
            dict(
                cursor=cursor,
                structure=program,
                draw=draw,
                result=result,
                source="independent",
                indices=[cursor - 3],
                bindings=[],
                logical=tick,
                pending=pending.copy(),
                version=0,
                save=digest(rng.getstate()),
            )
        )
    return events


def historical(summary):
    """Keep worker service available independently of optional attribution."""
    w = summary["windows"]["system"]
    kinds = {r["kind"] for r in summary["diagnostics"]}
    missing = {}
    if "native" not in kinds:
        missing["native"] = "no decoded samples"
    if not any(r.get("measured_bytes") for r in summary["capacity"]):
        missing["traffic"] = "no usable measured counter"
    if not w.get("between_pauses"):
        missing["between_pauses"] = "incomplete pause boundaries"
    return dict(
        service_ns={k: row.get("service_ns") for k, row in w["stages"].items()},
        rate=w["proposals_per_second"],
        missing=missing,
    )


def matched(left, right):
    """Service can overlap elapsed time, so it never enters the exposure denominator."""
    return all(left.get(field) and left[field] == right.get(field) for field in ("split", "region"))


def capture(catalog, state, device, path, plan):
    """One contiguous private reference stream, including unselected and failed jobs."""
    import time
    from collections import Counter
    from contextlib import closing
    from copy import deepcopy

    from oeis_learn.run import Run

    from .sampler_files import file_digest, write_json
    from .trial_fitting import population
    from .trial_workstation import ROUTES

    fast, solver, check = plan["split"]
    start = time.monotonic_ns()
    with closing(
        Run(
            catalog,
            state,
            device,
            fast_workers=fast,
            solver_workers=solver,
            check_workers=check,
            training_batch_size=32,
            proposal_batch_size=64,
            archive_transfer=True,
            cross_target_matching=True,
            solver_fit_seconds=plan["limit"],
        )
    ) as run:
        run.drain()
        run.drain(learn=False)
        # Freeze before any outcome can influence inclusion in either population.
        jobs = []
        completed = []
        submit = run.workers.submit
        accept = run.accept_results

        def enqueue(stage, job):
            jobs.append((stage, deepcopy(job), run.submitted, run.training_metrics["released_pages"]))
            submit(stage, job)

        def settle(results):
            for stage, job, value, error in results:
                completed.append((stage, job["cursor"], job.get("subset"), value, error))
            accept(results)

        run.workers.submit = enqueue
        run.accept_results = settle
        before = run.solver_capacity_skips
        base = run.training_metrics["released_pages"]
        for _ in range(10000):
            if run.training_metrics["released_pages"] - base >= plan["capture_pages"]:
                break
            run.batch()
        run.drain()
        run.drain(learn=False)
        pages = run.training_metrics["released_pages"] - base
        if not jobs or len(jobs) != len(completed) or pages != plan["capture_pages"]:
            raise ValueError("incomplete private capture")
        rng = Random(plan["seed"])
        archive = run.archive
        examples = [
            (entry, rng.choice(archive.training_rows[entry]))
            for entry in rng.choices(archive.entry_ids, k=32)
        ]
        prompts = [job["prompt"] for stage, job, *_ in jobs if stage == "fast"]

        # This file never enters the portable archive. No pickled interpreter objects.
        def safe(value):
            if isinstance(value, bytes):
                return {"__trial_bytes__": value.hex()}
            if isinstance(value, dict):
                return {k: safe(v) for k, v in value.items()}
            if isinstance(value, (tuple, list)):
                return [safe(v) for v in value]
            return value

        fitting = population(jobs, completed)
        if fitting["skips"] != run.solver_capacity_skips - before:
            raise ValueError("unreconciled solver capacity skips")
        write_json(
            path,
            safe(
                dict(
                    jobs=jobs,
                    completed=completed,
                    fitting=fitting,
                    examples=examples,
                    revision=archive.revision,
                    prompts=[prompts[i % len(prompts)] for i in range(64)],
                )
            ),
        )
        counts = Counter(j[0] for j in jobs)
        m = dict(
            routes={k: counts[k] for k in ROUTES},
            pages=pages,
            skips=run.solver_capacity_skips - before,
            assignments=counts["solver"],
            requests=len(fitting["requests"]),
            probes=counts["stateful"],
            retries=sum(r["parent"] is not None for r in fitting["requests"]),
        )
    return dict(ns=time.monotonic_ns() - start, work=len(jobs), signature=file_digest(path), metrics=m)


def shadow(state, catalog, work, terminal, device, limit=1800):
    """Prove post-exit liveness separately from deterministic continuation."""
    import time
    from contextlib import closing

    from oeis_learn.run import Run

    from .sampler_files import checkpoint, file_digest, stopped_source
    from .trial_workstation import Source

    source = Source(state, catalog, work)
    with stopped_source(state):
        seal = source.seal()
        if terminal != seal["publication"]:
            raise ValueError("terminal publication differs from exit head")
        work.mkdir(mode=0o700)
        with source.clone(seal) as copied:
            start = time.monotonic()
            head = checkpoint(copied)
            if head != terminal or head["digest"] != file_digest(
                copied / ("generation-%08d.pt" % head["generation"])
            ):
                raise ValueError("shadow receipt or hash mismatch")
            fields = (
                "fast_workers",
                "solver_workers",
                "check_workers",
                "proposal_batch_size",
                "training_batch_size",
                "archive_transfer",
                "cross_target_matching",
                "solver_fit_seconds",
            )
            settings = {k: head["status"][k] for k in fields}
            with closing(
                Run(
                    catalog, copied, device, stopped=lambda: time.monotonic() - start > limit, **settings
                )
            ) as run:
                if (
                    run.archive.generation != head["generation"]
                    or run.run_id != head["status"]["run_id"]
                ):
                    raise ValueError("wrong resumed identity")
                before, ordinal = run.submitted, run.ordinal
                completed = set()
                accept = run.accept_results

                def observe(results):
                    for stage, job, _, failure in results:
                        if stage == "fast" and job["cursor"] > ordinal and not failure:
                            completed.add(job["cursor"])
                    accept(results)

                run.accept_results = observe
                while not completed and time.monotonic() - start < limit:
                    run.batch()
                seconds = time.monotonic() - start
                if seconds > limit or not completed or run.submitted <= before:
                    raise ValueError("no new completion on shadow")
                return dict(
                    shadow=head["generation"],
                    hash_ok=True,
                    restart_s=seconds,
                    new_submissions=run.submitted - before,
                    new_completions=len(completed),
                )
