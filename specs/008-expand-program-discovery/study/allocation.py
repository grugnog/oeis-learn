"""Paired proposal screens on the fitting panel, with unchanged eligibility.

check PANEL EXPORT
time PANEL EXPORT PRIVATE_RESULTS
unseeded PANEL EXPORT PRIVATE_RESULTS

Visible candidates, model draws, donor membership and learner weights stay
fixed within each arm. The screen measures direct rediscovery and lineage on
the panel. It cannot measure learning feedback over sustained training.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean
import tempfile
import sys
from time import perf_counter_ns
from types import SimpleNamespace

import torch

from fits import LIMIT, Export, fit, initialize, model, read, receipts
from oeis_learn import _native, attribution, retained
from oeis_learn.allocation import Policy
from oeis_learn.run import Run
from panels import SEEDS
from replay import Result, eligible_trials, run
from workloads import paired


def policies(cold=False):
    def trial(**values):
        return Policy(bootstrap=512 if cold else 0, smoothing=0.125, **values)

    arms = {"control": trial()}
    for floor in (0.25, 0.05):
        for adaptive in (False, True):
            arms[f"{'adaptive' if adaptive else 'fixed'}-{floor}"] = trial(
                independent_floor=floor, adaptive=adaptive)
    for share in (0.25, 0.50):
        arms[f"stateful-{share}"] = trial(stateful_share=share)
    for depth in (2, 3):
        for kind in ("refine", "mixed", "insert"):
            arms[f"chain-{depth}-{kind}"] = trial(depth=depth, coordinated_share=0.05, chain_kind=kind)
    for route in ("stateful", "related", "both"):
        arms[f"release-{route}"] = trial(independent_floor=0.25, release_to=route)
    return arms


def schedule():
    # One common cold control and the three reallocation arms. Bootstrap
    # prevents all three from releasing a draw when no parents are available.
    cold = ["control", "release-stateful", "release-related", "release-both"]
    yield from paired(("cold",), cold)
    # Same donor cohort and writer as mature, no perfect target parents.
    yield from paired(("unseeded",), ("control", "fixed-0.25", "release-related"))
    for unit in paired(("mature",), tuple(policies())):
        # The deeper sensitivity screen uses the first two predeclared seeds.
        if unit.seed not in SEEDS[:2]:
            unit = type(unit)(unit.name, unit.seed, tuple(a for a in unit.order if not a.startswith("chain-3-")))
        yield unit


class Trial(Run):
    """Use the ordinary release path. Hold every fit until its scheduled turn."""
    def start_workers(self, bundle, summary, pending, stopped, recovered):
        self.queued = []
        self.workers = SimpleNamespace(depth=lambda *_: 0, dispatch=lambda: None, close=lambda: None,
                                       submit=lambda _, job: self.queued.append(job))
        self.donors = _native.DonorIndex()
        self.pending_probes = []

    def prime(self, data, learner, unit):
        self.learner, self.writer = learner, learner.writer
        self.proposal_version = learner.writer.version
        self.run_id = f"allocation/{unit.name}/{unit.seed}"
        self.prompts = {r["entry"]: dict(entry=r["entry"], revision=self.reader.revision, terms=r["prompt"])
                        for r in data["rows"]}
        self.families = {r["entry"]: str(r["family"]) for r in data["rows"]}
        self.panel = list(zip(data["rows"], data["requests"][str(unit.seed)], strict=True))
        self.seeded = set()
        if unit.name in ("mature", "unseeded"):
            initial = []
            for i, row in enumerate(data["rows"]):
                entry, terms = row["entry"], row["prompt"]
                binding = dict(structure=row["structure"], assignment=row["assignment"])
                ground = _native.validate_assignment(**binding)
                answers = json.loads(_native.execute(ground, [x for x, _ in terms]))
                if [a.get("value") for a in answers] != [y for _, y in terms]:
                    raise ValueError("invalid visible parent")
                # Withhold one in five parents by opportunity order alone.
                # All-parent cohorts make both maturity controls identical.
                if unit.name == "mature" and i % 5 != 4:
                    self.seeded.add(entry)
                    retained.remember(self.parents, entry, binding, retained.perfect_score(len(terms)),
                                      attribution.historical())
                if i % 4 == 0:
                    initial.append(dict(**binding, run="warm", cursor=i, entry=entry,
                                        origin=attribution.historical(), model_version=learner.writer.version,
                                        solver="archived", policy="frozen", rng_ref=str(i)))
            self.archive.enqueue(initial)
            self.archive.drain()
            self.archive.refresh()
            for entry in self.archive.entry_ids:
                self.donors.add(entry, self.prompts[entry]["terms"])
        self.initial = set(self.archive.entry_ids)
        self.prior = self.current_discovery.report()
        # Occupied rows are only donor controls. The frozen proposal order,
        # including rows which already have support, is identical for every arm.
        self.before = self.archive.stats()

    def execute(self, timed):
        started = perf_counter_ns() if timed else None
        for offset in range(0, len(self.panel), 8):
            page = [(self.prompts[row["entry"]], request["model"]) for row, request in self.panel[offset:offset+8]]
            self.decoded_pages.append(page)
            self.release_page()
        counts, structures, per_strategy = Counter(), Counter(), Counter()
        steps, eligible = [], set()
        for start in range(0, len(self.queued), 8):
            fits = []
            for job in self.queued[start:start+8]:
                tags, source = job["origin"], job["structure"]
                terms = [job["prompt"]["terms"][i] for i in job["subset"]]
                trial = fit(dict(prompt=terms), source, "control", timed)
                answer = trial["fit"]
                structures[source] += 1
                counts["attempts"] += 1
                counts["solver_calls"] += "solver" in trial["trace"]
                counts["invalid"] += trial.get("invalid", False)
                counts[answer["outcome"]] += 1
                counts["work_exhausted"] += trial["cause"] == "smt_work_limit"
                per_strategy[tags["operation"]] += 1
                if timed:
                    counts["fit_cpu_ns"] += trial["fit_cpu_ns"]
                    if tags["operation"] == "independent":
                        counts["independent_fit_cpu_ns"] += trial["fit_cpu_ns"]
                    if "solver" in trial["trace"]:
                        counts["fallback_request_cpu_ns"] += trial["fit_cpu_ns"]
                if not trial.get("invalid"):
                    fits.append(dict(run=self.run_id, cursor=job["cursor"], entry=job["prompt"]["entry"],
                                     origin=tags, model_version=job["model_version"], solver=trial["solver"],
                                     policy=self.allocation.identity, rng_ref=str(job["cursor"]), structure=source,
                                     assignment=answer["assignment"] if answer["ground"] else None))
            self.archive.enqueue(fits)
            self.archive.drain()
            eligible = {e for e, in self.archive.db.execute("SELECT DISTINCT entry FROM current_examples")} - self.initial
            steps.append(dict(attempts=counts["attempts"], entries=sorted(eligible - self.seeded),
                              rediscoveries=sorted(eligible & self.seeded),
                              elapsed_ns=perf_counter_ns() - started if timed else None))
        stats = self.archive.stats()
        diversity = self.current_discovery.report()
        unseeded = eligible - self.seeded
        result = dict(eligible=sorted(eligible), inherited=sorted(self.initial), pending=stats["pending"],
                      exposure={e: dict(donor=e in self.initial, seeded_parent=e in self.seeded)
                                for e in self.prompts},
                      unseeded=sorted(unseeded), rediscoveries=sorted(eligible & self.seeded),
                      families=dict(Counter(self.families[e] for e in unseeded)), invalid=counts["invalid"],
                      blocks=steps)
        for k in ("first_current", "improvement", "alternative", "behaviors", "coordinated", "retried"):
            result[k] = diversity[k] - self.prior[k]
        for k in ("by_strategy", "by_route", "indirect", "by_band"):
            result[k] = dict(Counter(diversity[k]) - Counter(self.prior[k]))
        work = dict(counts, allocation=self.allocation.report(), proposals=dict(per_strategy),
                    pending=self.archive.ledger.pending(), checked=stats["checked"] - self.before["checked"],
                    distinct_structures=len(structures), singletons=sum(v == 1 for v in structures.values()))
        return Result(work, result, expected=dict(invalid=0, first_current=len(eligible), pending=0),
                      missing={"learning": "frozen proposals and optimizer, no training step"})


def matched(results):
    """Use common completed blocks. Report seed, family and time variation."""
    rows = []
    for key, pair in results["pairs"].items():
        trials = eligible_trials(results, pair)
        if not trials:
            continue
        timed = key in results["timing_pairs"]
        duration = min(t["outcomes"]["blocks"][-1]["elapsed_ns"] for t in trials) if timed else None
        boundaries = set.intersection(*({b["attempts"] for b in t["outcomes"]["blocks"]} for t in trials))
        fits = max(boundaries, default=0)
        control = next((t for t in trials if t["arm"] == "control"), None)
        for trial in trials:
            blocks = trial["outcomes"]["blocks"]
            by_fit = next((b for b in blocks if b["attempts"] == fits), None)
            by_time = [b for b in blocks if timed and b["elapsed_ns"] <= duration]
            # Compare completed blocks, never fractional credit for work
            # crossing a boundary. Keep the time windows paired within seed.
            windows, previous = [], 0
            if timed:
                for quarter in range(1, 5):
                    done = max((len(b["entries"]) for b in by_time
                                if 4 * b["elapsed_ns"] <= quarter * duration), default=0)
                    windows.append(done - previous)
                    previous = done
            work, outcomes = trial["work"], trial["outcomes"]
            allocation = work["allocation"]["counts"]
            n, seconds = len(outcomes["unseeded"]), trial["cost"]["elapsed_s"]
            saved = None
            if timed and control:
                saved = control["work"].get("independent_fit_cpu_ns", 0) - work.get("independent_fit_cpu_ns", 0)
            rows.append(dict(arm=trial["arm"], unit=pair["unit"]["name"], seed=pair["unit"]["seed"],
                             completed=n, rediscoveries=len(outcomes["rediscoveries"]),
                             all_firsts=outcomes["first_current"], families=outcomes["families"],
                             improvements=outcomes["improvement"], all_strategy=outcomes["by_strategy"],
                             all_route=outcomes["by_route"], behavior=outcomes["behaviors"],
                             all_indirect=outcomes["indirect"],
                             effective_rate=allocation.get("independent", 0) / allocation["model_opportunities"],
                             released_fit_cpu_ns=saved,
                             per_1000_fits=n * 1000 / work["attempts"],
                             per_hour=n * 3600 / seconds if timed and seconds else None,
                             seconds_per_entry=seconds / n if timed and n else None,
                             window_gains=windows,
                             common_fits=fits, fit_matched=len(by_fit["entries"]) if by_fit else None,
                             fit_rediscoveries=len(by_fit["rediscoveries"]) if by_fit else None, timed=timed,
                             common_ns=duration,
                             time_rediscoveries=len(by_time[-1]["rediscoveries"]) if by_time else (0 if timed else None),
                             time_matched=len(by_time[-1]["entries"]) if by_time else (0 if timed else None),
                             elapsed_s=seconds if timed else None, work=work))
    return rows


def sensitivity(rows, families):
    """Paired spreads, without treating related recipients as independent."""
    controls = {(row["unit"], row["seed"]): row for row in rows if row["arm"] == "control"}
    differences = {}
    for row in rows:
        if row["arm"] == "control":
            continue
        other = controls.get((row["unit"], row["seed"]))
        if other is None:
            continue
        group = differences.setdefault((row["unit"], row["arm"]), [])
        group.append((row, other))

    def spread(values):
        values = list(values)
        if values:
            return dict(n=len(values), minimum=min(values), mean=mean(values), maximum=max(values))

    reports = []
    for (unit, arm), pairs in differences.items():
        def without(sample, family):
            return sample["completed"] - sample["families"].get(family, 0)

        deltas = {k: spread(a[k] - b[k] for a, b in pairs if None not in (a[k], b[k]))
                  for k in ("completed", "fit_matched", "time_matched", "per_1000_fits", "per_hour")}
        reports.append(dict(unit=unit, arm=arm, paired_seed_differences=deltas,
            omit_family=spread(mean(without(a, f) - without(b, f) for a, b in pairs) for f in families),
            quarter_differences=spread(i - j for a, b in pairs
                                       for i, j in zip(a["window_gains"], b["window_gains"], strict=True))))
    return reports


def compare(directory, export, destination=None, *, unseeded=False):
    torch.set_num_threads(1)
    data, learner = read(directory), model(Export(export))
    active = None
    with tempfile.TemporaryDirectory() as tmp:
        scratch = None
        def setup(unit, arm):
            nonlocal active, scratch
            if scratch is not None:
                scratch.cleanup()
            scratch = tempfile.TemporaryDirectory(dir=tmp)
            cold = unit.name == "cold"
            policy = policies(cold)[arm]
            initialize(directory, data, scratch.name)
            active = Trial(directory / "catalog", Path(scratch.name),
                           "cpu", current=True, seed=unit.seed, archive_transfer=True, allocation_policy=policy)
            active.prime(data, learner, unit)

        def execute(unit, arm):
            try:
                return active.execute(bool(destination))
            finally:
                active.close()

        if destination:
            files = [Path(__file__), *(Path(sys.modules[f"oeis_learn.{name}"].__file__)
                                       for name in ("allocation", "run", "attribution"))]
            settings = dict(work_limit=LIMIT, arms={name: asdict(p) for name, p in policies().items()},
                            fit="control", bootstrap=512, block=8, initial_donor_stride=4,
                            missing_every=5, unseeded="donors only", warm=data.get("warm"))
            units = list(schedule())
            if unseeded:
                # Small paired diagnostic with the same number of opportunities.
                units = list(paired(("unseeded",), ("control", "release-related"), seeds=SEEDS[:1]))
            results = run(destination, receipts(data, files), settings, units, execute, setup=setup)
            samples = matched(results)
            families = {str(r["family"]) for r in data["rows"]}
            print(json.dumps(dict(timing_pairs=len(results["timing_pairs"]), unsafe=results["unsafe"],
                                  samples=samples, spreads=sensitivity(samples, families))))
        else:
            for arm in ("control", "chain-2-mixed", "release-related", "release-stateful"):
                unit = next(u for u in schedule() if u.name == "mature" and arm in u.order)
                setup(unit, arm)
                result = execute(unit, arm)
                if any(result.outcomes[k] != v for k, v in result.expected.items()):
                    raise ValueError("unreconciled experiment")
                print(json.dumps(dict(arm=arm, attempts=result.work["attempts"],
                                      unseeded=len(result.outcomes["unseeded"]),
                                      rediscoveries=len(result.outcomes["rediscoveries"]),
                                      pending=result.work["pending"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "time", "unseeded"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("export", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    args = parser.parse_args()
    if (args.mode != "check") != (args.destination is not None):
        parser.error("paired comparisons require a results directory")
    compare(args.directory, args.export, args.destination, unseeded=args.mode == "unseeded")
