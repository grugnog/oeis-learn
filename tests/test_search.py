import json

import pytest

from conftest import sample_tokens
from oeis_learn import _native
from oeis_learn.run import Parents, Run


def test_visible_error_and_rare_parent():
    a = "(program (return (int 0)))"
    data = [(str(i), str(x)) for i, x in enumerate([0, 0, 0, 1, 0, 0])]

    def score(source):
        return json.loads(_native.visible_batch([(source, data)]))[0][1]

    zero = score(a)
    rare = score("(program (return (int 1)))")
    assert rare["match_mask"] == [False, False, False, True, False, False]
    pool = Parents()

    def add(name, sc):
        pool.add(dict(structure=name, assignment=[], score=sc))

    add("zero", zero)
    add("rare", rare)
    assert [p["structure"] for p in pool.choices()] == ["zero", "rare"]
    add("tie", zero)
    assert pool.choices()[0]["structure"] == "zero"
    worse = dict(zero, errors=[0, 0, 0, 0.5, 0, 0], mean_error=0.5 / 6, error_ratio=["1", "c"])
    add("closer", worse)
    assert pool.choices()[0]["structure"] == "closer"
    wide = str(10**250)
    rows = json.loads(
        _native.visible_batch(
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


def test_restored_perfect_winner_can_improve_a_weaker_position_witness():
    terms = [("0", "0"), ("1", "1")]
    prompt = dict(terms=terms)
    def candidate(expr):
        structure = f"(program (return {expr}))"
        _, score = json.loads(_native.visible_batch([(structure, terms)]))[0]
        return dict(structure=structure, assignment=[], score=score)

    pool = Parents()
    incumbent, weaker, tied = map(candidate, ("$index", "(int 0)", "(add $index (int 0))"))
    pool.winner = incumbent
    pool.by_position = {0: weaker, 1: incumbent}
    pool.validate(prompt)
    assert not pool.perfect
    pool.add(tied)
    assert pool.perfect and pool.winner is incumbent
    assert pool.by_position == {0: tied, 1: incumbent}
    pool.validate(prompt)
    assert pool.perfect


def test_subset_fit_and_checker_do_not_choose_next_edit(catalog, tmp_path):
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
            run.drain(learn=False)
            parents = run.parents[prompt["entry"]].choices()
            masks.append(parents)
            next_edits.append(_native.edits([run.edit_input(prompt, parents[0])])[0])
            assert bool(run.archive.examples) == (not flip)
            assert parents[0]["assignment"] == ["3"]
    assert masks[0] == masks[1]
    assert next_edits[0] == next_edits[1]


def test_proposal_deferrals_count_only_ordinary_backlog_and_actual_time(catalog, tmp_path, monkeypatch):
    import time
    from collections import deque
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
        queues = {stage: deque() for stage in run.workers.queues}
        with monkeypatch.context() as patch:
            patch.setattr(time, "thread_time", lambda: cpu)
            patch.setattr(run.workers, "poll", poll)
            patch.setattr(run, "accept_results", accept)
            patch.setattr(run.workers, "queues", queues)
            patch.setattr(run, "decode_pages", lambda: released.append(True))
            queues["cross_admit"].extend(range(8))
            queues["solver"].extend(range(96))
            run.batch()
            for stage in ("fast", "visible", "admit"):
                queues[stage].extend(range(32))
            run.batch()  # Exactly 96 ordinary jobs still permits a proposal.
            queues["admit"].append(97)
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
    from collections import deque
    from types import SimpleNamespace
    from oeis_learn.state import saved_status

    root, dest = catalog({"A000001": [(0, 0), (1, 1)]}), tmp_path / "depths"
    now = 0.0
    queued = dict(fast=31, visible=30, admit=29, solver=120, cross_admit=8)
    queues = {stage: deque(range(n)) for stage, n in queued.items()}
    assigned = dict(fast=1, visible=2, admit=3, solver=8, cross_admit=2)
    slots = [SimpleNamespace(stage=s, active=deque(range(n))) for s, n in assigned.items()]

    def poll(timeout=0):
        if timeout:  # Finishing a fast fit changes the mix after the deferral decision.
            queues["visible"].append(queues["fast"].popleft())
        return []

    with Run(root, dest, "cpu", clock=lambda: now) as run:
        with monkeypatch.context() as patch:
            patch.setattr(run.workers, "slots", slots)
            patch.setattr(run.workers, "queues", queues)
            patch.setattr(run.workers, "poll", poll)
            patch.setattr(run, "decode_pages", lambda: None)
            run.batch()
            assert run.progress()["proposal_deferral_depths"]["samples"] == 0  # Exactly 96 ordinary jobs.
            queues["admit"].append(None)
            run.batch()
            first = run.progress()["proposal_deferral_depths"]
            assert first["last"] == first["totals"] == dict(fast=32, visible=32, admit=33)
            now = .999
            run.batch()
            assert run.progress()["proposal_deferral_depths"] == first
            now = 1.0
            run.batch()
            last = run.progress()["proposal_deferral_depths"]
            assert first["samples"] == 1 and last["samples"] == 2 and run.proposal_deferrals == 3
            assert last["last"] == dict(fast=30, visible=34, admit=33)
            assert last["totals"] == dict(fast=62, visible=66, admit=66)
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
            assert run.page(wrap=False) is None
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

    def observe_proposal(run, prompt, structure, subset=None, *, source=None, **kwargs):
        if source == "model":
            submitted.append((prompt["entry"], structure, run.proposal_version))
        propose(run, prompt, structure, subset, source=source, **kwargs)

    monkeypatch.setattr(Writer, "sample", observe_sample)
    monkeypatch.setattr(Run, "propose", observe_proposal)
    monkeypatch.setattr(_native, "draws", lambda jobs: [identity] * len(jobs))
    with Run(root, dest, "cpu", seed=3) as run:
        known = json.loads(run.reader.prompt("A000070"))
        run.submit(known, identity)
        run.drain()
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
        assert len(jobs) == 106 and sum(j.get("fast_only", False) for _, j in jobs) == 10
    assert saved_status(dest)["proposal_batch_size"] == 64

    with Run(root, dest, "cpu", proposal_batch_size=3) as run:
        assert run.progress()["proposal_batch_size"] == 3 and run.workers.pending() == jobs
        run.drain(learn=False)
        run.train_pending()
        before = run.writer.version
        for page in range(1, 8):
            run.batch()
            assert len(submitted) == 8 * (page + 1)
            run.drain(learn=False)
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


def test_switch_writer_after_a_real_update_with_buffered_pages(catalog, tmp_path):
    from assessment.replay_sampler import check_resume

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 130)})
    result = check_resume(root, tmp_path, "cpu", entry="A000001", program="(program (return $index))")
    assert set(result) == {"uninterrupted", "reference-to-reference", "reference-to-device", "device-to-reference"}
    for row in result.values():
        assert row["buffered_releases"] == 56 and row["fresh_releases"] == 64
        assert row["fresh_version"] == row["buffered_version"] + 1


