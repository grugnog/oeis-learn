"""Trace and acceptance calculations for the Spec 005 review."""

from collections import Counter, defaultdict
from fractions import Fraction
from functools import cache
import hashlib
import json
import math
from pathlib import Path
import random
import re
import runpy
from statistics import median


MODES = ("reference", "device")
FORBIDDEN = (
    ("pad", 4, (), "pad"),
    ("bos", 4, (), "bos"),
    ("negative_id", 4, (), -1),
    ("out_of_range", 4, (), 37),
    ("budget", 4, ("body", "return"), "add"),
    ("exhausted_reference", 8, ("big_local", "body", "return", "get"), "next"),
    ("set_active_counter", 128, ("ctrl_local", "body", "loop", "use", "ctrl0"), "set_ctrl"),
    ("reuse_active_counter", 128, ("ctrl_local", "body", "loop", "use", "ctrl0"), "loop"),
)
WORKLOAD_SETTINGS = ("fast_workers", "solver_workers", "check_workers", "solver_fit_seconds",
                     "proposal_batch_size", "training_batch_size", "archive_transfer", "cross_target_matching")
DRAW_COUNTS = ("tokens", "steps")
DRAW_DIGESTS = ("program_sha256", "start_rng_sha256", "final_rng_sha256", "draws_sha256")
CASE_FIELDS = ("kind", "seed", "budgets", "entries")
SAMPLE_PHASES = (
    "sample", "prefill", "grammar_mask", "grammar_step", "cache_compaction", "decode_step",
    "decode_boundary", "decode_final_history",
)


@cache
def window_accounting():
    # The workstation controller also runs outside the installed learner image.
    source = Path(__file__).resolve().parents[1] / "src/oeis_learn/discovery_windows.py"
    return runpy.run_path(str(source))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fixed_layout():
    rng = random.Random(9517)
    return [("ordinary", start, [min(128, 4 + int(rng.expovariate(1 / 16))) for _ in range(64)])
            for start in range(0, 256, 64)] + [
        ("partial", 0, [4, 8, 12, 20, 36, 64, 128]),
        ("singleton", 0, [128]),
        ("simultaneous", 0, [4] * 8),
        ("tail", 0, [4] * 31 + [128] + [4] * 32),
    ]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def positive(value):
    return type(value) is int and value > 0


def sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def opening_identity(publication):
    status = publication["status"]
    return dict(save_generation=publication["generation"], checkpoint_digest=publication["digest"],
                **{key: status[key] for key in ("run_id", "catalog_revision", "model_version", "source_revision")})


def verify_replay_identity(identity, manifest):
    pin = opening_identity(manifest["publication"])
    model = identity["publication"]
    require(model["generation"] == pin.pop("save_generation") and all(model[key] == value for key, value in pin.items()),
            "replay model identity differs from the selected publication")
    expected_weights = manifest["publication"]["status"].get("compact_weights_sha256")
    require(sha(identity["weights_sha256"]) and (not expected_weights or identity["weights_sha256"] == expected_weights),
            "replay weights differ from the selected publication")
    device = manifest["device"]
    require(identity["torch"] == device["torch"] and identity["hip"] == device["rocm"]
            and identity["vocabulary_sha256"] == digest(device["vocabulary"])
            and isinstance(identity["device"], str) and identity["device"].startswith("cuda:"),
            "replay software, device or grammar differs from the pinned image")
    require(sha(identity["prompt_sha256"]), "missing frozen prompt digest")
    frozen = manifest.get("fixed_replay")
    require(frozen is None or frozen == identity, "replay case inputs differ from the frozen cases")
    panels = identity["panels"]
    layout = fixed_layout()
    require(len(panels) == len(layout), "missing frozen ordinary, partial, singleton, simultaneous or tail case")
    entries = [entry for panel in panels[:4] for entry in panel["entries"]]
    require(len(entries) == 256 and entries == sorted(set(entries)), "fixed catalog entries are not in distinct order")
    for i, (panel, (kind, start, budgets)) in enumerate(zip(panels, layout, strict=True)):
        require(panel["kind"] == kind and panel["budgets"] == budgets
                and panel["entries"] == entries[start:start + len(budgets)], f"wrong fixed case {i}")
        seed = 95000 + i
        require(type(panel["seed"]) is int and seed <= panel["seed"] < seed + (64 if kind == "tail" else 1),
                f"wrong fixed seed for case {i}")
        require(all(sha(panel[key]) for key in ("start_rng_sha256", "memory_sha256", "padding_sha256")),
                f"missing frozen inputs for case {i}")


