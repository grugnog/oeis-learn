import pytest

GATE = dict(
    settings=1,
    split=[2, 12, 12],
    release=77,
    submitted=310,
    release_tolerance=2,
    submitted_tolerance=8,
    tolerance=2048,
    capacity=96,
    backlog_slack=8,
    regions=[(155000, 162000), (162000, 300000)],
)


def qualify(arm, epoch, boundary):
    from assessment.trial_metrics import qualify

    return qualify(arm, epoch, boundary, gate=GATE)


def report(sec, gen):
    from assessment.trial_workstation import ROUTES

    return dict(
        run_id="a",
        elapsed_seconds=sec,
        fast_workers=2,
        solver_workers=12,
        check_workers=12,
        proposal_sources={"writer": {"submitted": sec}},
        worker_failures=0,
        decoded_tokens=sec * 5,
        proposal_deferral_seconds=sec * 0.1,
        save_generation=gen,
        pending_by_stage=dict.fromkeys(ROUTES, 0),
        profile_flow={"fast." + key: sec for key in ("entered", "exited", "completed", "attempts")},
        discovery_events=dict(first_ids=0, first_by_band={}, first_by_source={}, first_by_route={}),
        discovery_clock=dict(
            active_seconds=sec, save_stalls=90 * (gen - 1), scope="active", from_generation=1
        ),
        training_metrics=dict(optimizer_steps=sec // 10, released_pages=sec // 4),
        coordinator_timing={"full_gc": {"collections": int(sec >= 2000)}},
    )


def arm():
    def row(sec, pos):
        return dict(
            active=sec,
            phase="live",
            timing="summary",
            settled=True,
            trigger="periodic" if sec == 3600 else None,
            stall=90 if sec == 3600 else 0,
            report=report(sec, 1 + int(sec >= 3600)),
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
        rows=[
            row(0, 0),
            row(10, 10),
            row(310, 4000),
            row(2010, 155000),
            row(3600, 220000),
            row(4210, 280000),
        ],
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
    assert qualify(dict(arm(), restart_s=9999), 610, 4000)["restart_s"] == 9999
    for change in (
        dict(terminal=3),
        dict(shadow=3),
        dict(exit=1),
        dict(restart_s=0),
        dict(restart_s=float("inf")),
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
    case["rows"][i + 1].update(change)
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


def test_frozen_alignment_settlement_and_interval_balance():
    from copy import deepcopy

    case = arm()
    for change in (dict(split=[2, 12, 11]), dict(settings=9)):
        altered = deepcopy(case)
        for row in altered["rows"]:
            row.update(change)
        with pytest.raises(ValueError):
            qualify(altered, 610, 4000)
    for n, change in [
        (2, dict(epoch=611)),
        (2, dict(pending=-1)),
        (4, dict(pending=80)),
        (1, dict(release=2)),
        (3, dict(trigger="exit")),
        (0, dict(settled=False)),
    ]:
        altered = deepcopy(case)
        altered["rows"][n + 1].update(change)
        with pytest.raises(ValueError):
            qualify(altered, 610, 4000)
    for change in (
        dict(profile_flow={}),
        dict(pending_by_stage={}),
        dict(profile_flow={"fast.entered": 99}),
    ):
        altered = deepcopy(case)
        altered["rows"][3]["report"].update(change)
        with pytest.raises(ValueError):
            qualify(altered, 610, 4000)
    burst = case["rows"][3]
    burst["pending"] = 80
    burst["report"]["pending_by_stage"]["fast"] = 80
    for k in ("completed", "exited"):
        burst["report"]["profile_flow"]["fast." + k] -= 80
    case["rows"].extend([dict(burst, phase="drain"), dict(burst, timing="off")])
    result = qualify(case, 610, 4000)
    assert result["active"] == 3900 and result["evidence"]["between_pauses_reason"]
    case["timeline"] = [
        dict(kind="gc", generation=2, start_ns=10, end_ns=11),
        dict(kind="work", start_ns=0, end_ns=20, submissions=1700, saves_s=0),
        dict(kind="work", start_ns=20, end_ns=40, submissions=1600, saves_s=90),
        dict(kind="work", start_ns=40, end_ns=50, submissions=600, saves_s=0),
    ]
    for row in case["timeline"]:
        row["pass"] = "system"
    evidence = qualify(case, 610, 4000)["evidence"]
    assert evidence["between_pauses"]["submissions"] == 600
    assert evidence["active_seconds"] == 3900 and evidence["proposal_deferral_seconds"] == 390
