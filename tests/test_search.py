import json

import pytest

from fixtures.drivers import drain_run, next_page
from fixtures.learner import sample_tokens
from fixtures.parents import parent_choices, position_parents
from fixtures.queues import waiting
from fixtures.visible import visible_batch
from oeis_learn import _native
from oeis_learn.attribution import origin
from oeis_learn.retained import Parents
from oeis_learn.run import Run
from oeis_learn.workers import fit_inputs


def test_visible_error_and_rare_parent():
    a = "(program (return (int 0)))"
    data = [(str(i), str(x)) for i, x in enumerate([0, 0, 0, 1, 0, 0])]

    def score(source):
        return json.loads(visible_batch([(source, data)]))[0][1]

    zero = score(a)
    rare = score("(program (return (int 1)))")
    assert rare["match_mask"] == [False, False, False, True, False, False]
    pool = Parents()

    def add(name, sc):
        pool.add(dict(structure=name, assignment=[], score=sc))

    add("zero", zero)
    add("rare", rare)
    assert [p["structure"] for p in parent_choices(pool)] == ["zero", "rare"]
    add("tie", zero)
    assert parent_choices(pool)[0]["structure"] == "zero"
    worse = dict(zero, errors=[0, 0, 0, 0.5, 0, 0], mean_error=0.5 / 6, error_ratio=["1", "c"])
    add("closer", worse)
    assert parent_choices(pool)[0]["structure"] == "closer"
    wide = str(10**250)
    rows = json.loads(
        visible_batch(
            [
                (
                    "(program (return (to_bigint (to_control $index))))",
                    [("-1", "3"), ("1", "1"), ("2", wide)],
                )
            ]
        )
    )[0][1]
    assert rows["match_mask"] == [False, True, False]
    assert rows["errors"] == [1.0, 0.0, 1.0]


def test_subset_fit_and_checker_do_not_choose_next_edit(catalog, tmp_path, monkeypatch):
    from uuid import UUID

    # Refit lineage includes the proposal ID derived from run ID and cursor.
    # Hold both fixed so the hidden last term is the only difference.
    monkeypatch.setattr("oeis_learn.run.uuid4", lambda: UUID(int=14))
    p = "(program (return (mul (param.get p5) $index)))"
    pairs = [(i, 3 * i) for i in range(-2, 98)]
    masks = []
    next_edits = []
    for flip in [False, True]:
        final = pairs[:-1] + [(97, pairs[-1][1] + int(flip))]
        root = catalog({"A000001": final}, name=str(flip))
        with Run(root, tmp_path / ("r" + str(flip)), "cpu", seed=14) as run:
            prompt = json.loads(run.reader.page("", 1))[0]["prompt"]
            run.submit(prompt, p, subset=[1, 4, 7])
            drain_run(run, learn=False)
            parents = parent_choices(run.parents[prompt["entry"]])
            masks.append(parents)
            next_edits.append(_native.edits([run.edit_input(prompt, parents[0])])[0])
            assert bool(run.archive.examples) == (not flip)
            assert parents[0]["assignment"] == ["3"]
    assert masks[0] == masks[1]
    assert next_edits[0] == next_edits[1]


def test_proposal_deferrals_count_only_ordinary_backlog_and_actual_time(catalog, tmp_path, monkeypatch):
    import time
    from oeis_learn.state import saved_status

    root, dest = catalog({"A000001": [(0, 0), (1, 1)]}), tmp_path / "state"
    now = 0.0
    cpu = 0
    released = []

    def poll(timeout=0):
        nonlocal now
        now += .002 if timeout else 1
        return timeout

    def accept(timeout):
        nonlocal now, cpu
        now += .007 if timeout else 1
        cpu += 1

    with Run(root, dest, "cpu", clock=lambda: now) as run:
        depths = {"solver": 96}
        with monkeypatch.context() as patch:
            patch.setattr(time, "thread_time", lambda: cpu)
            patch.setattr(run.workers, "poll", poll)
            patch.setattr(run, "accept_results", accept)
            patch.setattr(run.workers, "depth", lambda *stages: sum(depths.get(s, 0) for s in stages))
            patch.setattr(run, "decode_pages", lambda: released.append(True))
            run.batch()
            depths.update(fast=32, evaluation=64)
            run.batch()  # Exactly 96 ordinary jobs still permits a proposal.
            depths["evaluation"] += 1
            run.batch()
        live = run.progress()
        assert released == [True, True] and live["proposal_deferrals"] == 1
        assert live["proposal_deferral_seconds"] == pytest.approx(.009)
        assert live["training_metrics"]["result_cpu_seconds"] == 4
        assert live["training_metrics"]["proposal_cpu_seconds"] == 0
    saved = saved_status(dest)
    with Run(root, dest, "cpu", clock=lambda: now) as run:
        for key in ("proposal_deferrals", "proposal_deferral_seconds", "proposal_deferrals_from_generation"):
            assert run.progress()[key] == saved[key] == live[key]
        assert run.progress()["training_metrics"] == saved["training_metrics"] == live["training_metrics"]


