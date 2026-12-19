from argparse import Namespace
from copy import deepcopy
from pathlib import Path
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile

import pytest

from assessment import sampler_validation as validation, sampler_workstation as workstation
from assessment.sampler_files import file_digest
from oeis_learn.writer import VOCAB
from scripts import validate_005_hip as controller


PIN = "11" * 32
FINAL = "22" * 32
REVISION = "a" * 40
CATALOG = "catalog-fixture"
WORKLOAD = dict(fast_workers=2, solver_workers=16, check_workers=12, solver_fit_seconds=30.0,
                proposal_batch_size=64, training_batch_size=32, archive_transfer=True, cross_target_matching=True)
POLICIES = dict(discovery_policy="trial", qualification_policy="oeis-indexed-prefix/v2", independent_draw_rate=1.0,
                random_proposal_policy="observe",
                trial_allocations=dict(stateful_edit_share=0.125, stateful_training_share=0.25, reserved_recipient_slots=2))


def fixture_manifest():
    return dict(format=5, revision=REVISION, image="sha256:" + "33" * 32,
                publication=dict(generation=2, digest=PIN, status=dict(
                    run_id="same-save", catalog_revision=CATALOG, source_revision="archived-code", model_version=4,
                    compact_weights_sha256=validation.digest("weights"), save_generation=2, **WORKLOAD)),
                settings=dict(warmup_seconds=3, system_seconds=10, workload=WORKLOAD,
                              source_files={}, catalog_files={}, inputs={"visible_index": {"policy": "absent"}}),
                device=dict(torch="PyTorch", rocm="ROCm", vocabulary=VOCAB, discovery=POLICIES),
                fixed_pairs=5, discovery_pairs=3, timing_variant="compiled")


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
        coordinator_timing={"session_start_ns": 17, "monotonic_ns": 17 + int(seconds * 1e9), "full_gc": {"collections": 0},
                            "phase_ns": {"sample": [submissions * 500000, 0]}},
        decoded_tokens=submissions * 6, worker_failures=failures,
        source_errors=0, last_source_error=None,
        last_worker_failure=dict(cause="solver_wall_timeout", cursor=17) if failures else None,
        worker_failure_causes={"solver_wall_timeout": failures},
        model_writer={"variant": None, "fallbacks": 0, "fallback_causes": {}, "last_fallback": None, "requested": mode,
                      "used": mode if submissions else None, "batches": {mode: submissions} if submissions else {}},
        discovery_policy=POLICIES["discovery_policy"], qualification_policy=POLICIES["qualification_policy"],
        independent_draw_rate=POLICIES["independent_draw_rate"], recovery_seconds={"total": 1.5, "read_bundle": 0.5},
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
        row["settings_history"] = [dict(from_generation=opening["save_generation"], settings={
            **{key: opening[key] for key in WORKLOAD},
            **{key: item for key, item in POLICIES.items() if key != "qualification_policy"}})]
    bundle["file"] = f"generation-{after['save_generation']:08d}.pt"
    shutdown = dict(exit_code=0, cleanup_complete=True, stop_requested=True, stop_to_exit_seconds=1.25)
    durations = dict(before_status_seconds=0.45, after_status_seconds=0.5, recovery_seconds=first["recovery_seconds"],
                     bundle_verification_seconds=0.12, final_drain_seconds=0.2, final_publication_seconds=0.7,
                     stop_to_exit_seconds=1.25, reopen_seconds=0.25)
    return dict(opening=opening, first=first, start=start, end=end, after=after,
                clean=True, reopened=True, bundle=bundle, shutdown=shutdown, durations=durations,
                reopen_receipt=dict(generation=after["save_generation"], checkpoint_digest=FINAL,
                                    model_version=after["model_version"], elapsed_seconds=0.25,
                                    workload={key: opening[key] for key in WORKLOAD}, backend=mode, variant=None,
                                    visible_index={"revision": opening["catalog_revision"]}),
                publication_outcome=dict(complete=True, opening_generation=opening["save_generation"],
                                         measured_end_generation=end["save_generation"],
                                         ending_generation=after["save_generation"], ending_checkpoint=FINAL, bundle=bundle),
                visible_index={"copy": "absent", "recovery": "built"},
                lifecycle=[{"phase": "ordinary system measurements start", "monotonic_ns": 110},
                           {"phase": "save and stop copied learner", "monotonic_ns": 180}],
                pauses=[{"reasons": ["publications"], "seconds": 2}])


def trace_events(mode, widths, *, hidden=0, reference_extra=False):
    def event(name, time_us, duration=0.1, category="user_annotation", **data):
        return dict(name=name, ts=time_us, dur=duration, ph="X", cat=category, pid=4, tid=1, args=data)

    steps = len(widths)
    trace = [event("oeis.sample", 0, 40 * steps + 10), event("oeis.prefill", 0, 3)]
    for i, width in enumerate(widths):
        at = 40 * i + 5
        if i == 0 or width != widths[i - 1]:
            trace.append(event(f"oeis.decode_live.{width}", at - 1))
        if mode == "reference":
            trace.extend([event("oeis.decode_mask_upload", at, 1),
                          event("hipMemcpyAsync", at + 0.1, category="cuda_runtime", correlation=500 + i),
                          event("Memcpy HtoD", at + 0.5, category="gpu_memcpy", correlation=500 + i, bytes=width * 37)])
        trace.extend([event("hipLaunchKernel", at + 1, category="cuda_runtime", correlation=i + 1),
                      event("gpu_kernel", at + 1.5, category="kernel", correlation=i + 1),
                      event("oeis.decode_choice", at + 2)])
        body_waits = hidden if mode == "device" else int(reference_extra)
        for j in range(int(body_waits)):
            trace.extend([event("hipLaunchKernel", at + 3 + 2 * j, category="cuda_runtime"),
                          event("hipStreamSynchronize", at + 4 + 2 * j, category="cuda_runtime")])
        if mode == "reference" or (i + 1) % 4 == 0 or i + 1 == steps:
            packet = width * (8 if mode == "reference" else 16)
            trace.extend([event("oeis.decode_boundary", at + 27, 4),
                          event("hipMemcpyAsync", at + 27.5, category="cuda_runtime", correlation=1000 + i),
                          event("Memcpy DtoH", at + 28, category="gpu_memcpy", correlation=1000 + i, bytes=packet),
                          event("hipStreamSynchronize", at + 29, category="cuda_runtime")])
    if mode == "device":
        at = 40 * steps + 1
        trace.extend([event("oeis.decode_final_history", at, 5),
                      event("hipMemcpyAsync", at + 1, category="cuda_runtime", correlation=2000),
                      event("Memcpy DtoH", at + 3, category="gpu_memcpy", correlation=2000, bytes=widths[0] * steps * 8)])
    return trace


