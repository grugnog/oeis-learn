"""Workstation trial workloads. All writes go to a disposable state or the result directory."""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from itertools import islice
import json
import os
from pathlib import Path
import random
import statistics
import tempfile
import time
from unittest.mock import patch

from .collector import fingerprint, read, save

DATA, OUT, STATE, CATALOG = map(Path, ("/inputs", "/out", "/state", "/catalog"))
SETTINGS = ("fast_workers", "solver_workers", "check_workers", "proposal_batch_size", "training_batch_size",
            "solver_fit_seconds", "independent_draw_rate", "discovery_policy", "cross_target_matching", "archive_transfer")


def train_fixture(device, compact):
    import torch
    from oeis_learn.learning import Learner
    from . import replay_sampler
    from .focused_replay import sync

    model = torch.load(DATA / "model.pt", map_location="cpu", weights_only=True)
    rows = read(DATA / "training.json")
    learner = Learner(device)
    learner.real_targets = compact

    class Draws:
        examples = True
        revision = model["publication"]["catalog_revision"]

        def sample_examples(self, rng, size):
            return [(e, (p, t, n)) for e, p, t, n in rng.sample(rows, size)]

    def run(seed, verify):
        learner.load_compact(model)
        learner.optimizer.state.clear()
        learner.inputs([dict(entry=e, revision=Draws.revision, terms=p) for e, p, _, _ in rows])
        replay_sampler.seed_all(seed)
        rng = random.Random(seed)
        draws = Draws()
        receipt = {}
        with ExitStack() as hooks:
            if verify:
                selected = []
                def draw(randomness, size):
                    batch = Draws.sample_examples(draws, randomness, size)
                    selected.extend(batch)
                    return batch
                draws.sample_examples = draw
                backward = torch.Tensor.backward
                def observe(loss, *args, **kwargs):
                    receipt["loss"] = float(loss.detach())
                    return backward(loss, *args, **kwargs)
                hooks.enter_context(patch.object(torch.Tensor, "backward", observe))
            sync(device)
            start = time.perf_counter_ns()
            size = learner.update(draws, rng, (8,) * 4)
            sync(device)
            elapsed = time.perf_counter_ns() - start
        if size != 32:
            raise ValueError("incomplete training draw")
        if verify:
            receipt.update(draws=fingerprint(selected), draw_rng=fingerprint(rng.getstate()),
                           rng=replay_sampler.rng_receipt(device))
            tensors = {k: torch.cat([fn(p).detach().flatten().cpu() for p in learner.parameters])
                       for k, fn in (("weights", lambda p: p), ("gradients", lambda p: p.grad))}
            file = OUT / f"training-reference-{seed}.pt"
            if not compact:
                torch.save(tensors, file)
            else:
                reference = torch.load(file, weights_only=True)
                receipt["differences"] = {
                    k: dict(max_abs=float((v - reference[k]).abs().max()), exact=torch.equal(v, reference[k]),
                            close=torch.allclose(v, reference[k], atol=2e-5, rtol=1e-4))
                    for k, v in tensors.items()}
        return elapsed, receipt
    return run


