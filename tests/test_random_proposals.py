import pickle

from oeis_learn import _native
from oeis_learn.novelty import Novelty


def test_resource_changing_loop_is_distinct_before_fitting():
    h = Novelty()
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
            run.novelty.record(prompt, 128, f"(program (return (int {i})))", None)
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