def test_deferral_depths_sample_queued_and_assigned_jobs_before_poll(catalog, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from oeis_learn.state import saved_status

    root, dest = catalog({"A000001": [(0, 0), (1, 1)]}), tmp_path / "depths"
    now = 0.0
    # Hold solver pressure at its own boundary while crossing the ordinary one.
    queued = dict(fast=31, evaluation=59, solver=88)
    assigned = dict(fast=1, evaluation=5, solver=8)
    slots = [SimpleNamespace(stage=s, active=range(n), lane="check" if s == "evaluation" else s) for s, n in assigned.items()]

    def poll(timeout=0):
        if timeout:  # Finishing a fast fit changes the mix after the deferral decision.
            queued["fast"] -= 1
            queued["evaluation"] += 1
        return []

    with Run(root, dest, "cpu", clock=lambda: now) as run:
        with monkeypatch.context() as patch:
            patch.setattr(run.workers, "slots", slots)
            scheduler = SimpleNamespace(depth=lambda stage: queued.get(stage, 0), next_stage=lambda lane: None)
            patch.setattr(run.workers, "scheduler", scheduler)
            patch.setattr(run.workers, "poll", poll)
            patch.setattr(run, "decode_pages", lambda: None)
            run.batch()
            assert run.progress()["proposal_deferral_depths"]["samples"] == 0  # Exactly 96 ordinary jobs.
            queued["evaluation"] += 1
            run.batch()
            first = run.progress()["proposal_deferral_depths"]
            assert first["last"] == first["totals"] == dict(fast=32, evaluation=65)
            now = .999
            run.batch()
            assert run.progress()["proposal_deferral_depths"] == first
            now = 1.0
            run.batch()
            last = run.progress()["proposal_deferral_depths"]
            assert first["samples"] == 1 and last["samples"] == 2 and run.proposal_deferrals == 3
            assert last["last"] == dict(fast=30, evaluation=67)
            assert last["totals"] == dict(fast=62, evaluation=132)
    assert saved_status(dest)["proposal_deferral_depths"] == last
    with Run(root, dest, "cpu", clock=lambda: now) as run:
        assert run.progress()["proposal_deferral_depths"] == last


def test_grouped_catalog_reads_match_single_pages_through_bad_rows_and_wrap(catalog, tmp_path, monkeypatch):
    import sqlite3
    from types import SimpleNamespace

    entries = {f"A{i:06}": [(0, 0)] if 9 <= i <= 16 else [(0, 0), (1, i)] for i in range(1, 146)}
    root = catalog(entries)
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("INSERT INTO entries(aid) VALUES (?)", (b"last",))
    reader = _native.CatalogReader(str(root))
    expected, errors, cursor = [], [], ""
    while rows := json.loads(reader.page(cursor, 8)):
        expected.append([row["prompt"] for row in rows if row["prompt"] is not None])
        errors.extend(f"{r['entry']}: {r['error']}" for r in rows if r["error"])
        cursor = rows[-1]["entry"]
    assert not expected[1] and len(expected[-1]) == 1 and cursor.startswith("!invalid/")

    with Run(root, tmp_path / "grouped", "cpu") as run:
        original, sizes = run.reader, []

        def fetch(after, size):
            sizes.append(size)
            return original.page(after, size)

        with monkeypatch.context() as patch:
            patch.setattr(run, "reader", SimpleNamespace(page=fetch))
            assert run.catalog_pages(20) == expected and sizes == [128, 32]
            assert (run.cursor, run.source_errors, run.last_source_error) == (cursor, len(errors), errors[-1])
            assert run.pass_usable == sum(map(len, expected)) and run.passes == 0
            assert next_page(run, wrap=False) is None
            assert run.catalog_pages(3) == expected[:3]
            assert sizes[-2:] == [24, 24] and run.cursor == "A000024"
            assert (run.passes, run.pass_usable, run.source_errors) == (1, 16, len(errors) + 8)


def test_sampled_program_order_and_rng_resume_after_one_released_page(catalog, tmp_path):
    from contextlib import closing
    from unittest.mock import patch
    import torch

    root = catalog({f"A{i:06}": [(n, i + n) for n in range(6)] for i in range(1, 129)})
    def open_run():
        return Run(root, tmp_path / "state", "cpu", seed=953, fast_workers=1, solver_workers=1, check_workers=1)

    def continuation(run):
        rows = []
        def record(prompt, structure, *, source, **kwargs):
            if source == "model":
                rows.append((prompt["entry"], structure, run.proposal_version))
        with patch.object(run, "propose", record):
            while run.decoded_pages:
                run.release_page()
            assert len(rows) == 56
            run.decode_pages()
            while run.decoded_pages:
                run.release_page()
            assert len(rows) == 120
        return rows, run.rng.getstate(), run.learning_rng.getstate(), torch.get_rng_state().tolist()

    with closing(open_run()) as run:
        run.decode_pages()
        with patch.object(run, "propose"):
            run.release_page()
        run.save()
        expected = continuation(run)
    with closing(open_run()) as resumed:
        assert continuation(resumed) == expected


def test_default_decode_preserves_pages_under_pressure_and_across_resume(catalog, tmp_path, monkeypatch):
    from oeis_learn.state import saved_status
    from oeis_learn.writer import Writer

    entries = {f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 71)}
    entries["A000070"] = [(n, n + 100) for n in range(24)]
    entries["A000065"] = [(0, 0)]  # An excluded row in the final partial page.
    root, dest = catalog(entries), tmp_path / "wide"
    identity, zero = "(program (return $index))", "(program (return (int 0)))"
    targets = [json.loads(_native.tokens(source)) for source in (identity, zero)]
    decoded, submitted = [], []
    sample, propose = Writer.sample, Run.propose

    def observe_sample(writer, memory, padding, budgets):
        decoded.append((len(budgets), writer.version))
        labels = [targets[i % 2] for i in range(len(budgets))]
        return sample_tokens(sample.__get__(writer), memory, padding, [16] * len(budgets), labels)

    def observe_proposal(run, prompt, structure, subset=None, retry_position=None, *, source=None, **kwargs):
        if source == "model":
            submitted.append((prompt["entry"], structure, run.proposal_version))
        propose(run, prompt, structure, subset, retry_position, source=source, **kwargs)

    monkeypatch.setattr(Writer, "sample", observe_sample)
    monkeypatch.setattr(Run, "propose", observe_proposal)
    monkeypatch.setattr(_native, "draws", lambda jobs: [identity] * len(jobs))
    with Run(root, dest, "cpu", seed=3) as run:
        known = json.loads(run.reader.prompt("A000070"))
        run.submit(known, "(program (return (add $index (param.get p0))))")
        drain_run(run)
        version = run.writer.version
        # Hold a real fast queue just below its watermark. Only the first
        # scheduling page can enter it before the run checkpoints.
        monkeypatch.setattr(run.workers, "dispatch", lambda **_: None)
        for _ in range(90):
            run.submit(known, identity)
        run.batch()
        run.batch()
        assert decoded == [(64, version)] and len(submitted) == 8
        assert run.progress()["training_metrics"]["released_pages"] == 1
        assert run.progress()["training_metrics"]["proposal_cpu_seconds"] > 0
        assert run.writer.version == version + 1 and run.cursor == "A000064"
        jobs = run.workers.pending()
        assert len(jobs) == 106 and not any(j.get("fast_only") for _, j in jobs)
    assert saved_status(dest)["proposal_batch_size"] == 64

    with Run(root, dest, "cpu", proposal_batch_size=3) as run:
        assert run.progress()["proposal_batch_size"] == 3 and run.workers.pending() == jobs
        drain_run(run, learn=False)
        run.train_pending()
        before = run.writer.version
        for page in range(1, 8):
            run.batch()
            assert len(submitted) == 8 * (page + 1)
            drain_run(run, learn=False)
        run.train_pending()
        assert run.writer.version == before + 7
        assert decoded == [(64, version)]
        assert submitted == [
            (f"A{i:06}", identity if i % 2 else zero, version) for i in range(1, 65)
        ]
        assert run.progress()["proposal_sources"]["independent"]["submitted"] == 64
        run.batch()
        assert decoded[1:] == [(3, run.writer.version), (2, run.writer.version)]
        assert [entry for entry, _, _ in submitted[64:]] == [f"A{i:06}" for i in range(66, 71)]
        assert run.passes == 0 and run.source_errors == 1


