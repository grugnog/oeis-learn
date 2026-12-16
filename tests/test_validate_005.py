from argparse import Namespace
from copy import deepcopy
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile

import pytest

from assessment import sampler_validation as validation
from assessment.collector import file_digest
from oeis_learn.writer import VOCAB
from scripts import validate_005_hip as controller


PIN = "11" * 32
FINAL = "22" * 32
REVISION = "a" * 40
CATALOG = "catalog-fixture"
WORKLOAD = dict(fast_workers=2, solver_workers=16, check_workers=12, solver_fit_seconds=30.0,
                proposal_batch_size=64, training_batch_size=32, archive_transfer=True, cross_target_matching=True)


def fixture_manifest():
    return dict(format=2, revision=REVISION, image="sha256:" + "33" * 32,
                publication=dict(generation=2, digest=PIN, status=dict(
                    run_id="same-save", catalog_revision=CATALOG, source_revision="archived-code", model_version=4,
                    compact_weights_sha256=validation.digest("weights"), save_generation=2, **WORKLOAD)),
                settings=dict(warmup_seconds=3, system_seconds=10, workload=WORKLOAD,
                              source_files={}, catalog_files={}, inputs={"visible_index": {"policy": "absent"}}),
                device=dict(torch="PyTorch", rocm="ROCm", vocabulary=VOCAB),
                fixed_pairs=5, discovery_pairs=3, timing_variant="eager")


