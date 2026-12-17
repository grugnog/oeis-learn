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


def test_same_count_substitution_blocks_restart_and_transfer(catalog, tmp_path):
    import sqlite3
    import pytest
    from oeis_learn.run import Run
    from oeis_learn.rebuild import rebuild
    root = catalog({"A000001": [(n,n) for n in range(24)]})
    source = tmp_path/"source"
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        run.novelty.record(prompt, 128, "(program (return $index))", None)
    with sqlite3.connect(source/"archive.sqlite") as db:
        db.execute("UPDATE proposal_templates SET digest=?", ("7"*64,))
    with pytest.raises(ValueError, match="template"):
        with Run(root, source, "cpu", inspect_only=True):
            pytest.fail("accepted changed proposal identity")
    with pytest.raises(ValueError, match="template"):
        rebuild(root, source, destination=tmp_path/"clean", clean=True, history=tmp_path/"history")
    assert not (tmp_path/"clean"/"archive.sqlite").exists()

def test_count_only_compatibility_and_future_generation(tmp_path):
    import sqlite3
    from types import SimpleNamespace

    old = Novelty()
    saved = dict(old.snapshot(), template_count=1)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE proposal_templates(period, digest, generation)")
    db.executemany("INSERT INTO proposal_templates VALUES(?,?,?)",
                   [(old.period, "a"*64, 1), (old.period, "b"*64, 2)])
    archive = SimpleNamespace(db=db, generation=1)
    upgraded = Novelty(saved)
    upgraded.attach(archive)
    assert "template_digest" in upgraded.snapshot()
    db.execute("UPDATE proposal_templates SET digest='later' WHERE generation=2")
    reopened = Novelty(upgraded.snapshot())
    reopened.attach(archive)
    assert reopened.snapshot() == upgraded.snapshot()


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
