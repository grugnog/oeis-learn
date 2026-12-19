"""Reproducible reference/device comparisons for Spec 005."""

from collections import Counter
from contextlib import ExitStack, closing
import hashlib
from itertools import zip_longest
import json
from math import isfinite
from pathlib import Path
import random

import torch

from oeis_learn import _native
from oeis_learn.archive_reader import latest, open_reader, publication
from oeis_learn.learning import Learner, compact_model, compact_weights_digest
from oeis_learn.state import check_model_receipt, fsync_directory, load_checkpoint, saved_status
from oeis_learn.writer import VOCAB

from .sampler_files import atomic_output, file_digest
from .sampler_validation import FORBIDDEN, IncompleteEvidence, digest, fixed_layout, resume_release_evidence


def read_model(state, *, immutable=False):
    """Check the selected compact model against its durable publication."""
    state = Path(state)
    with closing(open_reader(state, immutable=immutable)) as db:
        db.execute("BEGIN")
        head = latest(db)
        if head is None:
            raise ValueError("no completed sampler publication")
        generation, _ = head
        model_file = state / f"model-{generation:08d}.pt"
        receipt, summary, bundle = publication(db, generation)
        weights = summary.get("compact_weights_sha256")
        if model_file.is_symlink():
            raise ValueError("compact model points outside the selected head publication")
        if model_file.is_file() and weights:
            model = torch.load(model_file, map_location="cpu", weights_only=True)
        else:
            if bundle != f"generation-{generation:08d}.pt":
                raise ValueError("invalid sampler checkpoint path")
            saved = load_checkpoint(state / bundle, receipt["checkpoint_digest"])
            if (saved["generation"], saved["revision"]) != (generation, receipt["catalog_revision"]):
                raise ValueError("sampler checkpoint differs from its publication")
            model = compact_model(saved["learner"], receipt)
        if weights:
            try:
                check_model_receipt(model, receipt, weights)
            except ValueError as error:
                raise ValueError(f"compact model differs from the selected head publication: {error}") from error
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
    return [(kind, prompts[start:start + len(budgets)], budgets) for kind, start, budgets in fixed_layout()]


def prepare(state, catalog, device, *, immutable=False):
    model = read_model(state, immutable=immutable)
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
    panels = []
    with torch.random.fork_rng(devices=[device] if device.type == "cuda" else []):
        for case in cases:
            torch.manual_seed(case["seed"])
            panels.append(dict(panel_case(case), memory_sha256=tensor_digest(case["memory"]),
                               padding_sha256=tensor_digest(case["padding"]),
                               start_rng_sha256=digest(generator_states(device))))
    identity = dict(publication=model["publication"], weights_sha256=compact_weights_digest(model), panels=panels,
                    prompt_sha256=digest(prompts), vocabulary_sha256=digest(VOCAB),
                    torch=str(torch.__version__), hip=torch.version.hip, device=str(device))
    return learner, cases, identity


