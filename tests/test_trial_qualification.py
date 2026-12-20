import pytest

from assessment.trial_metrics import qualify


def arm():
    def row(sec, pos):
        return dict(
            active=sec,
            submitted=sec,
            updates=sec // 10,
            tokens=sec * 5,
            release=sec // 4,
            usable=pos,
            epoch=610,
            settings=1,
            split=[2, 12, 12],
            pending=0,
            generation=1 + int(sec >= 3600),
        )

    return dict(
        rows=[row(0, 0), row(300, 4000), row(2000, 155000), row(3600, 220000), row(4200, 280000)],
        exit=0,
        latest=4,
        terminal=4,
        shadow=4,
        hash_ok=True,
        new_submissions=8,
        new_completions=1,
        restart_s=20,
        save_stalls=[90],
        replay=True,
    )


def test_qualification_must_continue_after_latest_exit():
    assert qualify(arm(), 610, 4000)["active"] == 3900
    for change in (
        dict(terminal=3),
        dict(shadow=3),
        dict(exit=1),
        dict(restart_s=9999),
        dict(new_completions=0),
        dict(hash_ok=False),
        dict(save_stalls=[]),
    ):
        with pytest.raises(ValueError):
            qualify(dict(arm(), **change), 610, 4000)


@pytest.mark.parametrize(
    "i,change",
    [
        (1, {"active": 299}),
        (4, {"active": 4199}),
        (3, {"settings": 2}),
        (3, {"updates": -1}),
        (2, {"usable": 140000}),
        (4, {"pending": 500}),
        (3, {"generation": 1}),
        (2, {"split": [2, 12, 14]}),
        (1, {"tokens": 0}),
    ],
)
def test_bad_window(i, change):
    case = arm()
    case["rows"][i].update(change)
    with pytest.raises(ValueError):
        qualify(case, 610, 4000)


def test_exit_shadow_reopens_and_begins_new_work(trial_source, tmp_path):
    from assessment.sampler_files import checkpoint
    from assessment.trial_replay import shadow

    source = trial_source
    terminal = checkpoint(source.state)
    result = shadow(source.state, source.catalog, tmp_path / "reopen", terminal, "cpu")
    assert result["new_completions"] > 0 and result["new_submissions"] > 0
    assert terminal == checkpoint(source.state)
    with pytest.raises(ValueError):
        shadow(source.state, source.catalog, tmp_path / "wrong", dict(terminal, generation=1), "cpu")
