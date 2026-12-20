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
                rng=digest(rng.getstate()),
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


def opening(state):
    from .sampler_files import checkpoint, file_digest

    head = checkpoint(state)
    if file_digest(state / f"generation-{head['generation']:08}.pt") != head["digest"]:
        raise ValueError("sealed bundle mismatch")
    return publication_identity(head)


def publication_identity(head):
    """Project the already verified generation into the guest comparison fields."""
    gen, status = head["generation"], head["status"]
    return dict(
        run=status["run_id"],
        generation=gen,
        version=status["model_version"],
        weights=status["compact_weights_sha256"],
        catalog=status["catalog_revision"],
        bundle=head["digest"],
    )


def check_run(run, proof, selector, split):
    from oeis_learn.learning import compact_weights_digest

    if selector not in ("cpu", "hip") or run.device.type != ("cuda" if selector == "hip" else "cpu"):
        raise ValueError("unexpected resolved device")
    actual = [
        sum(s.lane == lane and s.process.is_alive() for s in run.workers.slots)
        for lane in ("fast", "solver", "check")
    ]
    if actual != split:
        raise ValueError("worker allocation mismatch")
    if (
        run.archive.generation != proof["generation"]
        or run.run_id != proof["run"]
        or run.writer.version != proof["version"]
        or run.reader.revision != proof["catalog"]
        or compact_weights_digest(run.learner.capture()) != proof["weights"]
        or any(p.device.type != run.device.type for p in run.learner.parameters)
    ):
        raise ValueError("activated learner differs from sealed publication")
    return actual


def coverage(jobs, plan):
    from collections import Counter

    from .trial_workstation import ROUTES

    n = sum(plan["waves"])

    def count(rows):
        counts = Counter(r[0] for r in rows)
        return {k: counts[k] for k in ROUTES}

    return dict(
        mixed=count(jobs[:n]),
        suffix=count(jobs[n + plan["warm_jobs"] :]),
        warm=count(jobs[n : n + plan["warm_jobs"]]),
    )