def save_json(path, value):
    with atomic_output(Path(path)) as stream:
        stream.write((json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode())
    fsync_directory(Path(path).parent)


def numeric_values(tensor):
    # A broken all-masked row can produce NaNs. Preserve them in a JSON receipt.
    return [value if isfinite(value) else str(value) for value in tensor.tolist()]


class ReplayDifference(ValueError):
    def __init__(self, receipt):
        super().__init__(f"{receipt['phase']} difference at row {receipt['row']}, step {len(receipt['prefix'])}")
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


def grammar_prefix(budget, prefix, device, factory):
    native = _native.GrammarBatch([budget])
    grammar = factory([budget], device)
    rows = torch.arange(1, device=device)
    for step, token in enumerate(prefix):
        native.step([token])
        grammar.advance(rows, grammar.options(rows), torch.tensor([token], device=device), step)
    return native, grammar, rows


def check_forbidden(device, factory):
    for name, budget, words, token in FORBIDDEN:
        prefix = [VOCAB.index(word) for word in words]
        token = VOCAB.index(token) if isinstance(token, str) else token
        native, grammar, rows = grammar_prefix(budget, prefix, device, factory)
        minimum, = native.minimums()
        payload = grammar.stack, grammar.state, grammar.history
        before = [tensor.clone() for tensor in payload]
        for end in (lambda: native.step([token]), lambda: native.finish(),
                    lambda: _native.render_batch([budget], [prefix + [token]])):
            try:
                end()
            except (ValueError, OverflowError):
                pass
            else:
                raise ValueError(f"Rust published or accepted forbidden case {name}")
        grammar.advance(rows, grammar.options(rows), torch.tensor([token], device=device), len(prefix))
        if grammar.boundary(rows).tolist() != [[minimum, 1]] or any(
            not torch.equal(a, b) for a, b in zip(payload, before, strict=True)
        ):
            raise ValueError(f"forbidden case {name} advanced or failed to record its fault")
        legal = native_mask(native, 1)[0].tolist().index(True)
        grammar.advance(rows, grammar.options(rows), torch.tensor([legal], device=device), len(prefix))
        if grammar.boundary(rows)[0, 1].item() != 1:
            raise ValueError(f"forbidden case {name} lost its sticky fault")
    return dict.fromkeys((name for name, *_ in FORBIDDEN), 1)


def replay_difference(receipt, device, *, factory=None, writer=None, cases=None):
    """Recreate a grammar transition or rerun a real sample from its pinned inputs."""
    from oeis_learn.device_grammar import DeviceGrammar

    device = torch.device(device)
    if "outcomes" in receipt and writer is not None and cases is not None:
        case = next((case for case in cases if panel_case(case) == receipt["case"]), None)
        if case is None:
            raise ValueError("recorded sample is absent from the frozen cases")
        backend = receipt["backend"]
        try:
            compare_draws(observed_case(writer, case, "reference"), observed_case(writer, case, backend),
                          case, receipt["model"], backend=backend)
        except ReplayDifference as error:
            return error.receipt
        raise ValueError("the pinned sample no longer reproduces the recorded difference")
    if receipt["phase"] == "draw":
        repeats = {}
        for side in ("expected_draw", "actual_draw"):
            draw = receipt[side]
            before = draw["pre_rng"]
            with torch.random.fork_rng(devices=[device] if device.type == "cuda" else []):
                torch.set_rng_state(torch.tensor(before["cpu"], dtype=torch.uint8))
                if device.type == "cuda":
                    torch.cuda.set_rng_state(torch.tensor(before["device"], dtype=torch.uint8), device)
                probabilities = torch.tensor([[float(x) for x in row] for row in draw["batch_probabilities"]],
                                             device=device)
                tokens = torch.multinomial(probabilities, 1).flatten().tolist()
                repeats[side] = dict(draw, tokens=tokens, post_rng=generator_states(device))
        return dict(receipt, **repeats)
    if "outcomes" in receipt:
        raise ValueError("load the frozen writer and encoded cases to replay this sample")
    if "live_rows" in receipt:
        try:
            check_grammar(device, model_identity=receipt["model"], factory=factory, replay_panel=receipt["case"])
        except ReplayDifference as error:
            if digest(error.receipt) == digest(receipt):
                return error.receipt
            raise ValueError(f"frozen grammar panel produced a different first difference: {error}") from error
        raise ValueError("the frozen grammar panel no longer reproduces the recorded difference")
    native, grammar, rows = grammar_prefix(receipt["budget"], receipt["prefix"], device, factory or DeviceGrammar)
    expected = native_mask(native, 1).to(device)
    actual = grammar.options(rows).mask.clone()
    if receipt["omitted_token"] is not None:
        actual[0, receipt["omitted_token"]] = False
    scores = torch.tensor([[float(value) for value in receipt["scores"]]], dtype=torch.float32, device=device)
    replayed = dict(receipt, expected=expected[0].tolist(), actual=actual[0].tolist(),
                    expected_probabilities=numeric_values(masked_probabilities(scores, expected)[0]),
                    actual_probabilities=numeric_values(masked_probabilities(scores, actual)[0]))
    if receipt["phase"] in ("transition", "render"):
        token = receipt["selected"]
        native.step([token])
        grammar.advance(rows, grammar.options(rows), torch.tensor([token], device=device), len(receipt["prefix"]))
        if receipt["phase"] == "transition":
            replayed.update(expected_status=[native.minimums()[0], 0], actual_status=grammar.boundary(rows)[0].tolist())
        else:
            expected_history = receipt["prefix"] + [token]
            actual_history = grammar.history[0, :len(expected_history)].tolist()
            program, = native.finish()
            try:
                rendered, = _native.render_batch([receipt["budget"]], [actual_history])
            except (OverflowError, ValueError) as error:
                rendered = {"error": str(error)}
            replayed.update(expected_history=expected_history, actual_history=actual_history,
                            expected_program=program, actual_program=rendered)
    return replayed


@torch.no_grad()
def check_grammar(device, *, omit_choice=False, model_identity=None, factory=None, replay_panel=None):
    from oeis_learn.device_grammar import DeviceGrammar

    factory = factory or DeviceGrammar
    fixed = directed_histories()
    cases = [(4, fixed[0])] if omit_choice else (
        [(budget, None) for budget in range(4, 129)] + [(len(row), row) for row in fixed]
    )
    checked, exact, budgets_seen = 0, set(), set()
    prefixes_by_budget, seen, advanced = Counter(), Counter(), Counter()
    panels = [(start, cases[start:start + 64]) for start in range(0, len(cases), 64)]
    if replay_panel is not None:
        start = replay_panel["panel"]
        panels = [(start, replay_panel["cases"])]
        omit_choice = replay_panel["omit_choice"]
    for start, panel in panels:
        budgets = [budget for budget, _ in panel]
        case = dict(panel=start, cases=[list(row) for row in panel], omit_choice=omit_choice)
        native = _native.GrammarBatch(budgets)
        grammar = factory(budgets, device)
        histories = [[] for _ in panel]
        programs, endings = {}, {}
        alive = list(range(len(panel)))
        rng = [random.Random(5000 + start + row) for row in alive]
        for step in range(max(budgets)):
            rows = torch.tensor(alive, device=device)
            scores = torch.arange(len(VOCAB), dtype=torch.float32, device=device).expand(len(alive), -1)
            masked = None
            if hasattr(grammar, "masked_options"):
                options, masked = grammar.masked_options(rows, scores.contiguous())
            else:
                options = grammar.options(rows)
            expected_cpu = native_mask(native, len(alive))
            expected = expected_cpu.to(device)
            actual = options.mask.clone() if omit_choice else options.mask
            omitted = VOCAB.index("one") if omit_choice and step == 2 else None
            if omitted is not None:
                actual[0, omitted] = False
            expected_probs = masked_probabilities(scores, expected)
            actual_probs = (masked.softmax(-1) if masked is not None and omitted is None
                            else masked_probabilities(scores, actual))
            choices = [[t for t, allowed in enumerate(mask) if allowed] for mask in expected_cpu.tolist()]
            prior = [rng[row].getstate() for row in alive]

            def discrepancy(phase, column, chosen, **detail):
                row = alive[column]
                rng_version, rng_words, gaussian = prior[column]
                return ReplayDifference(dict(
                    phase=phase, case=case, row=start + row, step=step, live_rows=[start + i for i in alive],
                    budget=budgets[row], remaining=budgets[row] - step, prefix=histories[row].copy(),
                    rng_state=[rng_version, list(rng_words), gaussian], model=model_identity,
                    omitted_token=omitted, selected=chosen,
                    scores=numeric_values(scores[column]), expected=expected[column].tolist(),
                    actual=actual[column].tolist(), expected_probabilities=numeric_values(expected_probs[column]),
                    actual_probabilities=numeric_values(actual_probs[column]), **detail,
                ))
            passed = (expected == actual).all(1) & (expected_probs == actual_probs).all(1)
            if not bool(passed.all()):
                column = passed.tolist().index(False)
                row = alive[column]
                _, forced = panel[row]
                chosen = forced[step] if forced is not None else rng[row].choice(choices[column])
                raise discrepancy("mask", column, chosen)
            selected = [0] * len(panel)
            tokens = []
            for row, allowed in zip(alive, choices, strict=True):
                budget, forced = panel[row]
                chosen = forced[step] if forced is not None else rng[row].choice(allowed)
                if chosen not in allowed:
                    raise ValueError(f"invalid directed grammar case: row {start + row}, step {step}, token {chosen}")
                selected[row] = chosen
                tokens.append(chosen)
                seen.update(allowed)
                advanced[chosen] += 1
                budgets_seen.add(budget)
                prefixes_by_budget[str(budget)] += 1
                if chosen == VOCAB.index("eos") and step + 1 == budget:
                    exact.add(budget)
            checked += len(alive)
            native.step(selected)
            grammar.advance(rows, options, torch.tensor(tokens, device=device), step)
            status = grammar.boundary(rows).tolist()
            minimums = native.minimums()
            expected_status = [[minimums[row], 0] for row in alive]
            if status != expected_status:
                mismatch = next(i for i, (a, b) in enumerate(zip(status, expected_status, strict=True)) if a != b)
                raise discrepancy("transition", mismatch, tokens[mismatch], expected_status=expected_status[mismatch],
                                  actual_status=status[mismatch])
            finished = [column for column, row in enumerate(alive) if not minimums[row]]
            if finished:
                raw = grammar.history[rows[finished], :step + 1].tolist()
                for column, history in zip(finished, raw, strict=True):
                    row = alive[column]
                    want = histories[row] + [tokens[column]]
                    program, = _native.render_batch([budgets[row]], [want])
                    try:
                        rendered, = _native.render_batch([budgets[row]], [history])
                    except (OverflowError, ValueError) as error:
                        rendered = {"error": str(error)}
                    if history != want or rendered != program:
                        raise discrepancy("render", column, tokens[column], expected_history=want,
                                          actual_history=history, expected_program=program, actual_program=rendered)
                    programs[row] = rendered
                    endings[row] = discrepancy("render", column, tokens[column], expected_history=want,
                                               actual_history=history).receipt
            for row, token in zip(alive, tokens, strict=True):
                histories[row].append(token)
            alive = [row for row in alive if minimums[row]]
            if not alive:
                break
        assert not alive, (start, alive)
        for row, program in enumerate(native.finish()):
            if program != programs[row]:
                raise ReplayDifference(dict(endings[row], expected_program=program, actual_program=programs[row]))
    if replay_panel is not None:
        return
    return dict(budgets=sorted(budgets_seen), tokens=[VOCAB[token] for token in sorted(seen)], prefixes=checked,
                advanced=[VOCAB[token] for token in sorted(advanced)],
                families={VOCAB[token]: dict(allowed=n, advanced=advanced[token]) for token, n in sorted(seen.items())},
                probabilities_checked=len(VOCAB) * checked, exact_four=4 in exact, exact_128=128 in exact,
                prefixes_by_budget=dict(prefixes_by_budget), rejections=check_forbidden(device, factory))


def generator_states(device):
    return dict(cpu=torch.get_rng_state().tolist(),
                device=torch.cuda.get_rng_state(device).tolist() if device.type == "cuda" else None)


def next_torch_draw(device):
    with torch.random.fork_rng(devices=[device] if device.type == "cuda" else []):
        return torch.multinomial(torch.ones((1, len(VOCAB)), device=device), 1).item()


def tensor_digest(tensor):
    values = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
    return hashlib.sha256(bytes(values.tolist())).hexdigest()


def optimizer_digest(run):
    optimizer = run.learner.optimizer.state_dict()
    states = {index: {key: (str(t.dtype), list(t.shape), tensor_digest(t)) for key, t in state.items()}
              for index, state in optimizer["state"].items()}
    return digest(dict(state=states, groups=optimizer["param_groups"]))


def run_state(run):
    return dict(version=run.writer.version, optimizer_sha256=optimizer_digest(run),
                weights_sha256=compact_weights_digest(run.learner.capture()),
                optimizer_steps=run.training_metrics["optimizer_steps"], released_pages=run.training_metrics["released_pages"],
                decoded_tokens=run.writer.decoded_tokens, decoder_steps=run.writer.decoder_steps,
                torch_rng_sha256=digest(generator_states(run.device)),
                search_rng_sha256=digest(run.rng.getstate()), learning_rng_sha256=digest(run.learning_rng.getstate()),
                python_rng_sha256=digest(random.getstate()), next_torch_draw=next_torch_draw(run.device))


def open_replay_run(catalog, path, device, backend, variant="eager"):
    from oeis_learn.run import Run

    mode = "hip" if device.type == "cuda" else "cpu"
    run = Run(catalog, path, mode, writer_backend=backend, writer_variant=variant if backend == "device" else "eager", seed=953,
              proposal_batch_size=64, training_batch_size=8, fast_workers=1, solver_workers=1, check_workers=1)
    if mode == "cpu":
        from oeis_learn.device_grammar import supported
        run.writer.unsupported_device_batch = lambda _m, _p, budgets: None if supported(budgets) else "unsupported shape"
    return run


def model_row(prompt, program, version):
    return [prompt["entry"], digest(prompt), digest(program), version]


def record_decode(run):
    """Observe each original row's budget and raw tokens before the archive stores rendered work."""
    from unittest.mock import patch

    previous = run.writer.sample_observer
    sample = run.writer.sample
    receipts = []

    def record(memory, padding, budgets):
        histories = [[] for _ in budgets]

        def observe(rows, position, scores, mask, probabilities, token, cache):
            for row, value in zip(rows, token.tolist(), strict=True):
                histories[row].append(value)

        run.writer.sample_observer = observe
        try:
            programs = sample(memory, padding, budgets)
        finally:
            run.writer.sample_observer = previous
        if run.writer.last_sample_backend != run.writer_backend or run.writer.last_sample_fallback:
            raise ValueError(f"{run.writer_backend} fell back during decode: {run.writer.last_sample_fallback}")
        receipts.extend(dict(budget=budget, raw=raw, program=program, version=run.proposal_version)
                        for budget, raw, program in zip(budgets, histories, programs, strict=True))
        return programs

    steps_before = run.writer.decoder_steps
    with patch.object(run.writer, "sample", record):
        run.decode_pages()
    work = [dict(row, entry=prompt["entry"], prompt=prompt) for row, (prompt, _) in zip(
        receipts, (row for page in run.decoded_pages for row in page), strict=True)]
    pages = [[model_row(prompt, program, run.proposal_version) for prompt, program in page]
             for page in run.decoded_pages]
    return dict(backend=run.writer.last_sample_backend, rows=len(work), tokens=sum(len(row["raw"]) for row in work),
                steps=run.writer.decoder_steps - steps_before, pages=pages,
                inputs_sha256=digest([(row["entry"], row["prompt"], row["budget"]) for row in work]),
                work_sha256=digest(work))


def evidence_seals(run):
    return [tuple(row) for row in run.archive.db.execute(
        "SELECT entry, structure, digest FROM evidence_seals ORDER BY entry, structure")]


def check_resume(catalog, work, device, *, entry, program, model=None, variant="eager"):
    """Compare independent executions to one uninterrupted reference stream."""
    import shutil
    from unittest.mock import patch

    device = torch.device(device)
    base = Path(work) / "sealed"
    with closing(open_replay_run(catalog, base, device, "reference")) as run:
        if model is not None:
            run.learner.load_compact(model)
        run.submit(json.loads(run.reader.prompt(entry)), program)
        run.drain()
        run.save()

    def release(run, *, first=False):
        proposals, pages = [], []

        def record(prompt, structure, subset=None, *, source, **_):
            proposals.append((source, prompt["entry"], prompt, structure, subset, run.proposal_version))
            if source == "model":
                pages[-1].append(model_row(prompt, structure, run.proposal_version))

        with patch.object(run, "propose", record):
            while run.decoded_pages:
                pages.append([])
                run.release_page()
                if first:
                    break
        return pages, proposals

    def finish(run):
        buffered_pages, buffered = release(run)
        buffered_version = run.proposal_version
        fresh_decode = record_decode(run)
        fresh_version = run.proposal_version
        fresh_pages, fresh = release(run)
        if (not buffered or not fresh or fresh_version <= buffered_version
                or any(row[-1] != buffered_version for row in buffered)
                or any(row[-1] != fresh_version for row in fresh)):
            raise ValueError("buffered or fresh proposals lost their decoding model version")
        seals = evidence_seals(run)
        if not seals:
            raise ValueError("the replay qualification lacks independently sealed evidence")
        return dict(buffered_version=buffered_version, fresh_version=fresh_version, fresh_decode=fresh_decode,
                    buffered_pages=buffered_pages, fresh_pages=fresh_pages,
                    buffered_releases=sum(map(len, buffered_pages)), fresh_releases=sum(map(len, fresh_pages)),
                    buffered_submissions=len(buffered), fresh_submissions=len(fresh),
                    ordered_proposals_sha256=digest([buffered, fresh]), evidence_sha256=digest(seals),
                    end=run_state(run))

    receipts = {}
    trials = [
        ("uninterrupted", "reference", "reference"),
        ("reference-to-reference", "reference", "reference"),
        ("reference-to-device", "reference", "device"),
        ("device-to-reference", "device", "reference"),
    ]
    if variant.endswith("-graph"):
        # Keep the same captured parameter addresses across a real update.
        trials.append(("device-uninterrupted", "device", "device"))
    for name, before, after in trials:
        path = shutil.copytree(base, Path(work) / name)
        python_rng = random.getstate()
        try:
            random.seed(953)
            with closing(open_replay_run(catalog, path, device, before, variant)) as run:
                initial = run_state(run)
                first_decode = record_decode(run)
                buffered_version = run.proposal_version
                first_pages, page = release(run, first=True)
                run.drain()
                if run.writer.version != buffered_version + 1 or not run.decoded_pages:
                    raise ValueError("replay needs one optimizer update with remaining buffered pages")
                buffered_sha256 = digest(list(run.decoded_pages))
                at_save = run_state(run)
                receipt = dict(seed=953, initial=initial, first_decode=first_decode, first_pages=first_pages,
                               first_page_sha256=digest(page),
                               buffered_sha256=buffered_sha256, at_save=at_save)
                if name in ("uninterrupted", "device-uninterrupted"):
                    receipt.update(finish(run))
                else:
                    run.save()
            if name not in ("uninterrupted", "device-uninterrupted"):
                with closing(open_replay_run(catalog, path, device, after, variant)) as run:
                    if digest(list(run.decoded_pages)) != buffered_sha256 or run_state(run) != at_save:
                        raise ValueError(f"{name} lost buffered work or saved state on reopen")
                    receipt.update(finish(run))
        finally:
            random.setstate(python_rng)
        resume_release_evidence(receipt)
        receipts[name] = receipt
    reference = receipts["uninterrupted"]
    for name, row in receipts.items():
        for key, expected in reference.items():
            actual = row[key]
            if key in ("first_decode", "fresh_decode"):
                actual = dict(actual, backend="reference")
            if actual != expected:
                raise ValueError(f"{name} diverged from uninterrupted reference in {key}")
    return receipts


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
    from unittest.mock import patch

    device = case["memory"].device
    trace, attention = [], []
    visible = (~case["padding"]).cpu().tolist()
    before = None

    def before_draw():
        nonlocal before
        before = generator_states(device)

    def observe(rows, position, scores, mask, probabilities, token, cache):
        nonlocal before
        trace.append(dict(rows=list(rows), position=position, version=cache.version,
                          scores=scores.cpu().clone(), mask=mask.cpu().clone(), probabilities=probabilities.cpu().clone(),
                          draws=token.tolist(), pre_rng=before, rng=generator_states(device),
                          attention=attention.copy(), layers=len(writer.layers),
                          visible_sha256=digest([visible[i] for i in rows])))
        attention.clear()
        before = None

    def observe_layer(index, attend):
        def record(q, k, v, *, mask=None, causal=False):
            cross = len(attention) % 2 == 1
            visible_mask = mask
            if cross and mask is not None and mask.dtype != torch.bool:
                if mask.dtype != q.dtype or not ((mask == 0) | (mask == -torch.inf)).all():
                    raise ValueError("invalid additive attention bias")
                visible_mask = mask == 0
            attention.append(dict(layer=index, cross=cross, query=list(q.shape), causal=causal,
                                  kv=[[list(t.shape), list(t.stride()), t.storage_offset()] for t in (k, v)],
                                  padding=digest(visible_mask[:, 0, 0].tolist()) if cross and mask is not None else None))
            return attend(q, k, v, mask=mask, causal=causal)
        return record

    torch.manual_seed(case["seed"])
    start = generator_states(device)
    try:
        with ExitStack() as scope:
            scope.enter_context(patch.object(writer, "sample_observer", observe))
            scope.enter_context(patch.object(writer, "before_sample_draw", before_draw))
            for index, layer in enumerate(writer.layers):
                scope.enter_context(patch.object(layer, "attend", observe_layer(index, layer.attend)))
            result = sample_case(writer, case, backend, reset=False)
    except (RuntimeError, ValueError) as error:
        result = dict(error=f"{type(error).__name__}: {error}")
    signature = {key: result.get(key) for key in ("programs", "tokens", "steps", "backend", "fallback", "error")}
    signature["start_rng"] = start
    signature["pending_pre_rng"] = before
    try:
        signature.update(rng=generator_states(device), next_draw=next_torch_draw(device))
    except (RuntimeError, ValueError) as error:
        signature.update(rng=None, next_draw=None)
        if not signature["error"]:
            signature["error"] = f"next RNG probe failed: {error}"
    return signature, trace


def panel_case(case):
    return dict(kind=case["kind"], seed=case["seed"], budgets=case["budgets"],
                entries=[row["entry"] for row in case["prompts"]])


def correct_attention(step, case):
    live, position = len(step["rows"]), step["position"]
    records = step["attention"]
    return bool(records) and len(records) == 2 * step["layers"] and all(
        record["layer"] == i // 2 and record["cross"] == bool(i % 2)
        and record["query"][0] == live and record["query"][2] == 1
        and all(shape[0] == live and shape[2] == (case["padding"].size(1) if i % 2 else position)
                and strides[-1] == 1 for shape, strides, _ in record["kv"])
        and record["padding"] == (step["visible_sha256"] if i % 2 else None)
        for i, record in enumerate(records)
    )


def compare_draws(reference, actual, case, identity, *, backend="device"):
    expected, observed = reference[1], actual[1]
    want, got = reference[0], actual[0]
    prefixes = [[] for _ in case["budgets"]]

    def difference(phase, row, left, right, index, **extra):
        def selected(step):
            if step is None:
                return None
            draw = dict(rows=step["rows"], version=step["version"], position=step["position"],
                        pre_rng=step["pre_rng"], post_rng=step["rng"], tokens=step["draws"])
            if row in step["rows"]:
                at = step["rows"].index(row)
                draw.update(index=at, scores=numeric_values(step["scores"][at]), mask=step["mask"][at].tolist(),
                            batch_probabilities=[numeric_values(values) for values in step["probabilities"]])
            return draw

        def pre_rng(step, outcome, trace):
            if step:
                return step["pre_rng"]
            return outcome["pending_pre_rng"] or (trace[-1]["rng"] if trace else outcome["start_rng"])

        prefix = prefixes[row].copy()
        outcomes = {side: {key: sample[key] for key in ("backend", "fallback", "error")}
                    for side, sample in (("reference", want), ("device", got))}
        return ReplayDifference(dict(
            phase=phase, case=panel_case(case), row=row, choice=index, prefix=prefix, budget=case["budgets"][row],
            remaining=case["budgets"][row] - len(prefix), model=identity, backend=backend,
            expected_draw=selected(left), actual_draw=selected(right), outcomes=outcomes,
            expected_pre_rng=pre_rng(left, want, expected), actual_pre_rng=pre_rng(right, got, observed), **extra,
        ))

    for index, (left, right) in enumerate(zip_longest(expected, observed)):
        left_rows, right_rows = left["rows"] if left else [], right["rows"] if right else []
        if left is None or right is None or left_rows != right_rows or left["position"] != right["position"]:
            first = next((a if a is not None else b for a, b in zip_longest(left_rows, right_rows) if a != b), None)
            row = first if first is not None else (left_rows or right_rows or [0])[0]
            raise difference("live order" if left and right else "unpaired draw", row, left, right, index)
        if left["version"] != right["version"]:
            raise difference("model version", left_rows[0], left, right, index)
        if left["attention"] != right["attention"] or not all(correct_attention(step, case) for step in (left, right)):
            raise difference("attention", left_rows[0], left, right, index,
                             expected_attention=left["attention"], actual_attention=right["attention"])
        differs = [a != b for a, b in zip_longest(left["draws"], right["draws"])]
        if len(differs) != len(left_rows) or len(left["draws"]) != len(right["draws"]):
            at = min(len(left["draws"]), len(right["draws"]), len(left_rows) - 1)
            raise difference("unpaired token", left_rows[at], left, right, index)
        mismatched = torch.tensor(differs)
        for key in ("scores", "mask", "probabilities"):
            mismatched |= (left[key] != right[key]).any(1)
        if bool(mismatched.any()) or left["pre_rng"] != right["pre_rng"] or left["rng"] != right["rng"]:
            at = mismatched.tolist().index(True) if bool(mismatched.any()) else 0
            raise difference("draw", left_rows[at], left, right, index)
        for row, token in zip(left_rows, left["draws"], strict=True):
            prefixes[row].append(token)
    keys = ("programs", "tokens", "steps", "start_rng", "rng", "next_draw")
    if (any(want[k] != got[k] for k in keys) or want["backend"] != "reference" or got["backend"] != backend
            or any(arm["error"] or arm["fallback"] for arm in (want, got))):
        row = next((i for i, (a, b) in enumerate(zip_longest(want["programs"] or [], got["programs"] or []))
                    if a != b), 0)
        left = next((step for step in reversed(expected) if row in step["rows"]), None)
        right = next((step for step in reversed(observed) if row in step["rows"]), None)
        raise difference("finished output or fallback", row, left, right, len(expected), reference=want, device=got)


def check_draws(writer, cases, identity):
    receipts = []
    for case in cases:
        observations = {key: observed_case(writer, case, backend)
                        for key, backend in (("reference", "reference"), ("repeat", "reference"), ("device", "device"))}
        reference = observations["reference"]
        compare_draws(reference, observations["repeat"], case, identity, backend="reference")
        compare_draws(reference, observations["device"], case, identity)
        arms = {}
        for name, (sample, trace) in observations.items():
            arms[name] = dict(
                backend=sample["backend"], tokens=sample["tokens"], steps=sample["steps"],
                program_sha256=digest(sample["programs"]), start_rng_sha256=digest(sample["start_rng"]),
                final_rng_sha256=digest(sample["rng"]), next_draw=sample["next_draw"],
                draws_sha256=digest([(step["rows"], step["version"], step["draws"]) for step in trace]),
                attention_sha256=digest([step["attention"] for step in trace]),
                choice_widths=[len(step["rows"]) for step in trace],
                middle_survivor_steps=sum(step["rows"] == [31] for step in trace),
            )
        if case["kind"] == "tail" and not arms["reference"]["middle_survivor_steps"]:
            raise ValueError("the frozen tail sample did not have a lone middle survivor")
        receipts.append(dict(panel_case(case), steps=arms["reference"]["steps"], arms=arms))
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


def check_run_faults(catalog, work, device, *, entry, program, model=None, variant="eager"):
    """Exercise retry and rollback through the coordinator on private sealed copies."""
    import shutil
    from unittest.mock import patch

    work, device = Path(work), torch.device(device)
    base = work / "sealed"
    with closing(open_replay_run(catalog, base, device, "reference")) as run:
        if model is not None:
            run.learner.load_compact(model)
        run.submit(json.loads(run.reader.prompt(entry)), program)
        run.drain()
        run.save()
        seals = evidence_seals(run)
        if not seals:
            raise ValueError("recovery fixture has no sealed discovery")
    opening = saved_status(base, immutable=True)
    published = opening["save_generation"], opening["checkpoint_digest"]
    credit = ("solved_full", "solved_short", "verified_structures")
    discovery_credit = {key: opening[key] for key in credit} | {"first_ids": opening["discovery_events"]["first_ids"]}

    def verify_prior(run):
        progress = run.progress()
        if (evidence_seals(run) != seals or any(progress[key] != opening[key] for key in credit)
                or progress["discovery_events"]["first_ids"] != discovery_credit["first_ids"]):
            raise ValueError("recovery changed sealed discoveries or counted discovery credit twice")

    def step(run, failure=None):
        jobs = []
        real_draw, injected = torch.multinomial, False
        start = run_state(run)

        def draw(*args, **kwargs):
            nonlocal injected
            tokens = real_draw(*args, **kwargs)
            if not injected and failure:
                injected = True
                if failure == "unsafe":
                    raise RuntimeError("injected execution error after a real draw")
                tokens[0, 0] = 0
            return tokens

        def submit(stage, job):
            # Observe the verification boundary. Release controlled completions
            # below so the worker's arrival timing cannot change the comparison.
            jobs.append((stage, job))

        with patch.object(run.workers, "submit", submit), patch.object(torch, "multinomial", draw):
            try:
                run.batch()
            except RuntimeError as error:
                if failure != "unsafe" or "injected execution error" not in str(error):
                    raise
                if jobs or run.decoded_pages or run.writer.sample_fallbacks:
                    raise ValueError("unsafe failure partially released proposals or retried")
                return dict(error=str(error), submissions=len(jobs), draws_injected=int(injected),
                            pending_pages=len(run.decoded_pages), fallbacks=run.writer.sample_fallbacks)
        if not jobs or run.writer.last_sample_backend != "reference":
            raise ValueError("recovery did not release reference work to verification")
        retry = run.writer.last_sample_fallback
        if bool(retry) != (failure == "recoverable") or bool(failure) != injected:
            raise ValueError("recoverable rejection was not recorded")
        # Exercise the actual verification workers with duplicate input from the
        # sealed publication. Its existing evidence and first-ID credit must persist.
        run.submit(json.loads(run.reader.prompt(entry)), program)
        run.drain()
        verify_prior(run)
        return dict(start=start, end=run_state(run), verification_submissions=len(jobs),
                    verification_sha256=digest(jobs), buffered_sha256=digest(list(run.decoded_pages)),
                    prior_seals_sha256=digest(seals), discovery_credit_sha256=digest(discovery_credit),
                    fallback=retry)

    def clone(name):
        return shutil.copytree(base, work / name)

    with closing(open_replay_run(catalog, clone("control"), device, "reference")) as run:
        reference = step(run)
    with closing(open_replay_run(catalog, clone("recoverable"), device, "device", variant)) as run:
        retry = step(run, "recoverable")
    if dict(retry, fallback=None) != reference:
        raise ValueError("retry changed verification work, draws or discovery credit")
    unsafe = clone("unsafe")
    with closing(open_replay_run(catalog, unsafe, device, "device", variant)) as run:
        stopped = step(run, "unsafe")
    current = saved_status(unsafe, immutable=True)
    bundle_sha256 = file_digest(unsafe / f"generation-{published[0]:08d}.pt")
    stopped.update(save_generation=current["save_generation"], checkpoint_digest=current["checkpoint_digest"],
                   bundle_sha256=bundle_sha256)
    if (stopped["save_generation"], stopped["checkpoint_digest"], bundle_sha256) != (*published, published[1]):
        raise ValueError("unsafe failure changed the last complete checkpoint")
    with closing(open_replay_run(catalog, unsafe, device, "reference")) as run:
        resumed = step(run)
    if resumed != reference:
        raise ValueError("reference restart after unsafe failure changed the continuation")
    with closing(open_replay_run(catalog, clone("cpu-reopen"), torch.device("cpu"), "reference")) as run:
        verify_prior(run)
        run.batch()
        if run.writer.last_sample_backend != "reference" or run.writer.last_sample_fallback:
            raise ValueError("CPU reference reopen did not generate a batch")
        cpu = dict(generation=run.archive.generation, checkpoint_digest=published[1], backend="reference",
                   prior_seals_sha256=digest(evidence_seals(run)), tokens=run.writer.decoded_tokens)
    return dict(publication=dict(generation=published[0], digest=published[1]), reference=reference, retry=retry,
                unsafe=stopped, reference_restart=resumed, cpu_reopen=cpu, device=device.type)


def triton_kernels(variant):
    if not variant.startswith("triton"):
        return {}
    from oeis_learn.triton_grammar import specializations

    mask = "legal_scores" if variant == "triton-fused-graph" else "legal"
    return {name: sorted(specializations[name]) for name in (mask, "advance")}


def warm_pair(writer, cases, *, repetitions=5):
    import time
    from .sampler_validation import alternating
    from oeis_learn.device_grammar import compile_events

    device = cases[0]["memory"].device
    began = time.monotonic_ns()
    for mode in ("reference", "device"):
        for case in cases:
            warmup = sample_case(writer, case, mode)
            if warmup["backend"] != mode or warmup["fallback"] is not None:
                raise ValueError(f"{mode} fell back during sampler warm-up")

    warmup_ns = time.monotonic_ns() - began
    builds = len(compile_events)
    captures = writer.variant_stats()["captures"]
    warmed_kernels = triton_kernels(writer.variant)

    def time_arm(mode):
        rows, details = {}, []
        writer.backend = mode
        for case in cases:
            torch.manual_seed(case["seed"])
            start_rng_sha256 = digest(generator_states(device))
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
            detail = dict(panel_case(case), elapsed_ns=elapsed, tokens=writer.decoded_tokens - tokens,
                          steps=writer.decoder_steps - steps, backend=mode, waits=writer.last_sample_waits,
                          max_group=writer.last_sample_max_group, program_sha256=digest(programs),
                          start_rng_sha256=start_rng_sha256)
            for key in ("elapsed_ns", "tokens", "steps", "waits"):
                row[key] += detail[key]
            row["max_group"] = max(row["max_group"], detail["max_group"])
            row["program_sha256"].append(detail["program_sha256"])
            details.append(detail)
        return dict(rows, cases=details)

    pairs = []
    for index in range(1, repetitions + 1):
        order = alternating(index)
        arms = {mode: time_arm(mode) for mode in order}
        for reference, candidate in zip(arms["reference"]["cases"], arms["device"]["cases"], strict=True):
            if any(candidate[field] != reference[field] for field in ("tokens", "steps", "program_sha256")):
                raise ValueError(f"{reference['kind']} timed calls changed the reference output or work")
        pairs.append(dict(order=order, **arms))
    return dict(variant=writer.variant, pairs=pairs, warmup_ns=warmup_ns,
                warmed_kernels=warmed_kernels,
                timed_builds=len(compile_events) - builds,
                timed_captures=writer.variant_stats()["captures"] - captures)


def require_writer(result, backend, phase):
    if result["backend"] != backend or result["fallback"]:
        raise ValueError(f"{backend} fell back during {phase}: {result['fallback']}")


def sampler_work(result):
    return {key: result[key] for key in ("backend", "fallback", "tokens", "steps")} | {
        "program_sha256": digest(result["programs"])}


def trace_case(writer, case, backend, output):
    """Use the PyTorch ROCm activity collector on a separate warmed fixed batch."""
    from oeis_learn.timing import CoordinatorTiming
    from .sampler_validation import DECODER_VARIANTS, summarize_trace

    device = case["memory"].device
    gpu = torch.profiler.ProfilerActivity.CUDA  # PyTorch uses this activity name for HIP.
    if gpu not in torch.profiler.supported_activities():
        raise IncompleteEvidence("this PyTorch/ROCm build cannot collect kernel and HIP API events")
    warmup = sample_case(writer, case, backend)
    require_writer(warmup, backend, "trace warm-up")
    torch.cuda.synchronize(device)
    torch.cuda.reset_peak_memory_stats(device)
    starting_bytes = torch.cuda.memory_allocated(device)
    timer = CoordinatorTiming(True)
    timer.trace = lambda phase: torch.profiler.record_function(f"oeis.{phase}")
    previous = writer.timing
    writer.timing = timer
    torch.manual_seed(case["seed"])
    try:
        with torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU, gpu]) as profile:
            with timer.span("sample"):
                result = sample_case(writer, case, backend, reset=False)
            with torch.profiler.record_function("oeis.harness_fence"):
                torch.cuda.synchronize(device)
    finally:
        writer.timing = previous
    profile.export_chrome_trace(str(output))
    require_writer(result, backend, "traced sampler call")
    receipt = summarize_trace(json.loads(output.read_text())["traceEvents"], decoder=writer.variant in DECODER_VARIANTS)
    if (not receipt["kernels"] or receipt["completion_waits"] != result["waits"]
            or receipt["observed_choices"] != result["steps"] or receipt["terminal_checks"] != 1):
        raise IncompleteEvidence(f"incomplete {backend} ROCm trace: {receipt['completion_waits']} captured of "
                                 f"{result['waits']} completion dependencies and {receipt['observed_choices']} "
                                 f"choices of {result['steps']}")
    receipt.update(steps=result["steps"], tokens=result["tokens"], warmup=sampler_work(warmup),
                   scheduled_max_group=result["max_group"],
                   scheduled_completion_waits=result["waits"], program_sha256=digest(result["programs"]),
                   trace_sha256=file_digest(output),
                   peak_extra_allocated_bytes=torch.cuda.max_memory_allocated(device) - starting_bytes,
                   grammar_storage_bytes=timer.counters["decode_grammar_storage_bytes"],
                   host_width_counts={k: v for k, v in timer.counters.items() if k.startswith("decode_rows_")})
    return receipt


