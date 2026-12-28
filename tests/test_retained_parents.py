"""The compact parent graph must leave decisions and checkpoints unchanged."""

import json
import random
from contextlib import closing

import pytest
from fixtures.learner import admit_identity

from fixtures.parents import parent_choices, position_parents
from oeis_learn import _native, retained
from oeis_learn.learning import compact_weights_digest
from oeis_learn.retained import Parents
from oeis_learn.run import Run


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


def test_exact_ranking_aliases_and_tied_rotation():
    pool = Parents()
    # The errors round to the same float. A worse overall candidate still
    # supplies an otherwise absent position.
    den = 1 << 220
    first, second = [candidate(i, [2, 5], ratio=[format(den - i, "x"), format(den, "x")])
                     for i in (1, 2)]
    assert pool.add(first) == "best_exact"
    assert pool.add(second) is None
    rare = candidate(3, [0])
    assert pool.add(rare) == "new_position"
    assert parent_choices(pool) == [second, rare]
    perfect = [candidate(i, range(20)) for i in range(4, 19)]
    for p in perfect:
        pool.add(p)
        pool.add(p)
    assert pool.perfect
    expected = [perfect[0], *perfect[-8:]]
    assert parent_choices(pool) == expected
    control, draws = random.Random(758), random.Random(758)
    assert [pool.choose(draws) for _ in range(40)] == [control.choice(expected) for _ in range(40)]
    assert draws.getstate() == control.getstate()


def test_parent_without_preconditions_reopens_only_the_recorded_original():
    from oeis_learn import attribution

    selected = dict(structure="(program (return (param.get p0)))", assignment=["2"])
    original = dict(structure="(program (return (add (int 0) (param.get p0))))", assignment=["2"])
    proposal = dict(id="earlier", rewrite=dict(original=original))
    parent = retained.with_lineage(selected, proposal)
    assert parent["refit"] == dict(proposal="earlier", structure=original["structure"],
                                  selected=selected, preconditions=dict(assignment=["2"]),
                                  slot_map=None, trace=[], version=None)
    assert proposal["rewrite"] == dict(original=original)
    tags = attribution.origin("constant_refit")
    tags["parent"] = attribution.reference("A000001", selected["structure"], selected["assignment"])
    requested = retained.refit_request(parent, selected["structure"], tags)
    retained.validate_refit(tags, requested)
    with pytest.raises(ValueError, match="refit"):
        retained.validate_refit(tags, selected["structure"])


def test_restore_keeps_weak_witness_and_aliases():
    winner, weak = candidate(1, range(20)), candidate(2, [0])
    p = Parents.from_checkpoint(20, [winner, weak], [(0, 1), *[(i, 0) for i in range(1, 20)]], [0])
    assert not p.perfect
    p.add(candidate(3, range(20)))
    assert p.perfect and position_parents(p)[0]["assignment"] == ["3"]
    _, values, positions, ties = json.loads(p.row("A000001"))
    assert len(values) == 2 and positions[1] == [1, 0] and ties == [0]


@pytest.mark.parametrize("damage", ["rank", "ratio", "missing", "wrong", "duplicate", "bool", "tie", "limit", "alias"])
def test_invalid_checkpoint_parent_is_rejected(damage):
    winner = candidate(1, [0, 2])
    weak = candidate(2, [0])
    positions, ties = [(0, 1), (2, 0)], []
    if damage == "rank":
        weak = candidate(2, [0, 1, 2])
    elif damage == "ratio":
        weak["score"]["error_ratio"] = ["21", "20"]
    elif damage == "missing":
        positions.pop()
    elif damage == "wrong":
        positions[1] = (2, 1)
    elif damage == "duplicate":
        positions.append(positions[0])
    elif damage == "bool":
        positions[0] = (False, 1)
    elif damage == "tie":
        ties = [1]
    elif damage == "limit":
        winner = candidate(1, range(20))
        positions = [(i, 0) for i in range(20)]
        ties = [0] * 9
    else:
        positions[0] = (0, 3)
    with pytest.raises(ValueError, match="parent"):
        Parents.from_checkpoint(20, [winner, weak], positions, ties)


