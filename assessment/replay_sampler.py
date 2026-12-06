"""Check sampler legality, output order and save/resume behavior on fixed inputs."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import random
import shutil
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import torch

from .collector import extract_legacy, file_digest, fingerprint, pinned_archive, save
from oeis_learn import _native
from oeis_learn.learning import Learner
from oeis_learn.run import Run
from oeis_learn.state import publication, saved_status, validate_model_publication
from oeis_learn.writer import EOS, PAD, VOCAB


def visible_prompts(catalog, revision, count):
    reader = _native.CatalogReader(str(catalog))
    if reader.revision != revision:
        raise ValueError("catalog and model publications differ")
    prompts, cursor = [], ""
    while len(prompts) < count:
        page = json.loads(reader.page(cursor, min(128, count - len(prompts))))
        if not page:
            raise ValueError(f"only {len(prompts)} usable prompts in the fixed catalog")
        prompts.extend(row["prompt"] for row in page if row["prompt"] is not None)
        cursor = page[-1]["entry"]
    return prompts


def seed_all(seed):
    random.seed(seed)
    torch.manual_seed(seed)


def rng_receipt(device):
    states = dict(python=fingerprint(random.getstate()), cpu=fingerprint(torch.get_rng_state().tolist()))
    if device.type == "cuda":
        states["hip"] = fingerprint(torch.cuda.get_rng_state(device).tolist())
    return states


def prepare(work, source, catalog, checkpoint, devices):
    db_dir = work / "db"
    status = saved_status(db_dir)
    if status.get("checkpoint_digest") != checkpoint:
        raise ValueError("starting save differs from the selected checkpoint")
    save(work / "before.json", status)
    with pinned_archive(db_dir) as db:
        identity, _, bundle = publication(db, status["save_generation"])
    model_file = source / f"model-{identity['generation']:08d}.pt"
    model_path = work / "model.pt"
    if model_file.is_file():
        shutil.copyfile(model_file, model_path)
    else:
        extract_legacy(source / bundle, model_path, db_dir, work / "before.json")
    model = torch.load(model_path, map_location="cpu", weights_only=True)
    with pinned_archive(db_dir) as db:
        if validate_model_publication(db, model) != identity:
            raise ValueError("compact model belongs to a different starting publication")

    prompts = visible_prompts(catalog, identity["catalog_revision"], 256)
    rng = random.Random(9517)
    groups = []
    for start in range(0, len(prompts), 64):
        budgets = [min(128, 4 + int(rng.expovariate(1 / 16))) for _ in range(64)]
        groups.append(("ordinary", prompts[start:start + 64], budgets))
    groups.append(("partial", prompts[:7], [4, 8, 12, 20, 36, 64, 128]))
    groups.append(("tail", prompts[:64], [4] * 31 + [128] + [4] * 32))
    cases = {}
    for name in devices:
        device = torch.device("cuda" if name == "hip" else "cpu")
        if name == "hip" and not torch.version.hip:
            raise ValueError("the fixed HIP replay requires a ROCm build of PyTorch")
        learner = Learner(device)
        learner.load_compact(model)
        fixed = []
        for i, (kind, rows, budgets) in enumerate(groups):
            memory, padding = learner.encode(rows)
            seed = 95000 + i
            if kind == "tail":
                # All rows except row 31 finish at step four. Select a real draw with a long tail.
                longest = 0
                for trial_seed in range(seed, seed + 64):
                    seed_all(trial_seed)
                    start = learner.writer.decoder_steps
                    learner.writer.sample(memory, padding, budgets)
                    steps = learner.writer.decoder_steps - start
                    if steps > longest:
                        longest, seed = steps, trial_seed
                    if longest >= 12:
                        break
            fixed.append(dict(kind=kind, entries=[p["entry"] for p in rows], budgets=budgets,
                              memory=memory.cpu(), padding=padding.cpu(), seed=seed))
        path = work / f"inputs-{name}.pt"
        torch.save(fixed, path)
        cases[name] = dict(hardware=torch.cuda.get_device_name(device) if name == "hip" else "cpu",
                           inputs_sha256=file_digest(path), cases=[
            {k: case[k] for k in ("kind", "entries", "budgets", "seed")} for case in fixed])
    return dict(publication=identity, model_sha256=file_digest(model_path), visible_prompts_sha256=fingerprint(prompts),
                torch_version=str(torch.__version__), rocm_version=torch.version.hip, devices=cases)


class ObservedGrammar:
    """Observe tokens on the normal multinomial path, outside all timed runs."""

    def __init__(self, native, tokens):
        self.native = native
        self.tokens = tokens
        self.live = list(range(len(tokens)))

    def masks(self):
        return self.native.masks()

    def fill_live_masks(self, destination):
        self.native.fill_live_masks(destination)
        reference = self.native.masks()
        if destination != bytes(value for i in self.live for value in reference[i]):
            raise ValueError("active grammar mask differs from the full mask")

    def step(self, selected):
        masks = self.native.masks()
        if any(not row[t] for row, t in zip(masks, selected, strict=True)):
            raise ValueError("illegal selected token")
        for i in self.live:
            self.tokens[i].append(selected[i])
        self.live = [i for i in self.live if selected[i] != EOS]
        return self.native.step(selected)

    def finish(self):
        return self.native.finish()


def grammar_check():
    short = "(program (return $index))"
    long = ("(program (local $b0 bigint) (set $b0 (param.get p0)) "
            "(return (add (get $b0) (param.get p0))))")
    labels = [json.loads(_native.tokens(s)) for s in (short, long, short)]
    native = _native.GrammarBatch([4, 128, 4])
    storage = memoryview(bytearray([255]) * (3 * len(VOCAB)))
    for step in range(max(map(len, labels))):
        live = [i for i, row in enumerate(labels) if step < len(row)]
        view = storage[:len(live) * len(VOCAB)]
        native.fill_live_masks(view)
        reference = native.masks()
        if view != bytes(v for i in live for v in reference[i]):
            raise ValueError("typed fixture mask differs")
        native.step([row[step] if step < len(row) else PAD for row in labels])
    if len(native.finish()) != len(labels):
        raise ValueError("typed fixture lost a row")
    try:
        _native.GrammarBatch([4]).step([PAD])
    except ValueError:
        return
    raise ValueError("native grammar accepted PAD on a live row")


def resume_check(catalog, model, name):
    def continuation(run):
        rows = []

        def record(prompt, structure, *, source, **kwargs):
            if source == "model":
                rows.append((prompt["entry"], structure, run.proposal_version))
        with patch.object(run, "propose", record):
            while run.decoded_pages:
                run.release_page()
            buffered = len(rows)
            run.decode_pages()
            while run.decoded_pages:
                run.release_page()
        if not buffered or len(rows) == buffered:
            raise ValueError("expected both buffered and freshly decoded pages")
        return dict(buffered=rows[:buffered], fresh=rows[buffered:], rng=rng_receipt(run.device),
                    search=fingerprint(run.rng.getstate()), learning=fingerprint(run.learning_rng.getstate()),
                    tokens=run.writer.decoded_tokens, steps=run.writer.decoder_steps)

    with TemporaryDirectory() as tmp:
        def open_run():
            return Run(catalog, Path(tmp), name, seed=953, fast_workers=1, solver_workers=1, check_workers=1)
        with closing(open_run()) as run:
            run.learner.load_compact(model)
            run.decode_pages()
            with patch.object(run, "propose"):
                run.release_page()
            if not run.decoded_pages:
                raise ValueError("expected buffered eight-row pages")
            run.save()
            expected = continuation(run)
        with closing(open_run()) as run:
            actual = continuation(run)
    if expected != actual:
        raise ValueError("buffered page release or the next fresh page changed across resume")
    return actual


def replay(work, catalog, name, verify, candidate=False):
    device = torch.device("cuda" if name == "hip" else "cpu")
    learner = Learner(device)
    model = torch.load(work / "model.pt", map_location="cpu", weights_only=True)
    learner.load_compact(model)
    cases = torch.load(work / f"inputs-{name}.pt", map_location=device, weights_only=True)
    writer = learner.writer
    results = []
    if verify and candidate:
        grammar_check()
    for case in cases:
        args = case["memory"], case["padding"], case["budgets"]
        seed_all(case["seed"])
        writer.sample(*args)  # Warm the same shapes and positions before either pass.
        seed_all(case["seed"])
        tokens, steps = writer.decoded_tokens, writer.decoder_steps
        if verify:
            rows = [[] for _ in case["entries"]]
            native = _native.GrammarBatch
            with patch.object(_native, "GrammarBatch", lambda budgets: ObservedGrammar(native(budgets), rows)):
                programs = writer.sample(*args)
            result = dict(tokens_by_row=rows, programs=programs, entries=case["entries"], rng=rng_receipt(device))
            if writer.decoded_tokens - tokens != sum(map(len, rows)) or writer.decoder_steps - steps != max(map(len, rows)):
                raise ValueError("decoder counters disagree with observed choices")
            result["live_rows_by_step"] = [sum(len(row) > i for row in rows) for i in range(max(map(len, rows)))]
        else:
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            cpu, wall = time.thread_time_ns(), time.perf_counter_ns()
            writer.sample(*args)
            if device.type == "cuda":
                torch.cuda.synchronize(device)
            result = dict(wall_ns=time.perf_counter_ns() - wall, thread_cpu_ns=time.thread_time_ns() - cpu)
        results.append(dict(kind=case["kind"], tokens=writer.decoded_tokens - tokens,
                            steps=writer.decoder_steps - steps, **result))
    output = dict(cases=results)
    if verify:
        output["resume"] = resume_check(catalog, model, name)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "verify", "time"))
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--catalog", type=Path, required=True)
    p.add_argument("--source", type=Path)
    p.add_argument("--checkpoint")
    p.add_argument("--device", choices=("cpu", "hip"))
    p.add_argument("--candidate", action="store_true")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if (expected := os.environ.get("OEIS_EXPECT_REVISION")) and _native.build_revision() != expected:
        raise ValueError("installed learner revision differs from the selected image")
    torch.set_num_threads(1)
    if args.action == "prepare":
        if not args.source or not args.checkpoint:
            p.error("prepare needs --source and --checkpoint")
        result = prepare(args.work, args.source, args.catalog, args.checkpoint,
                         [args.device] if args.device else ["cpu", "hip"])
    else:
        if not args.device:
            p.error("verify and time need --device")
        result = replay(args.work, args.catalog, args.device, args.action == "verify", args.candidate)
    save(args.output, result)


if __name__ == "__main__":
    main()
