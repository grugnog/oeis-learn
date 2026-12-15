"""Reproducible reference/device comparisons for Spec 005."""

from contextlib import closing
import hashlib
import json
from math import isfinite
from pathlib import Path
import random

import torch

from oeis_learn import _native
from oeis_learn.learning import Learner, compact_model, compact_weights_digest
from oeis_learn.state import load_checkpoint, open_reader, publication, saved_status, validate_model_publication
from oeis_learn.writer import VOCAB

from .collector import atomic_output, file_digest


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_model(state):
    """Check the selected compact model against its durable publication."""
    state = Path(state)
    status = saved_status(state)
    generation = status["save_generation"]
    model_file = state / f"model-{generation:08d}.pt"
    with closing(open_reader(state)) as db:
        receipt, summary, bundle = publication(db, generation)
        if model_file.is_file() and summary.get("compact_weights_sha256"):
            model = torch.load(model_file, map_location="cpu", weights_only=True)
        else:
            saved = load_checkpoint(state / bundle, receipt["checkpoint_digest"])
            if (saved["generation"], saved["revision"]) != (generation, receipt["catalog_revision"]):
                raise ValueError("sampler checkpoint differs from its publication")
            model = compact_model(saved["learner"], receipt)
        if summary.get("compact_weights_sha256"):
            validate_model_publication(db, model)
    return model


def visible_prompts(catalog, revision, count):
    reader = _native.CatalogReader(str(catalog))
    if reader.revision != revision:
        raise ValueError("sampler catalog differs from the publication")
    prompts, cursor = [], ""
    while len(prompts) < count:
        page = json.loads(reader.page(cursor, min(128, count - len(prompts))))
        if not page:
            raise ValueError(f"only {len(prompts)} usable prompts in the pinned catalog")
        prompts.extend(row["prompt"] for row in page if row["prompt"] is not None)
        cursor = page[-1]["entry"]
    return prompts


def fixed_cases(prompts):
    if len(prompts) < 256:
        raise ValueError("the replay panel needs 256 ordered prompts")
    rng = random.Random(9517)
    cases = [("ordinary", prompts[start:start + 64],
              [min(128, 4 + int(rng.expovariate(1 / 16))) for _ in range(64)])
             for start in range(0, 256, 64)]
    cases.extend([
        ("partial", prompts[:7], [4, 8, 12, 20, 36, 64, 128]),
        ("singleton", prompts[:1], [128]),
        ("simultaneous", prompts[:8], [4] * 8),
        ("tail", prompts[:64], [4] * 31 + [128] + [4] * 32),
    ])
    return cases


def prepare(state, catalog, device):
    model = read_model(state)
    learner = Learner(device)
    learner.load_compact(model)
    prompts = visible_prompts(catalog, model["publication"]["catalog_revision"], 256)
    cases = []
    for index, (kind, rows, budgets) in enumerate(fixed_cases(prompts)):
        memory, padding = learner.encode(rows)
        case = dict(kind=kind, prompts=rows, budgets=budgets, seed=95000 + index,
                    memory=memory, padding=padding)
        if kind == "tail":
            # Freeze a real reference seed where row 31 survives the first EOS.
            for seed in range(case["seed"], case["seed"] + 64):
                case["seed"] = seed
                if sample_case(learner.writer, case, "reference")["steps"] > 4:
                    break
            else:
                raise ValueError("could not freeze a real late-middle-row replay")
        cases.append(case)
    def tensor_digest(tensor):
        values = tensor.detach().cpu().contiguous().view(torch.uint8).flatten()
        return hashlib.sha256(bytes(values.tolist())).hexdigest()

    panels = [dict(kind=case["kind"], seed=case["seed"], budgets=case["budgets"],
                   entries=[row["entry"] for row in case["prompts"]],
                   memory_sha256=tensor_digest(case["memory"]), padding_sha256=tensor_digest(case["padding"]))
              for case in cases]
    identity = dict(publication=model["publication"], weights_sha256=compact_weights_digest(model), panels=panels,
                    prompt_sha256=digest(prompts), vocabulary_sha256=digest(VOCAB),
                    torch=str(torch.__version__), hip=torch.version.hip, device=str(device))
    return learner, cases, identity


