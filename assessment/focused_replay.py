"""Fixed G95 workloads executed inside both learner images by trial-focused.py."""

import argparse
from collections import Counter
from contextlib import ExitStack, closing
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import random
import resource
import sqlite3
import statistics
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import torch

from . import replay_fast, replay_recipients, replay_sampler
from .collector import file_digest, fingerprint, pinned_archive, read, save
from .export_stopped import first_solutions, write_line
from .focused_inputs import CHECKPOINT, FIRST_SOLUTIONS
from oeis_learn import _native, learning
from oeis_learn.matching import prepare_index
from oeis_learn.run import Run
from oeis_learn.state import Archive, ArchivedEvidence
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers
from oeis_learn.writer import DecoderCache


def prepare(data, catalog, core, source, checkpoint, device):
    # The host copied the stopped DB and any WAL into private writable storage.
    with closing(sqlite3.connect(data / "db/archive.sqlite")) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode=DELETE")
    devices = ["cpu", "hip"] if device == "hip" else ["cpu"]
    identity = replay_sampler.prepare(data, source, catalog, checkpoint, devices)
    before = read(data / "before.json")
    settings = dict(save_generation=95, discovery_policy="trial", fast_workers=2, solver_workers=16,
                    check_workers=8, solver_fit_seconds=30, proposal_batch_size=64, training_batch_size=32,
                    archive_transfer=True, cross_target_matching=True, independent_draw_rate=1)
    if any(before.get(k) != v for k, v in settings.items()):
        raise ValueError("expected the stopped G95 trial publication")
    probes = freeze_workloads(data, core, catalog, identity["publication"])
    if len(probes) != 184:
        raise ValueError(f"expected 184 frozen G95 probes, got {len(probes)}")
    save(data / "probes.json", probes)
    _, identity["visible_index"] = prepare_index(str(catalog), data, before["catalog_revision"], lambda: False)
    with pinned_archive(data / "db") as db:
        rows = list(db.execute("SELECT entry,prompt,target,reserved FROM discoveries WHERE generation<=95 "
                               "ORDER BY generation,rowid LIMIT 32"))
    if len(rows) != 32:
        raise ValueError("expected 32 verified examples")
    save(data / "training.json", [(e, json.loads(p), json.loads(t), n) for e, p, t, n in rows])
    return dict(identity, settings=settings)


def freeze_workloads(data, core, catalog, publication):
    core_model = read(core / "trial-model.json")
    if any(core_model.get(key) != value for key, value in publication.items()):
        raise ValueError("core model receipt and learner publication disagree")
    frozen = read(core / "frozen.json")
    if (frozen["arms"]["trial"]["publication"] != publication
            or frozen["panel_sha256"] != file_digest(core / "panel.json")):
        raise ValueError("frozen draws disagree with the starting publication or panel")
    with TemporaryDirectory() as tmp:
        solutions = core / FIRST_SOLUTIONS
        if not solutions.is_file():
            # The original handoff report predates the export of this derived table.
            solutions = Path(tmp) / "first-solutions.jsonl"
            with pinned_archive(data / "db") as db, solutions.open("w") as stream:
                for row in first_solutions(db, publication["catalog_revision"], publication["generation"]):
                    write_line(stream, row)
        batches = {}
        for mix in ("endpoints", "verified"):
            jobs, pauses, cadence = replay_fast.workload(core, 1, mix, solutions=solutions)
            batches[mix] = dict(jobs=jobs, pauses=pauses, cadence=cadence)
        save(data / "jobs.json", batches)
        return list(replay_recipients.freeze(core, catalog, solutions=solutions))


def stats(timing):
    return {**timing.counters, **{phase + suffix: pair[i] for phase, pair in timing.totals.items()
                                  for i, suffix in enumerate(("_wall_ns", "_cpu_ns")) if phase != "other"}}


def workers(data, catalog, device, stack):
    inputs = read(data / "jobs.json")
    timing = CoordinatorTiming(True)
    pool = replay_fast.TimedWorkers(2, solver_workers=16, check_workers=8, timing=timing)
    stack.callback(pool.close)

    def run(verify):
        before = Counter(stats(timing))
        rows = []
        for mix, backlog in (("endpoints", 2), ("verified", 96)):
            batch = inputs[mix]
            rows.append(replay_fast.measure(pool, batch["jobs"], batch["pauses"], batch["cadence"], True, backlog))
        counts = dict(Counter(stats(timing)) - before)
        jobs = sum(r["jobs"] for r in rows)
        counts["jobs"] = jobs
        for key, denom in (("dispatch_slots", "assignments"), ("lane_count_slots", "assignments"),
                           ("drain_slots", "reply_messages"), ("reply_messages", "wakeups")):
            if counts.get(denom):
                counts[f"{key}_per_{denom}"] = counts.get(key, 0) / counts[denom]
        counts["cpu_ns_per_job"] = sum(r["cpu_ns"] for r in rows) / jobs
        counts["jobs_per_second"] = jobs / sum(r["seconds"] for r in rows)
        for mix, row in zip(("sparse", "backlogged"), rows):
            if row["p99_refill_ms"] is not None:
                counts[mix + "_p99_refill_ms"] = row["p99_refill_ms"]
        return counts["cpu_ns_per_job"], counts, [r["result_sha256"] for r in rows]
    return run


