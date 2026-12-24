"""Frozen controlled families and a synthetic chronological slice.

python study/relatives.py check
python study/relatives.py time PRIVATE_DIRECTORY

No endpoint model, reserved outcomes or hand-inspected relatives enter this
comparison. The exact query labels are read only by the assessment step.
The historical generation 1/18 summaries do not certify the absence of
earlier model exposure to all structural clones. No out-of-time claim follows.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import re
import sys
import tempfile
from time import perf_counter_ns

import torch
from oeis_learn import _native, attribution, evaluation, learning, matching, related
from replay import Result, capture, run
from workloads import paired

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "tests"))
from fixtures.catalog import fixture_catalog

FITS = 2
DEPTH = 3
REVISION = "controlled-families/v1"
COUNT = ("(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) "
         "(set $b0 (add (get $b0) (int 1)))) (return (get $b0)))")
CONSTANT = "(program (return (param.get p0)))"


@dataclass(frozen=True)
class Solution:
    generation: int
    entry: str
    structure: str
    assignment: tuple = ()
    alternatives: tuple = ()

    def keys(self):
        return {_native.RelatedIndex.canonical(s) for s in (self.structure, *self.alternatives)}


def clean(records, targets, cut):
    """Remove the entire target alias component before fitting or learning."""
    if any(r.entry in targets and r.generation <= cut for r in records):
        raise ValueError("already exposed target at chronological cut")
    hidden = {k for r in records if r.entry in targets for k in r.keys()}
    changed = True
    while changed:
        size = len(hidden)
        for r in records:
            keys = r.keys()
            if hidden.intersection(keys):
                hidden.update(keys)
        changed = len(hidden) != size
    return [r for r in records if r.generation <= cut
            and r.entry not in targets and hidden.isdisjoint(r.keys())]


def serial_recipients(rows, structure, assignment):
    """Independent exhaustive oracle. Every fixture has 40 original signed pairs."""
    package = _native.frozen_package(structure, list(assignment))
    indices = sorted({str(i) for pairs in rows.values() for i, _ in pairs}, key=int)
    actual = json.loads(_native.execute_frozen(package, _native.guest_bytes(), indices))
    values = {int(a["index"]): a["value"] for a in actual if a["outcome"] == "value"}
    return sorted(e for e, pairs in rows.items() if len(pairs) >= 20 and
                  all(values.get(i) == str(v) for i, v in pairs))


def ident(n):
    return f"A{900000 + n:06}"


class Fixture:
    """The two cuts reuse labels. They are dependent controls, never pooled."""
    def __init__(self, cut):
        # The family labels describe generators independently of source syntax.
        self.labels = {}
        self.rows, self.records = {}, []
        self.cut = cut

        def add(n, g, family, fn, expression, *args):
            entry = ident(n)
            self.labels[entry] = family
            self.rows[entry] = [(x, fn(x)) for x in range(40)]
            source = expression if expression.startswith("(program") else f"(program (return {expression}))"
            self.records.append(Solution(g, entry, source, tuple(map(str, args))))

        add(101, 1, "scale", lambda x: x, COUNT)
        add(102, 1, "scale", lambda x: 3*x, "(mul (param.get p0) $index)", 3)
        add(103, 1, "shifted-square", lambda x: x*x + 1,
            "(add (mul $index $index) (param.get p0))", 1)
        add(104, 1, "shifted-square", lambda x: x*x, "(mul $index $index)")
        add(105, 1, "constant", lambda x: 1, "(int 1)")
        add(106, 1, "constant", lambda x: -3, CONSTANT, -3)
        add(107, 1, "piecewise", lambda x: 4*x + int(x >= 20),
            "(add (mul (param.get p0) $index) (select (lt $index (param.get p1)) (int 0) (int 1)))", 4, 20)
        add(1, 2, "scale", lambda x: 4*x, "(add (add $index $index) (add $index $index))")
        add(2, 3, "shifted-square", lambda x: x*x + 7, "(sub (mul $index $index) (param.get p0))", -7)
        add(3, 4, "constant", lambda x: 5, "(add (int 1) (param.get p0))", 4)
        add(4, 5, "cube", lambda x: x*x*x, "(mul $index (mul $index $index))")
        add(5, 6, "piecewise", lambda x: 4*x if x < 20 else -4*x,
            "(mul $index (select (lt $index (param.get p0)) (param.get p1) (param.get p2)))", 20, 4, -4)
        self.queries = [r.entry for r in self.records if cut < r.generation <= 6]
        # An earlier exact structural clone and a later record are traps for a
        # target-ID-only filter. A separate unsolved recipient duplicates x.
        add(201, 1, "shifted-square", lambda x: x*x + 2, "(sub (mul $index $index) (param.get p0))", -2)
        add(301, 7, "cube", lambda x: x**3, "(mul (mul $index $index) $index)")
        self.rows[ident(401)] = [(x, x) for x in range(40)]
        selected = clean(self.records, set(self.queries), cut)
        self.archive = {r.entry: r for r in selected}
        self.prompts = {e: dict(entry=e, revision=REVISION, terms=[(str(i), str(v)) for i, v in pairs[:20]])
                        for e, pairs in self.rows.items() if e in self.archive or e in self.queries}
        self.donors = [related.Donor(r.entry, r.structure, capture.digest(asdict(r)), r.assignment)
                       for r in selected]
        self.root = capture.digest([asdict(r) for r in selected])

    def relatives(self, entry):
        return {e for e in self.archive if self.labels[entry] == self.labels[e]}

    def model(self):
        """One freshly initialized CPU step with an exact ordered exposure receipt."""
        rows = [(e, (self.prompts[e]["terms"], json.loads(_native.tokens(r.structure)), 20))
                for e, r in sorted(self.archive.items())]
        class Clean:
            revision, examples = REVISION, len(rows)

            def sample_examples(self, rng, size):
                assert size == len(rows)
                yield from rows

        observed = []
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(83)
            learner = learning.Learner("cpu")
            learner.update(Clean(), Random(83), (len(rows),), observe=observed.append)
        if observed != [r[1][1] for r in rows] or set(self.queries) & {e for e, _ in rows}:
            raise ValueError("training exposure mismatch")
        model = learning.compact_model(learner.capture(), dict(model_version=learner.writer.version))
        return model, dict(version=learner.writer.version, weights=learning.compact_weights_digest(model),
                           exposure=capture.digest(rows), entries=[e for e, _ in rows])


def adapt(source):
    """One typed edit. Repeated bigint ones become one shared adjustable slot."""
    used = [int(x) for x in re.findall(r"param.get p([0-9]+)", source)]
    changed = source.replace("(int 1)", f"(param.get p{1 + max(used, default=-1)})")
    changed = _native.RelatedIndex.canonical(changed)
    _native.tokens(changed)
    return changed


def arms():
    return ("current", "random", "shape", "body", "updates", "idf", "structure", "encoder",
            "writer", "combined", "live", "combined+adapt", "live+adapt")


def shape(prompt):
    values = [int(v) for _, v in prompt["terms"]]
    return tuple((x < y) - (x > y) for x, y in zip(values, values[1:]))


def baseline(method, prompt, donors, prompts, seed):
    ids = sorted(donors)
    if method == "random":
        Random(seed).shuffle(ids)
        return ids
    if method == "shape":
        direction = shape(prompt)
        return sorted(ids, key=lambda e: (-sum(x == y for x, y in zip(direction, shape(prompts[e]))), e))
    # Draw without replacement by rebuilding the existing bucket after
    # each selected witness. A bucket can run out before the requested depth.
    chosen = []
    while ids:
        index = _native.DonorIndex()
        for entry in ids:
            index.add(entry, prompts[entry]["terms"])
        entry = index.choose(prompt["entry"], prompt["terms"], seed + len(chosen))
        if entry is None:
            break
        ids.remove(entry)
        chosen.append(entry)
    return chosen


def proposals(learner, prompt, seed):
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        sampled = learner.writer.sample(*learner.encode([prompt]), [18])
    # A fixed sketch can be chosen from the visible shape without a known
    # target program. Only live selection additionally uses the writer prefix.
    return [COUNT if any(shape(prompt)) else CONSTANT], sampled


def rank(index, method, prompt, seed):
    donors = {d.entry: d for d in index.donors.values()}
    if method in ("current", "random", "shape"):
        return baseline(method, prompt, donors, index.prompts, seed), None
    sketches, generated = proposals(index.learner, prompt, seed)
    if method == "live":
        result = index.live(prompt, generated, structures=sketches, limit=DEPTH)
        for row in result["results"]:
            index.dispatch(row, prompt, index.membership, index.learner)
    else:
        # Unlike a self query, the visible sketch can match a donor exactly.
        channel = "structure" if method in ("body", "updates", "idf") else method
        query = dict(entry=prompt["entry"], structures=sketches, mode=channel, group="entry")
        result = index._rank(query, prompt, {k: [] for k in index.donors}, len(donors), [], live=False)
        if channel != method:
            result["results"].sort(key=lambda r: (-r["scores"][method], r["entry"]))
    return [row["entry"] for row in result["results"]], result


def fit(structure, prompt):
    job = structure, prompt["terms"]
    answer, = json.loads(_native.fit_batch([job], False))
    solver = answer["outcome"] == "needs_solver"
    if solver:
        answer, = json.loads(_native.fit_batch([job], True))
    if answer["ground"] is not None:
        _native.validate_assignment(answer["structure"], answer["assignment"], answer["ground"])
    return answer, "solver" if solver else "fast"


def assess(data, ranking, attempts):
    """Consult labels and recipient sets only once all fits have finished."""
    queries = {}
    known = {r.entry for r in data.records if r.generation <= data.cut}
    direct, other, all_programs = set(), set(), set()
    for entry, ordered in ranking.items():
        eligible = data.relatives(entry)
        rank = next((i for i, donor in enumerate(ordered, 1) if donor in eligible), None)
        children = [r for r in attempts if r["target"] == entry]
        hits = [r for r in children if entry in r["recipients"]]
        if hits:
            direct.add(entry)
        for child in children:
            other.update(set(child["recipients"]) - known - {entry})
            if child["outcome"] == "fitted":
                all_programs.add(child["structure"])
        queries[entry] = dict(family=data.labels[entry], donors=len(eligible), available_rank=rank,
            rank_miss=bool(eligible) and rank is None, absent=not eligible,
            recall={k: int(rank <= k) if rank else 0 for k in sorted({1, 5, 20, DEPTH})},
            fitted=sum(r["outcome"] == "fitted" for r in children),
            rediscovered=bool(hits), false_friends=sum(r["donor"] in eligible and r not in hits
                                                      for r in children), order=ordered)
    gains = direct | other
    available = [q for q in queries.values() if not q["absent"]]
    recall = {depth: sum(q["recall"][depth] for q in available) / len(available)
              if available else None for depth in sorted({1, 5, 20, DEPTH})}
    return dict(queries=queries, absent=len(queries) - len(available),
                coverage=len(available) / len(queries), recall=recall,
                direct=sorted(direct), other=sorted(other), net=sorted(gains),
                distinct_structures=len(all_programs), per_1000_fits=1000 * len(gains) / len(attempts))


def shortlist_losses(records):
    """Explicitly pair the exhaustive and live rankings on the same cut and seed."""
    left = records["combined"]["queries"]
    right = records["live"]["queries"]
    def found(q):
        return q["recall"].get(DEPTH, q["recall"].get(str(DEPTH)))
    return dict(
        lost_at_depth=[e for e, q in left.items() if found(q) and not found(right[e])],
        gained_at_depth=[e for e, q in right.items() if found(q) and not found(left[e])],
        lost_direct=sorted(set(records["combined"]["direct"]) - set(records["live"]["direct"])),
        gained_direct=sorted(set(records["live"]["direct"]) - set(records["combined"]["direct"])))


class Trial:
    """One fresh archive, one fixed learner, one equal-budget candidate arm."""
    def __init__(self, stack, data, model, seed, arm):
        self.data, self.seed, self.arm = data, seed, arm
        self.learner = learning.Learner("cpu")
        self.learner.load_compact(model)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        catalog = fixture_catalog(root)(data.rows, revision=REVISION)
        self.session = stack.enter_context(evaluation.FittedReplay(
            catalog, root / "work", rules=[], slice_limit=128))
        for entry, prompt in data.prompts.items():
            if self.session.index.prompt(entry) != prompt["terms"]:
                raise ValueError("different held-back prompt")
        _native.clear_tested()

    def execute(self, timed):
        data, arm, session = self.data, self.arm, self.session
        phase, counters = Counter(), Counter()
        clock = perf_counter_ns if timed else lambda: 0
        start = clock()
        method = arm.partition("+")[0]
        index = related.RelatedSearch(data.cut, data.root, data.donors, data.prompts, self.learner)
        phase["refresh"] = clock() - start
        ranking, attempts, requests = {}, [], []
        sample = None
        for j, entry in enumerate(data.queries):
            prompt = data.prompts[entry]
            begin = clock()
            ordered, report = rank(index, method, prompt, self.seed + j)
            phase["query"] += clock() - begin
            if len(ordered) < FITS:
                raise ValueError(f"insufficient opportunities for {entry} in {method}")
            ranking[entry] = ordered
            if method == "live":
                sample = report["results"][0], prompt
                counters["shortlist"] += report["scope"]["shortlist"]
            for donor in ordered[:FITS]:
                parent = data.archive[donor]
                begin = clock()
                structure = adapt(parent.structure) if arm.endswith("+adapt") else parent.structure
                changed = structure != parent.structure
                counters["edits"] += changed
                child, solver = fit(structure, prompt)
                phase["fit"] += clock() - begin
                counters[solver] += 1
                counters[child["outcome"]] += 1
                tags = attribution.origin("transfer_mutation" if changed else "transfer_refit",
                    parent=dict(reference=attribution.reference(donor, parent.structure, parent.assignment),
                                origin=attribution.origin("model")))
                assignment = child["assignment"] if child["ground"] is not None else None
                attempts.append(dict(target=entry, donor=donor, structure=child["structure"],
                                     assignment=assignment, outcome=child["outcome"], edit=changed,
                                     recipients=[]))
                requests.append(dict(run="held-out", cursor=len(attempts), entry=entry, origin=tags,
                    model_version=self.learner.writer.version, solver=solver, policy="fixed",
                    rng_ref=f"{self.seed}/{j}", structure=child["structure"], assignment=assignment))
        if sample:
            self.learner.invalidate()
            try:
                index.dispatch(*sample, index.membership, self.learner)
            except ValueError as exc:
                if "stale" not in str(exc):
                    raise
                counters["rejected_stale"] += 1
            else:
                return Result({}, {}, mismatch="stale live result survived update")
        begin = clock()
        session.enqueue(requests)
        session.drain()
        session.publisher.verify()
        for cursor, entry in session.db.execute("""SELECT json_extract(p.data,'$.cursor'), c.entry
                FROM fitted_proposals p JOIN recipient_verdicts v ON v.evaluation=p.evaluation
                JOIN current_support c ON c.verdict=v.id ORDER BY 1,2"""):
            attempts[cursor - 1]["recipients"].append(entry)
        phase["evaluate"] = clock() - begin
        end = clock()
        truth = {}
        expected = []
        for attempt in attempts:
            if attempt["assignment"] is None:
                expected.append([])
                continue
            key = attempt["structure"], tuple(attempt["assignment"])
            if key not in truth:
                truth[key] = serial_recipients(data.rows, *key)
            expected.append(truth[key])
        phase["independent_oracle"] = clock() - end
        outcomes = assess(data, ranking, attempts)
        outcomes.update(attempts=attempts, recipients=[a["recipients"] for a in attempts])
        work = dict(queries=len(data.queries), fits=len(attempts), costs=dict(counters),
                    guest=session.stats().get("guest_calls", 0), membership=data.root)
        if timed:
            work.update(phase_ns=dict(phase), active_ns=end - start,
                        mean_query_ns=phase["query"] / len(data.queries),
                        mean_fit_ns=phase["fit"] / len(attempts))
            outcomes["per_active_hour"] = len(outcomes["net"]) * 3.6e12 / (end - start)
        return Result(work, outcomes, expected=dict(recipients=expected))


def compare(destination=None):
    # Train once before opening the evaluation workload. Every arm reloads
    # the exact same compact weights and starts from an empty fit cache.
    timed = destination is not None
    fixtures = {cut: Fixture(cut) for cut in (1, 2)}
    trained = {cut: data.model() for cut, data in fixtures.items()}
    with ExitStack() as scratch:
        task = None

        def setup(unit, arm):
            nonlocal task
            scratch.close()
            cut = int(unit.name[-1])
            task = Trial(scratch, fixtures[cut], trained[cut][0], unit.seed, arm)

        def execute(unit, arm):
            return task.execute(timed)

        names = ("family-1", "chronological-2")
        if not timed:
            checked = {}
            for unit in paired(names, arms(), seeds=(8,)):
                for arm in unit.order:
                    setup(unit, arm)
                    item = execute(unit, arm)
                    if item.mismatch or item.outcomes["recipients"] != item.expected["recipients"]:
                        raise ValueError(f"{unit.name}/{arm} disagrees with exhaustive oracle")
                    checked[unit.name + "/" + arm] = dict(work=item.work, outcomes=item.outcomes)
                outcomes = {arm: checked[unit.name + "/" + arm]["outcomes"] for arm in unit.order}
                outcomes["live"]["shortlist_losses"] = shortlist_losses(outcomes)
            return checked
        files = [Path(__file__), HERE / "workloads.py", REPO / "tests/fixtures/catalog.py",
                 *(Path(m.__file__) for m in (matching, evaluation, learning, related, _native))]
        receipts = dict(panel=capture.digest({cut: [asdict(r) for r in data.records]
                                              for cut, data in fixtures.items()}),
            code={p.name: capture.file_digest(p) for p in files}, features=_native.RelatedIndex.policies(),
            guest=sha256(_native.guest_bytes()).hexdigest(), model={k: v[1] for k, v in trained.items()},
            catalog=capture.digest(fixtures[1].rows), split=matching.SPLIT)
        settings = dict(fits_per_query=FITS, depth=DEPTH, controls=arms(),
                        alternative="one fresh bigint slot shared by literal ones",
                        solver_work=_native.solver_work_limit(), templates="visible shape only",
                        training="one clean CPU step, seed 83, 20 held-out terms per donor",
                        history="historical model clone exposure not independently recoverable",
                        stop="all scheduled pairs or clean stop")
        answer = run(destination, receipts, settings, list(paired(names, arms())), execute, setup=setup)
        result = {k: answer[k] for k in ("status", "unsafe", "pending", "timing_pairs", "retry_timing")}
        result["shortlist"] = {}
        for key in answer["timing_pairs"]:
            pair = answer["pairs"][key]
            if all(row["selection"] != "unsafe" for row in pair["observations"]):
                # JSON receipts convert integer keys to strings on disk.
                outcomes = {row["arm"]: row["outcomes"] for row in pair["observations"]}
                result["shortlist"][key] = shortlist_losses(outcomes)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "time"))
    parser.add_argument("destination", nargs="?", type=Path)
    args = parser.parse_args()
    if (args.action == "time") != (args.destination is not None):
        parser.error("time requires an output directory, check accepts no output directory")
    print(json.dumps(compare(args.destination), sort_keys=True, indent=2))
