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


def test_native_novelty_batch_matches_order_and_invalid_fallback():
    rows = ["(program (return $index))", "(program (return (add $index (int 0))))",
            "invalid", "(program (return (param.get p0)))"] * 2
    left,right = [Novelty(fingerprint=lambda _:b"same") for _ in range(2)]
    for i,(raw,prepared) in enumerate(zip(rows,_native.novelty_batch(rows),strict=True)):
        context = [i%3==0]
        assert left.observe(context,raw)==right.observe(context,raw,prepared)
        assert left.order == right.order and left.counts==right.counts