def save_json(path, value):
    with atomic_output(Path(path)) as stream:
        stream.write((json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode())


def numeric_values(tensor):
    # A broken all-masked row can produce NaNs. Preserve them in a JSON receipt.
    return [value if isfinite(value) else str(value) for value in tensor.tolist()]


class ReplayDifference(ValueError):
    def __init__(self, receipt):
        super().__init__(f"grammar difference at row {receipt['row']}, step {len(receipt['prefix'])}")
        self.receipt = receipt


def directed_histories():
    def ids(words):
        return [VOCAB.index(word) for word in words]

    nested = """
        big_local ctrl_local bool_local ctrl_local ctrl_local body
        loop next use get next use
          set_ctrl next use increment ctrl0
          loop next use ctrl1
            set_ctrl use get next next use
            if select true false control.lt ctrl0 ctrl1
              set_big use new_slot end
              set_bool use le index zero end
          end
          set_ctrl next use ctrl1
        end
        set_ctrl next use to_control one
        return select eq index one add get use new_slot sub slot next use mul one zero eos
    """
    return [
        ids("body return index eos".split()),
        ids(["body", "return"] + ["to_bigint", "to_control"] * 62 + ["index", "eos"]),
        ids(nested.split()),
        ids(["big_local"] * 10 + ["body", "return", "get"] + ["next"] * 9 + ["use", "eos"]),
        ids(["body", "return"] + ["add", "new_slot"] * 10 + ["slot"] + ["next"] * 9 + ["use", "eos"]),
    ]


def native_mask(batch, live):
    raw = bytearray(live * len(VOCAB))
    batch.fill_live_masks(raw)
    return torch.frombuffer(raw, dtype=torch.bool).reshape(live, -1)


def masked_probabilities(scores, mask):
    return scores.masked_fill(~mask, -torch.inf).softmax(-1)


def replay_difference(receipt, device):
    """Recreate the exact comparison for a recorded grammar prefix."""
    from oeis_learn.device_grammar import DeviceGrammar

    budget = receipt["budget"]
    native = _native.GrammarBatch([budget])
    grammar = DeviceGrammar([budget], device)
    rows = torch.arange(1, device=device)
    for step, token in enumerate(receipt["prefix"]):
        native.step([token])
        grammar.advance(rows, grammar.options(rows), torch.tensor([token], device=device), step)
    expected = native_mask(native, 1).to(device)
    actual = grammar.options(rows).mask.clone()
    if receipt["omitted_token"] is not None:
        actual[0, receipt["omitted_token"]] = False
    scores = torch.tensor([[float(value) for value in receipt["scores"]]], dtype=torch.float32, device=device)
    return dict(receipt, expected=expected[0].tolist(), actual=actual[0].tolist(),
                expected_probabilities=numeric_values(masked_probabilities(scores, expected)[0]),
                actual_probabilities=numeric_values(masked_probabilities(scores, actual)[0]))


def check_grammar(device, *, omit_choice=False, model_identity=None, factory=None):
    from oeis_learn.device_grammar import DeviceGrammar

    factory = factory or DeviceGrammar
    fixed = directed_histories()
    cases = [(4, fixed[0])] if omit_choice else (
        [(budget, None) for budget in range(4, 129)] + [(len(row), row) for row in fixed]
    )
    checked, exact, seen, advanced, budgets_seen = 0, set(), set(), set(), set()
    for start in range(0, len(cases), 64):
        panel = cases[start:start + 64]
        budgets = [budget for budget, _ in panel]
        native = _native.GrammarBatch(budgets)
        grammar = factory(budgets, device)
        histories = [[] for _ in panel]
        alive = list(range(len(panel)))
        rng = [random.Random(5000 + start + row) for row in alive]
        for step in range(max(budgets)):
            rows = torch.tensor(alive, device=device)
            options = grammar.options(rows)
            expected_cpu = native_mask(native, len(alive))
            expected = expected_cpu.to(device)
            actual = options.mask.clone() if omit_choice else options.mask
            omitted = VOCAB.index("one") if omit_choice and step == 2 else None
            if omitted is not None:
                actual[0, omitted] = False
            scores = torch.arange(len(VOCAB), dtype=torch.float32, device=device).expand(len(alive), -1)
            expected_probs = masked_probabilities(scores, expected)
            actual_probs = masked_probabilities(scores, actual)
            choices = [[t for t, allowed in enumerate(mask) if allowed] for mask in expected_cpu.tolist()]
            prior = [generator.getstate() for generator in rng] if omitted is not None else None
            passed = (expected == actual).all(1) & (expected_probs == actual_probs).all(1)
            if not bool(passed.all()):
                column = passed.tolist().index(False)
                row = alive[column]
                budget, forced = panel[row]
                state = prior[row] if prior else rng[row].getstate()
                chosen = forced[step] if forced is not None else rng[row].choice(choices[column])
                raise ReplayDifference(dict(
                    row=start + row, budget=budget, remaining=budget - step, prefix=histories[row],
                    rng_state=state, model=model_identity, omitted_token=omitted, selected=chosen,
                    scores=numeric_values(scores[column]), expected=expected[column].tolist(),
                    actual=actual[column].tolist(), expected_probabilities=numeric_values(expected_probs[column]),
                    actual_probabilities=numeric_values(actual_probs[column]),
                ))
            selected = [0] * len(panel)
            tokens = []
            for row, allowed in zip(alive, choices, strict=True):
                budget, forced = panel[row]
                chosen = forced[step] if forced is not None else rng[row].choice(allowed)
                if chosen not in allowed:
                    raise ValueError(f"invalid directed grammar case: row {start + row}, step {step}, token {chosen}")
                histories[row].append(chosen)
                selected[row] = chosen
                tokens.append(chosen)
                seen.update(allowed)
                advanced.add(chosen)
                budgets_seen.add(budget)
                if chosen == VOCAB.index("eos") and step + 1 == budget:
                    exact.add(budget)
            checked += len(alive)
            native.step(selected)
            grammar.advance(rows, options, torch.tensor(tokens, device=device), step)
            status = grammar.status(rows).tolist()
            minimums = native.minimums()
            expected_status = [[minimums[row], 0] for row in alive]
            if status != expected_status:
                mismatch = next(i for i, (a, b) in enumerate(zip(status, expected_status, strict=True)) if a != b)
                row = alive[mismatch]
                raise ReplayDifference(dict(row=start + row, prefix=histories[row], budget=budgets[row],
                                            model=model_identity, expected_status=expected_status[mismatch],
                                            actual_status=status[mismatch], rng_state=rng[row].getstate()))
            alive = [row for row in alive if minimums[row]]
            if not alive:
                break
        assert not alive, (start, alive)
        raw = [row[:len(expected)] for row, expected in zip(grammar.history.tolist(), histories, strict=True)]
        assert raw == histories
        assert _native.render_batch(budgets, raw) == native.finish()
    return dict(budgets=sorted(budgets_seen), tokens=[VOCAB[token] for token in sorted(seen)], prefixes=checked,
                advanced=[VOCAB[token] for token in sorted(advanced)],
                probabilities_checked=len(VOCAB) * checked, exact_four=4 in exact, exact_128=128 in exact)


def generator_states(device):
    return dict(cpu=torch.get_rng_state().tolist(),
                device=torch.cuda.get_rng_state(device).tolist() if device.type == "cuda" else None)


def next_torch_draw(device):
    with torch.random.fork_rng(devices=[device] if device.type == "cuda" else []):
        return torch.multinomial(torch.ones((1, len(VOCAB)), device=device), 1).item()


def check_resume(catalog, work, device, *, entry, program, model=None):
    """Fix the worker work to one known qualification and replay both switches."""
    from unittest.mock import patch
    from oeis_learn.run import Run

    device = torch.device(device)
    mode = "hip" if device.type == "cuda" else "cpu"

    def open_run(path, backend):
        run = Run(catalog, path, mode, writer_backend=backend, seed=953,
                  proposal_batch_size=64, fast_workers=1, solver_workers=1, check_workers=1)
        if mode == "cpu":
            # Test the same tensor operations while the production CPU CLI
            # continues to select the reference writer.
            run.writer.unsupported_device_batch = lambda *_: None
        return run

    def continuation(run):
        proposals = []

        def record(prompt, structure, *, source, **_):
            proposals.append((source, prompt["entry"], structure, run.proposal_version))

        def release():
            while run.decoded_pages:
                run.release_page()

        with patch.object(run, "propose", record):
            buffered_version = run.proposal_version
            release()
            buffered = sum(row[0] == "model" for row in proposals)
            assert buffered and all(row[-1] == buffered_version for row in proposals)
            run.decode_pages()
            assert run.proposal_version == run.writer.version > buffered_version
            release()
        assert run.writer.last_sample_backend == run.writer_backend and not run.writer.last_sample_fallback
        models = [row for row in proposals if row[0] == "model"]
        assert len({row[1] for row in models}) == len(models)
        seals = [tuple(row) for row in run.archive.db.execute(
            "SELECT entry, structure, digest FROM evidence_seals ORDER BY entry, structure")]
        assert seals, "the replay qualification lacks independently sealed evidence"
        return dict(buffered_version=buffered_version, fresh_version=run.proposal_version,
                    buffered_releases=buffered, fresh_releases=len(models) - buffered,
                    ordered_proposals_sha256=digest(proposals), evidence_sha256=digest(seals),
                    weights_sha256=compact_weights_digest(run.learner.capture()),
                    decoded_tokens=run.writer.decoded_tokens, decoder_steps=run.writer.decoder_steps,
                    optimizer_steps=run.training_metrics["optimizer_steps"],
                    torch_rng_sha256=digest(generator_states(device)),
                    search_rng_sha256=digest(run.rng.getstate()), learning_rng_sha256=digest(run.learning_rng.getstate()),
                    next_torch_draw=next_torch_draw(device))

    pairs = {}
    for before, after in (("reference", "device"), ("device", "reference")):
        path = Path(work) / before
        with closing(open_run(path, before)) as run:
            if model is not None:
                run.learner.load_compact(model)
            run.decode_pages()
            assert len(run.decoded_pages) > 1
            with patch.object(run, "propose"):
                run.release_page()
            buffered_version = run.proposal_version
            prompt = json.loads(run.reader.prompt(entry))
            run.submit(prompt, program)
            run.drain()
            assert run.writer.version == buffered_version + 1 and run.decoded_pages
            run.save()
            expected = continuation(run)
        with closing(open_run(path, after)) as run:
            actual = continuation(run)
        if actual != expected:
            raise ValueError(f"{before}-to-{after} buffered continuation changed: {actual} != {expected}")
        pairs[f"{before}-to-{after}"] = actual
    return pairs


def sample_case(writer, case, backend, *, reset=True):
    writer.backend = backend
    if reset:
        torch.manual_seed(case["seed"])
    before = writer.decoded_tokens, writer.decoder_steps
    programs = writer.sample(case["memory"], case["padding"], case["budgets"])
    return dict(programs=programs, tokens=writer.decoded_tokens - before[0], steps=writer.decoder_steps - before[1],
                waits=writer.last_sample_waits, max_group=writer.last_sample_max_group,
                backend=writer.last_sample_backend, fallback=writer.last_sample_fallback)


def observed_case(writer, case, backend):
    device = case["memory"].device
    trace = []

    def observe(rows, position, scores, mask, probabilities, token, cache):
        trace.append(dict(rows=list(rows), position=position, version=cache.version,
                          scores=scores.cpu().clone(), mask=mask.cpu().clone(), probabilities=probabilities.cpu().clone(),
                          draws=token.tolist(), rng=generator_states(device)))

    writer.sample_observer = observe
    try:
        result = sample_case(writer, case, backend)
        if result["backend"] != backend or result["fallback"] is not None:
            raise ValueError(f"{backend} fell back during real-draw replay: {result['fallback']}")
    finally:
        writer.sample_observer = None
    # The two backends intentionally have different waiting schedules.
    signature = {key: result[key] for key in ("programs", "tokens", "steps")}
    signature.update(rng=generator_states(device), next_draw=next_torch_draw(device))
    return signature, trace


def compare_draws(reference, actual, case, identity):
    expected, observed = reference[1], actual[1]
    prefixes = [[] for _ in case["budgets"]]
    for index, (left, right) in enumerate(zip(expected, observed)):
        fields = ("scores", "mask", "probabilities")
        if left["rows"] != right["rows"] or left["position"] != right["position"]:
            raise ValueError(f"live row schedule differs at choice {index}")
        if left["version"] != right["version"]:
            raise ValueError(f"joint model version changed at choice {index}")
        differs = [a != b for a, b in zip(left["draws"], right["draws"], strict=True)]
        mismatched = torch.tensor(differs)
        for key in fields:
            mismatched |= (left[key] != right[key]).any(1)
        if bool(mismatched.any()) or left["rng"] != right["rng"]:
            at = mismatched.tolist().index(True) if bool(mismatched.any()) else 0
            row = left["rows"][at]
            raise ReplayDifference(dict(
                row=row, entry=case["prompts"][row]["entry"], prefix=prefixes[row],
                budget=case["budgets"][row], remaining=case["budgets"][row] - index,
                model=identity, seed=case["seed"], expected_rng=left["rng"], actual_rng=right["rng"],
                expected_token=left["draws"][at], actual_token=right["draws"][at],
                expected_scores=numeric_values(left["scores"][at]), actual_scores=numeric_values(right["scores"][at]),
                expected=left["mask"][at].tolist(), actual=right["mask"][at].tolist(),
                expected_probabilities=numeric_values(left["probabilities"][at]),
                actual_probabilities=numeric_values(right["probabilities"][at]),
            ))
        for row, token in zip(left["rows"], left["draws"], strict=True):
            prefixes[row].append(token)
    if len(expected) != len(observed) or reference[0] != actual[0]:
        raise ValueError(f"{case['kind']} diverged in finished output, counts or final RNG state")


def check_draws(writer, cases, identity):
    receipts = []
    for case in cases:
        reference = observed_case(writer, case, "reference")
        compare_draws(reference, observed_case(writer, case, "reference"), case, identity)
        compare_draws(reference, observed_case(writer, case, "device"), case, identity)
        sample, trace = reference
        if case["kind"] == "tail" and not any(step["rows"] == [31] for step in trace):
            raise ValueError("the frozen tail sample did not have a lone middle survivor")
        receipts.append(dict(kind=case["kind"], seed=case["seed"], budgets=case["budgets"],
                             entries=[row["entry"] for row in case["prompts"]],
                             tokens=sample["tokens"], steps=sample["steps"], signature_sha256=digest(sample),
                             draws_sha256=digest([step["draws"] for step in trace]), next_draw=sample["next_draw"]))
    return receipts


def check_faults(writer, case):
    from unittest.mock import patch

    reference = sample_case(writer, case, "reference")
    device = case["memory"].device
    expected_rng = generator_states(device)
    real_draw = torch.multinomial
    first = True

    def fail_once(*args, **kwargs):
        nonlocal first
        picked = real_draw(*args, **kwargs)
        if first:
            picked[0, 0] = 0
            first = False
        return picked

    with patch.object(torch, "multinomial", fail_once):
        retry = sample_case(writer, case, "device")
    keys = ("programs", "tokens", "steps")
    if (retry["backend"] != "reference" or not retry["fallback"]
            or any(retry[key] != reference[key] for key in keys) or generator_states(device) != expected_rng):
        raise ValueError("illegal-token fallback did not restore the exact reference RNG and work")
    larger = dict(case, memory=case["memory"][:1].expand(65, -1, -1),
                  padding=case["padding"][:1].expand(65, -1), budgets=[4] * 65)
    reference = sample_case(writer, larger, "reference")
    expected_rng = generator_states(device)
    unsupported = sample_case(writer, larger, "device")
    if (unsupported["backend"] != "reference" or not unsupported["fallback"]
            or any(unsupported[key] != reference[key] for key in keys) or generator_states(device) != expected_rng):
        raise ValueError("unsupported batch did not select the exact reference continuation")
    return dict(recoverable=retry["fallback"], unsupported=unsupported["fallback"])


def warm_pair(writer, cases, *, repetitions=5):
    import time
    from .sampler_validation import alternating

    device = cases[0]["memory"].device
    for mode in ("reference", "device"):
        for case in cases:
            warmup = sample_case(writer, case, mode)
            if warmup["backend"] != mode or warmup["fallback"] is not None:
                raise ValueError(f"{mode} fell back during sampler warm-up")

    def time_arm(mode):
        rows = {}
        writer.backend = mode
        for case in cases:
            torch.manual_seed(case["seed"])
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            tokens, steps = writer.decoded_tokens, writer.decoder_steps
            start = time.monotonic_ns()
            programs = writer.sample(case["memory"], case["padding"], case["budgets"])
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            elapsed = time.monotonic_ns() - start
            if writer.last_sample_backend != mode or writer.last_sample_fallback:
                raise ValueError(f"{mode} fell back in a timed sampler call")
            row = rows.setdefault(case["kind"], dict(elapsed_ns=0, tokens=0, steps=0, waits=0,
                                                    max_group=0, program_sha256=[]))
            row["elapsed_ns"] += elapsed
            row["tokens"] += writer.decoded_tokens - tokens
            row["steps"] += writer.decoder_steps - steps
            row["waits"] += writer.last_sample_waits
            row["max_group"] = max(row["max_group"], writer.last_sample_max_group)
            row["program_sha256"].append(digest(programs))
        return rows

    pairs = []
    for index in range(1, repetitions + 1):
        order = alternating(index)
        arms = {mode: time_arm(mode) for mode in order}
        for key, reference in arms["reference"].items():
            candidate = arms["device"][key]
            if any(candidate[field] != reference[field] for field in ("tokens", "steps", "program_sha256")):
                raise ValueError(f"{key} timed calls changed the reference output or work")
        pairs.append(dict(order=order, **arms))
    return dict(variant="eager", pairs=pairs)


def trace_case(writer, case, backend, output):
    """Use the PyTorch ROCm activity collector on a separate warmed fixed batch."""
    from oeis_learn.timing import CoordinatorTiming
    from .sampler_validation import summarize_trace

    device = case["memory"].device
    gpu = torch.profiler.ProfilerActivity.CUDA  # PyTorch uses this activity name for HIP.
    if gpu not in torch.profiler.supported_activities():
        raise ValueError("this PyTorch/ROCm build cannot collect kernel and HIP API events")
    sample_case(writer, case, backend)
    torch.cuda.synchronize(device)
    torch.cuda.reset_peak_memory_stats(device)
    starting_bytes = torch.cuda.memory_allocated(device)
    timer = CoordinatorTiming(True)
    timer.trace = lambda phase: torch.profiler.record_function(f"oeis.{phase}")
    writer.timing = timer
    torch.manual_seed(case["seed"])
    try:
        with torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU, gpu]) as profile:
            with timer.span("sample"):
                result = sample_case(writer, case, backend, reset=False)
            with torch.profiler.record_function("oeis.harness_fence"):
                torch.cuda.synchronize(device)
    finally:
        writer.timing = None
    profile.export_chrome_trace(str(output))
    receipt = summarize_trace(json.loads(output.read_text())["traceEvents"])
    if (result["backend"] != backend or result["fallback"] or not receipt["kernels"]
            or receipt["completion_waits"] != result["waits"]):
        raise ValueError(f"incomplete {backend} ROCm trace: {receipt['completion_waits']} captured of "
                         f"{result['waits']} logical completion dependencies")
    receipt.update(steps=result["steps"], tokens=result["tokens"], max_group=result["max_group"],
                   trace_sha256=file_digest(output),
                   peak_extra_allocated_bytes=torch.cuda.max_memory_allocated(device) - starting_bytes,
                   host_width_counts={k: v for k, v in timer.counters.items() if k.startswith("decode_rows_")})
    return receipt