def grammar_evidence(checks, manifest):
    grammar = checks["grammar_detail"]
    budgets = list(range(4, 129))
    vocabulary = manifest["device"]["vocabulary"]
    require(len(vocabulary) == 37 and vocabulary[:2] == ["pad", "bos"]
            and grammar["tokens"] == grammar["advanced"] == vocabulary[2:],
            "grammar instruction families are incomplete")
    n = grammar["prefixes"]
    by_budget = grammar["prefixes_by_budget"]
    families = grammar["families"]
    require(grammar["budgets"] == budgets and set(by_budget) == set(map(str, budgets))
            and all(type(value) is int and value >= 4 for value in by_budget.values())
            and n == sum(by_budget.values()) and n > 0 and grammar["probabilities_checked"] == len(vocabulary) * n
            and grammar["exact_four"] is True and grammar["exact_128"] is True,
            "grammar budget or probability coverage is incomplete")
    require(set(families) == set(vocabulary[2:])
            and all(positive(row["advanced"]) and row["allowed"] >= row["advanced"] for row in families.values())
            and sum(row["advanced"] for row in families.values()) == n, "grammar family counts disagree with the replay")
    require(grammar["rejections"] == dict.fromkeys((name for name, *_ in FORBIDDEN), 1),
            "missing forbidden-transition coverage")
    omitted = checks["expected_missing_choice"]
    token = omitted["omitted_token"]
    before, after = omitted["expected"], omitted["actual"]
    require(omitted["phase"] == "mask" and omitted["model"] == checks["identity"]
            and omitted["prefix"] == [vocabulary.index("body"), vocabulary.index("return")]
            and omitted["budget"] == 4 and omitted["remaining"] == 2 and omitted["rng_state"]
            and len(before) == len(after) == len(omitted["scores"]) == len(vocabulary)
            and token == vocabulary.index("one") and before[token] is True and after[token] is False
            and [i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]] == [token]
            and before[omitted["selected"]] and after[omitted["selected"]]
            and omitted["expected_probabilities"] != omitted["actual_probabilities"],
            "the deliberate omission did not reproduce the expected first difference")


def draw_evidence(checks):
    panels, receipts = checks["identity"]["panels"], checks["draw_receipts"]
    require(len(receipts) == len(panels), "missing real-draw cases")
    for i, (panel, receipt) in enumerate(zip(panels, receipts, strict=True)):
        require(all(panel[key] == receipt[key] for key in CASE_FIELDS), f"real-draw inputs changed in case {i}")
        arms = receipt["arms"]
        require(set(arms) == {"reference", "repeat", "device"}, "missing reference repeat or device draws")
        reference = arms["reference"]
        for name, arm in arms.items():
            require(arm["backend"] == ("device" if name == "device" else "reference")
                    and dict(arm, backend="reference") == reference
                    and all(positive(arm[key]) for key in DRAW_COUNTS) and all(sha(arm[key]) for key in DRAW_DIGESTS)
                    and arm["start_rng_sha256"] == panel["start_rng_sha256"]
                    and 4 <= arm["steps"] <= max(panel["budgets"])
                    and 4 * len(panel["budgets"]) <= arm["tokens"] <= sum(panel["budgets"])
                    and type(arm["next_draw"]) is int and 0 <= arm["next_draw"] < 37,
                    f"real-draw work, RNG or output changed for case {i} {name}")
        require(panel["kind"] != "tail" or positive(reference["middle_survivor_steps"]),
                "missing observation of the late middle row")


RUN_DIGESTS = ("optimizer_sha256", "weights_sha256", "torch_rng_sha256", "search_rng_sha256",
               "learning_rng_sha256", "python_rng_sha256")


def run_state_evidence(state):
    require(all(sha(state[key]) for key in RUN_DIGESTS)
            and all(type(state[key]) is int and state[key] >= 0 for key in (
                "version", "optimizer_steps", "released_pages", "decoded_tokens", "decoder_steps", "next_torch_draw"))
            and state["next_torch_draw"] < 37, "missing continuation counts, optimizer or RNG evidence")


