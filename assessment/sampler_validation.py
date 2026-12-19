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
# Frozen order is also the tie break. Host-side review needs no Torch installation.
VARIANTS = ("eager", "reuse", "compiled", "triton", "compiled-graph", "triton-graph")
# The offline reviewer runs without the learner, PyTorch or Triton installed.
DECODER_VARIANTS = (
    "rust-graph", "rust-bias", "rust-bias-graph", "rust-expanded-graph",
    "triton-expanded-graph", "triton-fused-graph",
)


def comparison_variants(manifest):
    expected = {3: VARIANTS, 4: DECODER_VARIANTS}.get(manifest.get("format"))
    if expected is None or manifest.get("variants") != list(expected):
        raise ValueError("variant order or comparison format changed")
    return expected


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
DRAW_DIGESTS = ("program_sha256", "start_rng_sha256", "final_rng_sha256", "draws_sha256", "attention_sha256")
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
            and by_budget["4"] >= 8 and by_budget["128"] >= 132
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
    legal = {"index", "zero", "one", "new_slot"}
    require(omitted["phase"] == "mask" and omitted["model"] == checks["identity"]
            and omitted["prefix"] == [vocabulary.index("body"), vocabulary.index("return")]
            and omitted["budget"] == 4 and omitted["remaining"] == 2 and omitted["rng_state"]
            and omitted["scores"] == list(range(len(vocabulary)))
            and all(type(value) is bool for value in before + after)
            and before == [word in legal for word in vocabulary]
            and after == [word in legal - {"one"} for word in vocabulary]
            and token == vocabulary.index("one") and omitted["selected"] == vocabulary.index("index"),
            "the deliberate omission did not reproduce the expected first difference")
    for mask, key in ((before, "expected_probabilities"), (after, "actual_probabilities")):
        probabilities = omitted[key]
        weights = [math.exp(score) if allowed else 0 for score, allowed in zip(omitted["scores"], mask, strict=True)]
        total = sum(weights)
        require(len(probabilities) == len(mask)
                and all(type(p) in (int, float) and math.isfinite(p) and (p == 0 if w == 0 else
                        p > 0 and math.isclose(p, w / total, rel_tol=2e-6))
                        for p, w in zip(probabilities, weights))
                and math.isclose(sum(probabilities), 1.0, abs_tol=2e-6),
                "the omission probabilities do not match the legal alternatives")