def test_independent_draws_keep_their_prompt_rows(catalog, tmp_path, monkeypatch):
    selected = list(range(4))
    entries = {f"A{i:06}": [(n, n) for n in range(4)] for i in range(1, 5)}
    root = catalog(entries)
    identity = "(program (return $index))"
    # Make every pending draw representable in the structural vocabulary.
    structures = [f"(program (return {expr}))" for expr in
                  ("(int 0)", "(int 1)", "(add $index (int 1))", "(mul $index $index)")]
    draws = []

    def native_draw(inputs):
        draws.append(len(inputs))
        return structures

    with Run(root, tmp_path / "state", "cpu", seed=4) as run:
        for entry in entries:
            run.submit(json.loads(run.reader.prompt(entry)), identity)
        drain_run(run)
        monkeypatch.setattr(run.writer, "sample", lambda memory, padding, budgets: [identity] * len(budgets))
        run.decode_pages()
        monkeypatch.setattr(run.rng, "choice", lambda parents: parents[0])
        monkeypatch.setattr(_native, "edits", lambda inputs, *lanes: [(identity, [0]) for _ in inputs])
        monkeypatch.setattr(_native, "draws", native_draw)
        monkeypatch.setattr(run.workers, "dispatch", lambda **_: None)
        run.batch()
        jobs = [job for _, job in run.workers.pending()]
        assert draws == [len(selected)]
        for source in ("model", "edit"):
            assert [j["prompt"]["entry"] for j in jobs if j["proposal_source"] == source] == list(entries)
        assert [(j["prompt"]["entry"], j["structure"]) for j in jobs if j["proposal_source"] == "independent"] == [
            (list(entries)[i], structure) for i, structure in zip(selected, structures, strict=True)
        ]
        assert run.progress()["proposal_sources"]["independent"]["submitted"] == len(selected)