def model_block(fixture, model_arm, verify, count):
    import torch
    from oeis_learn import learning
    from oeis_learn.writer import Writer
    from oeis_learn.timing import CoordinatorTiming
    from . import focused_replay, replay_sampler

    device = torch.device("cuda")
    with ExitStack() as stack:
        if fixture == "training":
            run = train_fixture(device, model_arm == "B")
            run(95, False)
            if verify:
                return [run(seed, True)[1] for seed in (95, 96, 97)]
            times = [run(95 + i % 3, False)[0] for i in range(count)]
            return dict(primary=statistics.mean(times), count=count, unit="ns/update")
        stack.enter_context(patch.object(Writer, "nonblocking_mask", model_arm == "B", create=True))
        if verify:
            receipts = {name: fingerprint(replay_sampler.replay(DATA, CATALOG, name, True, True))
                        for name in ("cpu", "hip")}
            cases = torch.load(DATA / "inputs-hip.pt", map_location=device, weights_only=True)
            learner = learning.Learner(device)
            learner.load_compact(torch.load(DATA / "model.pt", map_location="cpu", weights_only=True))
            tail = Counter()
            for case in cases:
                learner.writer.timing = meter = CoordinatorTiming(True)
                replay_sampler.seed_all(case["seed"])
                learner.writer.sample(case["memory"], case["padding"], case["budgets"])
                for live in range(1, 5):
                    for suffix in ("steps", "host_ns"):
                        key = f"decode_rows_{live}_{suffix}"
                        tail[key] += meter.counters[key]
            return dict(receipts=receipts, tail=tail)
        run = focused_replay.decoder(DATA, CATALOG, device, stack)
        run(False)
        rows = [run(False) for _ in range(count)]
        meters = sum((Counter(m) for _, m, _ in rows), Counter())
        return dict(primary=sum(meters[k + "_ns"] for k in ("ordinary", "partial", "tail")) /
                            sum(meters[k + "_tokens"] for k in ("ordinary", "partial", "tail")),
                    count=count, unit="ns/token", totals=meters)


def search_window(run, seconds):
    # The production loop periodically drains, reports progress and checks for a due publication.
    start = next_report = time.monotonic()
    while time.monotonic() - start < seconds:
        run.batch()
        run.maybe_save()
        if time.monotonic() >= next_report:
            run.collect_results()
            run.report()
            next_report = time.monotonic() + 5


def warm_search(run):
    before = run.submitted, run.writer.decoded_tokens, run.training_metrics["optimizer_steps"]
    search_window(run, 60)
    after = run.submitted, run.writer.decoded_tokens, run.training_metrics["optimizer_steps"]
    if any(b <= a for a, b in zip(before, after, strict=True)):
        raise ValueError("ordinary submissions, decoding or training failed to advance during warmup")


def capture_probes(run, seconds, limit=256):
    # Worker.receive is the last point with the slot incarnation, input and unmodified native reply.
    from oeis_learn.workers import Workers
    streams = defaultdict(list)
    receive = Workers.receive
    def observe(pool, slot, event, data, error):
        if event == "done" and slot.stage == "visible":
            stream = streams[slot.incarnation]
            for job, answer in zip(islice(slot.active, len(data)), data, strict=True):
                if "probe_serial" in job and len(stream) < limit:
                    if answer is None:
                        raise ValueError(f"indexed visible worker failed at cursor {job['cursor']}: {error}")
                    stream.append(dict(entry=job["prompt"]["entry"], terms=job["prompt"]["terms"],
                                       cursor=job["cursor"], serial=job["probe_serial"], fit=job["fit"],
                                       result=fingerprint(answer)))
        return receive(pool, slot, event, data, error)

    end = time.monotonic() + seconds
    with patch.object(Workers, "receive", observe):
        while time.monotonic() < end and sum(len(s) == limit for s in streams.values()) < run.check_workers:
            run.batch()
    streams = {k: rows for k, rows in streams.items() if rows}
    save(OUT / "probes.json", streams)
    return {k: len(v) for k, v in streams.items()}


def checker_stream(stream, mode, verify):
    from oeis_learn import _native
    reader = _native.CatalogReader(str(CATALOG), visible_cache=mode, time_lookups=verify)
    if verify:
        audit_reader = _native.CatalogReader(str(CATALOG))
    ns = steady_ns = audits = 0
    answers, verdicts = [], []
    for ordinal, row in enumerate(stream):
        fit = row["fit"]
        args = str(STATE / "visible-index.sqlite"), row["entry"], fit["ground"], row["terms"], row["cursor"], row["serial"]
        start = time.thread_time_ns()
        result = json.loads(reader.indexed_visible(*args))
        elapsed = time.thread_time_ns() - start
        ns += elapsed
        if ordinal >= 32:
            steady_ns += elapsed
        if verify:
            code, score, probe = result
            digest = fingerprint(result)
            if digest != row["result"]:
                raise ValueError(f"{mode} changed visible result at cursor {row['cursor']}")
            answers.append(digest)
            recipients = [e for _, group in probe["hits"] for e in group]
            if score["exact"] == len(row["terms"]):
                recipients.insert(0, row["entry"])
            if recipients:
                jobs = [(e, fit["structure"], fit["assignment"], json.dumps(code)) for e in recipients]
                verdicts.append(fingerprint(json.loads(audit_reader.audit_batch(reader.revision, jobs))))
                audits += len(recipients)
    return dict(cpu_ns=ns, probes=len(stream), steady_ns=steady_ns, steady_probes=max(0, len(stream)-32),
                evaluations=reader.visible_evaluations,
                lookup_ns=reader.recipient_lookup_ns, audits=audits), fingerprint(answers), fingerprint(verdicts)


