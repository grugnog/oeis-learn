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
        assert "templates" not in run.novelty.snapshot()
        assert len(run.novelty.snapshot()["history"]) <= 2
    with Run(root, state, "cpu") as run:
        prompt, = run.page()
        draw(run, prompt)
    with Run(root, state, "cpu") as run:
        draw(run, prompt)
        assert run.archive.db.execute("SELECT count(*) FROM proposal_templates").fetchone() == (512,)


def test_same_count_substitution_blocks_restart(catalog, tmp_path):
    import sqlite3
    import pytest
    from oeis_learn.run import Run
    root = catalog({"A000001": [(n,n) for n in range(24)]})
    source = tmp_path/"source"
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        run.novelty.record(prompt, 128, "(program (return $index))", None)
    with sqlite3.connect(source/"archive.sqlite") as db:
        db.execute("UPDATE proposal_templates SET digest=?", ("7"*64,))
    with pytest.raises(ValueError, match="template"):
        with Run(root, source, "cpu"):
            pytest.fail("accepted changed proposal identity")


def test_template_commitment_is_required_and_excludes_future_rows():
    import sqlite3
    from types import SimpleNamespace

    import pytest
    from oeis_learn.novelty import commitment, template_term

    saved = Novelty().snapshot()
    period = saved["template_period"]
    saved["template_count"] = 1
    del saved["template_digest"]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE proposal_templates(period, digest, generation)")
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,?)",
                       [(period, "a"*64, 1), (period, "b"*64, 2)])
        archive = SimpleNamespace(db=db, generation=1)
        with pytest.raises(ValueError, match="commitment"):
            Novelty(saved).attach(archive)
        saved["template_digest"] = commitment(period, 1, template_term(period, "a"*64))
        reopened = Novelty(saved)
        reopened.attach(archive)
        assert reopened.snapshot() == saved


def test_template_verification_reuses_prefix_and_preserves_encoding():
    import hashlib
    import sqlite3
    from unittest.mock import patch

    from oeis_learn import novelty

    keys = ["a" * 64, "7" * 64, "A" * 64, "Ω", '"', "\n", "\\" * 64]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE proposal_templates(period, digest, generation)")
        for period in ('per"iod', 'π\n'):
            db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)", [(period, key) for key in keys])
            total = sum(int.from_bytes(hashlib.sha256(novelty.encode([period, k])).digest(), "big") for k in keys)
            saved = dict(template_period=period, template_count=len(keys),
                         template_digest=novelty.commitment(period, len(keys), total))
            with patch.object(novelty, "encode", wraps=novelty.encode) as encode:
                assert novelty.verify_templates(saved, db, 1) == (len(keys), total)
                assert [period, keys[0]] not in [c.args[0] for c in encode.call_args_list]


def test_allocation_cold_mature_and_adaptive_replay():
    import pytest
    from oeis_learn.allocation import Allocation, Policy

    with pytest.raises(ValueError):
        Policy(independent_floor=0)
    for adaptive in (False, True):
        policy = Policy(independent_floor=0.25, bootstrap=32, adaptive=adaptive, smoothing=0.125)
        control = Allocation(47)
        trial = Allocation(47, policy)
        assert {trial.model(True) for _ in range(32)} == {"independent"}
        assert {control.model(True) for _ in range(1024)} == {"independent"}
        assert trial.rate == 0.25
        # No hidden measurements enter the policy. A replay sees just the
        # opportunities and boolean visible-parent availability in order.
        saved = trial.snapshot()
        resumed = Allocation.restore(saved)
        visible = [False] * 128 + [True] * 512
        assert [trial.model(p) for p in visible] == [resumed.model(p) for p in visible]
        assert trial.snapshot() == resumed.snapshot()
        assert trial.counts["model_opportunities"] == 672
        assert trial.counts["independent"] + trial.counts["released"] == 672
        assert trial.counts["unused"] == trial.counts["released"] > 0
        assert resumed.counts["visible_parents"] == 544
        with pytest.raises(ValueError, match="migration"):
            Allocation.restore(saved, Policy())
        for _ in range(128):
            resumed.model(False)
        assert resumed.rate > 0.99 if adaptive else resumed.rate == 0.25


def test_allocation_denominators_and_ordered_chain_replay():
    from oeis_learn.allocation import Allocation, Policy

    policy = Policy(independent_floor=0.05, bootstrap=0, stateful_share=0.5,
                    transfer_share=1, coordinated_share=1, depth=3, release_to="stateful")
    trial = Allocation(123, policy)
    assert not trial.transfer(enabled=False, available=True)
    assert not trial.transfer(enabled=True, available=False)
    assert trial.transfer(enabled=True, available=True)
    assert trial.counts["transfer_opportunities"] == 1
    assert trial.counts["donor_unavailable"] == trial.counts["transfer_disabled"] == 1
    for _ in range(64):
        trial.model(False)
    assert trial.counts["unused"] > 0
    for _ in range(64):
        trial.model(True)
        trial.stateful()
    assert trial.counts["released_stateful"] > 0
    assert trial.counts["edit_opportunities"] == 64
    assert trial.counts["coordinated_opportunities"] == 0
    restored = Allocation.restore(trial.snapshot())
    steps = trial.chain("refine")
    assert restored.chain("refine") == steps
    assert len(steps) == 3 and steps[0][0] == "refine"
    assert trial.counts["coordinated_opportunities"] == 1
    assert trial.counts["coordinated"] == 1