def matching(data, catalog, device, stack, opening=81):
    reader = _native.CatalogReader(str(catalog))
    stream = read(data / "probes.json")
    jobs = []
    for row in stream:
        item = row["replay"]
        entry = item["source_entry"]
        ground = _native.validate_assignment(item["structure"], item["assignment"])
        terms = json.loads(reader.prompt(entry))["terms"]
        jobs.append((str(data / "visible-index.sqlite"), entry, ground, terms, row["cursor"], row["cursor"]))

    def run(verify):
        previous = getattr(reader, "visible_evaluations", 0)
        start = time.thread_time_ns()
        results = [json.loads(reader.indexed_visible(*job)) for job in jobs]
        ns = time.thread_time_ns() - start
        receipt = None
        if verify:
            projected = []
            for row, (_, _, probe) in zip(stream, results, strict=True):
                entries = [entry for terms, group in probe["hits"] for entry in group]
                projected.append(dict(row, unexamined=probe["truncated"], replay=dict(row["replay"], entries=entries)))
            verdicts = []
            receive = Workers.receive

            def observe(pool, slot, event, answers, error):
                if event == "done" and slot.stage == "cross_admit":
                    for job, answer in zip(islice(slot.active, len(answers)), answers, strict=True):
                        verdicts.append([job["origin"]["source_cursor"], job["prompt"]["entry"],
                                         bool(job.get("reserved")), fingerprint(answer)])
                return receive(pool, slot, event, answers, error)

            with pinned_archive(data / "db") as db, patch.object(Workers, "receive", observe):
                audit = replay_recipients.compare(catalog, projected, 4, db, opening)
            if len(verdicts) != sum(arm["checks"] for arm in audit["arms"].values()):
                raise ValueError("missing independent recipient verdicts")
            receipt = dict(native=fingerprint(results), audit=audit, ordered_verdicts=fingerprint(verdicts))
        evaluations = getattr(reader, "visible_evaluations", previous + len(jobs)) - previous
        return ns / len(jobs), dict(probes=len(jobs), native_evaluations=evaluations, evaluations_per_probe=evaluations / len(jobs)), receipt
    return run


def archive(data, catalog, device, stack, limit=16384):
    reader = _native.CatalogReader(str(catalog))
    db = stack.enter_context(pinned_archive(data / "db"))

    def run(verify):
        timing = CoordinatorTiming(True)
        with TemporaryDirectory() as tmp, closing(Archive(Path(tmp), reader.revision, trial=True, timing=timing)) as target:
            evidence = ArchivedEvidence(db, reader)
            start = time.perf_counter_ns()
            target.load_examples(evidence, islice(evidence.records(95), limit), None)
            ns = time.perf_counter_ns() - start
            n = target.verified_structures
            if n != limit:
                raise ValueError(f"expected {limit} archived examples, got {n}")
            receipt = None
            if verify:
                digest = hashlib.sha256()
                for key, tags in target.origin_records.items():
                    entry, structure = key
                    digest.update(fingerprint([key, tags, target.examples[entry][structure]]).encode())
                receipt = dict(ordered=digest.hexdigest(), entries=fingerprint(target.entry_ids),
                               draws=fingerprint(list(target.sample_examples(random.Random(95), 32))))
        with TemporaryDirectory() as tmp, closing(Run(catalog, Path(tmp), "cpu", seed=95,
                fast_workers=1, solver_workers=1, check_workers=1)) as small:
            small.timing.enabled = True
            start = time.perf_counter_ns()
            small.save()
            saved_ns = time.perf_counter_ns() - start
            checkpoint, = Path(tmp).glob("generation-*.pt")
            metrics = dict(rows=n, rows_per_second=n * 1e9 / ns, save_ns=saved_ns, bundle_bytes=checkpoint.stat().st_size,
                           **stats(timing), **stats(small.timing))
            if verify:
                generation, bundle, summary = small.archive.select()
                receipt["publication"] = [generation, bundle["learner"]["version"], summary["compact_weights_sha256"]]
        return ns / n, metrics, receipt
    return run


def tensor_digest(tensor):
    digest = hashlib.sha256(json.dumps([str(tensor.dtype), list(tensor.shape)]).encode())
    octets = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
    for chunk in octets.split(65536):
        digest.update(bytes(chunk.tolist()))
    return digest.hexdigest()


