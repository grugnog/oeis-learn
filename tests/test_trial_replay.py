from contextlib import closing
from copy import deepcopy

from assessment.trial_replay import compare, fixed_replay, workload


def test_replay_detects_first_divergence_and_keeps_private_inputs(tmp_path):
    expected = fixed_replay()
    assert compare(expected, fixed_replay()) is None
    for name in ("draw", "result", "pending", "rng"):
        changed = deepcopy(expected)
        del changed[0][name]
        changed[-1]["draw"] += 1
        d = compare(expected, changed, tmp_path)
        assert d["field"] == f"[0].{name}" and (tmp_path / d["case"]).is_file()
    assert compare({"zero": 0}, {}) and compare(0, False)
    assert workload(expected) != workload(list(reversed(expected)))


def test_restore_twice(trial_source):
    import random

    from assessment.replay_sampler import run_state
    from oeis_learn.run import Run

    def replay(name):
        with closing(Run(trial_source.catalog, trial_source.clone(name), "cpu")) as run:
            random.seed(731)
            assert run.workers.pending() and run.decoded_pages
            return run_state(run), run.workers.pending(), run.decoded_pages

    assert compare(replay("first"), replay("second")) is None
    assert max(trial_source.clone("wrong", corrupt=True).glob("generation-*.pt")).stat().st_size == 4