def draw_evidence(checks):
    panels, receipts = checks["identity"]["panels"], checks["draw_receipts"]
    if len(receipts) < len(panels):
        raise IncompleteEvidence("missing real-draw cases")
    require(len(receipts) == len(panels), "unexpected extra real-draw cases")
    for i, (panel, receipt) in enumerate(zip(panels, receipts, strict=True)):
        require(all(panel[key] == receipt[key] for key in CASE_FIELDS), f"real-draw inputs changed in case {i}")
        arms = receipt["arms"]
        if not {"reference", "repeat", "device"}.issubset(arms):
            raise IncompleteEvidence("missing reference repeat or device draws")
        reference = arms["reference"]
        for name, arm in arms.items():
            require(arm["backend"] == ("device" if name == "device" else "reference")
                    and dict(arm, backend="reference") == reference
                    and all(positive(arm[key]) for key in DRAW_COUNTS) and all(sha(arm[key]) for key in DRAW_DIGESTS)
                    and arm["start_rng_sha256"] == panel["start_rng_sha256"]
                    and len(arm["choice_widths"]) == arm["steps"] and sum(arm["choice_widths"]) == arm["tokens"]
                    and arm["choice_widths"][0] == len(panel["budgets"])
                    and arm["choice_widths"] == sorted(arm["choice_widths"], reverse=True)
                    and all(positive(width) for width in arm["choice_widths"])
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


def resume_release_evidence(row):
    first, buffered, fresh = (row[key] for key in ("first_pages", "buffered_pages", "fresh_pages"))
    require(len(first) == 1 and buffered and fresh
            and first + buffered == row["first_decode"]["pages"] and fresh == row["fresh_decode"]["pages"],
            "released model pages differ from the decoded page boundaries or rows")
    for key, version in (("first_decode", row["buffered_version"]), ("fresh_decode", row["fresh_version"])):
        sample = row[key]
        pages = sample["pages"]
        require(all(1 <= len(page) <= 8 and all(
            isinstance(entry, str) and entry and sha(prompt) and sha(program) and actual_version == version
            for entry, prompt, program, actual_version in page
        ) for page in pages) and sample["rows"] == sum(map(len, pages)),
            f"{key} does not account for each decoded model row")
    require(row["buffered_releases"] == sum(map(len, buffered)) and row["fresh_releases"] == sum(map(len, fresh)),
            "released model row counts differ from the ordered pages")
    require(row["at_save"]["weights_sha256"] != row["initial"]["weights_sha256"]
            and row["end"]["version"] == row["fresh_version"],
            "checkpoint did not advance weights or fresh work lost the final model version")
    for before, after, key, pages in (("initial", "at_save", "first_decode", first),
                                      ("at_save", "end", "fresh_decode", buffered + fresh)):
        a, b, decode = row[before], row[after], row[key]
        require(b["released_pages"] - a["released_pages"] == len(pages)
                and b["decoded_tokens"] - a["decoded_tokens"] == decode["tokens"]
                and b["decoder_steps"] - a["decoder_steps"] == decode["steps"],
                "release, token or decoder step deltas do not match decoded work")


def resume_evidence(checks):
    cases = checks["resume_receipts"]
    expected = {"uninterrupted": ("reference", "reference"), "reference-to-reference": ("reference", "reference"),
                "reference-to-device": MODES, "device-to-reference": MODES[::-1]}
    if checks.get("variant", "").endswith("-graph"):
        expected["device-uninterrupted"] = ("device", "device")
    require(set(cases) == set(expected), "missing independent reference control or writer switch")
    reference = cases["uninterrupted"]
    for name, backends in expected.items():
        row = cases[name]
        for key, backend in zip(("first_decode", "fresh_decode"), backends, strict=True):
            sample = row[key]
            require(sample["backend"] == backend and all(positive(sample[k]) for k in ("rows", "tokens", "steps"))
                    and all(sha(sample[k]) for k in ("inputs_sha256", "work_sha256")),
                    f"missing actual {backend} replay through {name} {key}")
        for key in ("initial", "at_save", "end"):
            run_state_evidence(row[key])
        resume_release_evidence(row)
        comparable = row | {key: dict(row[key], backend="reference") for key in ("first_decode", "fresh_decode")}
        require(comparable == reference and row["seed"] == 953
                and row["buffered_version"] == row["initial"]["version"]
                and row["fresh_version"] == row["at_save"]["version"] == row["buffered_version"] + 1
                and row["at_save"]["optimizer_steps"] == row["initial"]["optimizer_steps"] + 1
                and row["at_save"]["optimizer_sha256"] != row["initial"]["optimizer_sha256"]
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


def counter_delta(start, end, total, breakdown):
    before, after = start[breakdown], end[breakdown]
    counts = {key: after.get(key, 0) - before.get(key, 0)
              for key in sorted(before.keys() | after.keys()) if key != "from_generation"}
    increment = end[total] - start[total]
    require(increment >= 0 and all(n >= 0 for n in counts.values()), f"{total} counters reset")
    require(increment == sum(counts.values()), f"{total} disagrees with {breakdown}")
    return increment, counts


def failure_delta(start, end):
    return counter_delta(start, end, "worker_failures", "worker_failure_causes")


def source_error_delta(start, end):
    increment = end["source_errors"] - start["source_errors"]
    require(increment >= 0, "source-read error counter reset")
    require(not increment or bool(end["last_source_error"]), "source-read failures are missing their cause")
    return increment


def writer_samples(row, mode):
    writer = row["model_writer"]
    fallback, batches = writer["fallbacks"], writer["batches"]
    causes, last = writer["fallback_causes"], writer.get("last_fallback")
    require(type(fallback) is int and fallback >= 0 and all(type(n) is int and n >= 0 for n in batches.values())
            and all(positive(n) for n in causes.values()) and fallback == sum(causes.values())
            and (last is None or (isinstance(last, str) and causes.get(last, 0) > 0)),
            "writer fallback total disagrees with its reasons")
    require(all(key == mode or n == 0 for key, n in batches.items())
            and writer["used"] == (mode if batches.get(mode, 0) else None),
            "an unexpected backend sampled in the discovery arm")
    return writer


def discovery_window(arm):
    start, end = arm["start"], arm["end"]
    session = start["coordinator_timing"]["session_start_ns"]
    require(positive(session) and end["coordinator_timing"]["session_start_ns"] == session,
            "discovery endpoints span different sampler sessions")
    measures = window_accounting()["window"](start, end)
    seconds = measures["active_seconds"]
    tokens = end["decoded_tokens"] - start["decoded_tokens"]
    ns = phases_ns(end) - phases_ns(start)
    if not math.isfinite(seconds) or min(seconds, measures["proposals"], tokens, ns) <= 0:
        raise IncompleteEvidence("missing or nonpositive discovery denominator or sampler time")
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
                    source_errors=source_error_delta(start, end), whole_arm_source_errors=source_error_delta(arm["opening"], arm["after"]),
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


def correctness_subchecks(checks, manifest):
    evidence = {"grammar": lambda: grammar_evidence(checks, manifest), "draws": lambda: draw_evidence(checks),
                "resume": lambda: resume_evidence(checks), "faults": lambda: fault_evidence(checks)}

    def measured(name, verify):
        flag = checks.get(name)
        if flag is False:
            return status("failed", checks.get("failure") or f"{name} subcheck failed")
        if flag is not True:
            reason = checks.get("incomplete") if checks.get("failed_check") in (None, name) else None
            return status("incomplete", reason or f"{name} subcheck was not run")

        def test():
            verify_replay_identity(checks["identity"], manifest)
            verify()

        return checked_evidence(test)

    return {name: measured(name, verify) for name, verify in evidence.items()}


def checks_criteria(checks, manifest, *, subchecks=None):
    results = subchecks if subchecks is not None else correctness_subchecks(checks, manifest)
    parity = next((results[key] for key in ("draws", "resume") if results[key]["status"] == "failed"), None)
    if parity is None:
        parity = next((results[key] for key in ("draws", "resume") if results[key]["status"] == "incomplete"),
                      status("passed"))
    return {"SC-001": results["grammar"], "SC-002": parity, "SC-003": results["faults"]}


def verify_transfers(row, mode):
    choices, boundaries = row["choice_widths"], row["completion_widths"]
    expected = {}

    def copies(phase, direction, widths, bytes_per_row):
        expected[phase] = (direction, {str(width): dict(count=count, bytes=count * width * bytes_per_row)
                                       for width, count in Counter(widths).items()})

    if mode == "reference":
        copies("legality_upload", "HtoD", choices, 37)
        copies("completion", "DtoH", choices, 8)
    else:
        copies("completion", "DtoH", boundaries, 16)
        expected["final_history"] = ("DtoH", {str(choices[-1]): dict(count=1, bytes=choices[0] * row["steps"] * 8)})
    for phase, (direction, by_width) in expected.items():
        physical = row["transfers_by_width"].get(phase, {})
        actual = {width: kinds[direction] for width, kinds in physical.items() if direction in kinds}
        total = {key: sum(item[key] for item in by_width.values()) for key in ("count", "bytes")}
        if actual != by_width or row["copies"].get(phase, {}).get(direction) != total:
            raise IncompleteEvidence(f"missing or inconsistent {mode} {phase} {direction} transfers by live width")
    for phase in ("legality_upload", "completion", "final_history"):
        for direction in ("HtoD", "DtoH"):
            if (phase not in expected or expected[phase][0] != direction) and row["copies"].get(phase, {}).get(direction):
                raise IncompleteEvidence(f"unexpected {mode} {phase} {direction} transfers")


def trace_panel(trace, reference, *, tail=False, rust_control=False):
    for mode in MODES:
        row = trace[mode]
        warmup = row["warmup"]
        require(warmup["backend"] == mode and not warmup["fallback"]
                and all(warmup[key] == reference[key] for key in (*DRAW_COUNTS, "program_sha256")),
                f"{mode} trace warm-up changed the selected writer or its work")
        groups = {int(key): count for key, count in row["choice_groups"].items()}
        if (not groups or not all(positive(k) and positive(v) for k, v in groups.items())
                or not positive(row["kernels"]) or not positive(row["waits"]) or row["sample_ranges"] != 1
                or row["terminal_checks"] != 1 or row["completion_waits"] != row["scheduled_completion_waits"]
                or row["waits"] != row["completion_waits"] + row["hidden_waits"]
                or sum(length * count for length, count in groups.items()) != row["observed_choices"]
                or row["steps"] != row["observed_choices"] or row["max_group"] != max(groups)
                or len(row["completion_widths"]) != row["completion_waits"]
                or not sha(row["trace_sha256"]) or not row["by_live_rows"]
                or not row["host_width_counts"] or not positive(row["peak_extra_allocated_bytes"])):
            raise IncompleteEvidence(f"required ROCm sample, choice, wait or kernel events missing for {mode}")
        require(all(row[key] == reference[key] for key in (*DRAW_COUNTS, "program_sha256", "choice_widths")),
                f"{mode} trace changed work, live widths or programs")
        # The second arm is always named "device" in the replay schema. Rust
        # controls still upload legal masks and read back each selected token.
        if mode == "reference" or rust_control:
            if row["completion_widths"] != row["choice_widths"] or row["max_group"] != 1:
                raise IncompleteEvidence("reference completion checks do not cover each observed choice")
            if rust_control:
                require(row["grammar_storage_bytes"] == 0, "unexpected device grammar allocation in Rust trial")
            verify_transfers(row, "reference")
        else:
            if not positive(row["grammar_storage_bytes"]):
                raise IncompleteEvidence("missing device grammar allocation")
            verify_transfers(row, mode)
        if tail and (not positive(row["host_width_counts"].get("decode_rows_1_steps"))
                     or not positive(row["host_width_counts"].get("decode_rows_1_compacted_bytes"))
                     or not positive(row["host_width_counts"].get("decode_rows_1_compaction_ns"))
                     or not positive(row["by_live_rows"].get("1", {}).get("kernels"))):
            raise IncompleteEvidence(f"missing traced final-row compaction for {mode}")


def trace_panels(trace):
    ordinary = trace["ordinary"]
    if len(ordinary) != 4:
        raise IncompleteEvidence("all four frozen ordinary traces are required")
    return [("", ordinary[0]), *((f".ordinary-{i}", row) for i, row in enumerate(ordinary[1:], 1)),
            (".tail", trace["tail"])]


def trace_evidence(trace, checks):
    require(trace["identity"] == checks["identity"], "trace inputs differ from fixed checks")
    receipts = checks["draw_receipts"]
    for index, (suffix, panel) in enumerate(trace_panels(trace)):
        control = receipts[-1 if suffix == ".tail" else index]
        trace_panel(panel, control["arms"]["reference"], tail=suffix == ".tail",
                    rust_control=checks.get("variant", "").startswith("rust-"))


def compiler_evidence(payload, checks):
    require(payload["identity"] == checks["identity"] and payload["timing_variant"] == "eager",
            "compiler diagnostic used different inputs or changed the selected writer")
    eager, compiled = payload["eager"], payload["compiled"]
    require(eager["status"] == "passed", eager.get("reason") or "selected eager diagnostic failed")
    controls = checks["draw_receipts"]
    controls = [*controls[:4], controls[-1]]
    if len(eager["cases"]) != len(controls):
        raise IncompleteEvidence("selected eager diagnostic omitted a frozen case")
    for row, control in zip(eager["cases"], controls, strict=True):
        require(row["backend"] == "device" and not row["fallback"] and positive(row["elapsed_ns"])
                and all(row[key] == control[key] for key in CASE_FIELDS)
                and all(row[key] == control["arms"]["device"][key] for key in (*DRAW_COUNTS, "program_sha256")),
                "selected eager diagnostic fell back or changed the frozen work")
    if compiled["status"] in ("unavailable", "rejected") and compiled["reason"]:
        return
    if compiled["status"] != "measured" or not compiled["builds"]:
        raise IncompleteEvidence("the optional compiler build timings are unavailable")
    cold_operations = set()
    for b in compiled["builds"]:
        require(b["complete"] is True and positive(b["elapsed_ns"]) and positive(b["live_rows"])
                and b["operation"] in ("options", "advance") and 0 <= b["case"] < len(controls)
                and b["kind"] == ("recompile" if b["operation"] in cold_operations else "cold")
                and b["phase"] in ("first use", "parity", "warm"), "invalid compiler graph timing")
        cold_operations.add(b["operation"])
    for phase in ("first use", "warm"):
        calls = [row for row in compiled["calls"] if row["phase"] == phase]
        require([row["case"] for row in calls] == list(range(len(controls))), "compiler calls omitted a frozen case")
        for call, control in zip(calls, controls, strict=True):
            compilation = sum(b["elapsed_ns"] for b in compiled["builds"]
                              if b["phase"] == phase and b["case"] == call["case"])
            require(call["backend"] == "device" and not call["fallback"] and positive(call["elapsed_ns"])
                    and call["compilation_ns"] == compilation and compilation <= call["elapsed_ns"]
                    and all(call[key] == control["arms"]["device"][key] for key in (*DRAW_COUNTS, "program_sha256")),
                    "compiler call and graph timings disagree")
    require(compiled["guard_failures"] == compiled["final_counts"]["guard_failures"]
            - compiled["initial_counts"]["guard_failures"] >= 0, "compiler guard counts disagree")


def compiler_decision(payload, checks):
    if payload is None:
        return status("incomplete", "selected eager diagnostic missing")
    return stage_problem(payload) or checked_evidence(lambda: compiler_evidence(payload, checks))


def decoder_execution(stage, payload, name):
    """Distinguish a requested optimization from actual execution on the fixed workload."""
    runtime = payload["runtime"]
    rust = name.startswith("rust-")
    graph = name.endswith("-graph")
    expanded = name in ("rust-expanded-graph", "triton-expanded-graph", "triton-fused-graph")
    fused = name == "triton-fused-graph"
    bias = name != "rust-graph"
    require(runtime["grammar_backend"] == ("rust" if rust else "triton"),
            "decoder trial ran a different grammar")
    require(runtime["expanded_replays"] == (runtime["graph_replays"] if expanded else 0),
            "decoder graph scope changed")
    if stage == "checks":
        require((positive(runtime["bias_builds"]) if bias else runtime["bias_builds"] == 0)
                and (positive(runtime["fused_choices"]) if fused else runtime["fused_choices"] == 0),
                "missing or unexpected decoder bias or fusion")
        return
    if stage == "trace":
        calls = []
        for _, panel in trace_panels(payload):
            row = panel["device"]
            steps = row["steps"]
            for arm in panel.values():
                dispatch = arm["dispatch"]
                require(sum(dispatch["graph_kernel_counts"].values()) == arm["graph_launches"]
                        and all(math.isfinite(dispatch[key]) and dispatch[key] >= 0
                                for key in ("grammar_launch_us", "grammar_kernel_us")),
                        "decoder dispatch summary is inconsistent")
            require(panel["reference"]["graph_launches"] == 0
                    and row["graph_launches"] == (2 * (steps - 1) if graph else 0),
                    "trace graph launches do not match decoder layers")
            for phase in ("grammar_mask", "grammar_step"):
                require(row["kernels_by_phase"].get(phase, 0) == (0 if rust else steps),
                        "trace grammar launches do not match the selected writer")
            calls.extend((steps, steps))  # Warm-up and one traced call per case.
    else:
        if not payload["pairs"]:
            raise IncompleteEvidence("missing warmed pairs")
        calls = [c["steps"] for c in payload["pairs"][0]["device"]["cases"]]
        calls.extend(c["steps"] for pair in payload["pairs"] for c in pair["device"]["cases"])
    require(runtime["bias_builds"] == (len(calls) if bias else 0)
            and runtime["fused_choices"] == (sum(calls) if fused else 0)
            and runtime["graph_replays"] == (2 * (sum(calls) - len(calls)) if graph else 0),
            "decoder execution counts differ from the warm-up and measured batches")


def variant_evidence(stage, payload, manifest):
    """Require the requested path to have run in each isolated process."""
    if "variants" not in manifest or stage_problem(payload):
        return
    name = manifest["timing_variant"]
    runtime = payload["runtime"]
    require(name in comparison_variants(manifest) and payload["variant"] == runtime["variant"] == name,
            "variant differs from the pinned implementation")
    if name in DECODER_VARIANTS:
        decoder_execution(stage, payload, name)
    if name not in ("eager", "rust-graph", "rust-bias"):
        require(positive(runtime["index_uploads"]), "compaction buffer was never used")
    elif name in DECODER_VARIANTS:
        require(runtime["index_uploads"] == 0, "unexpected pinned compaction")
    if name.endswith("-graph"):
        require(all(positive(runtime[k]) for k in ("captures", "capture_ns", "graph_replays")),
                "missing captured decoder execution")
    else:
        require(runtime["graph_replays"] == runtime["captures"] == runtime["capture_ns"] == 0,
                "unexpected graph replay")
    if name.startswith("compiled"):
        builds = runtime["builds"]
        require({b["operation"] for b in builds} == {"direct_mask", "advance_column"}
                and all(positive(b["elapsed_ns"]) for b in builds), "missing compiler build evidence")
    else:
        require(not runtime["builds"], "unexpected compilation")
    if name.startswith("triton"):
        require(isinstance(runtime["triton"], str) and runtime["triton"], "missing Triton version")
        kernels = runtime["kernels"]
        mask = "legal_scores" if name == "triton-fused-graph" else "legal"
        require(set(kernels) == {mask, "advance"} and all(
            isinstance(ids, list) and ids and all(isinstance(k, str) and k for k in ids)
            for ids in kernels.values()), "missing compiled Triton kernel identities")
        if stage == "fixed":
            require(kernels == payload["warmed_kernels"], "new Triton specialization during warmed timing")
    if stage == "fixed":
        require(positive(payload["warmup_ns"]) and payload["timed_builds"] == payload["timed_captures"] == 0,
                "compilation or graph capture during warmed timing")


def variant_decision(stages, manifest):
    def verify():
        for key in ("checks", "trace", "fixed"):
            if key in stages:
                variant_evidence(key, stages[key], manifest)
        if manifest["timing_variant"].startswith("triton"):
            runtimes = [stages[key]["runtime"] for key in ("checks", "trace", "fixed")
                        if key in stages and not stage_problem(stages[key])]
            require(len({row["triton"] for row in runtimes}) <= 1, "Triton changed between stages")

    return checked_evidence(verify)


def fixed_evidence(trace, replay, checks, manifest):
    trace_evidence(trace, checks)
    if manifest.get("fixed_replay") != checks["identity"]:
        raise IncompleteEvidence("fixed replay was not frozen before timing")
    require(replay["identity"] == checks["identity"] and replay["variant"] == manifest["timing_variant"]
            and replay["variant"] in (comparison_variants(manifest) if "variants" in manifest else ("eager",)),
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
            if len(timing) < len(replayed):
                raise IncompleteEvidence("timing omitted a frozen case")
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
                if manifest.get("timing_variant", "").startswith("rust-"):
                    require(case["waits"] == case["steps"] and case["max_group"] == 1,
                            "Rust control must read back every choice")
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

    rust_control = manifest.get("timing_variant", "").startswith("rust-")

    def observed_waits():
        trace_evidence(trace, checks)
        ordinary = trace["ordinary"]
        trace_waits = {mode: Fraction(sum(panel[mode]["waits"] for panel in ordinary),
                                      sum(panel[mode]["steps"] for panel in ordinary)) for mode in MODES}
        if not rust_control:
            require(max(panel["device"]["max_group"] for panel in ordinary) >= 2
                    and trace_waits["device"] < trace_waits["reference"],
                    "ordinary traces did not show fewer waits with successive device choices")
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
                    observed_device_choice_groups=[panel["device"]["choice_groups"] for panel in trace["ordinary"]])

    outcome = checked_evidence(measure)
    if outcome["status"] == "passed" and rust_control:
        # Always collect the diagnostic timings, but SC-004 cannot pass.
        outcome.update(status="failed", control=True, reason="Rust control reads back every choice")
    elif outcome["status"] == "passed" and (outcome["median_savings_percent"] <= 0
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
    policies = manifest["device"]["discovery"]
    policy_fields = ("discovery_policy", "qualification_policy", "independent_draw_rate")
    period = first["settings_history"][-1]
    effective_settings = workload | {key: value for key, value in policies.items() if key != "qualification_policy"}
    require(positive(period["from_generation"]) and period["from_generation"] <= pin["save_generation"] + 1
            and period["settings"] == effective_settings, "effective discovery settings period differs from the pinned policies")
    live = (first, start, end, after)
    session = first["coordinator_timing"]["session_start_ns"]
    require(positive(session) and all(
        row["coordinator_timing"]["session_start_ns"] == session
        and row["coordinator_timing"]["monotonic_ns"] >= session
        and row["settings_history"] == first["settings_history"]
        and all(row[key] == policies[key] for key in policy_fields)
        and all(row["discovery_clock"][key] == first["discovery_clock"][key] for key in ("from_generation", "scope"))
        for row in live), "live session, policy or active clock period changed")
    require(start["elapsed_seconds"] - first["elapsed_seconds"] >= settings["warmup_seconds"]
            and start["training_metrics"]["optimizer_steps"] > first["training_metrics"]["optimizer_steps"],
            "missing warm-up time or optimizer work")
    for index, row in enumerate(live):
        if row is not after or "requested" in row["model_writer"]:
            require(row["model_writer"]["requested"] == mode, "live writer request changed")
        writer = writer_samples(row, mode)
        previous = live[index - 1] if index else opening
        source_error_delta(previous, row)
        failure_delta(previous, row)
        _, all_causes = failure_delta(opening, row)
        old_timeouts = {digest(item) for item in opening.get("timeout_receipts", [])}
        new_timeouts = Counter(item["cause"] for item in row.get("timeout_receipts", []) if digest(item) not in old_timeouts)
        require(all(count <= all_causes.get(cause, 0) for cause, count in new_timeouts.items()),
                "recorded timeout is missing from the cumulative worker counters")
        if index:
            counter_delta(previous["model_writer"], writer, "fallbacks", "fallback_causes")
            require(writer["batches"].get(mode, 0) >= previous["model_writer"]["batches"].get(mode, 0)
                    and row["elapsed_seconds"] >= previous["elapsed_seconds"]
                    and row["coordinator_timing"]["monotonic_ns"] >= previous["coordinator_timing"]["monotonic_ns"]
                    and all(row["discovery_clock"][name] >= previous["discovery_clock"][name]
                            for name in ("active_seconds", "save_stalls")),
                    "live writer counters or discovery clocks moved backwards")
    require(end["model_writer"]["batches"].get(mode, 0) > start["model_writer"]["batches"].get(mode, 0),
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
    require(arm["shutdown"]["exit_code"] == 0 and arm["shutdown"]["cleanup_complete"] is True,
            "trainer did not exit and clean up successfully")
    require(reopen["backend"] == mode and reopen["workload"] == workload, "reopen used different writer or workload settings")
    if "variants" in manifest:
        variant = manifest["timing_variant"] if mode == "device" else "eager"
        require(reopen["variant"] == variant and all(row["model_writer"]["variant"] == variant for row in live),
                "live or reopened writer variant differs from fixed trial")
        if variant.endswith("-graph"):
            require(end["model_writer"]["graph_replays"] > start["model_writer"]["graph_replays"],
                    "discovery did not replay the selected decoder graph")
        if variant in DECODER_VARIANTS:
            start_writer, end_writer = start["model_writer"], end["model_writer"]
            require(variant.startswith("triton-") and end_writer["grammar_backend"] == "triton"
                    and end_writer["bias_builds"] > start_writer["bias_builds"]
                    and end_writer["expanded_replays"] > start_writer["expanded_replays"]
                    and (end_writer["fused_choices"] > start_writer["fused_choices"]
                         if variant == "triton-fused-graph" else end_writer["fused_choices"] == 0),
                    "discovery did not exercise the selected decoder operations")
    if workload["cross_target_matching"]:
        require(reopen["visible_index"]["revision"] == pin["catalog_revision"], "reopen used a different visible index")
    index = arm["visible_index"]
    expected_recovery = {"unused"} if not workload["cross_target_matching"] else {"reused", "built"}
    require(index["copy"] == settings["inputs"]["visible_index"]["policy"]
            and index["recovery"] in expected_recovery and (index["recovery"] != "reused" or index["copy"] == "copied"),
            "visible-index reuse policy differs from the manifest")
    require(bool(arm["lifecycle"]) and isinstance(arm["pauses"], list), "missing lifecycle or pause evidence")
    metrics = discovery_window(arm)
    require(metrics["active_seconds"] >= settings["system_seconds"], "active discovery window was too short")
    durations = arm["durations"]
    require(all(type(durations[key]) in (int, float) and math.isfinite(durations[key]) and durations[key] >= 0
                for key in ("before_status_seconds", "after_status_seconds", "final_drain_seconds",
                            "final_publication_seconds", "bundle_verification_seconds", "stop_to_exit_seconds", "reopen_seconds"))
            and durations["reopen_seconds"] == reopen["elapsed_seconds"]
            and durations["recovery_seconds"] == first["recovery_seconds"],
            "invalid recovery, shutdown or reopen durations")
    return dict(metrics, lifecycle_seconds=durations, settings_period_sha256=digest(first["settings_history"]))


def arm_disqualifications(record):
    rows = record["endpoints"]
    reasons = [record["reason"]] if record["status"] == "failed" else []
    opening = rows.get("opening", {})
    old_timeouts = {digest(item) for item in opening.get("timeout_receipts", [])}
    observed = [row for name, row in rows.items() if name != "opening"]
    if any(row.get("worker_failures", 0) > opening.get("worker_failures", 0)
           or any(count > opening.get("worker_failure_causes", {}).get(cause, 0)
                  for cause, count in row.get("worker_failure_causes", {}).items() if cause != "from_generation")
           or any(digest(item) not in old_timeouts for item in row.get("timeout_receipts", [])) for row in observed):
        reasons.append("new worker failure")
    if any(row.get("model_writer", {}).get("fallbacks", 0) > 0
           or row.get("model_writer", {}).get("last_fallback")
           or any(row.get("model_writer", {}).get("fallback_causes", {}).values()) for row in observed):
        reasons.append("writer fallback")
    if any(row.get("source_errors", 0) > opening.get("source_errors", 0) for row in observed):
        reasons.append("new source-read failure")
    shutdown_code = record.get("shutdown", {}).get("exit_code")
    if record.get("publication_outcome", {}).get("complete") is False or shutdown_code not in (None, 0):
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
    index_recovery, effective_periods = set(), set()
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
        effective_periods.update(row["settings_period_sha256"] for row in metrics.values())
        r, c = (Fraction(v["proposals"]) / Fraction(str(v["active_seconds"])) for v in metrics.values())
        gain = 100 * (c - r) / r
        pairs.append(dict(index=index, order=pair["order"], arms=metrics, gain_percent=float(gain)))
        rates.append(r)
        gains.append(gain)
        if gain <= 0:
            failed.append(f"pair {index}: gain was not positive")
        for mode, row in metrics.items():
            if row["whole_arm_worker_failures"] or row["writer_fallbacks"] or row["whole_arm_source_errors"]:
                failed.append(f"pair {index} {mode}: worker failure, writer fallback or source-read failure")
    if len(gains) < 3:
        return status("failed" if failed else "incomplete", (failed or incomplete or ["discovery gains unavailable"])[0],
                      pairs=pairs, failures=failed, incomplete=incomplete)
    spread = 100 * (max(rates) - min(rates)) / median(rates)
    gain = median(gains)
    if len(index_recovery) != 1:
        failed.append("discovery arms used different visible-index recovery")
    if len(effective_periods) != 1:
        failed.append("discovery arms used different settings periods")
    if gain <= max(2, spread):
        failed.append("median gain did not exceed both 2% and reference spread")
    return status("failed" if failed else "passed", failed[0] if failed else None,
                  pairs=pairs, failures=failed, median_gain_percent=float(gain),
                  reference_spread_percent=float(spread))


def superseded_failures(stages, manifest, attempts):
    """Re-evaluate the archived measurements with their original dependencies."""
    records = {row.get("receipt_sha256"): row for row in attempts if row.get("receipt_sha256") and "payload" in row}
    failures = []

    def retain(attempt, criterion, result, **metrics):
        if result["status"] == "failed":
            failures.append(dict(stage=attempt["stage"], attempt=attempt["attempt"],
                                 criterion=criterion, reason=result["reason"], **metrics))

    for attempt in records.values():
        stage, payload = attempt["stage"], attempt["payload"]
        inputs = {name: records.get(receipt, {}).get("payload", {}) for name, receipt in attempt["depends"].items()}
        if stage != "pair3" and payload == stages.get(stage) and all(value == stages.get(key) for key, value in inputs.items()):
            continue
        if stage == "checks":
            criteria = checks_criteria(payload, manifest)
            for criterion, result in criteria.items():
                retain(attempt, criterion, result)
            if not any(row["status"] == "failed" for row in criteria.values()):
                retain(attempt, "SC-002", stage_problem(payload) or status("passed"))
        elif stage in ("trace", "fixed"):
            trace = payload if stage == "trace" else inputs.get("trace")
            fixed = payload if stage == "fixed" else None
            retain(attempt, "SC-004", fixed_decision(trace, fixed, inputs.get("checks", {}), manifest))
        elif stage == "compiler":
            retain(attempt, "SC-004", compiler_decision(payload, inputs.get("checks", {})))
        elif stage.startswith("pair"):
            trial = {stage: payload}
            # Pair receipts chain the trials, so a completed three-pair
            # result can also be reviewed against its own reference spread.
            previous = attempt
            for index in range(int(stage[-1]) - 1, 0, -1):
                name = f"pair{index}"
                previous = records.get(previous["depends"].get(name))
                if previous is None:
                    break
                trial[name] = previous["payload"]
            if all(value == stages.get(key) for key, value in trial.items()):
                continue
            result = discovery_decision(trial, manifest, ())
            measured = next((p for p in result.get("pairs", []) if p["index"] == int(stage[-1])), None)
            metrics = {key: result[key] for key in ("median_gain_percent", "reference_spread_percent") if key in result}
            if measured:
                metrics["gain_percent"] = measured["gain_percent"]
            retain(attempt, "SC-005", result, **metrics)
    return failures


def decision(stages, manifest=None, attempts=()):
    manifest = manifest or {}
    checks = stages.get("checks", {})
    subchecks = correctness_subchecks(checks, manifest)
    process = stage_problem(checks) or (status("passed") if checks else status("incomplete", "checks were not run"))
    criteria = checks_criteria(checks, manifest, subchecks=subchecks)
    compiler = (variant_decision(stages, manifest) if "variants" in manifest
                else compiler_decision(stages.get("compiler"), checks))
    timing = fixed_decision(stages.get("trace"), stages.get("fixed"), checks, manifest)
    # A control's unavoidable wait-gate miss cannot mask incomplete execution evidence.
    if timing.get("control") and compiler["status"] != "passed":
        criteria["SC-004"] = compiler
    else:
        criteria["SC-004"] = next((row for row in (compiler, timing) if row["status"] == "failed"),
                                  compiler if compiler["status"] != "passed" else timing)
    criteria["SC-005"] = discovery_decision(stages, manifest, attempts)
    history = superseded_failures(stages, manifest, attempts)
    for row in history:
        current = criteria[row["criterion"]]
        if current["status"] != "failed":
            current.update(status="failed", reason=f"{row['stage']} ({row['attempt']}): {row['reason']}")
    seals = stages.get("input_recheck")
    accepted = (process["status"] == "passed" and seals is True
                and all(value["status"] == "passed" for value in criteria.values()))
    return dict(decision="recommend-device" if accepted else "keep-reference", criteria=criteria,
                subchecks=subchecks, checks_process=process, superseded_failures=history, input_recheck=seals)


TRACE_PHASES = {
    "prefill": "setup",
    "grammar_mask": "grammar_mask",
    "grammar_step": "grammar_step",
    "decode_mask_upload": "legality_upload",
    "decode_choice_readback": "completion",
    "decode_boundary": "completion",
    "decode_compaction_indices": "compaction",
    "cache_compaction": "compaction",
    "decode_final_history": "final_history",
    "harness_fence": "harness_fence",
}
HIP_COPY_KINDS = {"1": "HtoD", "2": "DtoH", "3": "DtoD"}


class IncompleteEvidence(ValueError):
    """An unavailable measurement can be retried on the same inputs."""


def summarize_trace(events, *, decoder=False):
    """Attribute device work at its launch and count waits in the sampler's host ranges."""
    from bisect import bisect_right

    def lane(event):
        return event.get("pid"), event.get("tid")

    def stop(event):
        return event["ts"] + event.get("dur", 0)

    def category(event):
        return event.get("cat", "").lower()

    events = sorted((event for event in events if event.get("ph") == "X"), key=lambda event: event["ts"])
    annotations = [event for event in events if event["name"].startswith("oeis.")
                   and category(event) in ("user_annotation", "cpu_user_annotation")]
    samples = [event for event in annotations if event["name"] == "oeis.sample"]
    if not samples:
        raise IncompleteEvidence("trace lacks a host sampler range")
    clocks = []
    for sample in samples:
        inside = [e for e in annotations if lane(e) == lane(sample) and sample["ts"] <= e["ts"] < stop(sample)]
        choices = [stop(e) for e in inside if e["name"] == "oeis.decode_choice"]
        widths = [(e["ts"], e["name"].rsplit(".", 1)[1]) for e in inside if e["name"].startswith("oeis.decode_live.")]
        if not choices or not widths:
            raise IncompleteEvidence("trace lacks observed choice or live-width markers")
        phases = [(e["ts"], stop(e), TRACE_PHASES[e["name"][5:]]) for e in inside if e["name"][5:] in TRACE_PHASES]
        clocks.append((choices, widths, [at for at, _ in widths], phases))
    fences = [e for e in annotations if e["name"] == "oeis.harness_fence" and any(
        lane(e) == lane(sample) and stop(sample) <= e["ts"] for sample in samples)]

    def context(event):
        at = event["ts"]
        for i, sample in enumerate(samples):
            if lane(event) == lane(sample) and sample["ts"] <= at < stop(sample):
                _, widths, times, phases = clocks[i]
                phase, region = next(((label, start) for start, end, label in phases if start <= at < end),
                                     ("decode", None))
                edge = bisect_right(times, at) - 1
                return i, phase, region, widths[edge][1] if edge >= 0 else "prefill"
        fence = next((e for e in fences if lane(e) == lane(event) and e["ts"] <= at < stop(e)), None)
        return (None, "harness_fence", fence["ts"], "outside") if fence else (None, "outside", None, "outside")

    def external(event):
        args = event.get("args", {})
        return args.get("External id", args.get("external_id"))

    dependencies = {}
    for e in events:
        parent = external(e)
        if parent is not None and category(e) == "cpu_op" and context(e)[0] is not None:
            dependencies[parent] = e

    raw_waits, boundaries, hidden = Counter(), {}, {}
    copies = defaultdict(lambda: defaultdict(Counter))
    transfers_by_width = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    by_live_rows = defaultdict(Counter)
    launches, transfers, runtime_copies = {}, {}, {}
    graph_launches = 0
    graph_nodes = {}
    grammar_launch_us = grammar_kernel_us = 0.0
    launch_count, kernels_by_phase = Counter(), Counter()

    def record_copy(phase, width, direction, size):
        rows = (copies[phase][direction], transfers_by_width[phase][width][direction])
        for row in rows:
            row["count"] += 1
        by_live_rows[width][direction + "_copies"] += 1
        if isinstance(size, (int, float)):
            for row in rows:
                row["bytes"] += size
            by_live_rows[width][direction + "_bytes"] += size

    for event in events:
        name, at, args = event["name"].lower(), event["ts"], event.get("args", {})
        cat = category(event)
        if not (name.startswith(("hip", "cuda")) and ("runtime" in cat or "driver" in cat)):
            continue
        sample, phase, region, width = context(event)
        if phase == "outside" and (parent := dependencies.get(external(event))) is not None and parent["ts"] <= at < stop(parent):
            sample, phase, region, width = context(parent)
        if phase == "outside":
            continue
        correlation = args.get("correlation")
        if "graphlaunch" in name and sample is not None:
            graph_launches += 1
            if correlation is not None:
                graph_nodes[correlation] = 0
            launch_count[sample] += 1
            by_live_rows[width]["graph_launches"] += 1
        if "launchkernel" in name and sample is not None:
            launch_count[sample] += 1
            if correlation is not None:
                launches[correlation] = phase, width
                if phase in ("grammar_mask", "grammar_step"):
                    grammar_launch_us += event.get("dur", 0)
            by_live_rows[width]["launches"] += 1
        if "memcpy" in name and correlation is not None:
            transfers[correlation] = phase, width
            if name.startswith("hip"):
                direction = HIP_COPY_KINDS.get(str(args.get("kind")))
                size = args.get("bytes", args.get("Bytes"))
                if direction and positive(size):
                    runtime_copies[correlation] = direction, size
        if "synchronize" in name or ("memcpy" in name and "async" not in name):
            raw_waits[phase] += 1
            if sample is not None and phase == "completion":
                boundaries.setdefault((sample, region), (at, width))
            elif sample is not None and phase in ("decode", "legality_upload", "compaction",
                                                  "grammar_mask", "grammar_step"):
                choices = clocks[sample][0]
                key = sample, phase, region, bisect_right(choices, at), launch_count[sample]
                hidden.setdefault(key, at)

    kernels = 0
    for event in events:
        args = event.get("args", {})
        correlation = args.get("correlation")
        cat = category(event)
        if cat == "kernel" and correlation in graph_nodes:
            graph_nodes[correlation] += 1
        if cat == "kernel" and correlation in launches:
            phase, width = launches[correlation]
            if phase in ("grammar_mask", "grammar_step"):
                grammar_kernel_us += event.get("dur", 0)
            kernels += 1
            kernels_by_phase[phase] += 1
            by_live_rows[width]["kernels"] += 1
            by_live_rows[width]["kernel_us"] += event.get("dur", 0)
        if cat == "gpu_memcpy" and correlation in transfers:
            runtime_copies.pop(correlation, None)
            phase, width = transfers[correlation]
            match = re.search(r"[HD]to[HD]", event["name"], re.I)
            direction = next((key for key in ("HtoD", "DtoH", "DtoD") if match and key.lower() == match[0].lower()),
                             "unknown")
            record_copy(phase, width, direction, args.get("bytes", args.get("Bytes")))

    # Some ROCm transfers appear only as HIP API events with explicit copy arguments.
    for correlation, (direction, size) in runtime_copies.items():
        phase, width = transfers[correlation]
        record_copy(phase, width, direction, size)

    groups, terminal = Counter(), 0
    choice_widths, completion_widths = [], []
    for sample, (choices, widths, times, _) in enumerate(clocks):
        completed = sorted((at, width) for (i, _), (at, width) in boundaries.items() if i == sample)
        if choices[0] < times[0] or any(not width.isdecimal() for _, width in completed):
            raise IncompleteEvidence("a traced choice or completion has no live-width marker")
        completion_widths.extend(int(width) for _, width in completed)
        choice_widths.extend(int(widths[bisect_right(times, at) - 1][1]) for at in choices)
        waits = [(at, "completion") for at, _ in completed]
        waits += [(at, "hidden") for (i, *_), at in hidden.items() if i == sample]
        if completed and completed[-1][0] >= choices[-1]:
            terminal += 1
        consecutive = 0
        for _, kind in sorted(waits + [(at, "choice") for at in choices]):
            if kind == "choice":
                consecutive += 1
            elif consecutive:
                groups[consecutive] += 1
                consecutive = 0
        if consecutive:
            groups[consecutive] += 1

    details = {}
    if decoder:
        # A missing graph correlation means unobserved nodes, not zero GPU work.
        histogram = Counter(graph_nodes.values())
        histogram[0] += graph_launches - len(graph_nodes)
        details["dispatch"] = dict(
            graph_kernel_counts={str(n): count for n, count in histogram.items() if count},
            grammar_launch_us=grammar_launch_us, grammar_kernel_us=grammar_kernel_us,
        )
    return dict(**details, waits=len(boundaries) + len(hidden), completion_waits=len(boundaries), hidden_waits=len(hidden),
                observed_choices=len(choice_widths), choice_groups={str(k): v for k, v in sorted(groups.items())},
                choice_widths=choice_widths, completion_widths=completion_widths,
                max_group=max(groups, default=0), terminal_checks=terminal, sample_ranges=len(samples),
                synchronizations=dict(raw_waits),
                copies={phase: {kind: dict(row) for kind, row in values.items()} for phase, values in copies.items()},
                transfers_by_width={phase: {width: {kind: dict(row) for kind, row in directions.items()}
                                            for width, directions in widths.items()}
                                    for phase, widths in transfers_by_width.items()},
                kernels=kernels, kernels_by_phase=dict(kernels_by_phase), graph_launches=graph_launches,
                by_live_rows={width: dict(row) for width, row in by_live_rows.items()})