def simulated_trace(mode, draw, *, directory=None, hidden=0, reference_extra=False, suffix="", variant="compiled"):
    control = mode == "device" and variant.startswith("rust-")
    path = "reference" if control else mode
    events = trace_events(path, draw["choice_widths"], hidden=hidden, reference_extra=reference_extra)
    if mode == "device":
        def add(name, ts, cat, **args):
            events.append(dict(name=name, ts=ts, dur=.2, ph="X", cat=cat, pid=4, tid=1, args=args))

        for i in range(draw["steps"]):
            at = 40 * i + 5
            if not control:
                add("oeis.grammar_mask", at + .9, "user_annotation")
                add("oeis.grammar_step", at + 5, "user_annotation")
                add("hipLaunchKernel", at + 5.1, "cuda_runtime", correlation=4000+i)
                add("advance", at + 5.5, "kernel", correlation=4000+i)
            if i and variant.endswith("-graph"):
                for j in range(2):
                    add("hipGraphLaunch", at + 10 + j, "cuda_runtime", correlation=5000+2*i+j)
    data = json.dumps(dict(traceEvents=events)).encode()
    if directory:
        (directory / f"{mode}{suffix}.trace.json").write_bytes(data)
    return validation.summarize_trace(events) | dict(
        steps=draw["steps"], tokens=draw["tokens"], program_sha256=draw["program_sha256"],
        warmup=dict(backend=mode, fallback=None, **{key: draw[key] for key in ("steps", "tokens", "program_sha256")}),
        scheduled_max_group=4 if path == "device" else 1,
        scheduled_completion_waits=(draw["steps"] + 3) // 4 if path == "device" else draw["steps"],
        trace_sha256=controller.hashlib.sha256(data).hexdigest(), peak_extra_allocated_bytes=2048,
        grammar_storage_bytes=128 if path == "device" else 0,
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
                    attention_sha256=validation.digest([index, "attention"]),
                    next_draw=10, middle_survivor_steps=int(tail),
                    choice_widths=[len(panel["budgets"])] * 4 + ([1] if tail else []))
        draws.append({key: panel[key] for key in validation.CASE_FIELDS} | dict(
            arms=dict(reference=work, repeat=deepcopy(work), device=dict(work, backend="device"))))
    by_budget = {str(i): 4 for i in range(4, 129)}
    by_budget.update({"4": 8, "128": 132})
    checked = sum(by_budget.values())
    grammar = dict(budgets=list(range(4, 129)), tokens=VOCAB[2:], advanced=VOCAB[2:],
                   prefixes=checked, prefixes_by_budget=by_budget, probabilities_checked=37 * checked,
                   exact_four=True, exact_128=True, rejections=dict.fromkeys((name for name, *_ in validation.FORBIDDEN), 1))
    grammar["families"] = {token: dict(allowed=checked, advanced=1) for token in VOCAB[2:]}
    grammar["families"]["body"]["advanced"] += checked - len(grammar["families"])
    mask = [word in {"index", "zero", "one", "new_slot"} for word in VOCAB]
    one = VOCAB.index("one")
    after = mask.copy()
    after[one] = False
    def probabilities(allowed):
        weights = [math.exp(i) if keep else 0 for i, keep in enumerate(allowed)]
        return [w / sum(weights) for w in weights]

    omitted = dict(phase="mask", model=identity, prefix=[VOCAB.index("body"), VOCAB.index("return")], budget=4,
                   remaining=2, rng_state=["frozen"], scores=list(range(37)), omitted_token=one, expected=mask,
                   actual=after, selected=VOCAB.index("index"), expected_probabilities=probabilities(mask),
                   actual_probabilities=probabilities(after))
    state = {key: validation.digest(key) for key in validation.RUN_DIGESTS} | dict(
        optimizer_steps=4, released_pages=1, decoded_tokens=300, decoder_steps=10, next_torch_draw=11, version=4)
    updated = dict(state, version=5, optimizer_steps=5, optimizer_sha256=validation.digest("updated"),
                   weights_sha256=validation.digest("updated weights"), released_pages=2, decoded_tokens=575, decoder_steps=30)

    def recorded(start, version):
        pages = [[[entry, validation.digest(entry), validation.digest([entry, version]), version]
                  for entry in entries[i:i + 8]] for i in range(start, start + 64, 8)]
        return dict(backend="reference", rows=64, tokens=275, steps=20, pages=pages,
                    inputs_sha256=validation.digest([start, "input"]), work_sha256=validation.digest([start, "decoded"]))

    first_decode, fresh_decode = recorded(0, 4), recorded(64, 5)
    restart = {key: validation.digest(key) for key in (
        "first_page_sha256", "buffered_sha256", "evidence_sha256", "ordered_proposals_sha256")} | dict(
        seed=953, initial=state, at_save=updated,
        end=dict(updated, decoded_tokens=850, decoder_steps=50, released_pages=17),
        first_decode=first_decode, fresh_decode=fresh_decode, buffered_version=4, fresh_version=5,
        first_pages=first_decode["pages"][:1], buffered_pages=first_decode["pages"][1:], fresh_pages=fresh_decode["pages"],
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


def fixed_arm(checks, mode, *, control=False):
    rust = mode == "reference" or control
    sections, cases = {}, []
    for control in checks["draw_receipts"]:
        draw = control["arms"][mode]
        case = {key: control[key] for key in validation.CASE_FIELDS} | {
            key: draw[key] for key in ("tokens", "steps", "program_sha256", "start_rng_sha256")}
        case.update(backend=mode, elapsed_ns=20000 if mode == "reference" else 18000,
                    waits=draw["steps"] if rust else 1, max_group=1 if rust else 4)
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
    variant = manifest["timing_variant"]
    checks = check_inputs(manifest)
    manifest["fixed_replay"] = checks["identity"]
    draws = checks["draw_receipts"]
    ordinary = [{mode: simulated_trace(mode, case["arms"][mode], directory=directory, variant=variant, suffix=f".ordinary-{i}" if i else "")
                 for mode in validation.MODES} for i, case in enumerate(draws[:4])]
    tail = {mode: simulated_trace(mode, draws[-1]["arms"][mode], directory=directory, variant=variant, suffix=".tail")
            for mode in validation.MODES}
    trace = dict(identity=checks["identity"], ordinary=ordinary, tail=tail)
    inputs = {key: manifest["settings"][key] for key in ("source_files", "catalog_files", "inputs")}
    stages = dict(input_recheck=True, closing_inputs_sha256=controller.fingerprint(inputs),
                  checks=checks, trace=trace,
                  fixed=dict(identity=checks["identity"], warmup_ns=100, timed_captures=0, pairs=[
                      dict(order=validation.alternating(i), **{mode: fixed_arm(checks, mode, control=variant.startswith("rust-")) for mode in validation.MODES})
                      for i in range(1, 6)]))
    for index, (r, c) in enumerate(zip(reference, candidate, strict=True), 1):
        options = dict(publication=manifest["publication"], warmup=manifest["settings"]["warmup_seconds"],
                       time_measured=manifest["settings"]["system_seconds"])
        pair = dict(order=validation.alternating(index), reference=arm(r, "reference", **options), device=arm(c, "device", **options))
        policy = manifest["settings"]["inputs"]["visible_index"]["policy"]
        for mode in validation.MODES:
            pair[mode]["visible_index"] = {"copy": policy, "recovery": "reused" if policy == "copied" else "built"}
        stages[f"pair{index}"] = pair
    add_execution(stages, variant)
    return manifest, stages


def add_execution(stages, name):
    graph = name.endswith("-graph")
    fused = name == "triton-fused-graph"
    grammar = {"compiled": "tensor", "rust-expanded-graph": "rust", "triton-fused-graph": "triton"}[name]
    if graph:
        resume = stages["checks"]["resume_receipts"]
        both = resume["device-uninterrupted"] = deepcopy(resume["uninterrupted"])
        both["first_decode"]["backend"] = both["fresh_decode"]["backend"] = "device"
    for stage in ("checks", "trace", "fixed"):
        if stage == "trace":
            calls = [row["device"]["steps"] for _, row in validation.trace_panels(stages[stage])] * 2
        else:
            calls = [c["steps"] for c in stages["fixed"]["pairs"][0]["device"]["cases"]] * 6
        stages[stage].update(variant=name, runtime=dict(
            variant=name, grammar_backend=grammar, index_uploads=1, captures=int(graph),
            bias_builds=len(calls) if graph else 0, fused_choices=sum(calls) if fused else 0,
            graph_replays=2 * (sum(calls) - len(calls)) if graph else 0,
        ))
    for i in range(1, 4):
        row = stages[f"pair{i}"]["device"]
        row["reopen_receipt"]["variant"] = name
        for k, key in enumerate(("first", "start", "end", "after")):
            row[key]["model_writer"].update(variant=name, grammar_backend=grammar, graph_replays=k if graph else 0,
                                             bias_builds=k if graph else 0, fused_choices=k if fused else 0)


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
    metrics = validation.discovery_arm(trial, fixture_manifest(), "reference")
    assert metrics["active_seconds"] == 10 and metrics["save_stalls"] == 0.5
    assert metrics["lifecycle_seconds"] == trial["durations"]
    assert metrics["lifecycle_seconds"]["after_status_seconds"] == 0.5
    assert metrics["lifecycle_seconds"]["final_publication_seconds"] == 0.7
    assert metrics["lifecycle_seconds"]["final_drain_seconds"] == 0.2
    assert metrics["lifecycle_seconds"]["reopen_seconds"] == 0.25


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
                                   "other-pin", "other-workers", "short-window", "no-sample", "wrong-reopen",
                                   "reopen-defaults", "policy", "warmup-session", "silent-reference", "clock-backward",
                                   "source-read", "timeout-count", "fallback-count", "fallback-reason", "settings-period"))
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
        candidate["after"]["model_writer"]["fallback_causes"] = {"unsafe-token": 1}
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
    if fault == "reopen-defaults":
        candidate["reopen_receipt"]["workload"] = dict(WORKLOAD, fast_workers=1, archive_transfer=False)
    if fault == "policy":
        for name in ("first", "start", "end", "after"):
            candidate[name]["qualification_policy"] = "unverified-policy"
    if fault == "warmup-session":
        candidate["first"]["coordinator_timing"]["session_start_ns"] = 16
    if fault == "silent-reference":
        for name in ("start", "end", "after"):
            candidate[name]["model_writer"]["batches"]["reference"] = 1
    if fault == "clock-backward":
        candidate["after"]["coordinator_timing"]["monotonic_ns"] = candidate["start"]["coordinator_timing"]["monotonic_ns"]
    if fault == "source-read":
        candidate["after"].update(source_errors=1, last_source_error="A000004: truncated source")
    if fault == "timeout-count":
        candidate["after"]["worker_failure_causes"]["solver_wall_timeout"] = 1
        candidate["after"]["last_worker_failure"] = dict(cause="solver_wall_timeout", cursor=17)
    if fault == "fallback-count":
        candidate["after"]["model_writer"]["fallback_causes"] = {"illegal transition": 1}
    if fault == "fallback-reason":
        candidate["after"]["model_writer"]["last_fallback"] = "illegal transition"
    if fault == "settings-period":
        for name in ("first", "start", "end", "after"):
            candidate[name]["settings_history"][0]["from_generation"] += 1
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
        for index, panel in enumerate(stages["trace"]["ordinary"]):
            for mode in validation.MODES:
                draw = checks["draw_receipts"][index]["arms"][mode]
                panel[mode] = simulated_trace(mode, draw, hidden=1, reference_extra=True)
            assert panel["device"]["scheduled_max_group"] == 4 and panel["device"]["max_group"] == 1
    verdict = controller.capture_report(tmp_path, manifest, stages, [])
    assert controller.review(tmp_path / "review.zip") == verdict
    assert verdict["decision"] == "keep-reference" and verdict["criteria"][criterion]["status"] != "passed"