def sync(device):
    if device.type == "cuda":
        torch.cuda.synchronize(device)


def observe_uploads(function, label, counters):
    # Inspect the Python packing paths outside the measured update.
    def observe(*args, **kwargs):
        to, tensor, frombuffer = torch.Tensor.to, torch.tensor, torch.frombuffer

        def transfer(src, *args, **kwargs):
            dest = to(src, *args, **kwargs)
            if src.device.type == "cpu" and dest.device.type != "cpu":
                counters[label + "_uploads"] += 1
                counters[label + "_upload_bytes"] += dest.numel() * dest.element_size()
            return dest

        def construct(*args, **kwargs):
            dest = tensor(*args, **kwargs)
            counters[label + "_tensors"] += 1
            if dest.device.type != "cpu":
                counters[label + "_uploads"] += 1
                counters[label + "_upload_bytes"] += dest.numel() * dest.element_size()
            return dest

        with patch.object(torch.Tensor, "to", transfer), patch.object(torch, "tensor", construct), \
                patch.object(torch, "frombuffer", wraps=frombuffer) as buffers:
            result = function(*args, **kwargs)
        counters[label + "_buffers"] += buffers.call_count
        return result
    return observe


def training(data, catalog, device, stack):
    model = torch.load(data / "model.pt", map_location="cpu", weights_only=True)
    rows = read(data / "training.json")

    class Draws:
        examples = True
        revision = model["publication"]["catalog_revision"]

        def sample_examples(self, rng, size):
            return [(entry, (prompt, target, n)) for entry, prompt, target, n in rng.sample(rows, size)]

    learner = learning.Learner(device, CoordinatorTiming(True))

    def run(verify):
        learner.load_compact(model)
        learner.optimizer.state.clear()
        replay_sampler.seed_all(95)
        receipt = {}
        diagnostics = Counter()
        learner.inputs([dict(entry=e, revision=Draws.revision, terms=p) for e, p, _, _ in rows])
        before = Counter(stats(learner.timing))
        with ExitStack() as hooks:
            if verify:
                for name in ("upload_features", "targets"):
                    hooks.enter_context(patch.object(learning, name, observe_uploads(getattr(learning, name), name, diagnostics)))
                def record_input(module, inputs):
                    groups, padding, scalars = inputs[0]
                    receipt["input"] = dict(groups=[[tensor_digest(t) for t in group] for group in groups],
                                            padding=tensor_digest(padding), scalars=tensor_digest(scalars))
                hooks.callback(learner.encoder.register_forward_pre_hook(record_input).remove)
                loss_fn = learning.token_loss
                def observed(logits, labels, weights):
                    loss = loss_fn(logits, labels, weights)
                    receipt.update(logits=tensor_digest(logits), labels=tensor_digest(labels), loss=float(loss.detach()))
                    return loss
                hooks.enter_context(patch.object(learning, "token_loss", observed))
            sync(device)
            start = time.perf_counter_ns()
            size = learner.update(Draws(), random.Random(95), (8,) * 4)
            sync(device)
            ns = time.perf_counter_ns() - start
        if verify:
            receipt.update(parameters=[tensor_digest(p) for p in learner.parameters], rng=replay_sampler.rng_receipt(device))
        if size != 32:
            raise ValueError("training batch changed")
        return ns, dict(Counter(stats(learner.timing)) - before, batch_size=size, **diagnostics), receipt
    return run


def decoder_diagnostics(writer, cases, device):
    # Synchronize only this diagnostic pass. Timing blocks use batch boundaries.
    counters = Counter()
    forward = writer.decode_step
    compact = DecoderCache.keep_rows

    def row_bucket(rows):
        return "1" if rows == 1 else "2_8" if rows <= 8 else "9_plus"

    def timed_forward(token, cache):
        bucket = row_bucket(token.numel())
        sync(device)
        start = time.perf_counter_ns()
        result = forward(token, cache)
        sync(device)
        counters["forward_ns_" + bucket] += time.perf_counter_ns() - start
        counters["forward_steps_" + bucket] += 1
        return result

    def counted_compact(cache, rows):
        selected = rows.stop - rows.start if isinstance(rows, slice) else rows.numel()
        bucket = row_bucket(selected)
        counters["compactions_" + bucket] += 1
        copied = 0
        if not isinstance(rows, slice):
            tensors = [cache.allowed, *(t for pair in cache.cross for t in pair),
                       *(t[:, :, :cache.next_position] for pair in cache.previous for t in pair)]
            copied = selected * sum(t[0].numel() * t.element_size() for t in tensors)
        counters["kv_copy_bytes_" + bucket] += copied
        return compact(cache, rows)

    with patch.object(writer, "decode_step", timed_forward), patch.object(DecoderCache, "keep_rows", counted_compact):
        for case in cases:
            replay_sampler.seed_all(case["seed"])
            writer.sample(case["memory"], case["padding"], case["budgets"])
    return counters