def test_hard_satisfiable_fit_releases_the_solver_for_the_next_candidate():
    import subprocess
    import sys

    # Every modular test must pass because these integers are a witness.
    target = 1_000_003**2 * 1_000_033**3
    product = ("(program (return (mul (mul (param.get p0) (param.get p0)) "
               "(mul (param.get p1) (mul (param.get p1) (param.get p1))))))")
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    jobs = [dict(structure=source, prompt={"terms": [["0", str(value)]]}, subset=[0])
            for source, value in [(product, target), (square, 81)]]
    probe = """
import json
import sys
from oeis_learn import _native
from oeis_learn.workers import fit_inputs
print(_native.fit_batch(fit_inputs(json.load(sys.stdin)), True))
"""
    result = subprocess.run(
        [sys.executable, "-c", probe], input=json.dumps(jobs), text=True,
        capture_output=True, check=True, timeout=30,
    )
    hard, easy = json.loads(result.stdout)
    if hard["outcome"] == "fitted":
        x, y = map(int, hard["assignment"])
        assert x**2 * y**3 == target
    else:
        assert (hard["outcome"], hard["assignment"], hard["ground"]) == ("resource_exhausted", [], None)
    assert easy["outcome"] == "fitted" and int(easy["assignment"][0])**2 == 81


def test_refit_an_outlier_subset_scores_the_whole_visible_prompt():
    p = "(program (return (mul $index (param.get p0))))"
    terms = [(str(i), str(2 * i if i != 3 else 10000)) for i in range(1, 8)]
    jobs = [dict(structure=p, prompt={"terms": terms}, subset=positions)
            for positions in (list(range(len(terms))), [0, 1])]
    full, f = json.loads(_native.fit_batch(fit_inputs(jobs), True))
    assert full["outcome"] == "inconsistent" and f["assignment"] == ["2"]
    score = json.loads(visible_batch([(f["ground"], terms)]))[0][1]
    assert score["exact"] == 6 and score["match_mask"] == [
        True,
        True,
        False,
        True,
        True,
        True,
        True,
    ]
    assert 0.99 < score["errors"][2] < 1