@pytest.mark.parametrize("size", [1, 513])
def test_checkpoint_preserves_visible_state_and_next_draws(catalog, tmp_path, size, monkeypatch):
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
        receipt, = owner.timing.snapshot()["publications"]
        assert receipt["parent_entries"] == size
        points = owner.archive.points
        assert receipt["bundle_bytes"] == (points.root / points.head["learner"]).stat().st_size
        assert receipt["parent_block_bytes"] == sum(map(len, owner.capture()["pending_search"]["parent_blocks"])) > 0
        expected = owner.edit_proposals([prompt], [0])
        owner.update_learner(1)
        weights = compact_weights_digest(owner.learner.capture())
    if size > 512:
        original = retained.batches

        def interrupt(*args):
            yield next(original(*args))
            raise InterruptedError("recovery between parent blocks")

        with monkeypatch.context() as patch:
            patch.setattr(retained, "batches", interrupt)
            with pytest.raises(InterruptedError, match="between parent blocks"):
                Run(root, state, "cpu")
    with closing(Run(root, state, "cpu")) as owner:
        recovery = owner.timing.snapshot()["counters"]
        for field in ("parent_entries", "parent_block_bytes", "bundle_bytes"):
            assert recovery["recovery_" + field] == receipt[field]
        assert list(owner.parents) == ids
        pool = owner.parents[ids[0]]
        assert isinstance(pool, _native.ParentPool)
        _, values, positions, ties = json.loads(pool.row(ids[0]))
        assert len(values) == 2 and positions[:2] == [[3, 0], [4, 0]] and ties == [1]
        assert [q["assignment"] for q in parent_choices(pool)] == [["2"], ["3"]]
        if size > 1:
            tail = owner.parents[ids[-1]]
            assert tail.add(candidate(4, [8])) == "new_position"
            assert list(position_parents(tail)) == [3, 4, 0, 8]
        owner.save()
        assert owner.timing.counters["parent_block_bytes"] > 0
        assert owner.edit_proposals([prompt], [0]) == expected
        owner.update_learner(1)
        assert compact_weights_digest(owner.learner.capture()) == weights


def test_rollback_after_duplicate_spanning_blocks(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(100)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as owner:
        owner.save()
        owner.parents["A000001"] = Parents()
        owner.parents["A000001"].add(candidate(1, [1]))
        capture = retained.capture

        def broken(*args):
            result = capture(*args)
            result["parent_blocks"] *= 2
            return result

        with monkeypatch.context() as patch:
            patch.setattr(retained, "capture", broken)
            with pytest.raises(ValueError, match="incompatible visible parent references"):
                owner.save()
            assert owner.archive.generation == 1
    with closing(Run(root, state, "cpu")) as owner:
        assert owner.archive.generation == 1 and not owner.parents


def test_one_perfect_encoding_per_fit_and_visible_length(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn.attribution import origin
    from oeis_learn.matching import visible_parents

    index = SimpleNamespace(prompt=lambda e: range(20 if e in "abc" else 7))
    pools = {}
    calls = []
    encode = retained._encode

    def trace(obj):
        calls.append((obj["assignment"][0], obj["score"]["exact"]))
        return encode(obj)

    monkeypatch.setattr(retained, "_encode", trace)
    for binding in ("1", "2", "2"):
        selected = dict(structure="(program (return (param.get p0)))", assignment=[binding])
        proposal = dict(prompt=dict(entry="origin"), origin=origin("independent"), rewrite=dict(selected=selected))
        delta = dict(origins={}, survivors=list("abcde"))
        for entry, fit, score, tags, _, encoder in visible_parents(index, [proposal], delta):
            retained.remember(pools, entry, fit, score, tags, encoder=encoder)
    assert calls == [("1", 20), ("1", 7), ("2", 20), ("2", 7)]
    assert set(pools) == set("abcde")
    for entry, p in pools.items():
        assert p.visible == (20 if entry in "abc" else 7)
        assert [c["assignment"] for c in parent_choices(p)] == [["1"], ["2"]]
