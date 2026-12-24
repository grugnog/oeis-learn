"""Check admission-neutral batching against the public single-row interface."""
import json

from oeis_learn import _native


def test_normal_batch_preserves_raw_slot_mapping():
    programs = _native.draws([(min(128, n + 4), n*3) for n in range(200)])
    programs.extend([programs[0], "(program (return (add (param.get p0) (param.get p1))))", "not a program"])
    result = _native.normalize_draws(programs)
    assert len(result) == len(programs)
    for raw, new in zip(programs, result, strict=True):
        rules = ["compact", "commute"] + ([] if "(loop " in raw else ["add-zero"])
        try:
            old = json.loads(_native.normalize(raw, rules))
        except ValueError:
            assert new is None
        else:
            assert new == (old["structure"], old["raw_fast_path"])
            assert _native.tokens(old["structure"]) == _native.tokens(new[0])


def test_proposal_storage_rehydrates_every_origin(tmp_path):
    import store_controls as controls
    from types import SimpleNamespace

    unit = SimpleNamespace(name="lineage", seed=8)
    answers = []
    for arm in ("json", "packed", "intern"):
        sub = tmp_path / arm
        sub.mkdir()
        row = controls.lineage(sub, unit, arm, total=48)
        assert row.outcomes == row.expected
        answers.append(row.outcomes)
    assert all(result == answers[0] for result in answers)
