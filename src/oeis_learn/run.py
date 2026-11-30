"""One resident encoder/writer and the native discovery pipeline."""

import json
import random
import signal
import sys
import time
from pathlib import Path

import torch
from . import _native
from .learning import Learner
from .workers import Workers
from .state import Archive, replay, saved_status


class Parents:
    """The current winner and the strongest witness at each visible position."""

    def __init__(self):
        self.winner = None
        self.by_position = {}

    @staticmethod
    def rank(p):
        score = p["score"]
        return (sum(score["match_mask"]), -sum(score["errors"]) / len(score["errors"]))

    def add(self, candidate):
        rank = self.rank(candidate)
        if self.winner is None or rank > self.rank(self.winner):
            self.winner = candidate
        for i, matched in enumerate(candidate["score"]["match_mask"]):
            previous = self.by_position.get(i)
            if matched and (previous is None or rank > self.rank(previous)):
                self.by_position[i] = candidate

    def choices(self):
        if self.winner is None:
            return []
        choices = [self.winner]
        seen = {(self.winner["structure"], tuple(self.winner["assignment"]))}
        for i, matched in enumerate(self.winner["score"]["match_mask"]):
            p = self.by_position.get(i)
            if not matched and p is not None:
                key = (p["structure"], tuple(p["assignment"]))
                if key not in seen:
                    choices.append(p)
                    seen.add(key)
        return choices


class Run:
    def __init__(self, catalog, state, device, *, seed=None, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        if device == "hip" and not (torch.version.hip and torch.cuda.is_available()):
            raise ValueError("requested HIP device is unavailable")
        self.device = torch.device("cuda" if device == "hip" else "cpu")
        if device == "cpu":
            torch.set_num_threads(min(4, torch.get_num_threads()))
        self.catalog_path = str(Path(catalog).resolve())
        self.reader = _native.CatalogReader(self.catalog_path)
        self.archive = Archive(state, self.reader.revision)
        self.rng = random.Random(seed)
        if seed is not None:
            torch.manual_seed(seed)
        self.learner = Learner(self.device)
        self.encoder, self.writer = self.learner.encoder, self.learner.writer
        self.learning_rng = random.Random(self.rng.getrandbits(64))
        self.workers = Workers(self.catalog_path)
        self.parents = {}
        self.ordinal = 0
        self.learn_due = False
        self.worker_failures = 0
        self.cursor = ""
        self.passes = 0
        self.best = {}
        self.stopping = False

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                self.drain()
                self.archive.publish(self.progress())
        finally:
            self.workers.close()
            self.archive.close()

    def page(self):
        rows = json.loads(self.reader.page(self.cursor, 8))
        if not rows and self.cursor:
            self.passes += 1
            self.cursor = ""
            rows = json.loads(self.reader.page("", 8))
        if not rows:
            raise ValueError("catalog inventory is empty")
        self.cursor = rows[-1]["entry"]
        return [r["prompt"] for r in rows if r["prompt"]]

    def budget(self):
        # A short draw can close immediately. Larger trees retain all legal operations.
        return min(128, 4 + int(self.rng.expovariate(1 / 16)))

    def encode(self, prompts):
        return self.learner.encode(prompts)

    def edit(self, prompt, parent):
        refit = bool(parent["assignment"]) and self.rng.random() < 0.5
        return _native.edits(
            [
                (
                    parent["structure"],
                    len(prompt["terms"]),
                    self.rng.getrandbits(64),
                    refit,
                )
            ]
        )[0]

    def submit(self, prompt, structure, subset=None):
        self.ordinal += 1
        job = dict(
            cursor=self.ordinal,
            prompt=prompt,
            structure=structure,
            subset=list(range(len(prompt["terms"]))) if subset is None else subset,
        )
        self.workers.submit("fast", job)

    def accept_results(self, results):
        for stage, job, result, error in results:
            if error:
                self.worker_failures += 1
                continue
            if stage in ("fast", "solver"):
                if result["outcome"] == "needs_solver":
                    self.workers.submit("solver", job)
                elif result["ground"] is not None:
                    self.workers.submit("visible", dict(job, fit=result))
            elif stage == "visible":
                exe, score = result
                entry = job["prompt"]["entry"]
                self.best[entry] = max(self.best.get(entry, 0), score["exact"])
                parent = dict(
                    structure=job["fit"]["structure"],
                    assignment=job["fit"]["assignment"],
                    score=score,
                )
                self.parents.setdefault(entry, Parents()).add(parent)
                if all(score["match_mask"]):
                    self.workers.submit("admit", dict(job, executable=exe))
            elif result is not None:
                self.archive.accept(result)
                self.learn_due = True

    def train_pending(self):
        if self.learn_due:
            self.learner.update(self.archive, self.learning_rng)
            self.learn_due = False

    def batch(self):
        self.accept_results(self.workers.poll())
        self.train_pending()
        if self.workers.depth() > 96:
            self.accept_results(self.workers.poll(0.05))
            return
        prompts = self.page()
        if not prompts:
            return
        memory, padding = self.encode(prompts)
        model = self.writer.sample(memory, padding, [self.budget() for _ in prompts])
        independent = _native.draws(
            [(self.budget(), self.rng.getrandbits(64)) for _ in prompts]
        )
        for prompt, a, b in zip(prompts, model, independent):
            self.submit(prompt, a)
            self.submit(prompt, b)
            parents = self.parents.get(prompt["entry"])
            if parents:
                edited, subset = self.edit(prompt, self.rng.choice(parents.choices()))
                self.submit(prompt, edited, subset)
        self.workers.dispatch()

    def drain(self, learn=True):
        while self.workers.depth():
            self.accept_results(self.workers.poll(0.1))
        if learn:
            self.train_pending()

    def cancel_workers(self):
        for i, slot in enumerate(self.workers.slots):
            if slot.active:
                self.accept_results(self.workers.cancel(i))

    def progress(self):
        reserved = [
            next(iter(examples.values()))[2]
            for examples in self.archive.examples.values()
        ]
        elapsed = self.clock() - self.started
        full = reserved.count(80)
        return dict(
            model_version=self.writer.version,
            save_generation=self.archive.generation,
            visible_terms_matched=sum(self.best.values()),
            reserved_terms_verified=sum(reserved),
            sequences_solved=len(reserved),
            solved_full=full,
            solved_short=len(reserved) - full,
            elapsed_seconds=elapsed,
            new_full_solves_per_hour=full * 3600 / elapsed if elapsed else 0.0,
        )


def dispatch_command(args):
    try:
        if args.command == "status":
            print(json.dumps(saved_status(args.state)))
        elif args.command == "replay":
            rows = replay(args.catalog, args.state, args.entry)
            print(json.dumps(rows))
            return int(any(r["outcome"] != "pass" for r in rows))
        else:
            stop = False

            def request_stop(*_):
                nonlocal stop
                stop = True

            signal.signal(signal.SIGINT, request_stop)
            signal.signal(signal.SIGTERM, request_stop)
            with Run(args.catalog, args.state, args.device) as run:
                while not stop:
                    run.batch()
                    print(
                        json.dumps(
                            dict(
                                run.progress(),
                                example_ids=list(run.archive.examples)[-3:],
                            )
                        ),
                        flush=True,
                    )
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
