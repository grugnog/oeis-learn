import pickle

from fixtures.drivers import next_page
from oeis_learn import _native
from oeis_learn.novelty import Novelty


def test_novelty_reopens_exact_pre_fit_keys(monkeypatch):
    from types import SimpleNamespace

    prompt = {"entry": "A000001", "terms": [["-1", "-1"]]}
    history = Novelty()
    monkeypatch.setattr(history, "record_template", lambda digest: None)
    history.record(prompt, 32, "(program (return (add $index (int 0))))",
                   (5.0, 1000, False), allocation=SimpleNamespace(identity="fixed"))
    saved = history.snapshot()
    assert saved["history"] == [
        b'[["random-novelty/v3","observe",{"entry":"A000001","terms":[["-1","-1"]]},'
        b'[0],32,["trial",5.0,1000,false],"fixed"],"(program (return $index))",true]'
    ]
    restored = Novelty(saved)
    monkeypatch.setattr(restored, "record_template", lambda digest: None)
    restored.record(prompt, 32, "(program (return $index))",
                    (5.0, 1000, False), allocation=SimpleNamespace(identity="fixed"))
    assert restored.counts["exact_repeats"] == 1
    loop = "(program (local $c0 control) (loop $c0 (control 0) ) (return (add $index (int 0))))"
    assert restored.observe([], loop) == (False, loop)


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
            run.novelty.record(prompt, 128, f"(program (return (int {i})))", (5., 1000, False), allocation=run.allocation)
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
        prompt, = next_page(run)
        draw(run, prompt)
    with Run(root, state, "cpu") as run:
        draw(run, prompt)
        assert run.archive.db.execute("SELECT count(*) FROM proposal_templates").fetchone() == (512,)


def test_same_count_substitution_blocks_restart(catalog, tmp_path):
    import pytest
    from oeis_learn.run import Run
    root = catalog({"A000001": [(n,n) for n in range(24)]})
    source = tmp_path/"source"
    with Run(root, source, "cpu") as run:
        prompt, = next_page(run)
        run.novelty.record(prompt, 128, "(program (return $index))", (5., 1000, False), allocation=run.allocation)
        original = run.novelty.snapshot()
    # Verification now happens before publishing even the second marker.
    with pytest.raises(ValueError, match="checkpoint template membership differs"):
        with Run(root, source, "cpu") as run:
            run.archive.db.execute("UPDATE proposal_templates SET digest=?", ("7"*64,))
    with Run(root, source, "cpu") as resumed:
        assert resumed.archive.generation == 1
        assert resumed.novelty.snapshot() == original


def test_template_promotion_requires_writer_transaction_and_rolls_back():
    from contextlib import closing
    from types import SimpleNamespace

    import pytest
    from oeis_learn.compact import publication_transaction

    with closing(_native.Store(":memory:")) as db:
        db.executescript("""
            CREATE TABLE templates(period, digest, PRIMARY KEY(period, digest));
            CREATE TABLE proposal_templates(period, digest, generation, PRIMARY KEY(period, digest));
        """)
        history = Novelty()
        archive = SimpleNamespace(db=db, generation=0)
        history.attach(archive)
        key = "a" * 64
        history.record_template(key)
        history.record_template(key)
        assert history.template_count == 1
        assert not db.in_transaction
        with pytest.raises(ValueError, match="writer transaction"):
            _native.promote_templates(db, 1)
        with pytest.raises(RuntimeError, match="interrupt"):
            with publication_transaction(db):
                _native.promote_templates(db, 1)
                raise RuntimeError("interrupt")
        assert db.execute("SELECT digest FROM templates").fetchall() == [(key,)]
        assert not db.execute("SELECT * FROM proposal_templates").fetchall()
        with publication_transaction(db):
            _native.promote_templates(db, 1)
        archive.generation = 1
        restored = Novelty(history.snapshot())
        restored.attach(archive)
        restored.record_template(key)
        assert restored.snapshot() == history.snapshot()
        assert not db.execute("SELECT * FROM templates").fetchall()


def test_template_commitment_is_required_and_excludes_future_rows():
    from contextlib import closing
    from types import SimpleNamespace

    import pytest
    from oeis_learn.novelty import commitment, template_term

    saved = Novelty().snapshot()
    period = saved["template_period"]
    saved["template_count"] = 1
    del saved["template_digest"]
    with closing(_native.Store(":memory:")) as db:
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


def test_template_verification_preserves_historical_encoding():
    import hashlib
    from contextlib import closing

    from oeis_learn import novelty

    keys = ["a" * 64, "7" * 64, "A" * 64, "Ω", '"', "\n", "\\" * 64]
    with closing(_native.Store(":memory:")) as db:
        db.execute("CREATE TABLE proposal_templates(period, digest, generation)")
        for period in ('per"iod', 'π\n'):
            db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)", [(period, key) for key in keys])
            total = sum(int.from_bytes(hashlib.sha256(novelty.encode([period, k])).digest(), "big") for k in keys)
            saved = dict(template_period=period, template_count=len(keys),
                         template_digest=novelty.commitment(period, len(keys), total))
            assert novelty.verify_templates(saved, db, 1) == (len(keys), total)