def test_exact_ratio_orders_underflow_near_tie_and_genuine_tie():
    from fractions import Fraction

    y = 10**400
    for low, high in [(1, 2), (y // 2, y // 2 + 1)]:
        terms = [("0", "0"), ("1", str(y))]
        pool = Parents()
        for name, delta in [("worse", high), ("better", low), ("tied", low)]:
            source = f"(program (return (mul $index (int {y - delta}))))"
            _, score = json.loads(visible_batch([(source, terms)]))[0]
            num, den = [int(x, 16) for x in score["error_ratio"]]
            assert Fraction(num, den) == Fraction(delta, 2*y)
            pool.add(dict(structure=name, assignment=[], score=score))
        assert parent_choices(pool)[0]["structure"] == position_parents(pool)[0]["structure"] == "better"


def test_batch_fits_outlier_before_any_assigned_parent(catalog, tmp_path, monkeypatch):
    structure = "(program (return (mul $index (param.get p0))))"
    terms = [(i, 2*i if i != 3 else 10000) for i in range(1, 15)]
    root = catalog({"A000001": terms})
    with Run(root, tmp_path / "run", "cpu", seed=4) as run:
        monkeypatch.setattr(run.writer, "sample", lambda *args: [structure])
        monkeypatch.setattr(_native, "draws", lambda *args: [structure])
        for _ in range(12):
            run.batch()
            drain_run(run, learn=False)
            p = run.parents.get("A000001")
            if p and parent_choices(p)[0]["score"]["exact"] == 6:
                assert parent_choices(p)[0]["score"]["match_mask"] == [True, True, False, True, True, True, True]
                break
        else:
            raise AssertionError("no all-position near miss from ordinary proposals")
        assert not run.archive.examples


def test_solver_pressure_waits_before_new_draws_and_preserves_cursors(catalog, tmp_path, monkeypatch):
    # The square of a fixed parameter must match the full source after drain.
    root = catalog({"A000001": [(i, 1) for i in range(24)]})
    state = tmp_path / "state"
    slow = "(program (return (mul (param.get p0) (param.get p0))))"
    with Run(root, state, "cpu", seed=3) as run:
        prompt = next_page(run)[0]
        for cursor in range(1, 98):
            run.workers.submit("solver", dict(cursor=cursor, structure=slow, subset=[0], prompt=prompt,
                                              origin=origin("model"), model_version=0))
        run.ordinal = 97
        import os
        import signal

        solvers = [i for i, slot in enumerate(run.workers.slots) if slot.lane == "solver"]
        assert len(solvers) == 2
        for index in solvers:
            os.kill(run.workers.slots[index].process.pid, signal.SIGSTOP)
        monkeypatch.setattr(run.writer, "sample", lambda *args: pytest.fail("released while full"))
        for _ in range(3):
            run.batch()
        assert run.ordinal == 97 and run.proposal_deferrals == 3
        assert run.solver_capacity_skips == 0
        assert run.solver_capacity_recoveries == 0
        assert run.workers.depth("solver") == 97
        assert run.workers.cancel(solvers[0]) == []
        assert run.workers.depth("solver") == 97
    cursors = list(range(1, 98))
    for count in (4, 1):
        with Run(root, state, "cpu", solver_workers=count) as run:
            assert [j["cursor"] for stage, j in run.workers.pending() if stage == "solver"] == cursors
            run.workers.dispatch()
            assert len([w for w in run.workers.activity() if w["stage"] == "solver"]) == count
            if count == 1:
                drain_run(run)
                assert run.worker_failures == 0 and run.archive.entry_ids == ["A000001"]


def test_fast_backlog_preserves_every_accepted_solver_debt_and_resumes_once(catalog, tmp_path):
    import os
    import signal

    from oeis_learn.state import replay, saved_status
    from qualification_replay import complete_fits

    root = catalog({"A000001": [(i, -1) for i in range(4)], "A000002": [(i, 81) for i in range(100)]})
    state = tmp_path / "run"
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    identity = "(program (return $index))"
    with Run(root, state, "cpu", solver_workers=2) as run:
        background, target = next_page(run)
        workers = run.workers

        def finish_fast(count):
            complete_fits(run, "fast", count)

        run.propose(background, square, subset=[0])
        finish_fast(1)
        first_solver = next(s.process.pid for s in workers.slots if s.lane == "solver")
        os.kill(first_solver, signal.SIGSTOP)
        os.waitpid(first_solver, os.WUNTRACED)
        workers.dispatch()
        assert [w["stage"] for w in workers.activity()] == ["solver"]

        for _ in range(95):
            run.propose(background, identity)
        for _ in range(2):
            run.propose(target, square, source="archive_transfer", tags=origin("transfer_refit"))
        recovered, queued = run.ordinal - 1, run.ordinal
        run.submit(background, square, subset=[0])  # Already reserved.
        reserved = run.ordinal
        for _ in range(2):
            run.propose(background, identity)
        run.propose(background, square, subset=[0])
        reopened = run.ordinal
        finish_fast(95)
        for _ in range(92):
            run.propose(background, identity)

        # All three accepted proposals retain their solver request even
        # when just one solver seat is free at the completion boundary.
        finish_fast(3)
        assert [j["cursor"] for j in waiting(workers, "solver")] == [recovered, queued, reserved]
        assert workers.depth("solver") == 4
        assert run.transfer_metrics["solver_capacity_skips"] == run.solver_capacity_skips == 0
        finish_fast(3)
        assert waiting(workers, "solver")[-1]["cursor"] == reopened
        assert run.solver_capacity_recoveries == 0

    assert saved_status(state)["solver_capacity_recoveries"] == 0
    with Run(root, state, "cpu", solver_workers=1) as run:
        pending = [j["cursor"] for s, j in run.workers.pending() if s == "solver"]
        assert pending == [1, recovered, queued, reserved, reopened]
        drain_run(run, learn=False)
        assert run.transfer_metrics["solver_fits"] == 2 and run.archive.full == 1
        assert run.solver_capacity_recoveries == run.solver_capacity_skips == 0
    assert replay(root, state, target["entry"])[0]["outcome"] == "pass"


def test_scoped_fit_progress_and_bad_position_isolation():
    from contextlib import closing
    from oeis_learn.workers import Workers
    from worker_fixture import run_jobs

    prompt = {"terms": [["-1", "8"], ["1", "9"]]}
    request = dict(structure="(program (return (param.get p0)))", prompt=prompt)
    jobs = [dict(request, cursor=i, subset=[i]) for i in range(2)]
    events = []

    def report(index, encoded):
        events.append((index, None if encoded is None else json.loads(encoded)["assignment"]))

    assert _native.fit_batch(fit_inputs(jobs), False, report) is None
    assert events == [(0, None), (0, ["8"]), (1, None), (1, ["9"])]
    with closing(Workers(None, fast_workers=1, solver_workers=1, check_workers=1)) as pool:
        pid = pool.slots[0].process.pid
        for job in [jobs[0], dict(request, cursor=2, subset=[-1]), jobs[1]]:
            pool.submit("fast", job)
        replies = run_jobs(pool)
        assert [job["cursor"] for _, job, _, _ in replies] == [0, 2, 1]
        assert replies[0][2]["assignment"] == ["8"] and replies[0][3] is None
        assert replies[1][2] is None and replies[1][3]
        assert replies[2][2]["assignment"] == ["9"] and replies[2][3] is None
        assert pool.slots[0].process.pid == pid


def test_mixed_fast_batch_and_compact_visible_results(catalog, tmp_path):
    identity = "(program (return $index))"
    zero = "(program (return (int 0)))"
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    with Run(root, tmp_path / "run", "cpu") as run:
        prompt = next_page(run)[0]
        pid = next(s.process.pid for s in run.workers.slots if s.lane == "fast")
        for source in [identity, "invalid", zero]:
            run.submit(prompt, source)
        results = []
        while len(results) < 3:
            results.extend(run.workers.poll(0.1))
        assert [(j["cursor"], result["outcome"]) for _, j, result, _ in results] == [
            (1, "fitted"), (2, "invalid_source"), (3, "fitted")
        ]
        run.accept_results(results)
        drain_run(run, learn=False)
        assert run.execution_failures == {"invalid_source": 1}
        assert pid == next(s.process.pid for s in run.workers.slots if s.lane == "fast")
        assert run.archive.entry_ids == ["A000001"]
        parent = parent_choices(run.parents["A000001"])[0]
        assert parent["structure"] == identity and parent["score"]["exact"] == len(prompt["terms"])
        assert run.archive.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (2,)


def test_reserved_failure_is_counted_without_entering_search(catalog, tmp_path):
    root = catalog({"A000001": [(0, 1), (1, 0), (2, 0), (3, 0)]})
    with Run(root, tmp_path / "run", "cpu") as run:
        prompt = next_page(run)[0]
        source = "(program (return (to_bigint (to_control (sub (int 1) $index)))))"
        run.submit(prompt, source)
        drain_run(run, learn=False)
        assert not run.progress()["execution_failures"]
        assert run.archive.db.execute(
            "SELECT json_extract(result,'$.stop_reason') FROM recipient_verdicts").fetchone() == ("invalid_operation",)
        parent = parent_choices(run.parents["A000001"])[0]
        assert parent["score"]["exact"] == 2 and not parent["score"].get("failures")
        assert not run.archive.examples


def test_one_batched_edit_keeps_deep_failures_local(catalog, tmp_path, monkeypatch):
    from unittest.mock import patch

    deep = "(program (return " + "(add (int 0) " * 253 + "(int 0)" + ")" * 253 + "))"
    identity = "(program (return $index))"
    slot = "(program (return (param.get p0)))"
    root = catalog({f"A{i:06}": [(n, n) for n in range(2*(i + 9))] for i in range(1, 9)})
    dest = tmp_path / "mixed"
    with Run(root, dest, "cpu", seed=2) as run:
        prompts = next_page(run)
        parents = [deep, identity, slot, identity, slot, identity, slot, identity]
        for prompt, parent in zip(prompts, parents):
            assignment = ["2"] if parent == slot else []
            ground = _native.validate_assignment(parent, assignment)
            score = json.loads(visible_batch([(ground, prompt["terms"])]))[0][1]
            pool = Parents()
            pool.add(dict(structure=parent, assignment=assignment, score=score))
            run.parents[prompt["entry"]] = pool
        random_bits = run.rng.getrandbits
        def ordinary_edit_seed(bits):
            if bits == 64:
                return 99
            return random_bits(bits)
        monkeypatch.setattr(run.allocation, "stateful", lambda: False)
        monkeypatch.setattr(run.rng, "getrandbits", ordinary_edit_seed)
        monkeypatch.setattr(run.rng, "random", lambda: 0.25)
        monkeypatch.setattr(run.writer, "sample", lambda *args: [identity] * 8)
        monkeypatch.setattr(_native, "draws", lambda _: [identity] * 8)
        with patch.object(_native, "edits", wraps=_native.edits) as edits:
            run.batch()
            edits.assert_called_once()
            jobs, = edits.call_args.args
        assert jobs == [(s, i, 99, s == slot) for i, s in enumerate(parents, 10)]
        results = _native.edits(jobs)
        assert results[0] is None
        pending = [j for _, j in run.workers.pending()]
        for p, result in zip(prompts, results):
            jobs = [j for j in pending if j["prompt"]["entry"] == p["entry"]]
            assert [j["structure"] for j in jobs[:2]] == [identity, identity]
            assert [j["proposal_source"] for j in jobs] == ["model", "independent"] + (["edit"] if result else [])
            if result is None:
                assert len(jobs) == 2
            else:
                assert (jobs[2]["structure"], jobs[2]["subset"]) == result
        drain_run(run, learn=False)
        assert run.execution_failures["invalid_edit"] == 1 and len(run.archive.examples) == 8
        sources = run.progress()["proposal_sources"]
        assert [sources[key]["submitted"] for key in ("model", "independent", "edit")] == [8, 8, 7]
        assert not run.progress()["current_discovery"]["full_by_source"]
    with Run(root, dest, "cpu") as run:
        assert run.archive.generation == 1 and run.execution_failures["invalid_edit"] == 1


def test_invalid_visible_index_can_still_supply_a_slotted_edit_parent(catalog, tmp_path, monkeypatch):
    structure = "(program (return (mul (to_bigint (to_control $index)) (param.get p0))))"
    root = catalog({"A000001": [(i, 2*i) for i in [-1, 1, 2, 3, 4, 5, 6, 7]]})
    with Run(root, tmp_path / "subset", "cpu", seed=4) as run:
        monkeypatch.setattr(run.writer, "sample", lambda *args: [structure])
        monkeypatch.setattr(_native, "draws", lambda *args: [structure])
        for _ in range(10):
            run.batch()
            drain_run(run, learn=False)
            if run.parents:
                break
        parent = parent_choices(run.parents["A000001"])[0]
        assert parent["assignment"] == ["2"]
        assert parent["score"]["match_mask"] == [False, True, True, True]
        assert parent["score"]["errors"] == [1.0, 0.0, 0.0, 0.0]
        assert run.execution_failures["invalid_operation"] >= 2 and not run.archive.examples


@pytest.mark.parametrize("last_matches", [True, False])
def test_index_work_limit_retries_one_subset_without_leaking_the_repair_score(catalog, tmp_path, last_matches):
    source = "(program (local $c control) (local $x bigint) (loop $c (to_control $index) (set $x (add (get $x) (param.get p0)))) (return (get $x)))"
    indices = [0, 1, 2, 1_000_001, 1_000_002, 1_000_003, 1_000_004, 1_000_005]
    root = catalog({"A000001": [(i, 2*i + (not last_matches and i == indices[3])) for i in indices]})
    with Run(root, tmp_path / "run", "cpu") as run:
        run.retry_seed = f"{4:064x}"  # Cursor one retries positions 0, 1, 2.
        run.propose(next_page(run)[0], source, source="model")
        drain_run(run)
        # The fourth position is unknown until a larger budget settles it.
        # A failed attempt must not be learned as a genuine wrong answer.
        assert run.archive.stats()["pending_layouts"] == 1
        assert "A000001" not in run.parents and not run.archive.examples
        assert run.archive.retry(extra_tiers=3) == 1
        drain_run(run)
        assert not run.archive.ledger.pending()
        # Extra verification fuel cannot repair an edit score. Neither
        # the positive nor negative verifier outcome supplies a parent.
        assert "A000001" not in run.parents
        assert run.archive.stats()["pending_layouts"] == 0
        assert run.execution_failures["resource_exhausted"] == run.allocation.counts["subset_retries"] == 1
        assert not run.archive.examples and run.writer.version == 0
        assert run.progress()["proposal_sources"]["model"] == {"submitted": 1, "first_full_solves": 0}


def test_optimizer_refills_only_fast_workers_before_training(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    with Run(root, tmp_path / "state", "cpu", fast_workers=2, solver_workers=1, check_workers=1) as run:
        prompt = next_page(run)[0]
        for _ in range(4):
            run.submit(prompt, "(program (return $index))")
        run.workers.submit("solver", dict(waiting(run.workers, "fast")[0], cursor=5))

        def update(*_args):
            assert [len(s.active) for s in run.workers.slots if s.lane == "fast"] == [2, 2]
            assert run.workers.scheduler.depth("solver") == 1
            return 0
        monkeypatch.setattr(run.learner, "update", update)
        run.update_learner(1)
        drain_run(run, learn=False)


def test_hidden_suffix_does_not_change_visible_search(catalog, tmp_path, monkeypatch):
    def choices(suffix):
        pairs = [(i, i if i < 20 else suffix) for i in range(30)]
        root = catalog({"A000001": pairs}, name=f"catalog{suffix}")
        with Run(root, tmp_path / str(suffix), "cpu", seed=17, proposal_batch_size=1) as run:
            prompt, = next_page(run)
            run.submit(prompt, "(program (return (int 0)))", source="model")
            drain_run(run, learn=False)
            proposals = []
            monkeypatch.setattr(run, "propose", lambda *a, **kw: proposals.append((a, kw)))
            run.batch()
            assert [kw["source"] for _, kw in proposals].count("independent") == 1
            return prompt["terms"], parent_choices(run.parents["A000001"])[0], proposals

    assert choices(0) == choices(123)


def test_policy_receipt_resumes_and_hidden_suffix_cannot_change_allocations(catalog, tmp_path):
    from contextlib import closing

    streams = []
    for i in range(2):
        terms = [(j, j if j < 20 else j + 20 * i) for j in range(100)]
        path = tmp_path / f"policy-{i}"
        root = catalog({"A000001": terms}, name=f"policy-catalog-{i}")
        with closing(Run(root, path, "cpu", seed=7)) as run:
            prompt, = next_page(run)
            assert all(x == y for x, y in prompt["terms"])
            for _ in range(50):
                run.allocation.stateful()
            saved = run.allocation.snapshot()
            run.save()
            expected = [run.allocation.stateful() for _ in range(128)]
        with closing(Run(root, path, "cpu")) as resumed:
            assert resumed.allocation.snapshot() == saved
            streams.append([resumed.allocation.stateful() for _ in range(128)])
            assert streams[-1] == expected
    assert streams[0] == streams[1]


def test_saved_allocation_and_transfer_cannot_change_implicitly(catalog, tmp_path):
    from contextlib import closing

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    path = tmp_path / "alloc-state"
    with closing(Run(root, path, "cpu", archive_transfer=True, seed=11)) as run:
        prompt, = next_page(run)
        run.submit(prompt, "(program (return $index))", source="model")
        drain_run(run, learn=False)
        report = run.progress()
        assert report["current_discovery"]["first_current"] == 1
        assert report["current_discovery"]["behaviors"] == 1
        assert report["allocation"]["counts"]["fit_attempts"] == 1
        run.save()
    with closing(Run(root, path, "cpu")) as run:
        assert run.archive_transfer and run.progress()["allocation"] == report["allocation"]
    with pytest.raises(ValueError, match="migrate"):
        Run(root, path, "cpu", archive_transfer=False)


def test_held_out_failure_and_service_pressure_leave_all_exploration_inputs_unchanged(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    from uuid import UUID
    from oeis_learn.allocation import Allocation

    monkeypatch.setattr("oeis_learn.run.uuid4", lambda: UUID(int=511))
    model = "(program (return (add $index (int 1))))"

    def capture(failure, backlog):
        root = catalog({"A000001": [(i, i + 1 + int(i == failure)) for i in range(220)],
                        "A000002": [(i, i) for i in range(220)]}, name=f"source-{failure}")
        with closing(Run(root, tmp_path / str(failure), "cpu", archive_transfer=True,
                         seed=511, fast_workers=1, solver_workers=1, check_workers=1 + bool(backlog))) as run:
            prompt, donor = next_page(run)
            if backlog:
                admit = run.archive._admit
                monkeypatch.setattr(run.archive, "_admit",
                                    lambda *args: admit(*args, probes=[(prompt["entry"], 215)]))
            run.submit(prompt, model, source="model")
            run.submit(donor, "(program (return $index))", source="model")
            drain_run(run, learn=False)
            assert run.archive.entry_ids == [donor["entry"]]
            # Depth is a real verification priority input. Change it and
            # the sparse evidence without adding another donor.
            verdict, = run.archive.db.execute("SELECT id FROM recipient_verdicts WHERE entry=?",
                                              (prompt["entry"],)).fetchone()
            check = run.archive.publisher.verdict(verdict)["check"]
            assert check["matched"] == failure
            assert bool(check.get("sparse")) == bool(backlog)
            records = []
            monkeypatch.setattr(run.workers, "depth", lambda *args: backlog)
            monkeypatch.setattr(run, "clock", lambda: 1.0 + backlog)
            for arm in (None, "maturity", "stateful", "double"):
                run.allocation = Allocation(511, study=arm)
                for _ in range(512):
                    run.allocation.model(True)
                jobs = []
                monkeypatch.setattr(run.workers, "submit", lambda stage, job: jobs.append((stage, job)))
                for _ in range(12):
                    run.decoded_pages.append([(prompt, model)] * 8)
                    run.release_page()
                assert any(job["proposal_source"] == "archive_transfer" for _, job in jobs)
                assert any(job["proposal_source"] == "independent" for _, job in jobs)
                # Fixed external solver responses make retry decisions comparable.
                first = jobs[0][1]
                run._fit_result("fast", first, {"outcome": "needs_solver"})
                run._fit_result("solver", first, {"outcome": "inconsistent"})
                assert [stage for stage, job in jobs[-2:]] == ["solver", "solver"]
                records.append((jobs, run.rng.getstate(), run.learning_rng.getstate(), run.allocation.snapshot(),
                                run.writer.version, run.execution_failures.copy(), run.transfer_metrics.copy(),
                                [parent_choices(run.parents[p["entry"]]) for p in (prompt, donor)]))
            return records

    assert capture(111, 0) == capture(199, 10000)


def test_replay_deferred_solver_timeout_on_both_sides_of_checkpoint(catalog, tmp_path):
    from qualification_replay import complete_fits

    root = catalog({"A000001": [(i, 1) for i in range(25)]})
    timeout = dict(stage="solver", cause="solver_wall_timeout", elapsed_seconds=5.0)
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    decisions = []
    for resume in (False, True):
        state = tmp_path / str(resume)
        with Run(root, state, "cpu", seed=11, solver_workers=1) as run:
            run.submit(next_page(run)[0], square, subset=[1])
            waiting = complete_fits(run, "fast", 1, decisions=[(1, {"outcome": "needs_solver"}, None)])
            if not resume:
                decisions.append(complete_fits(run, "solver", 1, decisions=[(1, None, timeout)]))
        with Run(root, state, "cpu", solver_workers=1) as run:
            if resume:
                decisions.append(complete_fits(run, "solver", 1, decisions=[(1, None, timeout)]))
            assert run.worker_failure_causes["solver_wall_timeout"] == 1
            assert not run.workers.pending() and not run.archive.ledger.pending()
            assert not run.archive.entry_ids and run.ordinal == 1
        assert decisions[-1] == waiting == [(1, (1,), 0)]