def compiler_diagnostic(writer, cases, identity):
    import time
    from unittest.mock import patch
    from oeis_learn.device_grammar import DeviceGrammar

    case = cases[0]
    device = case["memory"].device
    controls = [observed_case(writer, case, "reference") for case in cases]

    def timed(case, phase):
        if device.type == "cuda":
            torch.cuda.synchronize(device)
        start = time.monotonic_ns()
        row = sample_case(writer, case, "device")
        if device.type == "cuda":
            torch.cuda.synchronize(device)
        require_writer(row, "device", phase)
        return dict(sampler_work(row), elapsed_ns=time.monotonic_ns() - start)

    eager = []
    for case, reference in zip(cases, controls, strict=True):
        compare_draws(reference, observed_case(writer, case, "device"), case, identity)
        eager.append(dict(panel_case(case), **timed(case, "eager compiler control")))

    builds, calls = [], []
    active = {}
    result = dict(timing_variant="eager", eager=dict(status="passed", cases=eager))
    unavailable_errors = (AttributeError, ImportError, RuntimeError, ValueError, OSError)
    try:
        from torch._dynamo.backends.registry import lookup_backend
        from torch._dynamo.exc import FailOnRecompileLimitHit
        from torch._dynamo.utils import counters, guard_failures

        # Dynamo's full-graph recompile limit uses a plain Exception subclass.
        unavailable_errors += (FailOnRecompileLimitHit,)
        inductor = lookup_backend("inductor")

        def build(graph, inputs):
            started = time.monotonic_ns()
            built = None
            try:
                built = inductor(graph, inputs)
                return built
            finally:
                operation = active["operation"]
                builds.append(dict(active, elapsed_ns=time.monotonic_ns() - started,
                                   kind="recompile" if any(b["operation"] == operation for b in builds) else "cold",
                                   complete=built is not None))

        from oeis_learn.device_grammar import direct_mask, advance_column

        def options(grammar, rows):
            tables = grammar.tables
            return direct_mask(rows, grammar.state, grammar.stack, tables.guard, tables.next_pool, tables.extra)

        def advance(grammar, rows, options, tokens, column):
            return advance_column(rows, options, tokens, grammar.state, grammar.stack, grammar.fault, column,
                                  grammar.tables.transition, grammar.tables.lanes)

        mask_graph = torch.compile(options, dynamic=True, fullgraph=True, backend=build)
        step_graph = torch.compile(advance, dynamic=True, fullgraph=True, backend=build)

        class CompiledGrammar(DeviceGrammar):
            def options(self, rows):
                active.update(operation="options", live_rows=rows.numel())
                return mask_graph(self, rows)

            def advance(self, rows, options, tokens, step):
                active.update(operation="advance", live_rows=rows.numel())
                safe, self.packet = step_graph(self, rows, options, tokens, self.history[:, step])
                return safe

            def boundary(self, rows):
                return self.packet

        def compile_counts():
            return dict(graphs=dict(counters.get("stats", {})), graph_breaks=dict(counters.get("graph_break", {})),
                        guard_failures=sum(map(len, guard_failures.values())))

        initial = compile_counts()
        with patch("oeis_learn.writer.DeviceGrammar", CompiledGrammar):
            for index, case in enumerate(cases):
                active.update(case=index, phase="first use")
                first = len(builds)
                row = timed(case, "compiled first use")
                calls.append(dict(row, case=index, phase=active["phase"],
                                  compilation_ns=sum(b["elapsed_ns"] for b in builds[first:])))
                active["phase"] = "parity"
                compare_draws(controls[index], observed_case(writer, case, "device"), case, identity)
            for index, case in enumerate(cases):
                active.update(case=index, phase="warm")
                first = len(builds)
                row = timed(case, "compiled warm call")
                calls.append(dict(row, case=index, phase=active["phase"],
                                  compilation_ns=sum(b["elapsed_ns"] for b in builds[first:])))
        final = compile_counts()
        if not builds:
            raise IncompleteEvidence("the compiler backend reported no graph builds")
        compiled = dict(status="measured", initial_counts=initial, final_counts=final,
                        guard_failures=final["guard_failures"] - initial["guard_failures"])
    except ReplayDifference as error:
        compiled = dict(status="rejected", reason=str(error), first_difference=dict(error.receipt, variant="compiled"))
    except unavailable_errors as error:
        reason = str(error) or type(error).__name__
        if error.__cause__ is not None:
            reason += "\n" + str(error.__cause__)
        compiled = dict(status="unavailable", reason=reason)
    result["compiled"] = dict(compiled, builds=builds, calls=calls)
    return result