@pytest.mark.parametrize("fault", ["short-budget", "all-legal", "zero-probabilities", "empty-probabilities"])
def test_grammar_verdict_requires_actual_directed_coverage_and_probabilities(fault):
    manifest, stages = results()
    checks = stages["checks"]
    grammar, omission = checks["grammar_detail"], checks["expected_missing_choice"]
    if fault == "short-budget":
        grammar["prefixes_by_budget"]["128"] = 4
        grammar["prefixes"] -= 128
        grammar["probabilities_checked"] = 37 * grammar["prefixes"]
        grammar["families"]["body"]["advanced"] -= 128
    elif fault == "all-legal":
        omission["expected"] = [True] * 37
        omission["actual"] = omission["expected"].copy()
        omission["actual"][omission["omitted_token"]] = False
    else:
        omission["actual_probabilities"] = [] if fault == "empty-probabilities" else [0.0] * 37
    assert validation.decision(stages, manifest)["criteria"]["SC-001"]["status"] == "failed"


@pytest.mark.parametrize("fault", ["regrouped", "unchanged-weights", "lost-release", "wrong-final-version"])
def test_equal_restart_controls_can_still_lose_or_regroup_work(fault):
    manifest, stages = results()
    for receipt in stages["checks"]["resume_receipts"].values():
        if fault == "regrouped":
            pages = receipt["fresh_pages"]
            # Break aliasing in this fixture so only the observed release is altered.
            receipt["fresh_pages"] = [pages[0] + pages[1], *pages[2:]]
        elif fault == "unchanged-weights":
            receipt["at_save"]["weights_sha256"] = receipt["initial"]["weights_sha256"]
        elif fault == "lost-release":
            receipt["fresh_releases"] = 1
        else:
            receipt["end"]["version"] += 1
    assert validation.decision(stages, manifest)["criteria"]["SC-002"]["status"] == "failed"


