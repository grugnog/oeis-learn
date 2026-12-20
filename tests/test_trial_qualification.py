import json
from contextlib import closing
from io import StringIO

import pytest

from assessment.trial_metrics import window

SETTINGS = dict(
    fast_workers=2,
    solver_workers=12,
    check_workers=12,
    archive_transfer=True,
    cross_target_matching=True,
    training_batch_size=32,
    proposal_batch_size=64,
    solver_fit_seconds=30.0,
    discovery_policy="trial",
    independent_draw_rate=1.0,
)
GATE = dict(
    settings=SETTINGS,
    split=[2, 12, 12],
    release=1077,
    submitted=310,
    release_tolerance=2,
    submitted_tolerance=8,
    tolerance=2048,
    capacity=96,
    backlog_slack=8,
    regions=[(155000, 162000), (162000, 300000)],
)


def qualify(arm, epoch, boundary, gate=GATE):
    from assessment.trial_metrics import qualify

    return qualify(arm, epoch, boundary, gate=gate)


def report(sec, gen, pos=0):
    from assessment.trial_workstation import ROUTES

    return dict(
        **SETTINGS,
        run_id="a",
        elapsed_seconds=sec,
        settings_history=[dict(from_generation=1, settings=SETTINGS.copy())],
        profile_position=dict(catalog_pass=610, usable=pos, released_pages=sec // 4, submitted=sec),
        proposal_sources={"model": {"submitted": sec}},
        worker_failures=0,
        decoded_tokens=sec * 5,
        proposal_deferral_seconds=sec * 0.1,
        save_generation=gen,
        pending_by_stage=dict.fromkeys(ROUTES, 0),
        queued_by_stage=dict.fromkeys(ROUTES, 0),
        profile_flow={"fast." + key: sec for key in ("entered", "exited", "completed", "attempts")}
        | {"origin.fast.model": sec},
        discovery_events=dict(first_ids=0, first_by_band={}, first_by_source={}, first_by_route={}),
        discovery_clock=dict(
            active_seconds=sec, save_stalls=90 * (gen - 1), scope="active", from_generation=1
        ),
        training_metrics=dict(optimizer_steps=sec // 10, released_pages=1000 + sec // 4),
        coordinator_timing=dict(
            full_gc={"collections": int(sec >= 2000)},
            counters={"submitted.model": sec},
            pages=sec // 4,
            session_start_ns=100,
            monotonic_ns=(1 + sec) * 10**9,
            publications=[
                dict(
                    generation=2,
                    trigger="periodic",
                    outcome="complete",
                    start_ns=3510 * 10**9 - 100,
                    end_ns=3600 * 10**9 + 100,
                )
            ]
            if gen == 2
            else [],
        ),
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
            report=report(sec, 1 + int(sec >= 3600), pos),
            submitted=sec,
            updates=sec // 10,
            tokens=sec * 5,
            release=1000 + sec // 4,
            usable=pos,
            epoch=610,
            settings=SETTINGS.copy(),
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
    "index,change",
    [
        (0, {"submitted": 1}),
        (1, {"catalog_pass": 609}),
        (2, {"usable": 0}),
        (3, {"catalog_pass": 1, "usable": 0}),
        (3, {"usable": 162000}),
        (4, {"submitted": 3601}),
        (5, {"released_pages": 0}),
    ],
)
def test_stale_position_or_wrong_region(index, change):
    case = arm()
    case["rows"][index]["report"]["profile_position"].update(change)
    with pytest.raises(ValueError):
        qualify(case, 610, 4000)


@pytest.mark.parametrize("damage", ["missing", "warmup", "offset", "settings", "effective", "session"])
def test_live_coordinates_checked_before_alignment(damage):
    case = arm()
    for row in case["rows"]:
        live = row["report"]
        if damage == "missing":
            del live["profile_position"]
        if damage == "settings":
            live["settings_history"][-1]["settings"]["training_batch_size"] = 16
        if damage == "effective":
            live["training_batch_size"] = 16
    early = case["rows"][1]["report"]
    if damage == "warmup":
        early["training_metrics"]["optimizer_steps"] = 0
    if damage == "offset":
        early["profile_position"]["released_pages"] += 1
        early["coordinator_timing"]["pages"] += 1
    if damage == "session":
        early["coordinator_timing"]["session_start_ns"] += 1
    with pytest.raises(ValueError):
        qualify(case, 610, 4000)


@pytest.mark.parametrize("damage", ["delayed", "wrong", "stale", "exit", "failed", "short", "missing"])
def test_periodic_stall_belongs_to_the_generation_interval(damage):
    case = arm()
    row = case["rows"][4]
    live = row["report"]
    publications = live["coordinator_timing"]["publications"]
    if damage == "delayed":
        live["discovery_clock"]["save_stalls"] = 0
    elif damage == "wrong":
        publications[0]["generation"] = 1
    elif damage == "stale":
        case["rows"][3].update(stall=1, trigger="periodic")
    elif damage == "exit":
        publications[0]["trigger"] = "exit"
    elif damage == "failed":
        publications[0]["outcome"] = "failed"
    elif damage == "short":
        publications[0]["start_ns"] += 10**9
    else:
        publications.clear()
    with pytest.raises(ValueError):
        qualify(case, 610, 4000)


def test_live_settlement_and_first_complete_boundaries():
    case = arm()
    gate = dict(GATE, settings=dict(SETTINGS, auto_workers=True))
    for i, row in enumerate(case["rows"]):
        row.update(settings=gate["settings"], settled=bool(i))
        row["report"]["settings_history"][-1]["settings"] = gate["settings"]
        row["report"]["worker_scaling"] = dict(
            settled=bool(i), reason="stable" if i else None, split=gate["split"], error=None
        )
    result = qualify(case, 610, 4000, gate)
    assert result["start"]["active"] == 310 and result["end"]["active"] == 4210
    assert result["save"] == 90
    early = case["rows"][1]["report"]
    scaling = early.pop("worker_scaling")
    with pytest.raises(ValueError):
        qualify(case, 610, 4000, gate)
    early["worker_scaling"] = None
    with pytest.raises(ValueError):
        qualify(case, 610, 4000, gate)
    for change in (dict(settled=False, reason=None), dict(split=[2, 12, 13]), dict(error="failed")):
        early["worker_scaling"] = dict(scaling, **change)
        with pytest.raises(ValueError):
            qualify(case, 610, 4000, gate)


@pytest.mark.parametrize("omission", ["all", "half", "attempts", "queue", "origin", "coordinator"])
def test_balanced_or_consistently_missing_traffic(omission):
    case = arm()
    for row in case["rows"]:
        live = row["report"]
        flow = live["profile_flow"]
        if omission == "all":
            flow.clear()
        elif omission == "half":
            for key in flow:
                flow[key] //= 2
        elif omission == "attempts":
            del flow["fast.attempts"]
        elif omission == "queue":
            del live["queued_by_stage"]["admit"]
        elif omission == "origin":
            del flow["origin.fast.model"]
        else:
            live["coordinator_timing"]["counters"].clear()
    with pytest.raises(ValueError):
        qualify(case, 610, 4000)


def traffic():
    opening, drained = report(0, 1), report(2, 1)
    opening["pending_by_stage"]["fast"] = 2
    opening["queued_by_stage"]["fast"] = 1
    opening["profile_flow"].update({"fast.entered": 2, "origin.fast.model": 2, "fast.attempts": 1})
    drained["coordinator_timing"]["counters"].update(
        {
            "proposal.subset_retry.fast": 1,
            "proposal.subset_retry.solver": 1,
            "recipient.checks_submitted": 1,
        }
    )
    drained["worker_failures"] = 3
    for stage, jobs, exits in (
        ("fast", 5, dict(completed=4, failed=1, requeued=1)),
        ("solver", 2, dict(completed=1, timeout=1)),
        ("visible", 2, dict(completed=2)),
        ("admit", 1, dict(completed=1)),
        ("cross_admit", 1, dict(completed=1)),
        ("stateful", 1, dict(lost=1)),
    ):
        counts = dict(entered=jobs, exited=jobs, attempts=jobs + exits.get("requeued", 0), **exits)
        drained["profile_flow"].update({stage + "." + k: v for k, v in counts.items()})
        drained["profile_flow"]["origin." + stage + ".model"] = jobs
    return opening, drained


def test_stage_traffic_uses_inherited_assignments_and_distinguishes_retry_from_requeue():
    result = window(traffic())
    assert result["proposals"] == 2 and result["inherited"]["fast"] == 2
    fast = result["work"]["stages"]["fast"]
    assert (fast["entered"], fast["attempts"], fast["requeued"], fast["exited"]) == (3, 5, 1, 5)
    assert result["retries"] == {"proposal.subset_retry.fast": 1, "proposal.subset_retry.solver": 1}
    assert result["counters"]["worker_failures"] == 3
    assert qualify(arm(), 610, 4000)["evidence"]["work"]["stages"]["stateful"]["entered"] == 0


@pytest.mark.parametrize("damage", ["retry", "requeue", "offset", "failures", "queued", "route"])
def test_stage_traffic_rejects_missing_work_even_when_totals_balance(damage):
    a, b = traffic()
    flow = b["profile_flow"]
    if damage == "retry":
        del b["coordinator_timing"]["counters"]["proposal.subset_retry.fast"]
    elif damage == "requeue":
        del flow["fast.requeued"]
    elif damage == "offset":
        flow["visible.attempts"] -= 1
        flow["admit.attempts"] += 1
    elif damage == "failures":
        b["worker_failures"] -= 1
    elif damage == "queued":
        a["queued_by_stage"]["fast"] = 3
    else:
        for k in tuple(flow):
            if k.startswith("cross_admit."):
                del flow[k]
    with pytest.raises(ValueError):
        window([a, b])


def test_run_report_preserves_pending_work_until_dispatch(trial_source, monkeypatch):
    from oeis_learn.run import Run

    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    state = trial_source.clone("pending-traffic")
    with closing(
        Run(
            trial_source.catalog,
            state,
            "cpu",
            fast_workers=1,
            solver_workers=1,
            check_workers=1,
            archive_transfer=True,
            cross_target_matching=True,
        )
    ) as run:
        log = StringIO()
        run.report(log=log)
        run.release_page()
        run.report(log=log)
        run.drain()
        run.report(log=log)
    rows = list(map(json.loads, log.getvalue().splitlines()))
    metrics = window(rows)
    assert metrics["inherited"]["fast"] == 1
    assert metrics["proposals"] > 0 and not any(rows[-1]["pending_by_stage"].values())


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
