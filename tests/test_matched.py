"""Phase 21 compares sealed builds, including a routine publication and restart."""

import runpy
from copy import deepcopy
from pathlib import Path

import pytest

from assessment.short import application, host, matched, report
from assessment.trial_records import CONTROL
from assessment.trial_replay import opening
from oeis_learn import _native


def test_matched_plan_and_reference_build():
    args = runpy.run_path("scripts/benchmark-007.py")["parse"](["matched"])
    plan = report.schedule(args.mode)
    assert [(a["block"], a["variant"]) for a in plan["arms"]] == [
        (1, "R"),
        (1, "C"),
        (2, "C"),
        (2, "R"),
        (3, "R"),
        (3, "C"),
    ]
    for arm in plan["arms"]:
        assert arm["split"] == [2, 12, 14]
        assert arm["seconds"] == 3900 and arm["warmup"] == 24000
        assert arm["manager"] == ("python" if arm["variant"] == "R" else "rust")
    assert CONTROL == "f44cd6b86818a9b5d16122113c5531be424a2a7a"
    original = Path("Dockerfile").read_text()
    assert host.recipe(original, "matched-control").startswith(original)
    assert "cache-trial" in host.recipe(original, "matched")


@pytest.mark.skipif(not hasattr(_native, "shared_work"), reason="trial wheel")
def test_matched_publication_and_exposure(trial_source, monkeypatch):
    plan = report.schedule("matched")
    proof = opening(trial_source.state)
    ref, candidate = plan["arms"][:2]
    # Compress the time and catalog gates only in this CPU fixture.
    arms = [dict(a, warmup=8, split=[2, 1, 2], seconds=1, min_warmup=0) for a in (ref, candidate)]
    original = application.owner.Run.maybe_save

    def periodic(app):
        if app.archive.generation == proof["generation"]:
            app.last_save -= 3600
        return original(app)

    monkeypatch.setattr(application.owner.Run, "maybe_save", periodic)
    data = {}
    for arm in arms:
        state = trial_source.clone(arm["variant"])
        m = application.run(state, trial_source.catalog, arm, device="cpu")
        m["restart"] = application.reopen(
            state, trial_source.catalog, arm, m["checkpoint"], device="cpu"
        )
        assert m["routine"][0]["generation"] == proof["generation"] + 1
        assert m["checkpoint"]["generation"] > m["routine"][0]["generation"]
        assert sum(m["value"]["fanout"]) == m["coverage"]["hit_probes"]
        assert opening(trial_source.state) == proof
        data[arm["name"]] = m
    assert len(report.compare(arms, data)["C/R"]["submissions_per_s_gain"]) == 1
    six = [dict(a, warmup=8, split=[2, 1, 2], seconds=1, min_warmup=0) for a in plan["arms"]]
    repeat = {a["name"]: deepcopy(data["app-1-" + a["variant"]]) for a in six}
    stats = report.compare(six, repeat)["C/R"]
    assert len(stats["submissions_per_s_gain"]) == 3
    assert stats["reference_spread"] == 0
    assert stats["median_gain"] == stats["submissions_per_s_gain"][0]
    exit_save = repeat["app-1-C"]["checkpoint"]
    exit_save.update(causes={"solver_wall_timeout": 1}, worker_failures=1)
    assert "unexpected_failure" not in report.compare(six, repeat)["C/R"]["review_flags"]
    exit_save["causes"] = {"transport_timeout": 1}
    assert "unexpected_failure" in report.compare(six, repeat)["C/R"]["review_flags"]
    repeat["app-1-C"]["samples"][-1][4] += 1
    with pytest.raises(ValueError, match="coordinates"):
        report.compare(six, repeat)
    for field, invalid in [
        ("routine", []),
        ("samples", []),
        ("causes", {"unknown": 1}),
        ("value", {}),
        ("active_s", 0.5),
        ("split", [2, 1, 1]),
        ("variant", "R"),
        ("opening", "0" * 64),
    ]:
        bad = deepcopy(data)
        bad[arms[1]["name"]][field] = invalid
        with pytest.raises(ValueError):
            report.compare(arms, bad)


def test_pause_sensitivity_excludes_entire_intervals_and_withholds_missing_data():
    # Four intervals. The second contains a routine save and the third GC.
    second = 10**9
    start = 100 * second
    m = {
        "active_s": 20.01,
        "start_ns": start,
        "ns": 20 * second,
        "proposals": 100,
        "samples": [
            [5 * i * second, 0, 0, 0, n, 0, 0, int(i >= 2)]
            for i, n in enumerate([0, 30, 40, 50, 100])
        ],
        "routine": [{"generation": 1, "ns": second}],
        "stalls": {
            "missing": 0,
            "collections": 1,
            "events": [{"start_ns": start + 12 * second, "end_ns": start + 13 * second}],
        },
    }
    clear = matched.between_pauses(m)
    assert clear == {"intervals": 2, "wall_s": 10, "submissions": 80, "proposals_per_second": 8}
    m["stalls"]["missing"] = 1
    assert matched.between_pauses(m) is None