def replay_matching(mode, verify):
    from concurrent.futures import ThreadPoolExecutor
    totals = Counter()
    answers, verdicts = [], []
    streams = read(OUT / "probes.json")
    for stream in streams.values():
        # One fresh thread per checker also resets the native thread-local WASM module cache.
        with ThreadPoolExecutor(1) as executor:
            stats, answer, verdict = executor.submit(checker_stream, stream, mode, verify).result()
        totals.update(stats)
        answers.append(answer)
        verdicts.append(verdict)
    probes = totals["probes"]
    if not totals["steady_probes"]:
        raise ValueError("no checker stream advanced beyond one cache capacity")
    return dict(primary=totals["steady_ns"] / totals["steady_probes"], cold_cpu_ns_per_probe=totals["cpu_ns"]/probes,
                steady_probes=totals["steady_probes"], count=probes, evaluations=totals["evaluations"],
                hits=probes-totals["evaluations"], recipient_lookup_wall_ns=totals["lookup_ns"] if verify else None,
                streams=len(streams), verdicts=fingerprint(verdicts), answers=fingerprint(answers), audits=totals["audits"])


def field_costs(bundle):
    import torch
    fields = {k: v for k, v in bundle.items() if k != "pending_search"}
    fields.update({"pending_search." + k: v for k, v in bundle["pending_search"].items()})
    result = {}
    for name, value in fields.items():
        with tempfile.TemporaryFile(dir=STATE) as f:
            cpu, wall = time.thread_time_ns(), time.perf_counter_ns()
            torch.save(value, f)
            result[name] = dict(wall_ns=time.perf_counter_ns()-wall, cpu_ns=time.thread_time_ns()-cpu, bytes=f.tell())
    return result


def check_evidence(run):
    from oeis_learn.state import ArchivedEvidence, evidence_digest
    evidence = ArchivedEvidence(run.archive.db, run.reader)
    row, _ = next(evidence.rows(run.archive.generation))
    changed = row._replace(checked="[]")
    for damaged, digest in ((row, "invalid"), (changed, evidence_digest(changed))):
        try:
            evidence.check(damaged, digest, execute=False)
        except ValueError:
            continue
        raise ValueError("accepted damaged evidence")


def draw_receipt(archive, state):
    rng = random.Random()
    rng.setstate(state)
    # Eligibility requests do not alter a synchronous draw before workers reply.
    with patch.object(archive, "request_stateful", None):
        return fingerprint(([row for _ in range(4) for row in archive.sample_examples(rng, 8)], rng.getstate()))


def published_draw(db, generation, state):
    # Rebuild the cold draw independently from published rows in activation order.
    ids = list(dict.fromkeys(e for e, in db.execute(
        "SELECT entry FROM discoveries WHERE generation<=? ORDER BY generation,rowid", (generation,))))
    rng = random.Random()
    rng.setstate(state)
    selected = []
    for _ in range(4):
        for e in rng.sample(ids, min(8, len(ids))):
            rows = list(db.execute("SELECT prompt,target,reserved FROM discoveries WHERE entry=? AND generation<=? "
                                   "AND revision=(SELECT value FROM info WHERE key='revision') ORDER BY generation,rowid",
                                   (e, generation)))
            p, t, n = rng.choice(rows)
            selected.append((e, (json.loads(p), json.loads(t), n)))
    return fingerprint((selected, rng.getstate()))


