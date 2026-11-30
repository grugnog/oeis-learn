"""One resident encoder/writer and the native discovery pipeline."""

import json
import os
import random
import signal
import sqlite3
import subprocess
import sys
import time
from itertools import islice
from pathlib import Path

import torch

from . import _native
from .learning import Learner
from .state import Archive, replay, saved_status, timed_summary
from .workers import Workers


class Parents:
    """The current winner and the strongest witness at each visible position."""

    def __init__(self):
        self.winner = None
        self.by_position = {}

    @staticmethod
    def rank(p):
        score = p["score"]
        return score["exact"], -score["mean_error"]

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


def provenance():
    code = os.environ.get("OEIS_CODE_REVISION")
    if not code:
        root = Path(__file__).resolve().parents[2]
        if (root / ".git").exists():
            try:
                code = subprocess.check_output(
                    ["git", "-C", str(root), "rev-parse", "HEAD"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except (OSError, subprocess.CalledProcessError):
                pass
    return dict(code_revision=code, image_digest=os.environ.get("OEIS_IMAGE_DIGEST"))


class Run:
    def __init__(
        self, catalog, state, device, *, seed=None, clock=time.monotonic, started=None
    ):
        self.clock = clock
        self.started = clock() if started is None else started
        self.elapsed_base = 0.0
        self.last_save = self.started
        if device == "hip" and not (torch.version.hip and torch.cuda.is_available()):
            raise ValueError("requested HIP device is unavailable")
        self.device = torch.device("cuda" if device == "hip" else "cpu")
        if device == "cpu":
            torch.set_num_threads(min(4, torch.get_num_threads()))
        self.catalog_path = str(Path(catalog).resolve())
        self.reader = _native.CatalogReader(self.catalog_path)
        self.archive = Archive(state, self.reader.revision)
        try:
            self.initialize(seed)
        except BaseException:
            self.archive.close()
            raise

    def initialize(self, seed):
        self.rng = random.Random(seed)
        if seed is not None:
            torch.manual_seed(seed)
        self.learner = Learner(self.device)
        self.encoder, self.writer = self.learner.encoder, self.learner.writer
        self.learning_rng = random.Random(self.rng.getrandbits(64))
        self.parents = {}
        self.ordinal = 0
        self.learn_due = False
        self.proposal_version = None
        self.worker_failures = 0
        self.cursor = ""
        self.passes = 0
        self.pass_usable = 0
        self.source_errors = 0
        self.last_source_error = None
        self.counts = _native.BestCounts()
        self.metadata = []

        gen, bundle, summary = self.archive.select()
        pending = []
        if bundle is not None:
            pending = self.restore(bundle, summary)
        meta = provenance()
        if any(meta.values()) and (not self.metadata or self.metadata[-1] != meta):
            self.metadata.append(meta)
        self.archive.activate(gen)
        self.workers = Workers(self.catalog_path, on_verified=self.verified)
        for stage, job in pending:
            self.workers.submit(stage, job)

    def restore(self, bundle, summary):
        try:
            self.learner.restore(bundle["learner"])
            rng = bundle["rng"]
            self.rng.setstate(rng["search"])
            self.learning_rng.setstate(rng["learning"])
            torch.set_rng_state(rng["torch"])
            if self.device.type == "cuda" and rng.get("hip") is not None:
                torch.cuda.set_rng_state(rng["hip"], self.device)
            self.cursor, self.passes, self.ordinal = bundle["catalog_order_cursor"]
            self.counts.update(list(bundle["best_visible"].items()))
            self.metadata = list(bundle.get("metadata", []))
            search = bundle["pending_search"]
            self.pass_usable = search.get("pass_usable", int(bool(self.cursor)))
            self.source_errors = search.get("source_errors", 0)
            self.last_source_error = search.get("last_source_error")
            self.learn_due = search["learn_due"]
            self.proposal_version = search.get("proposal_version")
            self.worker_failures = search["worker_failures"]
            for entry, (winner, witnesses) in search["parents"].items():
                pool = Parents()
                pool.winner = winner
                pool.by_position = witnesses
                pool.choices()
                self.parents[entry] = pool
            pending = search["jobs"]
            for stage, job in pending:
                if (
                    stage not in {"fast", "solver", "visible", "admit"}
                    or job["cursor"] > self.ordinal
                    or job["prompt"]["revision"] != self.reader.revision
                ):
                    raise ValueError("incompatible pending job")
            self.elapsed_base = summary["elapsed_seconds"]
            return pending
        except (KeyError, TypeError, RuntimeError, ValueError) as exc:
            raise ValueError(
                f"incompatible search or learner checkpoint: {exc}"
            ) from exc

    def capture(self):
        return dict(
            learner=self.learner.capture(),
            rng=dict(
                search=self.rng.getstate(),
                learning=self.learning_rng.getstate(),
                torch=torch.get_rng_state(),
                hip=torch.cuda.get_rng_state(self.device)
                if self.device.type == "cuda"
                else None,
            ),
            catalog_order_cursor=(self.cursor, self.passes, self.ordinal),
            pending_search=dict(
                learn_due=self.learn_due,
                pass_usable=self.pass_usable,
                source_errors=self.source_errors,
                last_source_error=self.last_source_error,
                proposal_version=self.proposal_version,
                worker_failures=self.worker_failures,
                jobs=self.workers.pending(),
                parents={
                    entry: (p.winner, p.by_position)
                    for entry, p in self.parents.items()
                },
            ),
            best_visible=self.counts.snapshot(),
            metadata=self.metadata,
        )

    def elapsed(self):
        return self.elapsed_base + (self.clock() - self.started)

    def save(self):
        # Workers may finish their private computation while the owner captures
        # unconsumed jobs. Only the owner can change parents, weights and evidence.
        self.archive.publish(self.capture(), self.progress(), self.elapsed)
        self.last_save = self.clock()

    def maybe_save(self):
        if self.clock() - self.last_save >= 3600.0:
            self.save()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        try:
            if kind is None:
                self.save()
        finally:
            self.workers.close()
            self.archive.close()

    def page(self):
        rows = json.loads(self.reader.page(self.cursor, 8))
        if not rows and self.cursor:
            if self.pass_usable == 0:
                raise ValueError(f"catalog pass contained no usable prompts: {self.last_source_error}")
            self.pass_usable = 0
            self.passes += 1
            self.cursor = ""
            rows = json.loads(self.reader.page("", 8))
        if not rows:
            raise ValueError("catalog inventory is empty")
        self.cursor = rows[-1]["entry"]
        prompts = []
        for row in rows:
            if row["prompt"] is not None:
                prompts.append(row["prompt"])
            else:
                self.source_errors += 1
                self.last_source_error = f"{row['entry']}: {row['error']}"
        self.pass_usable += len(prompts)
        return prompts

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
        visible_counts = []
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
                visible_counts.append((entry, score["exact"]))
                parent = dict(
                    structure=job["fit"]["structure"],
                    assignment=job["fit"]["assignment"],
                    score=score,
                )
                self.parents.setdefault(entry, Parents()).add(parent)
                if all(score["match_mask"]):
                    self.workers.submit("admit", dict(job, executable=exe))

        if visible_counts:
            self.counts.update(visible_counts)

    def verified(self, discovery):
        self.archive.accept(discovery)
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
        self.proposal_version = self.writer.version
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
        if self.archive.examples:
            self.learn_due = True

    def drain(self, learn=True):
        while self.workers.depth():
            self.accept_results(self.workers.poll(0.1))
        if learn:
            self.train_pending()

    def progress(self):
        counts = dict(
            model_version=self.writer.version,
            source_errors=self.source_errors,
            last_source_error=self.last_source_error,
            save_generation=self.archive.generation,
            visible_terms_matched=self.counts.total,
            reserved_terms_verified=self.archive.reserved,
            sequences_solved=self.archive.full + self.archive.short,
            solved_full=self.archive.full,
            solved_short=self.archive.short,
            worker_failures=self.worker_failures,
            proposal_model_version=self.proposal_version,
        )
        return timed_summary(counts, self.elapsed())


def dispatch_command(args, started=None):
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
            with Run(args.catalog, args.state, args.device, started=started) as run:
                reported = 0
                next_report = 0.0
                while not stop:
                    run.batch()
                    run.maybe_save()
                    solved = len(run.archive.examples)
                    if run.clock() >= next_report or (solved and not reported):
                        print(
                            json.dumps(
                                dict(
                                    run.progress(),
                                    active_workers=run.workers.activity(),
                                    example_ids=list(
                                        islice(reversed(run.archive.examples), 3)
                                    ),
                                )
                            ),
                            flush=True,
                        )
                        reported = solved
                        next_report = run.clock() + 5
        return 0
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