def persist_arm(directory, trial, mode):
    directory.mkdir(exist_ok=True)
    for field, name in dict(opening="before", first="first-live", start="system-start", end="system-end", after="after").items():
        row = trial[field]
        controller.write(directory / f"{name}.json", {"progress": row} if field in ("first", "start", "end") else row)
    for field, name in dict(publication_outcome="ordinary-outcome", reopen_receipt="reopen",
                            visible_index="visible-index", pauses="pauses", shutdown="shutdown").items():
        controller.write(directory / f"{name}.json", trial[field])
    time = trial["durations"]
    terminal = dict(trial["after"], shutdown_timing=dict(drain_seconds=time["final_drain_seconds"],
                                                         publication_seconds=time["final_publication_seconds"]))
    for name in ("last-live", "terminal-progress"):
        controller.write(directory / f"{name}.json", {"progress": terminal})
    controller.write(directory / "arm-timing.json", {name: time[name] for name in (
        "before_status_seconds", "after_status_seconds", "recovery_seconds", "bundle_verification_seconds")})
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
            variant = value.get("variant", "")
            if "ordinary" in value:
                for index, case in enumerate(cases[:4]):
                    for mode in validation.MODES:
                        simulated_trace(mode, case["arms"][mode], directory=directory, variant=variant, suffix=f".ordinary-{index}" if index else "")
                for mode in validation.MODES:
                    simulated_trace(mode, cases[-1]["arms"][mode], directory=directory, variant=variant, suffix=".tail")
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
    manifest, stages = results()
    process_calls = []
    interrupted = True

    def run_live(report, supplied_pin, private, argv, *, manifest, histories, mode, before_launch):
        before_launch()
        assert manifest["publication"]["digest"] == PIN
        assert supplied_pin == tmp_path / "pin" and private == report.parent / "private"
        process_calls.append((mode, private))
        row = deepcopy(stages["pair1"][mode])
        if interrupted and mode == "reference":
            row["after"]["worker_failures"] = row["after"]["worker_failure_causes"]["solver_wall_timeout"] = 1
        elif interrupted and mode == "device":
            assert (report.parent / "reference/arm.json").is_file()
            raise KeyboardInterrupt
        persist_arm(report, row, mode)

    args = Namespace(output=tmp_path, catalog=tmp_path / "catalog", render=tmp_path / "renderD128", max_seconds=60,
                     max_extra_bytes=1 << 30, warmup_seconds=3, system_seconds=10)
    progress = controller.ValidationProgress(tmp_path, 60, args.max_extra_bytes)
    runner = controller.Workstation(args, tmp_path, manifest, tmp_path / "pin", progress, time.monotonic(), {})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(controller, "require_idle", lambda *_: None)
        patch.setattr(workstation, "run_live", run_live)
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


@pytest.mark.parametrize("fault", ["timeout", "fallback", "fallback-reason"])
def test_interrupted_arm_retains_counters_from_the_last_trainer_log(tmp_path, fault):
    manifest, stages = results()
    report = tmp_path / "attempts" / "pair1-incomplete" / "device"
    report.mkdir(parents=True)
    opening, first = (stages["pair1"]["device"][phase] for phase in ("opening", "first"))
    bad = endpoint(5, 3, "device", failures=int(fault == "timeout"))
    if fault == "fallback":
        bad["model_writer"].update(fallbacks=1, fallback_causes={"invalid draw": 1})
    if fault == "fallback-reason":
        bad["model_writer"]["last_fallback"] = "invalid draw"
    controller.write(report / "before.json", opening)
    controller.write(report / "first-live.json", {"progress": first})
    controller.write(report.parent / "attempt.json", dict(stage="pair1", attempt=report.parent.name, status="interrupted",
                                                          started_ns=0, manifest=controller.manifest_key(manifest)))
    (report / "trainer.log").write_text("".join(
        f"2026-12-20T10:00:0{i}Z " + json.dumps(dict(row, active_workers={})) + "\n"
        for i, row in enumerate((first, bad))))
    controller.write(report / "shutdown.json", dict(exit_code=0, cleanup_complete=True))
    workstation.retain_trainer_progress(report)
    interrupted = controller.retain_arm(report, "device", KeyboardInterrupt())
    assert "end" not in interrupted["endpoints"] and "after" not in interrupted["endpoints"]
    assert interrupted["endpoints"]["last_observed"]["elapsed_seconds"] == 3
    journal = controller.Receipts(tmp_path, manifest)
    controller.run_stages(journal, SimulatedDriver(stages))
    stages.update(journal.stages)
    verdict = controller.capture_report(tmp_path, manifest, stages, journal.attempts())
    assert verdict["decision"] == "keep-reference" and verdict["criteria"]["SC-005"]["status"] == "failed"
    assert ("new worker failure" if fault == "timeout" else "writer fallback") in verdict["criteria"]["SC-005"]["reason"]
    assert controller.review(tmp_path / "review.zip") == verdict


