import random

from oeis_learn import _native
from oeis_learn.novelty import Novelty

IDENTITY = "(program (return $index))"
ALIAS = "(program (return (add $index (int 0))))"
DIFFERENT = "(program (return (add $index (param.get p0))))"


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