def resume_evidence(checks):
    cases = checks["resume_receipts"]
    expected = {"uninterrupted": ("reference", "reference"), "reference-to-reference": ("reference", "reference"),
                "reference-to-device": MODES, "device-to-reference": MODES[::-1]}
    require(set(cases) == set(expected), "missing independent reference control or writer switch")
    reference = cases["uninterrupted"]
    for name, backends in expected.items():
        row = cases[name]
        for key, backend in zip(("first_decode", "fresh_decode"), backends, strict=True):
            sample = row[key]
            require(sample["backend"] == backend and all(positive(sample[k]) for k in ("rows", "tokens"))
                    and all(sha(sample[k]) for k in ("inputs_sha256", "work_sha256")),
                    f"missing actual {backend} replay through {name} {key}")
        for key in ("initial", "at_save", "end"):
            run_state_evidence(row[key])
        comparable = row | {key: dict(row[key], backend="reference") for key in ("first_decode", "fresh_decode")}
        require(comparable == reference and row["seed"] == 953
                and row["buffered_version"] == row["initial"]["version"]
                and row["fresh_version"] == row["at_save"]["version"] == row["buffered_version"] + 1
                and row["at_save"]["optimizer_steps"] == row["initial"]["optimizer_steps"] + 1
                and row["at_save"]["optimizer_sha256"] != row["initial"]["optimizer_sha256"]
                and row["end"]["decoded_tokens"] > row["at_save"]["decoded_tokens"]
                and positive(row["buffered_releases"]) and positive(row["fresh_releases"])
                and row["buffered_submissions"] >= row["buffered_releases"]
                and row["fresh_submissions"] >= row["fresh_releases"]
                and all(sha(row[key]) for key in ("first_page_sha256", "buffered_sha256",
                                                 "ordered_proposals_sha256", "evidence_sha256")),
                f"{name} does not reproduce the uninterrupted reference")


def fault_evidence(checks):
    writer = checks["fault_receipts"]
    run = checks["run_fault_receipts"]
    reference, retry = run["reference"], run["retry"]
    for key in ("start", "end"):
        run_state_evidence(reference[key])
    require(run["device"] == "cuda" and "illegal" in writer["recoverable"] and writer["unsupported"]
            and "illegal" in retry["fallback"] and dict(retry, fallback=None) == reference
            and run["reference_restart"] == reference and positive(reference["verification_submissions"])
            and all(sha(reference[key]) for key in ("verification_sha256", "buffered_sha256",
                                                     "prior_seals_sha256", "discovery_credit_sha256"))
            and run["unsafe"]["draws_injected"] == 1 and run["unsafe"]["submissions"] == 0 and run["unsafe"]["error"],
            "failure did not preserve the reference verification continuation")
    cpu, publication, unsafe = run["cpu_reopen"], run["publication"], run["unsafe"]
    require(unsafe["pending_pages"] == unsafe["fallbacks"] == 0
            and unsafe["save_generation"] == publication["generation"]
            and unsafe["checkpoint_digest"] == unsafe["bundle_sha256"] == publication["digest"],
            "unsafe failure changed the last complete publication")
    require(positive(publication["generation"]) and sha(publication["digest"]) and cpu["backend"] == "reference"
            and (cpu["generation"], cpu["checkpoint_digest"]) == (publication["generation"], publication["digest"])
            and positive(cpu["tokens"]) and cpu["prior_seals_sha256"] == reference["prior_seals_sha256"],
            "CPU reference reopen does not match the sealed failure fixture")


def phases_ns(endpoint):
    phases = endpoint["coordinator_timing"]["phase_ns"]
    return sum(phases.get(name, [0])[0] for name in SAMPLE_PHASES)


def failure_delta(start, end):
    failures = end["worker_failures"] - start["worker_failures"]
    before, after = (row["worker_failure_causes"] for row in (start, end))
    causes = {key: after.get(key, 0) - before.get(key, 0)
              for key in sorted(before.keys() | after.keys()) if key != "from_generation"}
    require(failures >= 0 and all(n >= 0 for n in causes.values()), "worker failure counters reset")
    return failures, causes