@pytest.mark.parametrize("fault", ["initial-fallback", "dropped-page", "regrouped-pages"])
def test_switch_check_detects_pre_save_divergence(catalog, tmp_path, monkeypatch, fault):
    from assessment.replay_sampler import check_resume
    from oeis_learn.run import Run
    from oeis_learn.writer import DeviceGrammarError, Writer

    if fault == "initial-fallback":
        def fallback(*_):
            raise DeviceGrammarError("forced fallback")

        monkeypatch.setattr(Writer, "_sample_device", fallback)
        failure = "fell back during decode"
    elif fault == "dropped-page":
        save = Run.save

        def drop(run):
            if run.writer_backend == "device":
                run.decoded_pages.pop()
            return save(run)

        monkeypatch.setattr(Run, "save", drop)
        failure = "lost buffered work"
    else:
        release = Run.release_page

        def regroup(run):
            if len(run.decoded_pages) > 1:
                run.decoded_pages[0].extend(run.decoded_pages[1][:1])
                del run.decoded_pages[1][:1]
            return release(run)

        monkeypatch.setattr(Run, "release_page", regroup)
        failure = "released model pages"
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 130)})
    with pytest.raises(ValueError, match=failure):
        check_resume(root, tmp_path, "cpu", entry="A000001", program="(program (return $index))")


def test_independent_draws_keep_their_prompt_rows(catalog, tmp_path, monkeypatch):
    selected = list(range(4))
    entries = {f"A{i:06}": [(n, n) for n in range(4)] for i in range(1, 5)}
    root = catalog(entries)
    identity = "(program (return $index))"
    structures = [f"(program (return (int {i})))" for i in selected]
    draws = []

    def native_draw(inputs):
        draws.append(len(inputs))
        return structures

    with Run(root, tmp_path / "state", "cpu", seed=4) as run:
        for entry in entries:
            run.submit(json.loads(run.reader.prompt(entry)), identity)
        run.drain()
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


def test_cpu_workers_survive_cancellation(tmp_path):
    from worker_fixture import exercise_blocked

    for lane in ("solver", "admit", "cross_admit"):
        exercise_blocked(tmp_path, lane)


@pytest.mark.parametrize("stop_at", ["before_query", "check", "extraction"])
def test_solver_deadline_runs_without_coordinator_and_resumes_peers(catalog, tmp_path, monkeypatch, stop_at):
    import time
    from functools import partial

    from oeis_learn.state import saved_status
    from oeis_learn.workers import Workers
    from worker_fixture import build_shim, solver_stall

    root = catalog({f"A{i:06}": [(n, i * i) for n in range(24)] for i in range(9, 13)})
    state = tmp_path / "state"
    source = "(program (return (mul (param.get p0) (param.get p0))))"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, seed=2) as run:
        for cursor, prompt in enumerate(run.page(), 1):
            run.ordinal = cursor
            run.workers.submit("solver", dict(cursor=cursor, prompt=prompt, structure=source, subset=[0],
                                               stop_at=stop_at if cursor == 1 else None))
    with monkeypatch.context() as patch:
        ready = tmp_path / "started"
        if stop_at in ("check", "extraction"):
            patch.setenv("LD_PRELOAD", str(build_shim(tmp_path, stop_at)))
        patch.setenv("OEIS_TEST_READY", str(ready))
        patch.setattr("oeis_learn.run.Workers", partial(Workers, handler=solver_stall))
        with Run(root, state, "cpu", solver_workers=1, check_workers=1, solver_fit_seconds=1.5) as run:
            slot = next(s for s in run.workers.slots if s.lane == "solver")
            pid = slot.process.pid
            time.sleep(1.55)  # Queued before the acknowledgement, so the budget has not begun.
            assert slot.process.is_alive()
            run.workers.dispatch()
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert ready.exists(), run.workers.collect_ready()
            slot.transport.join(timeout=5)  # Leave the owner busy through expiry.
            assert not slot.transport.is_alive()
            run.accept_results(run.workers.collect_ready())
            report = run.progress()
            assert report["worker_failure_causes"]["solver_wall_timeout"] == 1
            receipt, = report["timeout_receipts"]
            assert receipt["attempt"]["cursor"] == 1 and receipt["attempt"]["pid"] == pid
            assert receipt["stage"] == "solver_fit" and receipt["cause"] == "solver_wall_timeout"
            assert 1.5 <= receipt["elapsed_seconds"] < 5 and report["worker_failures"] == 1
            assert next(s.process.pid for s in run.workers.slots if s.lane == "solver") != pid
            assert [job["cursor"] for _, job in run.workers.pending()] == [2, 3, 4]
    assert saved_status(state)["timeout_receipts"] == [receipt]
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        run.drain()
        assert run.worker_failures == 1 and not run.timeout_receipts
        assert run.archive.entry_ids == ["A000010", "A000011", "A000012"]
        run.submit(json.loads(run.reader.prompt("A000009")), source)
        run.drain()
        assert run.archive.entry_ids[-1] == "A000009"
    assert saved_status(state)["save_generation"] == 3
    assert "timeout_receipts" not in saved_status(state)


