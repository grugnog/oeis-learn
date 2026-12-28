"""Isolated CPU observations of overlapping storage on disposable stopped copies."""

import argparse
from contextlib import closing, contextmanager
from itertools import islice
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import tracemalloc

from scripts.profile_report import process, storage_cut
from scripts.profile_storage import LONG_CUTS, open_deleted

_PROC = Path("/proc")


def _family(pid, gaps):
    if not os.access(_PROC/"thread-self/children", os.R_OK):
        # Some Linux kernels omit the per-thread child lists altogether.
        gaps.add("children_unavailable")
        yield _PROC/str(pid)
        return
    pending = [str(pid)]
    seen = set()
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        proc = _PROC/item
        yield proc
        try:
            for task in (proc/"task").iterdir():
                try:
                    pending.extend((task/"children").read_text().split())
                except (FileNotFoundError, ProcessLookupError):
                    continue
                except PermissionError:
                    gaps.add("children_denied")
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            gaps.add("children_denied")


def capture(roots, pid):
    """One simultaneous allocation sample, including the restore subprocess."""
    seen = set()
    cut = storage_cut(roots, seen=seen)
    if cut["symlinks"]:
        raise ValueError("indirect peak input")
    volumes = cut["volumes"]
    for path in roots.values():
        key = str(path.stat().st_dev)
        if key not in volumes:
            volumes[key] = dict(files=0, logical=0, allocated=0, categories={}, free=shutil.disk_usage(path).free)
    for row in volumes.values():
        row.update(deleted=0, vanished=cut["vanished"])
    gaps = set()
    for proc in _family(pid, gaps):
        try:
            for info in open_deleted(proc, roots.values(), seen):
                if str(info.st_dev) not in volumes:
                    raise ValueError("unlinked file on an unobserved device")
                row = volumes[str(info.st_dev)]
                row["deleted"] += info.st_blocks * 512
                group = row["categories"].setdefault("open_deleted", dict(files=0, logical=0, allocated=0))
                for item in (row, group):
                    item["allocated"] += info.st_blocks * 512
                    item["logical"] += info.st_size
                    item["files"] += 1
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            # A child can temporarily deny /proc access during exec. Its open,
            # unlinked files may be missed. Keep scanning readable siblings.
            gaps.add("fd_denied")
    for row in volumes.values():
        row["proc_gaps"] = sorted(gaps)
    return volumes


def _sample(roots, pid, pipe):
    # The sampler has its own interpreter. Native SQLite and learner work
    # may hold the coordinator GIL throughout a transient allocation.
    rows = {}
    phase = None
    previous = time.monotonic()
    written = None
    while True:
        transition = phase is None or pipe.poll(.01)
        requested = pipe.recv() if transition else phase
        snapshot = capture(roots, pid)
        now = time.monotonic()
        if transition:
            try:
                current = process(pid)[-1].get("write_bytes")
            except PermissionError:
                current = None
        for label in ([phase, requested] if transition else [phase]):
            if label is None:
                continue
            for device, sample in snapshot.items():
                r = rows.setdefault(label, {}).setdefault(device, dict(
                    first=sample, peak=sample, samples=0, min_free=sample["free"], max_deleted=0, max_gap_s=0,
                    proc_gaps={}))
                r["samples"] += 1
                for reason in sample["proc_gaps"]:
                    r["proc_gaps"][reason] = r["proc_gaps"].get(reason, 0) + 1
                r["last"] = sample
                r["min_free"] = min(r["min_free"], sample["free"])
                if label == phase:
                    r["max_gap_s"] = max(r["max_gap_s"], now-previous)
                r["max_deleted"] = max(r["max_deleted"], sample["deleted"])
                if sample["allocated"] > r["peak"]["allocated"]:
                    r["peak"] = sample
                r["additional"] = r["peak"]["allocated"] - r["first"]["allocated"]
                if transition and label == phase:
                    # /proc reports writes by process, with no device split.
                    r["process_written_bytes"] = (current-written if current is not None and written is not None
                                                   and current >= written and len(snapshot) == 1 else None)
        if transition:
            written = current
        previous = now
        if requested is None:
            break
        if transition:
            phase = requested
            pipe.send(None)
    pipe.send(rows)