def discovery_window(arm):
    start, end = arm["start"], arm["end"]
    session = start["coordinator_timing"]["session_start_ns"]
    require(positive(session) and end["coordinator_timing"]["session_start_ns"] == session,
            "discovery endpoints span different sampler sessions")
    measures = window_accounting()["window"](start, end)
    seconds = measures["active_seconds"]
    tokens = end["decoded_tokens"] - start["decoded_tokens"]
    ns = phases_ns(end) - phases_ns(start)
    require(math.isfinite(seconds) and min(seconds, measures["proposals"], tokens, ns) > 0,
            "missing or nonpositive discovery denominator or sampler time")
    failures, causes = failure_delta(start, end)
    whole_failures, whole_causes = failure_delta(arm["opening"], arm["after"])
    fallbacks = arm["after"]["model_writer"]["fallbacks"]
    require(type(fallbacks) is int and fallbacks >= 0, "writer fallback counter reset")
    timeouts = sum(count for cause, count in causes.items() if cause.endswith("_timeout"))
    quantities = dict(optimizer_updates=measures["optimizer_steps"], worker_failures=failures,
                      wall_timeouts=timeouts, first_qualifying_ids=measures["first_ids"])

    def rates(delta):
        return dict(count=delta, per_active_hour=delta * 3600 / seconds,
                    per_million_submissions=delta * 1_000_000 / measures["proposals"])

    measures.update(worker_failures=failures, worker_failure_causes=causes, wall_timeouts=timeouts,
                    rates={key: rates(value) for key, value in quantities.items()},
                    failure_cause_rates={key: rates(value) for key, value in causes.items()},
                    whole_arm_worker_failures=whole_failures, whole_arm_worker_failure_causes=whole_causes,
                    writer_fallbacks=fallbacks, decoded_tokens=tokens, decoded_tokens_per_second=tokens / seconds,
                    sampler_wall_ns=ns, sampler_ns_per_token=ns / tokens, clean=arm["clean"], reopened=arm["reopened"])
    return measures


def alternating(index):
    return list(MODES if index % 2 else reversed(MODES))


def status(value, reason=None, **metrics):
    return dict(status=value, reason=reason, **metrics)


def stage_problem(stage):
    if not stage:
        return None
    if not isinstance(stage, dict):
        return status("incomplete", "stage receipt is not a JSON object")
    code = stage.get("exit_code", 0)
    if code:
        return status("failed", stage.get("failure") or f"process exited {code}")
    if stage.get("failure"):
        return status("failed", stage["failure"])
    if stage.get("incomplete"):
        return status("incomplete", stage["incomplete"])
    return None


def checked_evidence(verify):
    try:
        return status("passed", **(verify() or {}))
    except (IncompleteEvidence, KeyError, IndexError, AttributeError, TypeError, ArithmeticError) as error:
        return status("incomplete", f"missing or invalid evidence: {error}")
    except ValueError as error:
        return status("failed", str(error))


def checks_criteria(checks, manifest):
    def match(names, verify):
        def test():
            if any(checks.get(key) is False for key in names):
                raise ValueError("correctness subcheck failed")
            if not all(checks.get(key) is True for key in names):
                raise IncompleteEvidence("correctness subcheck not available")
            verify_replay_identity(checks["identity"], manifest)
            verify()
        return stage_problem(checks) or checked_evidence(test)

    def replays():
        draw_evidence(checks)
        resume_evidence(checks)

    return {"SC-001": match(("grammar",), lambda: grammar_evidence(checks, manifest)),
            "SC-002": match(("draws", "resume"), replays),
            "SC-003": match(("faults",), lambda: fault_evidence(checks))}


def trace_panel(trace, reference, *, tail=False):
    for mode in MODES:
        row = trace[mode]
        groups = {int(key): count for key, count in row["choice_groups"].items()}
        if (not groups or not all(positive(k) and positive(v) for k, v in groups.items())
                or not positive(row["kernels"]) or not positive(row["waits"]) or row["sample_ranges"] != 1
                or row["terminal_checks"] != 1 or row["completion_waits"] != row["scheduled_completion_waits"]
                or row["waits"] != row["completion_waits"] + row["hidden_waits"]
                or sum(length * count for length, count in groups.items()) != row["observed_choices"]
                or row["steps"] != row["observed_choices"] or row["max_group"] != max(groups)
                or not sha(row["trace_sha256"]) or not row["by_live_rows"]
                or not row["host_width_counts"] or not positive(row["peak_extra_allocated_bytes"])):
            raise IncompleteEvidence(f"required ROCm sample, choice, wait or kernel events missing for {mode}")
        require(all(row[key] == reference[key] for key in (*DRAW_COUNTS, "program_sha256")),
                f"{mode} trace changed work or programs")
        if mode == "device" and not positive(row["grammar_storage_bytes"]):
            raise IncompleteEvidence("missing device grammar allocation")
        if tail and (not positive(row["host_width_counts"].get("decode_rows_1_steps"))
                     or not positive(row["host_width_counts"].get("decode_rows_1_compacted_bytes"))
                     or not positive(row["host_width_counts"].get("decode_rows_1_compaction_ns"))
                     or not positive(row["by_live_rows"].get("1", {}).get("kernels"))):
            raise IncompleteEvidence(f"missing traced final-row compaction for {mode}")