def test_solver_keeps_a_complete_reply_ready_at_expiry():
    import time
    from unittest.mock import Mock

    from oeis_learn.workers import solver_batch

    pipe, process, publish = Mock(), Mock(), Mock()
    started = time.monotonic_ns() - 2_000_000_000
    pipe.recv.side_effect = [("started", 12, started),
                            ("done", ["healthy"], None)]
    assert solver_batch(pipe, [{"cursor": 12}], publish, process, 1, {})
    assert pipe.recv.call_args_list[0].args[0] > time.monotonic()
    assert pipe.recv.call_args_list[1].args[0] < time.monotonic()
    process.kill.assert_not_called()
    assert [call.args for call in publish.call_args_list] == [
        ("started", 12, started), ("done", ["healthy"], None)]


def test_worker_exception_without_a_message_is_a_failed_solver_attempt(catalog, tmp_path, monkeypatch):
    from oeis_learn import workers
    from oeis_learn.state import saved_status
    from worker_fixture import solver_empty_error_worker

    root = catalog({f"A{i:06d}": [(n, i) for n in range(24)] for i in (9, 16)})
    dest = tmp_path / "state"
    monkeypatch.setattr(workers, "worker", solver_empty_error_worker)
    with Run(root, dest, "cpu", solver_workers=1, check_workers=1) as run:
        for cursor, prompt in enumerate(run.page(), 1):
            run.ordinal = cursor
            run.workers.submit("solver", dict(cursor=cursor, prompt=prompt, subset=[0],
                structure="(program (return (param.get p0)))"))
        run.drain()
        assert run.archive.entry_ids == ["A000016"]

    durable = saved_status(dest)
    assert durable["worker_failures"] == durable["execution_failures"]["worker_failure"] == 1
    assert durable["last_worker_failure"]["cursor"] == 1
    assert durable["last_worker_failure"]["detail"] == "MemoryError"
    assert durable["sequences_solved"] == 1


@pytest.mark.parametrize("profile", [False, True])
def test_solver_expires_during_a_partial_reply_and_requeues_its_peers(monkeypatch, profile):
    import time
    from socket import socketpair
    from oeis_learn import workers
    from worker_fixture import handle, partial_solver_worker

    sending, receiving = map(workers.SolverConnection, socketpair())
    try:
        sending.send(("done", ["already complete"], None))
        assert receiving.recv(time.monotonic() - 1) == ("done", ["already complete"], None)
    finally:
        sending.close()
        receiving.close()

    monkeypatch.setattr(workers, "worker", partial_solver_worker)
    from oeis_learn.timing import CoordinatorTiming
    timer = CoordinatorTiming("summary") if profile else None
    pool = workers.Workers(None, solver_workers=1, check_workers=1, solver_fit_seconds=0.2,
                           handler=handle, timing=timer)
    try:
        pid = next(s.process.pid for s in pool.slots if s.lane == "solver")
        for cursor in range(1, 4):
            pool.submit("solver", dict(cursor=cursor, block=cursor == 1, structure="private",
                                       prompt={"terms":[1, 2]}, subset=[1]))
        done = []
        deadline = time.monotonic() + 10
        while pool.depth() and time.monotonic() < deadline:
            done.extend(pool.poll(0.05))
        assert [job["cursor"] for _, job, _, _ in done] == [1, 2, 3]
        receipt = done[0][3]
        assert receipt["attempt"]["pid"] == pid
        if profile:
            outlier, = timer.snapshot()["timeouts"]
            assert outlier["worker_peak_bytes"] > 0 and outlier["replacement_ns"] > 0
            assert outlier["queue_ns"] >= 0 and outlier["age_ns"] >= 200_000_000
            assert outlier["subset"] == 1 and outlier["terms"] == 2 and outlier["structure_bytes"] == 7
            assert "private" not in str(outlier) and "worker_peak_bytes" not in str(receipt)
            assert not timer.solver_arrivals
        assert receipt["cause"] == "solver_wall_timeout" and 0.2 <= receipt["elapsed_seconds"] < 2
        assert [row[2:] for row in done[1:]] == [(2, None), (3, None)]
        assert next(s.process.pid for s in pool.slots if s.lane == "solver") != pid
    finally:
        pool.close()