def endpoint(submissions, seconds, mode, *, failures=0, generation=2, version=4, stalls=0):
    first = int(submissions >= 100)
    return dict(
        run_id="same-save", catalog_revision=CATALOG, source_revision=REVISION, **WORKLOAD,
        elapsed_seconds=seconds, save_generation=generation, model_version=version,
        proposal_sources={"model": {"submitted": submissions // 2},
                          "independent": {"submitted": submissions - submissions // 2}},
        discovery_clock={"active_seconds": seconds, "save_stalls": stalls, "scope": "active", "from_generation": 1},
        discovery_events={"first_ids": first, "first_by_source": {"model": first},
                          "first_by_route": {"direct": first}, "first_by_band": {"100-999": first}},
        training_metrics={"optimizer_steps": submissions // 10}, solved_full=first,
        coordinator_timing={"session_start_ns": 17, "full_gc": {"collections": 0},
                            "phase_ns": {"sample": [submissions * 500000, 0]}},
        decoded_tokens=submissions * 6, worker_failures=failures,
        worker_failure_causes={"solver_wall_timeout": failures},
        model_writer={"fallbacks": 0, "requested": mode, "used": mode, "batches": {mode: submissions}},
    )


def arm(submissions, mode, *, publication=None, warmup=3, time_measured=10):
    publication = publication or fixture_manifest()["publication"]
    start = endpoint(20, warmup + 1, mode, version=publication["status"]["model_version"] + 1)
    end = endpoint(submissions + 20, warmup + 1 + time_measured, mode, generation=publication["generation"] + 1,
                   version=start["model_version"] + 1, stalls=0.5)
    bundle = dict(sha256=FINAL, file=f"generation-{end['save_generation']:08d}.pt", bytes=25)
    opening = endpoint(0, 0, mode) | validation.opening_identity(publication)
    for key in WORKLOAD:
        opening[key] = publication["status"][key]
    first = endpoint(0, 1, mode, generation=opening["save_generation"], version=opening["model_version"])
    start["save_generation"] = opening["save_generation"]
    after = deepcopy(end) | dict(checkpoint_digest=FINAL, save_generation=end["save_generation"] + 1)
    for row in (first, start, end, after):
        row.update(run_id=opening["run_id"], catalog_revision=opening["catalog_revision"])
        row.update({key: opening[key] for key in WORKLOAD})
    bundle["file"] = f"generation-{after['save_generation']:08d}.pt"
    return dict(opening=opening, first=first, start=start, end=end, after=after,
                clean=True, reopened=True, bundle=bundle,
                reopen_receipt=dict(generation=after["save_generation"], checkpoint_digest=FINAL,
                                    model_version=after["model_version"], elapsed_seconds=0.25),
                publication_outcome=dict(complete=True, opening_generation=opening["save_generation"],
                                         measured_end_generation=end["save_generation"],
                                         ending_generation=after["save_generation"], ending_checkpoint=FINAL, bundle=bundle),
                visible_index={"copy": "absent", "recovery": "built"},
                lifecycle=[{"phase": "ordinary system measurements start", "monotonic_ns": 110},
                           {"phase": "save and stop copied learner", "monotonic_ns": 180}],
                pauses=[{"reasons": ["publications"], "seconds": 2}])


def trace_events(mode, steps, *, hidden=False, reference_extra=False, tail=False):
    def event(name, time_us, duration=0.1, category="user_annotation", **data):
        return dict(name=name, ts=time_us, dur=duration, ph="X", cat=category, tid=1, args=data)

    trace = [event("oeis.sample", 0, 20 * steps + 10), event("oeis.prefill", 0, 3),
             event("oeis.decode_live.64", 4)]
    for i in range(steps):
        time_us = 20 * i + 5
        if tail and i == 4:
            trace.append(event("oeis.decode_live.1", time_us - 1))
        trace.extend([event("hipLaunchKernel", time_us, category="cuda_runtime", correlation=i + 1),
                      event("gpu_kernel", time_us + 1, category="kernel", correlation=i + 1),
                      event("oeis.decode_choice", time_us + 2)])
        if mode == "reference" or (i + 1) % 4 == 0 or i + 1 == steps:
            trace.extend([event("oeis.decode_boundary", time_us + 10, 4),
                          event("hipStreamSynchronize", time_us + 11, category="cuda_runtime")])
        elif hidden:
            trace.extend([event("hipMemcpyWithStream", time_us + 5, category="cuda_runtime"),
                          event("hipStreamSynchronize", time_us + 6, category="cuda_runtime")])
        if reference_extra and mode == "reference":
            trace.append(event("hipStreamSynchronize", time_us + 5, category="cuda_runtime"))
    return trace


def simulated_trace(mode, draw, *, directory=None, hidden=False, reference_extra=False, tail=False):
    events = trace_events(mode, draw["steps"], hidden=hidden, reference_extra=reference_extra, tail=tail)
    data = json.dumps(dict(traceEvents=events)).encode()
    if directory:
        name = f"{mode}.tail.trace.json" if tail else f"{mode}.trace.json"
        (directory / name).write_bytes(data)
    return validation.summarize_trace(events) | dict(
        steps=draw["steps"], tokens=draw["tokens"], program_sha256=draw["program_sha256"],
        scheduled_max_group=4 if mode == "device" else 1,
        scheduled_completion_waits=(draw["steps"] + 3) // 4 if mode == "device" else draw["steps"],
        trace_sha256=controller.hashlib.sha256(data).hexdigest(), peak_extra_allocated_bytes=2048,
        grammar_storage_bytes=128 if mode == "device" else 0,
        host_width_counts=dict(decode_rows_1_steps=1, decode_rows_1_compacted_bytes=512,
                               decode_rows_1_compaction_ns=67))


def check_inputs(manifest):
    model = validation.opening_identity(manifest["publication"])
    model["generation"] = model.pop("save_generation")
    entries = [f"A{i:06}" for i in range(1, 257)]
    panels = [dict(kind=kind, seed=95000 + index, budgets=budgets, entries=entries[start:start + len(budgets)],
                   memory_sha256=validation.digest([index, "memory"]), padding_sha256=validation.digest("padding"),
                   start_rng_sha256=validation.digest([index, "start"]))
              for index, (kind, start, budgets) in enumerate(validation.fixed_layout())]
    identity = dict(publication=model, weights_sha256=manifest["publication"]["status"]["compact_weights_sha256"],
                    panels=panels, device="cuda:0", hip=manifest["device"]["rocm"], torch=manifest["device"]["torch"],
                    prompt_sha256=validation.digest(entries), vocabulary_sha256=validation.digest(VOCAB))
    draws = []
    for index, panel in enumerate(panels):
        tail = panel["kind"] == "tail"
        work = dict(tokens=4 * len(panel["budgets"]) + int(tail), steps=4 + int(tail), backend="reference",
                    program_sha256=validation.digest([index, "program"]), start_rng_sha256=panel["start_rng_sha256"],
                    final_rng_sha256=validation.digest([index, "last"]), draws_sha256=validation.digest([index, "draw"]),
                    next_draw=10, middle_survivor_steps=int(tail))
        draws.append({key: panel[key] for key in validation.CASE_FIELDS} | dict(
            arms=dict(reference=work, repeat=deepcopy(work), device=dict(work, backend="device"))))
    by_budget = {str(i): 4 for i in range(4, 129)}
    checked = sum(by_budget.values())
    grammar = dict(budgets=list(range(4, 129)), tokens=VOCAB[2:], advanced=VOCAB[2:],
                   prefixes=checked, prefixes_by_budget=by_budget, probabilities_checked=37 * checked,
                   exact_four=True, exact_128=True, rejections=dict.fromkeys((name for name, *_ in validation.FORBIDDEN), 1))
    grammar["families"] = {token: dict(allowed=checked, advanced=1) for token in VOCAB[2:]}
    grammar["families"]["body"]["advanced"] += checked - len(grammar["families"])
    mask = [True] * 37
    one = VOCAB.index("one")
    after = mask.copy()
    after[one] = False
    omitted = dict(phase="mask", model=identity, prefix=[VOCAB.index("body"), VOCAB.index("return")], budget=4,
                   remaining=2, rng_state=["frozen"], scores=list(range(37)), omitted_token=one, expected=mask,
                   actual=after, selected=VOCAB.index("index"), expected_probabilities=[1/37] * 37,
                   actual_probabilities=[0] * 37)
    state = {key: validation.digest(key) for key in validation.RUN_DIGESTS} | dict(
        optimizer_steps=4, released_pages=1, decoded_tokens=300, decoder_steps=10, next_torch_draw=11, version=4)
    updated = dict(state, version=5, optimizer_steps=5, optimizer_sha256=validation.digest("updated"))
    recorded = dict(backend="reference", rows=64, tokens=275, inputs_sha256=validation.digest("input"),
                    work_sha256=validation.digest("decoded"))
    restart = {key: validation.digest(key) for key in (
        "first_page_sha256", "buffered_sha256", "evidence_sha256", "ordered_proposals_sha256")} | dict(
        seed=953, initial=state, at_save=updated, end=dict(updated, decoded_tokens=600, decoder_steps=30),
        first_decode=recorded, fresh_decode=deepcopy(recorded), buffered_version=4, fresh_version=5,
        buffered_submissions=112, fresh_submissions=128, buffered_releases=56, fresh_releases=64)
    resumes = {key: deepcopy(restart) for key in
               ("uninterrupted", "reference-to-reference", "reference-to-device", "device-to-reference")}
    resumes["reference-to-device"]["fresh_decode"]["backend"] = "device"
    resumes["device-to-reference"]["first_decode"]["backend"] = "device"
    recovered = {key: validation.digest(key) for key in (
        "verification_sha256", "buffered_sha256", "prior_seals_sha256", "discovery_credit_sha256")} | dict(
        start=state, end=updated, verification_submissions=16, fallback=None)
    run_faults = dict(device="cuda", reference=recovered, retry=dict(recovered, fallback="illegal device token"),
                      reference_restart=deepcopy(recovered), unsafe=dict(
                          draws_injected=1, submissions=0, error="forced", pending_pages=0, fallbacks=0,
                          save_generation=1, checkpoint_digest=PIN, bundle_sha256=PIN),
                      cpu_reopen=dict(generation=1, checkpoint_digest=PIN, backend="reference", tokens=42,
                                      prior_seals_sha256=recovered["prior_seals_sha256"]),
                      publication=dict(generation=1, digest=PIN))
    return dict(grammar=True, draws=True, resume=True, faults=True, identity=identity, grammar_detail=grammar,
                expected_missing_choice=omitted, draw_receipts=draws, resume_receipts=resumes,
                fault_receipts=dict(recoverable="illegal device token", unsupported="unsupported shape"), run_fault_receipts=run_faults)


def fixed_arm(checks, mode):
    sections, cases = {}, []
    for control in checks["draw_receipts"]:
        draw = control["arms"][mode]
        case = {key: control[key] for key in validation.CASE_FIELDS} | {
            key: draw[key] for key in ("tokens", "steps", "program_sha256", "start_rng_sha256")}
        case.update(backend=mode, elapsed_ns=20000 if mode == "reference" else 18000,
                    waits=draw["steps"] if mode == "reference" else 1, max_group=1 if mode == "reference" else 4)
        cases.append(case)
        section = sections.setdefault(case["kind"], dict(
            elapsed_ns=0, tokens=0, steps=0, waits=0, max_group=0, program_sha256=[]))
        for key in ("elapsed_ns", "tokens", "steps", "waits"):
            section[key] += case[key]
        section["max_group"] = max(section["max_group"], case["max_group"])
        section["program_sha256"].append(case["program_sha256"])
    return dict(sections, cases=cases)


def results(reference=(1000, 1000, 1000), candidate=(1060, 1070, 1080), *, manifest=None, directory=None):
    manifest = manifest or fixture_manifest()
    checks = check_inputs(manifest)
    manifest["fixed_replay"] = checks["identity"]
    trace = {mode: simulated_trace(mode, checks["draw_receipts"][0]["arms"][mode], directory=directory)
             for mode in validation.MODES}
    trace["tail"] = {mode: simulated_trace(mode, checks["draw_receipts"][-1]["arms"][mode], directory=directory, tail=True)
                     for mode in validation.MODES}
    trace["identity"] = checks["identity"]
    inputs = {key: manifest["settings"][key] for key in ("source_files", "catalog_files", "inputs")}
    stages = dict(input_recheck=True, closing_inputs_sha256=controller.fingerprint(inputs),
                  checks=checks, trace=trace,
                  compiler=dict(identity=checks["identity"], first_use_ns=8000, eager_ns=10, compiled_ns=11, timing_variant="eager"),
                  fixed=dict(identity=checks["identity"], variant="eager", pairs=[
                      dict(order=validation.alternating(i), **{mode: fixed_arm(checks, mode) for mode in validation.MODES})
                      for i in range(1, 6)]))
    for index, (r, c) in enumerate(zip(reference, candidate, strict=True), 1):
        options = dict(publication=manifest["publication"], warmup=manifest["settings"]["warmup_seconds"],
                       time_measured=manifest["settings"]["system_seconds"])
        pair = dict(order=validation.alternating(index), reference=arm(r, "reference", **options), device=arm(c, "device", **options))
        policy = manifest["settings"]["inputs"]["visible_index"]["policy"]
        for mode in validation.MODES:
            pair[mode]["visible_index"] = {"copy": policy, "recovery": "reused" if policy == "copied" else "built"}
        stages[f"pair{index}"] = pair
    return manifest, stages


def test_discovery_rates_use_measured_deltas_and_gate_all_failures():
    trial = arm(1200, "reference")
    for phase, count in (("first", 0), ("start", 1), ("end", 3), ("after", 4)):
        trial[phase]["worker_failures"] = trial[phase]["worker_failure_causes"]["solver_wall_timeout"] = count
    row = validation.discovery_window(trial)
    assert row["proposals"] == 1200 and row["active_seconds"] == 10 and row["save_stalls"] == 0.5
    assert row["per_active_hour"] == 360 and row["sampler_ns_per_token"] == pytest.approx(500000 / 6)
    assert row["worker_failures"] == row["wall_timeouts"] == 2
    assert row["whole_arm_worker_failures"] == 4
    assert row["rates"]["wall_timeouts"] == dict(count=2, per_active_hour=720, per_million_submissions=2e6 / 1200)
    assert row["rates"]["optimizer_updates"]["count"] == 120
    assert row["rates"]["first_qualifying_ids"]["count"] == 1


@pytest.mark.parametrize(("reference", "candidate", "expected"), [
    ((1000, 1000, 1000), (1060, 1070, 1080), "recommend-device"),
    ((1000, 1000, 1000), (1020, 1020, 1030), "keep-reference"),
    ((950, 1000, 1050), (1045, 1100, 1155), "keep-reference"),
    ((1000, 1000, 1000), (1000, 1100, 1100), "keep-reference"),
])
def test_strict_per_pair_practical_and_spread_gates(reference, candidate, expected):
    manifest, stages = results(reference, candidate)
    assert validation.decision(stages, manifest)["decision"] == expected


@pytest.mark.parametrize("fault", ("missing", "deferred", "fallback", "timeout", "unclean", "wrong-order",
                                   "other-pin", "other-workers", "short-window", "no-sample", "wrong-reopen"))
def test_discovery_requires_matching_arms(fault):
    manifest, stages = results()
    pair = stages["pair2"]
    candidate = pair["device"]
    if fault == "missing":
        del stages["pair2"]
    if fault == "deferred":
        stages["pair2"] = {"incomplete": "no endpoints measured"}
    if fault == "wrong-order":
        pair["order"].reverse()
    if fault == "fallback":
        candidate["after"]["model_writer"]["fallbacks"] = 1
    if fault == "timeout":
        candidate["after"]["worker_failures"] = 1
    if fault == "unclean":
        candidate["clean"] = False
    if fault == "other-pin":
        for mode in validation.MODES:
            pair[mode]["opening"]["checkpoint_digest"] = "55" * 32
    if fault == "other-workers":
        candidate["start"]["solver_workers"] += 1
    if fault == "short-window":
        candidate["end"]["discovery_clock"]["active_seconds"] -= 1
    if fault == "no-sample":
        candidate["end"]["model_writer"]["batches"] = candidate["start"]["model_writer"]["batches"]
    if fault == "wrong-reopen":
        candidate["reopen_receipt"]["checkpoint_digest"] = "88" * 32
    outcome = validation.decision(stages, manifest)
    assert outcome["decision"] == "keep-reference"
    assert outcome["criteria"]["SC-005"]["status"] == ("incomplete" if fault in ("missing", "deferred") else "failed")


@pytest.mark.parametrize(("fault", "criterion"), [
    ("flags", "SC-001"), ("zero-prefixes", "SC-001"), ("missing-tail", "SC-002"), ("timed-hash", "SC-004"),
    ("hidden-waits", "SC-004"), ("missing-restart", "SC-002"), ("missing-fault", "SC-003"),
])
def test_offline_review_reads_detailed_correctness_and_timing(fault, criterion, tmp_path):
    manifest, stages = results()
    checks = stages["checks"]
    if fault == "flags":
        stages["checks"] = dict(grammar=True, draws=True, resume=True, faults=True)
    if fault == "zero-prefixes":
        checks["grammar_detail"]["prefixes"] = checks["grammar_detail"]["probabilities_checked"] = 0
    if fault == "missing-tail":
        checks["draw_receipts"].pop()
    if fault == "missing-restart":
        del checks["resume_receipts"]["reference-to-reference"]
    if fault == "missing-fault":
        del checks["run_fault_receipts"]["cpu_reopen"]
    if fault == "timed-hash":
        stages["fixed"]["pairs"][4]["device"]["cases"][4]["program_sha256"] = "45" * 32
    if fault == "hidden-waits":
        draws = checks["draw_receipts"][0]["arms"]
        for mode in validation.MODES:
            stages["trace"][mode] = simulated_trace(mode, draws[mode], hidden=True, reference_extra=True)
        assert stages["trace"]["device"]["scheduled_max_group"] == 4
        assert stages["trace"]["device"]["waits"] < stages["trace"]["reference"]["waits"]
        assert stages["trace"]["device"]["max_group"] == 1
    verdict = controller.capture_report(tmp_path, manifest, stages, [])
    assert controller.review(tmp_path / "review.zip") == verdict
    assert verdict["decision"] == "keep-reference" and verdict["criteria"][criterion]["status"] != "passed"


def persist_arm(directory, trial, mode):
    directory.mkdir(exist_ok=True)
    for field, name in dict(opening="before", first="first-live", start="system-start", end="system-end", after="after").items():
        row = trial[field]
        controller.write(directory / f"{name}.json", {"progress": row} if field in ("first", "start", "end") else row)
    for field, name in dict(publication_outcome="ordinary-outcome", reopen_receipt="reopen",
                            visible_index="visible-index", pauses="pauses").items():
        controller.write(directory / f"{name}.json", trial[field])
    (directory / "phases.jsonl").write_text("".join(json.dumps(row) + "\n" for row in trial["lifecycle"]))
    (directory / "system-progress.jsonl").write_text("".join(
        json.dumps({"progress": trial[name]}) + "\n" for name in ("start", "end")))


class SimulatedDriver:
    def __init__(self, stages):
        self.stages = stages
        self.calls = []
        self.interrupt = None

    def fixed(self, stage, directory):
        self.calls.append(stage)
        value = deepcopy(self.stages[stage])
        if stage == "trace" and not validation.stage_problem(value):
            cases = self.stages["checks"]["draw_receipts"]
            for name, case in (("", cases[0]), ("tail", cases[-1])):
                for mode in validation.MODES:
                    simulated_trace(mode, case["arms"][mode], directory=directory, tail=bool(name))
        controller.write(directory / "result.json", value)
        return value

    def pair(self, index, directory):
        name = f"pair{index}"
        self.calls.append(name)
        pair = deepcopy(self.stages[name])
        for mode in pair["order"]:
            if self.interrupt == (name, mode):
                raise KeyboardInterrupt
            persist_arm(directory / mode, pair[mode], mode)
            journal = controller.retain_arm(directory / mode, mode)
            pair[mode].update(journal["endpoints"])
        return pair


def test_completed_arm_evidence_survives_interruption_and_clean_retry(tmp_path):
    from assessment.validation_progress import Progress

    manifest, stages = results()
    process_calls = []
    interrupted = True

    class WorkloadExit(RuntimeError):
        pass

    def run_live(options, report, supplied_pin, _catalog, private, kinds, *, expected_save, before_launch):
        before_launch()
        mode = options.writer_backend
        assert options.mode == "system" and not kinds and expected_save["checkpoint_digest"] == PIN
        assert supplied_pin == tmp_path / "pin" and private == report.parent / "private"
        process_calls.append((mode, private))
        row = deepcopy(stages["pair1"][mode])
        if interrupted and mode == "reference":
            row["after"]["worker_failures"] = row["after"]["worker_failure_causes"]["solver_wall_timeout"] = 1
        elif interrupted and mode == "device":
            assert (report.parent / "reference/arm.json").is_file()
            raise KeyboardInterrupt
        persist_arm(report, row, mode)

    profile = dict(DURATIONS={}, run_live=run_live, WorkloadExit=WorkloadExit, validation_pauses=lambda rows: [])
    args = Namespace(output=tmp_path, catalog=tmp_path / "catalog", render=tmp_path / "renderD128", max_seconds=60,
                     max_extra_bytes=1 << 30, warmup_seconds=3, system_seconds=10)
    runner = controller.Workstation(args, profile, tmp_path, manifest, tmp_path / "pin", Progress(tmp_path, 60, {}),
                                    time.monotonic(), {})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(controller, "require_idle", lambda *_: None)
        journal = controller.Receipts(tmp_path, manifest)
        with pytest.raises(KeyboardInterrupt):
            journal.run("pair1", 1, lambda work: runner.pair(1, work))
        interrupted = False
        journal.run("pair1", 1, lambda work: runner.pair(1, work))
    assert process_calls[0][1] == process_calls[1][1]
    assert process_calls[2][1] == process_calls[3][1] != process_calls[0][1]
    stages.update(journal.stages)
    verdict = controller.capture_report(tmp_path, manifest, stages, journal.attempts())
    assert verdict["criteria"]["SC-005"]["status"] == "failed"
    assert "new worker failure" in verdict["criteria"]["SC-005"]["reason"]
    assert controller.review(tmp_path / "review.zip") == verdict


def test_receipts_rehash_traces_and_endpoints_and_bind_dependency_attempts(tmp_path):
    manifest, stages = results()
    driver = SimulatedDriver(stages)
    first = controller.Receipts(tmp_path, manifest)
    controller.run_stages(first, driver)
    assert driver.calls == ["checks", "compiler", "trace", "fixed", "pair1", "pair2", "pair3"]

    def retained(stage, name):
        attempt = controller.read(tmp_path / f"{stage}.receipt.json")["attempt"]
        return tmp_path / "attempts" / attempt / name

    retained("trace", "device.trace.json").unlink()
    driver.calls.clear()
    controller.run_stages(controller.Receipts(tmp_path, manifest), driver)
    assert driver.calls == ["trace", "fixed", "pair1", "pair2", "pair3"]
    changed = retained("pair2", "device/system-end.json")
    changed.write_bytes(changed.read_bytes() + b"\n")
    driver.calls.clear()
    controller.run_stages(controller.Receipts(tmp_path, manifest), driver)
    assert driver.calls == ["pair2", "pair3"]
    old_payload = retained("fixed", "payload.json").read_bytes()
    receipt = controller.read(tmp_path / "fixed.receipt.json")
    receipt["depends"]["trace"] = "moved dependency"
    controller.write(tmp_path / "fixed.receipt.json", receipt)
    driver.calls.clear()
    resumed = controller.Receipts(tmp_path, manifest)
    controller.run_stages(resumed, driver)
    assert retained("fixed", "payload.json").read_bytes() == old_payload
    assert driver.calls == ["fixed", "pair1", "pair2", "pair3"]
    assert len(resumed.attempts()) == 18


def test_checked_process_exit_overrides_passing_flags(tmp_path, monkeypatch):
    from assessment.validation_progress import Progress

    manifest, stages = results()
    args = Namespace(render=tmp_path / "render", output=tmp_path, catalog=tmp_path / "catalog",
                     max_seconds=60, max_extra_bytes=1 << 30)
    runner = controller.Workstation(args, {"mount": lambda *args: []}, tmp_path, manifest, tmp_path,
                                    Progress(tmp_path, 60, {}), time.monotonic(), {})
    commands = []

    def process(argv, **_):
        commands.append(argv)
        assert "--immutable-source" in argv
        directory = Path(argv[argv.index("--cidfile") + 1]).parent
        controller.write(directory / "result.json", stages["checks"])
        return subprocess.CompletedProcess(argv, 139)

    monkeypatch.setattr(controller, "require_idle", lambda *_: None)
    monkeypatch.setattr(subprocess, "run", process)
    receipt = controller.Receipts(tmp_path, manifest)
    controller.run_stages(receipt, runner)
    assert len(commands) == 1 and receipt.stages["checks"]["grammar"]
    verdict = controller.capture_report(tmp_path, manifest, receipt.stages, receipt.attempts())
    assert controller.review(tmp_path / "review.zip") == verdict
    assert verdict["criteria"]["SC-002"] == {"status": "failed", "reason": "checks exited 139"}


def test_timeout_reason_and_missing_trace_retry_without_repeating_checks(tmp_path):
    manifest, stages = results()
    valid = deepcopy(stages)
    driver = SimulatedDriver(stages)
    stages["trace"] = {"identity": stages["checks"]["identity"], "reference": stages["trace"]["reference"]}
    first = controller.Receipts(tmp_path, manifest)
    controller.run_stages(first, driver)
    assert first.stages["trace"]["incomplete"].startswith("trace evidence unavailable")
    assert "fixed" not in first.stages
    stages["trace"] = valid["trace"]
    stages["fixed"] = {"incomplete": "fixed exceeded its diagnostic time allowance"}
    second = controller.Receipts(tmp_path, manifest)
    controller.run_stages(second, driver)
    assert second.stages["fixed"] == stages["fixed"]
    assert validation.decision(second.stages, manifest)["criteria"]["SC-004"]["reason"] == stages["fixed"]["incomplete"]
    stages["fixed"] = {"failure": "timed outputs differed"}
    third = controller.Receipts(tmp_path, manifest)
    controller.run_stages(third, driver)
    driver.calls.clear()
    controller.run_stages(controller.Receipts(tmp_path, manifest), driver)
    assert driver.calls == []
    assert validation.decision(third.stages, manifest)["criteria"]["SC-004"]["status"] == "failed"


def test_closed_wal_pin_prepares_from_read_only_source_without_sidecars(catalog, tmp_path, monkeypatch):
    import torch

    from assessment.replay_sampler import prepare
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 257)})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=953) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    paths = {path.name: file_digest(path) for path in state.iterdir() if path.is_file()}
    assert "archive.sqlite-wal" not in paths and "archive.sqlite-shm" not in paths
    assert (state / "archive.sqlite").read_bytes()[18:20] == b"\x02\x02"
    connect = sqlite3.connect
    immutable = []

    def trace(database, *args, **kwargs):
        if str(database).startswith("file:") and "archive.sqlite" in database:
            immutable.append(database)
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", trace)
    state.chmod(0o555)
    try:
        _, cases, identity = prepare(state, root, torch.device("cpu"), immutable=True)
        assert len(cases) == 8 and identity["publication"]["generation"] == 1
        assert len(immutable) == 2 and all("mode=ro&immutable=1" in uri for uri in immutable)
        assert {path.name: file_digest(path) for path in state.iterdir() if path.is_file()} == paths
    finally:
        state.chmod(0o755)
    (state / "archive.sqlite-wal").write_bytes(b"outstanding frames")
    with pytest.raises(ValueError, match="nonempty SQLite WAL"):
        prepare(state, root, torch.device("cpu"), immutable=True)