def case_data(value):
    """Use the same JSON representation for the private tape and its job digests."""
    if isinstance(value, bytes):
        return {"__trial_bytes__": value.hex()}
    if isinstance(value, dict):
        return {k: case_data(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [case_data(v) for v in value]
    return value


def attempt_id(key, stage, job):
    # Only replay bookkeeping is ignored. A cursor may recur on either route.
    payload = {k: v for k, v in job.items() if k not in ("_trial", "_arrived")}
    return digest([key, stage, case_data(payload)])


def expected_attempts(jobs, plan):
    """Freeze admission positions before either diagnostic queue is reordered."""
    n = sum(plan["waves"])
    warm_end = n + plan["warm_jobs"]
    remaining = dict.fromkeys(("admit", "cross_admit"), plan["audit_count"])
    mixed, suffix = [], []
    for key, (stage, job, *_) in enumerate(jobs):
        if stage not in remaining:
            continue
        if key < n:
            mixed.append([key, stage, attempt_id(key, stage, job)])
        elif key >= warm_end and remaining[stage]:
            suffix.append([key, stage, attempt_id(key, stage, job)])
            remaining[stage] -= 1
    return dict(mixed=mixed, suffix=suffix)


def capture(catalog, state, device, path, plan, *, verified=None):
    """Capture two contiguous reference regions, including misses and failures."""
    import time
    from collections import Counter
    from contextlib import closing
    from copy import deepcopy

    from oeis_learn.run import Run

    from .sampler_files import file_digest, write_json
    from .trial_fitting import FitTrace, population
    from .trial_workstation import ROUTES, milestone

    milestone("capture | restoring model and worker state")
    proof = opening(state) if verified is None else verified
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
        milestone("capture | draining restored work")
        actual = check_run(run, proof, device, plan["split"])
        if run.writer.backend != "reference" or run.workers.solver_fit_seconds != plan["limit"]:
            raise ValueError("unexpected capture writer or solver settings")
        run.drain()
        run.drain(learn=False)
        # Freeze before any outcome can influence inclusion in either population.
        jobs = []
        completed = []
        submit = run.workers.submit
        trace = FitTrace(jobs, completed)
        trace.observe(run.workers)
        accept = run.accept_results

        def enqueue(stage, job):
            trace.enqueue(stage, job)
            jobs.append((stage, deepcopy(job), run.submitted, run.training_metrics["released_pages"]))
            submit(stage, job)

        def settle(results):
            for stage, job, value, error in results:
                trace.finish(stage, job)
                completed.append((stage, job["cursor"], job.get("subset"), value, error))
            accept(results)

        run.workers.submit = enqueue
        run.accept_results = settle
        before = run.solver_capacity_skips
        base = run.training_metrics["released_pages"]
        cuts = []
        regions = []
        # On real catalog copies seek by usable position, never by an outcome
        # or measured queue depth. Tiny CPU fixtures exercise both halves locally.
        for i, boundary in enumerate(plan["positions"]):
            region = f"capture region {i + 1}/{len(plan['positions'])}"
            milestone(f"{region} | seeking position {boundary}")
            if device == "hip":
                run.decoded_pages.clear()
                run.decoded_history.clear()
                run.cursor = ""
                run.pass_usable = 0
                while run.pass_usable < boundary:
                    if not run.catalog_pages(
                        min(16, max(1, (boundary - run.pass_usable) // 8)), wrap=False
                    ):
                        raise ValueError("unavailable registered catalog region")
            position = run.pass_usable
            target = base + (i + 1) * plan["capture_pages"] // 2
            report_at = 0
            while run.training_metrics["released_pages"] < target:
                if time.monotonic() >= report_at:
                    milestone(
                        f"{region} | pages {run.training_metrics['released_pages'] - base}/"
                        f"{plan['capture_pages']} | jobs {len(completed)}/{len(jobs)} completed"
                    )
                    report_at = time.monotonic() + 30
                run.batch()
            milestone(f"{region} | draining {len(jobs) - len(completed)} pending jobs")
            run.drain()
            run.drain(learn=False)
            regions.append([position, run.pass_usable, len(jobs) - sum(cuts)])
            cuts.append(regions[-1][2])
        n = sum(plan["waves"]) // 2
        first, second = jobs[: cuts[0]], jobs[cuts[0] :]
        if device == "hip" and min(cuts) < n:
            raise ValueError("too few jobs in a registered region")
        # Preserve the original event tape for fitting, and take equal
        # consecutive prefixes for the fixed mixed replay.
        ordered = first[:n] + second[:n] + first[n:] + second[n:]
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

        milestone(f"capture | verifying and saving {pages} pages and {len(jobs)} jobs")
        fitting = population(jobs, completed, trace.dispatches, revision=archive.revision)
        if fitting["skips"] != run.solver_capacity_skips - before:
            raise ValueError("unreconciled solver capacity skips")
        # This file never enters the portable archive. No pickled interpreter objects.
        write_json(
            path,
            case_data(
                dict(
                    opening=digest(proof),
                    jobs=jobs,
                    order=[min(n, cuts[0]), cuts[0], min(n, cuts[1])],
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
            split=actual,
            device=device,
            opening=digest(proof),
            coverage=coverage(ordered, plan),
            identities=expected_attempts(ordered, plan),
            regions=regions,
            routes={k: counts[k] for k in ROUTES},
            pages=pages,
            skips=run.solver_capacity_skips - before,
            assignments=len(fitting["assignment_ids"]),
            requests=len(fitting["requests"]),
            probes=counts["stateful"],
            retries=sum(r["parent"] is not None for r in fitting["requests"]),
        )
    return dict(ns=time.monotonic_ns() - start, work=len(jobs), signature=file_digest(path), metrics=m)


def shadow(state, catalog, work, terminal, device):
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
            proof = opening(copied)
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
            with closing(Run(catalog, copied, device, **settings)) as run:
                check_run(run, proof, device, [settings[k] for k in fields[:3]])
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
                while not completed:
                    run.batch()
                seconds = time.monotonic() - start
                if run.submitted <= before:
                    raise ValueError("no new completion on shadow")
                return dict(
                    shadow=head["generation"],
                    hash_ok=True,
                    restart_s=seconds,
                    new_submissions=run.submitted - before,
                    new_completions=len(completed),
                )


def continuation(directory):
    """Compare both managers on the same live and resumed format-6 schedule."""
    from oeis_learn.native_workers import NativeWorkers
    from oeis_learn.workers import Workers

    from .trial_workers import replay_events

    expected = replay_events(Workers, directory)
    actual = replay_events(NativeWorkers, directory)
    if diff := compare(expected, actual, directory):
        raise ValueError(f"worker drift at {diff['field']} ({diff['case']})")
    return digest(expected)


def execute_fixture(build):
    """Equal signed-index requests with scalar, memoized and grouped execution."""
    import json

    from oeis_learn import _native

    programs = ["(program (return $index))", "(program (return (int 0)))"]
    cases = [(p, str(i)) for i in range(-3, 5) for p in programs] * 3
    if build == "scalar":
        return [json.loads(_native.execute(p, [i]))[0] for p, i in cases]
    if build == "memo":
        values = {(p, i): json.loads(_native.execute(p, [i]))[0] for p, i in dict.fromkeys(cases)}
    elif build == "grouped":
        values = {}
        for p in programs:
            indices = list(dict.fromkeys(i for program, i in cases if program == p))
            values.update(
                {
                    (p, i): v
                    for i, v in zip(indices, json.loads(_native.execute(p, indices)), strict=True)
                }
            )
    else:
        raise ValueError("unknown fixture build")
    return [values[key] for key in cases]
