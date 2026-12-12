import pickle
import random

import pytest

from oeis_learn import _native
from oeis_learn.novelty import Novelty

IDENTITY = "(program (return $index))"
ALIAS = "(program (return (add $index (int 0))))"
DIFFERENT = "(program (return (add $index (param.get p0))))"


def test_long_alias_does_not_displace_a_fast_fit(monkeypatch):
    import json

    history = Novelty("redraw")
    prompt = dict(entry="A000001", revision="fixture", terms=[["0", "7"], ["1", "7"]])
    bare = "(param.get p0)"
    long = bare
    for _ in range(12):
        long = f"(add {long} (int 0))"
    source, cheap = [f"(program (return {expr}))" for expr in (long, bare)]
    monkeypatch.setattr(_native, "draws", lambda batch: [IDENTITY] * len(batch))
    def choose(draw):
        return history.choose(prompt, [0, 1], 128, 7, draw, ("baseline", 300, 1, True))
    assert choose(source) == source and choose(cheap) == cheap
    fits = json.loads(_native.fit_batch([(s, prompt["terms"]) for s in (source, cheap)], False))
    assert [f["outcome"] for f in fits] == ["needs_solver", "fitted"]
    assert choose(cheap) == IDENTITY


def test_observe_preserves_seeded_draws_and_raw_parent():
    rng = random.Random(82)
    draws = [(64, rng.getrandbits(64)) for _ in range(16)]
    baseline = _native.draws(draws)
    history = Novelty("observe")
    prompt = dict(entry="A000001", revision="fixture", terms=[["0", "0"]])
    assert [
        history.choose(prompt, [0], budget, seed, raw) for (budget, seed), raw in zip(draws, baseline)
    ] == baseline
    assert history.counts["redraws"] == 0
    assert history.choose(prompt, [0], 64, 1, IDENTITY) == IDENTITY
    assert history.choose(prompt, [0], 64, 1, ALIAS) == ALIAS


def test_collision_context_and_redraw_exhaustion(monkeypatch):
    h = Novelty("redraw", fingerprint=lambda _: b"collision")
    prompt = dict(entry="A000001", revision="fixture", terms=[["0", "0"], ["1", "1"]])
    seen = []

    def draws(inputs):
        seen.extend(inputs)
        return [IDENTITY]

    monkeypatch.setattr(_native, "draws", draws)
    assert h.choose(prompt, [0], 44, 9, IDENTITY) == IDENTITY
    assert h.choose(prompt, [0], 44, 9, DIFFERENT) == DIFFERENT
    assert h.choose(dict(prompt, entry="A000002"), [0], 44, 9, ALIAS) == ALIAS
    assert h.choose(prompt, [1], 44, 9, ALIAS) == ALIAS
    assert h.choose(prompt, [0], 44, 9, ALIAS) == ALIAS
    assert [budget for budget, _ in seen] == [44, 44, 44]
    assert h.counts["exact_repeats"] == 4 and h.counts["cap_fallbacks"] == 1
    recovered = Novelty("redraw", h.snapshot(), fingerprint=lambda _: b"collision")
    assert recovered.choose(prompt, [0], 44, 9, ALIAS) == ALIAS
    assert seen[:3] == seen[3:]


def test_checkpoint_repeats_next_raw_submission(catalog, tmp_path, monkeypatch):
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"

    def capture(run, prompt):
        jobs = []
        monkeypatch.setattr(run.workers, "dispatch", lambda **kw: None)
        monkeypatch.setattr(run, "propose", lambda *args, **kw: jobs.append((args[1], kw["source"])))
        run.decoded_pages.append([(prompt, IDENTITY)])
        run.release_page()
        return jobs

    with Run(root, state, "cpu", seed=44, random_proposal_policy="redraw") as run:
        (prompt,) = run.page()
        capture(run, prompt)
        run.save()
        expected = capture(run, prompt)
        # The live branch continues in memory, while the second branch reopens the save.
        from shutil import copytree

        copytree(state, tmp_path / "branch", ignore=lambda *_: {"writer.lock"})
    with Run(root, tmp_path / "branch", "cpu") as restored:
        assert restored.random_proposal_policy == "redraw"
        assert capture(restored, prompt) == expected