@contextmanager
def observe(roots):
    if not Path("/proc/self/fd").is_dir():
        raise ValueError("peak observation requires Linux procfs")
    ctx = multiprocessing.get_context("spawn")
    owner, sampler = ctx.Pipe()
    child = ctx.Process(target=_sample, args=(roots, os.getpid(), sampler))
    result = {}
    child.start()
    sampler.close()

    def mark(name):
        owner.send(name)
        owner.recv()

    try:
        yield mark, result
    finally:
        with owner:
            if child.is_alive():
                owner.send(None)
                result.update(owner.recv())
        child.join()
        if child.exitcode:
            raise ValueError("peak observer failed")


def first_page(source):
    """Measure just the first 16 occurrences after the normal authenticated open."""
    from oeis_learn import migration

    from unittest.mock import patch

    def read():
        with closing(migration._active_events(source)) as events:
            page = list(islice(events, 16))
        if len(page) != 16:
            raise ValueError("incomplete opening page")

    times = []
    for _ in range(5):
        start = time.perf_counter_ns()
        read()
        times.append(time.perf_counter_ns()-start)
    with patch.object(source.evidence, "_block", wraps=source.evidence._block) as blocks:
        tracemalloc.start()
        try:
            read()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        if blocks.call_count != 1:
            raise ValueError("first page read past the opening block")
    return dict(events=16, blocks=blocks.call_count, ns=times, python_peak=peak)


def _inputs(root, case):
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped
    from fixtures.storage import occurrences

    build = fixture_catalog(root)
    if case == "distinct":
        old = stopped(build, root, length=40, additional=296)
        targets = {"A000001": [(i, i) for i in range(41)]}
    else:
        old = stopped(build, root, shared=int(case))
        targets = {}
        for item in islice(occurrences("legacy"), 64):
            pairs = list(item.pairs())
            n = pairs[-1][0] + 1
            targets[item.name] = pairs + [(n, n)]
    return old, build(targets, name="longer", revision="extended")