def trace_evidence(trace, checks):
    require(trace["identity"] == checks["identity"], "trace inputs differ from fixed checks")
    trace_panel(trace, checks["draw_receipts"][0]["arms"]["reference"])
    trace_panel(trace["tail"], checks["draw_receipts"][-1]["arms"]["reference"], tail=True)


def fixed_evidence(trace, replay, checks, manifest):
    trace_evidence(trace, checks)
    if manifest.get("fixed_replay") != checks["identity"]:
        raise IncompleteEvidence("fixed replay was not frozen before timing")
    require(replay["identity"] == checks["identity"] and replay["variant"] == manifest["timing_variant"] == "eager",
            "timed replay used different inputs or sampler variant")
    if len(replay["pairs"]) != manifest["fixed_pairs"] or manifest["fixed_pairs"] != 5:
        raise IncompleteEvidence("five warmed sampler pairs required")
    totals = []
    for index, pair in enumerate(replay["pairs"], 1):
        require(pair["order"] == alternating(index), "fixed pair did not follow the alternating order")
        arms = {}
        for mode in MODES:
            timing = pair[mode]["cases"]
            replayed = checks["draw_receipts"]
            require(len(timing) == len(replayed), "timing omitted a frozen case")
            buckets = {}
            for i, (case, control) in enumerate(zip(timing, replayed, strict=True)):
                baseline = control["arms"][mode]
                require(case["backend"] == mode and all(case[k] == control[k] for k in CASE_FIELDS)
                        and all(case[k] == baseline[k] for k in (*DRAW_COUNTS, "program_sha256", "start_rng_sha256")),
                        f"timed work, RNG or program differs in pair {index}, {mode}, case {i}")
                require(all(positive(case[key]) for key in ("elapsed_ns", "max_group", "waits"))
                        and case["waits"] <= case["steps"] and case["max_group"] <= case["steps"],
                        "fixed timing or logical wait counters are invalid")
                row = buckets.setdefault(case["kind"], dict(elapsed_ns=0, tokens=0, steps=0, waits=0,
                                                            max_group=0, program_sha256=[]))
                for key in ("elapsed_ns", "tokens", "steps", "waits"):
                    row[key] += case[key]
                row["max_group"] = max(row["max_group"], case["max_group"])
                row["program_sha256"].append(case["program_sha256"])
            require({key: value for key, value in pair[mode].items() if key != "cases"} == buckets,
                    "fixed aggregate differs from the retained timed calls")
            arms[mode] = buckets["ordinary"]
        totals.append(arms)
    return totals


def fixed_decision(trace, replay, checks, manifest):
    problem = stage_problem(trace) or stage_problem(replay)
    if problem:
        return problem
    if not trace:
        return status("incomplete", "fixed trace missing")

    def observed_waits():
        trace_evidence(trace, checks)
        trace_waits = {mode: Fraction(trace[mode]["waits"], trace[mode]["steps"]) for mode in MODES}
        require(trace["device"]["max_group"] >= 2 and trace_waits["device"] < trace_waits["reference"],
                "trace did not show fewer waits with successive device choices")
        return {mode: float(rate) for mode, rate in trace_waits.items()}

    trace_status = checked_evidence(lambda: {"rates": observed_waits()})
    if trace_status["status"] != "passed":
        return trace_status
    if not replay:
        return status("incomplete", "fixed timing missing")

    def measure():
        totals = fixed_evidence(trace, replay, checks, manifest)
        savings = []
        for arms in totals:
            r, c = (Fraction(arms[mode]["elapsed_ns"], arms[mode]["tokens"]) for mode in MODES)
            savings.append(float(100 * (r - c) / r))
        rates = {mode: sum(row[mode]["waits"] for row in totals) / sum(row[mode]["steps"] for row in totals)
                 for mode in MODES}
        return dict(per_pair_savings_percent=savings, median_savings_percent=median(savings),
                    round_trips_per_step=rates, observed_trace_round_trips_per_step=trace_status["rates"],
                    observed_device_choice_groups=trace["device"]["choice_groups"])

    outcome = checked_evidence(measure)
    if outcome["status"] == "passed" and (outcome["median_savings_percent"] <= 0
            or outcome["round_trips_per_step"]["device"] >= outcome["round_trips_per_step"]["reference"]):
        outcome.update(status="failed", reason="fixed sampler timing or wait count missed its gate")
    return outcome