def compiler_diagnostic(writer, case, identity):
    import time
    from unittest.mock import patch
    from oeis_learn.device_grammar import DeviceGrammar

    class CompiledGrammar(DeviceGrammar):
        options = torch.compile(DeviceGrammar.options, dynamic=True, fullgraph=True)
        advance = torch.compile(DeviceGrammar.advance, dynamic=True, fullgraph=True)

    reference = observed_case(writer, case, "reference")
    device = case["memory"].device

    def timed():
        torch.cuda.synchronize(device)
        start = time.monotonic_ns()
        row = sample_case(writer, case, "device")
        torch.cuda.synchronize(device)
        if row["backend"] != "device" or row["fallback"]:
            raise ValueError("grammar diagnostic fell back")
        return time.monotonic_ns() - start

    timed()
    eager_ns = timed()
    with patch("oeis_learn.writer.DeviceGrammar", CompiledGrammar):
        first_ns = timed()
        compare_draws(reference, observed_case(writer, case, "device"), case, identity)
        compiled_ns = timed()
    from torch._dynamo.utils import counters
    return dict(first_use_ns=first_ns, eager_ns=eager_ns, compiled_ns=compiled_ns,
                graphs=dict(counters.get("stats", {})), graph_breaks=dict(counters.get("graph_break", {})),
                timing_variant="eager")