def lifecycle(seconds, device="hip"):
    import torch
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    from .focused_replay import stats

    before = saved_status(STATE)
    options = {k: before[k] for k in SETTINGS}
    if not before["cross_target_matching"]:
        raise ValueError("the stopped save must have indexed matching enabled")
    with closing(Run(CATALOG, STATE, device, **options)) as run:
        if run.archive.generation != before["save_generation"]:
            raise ValueError("restored a fallback generation")
        result = dict(recovery_seconds=run.recovery_seconds, opening=before["checkpoint_digest"])
        opening_rng = run.learning_rng.getstate()
        opening_draw = draw_receipt(run.archive, opening_rng)
        if opening_draw != published_draw(run.archive.db, run.archive.generation, opening_rng):
            raise ValueError("resumed training draw differs from published examples and order")
        result["resumed_draw"] = opening_draw
        check_evidence(run)
        if seconds:
            warm_search(run)
        result["checker_counts"] = capture_probes(run, seconds)
        run.finish()
        state = run.learning_rng.getstate()
        expected = draw_receipt(run.archive, state)
        result["timing"] = stats(run.timing)
        generation, bundle, _ = run.archive.select()
        if (generation != run.archive.generation or generation <= before["save_generation"] or
                bundle["membership_digest"] != run.archive.membership or bundle["rng"]["learning"] != state or
                bundle["rng"]["search"] != run.rng.getstate() or
                not torch.equal(bundle["rng"]["torch"], torch.get_rng_state()) or
                (run.device.type == "cuda" and not torch.equal(bundle["rng"]["hip"], torch.cuda.get_rng_state(run.device))) or
                draw_receipt(run.archive, bundle["rng"]["learning"]) != expected):
            raise ValueError("published checkpoint did not reproduce membership and training RNG")
        result.update(ending=saved_status(STATE)["checkpoint_digest"], generation=generation, next_draw=expected,
                      membership=run.archive.membership, field_costs=field_costs(bundle))
        result["serialization"] = serialization_trial(bundle)
    return result


def share_parent_strings(bundle):
    """Share equal immutable text while retaining every parent and mutable score object."""
    strings = {}
    for winner, witnesses in bundle["pending_search"]["parents"].values():
        for parent in {id(p): p for p in (winner, *witnesses.values())}.values():
            structure = parent["structure"]
            parent["structure"] = strings.setdefault(structure, structure)
            score = parent["score"]
            # JSON worker replies allocate separate score field names across replies.
            keys = {strings.setdefault(k, k): v for k, v in score.items()}
            score.clear()
            score.update(keys)


def serialization_trial(bundle):
    """Time the candidate's preparation and stock torch.save on the same data."""
    import torch
    from oeis_learn.state import FORMAT, MAGIC, PayloadReader, header
    import struct
    from .collector import file_digest

    results = {}
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        for arm in ("reference", "shared"):
            path = Path(tmp) / (arm + ".pt")
            with path.open("wb") as f:
                cpu, wall = time.thread_time_ns(), time.perf_counter_ns()
                if arm == "shared":
                    share_parent_strings(bundle)
                f.write(MAGIC + struct.pack(">I", FORMAT))
                torch.save(bundle, f)
                f.flush()
                results[arm] = dict(cpu_ns=time.thread_time_ns()-cpu, wall_ns=time.perf_counter_ns()-wall,
                                    bytes=f.tell())
            results[arm]["sha256"] = file_digest(path)
            with path.open("rb") as f:
                header(f)
                restored = torch.load(PayloadReader(f), map_location="cpu", weights_only=True)
            if arm == "reference":
                original = restored
                if any(bundle[k] != original[k] for k in bundle if k not in ("learner", "rng")):
                    raise ValueError("reference checkpoint metadata changed during round trip")
                if not all(same_values(bundle[k], original[k]) for k in ("learner", "rng")):
                    raise ValueError("reference checkpoint tensors or RNG changed during round trip")
            if (restored.keys() != original.keys()
                    or any(restored[k] != original[k] for k in original if k not in ("learner", "rng"))
                    or not all(same_values(original[k], restored[k]) for k in ("learner", "rng"))):
                raise ValueError(f"{arm} checkpoint changed during the restricted-load round trip")
            del restored
    return results