def discovery_arm(arm, manifest, mode):
    pin = opening_identity(manifest["publication"])
    settings = manifest["settings"]
    workload = settings["workload"]
    opening, first, start, end, after = (arm[key] for key in ("opening", "first", "start", "end", "after"))
    require(all(opening[key] == value for key, value in pin.items()),
            "opening publication differs from the manifest")
    require(all(row[key] == value for row in (opening, first, start, end, after) for key, value in workload.items())
            and set(workload) == set(WORKLOAD_SETTINGS), "effective workload settings differ from the manifest")
    require(all(row["run_id"] == pin["run_id"] and row["catalog_revision"] == pin["catalog_revision"]
                and row["source_revision"] == manifest["revision"] for row in (first, start, end, after)),
            "live run, catalog or learner revision differs from the manifest")
    require(first["save_generation"] == pin["save_generation"]
            and pin["model_version"] <= first["model_version"] <= start["model_version"]
            <= end["model_version"] <= after["model_version"],
            "initial live publication differs from the pinned save")
    require(start["elapsed_seconds"] - first["elapsed_seconds"] >= settings["warmup_seconds"]
            and start["training_metrics"]["optimizer_steps"] > first["training_metrics"]["optimizer_steps"],
            "missing warm-up time or optimizer work")
    for row in (first, start, end):
        require(row["model_writer"]["requested"] == mode, "live writer request changed")
    require(end["model_writer"]["used"] == mode
            and end["model_writer"]["batches"].get(mode, 0) > start["model_writer"]["batches"].get(mode, 0),
            "requested writer did not sample in the measured window")
    bundle, reopen, shutdown = (arm[k] for k in ("bundle", "reopen_receipt", "publication_outcome"))
    require(arm["clean"] is True and arm["reopened"] is True and shutdown["complete"] is True
            and shutdown["opening_generation"] == pin["save_generation"]
            and shutdown["measured_end_generation"] == end["save_generation"]
            and shutdown["ending_generation"] == after["save_generation"]
            and shutdown["ending_checkpoint"] == after["checkpoint_digest"]
            and after["save_generation"] >= end["save_generation"] >= start["save_generation"] >= first["save_generation"]
            and after["save_generation"] > pin["save_generation"] and after["decoded_tokens"] >= end["decoded_tokens"]
            and after["training_metrics"]["optimizer_steps"] >= end["training_metrics"]["optimizer_steps"]
            and after["decoded_tokens"] > opening["decoded_tokens"]
            and sha(after["checkpoint_digest"]) and bundle["sha256"] == after["checkpoint_digest"] != pin["checkpoint_digest"]
            and bundle == shutdown["bundle"] and positive(bundle["bytes"])
            and bundle["file"] == f"generation-{after['save_generation']:08d}.pt"
            and (reopen["generation"], reopen["checkpoint_digest"], reopen["model_version"]) ==
                (after["save_generation"], after["checkpoint_digest"], after["model_version"])
            and reopen["elapsed_seconds"] > 0, "last complete bundle or reopen does not match the advancing publication")
    index = arm["visible_index"]
    expected_recovery = {"unused"} if not workload["cross_target_matching"] else {"reused", "built"}
    require(index["copy"] == settings["inputs"]["visible_index"]["policy"]
            and index["recovery"] in expected_recovery and (index["recovery"] != "reused" or index["copy"] == "copied"),
            "visible-index reuse policy differs from the manifest")
    require(bool(arm["lifecycle"]) and isinstance(arm["pauses"], list), "missing lifecycle or pause evidence")
    metrics = discovery_window(arm)
    require(metrics["active_seconds"] >= settings["system_seconds"], "active discovery window was too short")
    return metrics


def arm_disqualifications(record):
    row = record["endpoints"]
    reasons = [record["reason"]] if record["status"] == "failed" else []
    if "opening" in row:
        if any(end["worker_failures"] > row["opening"]["worker_failures"]
               for name, end in row.items() if name != "opening" and "worker_failures" in end):
            reasons.append("new worker failure")
    if any(end.get("model_writer", {}).get("fallbacks", 0) > 0
           for name, end in row.items() if name != "opening"):
        reasons.append("writer fallback")
    if record.get("publication_outcome", {}).get("complete") is False:
        reasons.append("publication or shutdown failed")
    return reasons


