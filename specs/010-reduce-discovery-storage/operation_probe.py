"""Compare storage operations on disposable CPU copies from the same format-6 cut."""

import argparse
from collections import defaultdict
from contextlib import closing
import gc
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

import torch

from fixtures.catalog import fixture_catalog
from fixtures.drivers import drain_checks
from fixtures.format6 import stopped
from fixtures.publication import BRANCH
from fixtures.storage_oracle import digest
from fixtures.storage_replay import learner_proof
from oeis_learn import _native, attribution, migration, review
from oeis_learn.learning import Learner
from oeis_learn.tested import encode


ARMS = ("reference", "compact")


def install(root, case):
    options = dict(shared=640) if case == "repeated" else dict(length=40, additional=296)
    old = stopped(fixture_catalog(root), root, **options)
    expected = None
    for arm in ARMS:
        args = old.state, old.catalog, root/arm
        settings = dict(layout="sqlite", rows=64, shard_groups=2) if arm == "compact" else {}
        with TemporaryDirectory(dir=root) as folder:
            stage = Path(folder)/"stage"
            report = migration.migrate(*args, stage=stage, workers=1, **settings)
            saved = migration.migrate(*args, report["digest"], stage=stage)
        identity = report["historical"], report["expected"]
        if saved["reconciled"] != identity[1] or expected is not None and expected != identity:
            raise ValueError("different import or restore")
        expected = identity
    return old.catalog


def trial(session, case, seed, timed):
    rng = Random(seed)
    keys = sorted(session.view.support)
    ids = [key for key, *_ in review.sources(session.db, "both") if not key.startswith("current/")]
    work = dict(opening=session.publisher.verify(), keys=keys)
    service = review.Service(session)
    lookups = sha256()
    requests = []
    for _ in range(40):
        key = rng.choice(keys)
        receipt = timed("receipt", session.publisher.verdict, session.view.support[key], supporting_only=True)
        parent = timed("donor", session.donor_parent, *key)
        source = rng.choice(ids)
        item = timed("history", service._input, source)
        requests.append((source, sha256(encode(item)).digest()))
        lookups.update(encode([receipt, parent, item]))
    work["lookups"] = lookups.hexdigest()
    # Model a larger working set without dropping the host's page cache.
    # Reset only the compact block cache and repeat the identical review requests.
    for source, expected in requests:
        if session.points.evidence:
            session.points.evidence._split.cache_clear()
        item = timed("history_miss", service._input, source)
        if sha256(encode(item)).digest() != expected:
            raise ValueError("changed review dependency after eviction")
    summary = session.saved["summary"]
    bundle = session.saved["bundle"]
    # Save the unmodified stopped learner independently of the disposable updates below.
    timed("save", session.publish, bundle, summary, lambda: summary["elapsed_seconds"])

    publish = session.publisher.publish
    receipts = []

    def observe(*args, **kwargs):
        result = timed("publish", publish, *args, **kwargs)
        receipts.append(result)
        return result

    session.publisher.publish = observe
    # Five distinct bindings, two origins each. Bound verification work
    # outside timed calls by diverging early on the long signed sequences.
    cutoff = "-2460" if case == "repeated" else "100000"
    for j in range(10):
        item = dict(run="component", cursor=1201+j, entry="A000001", origin=attribution.origin("model"),
                    model_version=2, solver="fast", policy="fit", rng_ref=f"c/{j}", structure=BRANCH,
                    assignment=[cutoff, str(100+j//2)])
        timed("enqueue", session.enqueue, [item])
        drain_checks(session)
        timed("refresh", session.refresh)
    if not any(receipts):
        raise ValueError("missing recipient work")
    work.update(roots=session.publisher.verify(), receipts=receipts)
    learner = Learner(torch.device("cpu"))
    learner.restore(bundle["learner"], trained=bool(summary["model_version"] and summary["sequences_solved"]))
    training = Random()
    training.setstate(bundle["rng"]["learning"])
    torch.set_rng_state(bundle["rng"]["torch"])
    first, = session.db.execute("SELECT step FROM learning_state").fetchone()
    for _ in range(6):
        if not timed("update", learner.update, session.view, training, (8, 8)):
            raise ValueError("missing update")
    work["learner"] = learner_proof(learner, training, session.view, first+1, first+6)
    return digest(work)


def measure(root, case, catalog, arm, pair):
    timings = defaultdict(list)

    def timed(name, fn, *args, **kw):
        wall, cpu = perf_counter_ns(), process_time_ns()
        value = fn(*args, **kw)
        timings[name].append((perf_counter_ns()-wall, process_time_ns()-cpu))
        return value

    with TemporaryDirectory(dir=root) as folder:
        path = Path(folder)/"copy"
        shutil.copytree(root/arm, path)
        gc.collect()
        with closing(timed("open", migration.CurrentArchive, catalog, path)) as session:
            work = trial(session, case, 150+pair, timed)
    return dict(arm=arm, work=work, wall_cpu_ns=timings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=8)
    args = parser.parse_args()
    if args.pairs < 2 or args.pairs % 2:
        parser.error("use an even number of pairs for equal order counts")
    args.output.mkdir(parents=True, mode=0o700)
    torch.set_num_threads(1)
    for case in ("distinct", "repeated"):
        with TemporaryDirectory(dir=args.output) as folder:
            root = Path(folder)
            catalog = install(root, case)
            for pair in range(args.pairs+1):
                order = ARMS if pair % 2 else ARMS[::-1]
                samples = [measure(root, case, catalog, arm, pair) for arm in order]
                if samples[0]["work"] != samples[1]["work"]:
                    raise ValueError("unequal component work")
                result = dict(revision=_native.build_revision(), case=case, pair=pair,
                              warmup=pair == 0, samples=samples)
                (args.output/f"{case}-{pair}.json").write_text(json.dumps(result))
                print(f"{case} pair {pair} verified", flush=True)


if __name__ == "__main__":
    main()