def decoder(data, catalog, device, stack):
    model = torch.load(data / "model.pt", map_location="cpu", weights_only=True)
    learner = learning.Learner(device)
    learner.load_compact(model)
    name = "hip" if device.type == "cuda" else "cpu"
    cases = torch.load(data / f"inputs-{name}.pt", map_location=device, weights_only=True)
    writer = learner.writer

    def run(verify):
        receipt = {}
        meters = Counter()
        if verify:
            meters.update(decoder_diagnostics(writer, cases, device))
            for backend in dict.fromkeys(("cpu", name)):
                receipt[backend] = replay_sampler.replay(data, catalog, backend, True, True)
        for case in cases:
            replay_sampler.seed_all(case["seed"])
            tokens, steps = writer.decoded_tokens, writer.decoder_steps
            sync(device)
            start = time.perf_counter_ns()
            writer.sample(case["memory"], case["padding"], case["budgets"])
            sync(device)
            kind = case["kind"]
            meters[kind + "_ns"] += time.perf_counter_ns() - start
            meters[kind + "_tokens"] += writer.decoded_tokens - tokens
            meters[kind + "_steps"] += writer.decoder_steps - steps
        ns = sum(meters[k + "_ns"] for k in ("ordinary", "partial", "tail"))
        tokens = sum(meters[k + "_tokens"] for k in ("ordinary", "partial", "tail"))
        return ns / tokens, dict(meters), receipt
    return run


FIXTURES = dict(workers=workers, matching=matching, archive=archive, training=training, decoder=decoder)


def resident_kib():
    with Path("/proc/self/status").open() as stream:
        for line in stream:
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    raise ValueError("missing Linux VmRSS counter")


def block(fixture, data, catalog, device, verify, count, seconds=0):
    rss = dict(rss_before_fixture_kib=resident_kib())
    starting_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with ExitStack() as resources:
        run = FIXTURES[fixture](data, catalog, device, resources)
        rss["rss_after_setup_kib"] = resident_kib()
        first_cost, first_metrics, _ = run(False)
        rss["rss_after_warmup_kib"] = resident_kib()
        gpu_training = fixture == "training" and device.type == "cuda"
        if gpu_training:
            torch.cuda.reset_peak_memory_stats(device)
        start = time.monotonic()
        results = []
        while len(results) < count or time.monotonic() - start < seconds:
            results.append(run(verify))
        elapsed = time.monotonic() - start
        rss["rss_after_work_kib"] = resident_kib()
        rss["rss_retained_growth_kib"] = rss["rss_after_work_kib"] - rss["rss_before_fixture_kib"]
        if gpu_training:
            rss["device_peak_allocated_bytes"] = torch.cuda.max_memory_allocated(device)
            rss["device_peak_reserved_bytes"] = torch.cuda.max_memory_reserved(device)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss["starting_peak_rss_kib"] = starting_peak
    rss["peak_rss_growth_kib"] = peak - starting_peak
    if fixture == "matching":
        rss["first_pass_cpu_ns_per_probe"] = first_cost
        rss["first_pass_native_evaluations"] = first_metrics["native_evaluations"]
    primary, measures, receipts = zip(*results)
    keys = set().union(*measures)
    return dict(count=len(results), elapsed_seconds=elapsed, primary=statistics.mean(primary),
                metrics={**{k: statistics.mean(m[k] for m in measures if k in m) for k in sorted(keys)}, **rss},
                peak_rss_kib=peak,
                correctness=fingerprint(receipts) if verify else None, checks=receipts[0] if verify else None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "verify", "time"])
    p.add_argument("fixture", nargs="?", choices=FIXTURES)
    p.add_argument("--seconds", type=float, default=0)
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--device", choices=("hip", "cpu"), default="hip")
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    data, catalog = Path("/inputs"), Path("/catalog")
    if (expected := os.environ.get("OEIS_EXPECT_REVISION")) and _native.build_revision() != expected:
        raise ValueError("installed learner revision differs from the selected image")
    if args.action == "prepare":
        result = prepare(data, catalog, Path("/core"), Path("/source"), CHECKPOINT, args.device)
    else:
        publication = read(data / "publication.json")["publication"]
        if _native.CatalogReader(str(catalog)).revision != publication["catalog_revision"]:
            raise ValueError("mounted catalog differs from frozen inputs")
        device = torch.device("cuda" if args.device == "hip" else "cpu")
        if not args.fixture or args.count < 1:
            p.error("select a fixture and positive count")
        result = block(args.fixture, data, catalog, device, args.action == "verify", args.count, args.seconds)
    save(args.output, result)


if __name__ == "__main__":
    main()