def earlier_arm_failures(attempts):
    failures = []
    for attempt in attempts:
        if not attempt.get("stage", "").startswith("pair"):
            continue
        for arm in attempt.get("arms", []):
            for reason in arm_disqualifications(arm):
                failures.append(f"{attempt['stage']} {arm['mode']} ({attempt['attempt']}): {reason}")
    return failures


def discovery_decision(stages, manifest, attempts):
    pairs, rates, gains = [], [], []
    index_recovery = set()
    failed = earlier_arm_failures(attempts)
    incomplete = []
    for index in range(1, 4):
        pair = stages.get(f"pair{index}")
        outcome = stage_problem(pair)
        if pair is None or outcome is not None:
            if outcome and outcome["status"] == "failed":
                failed.append(f"pair {index}: {outcome['reason']}")
            else:
                incomplete.append(f"pair {index}: {outcome['reason'] if outcome else 'unavailable'}")
            continue

        def measure():
            require(pair["order"] == alternating(index) and manifest["discovery_pairs"] == 3, "wrong writer order")
            return dict(arms={mode: discovery_arm(pair[mode], manifest, mode) for mode in MODES})

        outcome = checked_evidence(measure)
        if outcome["status"] != "passed":
            bucket = failed if outcome["status"] == "failed" else incomplete
            bucket.append(f"pair {index}: {outcome['reason']}")
            continue
        metrics = outcome["arms"]
        index_recovery.update(pair[mode]["visible_index"]["recovery"] for mode in MODES)
        r, c = (Fraction(v["proposals"]) / Fraction(str(v["active_seconds"])) for v in metrics.values())
        gain = 100 * (c - r) / r
        pairs.append(dict(index=index, order=pair["order"], arms=metrics, gain_percent=float(gain)))
        rates.append(r)
        gains.append(gain)
        if gain <= 0:
            failed.append(f"pair {index}: gain was not positive")
        for mode, row in metrics.items():
            if row["whole_arm_worker_failures"] or row["writer_fallbacks"]:
                failed.append(f"pair {index} {mode}: worker failure or fallback")
    if len(gains) < 3:
        return status("failed" if failed else "incomplete", (failed or incomplete or ["discovery gains unavailable"])[0],
                      pairs=pairs, failures=failed, incomplete=incomplete)
    spread = 100 * (max(rates) - min(rates)) / median(rates)
    gain = median(gains)
    if len(index_recovery) != 1:
        failed.append("discovery arms used different visible-index recovery")
    if gain <= max(2, spread):
        failed.append("median gain did not exceed both 2% and reference spread")
    return status("failed" if failed else "passed", failed[0] if failed else None,
                  pairs=pairs, failures=failed, median_gain_percent=float(gain),
                  reference_spread_percent=float(spread))


def decision(stages, manifest=None, attempts=()):
    manifest = manifest or {}
    checks = stages.get("checks", {})
    criteria = checks_criteria(checks, manifest)
    criteria["SC-004"] = fixed_decision(stages.get("trace"), stages.get("fixed"), checks, manifest)
    criteria["SC-005"] = discovery_decision(stages, manifest, attempts)
    seals = stages.get("input_recheck")
    accepted = all(value["status"] == "passed" for value in criteria.values()) and seals is True
    return dict(decision="recommend-device" if accepted else "keep-reference",
                criteria=criteria, input_recheck=seals)


TRACE_PHASES = {
    "prefill": "setup",
    "decode_mask_upload": "legality_upload",
    "decode_choice_readback": "completion",
    "decode_boundary": "completion",
    "decode_compaction_indices": "compaction",
    "cache_compaction": "compaction",
    "decode_final_history": "final_history",
    "harness_fence": "harness_fence",
}


class IncompleteEvidence(ValueError):
    """An unavailable measurement can be retried on the same inputs."""


