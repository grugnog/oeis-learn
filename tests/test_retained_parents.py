"""The compact parent graph must leave decisions and checkpoints unchanged."""

import json
import random
from contextlib import closing

import pytest
from conftest import admit_identity

from oeis_learn import _native, training_snapshot
from oeis_learn.learning import compact_weights_digest
from oeis_learn.run import Parents, Run

pytestmark = pytest.mark.skipif(not hasattr(_native, "configure_indexed"), reason="trial wheel")


def candidate(n, positions, *, ratio=None):
    mask = [i in positions for i in range(20)]
    errors = [0. if yes else 1. for yes in mask]
    return {
        "structure": "(program (return (param.get p0)))",
        "assignment": [str(n)],
        "score": {
            "exact": sum(mask),
            "match_mask": mask,
            "errors": errors,
            "mean_error": sum(errors) / 20,
            "error_ratio": ratio or [format(20 - sum(mask), "x"), "14"],
        },
        "origin": {"operation": "model", "route": "original", "parents": []},
    }


def test_native_ranking_aliases_and_tied_rotation():
    from oeis_learn.retained import NativeParents

    control, pool = Parents(), NativeParents()
    rng = random.Random(784)
    # The first two ratios round to the same float. A new position can
    # arrive with a worse overall rank and must still survive.
    den = 1 << 220
    cases = [candidate(i, [2, 5], ratio=[format(den - i, "x"), format(den, "x")])
             for i in (1, 2)]
    cases += [candidate(i, rng.sample(range(20), rng.randrange(20))) for i in range(3, 90)]
    cases += [candidate(i, range(20)) for i in range(90, 105) for _ in range(2)]
    left, right = random.Random(758), random.Random(758)
    for i, p in enumerate(cases):
        assert control.add(p, i % 20) == pool.add(p, i % 20)
        assert pool.perfect == control.perfect
        assert pool.choices() == control.choices()
        assert pool.choose(right) == left.choice(control.choices())
        assert right.getstate() == left.getstate()
        assert pool.winner == control.winner
        assert list(pool.by_position.items()) == list(control.by_position.items())
        assert list(pool.tied) == list(control.tied)
        for pos in control.by_position:
            assert ((pool.winner is pool.by_position[pos])
                    == (control.winner is control.by_position[pos]))
    assert [p["assignment"] for p in pool.tied] == [[str(i)] for i in range(97, 105)]


def test_native_restore_keeps_weak_witness_and_aliases():
    from oeis_learn.retained import NativeParents

    old = Parents()
    old.winner = candidate(1, range(20))
    old.by_position = {0: candidate(2, [0]), **dict.fromkeys(range(1, 20), old.winner)}
    old.tied.append(old.winner)
    old.validate({"terms": list(range(20))})
    p = NativeParents.from_pool(old)
    assert not p.perfect and p.winner is p.by_position[1] is p.tied[0]
    p.add(candidate(3, range(20)))
    assert p.perfect and p.by_position[0]["assignment"] == ["3"]
    assert p.by_position[1] is p.winner is p.tied[0]