def test_observer_never_replaces_independent_fit_inputs(catalog, tmp_path, monkeypatch):
    """Compare every dispatched independent tree and seed with observation disabled."""
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    original = "(program (return (add $index (int 0))))"
    normalized = "(program (return $index))"
    draws = (original, normalized, "unparseable", original)

    def replay(enabled):
        run = Run(root, tmp_path / str(enabled), "cpu", seed=1701, fast_workers=1,
                  solver_workers=1, check_workers=1)
        try:
            submitted = []
            prompt, = next_page(run)
            if not enabled:
                monkeypatch.setattr(run.novelty, "record", lambda *a, **kw: None)
            monkeypatch.setattr(run, "budget", lambda: 32)
            monkeypatch.setattr(run, "propose", lambda p, raw, **kw: submitted.append((p, raw, kw)))
            for draw in draws:
                monkeypatch.setattr(_native, "draws", lambda inputs: [draw])
                run.decoded_pages.append([(prompt, normalized)])
                run.release_page()
            return submitted, run.rng.getstate(), run.novelty.snapshot()
        finally:
            run.close()

    plain, rng, _ = replay(False)
    observed, after, snapshot = replay(True)
    assert plain == observed and rng == after
    assert tuple(tree for _, tree, kw in observed if kw["source"] == "independent") == draws
    assert snapshot["counts"] == {"raw_draws": 4, "exact_repeats": 2}
    # The invalid draw still contributes its raw template, never an exact context hit.
    assert len(snapshot["history"]) == 1 and snapshot["template_count"] == 2


def test_empty_tiny_and_duplicate_periods_keep_their_own_committed_identity():
    from contextlib import closing
    from types import SimpleNamespace
    import pytest
    from oeis_learn.compact import publication_transaction

    with closing(_native.Store(":memory:")) as db:
        db.executescript("""
            CREATE TABLE templates(period, digest, PRIMARY KEY(period, digest));
            CREATE TABLE proposal_templates(period, digest, generation, PRIMARY KEY(period, digest));
        """)
        archive = SimpleNamespace(db=db, generation=0)
        first = Novelty()
        empty = first.snapshot()
        first = Novelty(empty)
        archive.generation = 1
        first.attach(archive)
        assert first.report()["distinct_canonical_submissions"] == 0
        key = "a"*64
        first.record_template(key)
        with publication_transaction(db):
            _native.promote_templates(db, 2)
        # A correct future key is still invisible at generation one.
        Novelty(empty).attach(archive)
        archive.generation = 2
        saved = first.snapshot()
        resumed = Novelty(saved)
        resumed.attach(archive)
        resumed.record_template(key)
        assert resumed.snapshot() == saved
        other = Novelty().snapshot()
        Novelty(other).attach(archive)
        for change in (dict(template_period=other["template_period"]), dict(template_count=0),
                       dict(template_digest="0"*64)):
            with pytest.raises(ValueError):
                Novelty(dict(saved, **change)).attach(archive)
        db.execute("UPDATE proposal_templates SET digest=?", ("b"*64,))
        with pytest.raises(ValueError, match="membership"):
            Novelty(saved).attach(archive)


def test_allocation_retains_incumbent_streams_through_maturity_and_restore():
    from oeis_learn.allocation import Allocation

    allocation = Allocation(468)
    assert allocation.identity == (
        "visible-allocation/v1/8c83469e57b0257bd6d06481777db4b901d8418bb05e7abcddd563acb958e9c9")
    assert not allocation.transfer(enabled=False, available=True)
    assert not allocation.transfer(enabled=True, available=False)
    for i in range(1024):
        allocation.model(i % 2 == 1)
    assert allocation.counts["model_opportunities"] == allocation.counts["independent"] == 1024
    assert allocation.counts["visible_parents"] == 512
    assert allocation.counts["donor_unavailable"] == allocation.counts["transfer_disabled"] == 1
    assert allocation.report()["rate"] == 1.0
    # Pinned incumbent choices. The two streams must remain independent.
    assert [i for i in range(20) if allocation.stateful()] == [2, 3, 10, 18]
    assert [i for i in range(20) if allocation.transfer(enabled=True, available=True)] == [0, 8, 15, 17, 18]
    saved = allocation.snapshot()
    # Older v1 saves included four streams whose decisions never changed this policy.
    from random import Random
    unused = {k: Random(k).getstate() for k in ("independent", "chain", "seeds", "release")}
    previous = dict(saved, rng={**saved["rng"], **unused})
    assert Allocation.restore(previous).snapshot() == saved
    resumed = Allocation.restore(saved)
    for _ in range(128):
        assert allocation.stateful() == resumed.stateful()
        assert allocation.transfer(enabled=True, available=True) == resumed.transfer(enabled=True, available=True)
    assert resumed.snapshot() == allocation.snapshot()