def simulated_shell():
    """Run the real command while substituting Podman and the selected device in this process."""
    import runpy
    from types import SimpleNamespace

    output = Path(sys.argv[sys.argv.index("--output") + 1])
    log = Path(os.environ["SPEC005_SIM_LOG"])

    def note(stage):
        with log.open("a") as stream:
            stream.write(stage + "\n")

    def run_live(options, report, pin, catalog, private, kinds, *, expected_save, before_launch):
        before_launch()
        name = report.parent.name.split("-", 1)[0]
        note(f"{name} {options.writer_backend}")
        if os.environ.get("SPEC005_SIM_INTERRUPT") == f"{name} {options.writer_backend}":
            raise KeyboardInterrupt
        manifest = controller.read(output / "manifest.json")
        _, stages = results(manifest=manifest)
        trial = stages[name][options.writer_backend]
        persist_arm(report, trial, options.writer_backend)

    impl = runpy.run_path(str(controller.REPO / "scripts/profile-hip.py"))
    impl["run_live"] = run_live
    controller.runpy = SimpleNamespace(run_path=lambda _: impl)
    controller.device_available = lambda _: True
    controller.checked_out_revision = lambda _: REVISION
    controller.pinned_checkout = lambda *_: controller.REPO
    controller.time = SimpleNamespace(**(vars(time) | {"sleep": lambda _: None}))

    def image(*_):
        if os.environ.get("SPEC005_SIM_INTERRUPT") == "image":
            raise KeyboardInterrupt
        return fixture_manifest()["image"]

    controller.installed_build = image
    check_output, run, read_text = subprocess.check_output, subprocess.run, Path.read_text

    def query(argv, *args, **kwargs):
        if argv[:3] == ["podman", "ps", "-q"]:
            return ""
        if argv[:3] == ["podman", "--runtime=crun", "run"]:
            assert ":/source:ro" in " ".join(argv)
            return json.dumps(fixture_manifest()["device"])
        return check_output(argv, *args, **kwargs)

    def process(argv, *args, **kwargs):
        if argv[:3] == ["podman", "container", "exists"]:
            return subprocess.CompletedProcess(argv, 0 if os.environ.get("SPEC005_SIM_CID_PENDING") else 1)
        if argv[:3] == ["podman", "--runtime=crun", "run"]:
            stage = argv[argv.index("assessment.replay_sampler") + 1]
            directory = Path(argv[argv.index("--cidfile") + 1]).parent
            assert "--immutable-source" in argv and ":/source:ro" in " ".join(argv)
            note(stage)
            manifest = controller.read(output / "manifest.json")
            _, evidence = results(manifest=manifest, directory=directory if stage == "trace" else None)
            controller.write(directory / "result.json", evidence[stage])
            return subprocess.CompletedProcess(argv, 0)
        return run(argv, *args, **kwargs)

    def read_sysfs(path, *args, **kwargs):
        if path.name == "gpu_busy_percent" and path.is_relative_to("/sys/class/drm"):
            return os.environ.get("SPEC005_SIM_GPU_BUSY", "0")
        return read_text(path, *args, **kwargs)

    subprocess.check_output, subprocess.run, Path.read_text = query, process, read_sysfs
    return controller.main(sys.argv[2:])


