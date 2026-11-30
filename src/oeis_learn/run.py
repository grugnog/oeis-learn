"""One resident encoder/writer and the native discovery pipeline."""
import json
import random
import signal
import sys
import time
from pathlib import Path

import torch
from . import _native
from .encoder import Encoder, features
from .writer import Writer
from .state import Archive, replay, saved_status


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
        self.archive = Archive(state,self.reader.revision)
        self.rng = random.Random(seed)
        if seed is not None:
            torch.manual_seed(seed)
        self.encoder = Encoder().to(self.device).eval()
        self.writer = Writer().to(self.device).eval()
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
        return min(128, 4 + int(self.rng.expovariate(1/16)))

    def proposals(self, prompts):
        memory, padding = self.encoder(features(prompts,self.device))
        model = self.writer.sample(memory,padding,[self.budget() for _ in prompts])
        independent = _native.draws([(self.budget(),self.rng.getrandbits(64)) for _ in prompts])
        return [(p,s) for p,a,b in zip(prompts,model,independent) for s in (a,b)]

    @torch.no_grad()
    def batch(self):
        prompts = self.page()
        if not prompts:
            return
        jobs = self.proposals(prompts)
        fits = json.loads(_native.fit_batch([(s,p["terms"]) for p,s in jobs],True))
        fitted = [(p,f) for (p,_),f in zip(jobs,fits) if f["ground"] is not None]
        scores = json.loads(_native.visible_batch([(f["ground"],p["terms"]) for p,f in fitted]))
        checks = []
        for (p,f),(exe,matches) in zip(fitted,scores):
            entry = p["entry"]
            self.best[entry] = max(self.best.get(entry,0),sum(matches))
            if all(matches):
                checks.append((entry,f["structure"],json.dumps(exe)))
        for result in self.reader.check_batch(self.reader.revision,checks):
            if result:
                self.archive.accept(json.loads(result))

    def drain(self):
        """All submitted work is complete at a synchronous batch boundary."""

    def progress(self):
        reserved = [next(iter(examples.values()))[2] for examples in self.archive.examples.values()]
        elapsed = self.clock() - self.started
        full = reserved.count(80)
        return dict(model_version=self.writer.version,save_generation=self.archive.generation,
                    visible_terms_matched=sum(self.best.values()),reserved_terms_verified=sum(reserved),
                    sequences_solved=len(reserved),solved_full=full,solved_short=len(reserved)-full,
                    elapsed_seconds=elapsed,new_full_solves_per_hour=full*3600/elapsed if elapsed else 0.)


def dispatch_command(args):
    try:
        if args.command == "status":
            print(json.dumps(saved_status(args.state)))
        elif args.command == "replay":
            rows = replay(args.catalog,args.state,args.entry)
            print(json.dumps(rows))
            return int(any(r["outcome"]!="pass" for r in rows))
        else:
            stop = False
            def request_stop(*_):
                nonlocal stop
                stop = True
            signal.signal(signal.SIGINT,request_stop)
            signal.signal(signal.SIGTERM,request_stop)
            with Run(args.catalog,args.state,args.device) as run:
                while not stop:
                    run.batch()
                    print(json.dumps(dict(run.progress(),example_ids=list(run.archive.examples)[-3:])),flush=True)
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc),file=sys.stderr)
        return 1