def trial(root, case):
    from fixtures.drivers import drain_run
    from oeis_learn import _native, migration, state
    from oeis_learn.repack import repack
    from oeis_learn.run import Run

    old, longer = _inputs(root, case)
    roles = dict(source=old.state, catalog=old.catalog, extended=longer)
    for name in ("stage", "installed", "first", "second", "activation", "activated", "scratch"):
        roles[name] = root/name
        roles[name].mkdir(exist_ok=name == "scratch")
    stage, installed = roles["stage"]/"stage", roles["installed"]/"save"
    args = old.state, old.catalog, installed
    settings = dict(layout="sqlite", rows=64, shard_groups=2, workers=1)
    estimate = migration.migrate(*args, stage=stage, estimate=True)
    images = []
    with observe(roles) as (mark, readings):
        mark("preview")
        preview = migration.migrate(*args, stage=stage, **settings)
        mark("apply")
        applied = migration.migrate(*args, preview["digest"], stage=stage)
        if applied["reconciled"] != preview["expected"]:
            raise ValueError("independent restore differs from preview")
        mark("open")
        with closing(Run(old.catalog, installed, "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
            # Finish the pending format-6 fit before the subsequent catalog change.
            mark("drain")
            run.advance_evaluation([])
            drain_run(run, learn=False)
            version = run.writer.version
            mark("train")
            run.update_learner(8, 8)
            mark("save")
            run.save()
        mark("verify_save")
        record = state.RecoveryPoints(installed).record()[0]
        if record["generation"] != 2 or record["summary"]["model_version"] != version + 1:
            raise ValueError("missing trained save")
        source = installed
        for name in ("first", "second", "verify_repack"):
            mark(name)
            points = state.RecoveryPoints(source)
            from oeis_learn.checkpoint_pages import image_size
            images.append([image_size(points.work_path(row), header=row.get("ranges"))
                           for _, row in reversed(points.history())])
            if name != "verify_repack":
                dest = roles[name]/"save"
                repack(source, dest)
                source = dest
        with migration._read(source) as restored:
            mark("first_page")
            page = first_page(restored)
            if restored.receipt["generation"] != 2 or restored.summary["model_version"] != version + 1:
                raise ValueError("repack changed trained save")
        stage, dest = roles["activation"]/"stage", roles["activated"]/"save"
        activate = source, longer, dest
        options = dict(stage=stage, previous_catalog=old.catalog)
        mark("activate_estimate")
        later = migration.migrate(*activate, **options, estimate=True)
        mark("activate_preview")
        changed = migration.migrate(*activate, **settings, **options)
        if not changed.get("digest") or not changed["historical"]["extensions"]:
            raise ValueError(f"no new catalog obligations, pending {changed.get('pending')}")
        mark("activate_apply")
        updated = migration.migrate(*activate, changed["digest"], **options)
        if updated["reconciled"] != changed["expected"]:
            raise ValueError("changed catalog restore differs from preview")
    return dict(revision=_native.build_revision(), case=case, readings=readings, settings=settings,
                forecast=estimate["volumes"], activation_forecast=later["volumes"],
                images=images, first_page=page, original=preview["historical"],
                changed=changed["historical"], bounds="sampled lower bounds on private allocated file bytes")


SAMPLES = ("balanced", "skewed", "reuse")
LONG = {f"long-{n}": n for n in LONG_CUTS}


def sample(root, case, *, show_progress=False):
    """Build either archive-shaped samples or repeated 5,000-position controls."""
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped

    if case in LONG:
        count, shape = LONG[case], None
    else:
        # 1,069 results at the full archive's observed 8.46 events per result.
        count = 9049 if case == "reuse" else 2048
        shape = "skewed" if case == "skewed" else "balanced"
    folder = root/str(count)
    folder.mkdir()
    stopped(fixture_catalog(folder), folder, shared=count, sample=shape)
    return installed_cut(root, case, count, reverse=case in LONG and LONG_CUTS.index(count) % 2 == 1,
                         show_progress=show_progress)


def check_long_cut(case, source, pins):
    """The repeated control deliberately lacks 482 rewrite originals per complete block."""
    n = LONG[case]
    graph = source["graph"]
    missing = {40100: 482, 401000: 4820}.get(n, 0)
    decisions = pins["historical"]["classification"]
    if (graph["events"] != n or graph["missing"] != missing or graph["representatives"] != 64
            or graph["results"] != 64 or graph["programs"] != 64 or graph["unreferenced"]
            or pins["historical"]["events"] != n or pins["historical"]["missing_originals"] != missing
            or decisions.get("reusable") != n-missing or decisions.get("pending", 0) != missing
            or not pins["ranked"]):
        raise ValueError("wrong long-position control")


def installed_cut(root, case, count, *, captured=False, reverse=False, record=None, show_progress=False,
                  rehearsal=False, read_probe=None):
    """Measure both installed publications against the same independent control."""
    from oeis_learn import migration
    from scripts import evidence_pilot as pilot, profile_storage as profile

    folder = root/str(count)
    state = folder/"source"
    controlled = case in LONG and not captured
    if show_progress:
        print(f"{case} | verifying source", file=sys.stderr, flush=True)
    inventory = profile.format6_inventory(state)
    if inventory["graph"]["events"] != count or inventory["graph"]["unreferenced"]:
        raise ValueError("incomplete sample or unreachable dependencies")
    with migration._read(state) as source:
        # Original rowids can be millions apart even in a tiny diagnostic copy.
        keys = [k for k, in source.db.execute("SELECT rowid FROM clean_events ORDER BY rowid")] if captured else None
        layouts = profile.checked_layouts(source.db, probes=min(count, 2048) if controlled else count, rowids=keys)
    if controlled or rehearsal:
        print(f"{case} | streaming independent control", file=sys.stderr, flush=True)
        with observe({"trial": root}) as (mark, control_reads):
            mark("control")
            started = time.monotonic()
            pins = pilot.streamed_control(folder, count, show_progress=show_progress)
            control_seconds = time.monotonic()-started
        if controlled:
            check_long_cut(case, inventory, pins)
    else:
        ordered, _ = pilot._oracle(folder, count)
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            control = migration._convert(state, folder/"catalog", Path(scratch)/"reference", workers=1 if captured else None)
        pins = dict(ordered=ordered, expected=control["expected"], historical=control["historical"])
    settings = dict(rows=128, shard_groups=2, workers=1)
    design = dict(case=case, events=count, source=inventory, positions=layouts, settings=settings,
                  oracle=pins, seed=pilot.SEED, bounds="sampled lower bounds" if captured else
                  "synthetic, sampled lower bounds")
    if controlled or rehearsal:
        # Receipts bind the exact catalog, including the fixture writer's SQLite file layout.
        catalog = profile.allocation(folder/"catalog/inventory.sqlite", "catalog")
        design["fixture"] = dict(sqlite=sqlite3.sqlite_version, inventory_sha256=catalog["sha256"])
        design["control"] = dict(seconds=control_seconds, readings=control_reads)
    if not captured:
        with (root.parent/f"{case}-inputs.json").open("x") as stream:
            json.dump(design, stream, indent=2)

    results = {}
    for arm in (reversed(pilot.ARMS) if reverse else pilot.ARMS):
        print(f"{case} {arm} | checking {count} events against the frozen control", file=sys.stderr, flush=True)
        with observe({"trial": root}) as (mark, readings):
            def phase(name):
                if captured or controlled:
                    print(f"{case} {arm} | {name}", file=sys.stderr, flush=True)
                mark(name)

            result = pilot._installed(root, {str(count): pins}, arm, count, pilot.SEED, settings,
                                      mark=phase, execute_program=not captured, show_progress=show_progress,
                                      measure_phases=captured or controlled, read_probe=read_probe)
        if bool(result["first"]["segment_count"]) != (arm == "parquet"):
            raise ValueError("wrong installed storage layout")
        results[arm] = dict(result, readings=readings, peaks=peak_summary(readings))
        if controlled:
            with (root.parent/f"{case}-{arm}.json").open("x") as stream:
                json.dump(results[arm], stream, indent=2)
        if record:
            record(design, arm, results[arm])
    pilot.match(*results.values())
    if show_progress:
        print(f"{case} | rechecking source", file=sys.stderr, flush=True)
    if profile.format6_inventory(state)["source"] != inventory["source"]:
        raise ValueError("format-6 source changed during comparison")
    return dict(design, arms=results)


def peak_summary(readings):
    """Compare simultaneous samples with the same initial cut, never a sum of phase maxima."""
    initial = readings["preview"]
    if any(group.keys() != initial.keys() for group in readings.values()):
        raise ValueError("changed peak devices")
    results = {}
    for device, start in initial.items():
        rows = {phase: group[device] for phase, group in readings.items()}
        base = start["first"]["allocated"]
        peaks = {}
        for name, row in rows.items():
            total = row["peak"]["allocated"]
            if total < max(row["first"]["allocated"], row["last"]["allocated"]):
                raise ValueError("inconsistent peak sample")
            peaks[name] = total - base
        conversion = max(n for name, n in peaks.items() if name not in ("save", "replay", "scattered"))
        replay = max(n for name, n in peaks.items() if name != "scattered")
        results[device] = dict(phases=peaks, conversion=conversion, next_save=peaks["save"],
                               through_replay=replay, initial=base,
                               proc_gaps={k: r["proc_gaps"] for k, r in rows.items() if r.get("proc_gaps")},
                               peak_device_delta=start["first"]["free"]-min(r["min_free"] for r in rows.values()),
                               max_deleted=max(r["max_deleted"] for r in rows.values()),
                               max_gap_s=max(r["max_gap_s"] for r in rows.values()))
    return results


def _growth(first, last):
    result = {}
    for arm, end in last.items():
        start = first[arm]
        growth = end["events"] - start["events"]
        if growth <= 0:
            raise ValueError("expected a larger reuse cut")
        result[arm] = {k: (end[k]-start[k])/growth for k in ("d6", "d10", "installed", "after_save")}
    return result


def summarize(directory, selected=SAMPLES):
    """Reduce matching cases from one fixture family, including older sizing files."""
    from scripts.profile_storage import fingerprint

    cases = {}
    conditions = {}
    long = tuple(selected) != SAMPLES
    if long:
        if not selected or any(case not in LONG for case in selected):
            raise ValueError("expected only long-position cuts")
        selected = sorted(selected, key=LONG.get)
    for case in selected:
        report = json.loads((directory/f"{case}.json").read_text())
        source, arms, n = report["source"], report["arms"], report["events"]
        if (report["case"] != case or source["format"] != 6 or source["graph"]["events"] != n or not n
                or (not long and source["graph"]["missing"]) or source["graph"]["unreferenced"]
                or set(arms) != {"sqlite", "parquet"}
                or source["inventory"] != fingerprint({k: v for k, v in source.items() if k != "inventory"})
                or arms["sqlite"]["work"] != arms["parquet"]["work"]
                or arms["sqlite"]["work"]["events"] != n
                or arms["sqlite"]["work"]["ordered"] != report["oracle"]["ordered"]):
            raise ValueError("unmatched installed comparison")
        if long:
            pins = report["oracle"]
            check_long_cut(case, source, pins)
            work = arms["sqlite"]["work"]
            if (arms["sqlite"]["revision"] != arms["parquet"]["revision"] or work["ranked"] != pins["ranked"]
                    or work["roots"] != pins["expected"]["roots"]
                    or work["classification"] != pins["historical"]["classification"]
                    or not work["replayed"] or not (work["learner"] or {}).get("next_step")):
                raise ValueError("missing installed proof")
            conditions[case] = dict(revision=arms["sqlite"]["revision"], settings=report["settings"],
                                    seed=report["seed"], producer=source["producer"], catalog=source["catalog"],
                                    fixture=report.get("fixture"))
        files = source["files"]
        roles = ["archive", "lineage"] if source["graph"]["history"] else ["archive"]
        if (len({(f["device"], f["inode"]) for f in files}) != len(files)
                or sorted(f["role"] for f in files) != roles):
            raise ValueError("missing or duplicated source charge")
        d6 = sum(f["allocated"] for f in files)
        cases[case] = {}
        for arm, row in arms.items():
            first, second = row["first"], row["second"]
            # The first installed cut has exactly one marker and its own
            # shards. Older captures have no per-generation inventory.
            allocation = first["allocated"]
            d10 = sum(allocation.values())
            if (set(allocation) != {"image", "segments", "commits"}
                    or any(type(v) is not int or v < 0 for v in allocation.values())
                    or not allocation["image"] or not allocation["commits"]
                    or bool(allocation["segments"]) != bool(first["segment_count"])
                    or not 0 < d10 <= first["recovery"]["allocated"] or d6 <= 0
                    or d10 != first.get("discovery_bytes", d10)
                    or bool(first["segment_count"]) != (arm == "parquet")
                    or first["stage"] != second["stage"]):
                raise ValueError("inconsistent installed allocation")
            cases[case][arm] = dict(events=n, d6=d6, d10=d10, extra=0, source_per_event=d6/n,
                                    target_per_event=d10/n, extra_per_event=0, raw=d10/d6, adjusted=d10/d6,
                                    stage=first["stage"]["allocated"], installed=first["installed"]["allocated"],
                                    after_save=second["installed"]["allocated"], recovery=second["recovery"]["allocated"],
                                    rollback=second["rollback"]["allocated"], peaks=peak_summary(row["readings"]))
            if long:
                copies = second["copies"]
                if (len(first["copies"]) != 1 or len(copies) != 2 or copies[1] != first["copies"][0]
                        or copies[0]["generation"] != copies[1]["generation"]+1
                        or copies[0]["discovery"] != second["discovery_bytes"] or copies[1]["discovery"] != d10
                        or any(c["shared"] for c in copies)
                        or any(sum(c["additional"] for c in cut["copies"]) + cut["unreferenced_recovery_bytes"]
                               != cut["recovery"]["allocated"] for cut in (first, second))):
                    raise ValueError("unreconciled recovery pair")
                cases[case][arm]["second_discovery"] = copies[0]["discovery"]
    result = dict(basis="Gross synthetic cuts, zero fixed deductions or evidence credit, sampled peaks only",
                  cases=cases, marginal_per_event={})
    if long:
        # An endpoint average can hide a change in growth as groups fill.
        # Preserve each measurement if only the cross-cut comparison is invalid.
        result["intervals"] = []
        for start, end in zip(selected, selected[1:]):
            a, b = conditions[start], conditions[end]
            changed = sorted(k for k in a if a[k] != b[k])
            result["intervals"].append({
                "from": start, "to": end, "changed": changed,
                "marginal_per_event": {} if changed else _growth(cases[start], cases[end]),
            })
        if any(interval["changed"] for interval in result["intervals"]):
            return result
    if len(selected) > 1:
        result["marginal_per_event"] = _growth(cases[selected[0]], cases[selected[-1]])
    return result


def recovery_trial(root, churn):
    """Hold imported facts fixed and vary only recovery placement within each layout."""
    from collections import defaultdict
    from fixtures.drivers import drain_run
    from fixtures.storage_replay import learner_proof
    from oeis_learn import _native, migration, state
    from oeis_learn.run import Run
    from scripts.evidence_pilot import _checkpoint_bytes, _clock

    old, _ = _inputs(root, "64")
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    arms, proof = {}, None
    layouts = ["sqlite", "parquet"]
    order = [(layout, split) for layout in layouts for split in (False, True)]
    for layout, split in (order if churn == 1 else reversed(order)):
        name = layout + ("-split" if split else "-standalone")
        print(f"{name} | {churn} updates per save", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            stage, dest = Path(folder)/"stage", Path(folder)/"installed"
            args = old.state, old.catalog, dest
            report = migration.migrate(*args, stage=stage, layout=layout, workers=1, rows=32, shard_groups=1)
            migration.migrate(*args, report["digest"], stage=stage)
            clocks, checkpoints = defaultdict(list), []
            roles = dict(stage=stage, installed=dest, scratch=root/"scratch", source=old.state)
            with observe(roles) as (mark, readings):
                mark("opening")
                with closing(Run(old.catalog, dest, "cpu", **options)) as run:
                    run.archive.points.split = split
                    run.advance_evaluation([])
                    drain_run(run, learn=False)
                    for n in range(5):
                        mark(f"advance-{n}")
                        for _ in range(churn):
                            run.update_learner(8, 8)
                        mark(f"save-{n}")
                        with _clock(clocks, "save"):
                            run.save()
                        checkpoints.append(run.archive.points.head)
                    counters = {k: v for k, v in run.timing.counters.items()
                                if k.endswith(("_written_bytes", "_reused_bytes"))}
                    phases = [p["phases"] for p in run.timing.publications]
                mark("verify")
                points = state.RecoveryPoints(dest)
                with _clock(clocks, "restore"):
                    resumed = Run(old.catalog, dest, "cpu", **options)
                with closing(resumed):
                    if resumed.archive.generation != 6 or resumed.archive.rejected:
                        raise ValueError("recovery did not open the newest cut")
                    last, = resumed.archive.db.execute("SELECT step FROM learning_state").fetchone()
                    next_step = learner_proof(resumed.learner, resumed.learning_rng, resumed.archive.view,
                                              last-5*churn+1, last)
                totals = _checkpoint_bytes(dest, stage, checkpoints[-1])
                mark("maintenance")
                with _clock(clocks, "cleanup"):
                    reclaimed = points.cleanup()
                if reclaimed is None or points.cleanup() != 0:
                    raise ValueError("incomplete recovery inventory or repeated cleanup")
                mark("reopen")
                with _clock(clocks, "previous"):
                    points.record(5, require_learner=True)
                cuts = [(r["inputs"]["roots"], r["step_history"]) for r in checkpoints]
                current = dict(cuts=cuts, learner=next_step, generation=last)
                if proof is not None and current != proof:
                    raise ValueError("recovery layout changed the training evidence")
                proof = current
            arms[name] = dict(timing=clocks, checkpoints=phases, counters=counters, inventory=totals,
                              reclaimed=reclaimed, readings=readings)
    return dict(case=f"recovery-{churn}", revision=_native.build_revision(), arms=arms, work=proof)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--summarize", action="store_true", help="reduce existing installed sizing cuts")
    default = ("64", "640", "distinct")
    parser.add_argument("--cases", nargs="+", choices=(*default, "recovery-1", "recovery-8", *SAMPLES, *LONG))
    args = parser.parse_args()
    if args.cases and len(set(args.cases)) != len(args.cases):
        parser.error("use each case once per private directory")
    if args.summarize:
        print(json.dumps(summarize(args.output, tuple(args.cases or SAMPLES)), indent=2))
    else:
        run_cases(args.output, args.cases or default)


def run_cases(output, cases, *, monitor=None):
    output = output.resolve()
    output.mkdir(mode=0o700, parents=True)
    for case in cases:
        start = time.monotonic()
        print(f"Observing {case} on a fresh copy", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(dir=output) as folder:
            root = Path(folder)
            scratch = root/"scratch"
            scratch.mkdir()
            # Start the interpreter with both SQLite and Python scratch pinned.
            import subprocess
            env = dict(os.environ, TMPDIR=str(scratch), SQLITE_TMPDIR=str(scratch))
            command = [sys.executable, "-m", "scripts.storage_peak", "--trial", str(root), case]
            if monitor is None:
                subprocess.run(command, env=env, check=True)
            else:
                monitor(case, [*command, "--progress"], env)
        print(f"{case} complete in {time.monotonic()-start:.1f}s", file=sys.stderr, flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trial"]:
        folder = Path(sys.argv[2])
        case = sys.argv[3]
        if case.startswith("recovery-"):
            report = recovery_trial(folder, int(case.split("-")[1]))
        elif case in SAMPLES or case in LONG:
            report = sample(folder, case, show_progress="--progress" in sys.argv[4:])
        else:
            report = trial(folder, case)
        with (folder.parent/f'{report["case"]}.json').open("x") as stream:
            json.dump(report, stream, indent=2)
    else:
        main()