@pytest.fixture
def shell_trial(catalog, tmp_path):
    import shlex
    from oeis_learn.run import Run

    catalog_dir = catalog({"A000004": [(n, 0) for n in range(24)]})
    state, live, origin, output = (tmp_path / name for name in ("state", "live", "origin", "output"))
    with Run(catalog_dir, state, "cpu", seed=953, **WORKLOAD) as run:
        run.submit(run.page()[0], "(program (return (int 0)))")
        run.drain()
    live.mkdir(exist_ok=True)
    origin.mkdir()
    (live / "lineage.sqlite").write_bytes(b"stopped lineage")
    cache = tmp_path / "tested.sqlite"
    cache.write_bytes(b"tested seed")
    harness = tmp_path / "simulator.py"
    harness.write_text(f"""import runpy
import sys
task = runpy.run_path({str(Path(__file__))!r})
sys.exit(task["simulated_shell"]())
""")
    launcher = tmp_path / "python3"
    launcher.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(harness))} \"$@\"\n")
    launcher.chmod(0o755)
    root = controller.REPO
    log = tmp_path / "launched.txt"
    environment = os.environ | dict(
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"], PYTHONPATH=os.pathsep.join(map(str, (root / "src", root))),
        OEIS_HISTORY_DIR=str(live), OEIS_CONVERSION_HISTORY=str(origin), OEIS_TESTED_SEED=str(cache), SPEC005_SIM_LOG=str(log))
    script = root / "scripts/validate-005-hip.sh"

    def launch(*, source=state, report=output, code=0, **env):
        command = ["bash", str(script), "--source", str(source), "--catalog", str(catalog_dir),
                   "--output", str(report), "--render", "/dev/dri/renderD128", "--warmup-seconds", "3",
                   "--system-seconds", "10", "--max-seconds", "60"]
        proc = subprocess.run(command, cwd=root, env=environment | env, text=True, capture_output=True, timeout=60)
        assert proc.returncode == code, proc.stdout + proc.stderr
        return controller.read(report / "result.json")

    return Namespace(launch=launch, state=state, live=live, origin=origin, cache=cache, output=output,
                     log=log, catalog=catalog_dir)


