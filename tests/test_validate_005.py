from argparse import Namespace
import time

import pytest

from assessment.sampler_validation import decision, discovery_window
from scripts.validate_005_hip import Receipts, Workstation, capture_report, review, run_stages, write


def endpoint(submissions, seconds, *, failures=0):
    return dict(
        run_id="same-save", elapsed_seconds=seconds, save_generation=2,
        proposal_sources={"model": {"submitted": submissions // 2},
                          "independent": {"submitted": submissions - submissions // 2}},
        discovery_clock={"active_seconds": seconds, "save_stalls": 0.5, "scope": "active", "from_generation": 1},
        discovery_events={"first_ids": int(bool(submissions)), "first_by_source": {"model": int(bool(submissions))},
                          "first_by_route": {"direct": int(bool(submissions))},
                          "first_by_band": {"100-999": int(bool(submissions))}},
        training_metrics={"optimizer_steps": submissions // 10},
        coordinator_timing={"session_start_ns": 17, "phase_ns": {"sample": [submissions * 500000, 0]}},
        decoded_tokens=submissions * 6, worker_failures=failures,
        worker_failure_causes={"solver_timeout": failures},
        model_writer={"fallbacks": 0},
    )


def arm(submissions):
    return dict(start=endpoint(0, 0), end=endpoint(submissions, 10),
                opening=dict(worker_failures=0, checkpoint_digest="11" * 32),
                after=endpoint(submissions, 10), clean=True, reopened=True, bundle={"sha256": "00" * 32})


def fixed_arm(ns, waits, group):
    return {"ordinary": dict(elapsed_ns=ns, tokens=100, steps=20, waits=waits, max_group=group)}


def results(reference=(1000, 1000, 1000), candidate=(1060, 1070, 1080)):
    stages = {
        "input_recheck": True,
        "checks": dict(grammar=True, draws=True, resume=True, faults=True),
        "trace": dict(reference=dict(steps=20, waits=20, max_group=1),
                      device=dict(steps=20, waits=12, max_group=4)),
        "fixed": {"pairs": [
            {"order": ["reference", "device"] if index % 2 == 0 else ["device", "reference"],
             "reference": fixed_arm(20000, 20, 1), "device": fixed_arm(18000, 12, 4)}
            for index in range(5)
        ]},
    }
    for index, (r, c) in enumerate(zip(reference, candidate, strict=True), 1):
        stages[f"pair{index}"] = {
            "order": ["reference", "device"] if index % 2 else ["device", "reference"],
            "reference": arm(r), "device": arm(c),
        }
    return stages


def test_discovery_uses_all_sources_and_preserves_in_session_save_time():
    record = discovery_window(arm(1200))
    assert record["proposals"] == 1200 and record["active_seconds"] == 10
    assert record["save_stalls"] == 0 and record["proposals_per_second"] == 120
    assert record["per_active_hour"] == 360
    assert record["sampler_ns_per_token"] == pytest.approx(500000 / 6)


@pytest.mark.parametrize(("reference", "candidate", "expected"), [
    ((1000, 1000, 1000), (1060, 1070, 1080), "recommend-device"),
    ((1000, 1000, 1000), (1020, 1020, 1030), "keep-reference"),
    ((950, 1000, 1050), (1045, 1100, 1155), "keep-reference"),
    ((1000, 1000, 1000), (1000, 1100, 1100), "keep-reference"),
])
def test_strict_per_pair_practical_and_spread_gates(reference, candidate, expected):
    assert decision(results(reference, candidate))["decision"] == expected


@pytest.mark.parametrize("fault", [
    "missing", "deferred", "fallback", "timeout", "unclean", "no-reopen", "wrong-order", "broken-trace",
])
def test_failures_and_missing_evidence_keep_reference(fault):
    stages = results()
    if fault == "missing":
        del stages["pair2"]
    elif fault == "deferred":
        stages["pair2"] = {"incomplete": "no endpoints measured"}
    elif fault == "wrong-order":
        stages["pair2"]["order"].reverse()
    elif fault == "broken-trace":
        stages["trace"]["device"]["waits"] = stages["trace"]["reference"]["waits"]
    else:
        candidate = stages["pair2"]["device"]
        if fault == "fallback":
            candidate["after"]["model_writer"]["fallbacks"] = 1
        elif fault == "timeout":
            candidate["after"]["worker_failures"] = 1
        elif fault == "unclean":
            candidate["clean"] = False
        else:
            candidate["reopened"] = False
    outcome = decision(stages)
    assert outcome["decision"] == "keep-reference"
    criterion = "SC-004" if fault == "broken-trace" else "SC-005"
    assert outcome["criteria"][criterion]["status"] == ("incomplete" if fault in ("missing", "deferred") else "failed")


def test_receipts_resume_only_whole_pairs_and_revalidate_inputs(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"immutable")
    out = tmp_path / "review"
    calls = []

    def interrupted(attempt):
        calls.append(("reference", attempt))
        raise KeyboardInterrupt

    def complete(attempt):
        calls.extend((name, attempt) for name in ("reference", "device"))
        return {"clean": True}

    identity = {"source": "pinned"}
    first = Receipts(out, identity)
    assert first.run("checks", "v1", lambda _: {"exact": True}) == {"exact": True}
    with pytest.raises(KeyboardInterrupt):
        first.run("pair1", "v1", interrupted)

    resume = Receipts(out, identity)
    assert resume.run("checks", "v1", lambda _: pytest.fail("verified checks repeated")) == {"exact": True}
    assert resume.run("pair1", "v1", complete) == {"clean": True}
    assert calls[0][0] == calls[1][0] == "reference"
    assert calls[0][1] != calls[1][1] == calls[2][1]
    assert resume.run("pair1", "v2", lambda _: {"changed": True}) == {"changed": True}
    assert resume.run("pair2", "v2", lambda _: {"incomplete": "no endpoint"}) == {"incomplete": "no endpoint"}
    assert resume.run("pair2", "v2", lambda _: {"clean": True}) == {"clean": True}
    assert source.read_bytes() == b"immutable"
    assert len(resume.attempts()) >= 4


@pytest.mark.parametrize("accept", [True, False])
def test_cpu_rehearsal_reuses_checks_and_recomputes_review_zip(tmp_path, accept):
    panels = results(candidate=(1060, 1070, 1080) if accept else (990, 1080, 1090))
    calls = []

    class SimulatedWorkstation:
        interrupt = True

        def fixed(self, stage, directory):
            calls.append(stage)
            return panels.get(stage, {})

        def pair(self, index, directory):
            calls.append(f"pair{index}")
            if index == 2 and self.interrupt:
                (directory / "partial-reference.json").write_text("{}")
                raise KeyboardInterrupt
            return panels[f"pair{index}"]

    manifest = dict(source="pinned", catalog="pinned", variant="eager")
    write(tmp_path / "manifest.json", manifest)
    simulated = SimulatedWorkstation()
    with pytest.raises(KeyboardInterrupt):
        run_stages(Receipts(tmp_path, manifest), simulated)
    simulated.interrupt = False
    resumed = Receipts(tmp_path, manifest)
    run_stages(resumed, simulated)
    assert calls == ["checks", "compiler", "trace", "fixed", "pair1", "pair2", "pair2", "pair3"]
    resumed.stages["input_recheck"] = True
    returned = capture_report(tmp_path, manifest, resumed.stages, resumed.attempts())
    assert review(tmp_path / "review.zip") == returned
    assert returned["decision"] == ("recommend-device" if accept else "keep-reference")


def test_workstation_pins_settings_and_keeps_verified_discovery_endpoints(tmp_path):
    from assessment.validation_progress import Progress

    modes = []
    source = tmp_path / "stopped"
    pin = tmp_path / "pin"
    catalog = tmp_path / "catalog"
    trial = tmp_path / "pair"
    trial.mkdir()

    def run_live(options, report, supplied_pin, supplied_catalog, private, kinds, *, expected_save):
        assert options.mode == "system" and options.system_seconds == 3900 and options.warmup_seconds == 300
        assert supplied_pin == pin and supplied_pin != source and supplied_catalog == catalog
        assert private == trial / "private" and kinds == ()
        assert expected_save["checkpoint_digest"] == "11" * 32
        mode = options.writer_backend
        modes.append(mode)
        trial_arm = arm(1000 if mode == "reference" else 1100)
        for name in ("start", "end"):
            record = trial_arm[name]
            record["model_writer"].update(requested=mode, batches={mode: record["decoded_tokens"]})
            write(report / f"system-{name}.json", {"progress": record})
        trial_arm["after"]["model_writer"]["requested"] = mode
        write(report / "before.json", trial_arm["opening"])
        write(report / "after.json", trial_arm["after"])
        write(report / "ordinary-outcome.json", {"bundle": trial_arm["bundle"]})
        write(report / "reopen.json", dict(generation=trial_arm["after"]["save_generation"],
                                          checkpoint_digest=trial_arm["bundle"]["sha256"]))
        (report / "phases.jsonl").write_text('{"phase": "fixture"}\n')

    args = Namespace(output=tmp_path, catalog=catalog, max_seconds=60,
                     max_extra_bytes=1 << 30, warmup_seconds=300, system_seconds=3900)
    manifest = dict(publication=dict(status={"save_generation": 1}, digest="11" * 32))
    progress = Progress(tmp_path, 60, {})
    runner = Workstation(args, {"DURATIONS": {}, "run_live": run_live}, tmp_path,
                         manifest, pin, progress, time.monotonic())
    pair = runner.pair(2, trial)
    assert modes == ["device", "reference"]
    assert discovery_window(pair["device"])["proposals_per_second"] == 110
    assert pair["device"]["reopen_receipt"]["checkpoint_digest"] == pair["device"]["bundle"]["sha256"]