def test_ending_state_is_unchanged_when_shadow_reopens_with_nondefault_workload(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000004": [(n, 0) for n in range(24)]})
    state = tmp_path / "state"
    workload = dict(WORKLOAD, fast_workers=3, solver_workers=5, check_workers=4, solver_fit_seconds=5.5,
                    proposal_batch_size=16, training_batch_size=16)
    with Run(root, state, "cpu", writer_backend="device", seed=9517, **workload) as run:
        run.save()
    saved = saved_status(state, immutable=True)
    expected = dict(generation=saved["save_generation"], model_version=saved["model_version"],
                    checkpoint_digest=saved["checkpoint_digest"])
    def reopen(shadow):
        shadow.mkdir()
        workstation.snapshot(state, shadow)
        workstation.copy_history(state / "history", shadow / "history")
        monkeypatch.setattr(sys, "argv", ["-c", str(root), str(shadow), "cpu", "device", json.dumps(workload), json.dumps(expected)])
        exec(workstation.REOPEN, {})

    files = {path.name: file_digest(path) for path in state.iterdir() if path.is_file()}
    state.chmod(0o555)
    try:
        reopen(tmp_path / "shadow")
        observed = json.loads(capsys.readouterr().out)
        assert observed["workload"] == workload and observed["backend"] == "device"
        assert observed["visible_index"]["revision"] == saved["catalog_revision"]
        assert {path.name: file_digest(path) for path in state.iterdir() if path.is_file()} == files
    finally:
        state.chmod(0o755)
    (state / "visible-index.sqlite").unlink()
    with pytest.raises(ValueError, match="no matching visible index"):
        reopen(tmp_path / "missing-index")
    assert not (state / "visible-index.sqlite").exists()


@pytest.mark.parametrize("mode", ["reference", "device"])
def test_workstation_arm_uses_terminal_timing_and_copies_managed_history(tmp_path, monkeypatch, mode):
    manifest = dict(fixture_manifest(), timing_variant="triton-fused-graph")
    variant = manifest["timing_variant"] if mode == "device" else None
    trial = arm(140, mode, publication=manifest["publication"])
    for key in ("first", "start", "end", "after"):
        trial[key]["model_writer"]["variant"] = variant
    source = tmp_path / "pin"
    source.mkdir()
    logdir = tmp_path / "report"
    logdir.mkdir()
    history = tmp_path / "history"
    history.mkdir()
    (history / "lineage.sqlite").write_bytes(b"lineage")
    (history / "tested-v2.sqlite").write_bytes(b"starting cache")
    (history / "tested-v2.sqlite-wal").write_bytes(b"starting WAL")
    seed = tmp_path / "tested.sqlite"
    seed.write_bytes(b"explicit seed")
    (source / "archive.sqlite").write_bytes(b"start")
    (source / "generation-00000002.pt").write_bytes(b"start checkpoint")
    final = tmp_path / trial["bundle"]["file"]
    final.write_bytes(b"ending checkpoint")
    trial["after"]["checkpoint_digest"] = file_digest(final)
    saved = {key: value for key, value in trial["after"].items() if key != "coordinator_timing"}
    ending = dict(generation=saved["save_generation"], digest=saved["checkpoint_digest"], status=saved)
    terminal = dict(trial["after"], shutdown_timing=dict(publication_seconds=0.5, drain_seconds=0.25))
    commands = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def state_path(argv):
        mounted = next(arg for arg in argv if arg.endswith(":/state:rw"))
        return Path(mounted.removesuffix(":/state:rw"))

    def checkpoint(state):
        return ending if (state / final.name).exists() else manifest["publication"]

    def write_progress(stream, row):
        stream.write(json.dumps(dict(row, active_workers={})).encode() + b"\n")
        stream.flush()

    class Trainer:
        def __init__(self, argv, *, stdout, **_):
            commands.append(argv)
            state = state_path(argv)
            assert state != source and argv[argv.index("--writer-backend") + 1] == mode
            if variant:
                assert argv[argv.index("--writer-variant") + 1] == variant
            else:
                assert "--writer-variant" not in argv
            assert (state / "history/lineage.sqlite").read_bytes() == b"lineage"
            assert (state / "history/tested-v2.sqlite").read_bytes() == b"explicit seed"
            assert not (state / "history/tested-v2.sqlite-wal").exists()
            Path(argv[argv.index("--cidfile") + 1]).write_text("trainer-test")
            for key in ("first", "start", "end"):
                write_progress(stdout, trial[key])
            self.state, self.stream = state, stdout

        def poll(self):
            return None

        def wait(self, *, timeout):
            shutil.copyfile(final, self.state / final.name)
            (self.state / "visible-index.sqlite").touch()
            write_progress(self.stream, terminal)
            return 0

    def run(argv, **kwargs):
        if argv[:2] == ["podman", "kill"]:
            commands.append(argv)
            return subprocess.CompletedProcess(argv, 0)
        if argv[:3] == ["podman", "container", "exists"]:
            return subprocess.CompletedProcess(argv, 1)
        return real_run(argv, **kwargs)

    def reopen(argv, **_):
        commands.append(argv)
        assert json.loads(argv[-1])["variant"] == variant
        shadow = state_path(argv)
        assert shadow != state_path(commands[0]) and file_digest(shadow / final.name) == ending["digest"]
        assert (shadow / "history/lineage.sqlite").read_bytes() == b"lineage"
        return json.dumps(trial["reopen_receipt"] | json.loads(argv[-1]))

    def popen(argv, **kwargs):
        return Trainer(argv, **kwargs) if argv[0] == "podman" else real_popen(argv, **kwargs)

    monkeypatch.setattr(workstation, "checkpoint", checkpoint)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "check_output", reopen)
    workstation.run_live(logdir, source, tmp_path / "private", ["podman", "run"], manifest=manifest,
                         histories=dict(live=str(history), tested=str(seed)), mode=mode, before_launch=lambda: None)
    after = controller.read(logdir / "after.json")
    assert after["coordinator_timing"] == terminal["coordinator_timing"]
    assert controller.read(logdir / "ordinary-outcome.json")["bundle"]["sha256"] == ending["digest"]
    assert commands[1] == ["podman", "kill", "--signal", "INT", "trainer-test"]
    assert controller.read(logdir / "shutdown.json")["cleanup_complete"]
    assert not list((tmp_path / "private").iterdir()) and (history / "tested-v2.sqlite").read_bytes() == b"starting cache"
    assert (history / "tested-v2.sqlite-wal").read_bytes() == b"starting WAL"