def test_real_shell_controller_retries_idle_and_setup_then_resumes(shell_trial, tmp_path):
    trial = shell_trial
    launch, output = trial.launch, trial.output
    source_before = controller.state_seal(trial.state)
    history_before = controller.history_seal(trial.live)
    assert "is busy" in launch(code=1, SPEC005_SIM_GPU_BUSY="39")["problem"]
    assert not trial.log.exists()
    pending = output / "attempts/pair1-outstanding/reference/private/trainer.cid"
    pending.parent.mkdir(parents=True)
    pending.write_text("orphaned-validation-container")
    assert "cleanup unresolved" in launch(code=1, SPEC005_SIM_CID_PENDING="1")["problem"]
    assert pending.exists() and not trial.log.exists()
    halted = launch(code=130, SPEC005_SIM_INTERRUPT="image")
    assert halted["problem"] == "interrupted" and halted["input_recheck"] is True
    assert not pending.exists()
    trial.cache.write_bytes(b"cache changed after interrupted setup")
    assert "cache" in launch(code=1)["problem"]
    assert not trial.log.exists()
    trial.cache.write_bytes(b"tested seed")
    assert launch(code=130, SPEC005_SIM_INTERRUPT="pair2 device")["problem"] == "interrupted"
    verified = launch()
    assert verified["decision"] == "recommend-device"
    assert controller.review(output) == verified
    calls = trial.log.read_text().splitlines()
    assert calls == ["checks", "compiler", "trace", "fixed", "pair1 reference", "pair1 device",
                     "pair2 device", "pair2 device", "pair2 reference", "pair3 reference", "pair3 device"]
    assert launch() == verified and trial.log.read_text().splitlines() == calls
    original = file_digest(output / "review.zip")
    trial.cache.write_bytes(b"changed cache bytes")
    launch(code=1)
    incomplete = sorted(output.glob("resume-incomplete-*"))[-1]
    assert "cache" in controller.review(incomplete)["problem"]
    assert file_digest(output / "review.zip") == original
    trial.cache.write_bytes(b"tested seed")
    other = shutil.copytree(trial.live, tmp_path / "other-live")
    launch(code=1, OEIS_HISTORY_DIR=str(other))
    incomplete = sorted(output.glob("resume-incomplete-*"))
    assert len(incomplete) == 2
    assert all("history" in controller.review(path)["problem"] for path in incomplete)
    assert file_digest(output / "review.zip") == original
    assert launch() == verified
    assert controller.state_seal(trial.state) == source_before
    assert controller.history_seal(trial.live) == history_before
    assert trial.log.read_text().splitlines() == calls