def summarize_trace(events):
    """Measure observed choices between logical host waits and attribute work at launch."""
    from bisect import bisect_right

    events = sorted((event for event in events if event.get("ph") == "X"), key=lambda event: event["ts"])
    regions = [(e["ts"], e["ts"] + e.get("dur", 0), e["name"][5:]) for e in events if e["name"].startswith("oeis.")]
    samples = [(start, end) for start, end, name in regions if name == "sample"]
    if not samples:
        raise IncompleteEvidence("trace lacks a sampler range")
    phases = [(start, end, TRACE_PHASES[name]) for start, end, name in regions if name in TRACE_PHASES]
    widths = [(start, name.rsplit(".", 1)[1]) for start, _, name in regions if name.startswith("decode_live.")]
    width_times = [start for start, _ in widths]
    choices = [end for _, end, name in regions if name == "decode_choice"]
    if not choices or not widths:
        raise IncompleteEvidence("trace lacks observed choice or live-width markers")

    def context(at):
        sample = next((i for i, (start, end) in enumerate(samples) if start <= at < end), None)
        phase, region = next(((label, start) for start, end, label in phases if start <= at < end),
                             ("decode" if sample is not None else "outside", None))
        i = bisect_right(width_times, at) - 1
        width = widths[i][1] if sample is not None and i >= 0 and widths[i][0] >= samples[sample][0] else "prefill"
        return sample, phase, region, width

    raw_waits, boundaries, hidden = Counter(), {}, {}
    copies, by_live_rows = defaultdict(lambda: defaultdict(Counter)), defaultdict(Counter)
    launches, transfers = {}, {}
    launch_count = 0
    for event in events:
        name, at, args = event["name"].lower(), event["ts"], event.get("args", {})
        category = event.get("cat", "").lower()
        if not (name.startswith(("hip", "cuda")) and ("runtime" in category or "driver" in category)):
            continue
        sample, phase, region, width = context(at)
        correlation = args.get("correlation")
        if "launchkernel" in name and sample is not None:
            launch_count += 1
            if correlation is not None:
                launches[correlation] = width
            by_live_rows[width]["launches"] += 1
        if "memcpy" in name and correlation is not None:
            transfers[correlation] = phase, width
        if "synchronize" in name or ("memcpy" in name and "async" not in name):
            raw_waits[phase] += 1
            if sample is not None and phase == "completion":
                boundaries.setdefault((sample, region), at)
            elif sample is not None and phase in ("decode", "legality_upload", "compaction"):
                # A copy plus its fence can serve the same dependency. Split
                # after another choice or a new enqueue in the same region.
                key = sample, phase, region, bisect_right(choices, at), launch_count, event.get("tid")
                hidden.setdefault(key, at)

    kernels = 0
    for event in events:
        at, args = event["ts"], event.get("args", {})
        category = event.get("cat", "").lower()
        correlation = args.get("correlation")
        sample, phase, _, width = context(at)
        if category == "kernel" and (sample is not None or correlation in launches):
            launch_width = launches.get(correlation, "unattributed")
            kernels += 1
            by_live_rows[launch_width]["kernels"] += 1
            by_live_rows[launch_width]["kernel_us"] += event.get("dur", 0)
        if category == "gpu_memcpy":
            phase, width = transfers.get(correlation, (phase, width))
            match = re.search(r"[HD]to[HD]", event["name"], re.I)
            direction = next((key for key in ("HtoD", "DtoH", "DtoD") if match and key.lower() == match[0].lower()),
                             "unknown")
            copies[phase][direction]["count"] += 1
            by_live_rows[width][direction + "_copies"] += 1
            size = args.get("bytes", args.get("Bytes"))
            if isinstance(size, (int, float)):
                copies[phase][direction]["bytes"] += size
                by_live_rows[width][direction + "_bytes"] += size

    groups, terminal = Counter(), 0
    for sample, (start, end) in enumerate(samples):
        waits = [(at, "completion") for (i, _), at in boundaries.items() if i == sample]
        waits += [(at, "hidden") for (i, *_), at in hidden.items() if i == sample]
        selected = [(at, "choice") for at in choices if start <= at < end]
        if selected and any(at >= selected[-1][0] and kind == "completion" for at, kind in waits):
            terminal += 1
        consecutive = 0
        for _, kind in sorted(waits + selected):
            if kind == "choice":
                consecutive += 1
            elif consecutive:
                groups[consecutive] += 1
                consecutive = 0
        if consecutive:
            groups[consecutive] += 1

    return dict(waits=len(boundaries) + len(hidden), completion_waits=len(boundaries), hidden_waits=len(hidden),
                observed_choices=len(choices), choice_groups={str(k): v for k, v in sorted(groups.items())},
                max_group=max(groups, default=0), terminal_checks=terminal, sample_ranges=len(samples),
                synchronizations=dict(raw_waits),
                copies={phase: {kind: dict(row) for kind, row in values.items()} for phase, values in copies.items()},
                kernels=kernels, by_live_rows={width: dict(row) for width, row in by_live_rows.items()})