def test_receipts_rehash_traces_and_endpoints_and_bind_dependency_attempts(tmp_path):
    manifest, stages = results()
    driver = SimulatedDriver(stages)
    first = controller.Receipts(tmp_path, manifest)
    controller.run_stages(first, driver)
    assert driver.calls == ["checks", "trace", "fixed", "pair1", "pair2", "pair3"]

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
    assert len(resumed.attempts()) == 17


@pytest.mark.parametrize(("kind", "criterion", "reason"), [
    ("loss", "SC-005", "gain was not positive"),
    ("low-median", "SC-005", "median gain did not exceed"),
    ("draw", "SC-002", "draw disagreement"),
    ("timed", "SC-004", "timed work, RNG or program differs"),
])
def test_replacement_attempts_cannot_erase_a_measured_result(kind, criterion, reason, tmp_path):
    old_rates = (1015, 1017, 1080) if kind == "low-median" else (990, 1070, 1080)
    manifest, losing = results(candidate=old_rates)
    _, winning = results()
    if kind in ("loss", "low-median"):
        invalidated, filename = "trace", "device.trace.json"
    elif kind == "draw":
        losing["checks"].update(draws=False, failure="draw disagreement", failed_check="draws")
        for key in ("resume", "faults"):
            del losing["checks"][key]
        invalidated, filename = "checks", "result.json"
    else:
        losing["fixed"]["pairs"][0]["device"]["cases"][0]["program_sha256"] = "ab" * 32
        invalidated, filename = "trace", "device.trace.json"
    driver = SimulatedDriver(losing)
    first = controller.Receipts(tmp_path, manifest)
    controller.run_stages(first, driver)
    key = controller.read(tmp_path / f"{invalidated}.receipt.json")["attempt"]
    (tmp_path / "attempts" / key / filename).unlink()
    driver.stages = winning
    second = controller.Receipts(tmp_path, manifest)
    controller.run_stages(second, driver)
    assert all(f"pair{i}" in second.stages for i in range(1, 4))
    winning.update(second.stages)
    verdict = controller.capture_report(tmp_path, manifest, winning, second.attempts())
    assert verdict["decision"] == "keep-reference"
    assert verdict["criteria"][criterion]["status"] == "failed"
    assert any(reason in row["reason"] for row in verdict["superseded_failures"])
    if kind == "loss":
        assert verdict["superseded_failures"][0]["gain_percent"] == -1.0
    if kind == "low-median":
        assert verdict["superseded_failures"][0]["median_gain_percent"] == 1.7
    assert controller.review(tmp_path / "review.zip") == verdict


def test_stage_receipt_published_just_before_interruption_can_be_resumed(tmp_path, monkeypatch):
    manifest, stages = results()
    driver = SimulatedDriver(stages)
    write = controller.write

    def interrupt_after_receipt(path, receipt):
        write(path, receipt)
        if path.name == "checks.receipt.json":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(controller, "write", interrupt_after_receipt)
        with pytest.raises(KeyboardInterrupt):
            controller.run_stages(controller.Receipts(tmp_path, manifest), driver)
    journal = controller.Receipts(tmp_path, manifest)
    controller.run_stages(journal, driver)
    stages.update(journal.stages)
    verdict = controller.capture_report(tmp_path, manifest, stages, journal.attempts())
    assert verdict["decision"] == "recommend-device"
    assert verdict["attempt_statuses"] == {"complete": 6}
    assert driver.calls.count("checks") == 1
    assert controller.review(tmp_path / "review.zip") == verdict


def test_checked_process_exit_overrides_passing_flags(tmp_path, monkeypatch):
    manifest, stages = results()
    args = Namespace(render=tmp_path / "render", output=tmp_path, catalog=tmp_path / "catalog",
                     max_seconds=60, max_extra_bytes=1 << 30)
    progress = controller.ValidationProgress(tmp_path, 60, args.max_extra_bytes)
    runner = controller.Workstation(args, tmp_path, manifest, tmp_path, progress, time.monotonic(), {})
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
    assert verdict["checks_process"] == {"status": "failed", "reason": "checks exited 139"}
    assert verdict["subchecks"]["draws"]["status"] == "passed"
    assert verdict["measurement_status"] == "failed" and verdict["decision"] == "keep-reference"


def test_later_correctness_failure_preserves_passed_and_unrun_subchecks(tmp_path):
    manifest, stages = results()
    checks = stages["checks"]
    checks.update(draws=False, failure="draws changed after the first compaction", failed_check="draws", exit_code=1)
    del checks["resume"], checks["faults"]
    verdict = controller.capture_report(tmp_path, manifest, stages, [])
    assert verdict["subchecks"]["grammar"]["status"] == "passed"
    assert verdict["subchecks"]["draws"] == {"status": "failed", "reason": checks["failure"]}
    assert verdict["subchecks"]["resume"]["status"] == verdict["subchecks"]["faults"]["status"] == "incomplete"
    assert verdict["criteria"]["SC-001"]["status"] == "passed"
    assert verdict["criteria"]["SC-002"]["status"] == "failed"
    assert controller.review(tmp_path / "review.zip") == verdict