def test_real_shell_rejects_malformed_sqlite_and_unverified_legacy_settings(shell_trial, tmp_path):
    bad = tmp_path / "damaged"
    bad.mkdir()
    (bad / "writer.lock").touch()
    (bad / "archive.sqlite").write_bytes(b"this is not a database")
    error = shell_trial.launch(source=bad, report=tmp_path / "bad-review", code=1)
    assert "cannot read the stopped SQLite publication" in error["problem"]
    assert error["measurement_status"] == "incomplete"
    legacy = shutil.copytree(shell_trial.state, tmp_path / "legacy")
    db = sqlite3.connect(legacy / "archive.sqlite")
    with db:
        db.execute("UPDATE generations SET summary=json_remove(summary,'$.solver_fit_seconds')")
    db.close()
    error = shell_trial.launch(source=legacy, report=tmp_path / "legacy-review", code=1)
    assert "lacks verified workload settings (solver_fit_seconds)" in error["problem"]
    assert error["input_recheck"] is True and not shell_trial.log.exists()


def test_review_recomputes_attempt_counts_from_archive_contents(tmp_path):
    manifest, stages = results()
    driver = SimulatedDriver(stages)
    journal = controller.Receipts(tmp_path, manifest)
    controller.run_stages(journal, driver)
    stages.update(journal.stages)
    verdict = controller.capture_report(tmp_path, manifest, stages, journal.attempts())
    assert verdict["decision"] == "recommend-device"
    with zipfile.ZipFile(tmp_path / "review.zip") as archive:
        copies = {name: json.loads(archive.read(name)) for name in controller.REVIEW_FILES}
    copies["result.json"]["attempts"] -= 1
    with zipfile.ZipFile(tmp_path / "edited.zip", "w") as archive:
        for name, data in copies.items():
            archive.writestr(name, json.dumps(data))
    with pytest.raises(ValueError, match="attempt counts"):
        controller.review(tmp_path / "edited.zip")