def test_one_worker_poll_recovers_idle_exits_and_watches_replacements():
    from concurrent.futures import ThreadPoolExecutor
    from multiprocessing.connection import wait
    from multiprocessing.process import BaseProcess
    from threading import Event
    from unittest.mock import patch
    import time

    from oeis_learn.workers import Workers
    from worker_fixture import handle

    pool = Workers(None, solver_workers=1, check_workers=1, handler=handle)
    try:
        with patch.object(BaseProcess, "is_alive", side_effect=AssertionError("per-process poll")):
            for timeout in (0, 0.001):
                assert pool.poll(timeout) == []

        fast, solver, checker = pool.slots
        for slot in (fast, solver):
            slot.process.kill()
            assert wait([slot.process.sentinel], 10)
        with patch.object(pool._selector, "select", wraps=pool._selector.select) as select:
            assert pool.poll() == []
            select.assert_called_once_with(0)
        assert pool.slots[0] is not fast and pool.slots[1] is not solver and pool.slots[2] is checker

        # Kill the replacement during a timed poll. An idle relay has no reply
        # to wake the coordinator, so the kernel must report the exit itself.
        replacement = pool.slots[1]
        waiting = Event()
        select = pool._selector.select

        def observe_wait(timeout):
            waiting.set()
            events = select(timeout)
            assert replacement.process in [key.data for key, _ in events]
            return events

        def terminate():
            assert waiting.wait(10)
            replacement.process.kill()

        with ThreadPoolExecutor(1) as executor:
            killed = executor.submit(terminate)
            with patch.object(pool._selector, "select", observe_wait):
                assert pool.poll(10) == []
            killed.result()
        assert pool.slots[1] is not replacement and pool.slots[2] is checker
        pool.submit("solver", dict(cursor=7, block=False))
        done = []
        deadline = time.monotonic() + 10
        while not done and time.monotonic() < deadline:
            done.extend(pool.poll(0.1))
        assert [(job["cursor"], result, error) for _, job, result, error in done] == [(7, 7, None)]
    finally:
        pool.close()


def test_reply_arriving_after_its_queue_was_scanned_wakes_next_poll(monkeypatch):
    from queue import SimpleQueue
    from threading import Event
    from unittest.mock import patch

    from oeis_learn.workers import Workers
    from worker_fixture import handle

    relayed = {stage: Event() for stage in ("visible", "fast")}

    class ObservedQueue(SimpleQueue):
        stage = None

        def get(self):
            # The relay asks for its next request after publishing the whole
            # previous batch. Reply queues are drained with get_nowait().
            if self.stage:
                relayed[self.stage].set()
            request = super().get()
            self.stage = request[0] if request else None
            return request

    monkeypatch.setattr("oeis_learn.workers.SimpleQueue", ObservedQueue)
    pool = Workers(None, solver_workers=1, check_workers=1, handler=handle)
    try:
        def finish(stage, cursor):
            pool.submit(stage, dict(cursor=cursor, block=False))
            pool.dispatch()
            assert relayed[stage].wait(timeout=10)

        finish("visible", 1)
        collect = pool.collect

        def collect_with_late_reply(slot):
            result = collect(slot)
            if slot is pool.slots[-1]:
                finish("fast", 2)
            return result

        with patch.object(pool, "collect", collect_with_late_reply):
            first = pool.poll()
        assert pool._selector.select(0)  # The late reply is already buffered.
        second = pool.poll(10)
        assert [(s, j["cursor"], result, error) for s, j, result, error in first + second] == [
            ("visible", 1, 1, None), ("fast", 2, 2, None)]
        assert not pool.depth()
    finally:
        pool.close()


def test_partial_solver_pool_startup_releases_processes_and_relays(monkeypatch):
    from multiprocessing import active_children
    from threading import Thread

    import pytest
    from oeis_learn import workers

    before = {p.pid for p in active_children()}
    started = []

    class LimitedRelay(Thread):
        def start(self):
            if len(started) == 3:
                raise RuntimeError("thread limit reached")
            super().start()
            started.append(self)

    monkeypatch.setattr(workers, "Thread", LimitedRelay)
    with pytest.raises(RuntimeError, match="thread limit reached"):
        workers.Workers(None, solver_workers=4)
    assert not any(thread.is_alive() for thread in started)
    assert {p.pid for p in active_children()} == before