@pytest.mark.parametrize("size", [1, 513])
def test_native_checkpoint_both_directions(catalog, tmp_path, size, monkeypatch):
    from oeis_learn.retained import NativeParents

    ids = [f"A{i:06}" for i in range(1, size + 1)]
    terms = tuple((i, i) for i in range(100))
    root = catalog(dict.fromkeys(ids, terms))
    state = tmp_path / "state"
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    with closing(Run(root, state, "cpu", seed=42)) as owner:
        for aid in ids:
            p = Parents()
            p.add(candidate(0, [3, 4]))
            p.add(candidate(1, [0]))
            owner.parents[aid] = p
        owner.parents[ids[0]].add(candidate(2, range(20)))
        owner.parents[ids[0]].add(candidate(3, range(20)))
        prompt = json.loads(owner.reader.prompt(ids[0]))
        admit_identity(owner, ids[0])
        owner.update_learner(1)
        owner.save()
        expected = owner.edit_proposals([prompt], [0])
        owner.update_learner(1)
        weights = compact_weights_digest(owner.learner.capture())
    if size > 512:
        from oeis_learn import retained
        original = retained.batches

        def interrupt(*args):
            yield next(original(*args))
            raise InterruptedError("recovery between parent blocks")

        with monkeypatch.context() as patch:
            patch.setattr(retained, "batches", interrupt)
            with pytest.raises(InterruptedError, match="between parent blocks"):
                Run(root, state, "cpu", native_parents=True)
    for native in (True, False):
        with closing(Run(root, state, "cpu", native_parents=native)) as owner:
            assert list(owner.parents) == ids
            p = owner.parents[ids[0]]
            assert isinstance(p, NativeParents if native else Parents)
            assert p.winner is p.by_position[3] is p.by_position[4]
            assert [q["assignment"] for q in p.choices()] == [["2"], ["3"]]
            if size > 1:
                tail = owner.parents[ids[-1]]
                if native:
                    assert tail.add(candidate(4, [8])) == "new_position"
                assert list(tail.by_position) == [3, 4, 0, 8]
            owner.save()
            if size >= 512:
                assert owner.timing.counters["parent_block_bytes"] > 0
            assert owner.edit_proposals([prompt], [0]) == expected
            owner.update_learner(1)
            assert compact_weights_digest(owner.learner.capture()) == weights


def test_native_rollback_after_duplicate_spanning_blocks(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as owner:
        owner.save()
        owner.parents["A000001"] = Parents()
        owner.parents["A000001"].add(candidate(1, [1]))
        with monkeypatch.context() as patch:
            def broken(bundle):
                search = dict(bundle["pending_search"])
                blocks = list(training_snapshot.pack(training_snapshot.parent_rows(search)))
                del search["parents"], search["tied_parents"]
                search.update(parent_format=training_snapshot.PARENT_FORMAT, parent_blocks=blocks * 2)
                return dict(bundle, pending_search=search)
            patch.setattr(training_snapshot, "pack_search", broken)
            owner.save()
    with closing(Run(root, state, "cpu", native_parents=True)) as owner:
        assert owner.archive.generation == 1 and not owner.parents


def test_one_perfect_encoding_per_fit_and_visible_length(monkeypatch):
    from collections import Counter
    from types import SimpleNamespace

    from oeis_learn import retained
    from oeis_learn.attribution import Attribution
    from oeis_learn.timing import CoordinatorTiming

    run = Run.__new__(Run)
    run.retained, run.parent_type = retained, retained.NativeParents
    run.parents, run.probed_layouts, run.match_metrics = {}, {}, Counter()
    run.cross_target_mode = "visible-only"
    run.counts, run.tags = _native.BestCounts(), Attribution({}, 0)
    run.workers = SimpleNamespace(reserved_recipients=set(), depth=lambda _: 0,
                                  pending_audits=set(), audit_key=lambda e, fit: e)
    run.archive = SimpleNamespace(examples={})
    run.timing = CoordinatorTiming()
    calls = []
    encode = retained._encode

    def trace(obj):
        calls.append((obj["assignment"][0], obj["score"]["exact"]))
        return encode(obj)

    monkeypatch.setattr(retained, "_encode", trace)
    for binding in ("1", "2", "2"):
        job = {"cursor": 1, "fit": {"structure": "(program (return (param.get p0)))",
                                    "assignment": [binding]}}
        probe = {"layouts": [], "hits": [([0] * 20, ["a", "b", "c"]), ([0] * 7, ["d", "e"])]}
        run.accept_hits(job, None, probe, [])
    assert calls == [("1", 20), ("1", 7), ("2", 20), ("2", 7)]
    assert run.match_metrics["exact_hits"] == 15
    for entry, p in run.parents.items():
        assert p.visible == (20 if entry in "abc" else 7)
        assert [c["assignment"] for c in p.choices()] == [["1"], ["2"]]