@pytest.mark.parametrize("missing", ["draw", "discovery-denominator"])
def test_unavailable_evidence_is_retried_without_a_measured_failure(missing, tmp_path):
    manifest, stages = results()
    _, winning = results()
    if missing == "draw":
        stages["checks"]["draw_receipts"].pop()
        stage, reason = "checks", "missing real-draw cases"
    else:
        arm = stages["pair1"]["device"]
        arm["end"]["proposal_sources"] = deepcopy(arm["start"]["proposal_sources"])
        arm["after"]["proposal_sources"] = deepcopy(arm["end"]["proposal_sources"])
        stage, reason = "pair1", "discovery denominator"
    driver = SimulatedDriver(stages)
    first = controller.Receipts(tmp_path, manifest)
    controller.run_stages(first, driver)
    assert reason in first.stages[stage]["incomplete"]
    driver.stages = winning
    second = controller.Receipts(tmp_path, manifest)
    controller.run_stages(second, driver)
    winning.update(second.stages)
    assert controller.capture_report(tmp_path, manifest, winning, second.attempts())["decision"] == "recommend-device"


def test_timeout_reason_and_missing_trace_retry_without_repeating_checks(tmp_path):
    manifest, stages = results()
    valid = deepcopy(stages)
    driver = SimulatedDriver(stages)
    stages["trace"] = {"identity": stages["checks"]["identity"], "ordinary": stages["trace"]["ordinary"][:1]}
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


def test_trace_warmup_fallback_cannot_be_hidden_by_a_later_success(tmp_path, monkeypatch):
    import torch
    from assessment import replay_sampler

    calls = []
    stages = [{"backend": "reference", "fallback": "injected rejection"},
              {"backend": "device", "fallback": None}]

    def sample(*args, **kwargs):
        calls.append(True)
        return stages.pop(0)

    monkeypatch.setattr(replay_sampler, "sample_case", sample)
    monkeypatch.setattr(torch.profiler, "supported_activities", lambda: {torch.profiler.ProfilerActivity.CUDA})
    with pytest.raises(ValueError, match="trace warm-up.*injected rejection"):
        replay_sampler.trace_case(None, {"memory": torch.empty(0)}, "device", tmp_path / "trace.json")
    assert len(calls) == 1
    manifest, evidence = results()
    panel = evidence["trace"]["ordinary"][0]["device"]
    panel["warmup"].update(backend="reference", fallback="injected rejection")
    assert validation.decision(evidence, manifest)["criteria"]["SC-004"]["status"] == "failed"


def test_physical_transfers_and_late_ordinary_waits_gate_timing():
    manifest, stages = results()
    removed = stages["trace"]["ordinary"][2]["reference"]["transfers_by_width"].pop("legality_upload")
    outcome = validation.decision(stages, manifest)
    assert outcome["criteria"]["SC-004"]["status"] == "incomplete"
    assert "legality_upload" in outcome["criteria"]["SC-004"]["reason"]
    stages["trace"]["ordinary"][2]["reference"]["transfers_by_width"]["legality_upload"] = removed
    case = stages["checks"]["draw_receipts"][3]["arms"]["device"]
    stages["trace"]["ordinary"][3]["device"] = simulated_trace("device", case, hidden=6)
    outcome = validation.decision(stages, manifest)
    assert outcome["criteria"]["SC-004"]["status"] == "failed"
    assert outcome["decision"] == "keep-reference"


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
    from types import SimpleNamespace

    output = Path(sys.argv[sys.argv.index("--output") + 1])
    log = Path(os.environ["SPEC005_SIM_LOG"])

    def note(stage):
        with log.open("a") as stream:
            stream.write(stage + "\n")

    def run_live(report, pin, private, argv, *, manifest, histories, mode, before_launch):
        before_launch()
        name = report.parent.name.split("-", 1)[0]
        note(f"{name} {mode}")
        if os.environ.get("SPEC005_SIM_INTERRUPT") == f"{name} {mode}":
            raise KeyboardInterrupt
        _, stages = results(manifest=manifest)
        trial = stages[name][mode]
        persist_arm(report, trial, mode)

    workstation.run_live = run_live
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
            manifest = controller.read(output / "manifest.json")
            trace_dir = directory if stage == "trace" else None
            assert argv[argv.index("--variant") + 1] == manifest["timing_variant"]
            note(stage)
            if os.environ.get("SPEC005_SIM_INTERRUPT") == stage:
                raise KeyboardInterrupt
            _, evidence = results(manifest=manifest, directory=trace_dir)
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
    state, output = (tmp_path / name for name in ("state", "output"))
    live = state / "history"
    with Run(catalog_dir, state, "cpu", seed=953, **WORKLOAD) as run:
        run.submit(run.page()[0], "(program (return (int 0)))")
        run.drain()
    live.mkdir(exist_ok=True)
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
        # Each simulated workstation owns its render-node lock across restarts.
        TMPDIR=str(tmp_path),
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"], PYTHONPATH=os.pathsep.join(map(str, (root / "src", root))),
        OEIS_HISTORY_DIR="", OEIS_TESTED_SEED=str(cache), SPEC005_SIM_LOG=str(log))
    script = root / "scripts/validate-005-hip.sh"

    def launch(*, source=state, report=output, code=0, variant=None, **env):
        command = ["bash", str(script), "--source", str(source), "--catalog", str(catalog_dir),
                   "--output", str(report), "--render", "/dev/dri/renderD128", "--warmup-seconds", "3",
                   "--system-seconds", "10", "--max-seconds", "60"]
        if variant:
            command.extend(["--variant", variant])
        proc = subprocess.run(command, cwd=root, env=environment | env, text=True, capture_output=True, timeout=60)
        assert proc.returncode == code, proc.stdout + proc.stderr
        return controller.read(report / "result.json")

    return Namespace(launch=launch, state=state, live=live, cache=cache, output=output,
                     log=log, catalog=catalog_dir)