def main(argv=None):
    import argparse
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("checks", "trace", "compiler", "fixed", "reproduce"))
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--immutable-source", action="store_true")
    from oeis_learn.writer_variants import ALL_VARIANTS
    from oeis_learn.device_grammar import grammar_factory, compile_events
    parser.add_argument("--variant", choices=ALL_VARIANTS, help="implementation pinned for a bakeoff trial")
    parser.add_argument("--receipt", type=Path, help="serialized first difference to reproduce")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip",
                        help="use cpu only for a first difference recorded on CPU")
    args = parser.parse_args(argv)
    if args.stage == "reproduce" and args.receipt is None:
        parser.error("reproduce requires --receipt")
    if args.stage != "reproduce" and (args.receipt is not None or args.device != "hip"):
        parser.error("only reproduce accepts --receipt or a CPU device")
    if args.device == "hip" and (not torch.version.hip or not torch.cuda.is_available()):
        parser.error("the workstation replay needs PyTorch with an available HIP device")
    torch.set_num_threads(1)
    device = torch.device("cuda", torch.cuda.current_device()) if args.device == "hip" else torch.device("cpu")
    args.output.mkdir(parents=True, exist_ok=True)
    result = {}
    check = None
    first_build = len(compile_events)
    triton_version = None
    try:
        learner, cases, identity = prepare(args.state, args.catalog, device, immutable=args.immutable_source)
        result["identity"] = identity
        writer = learner.writer
        receipt = json.loads(args.receipt.read_text()) if args.stage == "reproduce" else {}
        variant = args.variant or receipt.get("writer_variant", "eager")
        writer.variant = variant
        if args.variant:
            result["variant"] = variant
        if variant.startswith("triton"):
            import triton
            triton_version = triton.__version__
        # For the Rust decoder controls the batch under test already uses
        # native_mask. Retain the independent tensor comparison for SC-001.
        factory = grammar_factory("eager" if variant.startswith("rust-") else variant)
        if args.stage == "reproduce":
            if receipt["model"] != identity:
                raise ValueError("recorded model or frozen replay inputs differ from this publication and device")
            if receipt.get("variant") == "compiled":
                diagnostic = compiler_diagnostic(writer, [*cases[:4], cases[-1]], identity)
                observed = diagnostic["compiled"].get("first_difference")
            else:
                observed = replay_difference({k: v for k, v in receipt.items() if k != "writer_variant"},
                                             device, factory=factory, writer=writer, cases=cases)
                if "writer_variant" in receipt:
                    observed["writer_variant"] = variant
            if digest(observed) != digest(receipt):
                raise ValueError("the pinned inputs did not reproduce the recorded first difference")
            result.update(reproduced=True, first_difference=observed)
        elif args.stage == "checks":
            check = "grammar"
            result["grammar_detail"] = check_grammar(device, model_identity=identity, factory=factory)
            try:
                check_grammar(device, omit_choice=True, model_identity=identity, factory=factory)
            except ReplayDifference as omitted:
                receipt = omitted.receipt
                repeated = replay_difference(receipt, device, factory=factory)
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
            model = read_model(args.state, immutable=args.immutable_source)
            with TemporaryDirectory(dir=args.output) as scratch:
                result["resume_receipts"] = check_resume(
                    args.catalog, scratch, device, entry="A000004",
                    program="(program (return (int 0)))", model=model, variant=variant,
                )
            result[check] = True
            check = "faults"
            result["fault_receipts"] = check_faults(writer, cases[0])
            with TemporaryDirectory(dir=args.output) as scratch:
                result["run_fault_receipts"] = check_run_faults(
                    args.catalog, scratch, device, entry="A000004", program="(program (return (int 0)))", model=model, variant=variant,
                )
            result[check] = True
        elif args.stage == "trace":
            def trace_sample(case, suffix):
                return {mode: trace_case(writer, case, mode, args.output / f"{mode}{suffix}.trace.json")
                        for mode in ("reference", "device")}

            result["ordinary"] = [trace_sample(case, f".ordinary-{i}" if i else "") for i, case in enumerate(cases[:4])]
            result["tail"] = trace_sample(cases[-1], ".tail")
        elif args.stage == "compiler":
            result.update(compiler_diagnostic(writer, [*cases[:4], cases[-1]], identity))
        else:
            result.update(warm_pair(writer, cases))
        if args.variant:
            result["runtime"] = dict(writer.variant_stats(), builds=compile_events[first_build:],
                                     triton=triton_version, kernels=triton_kernels(variant))
    except IncompleteEvidence as error:
        result.update(incomplete=str(error), failed_check=check)
    except ImportError as error:
        if args.variant and args.stage == "checks":
            result.update(unavailable=str(error), failure="optional implementation unavailable")
        else:
            raise
    except Exception as error:
        # Optional compiler and driver exceptions can inherit directly from
        # Exception. Preserve them as disqualifications in the isolated process.
        if check is not None:
            result[check] = False
            result["failed_check"] = check
        result["failure"] = str(error) or type(error).__name__
        if error.__cause__ is not None:
            result["failure"] += "\n" + str(error.__cause__)
        if isinstance(error, ReplayDifference):
            result["first_difference"] = error.receipt
            if args.variant:
                result["first_difference"]["writer_variant"] = args.variant
    save_json(args.output / "result.json", result)
    return int("failure" in result)


if __name__ == "__main__":
    raise SystemExit(main())