def test_only_independent_slot_changes_and_edit_keeps_the_raw_lineage(catalog, tmp_path, monkeypatch):
    import json
    from contextlib import closing

    from oeis_learn.attribution import origin, reference
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    model = "(program (return (int 1)))"
    edit = "(program (return (sub $index (int 0))))"
    selected = "(program (return (add (param.get p0) $index)))"
    rng_states = []
    for policy in ("observe", "redraw"):
        with closing(Run(root, tmp_path / policy, "cpu", seed=3, random_proposal_policy=policy)) as run:
            (prompt,) = run.page()
            stream = iter([ALIAS, ALIAS, selected])
            monkeypatch.setattr(_native, "draws", lambda batch: [next(stream) for _ in batch])
            monkeypatch.setattr(run, "budget", lambda: 64)
            monkeypatch.setattr(run.workers, "dispatch", lambda **kw: None)
            monkeypatch.setattr(
                run, "edit_proposals", lambda *_: {0: (prompt, (edit, [0]), origin("expression_mutation"))}
            )
            for _ in range(2):
                run.decoded_pages.append([(prompt, model)])
                run.release_page()
            jobs = list(run.workers.queues["fast"])
            assert [(j["structure"], j["proposal_source"]) for j in jobs] == [
                (model, "model"),
                (ALIAS, "independent"),
                (edit, "edit"),
                (model, "model"),
                (selected if policy == "redraw" else ALIAS, "independent"),
                (edit, "edit"),
            ]
            raw = jobs[4]["structure"]
            binding = ["0"] if policy == "redraw" else []
            ground = _native.validate_assignment(raw, binding)
            ((_, score),) = json.loads(_native.visible_batch([(ground, prompt["terms"])]))
            run.record_visible(
                prompt["entry"],
                dict(structure=raw, assignment=binding),
                score,
                jobs[4]["origin"],
                jobs[4]["cursor"],
            )
            parent = run.parents[prompt["entry"]].winner
            tags = run.child_origin("expression_mutation", prompt["entry"], parent)
            assert tags["parent"] == reference(prompt["entry"], raw, binding)
            rng_states.append(run.rng.getstate())
    assert rng_states[0] == rng_states[1]


@pytest.mark.parametrize("mode", ["observe", "redraw"])
def test_sample_survives_full_catalog_pass(monkeypatch, mode):
    from oeis_learn import novelty
    monkeypatch.setattr(novelty, "MAX_ENTRIES", 16)
    policy = Novelty(mode)
    monkeypatch.setattr(_native, "draws", lambda _: [IDENTITY])

    def visit():
        for i in range(17):
            prompt = {"entry": f"A{i:06d}", "terms": [["0", "0"]]}
            assert policy.choose(prompt, [0], 64, 1, IDENTITY) == IDENTITY
    visit()
    visit()
    expected_redraws = 16 * 3 if mode == "redraw" else 0
    assert policy.report()["redraws"] == expected_redraws
    assert policy.report()["exact_repeats"] == 16 + expected_redraws
    assert policy.report()["retained_contexts"] == 16
    assert policy.report()["draws_outside_sample"] > 0


def test_resource_changing_loop_is_distinct_before_fitting():
    h = Novelty("observe")
    base = "(program (local $c0 control) (local $c1 control) (set $c0 (to_control $index)) "
    expensive = base + "(loop $c1 (get $c0) ) (return (int 0)))"
    cheap = base + "(return (int 0)))"
    import json
    first, second = [_native.frozen_package(program, []) for program in (expensive, cheap)]
    difference = json.loads(_native.compare_frozen(first, second, _native.guest_bytes(), ["2", "2147483647"]))
    assert (difference["numeric"], difference["improvements"]) == (1, 1)
    assert not h.observe(["same"], expensive)[0]
    assert not h.observe(["same"], cheap)[0]


def test_exact_distinct_count_survives_eviction_and_reopen(catalog, tmp_path, monkeypatch):
    from oeis_learn import novelty
    from oeis_learn.run import Run
    monkeypatch.setattr(novelty, "MAX_ENTRIES", 2)
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    def draw(run, prompt):
        for i in range(512):
            run.novelty.choose(prompt, [0], 128, 1, f"(program (return (int {i})))")
            if i == 31:
                early_checkpoint = len(pickle.dumps(run.novelty.snapshot()))
                early_keys = run.novelty.bytes
        # A 16-fold longer measurement retains two keys and a small counter delta.
        assert run.novelty.bytes <= early_keys + 128
        assert len(pickle.dumps(run.novelty.snapshot())) <= early_checkpoint + 256
        assert run.novelty.report()["distinct_canonical_submissions"] == 512
        assert run.novelty.snapshot()["templates"] == []
        assert len(run.novelty.snapshot()["history"]) <= 2
    with Run(root, state, "cpu") as run:
        prompt, = run.page()
        draw(run, prompt)
    with Run(root, state, "cpu") as run:
        draw(run, prompt)
        assert run.archive.db.execute("SELECT count(*) FROM proposal_templates").fetchone() == (512,)