def main(argv=None):
    import argparse
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("checks", "trace", "compiler", "fixed"))
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if not torch.version.hip or not torch.cuda.is_available():
        parser.error("the workstation replay needs PyTorch with an available HIP device")
    torch.set_num_threads(1)
    device = torch.device("cuda", torch.cuda.current_device())
    args.output.mkdir(parents=True, exist_ok=True)
    result = {}
    check = None
    try:
        learner, cases, identity = prepare(args.state, args.catalog, device)
        result["identity"] = identity
        writer = learner.writer
        if args.stage == "checks":
            check = "grammar"
            result["grammar_detail"] = check_grammar(device, model_identity=identity)
            try:
                check_grammar(device, omit_choice=True, model_identity=identity)
            except ReplayDifference as omitted:
                receipt = omitted.receipt
                repeated = replay_difference(receipt, device)
                if digest(repeated) != digest(receipt):
                    raise ValueError("could not reproduce the deliberate missing legal option") from omitted
                result["expected_missing_choice"] = receipt
            else:
                raise ValueError("the deliberately suppressed option did not trigger replay")
            result[check] = True
            check = "draws"
            result["draw_receipts"] = check_draws(writer, cases, identity)
            result[check] = True
            check = "resume"
            with TemporaryDirectory(dir=args.output) as scratch:
                result["resume_receipts"] = check_resume(
                    args.catalog, scratch, device, entry="A000004",
                    program="(program (return (int 0)))", model=read_model(args.state),
                )
            result[check] = True
            check = "faults"
            result["fault_receipts"] = check_faults(writer, cases[0])
            result[check] = True
        elif args.stage == "trace":
            for backend in ("reference", "device"):
                result[backend] = trace_case(writer, cases[0], backend, args.output / f"{backend}.trace.json")
        elif args.stage == "compiler":
            result.update(compiler_diagnostic(writer, cases[0], identity))
        else:
            result.update(warm_pair(writer, cases))
    except (AssertionError, OSError, RuntimeError, ValueError) as error:
        if check is not None:
            result[check] = False
        result["failure"] = str(error) or type(error).__name__
        if isinstance(error, ReplayDifference):
            result["first_difference"] = error.receipt
    save_json(args.output / "result.json", result)
    return int("failure" in result)


if __name__ == "__main__":
    raise SystemExit(main())