def test_allocation_rejects_corrupt_or_experimental_saves():
    import hashlib
    import pytest
    from oeis_learn.allocation import Allocation, PolicyChange
    from oeis_learn.tested import encode

    saved = Allocation(123).snapshot()
    with pytest.raises(ValueError, match="checkpoint"):
        Allocation.restore(dict(saved, counts={"model_opportunities": 2, "independent": 1}))
    for partial in (dict(transfer=saved["rng"]["transfer"]),
                    dict(saved["rng"], seeds=None), dict(saved["rng"], unknown=None)):
        with pytest.raises(ValueError, match="checkpoint"):
            Allocation.restore(dict(saved, rng=partial))
    saved["policy"]["independent_floor"] = 0.25
    with pytest.raises(ValueError, match="identity"):
        Allocation.restore(saved)
    saved["identity"] = "visible-allocation/v1/" + hashlib.sha256(encode(saved["policy"])).hexdigest()
    with pytest.raises(PolicyChange, match="migrat"):
        Allocation.restore(saved)


def test_study_supply_bootstrap_floor_recovery_and_stream_isolation():
    import pytest
    from oeis_learn.allocation import Allocation, PolicyChange

    control = Allocation(511)
    adaptive = Allocation(511, study="maturity")
    stateful = Allocation(511, study="stateful")
    double = Allocation(511, study="double")
    arms = (control, adaptive, stateful, double)
    assert len({a.identity for a in arms}) == 4
    for _ in range(512):
        assert all(a.model(True) for a in arms)
    assert adaptive.report()["rate"] == 0.25
    assert all(a.report()["rate"] == 1 for a in (control, stateful, double))
    assert 210 < sum(adaptive.model(True) for _ in range(1024)) < 300
    before = adaptive.snapshot()
    restored = Allocation.restore(before)
    assert [adaptive.model(False) for _ in range(4096)] == [restored.model(False) for _ in range(4096)]
    assert adaptive.report()["rate"] > 0.999 and adaptive.snapshot() == restored.snapshot()
    assert all(not a.transfer(enabled=True, available=False) for a in arms)
    for _ in range(512):
        assert len({a.transfer(enabled=True, available=True) for a in arms}) == 1
        ordinary = control.stateful()
        assert ordinary == adaptive.stateful() == double.stateful()
        assert stateful.stateful() or not ordinary
    assert stateful.counts["stateful_selected"] > control.counts["stateful_selected"] > 0
    with pytest.raises(PolicyChange):
        Allocation.restore(before, study="stateful")
    with pytest.raises(ValueError, match="checkpoint"):
        Allocation.restore(dict(before, rate=1.0))
    with pytest.raises(ValueError, match="checkpoint"):
        Allocation.restore(dict(before, counts=dict(before["counts"], released=0)))
    with pytest.raises(ValueError, match="checkpoint"):
        Allocation.restore(dict(before, rng=control.snapshot()["rng"]))


def test_second_edit_is_legal_and_invalid_or_repeated_children_fall_back(monkeypatch):
    from oeis_learn import attribution
    from oeis_learn.allocation import Allocation
    from oeis_learn.search_checkpoint import program
    import pytest

    initial = "(program (return $index))"
    first = "(program (return (param.get p0)))"
    second = "(program (return (add (param.get p0) $index)))"
    allocation = Allocation(511, study="double")
    monkeypatch.setattr(allocation.streams["chain"], "random", lambda: 0)
    for value in (None, "invalid", initial, first, second):
        tags = attribution.origin("expression_mutation", parent={
            "reference": attribution.reference("A000001", initial, [])})
        tags["operator"] = dict(kind="expression", structure=initial, seed=5)
        monkeypatch.setattr(_native, "edits", lambda jobs: [(value, [0, 1])] if value else [None])
        result = allocation.second_edit((first, [0, 1]), tags, 2)
        assert result == (second if value == second else first, [0, 1])
        attribution.validate(tags)
        assert bool(tags.get("edits")) == (value == second)
        if value == second:
            assert [item["structure"] for item in tags["edits"]] == [first, second]
            program(dict(origin=tags, structure=second))
            with pytest.raises(ValueError, match="child"):
                program(dict(origin=tags, structure=initial))
            with pytest.raises(ValueError, match="ancestry"):
                attribution.validate(dict(tags, edits=[{}, tags["edits"][1]]))
            with pytest.raises(ValueError, match="receipt"):
                attribution.validate(dict(tags, second_attempt=None))
        else:
            assert tags["second_attempt"]["fallback"]
    assert allocation.counts["coordinated"] == 5
    assert allocation.counts["chain_valid"] == 1
    assert allocation.counts["chain_fallback"] == 4