def test_hard_satisfiable_fit_releases_the_solver_for_the_next_candidate():
    import subprocess
    import sys

    # Every modular test must pass because these integers are a witness.
    target = 1_000_003**2 * 1_000_033**3
    product = ("(program (return (mul (mul (param.get p0) (param.get p0)) "
               "(mul (param.get p1) (mul (param.get p1) (param.get p1))))))")
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    jobs = [(product, [("0", str(target))]), (square, [("0", "81")])]
    probe = """
import json
import sys
from oeis_learn import _native
jobs = [(source, terms) for source, terms in json.load(sys.stdin)]
print(_native.fit_batch(jobs, True))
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
    assert (
        json.loads(_native.fit_batch([(p, terms)], True))[0]["outcome"]
        == "inconsistent"
    )
    f = json.loads(_native.fit_batch([(p, terms[:2])], True))[0]
    score = json.loads(_native.visible_batch([(f["ground"], terms)]))[0][1]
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
            _, score = json.loads(_native.visible_batch([(source, terms)]))[0]
            num, den = [int(x, 16) for x in score["error_ratio"]]
            assert Fraction(num, den) == Fraction(delta, 2*y)
            pool.add(dict(structure=name, assignment=[], score=score))
        assert pool.winner["structure"] == pool.by_position[0]["structure"] == "better"


def test_batch_fits_outlier_before_any_assigned_parent(catalog, tmp_path, monkeypatch):
    structure = "(program (return (mul $index (param.get p0))))"
    terms = [(i, 2*i if i != 3 else 10000) for i in range(1, 15)]
    root = catalog({"A000001": terms})
    with Run(root, tmp_path / "run", "cpu", seed=4) as run:
        monkeypatch.setattr(run.writer, "sample", lambda *args: [structure])
        monkeypatch.setattr(_native, "draws", lambda *args: [structure])
        for _ in range(12):
            run.batch()
            run.drain(learn=False)
            p = run.parents.get("A000001")
            if p and p.winner["score"]["exact"] == 6:
                assert p.winner["score"]["match_mask"] == [True, True, False, True, True, True, True]
                break
        else:
            raise AssertionError("no all-position near miss from ordinary proposals")
        assert not run.archive.examples


def test_solver_pressure_leaves_fast_work_and_preserves_cursors(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    identity = "(program (return $index))"
    slow = "(program (return (mul (param.get p0) (param.get p0))))"
    with Run(root, state, "cpu", seed=3) as run:
        prompt = run.page()[0]
        for cursor in range(1, 98):
            run.workers.submit("solver", dict(cursor=cursor, structure=slow, subset=[0], prompt=prompt))
        run.ordinal = 97
        import os
        import signal

        solvers = [i for i, slot in enumerate(run.workers.slots) if slot.lane == "solver"]
        assert len(solvers) == 2
        for index in solvers:
            os.kill(run.workers.slots[index].process.pid, signal.SIGSTOP)
        monkeypatch.setattr(run.writer, "sample", lambda *args: [slow])
        affine = "(program (return (add $index (param.get p0))))"
        fast_sources = iter([identity, affine, identity])
        monkeypatch.setattr(_native, "draws", lambda *args: [next(fast_sources)])
        for _ in range(3):
            run.batch()
            while run.workers.depth("fast", "visible", "admit"):
                run.accept_results(run.workers.poll(0.1))
        assert run.ordinal >= 100 and run.archive.entry_ids == ["A000001"]
        assert set(run.archive.examples["A000001"]) == {identity}
        assert affine in {p["structure"] for p in run.parents["A000001"].choices()}
        assert run.solver_capacity_skips >= 3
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
                run.drain()
                assert run.worker_failures == 0 and run.archive.entry_ids == ["A000001"]


def test_fast_backlog_uses_spare_solver_capacity_and_resumes_once(catalog, tmp_path):
    import os
    import signal

    from oeis_learn.attribution import origin
    from oeis_learn.state import replay, saved_status
    from oeis_learn.workers import native_stage

    root = catalog({"A000001": [(i, -1) for i in range(4)], "A000002": [(i, 81) for i in range(100)]})
    state = tmp_path / "run"
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    identity = "(program (return $index))"
    with Run(root, state, "cpu", solver_workers=2) as run:
        background, target = run.page()
        workers = run.workers

        def finish_fast(count):
            jobs = [workers.queues["fast"].popleft() for _ in range(count)]
            fits = native_stage(run.reader, "fast", jobs)
            run.accept_results([("fast", job, fit, None) for job, fit in zip(jobs, fits, strict=True)])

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
        recovered, skipped = run.ordinal - 1, run.ordinal
        run.submit(background, square, subset=[0])  # Already reserved.
        reserved = run.ordinal
        for _ in range(2):
            run.propose(background, identity)
        run.propose(background, square, subset=[0])
        reopened = run.ordinal
        finish_fast(95)
        for _ in range(92):
            run.propose(background, identity)

        # When these three replies arrive, 95 fast jobs and one assigned solver
        # job remain. Only one unreserved fit can fill the second solver slot.
        finish_fast(3)
        assert [j["cursor"] for j in workers.queues["solver"]] == [recovered, reserved]
        assert workers.depth("solver") == 3
        assert run.transfer_metrics["solver_capacity_skips"] == run.solver_capacity_skips == 1
        assert run.progress()["solver_capacity_recoveries"] == 1
        # The next batch brings the combined depth down to 95. Its unreserved
        # solver fit qualifies under the ordinary rule even with both slots full.
        finish_fast(3)
        assert workers.queues["solver"][-1]["cursor"] == reopened
        assert run.solver_capacity_recoveries == 1

    assert saved_status(state)["solver_capacity_recoveries"] == 1
    with Run(root, state, "cpu", solver_workers=1) as run:
        pending = [j["cursor"] for s, j in run.workers.pending() if s == "solver"]
        assert pending == [1, recovered, reserved, reopened] and skipped not in pending
        run.drain(learn=False)
        assert run.transfer_metrics["solver_fits"] == 1 and run.archive.full == 1
        assert run.solver_capacity_recoveries == run.solver_capacity_skips == 1
    assert replay(root, state, target["entry"])[0]["outcome"] == "pass"


def test_mixed_fast_batch_and_compact_visible_results(catalog, tmp_path):
    identity = "(program (return $index))"
    zero = "(program (return (int 0)))"
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    with Run(root, tmp_path / "run", "cpu") as run:
        prompt = run.page()[0]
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
        run.drain(learn=False)
        assert run.execution_failures == {"invalid_source": 1}
        assert pid == next(s.process.pid for s in run.workers.slots if s.lane == "fast")
        assert run.archive.entry_ids == ["A000001"]
        from oeis_learn.workers import native_stage
        rows = native_stage(None, "visible", [dict(prompt=prompt, fit={"ground": s}) for s in [identity, zero]])
        assert rows[0][0]["wasm"] and rows[1][0] is None and rows[1][1]["exact"] == 1


def test_reserved_failure_is_counted_without_entering_search(catalog, tmp_path):
    root = catalog({"A000001": [(0, 1), (1, 0), (2, 0), (3, 0)]})
    with Run(root, tmp_path / "run", "cpu") as run:
        prompt = run.page()[0]
        source = "(program (return (to_bigint (to_control (sub (int 1) $index)))))"
        run.submit(prompt, source)
        run.drain(learn=False)
        assert run.progress()["execution_failures"] == {"invalid_operation": 1}
        parent = run.parents["A000001"].winner
        assert parent["score"]["exact"] == 2 and "failures" not in parent["score"]
        assert not run.archive.examples



def test_blocked_transport_preserves_owner_and_pending_cursor(catalog, tmp_path):
    import os
    import signal
    import socket
    import threading

    wide = "9" * 32768
    root = catalog({"A000001": [(0, wide), (1, wide)], "A000002": [(i, i) for i in range(24)]})
    dest = tmp_path / "large"
    identity = "(program (return $index))"
    with Run(root, dest, "cpu", seed=5) as run:
        slow, healthy = run.page()
        slot = next(s for s in run.workers.slots if s.lane == "solver")
        with socket.fromfd(slot.pipe.fileno(), socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        pid = slot.process.pid
        os.kill(pid, signal.SIGSTOP)
        os.waitpid(pid, os.WUNTRACED)
        run.ordinal = 1
        run.workers.submit("solver", dict(prompt=slow, cursor=1, subset=[0],
                                          structure="(program (return (param.get p0)))"))
        run.submit(healthy, identity)
        released = threading.Event()
        def rescue():
            released.set()
            os.kill(pid, signal.SIGCONT)
        watchdog = threading.Timer(10, rescue)
        watchdog.start()
        try:
            while not run.archive.entry_ids and not released.is_set():
                run.accept_results(run.workers.poll(0.1))
            assert not released.is_set() and run.archive.entry_ids == ["A000002"]
            assert dict(pid=pid, stage="solver", cursor=1) in run.workers.activity()
            run.save()
            assert run.archive.generation == 1
        finally:
            watchdog.cancel()
            watchdog.join()
    with Run(root, dest, "cpu") as run:
        assert [(s, j["cursor"]) for s, j in run.workers.pending()] == [("solver", 1)]
        slot = next(s for s in run.workers.slots if s.lane == "solver")
        os.kill(slot.process.pid, signal.SIGSTOP)
        os.waitpid(slot.process.pid, os.WUNTRACED)
        run.workers.dispatch()
        assert not run.workers.cancel(run.workers.slots.index(slot))
        assert [(s, j["cursor"]) for s, j in run.workers.pending()] == [("solver", 1)]


def test_one_batched_edit_keeps_deep_failures_local(catalog, tmp_path, monkeypatch):
    from unittest.mock import patch

    deep = "(program (return " + "(add (int 0) " * 253 + "(int 0)" + ")" * 253 + "))"
    identity = "(program (return $index))"
    slot = "(program (return (param.get p0)))"
    root = catalog({f"A{i:06}": [(n, n) for n in range(2*(i + 9))] for i in range(1, 9)})
    dest = tmp_path / "mixed"
    with Run(root, dest, "cpu", seed=2) as run:
        prompts = run.page()
        parents = [deep, identity, slot, identity, slot, identity, slot, identity]
        for prompt, parent in zip(prompts, parents):
            assignment = ["2"] if parent == slot else []
            ground = _native.validate_assignment(parent, assignment)
            score = json.loads(_native.visible_batch([(ground, prompt["terms"])]))[0][1]
            pool = Parents()
            pool.add(dict(structure=parent, assignment=assignment, score=score))
            run.parents[prompt["entry"]] = pool
        random_bits = run.rng.getrandbits
        def ordinary_edit_seed(bits):
            if bits == 64:
                return 99
            if bits == 3:
                return 1  # Exercise the ordinary edit lane for this deep-tree fixture.
            return random_bits(bits)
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
        run.drain(learn=False)
        assert run.execution_failures["invalid_edit"] == 1 and len(run.archive.examples) == 8
        sources = run.progress()["proposal_sources"]
        assert [sources[key]["submitted"] for key in ("model", "independent", "edit")] == [8, 8, 7]
        assert all(row["first_full_solves"] == 0 for row in sources.values())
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
            run.drain(learn=False)
            if run.parents:
                break
        parent = run.parents["A000001"].winner
        assert parent["assignment"] == ["2"]
        assert parent["score"]["match_mask"] == [False, True, True, True]
        assert parent["score"]["errors"] == [1.0, 0.0, 0.0, 0.0]
        assert run.execution_failures["invalid_operation"] >= 2 and not run.archive.examples


def test_index_work_limit_retries_one_subset_and_keeps_partial_parent(catalog, tmp_path, monkeypatch):
    source = "(program (local $c control) (local $x bigint) (loop $c (to_control $index) (set $x (add (get $x) (param.get p0)))) (return (get $x)))"
    indices = [0, 1, 2, 1_000_001, 1_000_002, 1_000_003, 1_000_004, 1_000_005]
    root = catalog({"A000001": [(i, 2*i) for i in indices]})
    with Run(root, tmp_path / "run", "cpu") as run:
        monkeypatch.setattr(run.rng, "randrange", lambda low, high: high - 1)
        monkeypatch.setattr(run.rng, "sample", lambda population, count: population[:count])
        run.propose(run.page()[0], source, source="model")
        run.drain()
        parent = run.parents["A000001"].winner
        assert parent["assignment"] == ["2"]
        assert parent["score"]["match_mask"] == [True, True, True, False]
        assert run.execution_failures["resource_exhausted"] == run.execution_failures["fuel_exhausted"] == 1
        assert not run.archive.examples and run.writer.version == 0
        assert run.progress()["proposal_sources"]["model"] == {"submitted": 1, "first_full_solves": 0}


def test_worker_loss_replaces_only_the_interrupted_fast_cursor(catalog, tmp_path):
    import os
    import signal
    from worker_interrupt import exercise

    exercise(catalog({"A000001": [(i, i) for i in range(4)]}), tmp_path / "run",
             lambda pid: os.kill(pid, signal.SIGKILL))


def test_optimizer_refills_only_fast_workers_before_training(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    with Run(root, tmp_path / "state", "cpu", fast_workers=2, solver_workers=1, check_workers=1) as run:
        prompt = run.page()[0]
        for _ in range(4):
            run.submit(prompt, "(program (return $index))")
        run.workers.submit("solver", dict(run.workers.queues["fast"][0], cursor=5))

        def update(*_args):
            assert [len(s.active) for s in run.workers.slots if s.lane == "fast"] == [2, 2]
            assert len(run.workers.queues["solver"]) == 1
            return 0
        monkeypatch.setattr(run.learner, "update", update)
        run.update_learner(1)
        run.drain(learn=False)


def test_coordinator_times_nested_work_and_the_next_input(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import timing

    clock = [100, 10]
    monkeypatch.setattr(timing, "time", SimpleNamespace(
        monotonic_ns=lambda: clock[0], thread_time_ns=lambda: clock[1]))
    times = timing.CoordinatorTiming(True)
    markers = []
    times.mark = markers.append
    with times.span("optimizer"):
        clock[:] = [110, 13]
        times.optimizer_returned()
    with times.span("worker_poll"):
        clock[:] = [113, 15]
        with times.span("worker_select"):
            clock[:] = [123, 16]
            interim = times.snapshot()
            assert interim["input_gaps"] == 0
            clock[:] = [128, 17]
    with times.span("upload_input"):
        clock[:] = [131, 19]
        times.first_input()
        times.first_input()  # Only the first transfer closes the gap.
        clock[:] = [134, 20]
    result = times.snapshot()
    assert result["phase_ns"]["worker_poll"] == [3, 2]
    assert result["phase_ns"]["worker_select"] == [15, 2]
    gap = result["longest_input_gap"]
    assert (gap["start_ns"], gap["end_ns"], gap["wall_ns"], gap["cpu_ns"]) == (110, 131, 21, 6)
    assert sum(v[0] for v in gap["phases"].values()) == 21
    assert gap["phases"] == result["input_gap_phase_ns"]
    assert markers == [b"oeis.optimizer_return", b"oeis.first_input"]
    assert times.snapshot()["longest_input_gap"] is None
    with times.span("catalog_read"):
        clock[:] = [1_000_000_136, 40]
    assert times.snapshot()["slow"][-1] == dict(phase="catalog_read", start_ns=134, end_ns=clock[0], cpu_ns=20)


def test_live_timing_covers_update_to_next_batch_without_persisting(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    with Run(root, tmp_path / "timed", "cpu", seed=7) as run:
        prompt = run.page()[0]
        run.submit(prompt, "(program (return $index))")
        run.drain()
        run.update_learner(1)
        run.decode_pages()
        run.save()
        run.report()
        progress = json.loads(capsys.readouterr().out.splitlines()[-1])
        times = progress["coordinator_timing"]
        assert times["counters"]["measured_sample_batches"] >= 1
        assert times["counters"]["decode_finished_rows"] > 0
        assert times["sampled_shapes"]["inference_memory"]["version"] == run.writer.version
        assert times["counters"]["bundle_written_bytes"] > 0
        assert times["input_gaps"] > 0
        assert times["input_gap_phase_ns"]["catalog_read"][0] > 0
        assert times["phase_ns"]["prepare_input"][0] > 0
        for phase in ("encode", "sample", "bundle_write", "bundle_hash", "compact_weights", "commit_generation"):
            assert times["phase_ns"][phase][0] > 0
        assert times["longest_input_gap"]["end_ns"] <= times["monotonic_ns"]
    assert "coordinator_timing" not in saved_status(tmp_path / "timed")


def test_coordinator_watchdog_and_slow_gc_are_scoped(monkeypatch):
    from threading import Thread
    from types import SimpleNamespace
    from oeis_learn import timing

    now = [10, 1]
    calls = []
    callbacks = []
    monkeypatch.setattr(timing, "gc", SimpleNamespace(callbacks=callbacks))
    monkeypatch.setattr(timing, "time", SimpleNamespace(
        monotonic_ns=lambda: now[0], thread_time_ns=lambda: now[1]))
    monkeypatch.setattr(timing.faulthandler, "dump_traceback_later", lambda timeout: calls.append(timeout))
    monkeypatch.setattr(timing.faulthandler, "cancel_dump_traceback_later", lambda: calls.append("cancel"))
    times = timing.CoordinatorTiming(True)

    def collect():
        observe = callbacks[-1]
        observe("start", {"generation": 2})
        now[:] = [1_000_000_011, 8]
        observe("stop", {"generation": 2, "collected": 3, "uncollectable": 0})

    with pytest.raises(RuntimeError), times.watch_stalls(), times.span("catalog_read"):
        helper = Thread(target=collect)
        helper.start()
        helper.join()
        short_start, _ = now
        callbacks[-1]("start", {"generation": 2})
        now[:] = [short_start + 10, 16]
        callbacks[-1]("stop", {"generation": 2, "collected": 1, "uncollectable": 0})
        times.heartbeat()
        raise RuntimeError("stop capture")
    assert callbacks == [] and calls == [10, 10, "cancel"]
    slow = [span for span in times.slow if span["phase"] == "gc"]
    assert slow == [dict(phase="gc", during="catalog_read", generation=2,
                         start_ns=10, end_ns=short_start, cpu_ns=7, native_tid=helper.native_id,
                         collected=3, uncollectable=0)]
    assert times.snapshot()["full_gc"] == dict(collections=2, wall_ns=now[0] - 10, cpu_ns=15,
                                              collected=4, uncollectable=0)


def test_hidden_suffix_does_not_change_visible_search(catalog, tmp_path, monkeypatch):
    def choices(suffix):
        pairs = [(i, i if i < 20 else suffix) for i in range(30)]
        root = catalog({"A000001": pairs}, name=f"catalog{suffix}")
        with Run(root, tmp_path / str(suffix), "cpu", seed=17, proposal_batch_size=1) as run:
            prompt, = run.page()
            run.submit(prompt, "(program (return (int 0)))", source="model")
            run.drain(learn=False)
            proposals = []
            monkeypatch.setattr(run, "propose", lambda *a, **kw: proposals.append((a, kw)))
            run.batch()
            assert [kw["source"] for _, kw in proposals].count("independent") == 1
            return prompt["terms"], run.parents["A000001"].winner, proposals

    assert choices(0) == choices(123)


def test_profile_fixed_continuation(stopped_profile, tmp_path, monkeypatch):
    import random
    import shutil
    from contextlib import closing
    from unittest.mock import patch
    from assessment.replay_sampler import run_state, evidence_seals

    state, root = stopped_profile
    receipts = []
    original = random.getstate()
    for mode in ("0", "summary", "1"):
        monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", str(int(mode == "1")))
        dest = shutil.copytree(state, tmp_path / mode)
        def open_run():
            return Run(root, dest, "cpu", fast_workers=1, solver_workers=1, check_workers=1,
                       archive_transfer=True, cross_target_matching=True)
        random.setstate(original)
        rows = []
        def record(prompt, structure, *args, source, **kw):
            rows.append((source, prompt["entry"], structure, args, run.proposal_version))
        with closing(open_run()) as run:
            assert run.timing.enabled == (mode != "0")
            with patch.object(run, "propose", record):
                run.release_page()
                run.drain()
            for component in ("draws", "edits", "novelty", "submit"):
                assert (run.timing.counters["proposal." + component + ".wall_ns"] > 0) == (mode == "1")
            run.update_learner(1)
            receipt = [run_state(run), list(run.decoded_pages), run.workers.pending(), run.events.summary()]
            assert "coordinator_timing" not in run.progress()
            run.save()
        with closing(open_run()) as run:
            assert run_state(run) == receipt[0]
            with patch.object(run, "propose", record):
                while run.decoded_pages:
                    run.release_page()
                run.decode_pages()
                run.release_page()
            receipts.append((receipt, rows, run_state(run), evidence_seals(run), run.events.summary()))
    assert receipts[0] == receipts[1] == receipts[2]


def test_profile_summary_gc_and_intervals():
    import gc
    from oeis_learn.timing import CoordinatorTiming
    timer = CoordinatorTiming("summary")
    with timer.watch_stalls():
        assert not timer.watchdog
        with timer.span("parent"):
            with timer.span("child"):
                gc.collect()
        timer.optimizer_returned()
        row = timer.snapshot()
    assert sum(row["calls"]["parent"]["bins"]) == 1
    assert row["gc_main_ns"]["child"][0] > 0
    full = next(g for g in row["recent_gc"] if g["generation"] == 2)
    assert full["owner"] and full["collected"] >= 0 and full["phase"] == "child"
    assert row["gap_open"]
    assert sum(n[0] for n in row["phase_ns"].values()) == row["monotonic_ns"]-row["session_start_ns"]


def test_profile_snapshot_during_first_collection_in_phase():
    import gc
    from oeis_learn.timing import CoordinatorTiming

    class CollectOnCopy(list):
        def copy(self):
            gc.collect(0)
            return super().copy()

    timer = CoordinatorTiming("summary")
    timer.gc_main["decode"] = CollectOnCopy([3, 2])
    # Force the first collection in "other" to happen inside the snapshot.
    enabled = gc.isenabled()
    gc.disable()
    try:
        with timer.watch_stalls():
            first = timer.snapshot()
            second = timer.snapshot()
    finally:
        if enabled:
            gc.enable()
    assert first["gc_main_ns"] == {"decode": [3, 2]}
    assert "other" in second["gc_main_ns"]
    timer.gc_main["decode"][0] += 1
    assert second["gc_main_ns"]["decode"] == [3, 2]