def test_real_shell_controller_retries_idle_and_setup_then_resumes(shell_trial, tmp_path):
    trial = shell_trial
    launch, output = trial.launch, trial.output
    source_before = controller.state_seal(trial.state)
    history_before = controller.history_seal(trial.live)
    busy = launch(code=1, SPEC005_SIM_GPU_BUSY="39")["problem"]
    assert "is busy" in busy and f"gpu_busy_percent samples {[39] * 21}" in busy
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
    assert calls == ["checks", "trace", "fixed", "pair1 reference", "pair1 device",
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


@pytest.mark.parametrize("competing_container", [False, True])
def test_gpu_idle_check_waits_for_three_consecutive_zero_readings(tmp_path, monkeypatch, competing_container):
    render = Path("/dev/dri/renderD128")
    sensor = Path("/sys/class/drm/renderD128/device/gpu_busy_percent")
    readings = iter(["23", "0", "0", "8", "0", "0", "0"])
    checks = []
    sleeps = []

    def read_sensor(path):
        assert path == sensor
        return next(readings)

    def query(argv, **_):
        if argv == ["podman", "ps", "-q"]:
            checks.append(True)
            return "other" if competing_container and len(checks) > 1 else ""
        assert argv == ["podman", "inspect", "--type", "container", "other"]
        return json.dumps([dict(Name="trainer", HostConfig=dict(Devices=[dict(PathOnHost=str(render))]))])

    monkeypatch.setattr(Path, "read_text", read_sensor)
    monkeypatch.setattr(subprocess, "check_output", query)
    monkeypatch.setattr(time, "sleep", sleeps.append)
    if competing_container:
        with pytest.raises(validation.IncompleteEvidence, match="occupied by trainer"):
            controller.require_idle(render, tmp_path)
    else:
        controller.require_idle(render, tmp_path)
    assert next(readings, None) is None
    assert len(checks) == 2 and sleeps == [0.5] * 6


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


@pytest.mark.parametrize("measurement", ["incomplete", "failed"])
def test_documented_review_command_separates_exit_and_measured_result(tmp_path, measurement):
    manifest, stages = results()
    if measurement == "incomplete":
        stages["trace"] = {"incomplete": "device trace collector unavailable"}
    else:
        stages["fixed"] = {"failure": "timed program mismatch"}
    expected = controller.capture_report(tmp_path, manifest, stages, [])
    process = subprocess.run(["bash", "scripts/validate-005-hip.sh", "--review", str(tmp_path / "review.zip")],
                             cwd=controller.REPO, text=True, capture_output=True, check=True)
    assert json.loads(process.stdout) == expected
    assert expected["measurement_status"] == measurement and expected["decision"] == "keep-reference"


def test_same_three_variants_in_cli_and_standalone_reviewer():
    from oeis_learn.writer_variants import VARIANTS

    assert set(validation.GRAMMARS) == set(VARIANTS)
    for flag in ("--bakeoff", "--decoder-bakeoff"):
        with pytest.raises(SystemExit) as error:
            controller.main([flag])
        assert error.value.code == 2


def test_single_variant_resume_pins_trial_and_recovers_trace(shell_trial):
    t = shell_trial
    name = "triton-fused-graph"
    t.launch(variant=name, code=130, SPEC005_SIM_INTERRUPT="trace")
    assert t.log.read_text().splitlines() == ["checks", "trace"]
    assert "selection" in t.launch(variant="compiled", code=1)["problem"]
    result = t.launch(variant=name)
    assert result["decision"] == "recommend-device" and result["variant"] == name
    assert t.log.read_text().splitlines()[:4] == ["checks", "trace", "trace", "fixed"]
    assert controller.review(t.output) == result
    calls = t.log.read_text()
    assert t.launch(variant=name) == result and t.log.read_text() == calls


def test_rust_graph_cannot_qualify_even_if_faster(shell_trial):
    trial = shell_trial
    result = trial.launch(variant="rust-expanded-graph")
    assert trial.log.read_text().splitlines() == ["checks", "trace", "fixed"]
    assert controller.review(trial.output) == result
    assert result["decision"] == "keep-reference"
    timing = result["criteria"]["SC-004"]
    assert timing["control"] and timing["status"] == "failed" and timing["median_savings_percent"] > 0
    assert timing["median_ns_per_token"]["reference"] > timing["median_ns_per_token"]["device"]
    assert set(timing["other_median_savings_percent"]) == {"partial", "singleton", "simultaneous", "tail"}
    assert result["criteria"]["SC-005"]["status"] == "incomplete"


@pytest.mark.parametrize(("name", "field"), [
    ("compiled", "index_uploads"), ("rust-expanded-graph", "bias_builds"),
    ("triton-fused-graph", "graph_replays"), ("triton-fused-graph", "fused_choices"),
])
def test_missing_execution_cannot_pass(name, field):
    manifest, stages = results(manifest=dict(fixture_manifest(), timing_variant=name))
    stages["fixed"]["runtime"][field] = 0
    result = validation.decision(stages, manifest)
    assert result["decision"] == "keep-reference"
    assert result["criteria"]["SC-004"]["status"] == "failed"
    assert not result["criteria"]["SC-004"].get("control")


def test_fused_trace_and_discovery_reject_substitution():
    manifest, stages = results(manifest=dict(fixture_manifest(), timing_variant="triton-fused-graph"))
    assert validation.decision(stages, manifest)["decision"] == "recommend-device"
    stages["trace"]["ordinary"][0]["device"]["kernels_by_phase"]["grammar_mask"] -= 1
    assert validation.decision(stages, manifest)["criteria"]["SC-004"]["status"] == "failed"
    arm = stages["pair1"]["device"]
    arm["end"]["model_writer"]["fused_choices"] = arm["start"]["model_writer"]["fused_choices"]
    with pytest.raises(ValueError, match="decoder"):
        validation.discovery_arm(arm, manifest, "device")


def test_candidate_identity_and_warmup_are_required():
    for field in ("variant", "timed_captures"):
        manifest, stages = results()
        stages["fixed"][field] = "triton-fused-graph" if field == "variant" else 1
        assert validation.decision(stages, manifest)["criteria"]["SC-004"]["status"] == "failed"
    manifest, stages = results()
    stages["pair2"]["device"]["reopen_receipt"]["variant"] = "triton-fused-graph"
    assert validation.decision(stages, manifest)["criteria"]["SC-005"]["status"] == "failed"