def same_values(lhs, rhs):
    import torch
    if type(lhs) is not type(rhs):
        return False
    if isinstance(lhs, torch.Tensor):
        return lhs.dtype == rhs.dtype and torch.equal(lhs, rhs)
    if isinstance(lhs, dict):
        return list(lhs) == list(rhs) and all(same_values(v, rhs[k]) for k, v in lhs.items())
    if isinstance(lhs, (list, tuple)):
        return len(lhs) == len(rhs) and all(same_values(a, b) for a, b in zip(lhs, rhs, strict=True))
    return lhs == rhs


def trial_worker(pipe, catalog, handler):
    # Spawned checkers pick a mode at creation. Other workers use the shipped entry point.
    from oeis_learn import _native
    from oeis_learn.workers import worker
    from functools import partial
    with patch.object(_native, "CatalogReader", partial(_native.CatalogReader, visible_cache=os.environ["G95_CACHE"])):
        worker(pipe, catalog, handler)


def ordinary(options, seconds):
    from oeis_learn.run import Run
    from oeis_learn.learning import Learner
    from oeis_learn.writer import Writer
    from oeis_learn.state import saved_status
    from oeis_learn import workers
    import torch

    before = saved_status(STATE)
    with ExitStack() as stack:
        os.environ["G95_CACHE"] = options.get("cache", "terms")
        stack.enter_context(patch.object(workers, "worker", trial_worker))
        stack.enter_context(patch.object(Writer, "nonblocking_mask", options.get("decoder", False), create=True))
        stack.enter_context(patch.object(Learner, "real_targets", options.get("training", False), create=True))
        run = stack.enter_context(closing(Run(CATALOG, STATE, "hip", **{k: before[k] for k in SETTINGS})))
        if run.archive.generation != before["save_generation"]:
            raise ValueError("ordinary arm restored a different save")
        warm_search(run)
        torch.cuda.synchronize()
        def counters():
            return dict(submissions=run.submitted, tokens=run.writer.decoded_tokens, full=run.archive.full,
                        updates=run.training_metrics["optimizer_steps"], examples=run.training_metrics["examples"],
                        grounded=run.match_metrics["grounded"], structures=run.archive.verified_structures, failures=run.worker_failures,
                        recipient_checks=run.match_metrics["checks_completed"])
        opening_depth = run.workers.depth()
        opening = counters()
        start = time.monotonic()
        search_window(run, seconds)
        torch.cuda.synchronize()
        elapsed = time.monotonic() - start
        ending = counters()
        ending_depth = run.workers.depth()
        delta = {k: ending[k] - v for k, v in opening.items()}
        run.finish()
        if min(delta[k] for k in ("submissions", "tokens", "updates")) <= 0:
            raise ValueError("ordinary search or training did not advance")
        return dict(opening=before["checkpoint_digest"], elapsed=elapsed, delta=delta,
                    settings={k: before[k] for k in SETTINGS}, options=options, queue_depth=[opening_depth, ending_depth],
                    submissions_per_second=delta["submissions"]/elapsed, recovery=run.recovery_seconds)


def child(action, options):
    import torch
    from oeis_learn import _native
    if action not in ("ordinary", "lifecycle"):
        torch.set_num_threads(1)
    if _native.build_revision() != os.environ["OEIS_EXPECT_REVISION"]:
        raise ValueError("loaded learner differs from the selected image")
    pub = read(DATA / "publication.json")["publication"]
    if _native.CatalogReader(str(CATALOG)).revision != pub["catalog_revision"]:
        raise ValueError("catalog differs from the frozen publication")
    if action in ("decoder", "training"):
        return model_block(action, **options)
    if action == "matching":
        return replay_matching(**options)
    if action == "archive":
        from . import focused_replay
        with ExitStack() as stack:
            return focused_replay.archive(DATA, CATALOG, torch.device("cpu"), stack)(True)
    if action == "lifecycle":
        return lifecycle(**options)
    if action == "ordinary":
        return ordinary(**options)
    raise ValueError(action)