def test_measurement_boundary_on_previously_timed_checkpoint(catalog, tmp_path):
    import shutil
    from oeis_learn.run import Run
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "source"
    with Run(root, state, "cpu", requested_seconds=30) as run:
        prompt, = run.page()
        run.novelty.choose(prompt, [0], 64, 1, IDENTITY)
    for policy in ["observe", "redraw"]:
        target = tmp_path / policy
        shutil.copytree(state, target)
        options = dict(random_proposal_policy=policy, requested_seconds=30, trial_generation=1)
        with Run(root, target, "cpu", **options) as run:
            assert run.trial_start["generation"] == 1 and not run.novelty.counts
            run.novelty.choose(prompt, [0], 64, 1, IDENTITY)
        with Run(root, target, "cpu", **options) as run:
            assert run.trial_start["generation"] == 1 and run.novelty.counts["raw_draws"] == 1


def test_solver_opportunity_changes_repeat_key_at_submission(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    from oeis_learn.run import FIT_BACKLOG_LIMIT, Run
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    with closing(Run(root, tmp_path / "run", "cpu", random_proposal_policy="redraw")) as run:
        prompt, = run.page()
        monkeypatch.setattr(_native, "draws", lambda batch: [DIFFERENT] * len(batch))
        monkeypatch.setattr(run, "budget", lambda: 64)
        monkeypatch.setattr(run.workers, "dispatch", lambda: None)
        for backlog in (FIT_BACKLOG_LIMIT, 0, 0):
            monkeypatch.setattr(run.workers, "depth", lambda *stages: backlog)
            run.decoded_pages.append([(prompt, IDENTITY)])
            run.release_page()
        jobs = [j for j in run.workers.queues["fast"] if j["proposal_source"] == "independent"]
        assert [j.get("fast_only", False) for j in jobs] == [True, False, False]
        assert run.novelty.counts["redraws"] == 3


@pytest.mark.parametrize("lane", ["fast", "solver"])
def test_cutoff_keeps_started_work_and_partial_batch_metrics(catalog, tmp_path, monkeypatch, lane):
    import time
    from contextlib import closing
    from oeis_learn import workers
    from oeis_learn.proposal_report import compare
    from oeis_learn.run import Run
    from worker_fixture import pause_second_fit

    root = catalog({"A000001": [(i, 9) for i in range(24)]})
    state, ready = tmp_path / "state", tmp_path / "paused"
    with Run(root, state, "cpu") as initial:
        prompt, = initial.page()
    options = dict(random_proposal_policy="observe", trial_generation=1, solver_workers=1,
                   fast_workers=1, check_workers=1)
    with monkeypatch.context() as patch:
        patch.setattr(workers, "worker", pause_second_fit)
        patch.setenv("OEIS_TEST_READY", str(ready))
        patch.setenv("OEIS_TEST_LANE", lane)
        with closing(Run(root, state, "cpu", **options)) as run:
            structure = IDENTITY if lane == "fast" else "(program (return (mul (param.get p0) (param.get p0))))"
            for _ in range(3):
                run.submit(prompt, structure)
            deadline = time.monotonic() + 30
            while not ready.exists() and time.monotonic() < deadline:
                run.poll_results(.04)
            assert ready.exists()
            run.trial_clock_end = run.clock()
            run.finish()
            stats = run.progress()["random_proposals"]
            assert stats["started_fits"][lane] == 2 and stats["completed_fits"][lane] == 1
            assert stats["cutoff_fits"] and stats["native_fit_calls"] > 0
    with closing(Run(root, state, "cpu", **options)) as resumed:
        assert any(stage == lane for stage, _ in resumed.workers.pending())
        resumed.drain(learn=False)
        arm = resumed.progress()["random_proposals"]
        assert arm["completed_fits"][lane] == 3 and arm["cutoff_fits"] == stats["cutoff_fits"]
        assert not compare(arm, dict(arm, policy="redraw"))["comparable"]
