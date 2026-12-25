"""T060 deterministic CPU event replay for the installed wheel, without GPU or fit subprocess timing."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from time import thread_time_ns

import torch
from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from oeis_learn import _native, training_snapshot
from oeis_learn.run import Run
from oeis_learn.writer import BOS


def digest(x):
    def encode(value):
        if isinstance(value, torch.Tensor):
            tensor = value.detach().cpu().contiguous()
            blob = bytes(tensor.reshape(-1).view(torch.uint8).tolist())
            return [str(tensor.dtype), list(tensor.shape), sha256(blob).hexdigest()]
        if isinstance(value, bytes):
            return sha256(value).hexdigest()
        raise TypeError(type(value))
    return sha256(json.dumps(x, sort_keys=True, default=encode, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def next_random(rng):
    probe = Random(0)
    probe.setstate(rng.getstate())
    return digest(rng.getstate()), probe.getrandbits(64)


def check(expected, actual, path="event"):
    if type(expected) is type(actual) and isinstance(expected, dict) and expected.keys() == actual.keys():
        for key in sorted(expected):
            check(expected[key], actual[key], f"{path}.{key}")
    elif type(expected) is type(actual) and isinstance(expected, list) and len(expected) == len(actual):
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            check(left, right, f"{path}[{index}]")
    elif type(expected) is not type(actual) or expected != actual:
        raise ValueError(f"first difference at {path} ({digest(expected)} vs {digest(actual)})")


def run_case(opts):
    opts.root.mkdir(mode=0o700)
    catalog = fixture_catalog(opts.root)({
        f"A{i:06}": [(n, n + int(i == 9 and n == 23)) for n in range(24+i)] for i in range(1,10)
    })
    events, jobs, observations = [], [], []
    applied, rejected = [], []
    previous = json.loads(opts.expect.read_text()) if opts.expect else None
    costs = {}

    def emit(label, **fields):
        row = json.loads(json.dumps(dict(event=label, **fields), allow_nan=False))
        if previous is not None:
            check(previous[len(events)], row, f"events[{len(events)}].{label}")
        events.append(row)

    with closing(Run(catalog, opts.root / "work", "cpu", seed=opts.seed, training_batch_size=16,
                     fast_workers=1, solver_workers=1, check_workers=1, archive_transfer=True)) as run:
        # Compare model decisions at fixed boundaries. Capture outgoing fits
        # without feeding their asynchronous results back into this stream.
        run.next_review = float("inf")
        run.novelty.period = "f" * 32
        run.run_id = "replay"
        archive = run.archive
        publisher = archive.publisher
        view = archive.view
        learner = run.learner
        active = hasattr(view, "sample_batch")
        run.workers.submit = lambda stage, job: jobs.append((stage,job))
        record = run.timing.counters
        if opts.observe:
            run.timing.details = True

        def state():
            saved = learner.capture()
            return dict(version=run.writer.version,
                        encoder=digest(saved["encoder"]),writer=digest(saved["writer"]),
                        optimizer=digest(saved["optimizer"]), torch_rng=digest(torch.get_rng_state()),
                        learning=next_random(run.learning_rng), search=next_random(run.rng),
                        allocation=digest(run.allocation.snapshot()),pending=list(run.pending_training_draws),
                        roots=publisher.verify(),usage=publisher.learning())

        def admit(cursor, structure):
            archive.enqueue([dict(proposal(cursor,structure),run=run.run_id,model_version=run.writer.version)])
            archive.drain()
            run.accept_results([])
            assert not archive.ledger.pending() and not archive.feedback_ready()
            emit("admit",cursor=cursor,available=[(e,s,v) for (e,s),v in sorted(view.support.items())],
                 generation=publisher.generation,**state())

        def observe(active_rows, position, scores, mask, probs, tokens, cache):
            observations.append(dict(rows=list(active_rows),position=position,probs=digest(probs),
                                     choices=tokens.tolist(),valid=digest(mask),version=cache.version))

        def release():
            jobs.clear()
            start = thread_time_ns() if opts.observe else None
            run.release_page()
            if opts.observe:
                costs["release_cpu_ns"] = costs.get("release_cpu_ns", 0) + thread_time_ns() - start
            assert jobs and all(job["model_version"] == run.proposal_version for _,job in jobs)
            emit("release", jobs=jobs, page_version=run.proposal_version, now=run.writer.version,
                 novelty=digest(run.novelty.snapshot()), allocation=digest(run.allocation.snapshot()),
                 search=next_random(run.rng))

        def draw(rows):
            selected = []
            for entry, row in rows:
                verdict = view.receipt(entry, row)
                origin = publisher.verdict(verdict,supporting_only=True)["supporting_proposal"]["id"]
                selected.append(dict(entry=entry,verdict=verdict,proposal=origin,weight=row[2].hex(),
                                     target=digest(row[1])))
            observations.append(selected)

        if active:
            native_sample = view.sample_batch

            def sample(rng, sizes, version):
                ticket, rows = native_sample(rng, sizes, version)
                pos = 0
                for width in sizes:
                    end = pos + min(width,len(view.entry_ids))
                    draw(rows[pos:end])
                    pos = end
                assert pos == len(rows)
                return ticket, rows

            view.sample_batch = sample
        else:
            python_sample = view.sample_examples

            def sample(rng, width):
                rows = list(python_sample(rng,width))
                draw(rows)
                return iter(rows)

            view.sample_examples = sample

        apply = view.apply
        cancel = False

        def ordered(ticket, version, step):
            supports = [row for batch in observations for row in batch]
            if not active:
                assert [s["verdict"] for s in supports] == ticket
            emit("sample", draws=observations,version=version,generation=publisher.generation,
                 stream=next_random(run.learning_rng))
            if cancel:
                publisher.publish(withdraw=[supports[0]["verdict"]])
            ok = apply(ticket, version, step)
            assert ok == (not cancel)
            if ok and active:
                proof = training_snapshot.learning_step(archive.db,version+1)
                assert proof["draws"] == list(map(len,observations))
                assert proof["consumed"] == version and proof["produced"] == version+1
                assert [(s["verdict"],s["proposal"],s["weight"].hex()) for s in proof["supports"]] == [
                    (s["verdict"],s["proposal"],s["weight"]) for s in supports]
            (applied if ok else rejected).extend(supports)
            return ok

        view.apply = ordered

        def update(*sizes, reject=False):
            nonlocal cancel
            cancel = reject
            observations.clear()
            with torch.no_grad():
                before = state()
                memory, pad = run.encode([prompt])
                _, cache = run.writer.prefill(torch.tensor([[BOS]]),memory,pad)
            if sizes:
                run.update_learner(*sizes)
            else:
                run.train_pending()
            after = state()
            assert after["version"] == before["version"] + int(not reject)
            for part in ("encoder","writer","optimizer"):
                assert (after[part] == before[part]) == reject
            assert bool(learner.memories) == reject
            if not reject:
                try:
                    run.writer.decode_step(torch.tensor([[BOS]]),cache)
                except ValueError as exc:
                    assert "earlier" in str(exc)
                else:
                    raise AssertionError("decode cache survived a committed step")
            emit("canceled" if reject else "applied",cached=len(learner.memories),**after)

        prompt = json.loads(run.reader.prompt("A000001"))
        emit("open",**state())
        admit(1,"(program (return $index))")
        assert len(view.entry_ids)==8
        run.writer.sample_observer = observe
        run.decode_pages()
        assert len(run.decoded_pages)==2 and observations
        emit("decode", draw=observations,pages=digest(list(run.decoded_pages)),
             cursor=run.cursor,search=next_random(run.rng),torch_rng=digest(torch.get_rng_state()))
        release()
        update()
        release()
        assert run.proposal_version == 0 < run.writer.version
        admit(2,"(program (return (select (lt $index (int 0)) (int 0) $index)))")
        assert all(len(view.examples[e])==2 for e in view.entry_ids)
        run.train_pending()
        assert run.pending_training_draws==[8]
        emit("pending",**state())
        run.learn_due=True
        update()
        update(1,reject=True)
        run.accept_results([])
        update(1,1)
        assert len(rejected)==1 and len(applied)==26 and run.writer.version==3
        summary=state()
        assert sum(u["sampled"] for u in summary["usage"]["by_verdict"].values())==27
        assert sum(u["used"] for u in summary["usage"]["by_verdict"].values())==26
        if active:
            assert training_snapshot.step_coverage(archive.db)["uses"]==26
        observations.clear()
        run._sample_prompts([prompt])
        emit("next",decoder=observations,**state())
        if opts.observe:
            costs.update({k:v for k,v in record.items() if k.startswith("proposal.")})
    if previous is not None:
        assert len(previous)==len(events)
    (opts.root/"events.json").write_text(json.dumps(events,sort_keys=True,allow_nan=False))
    result = dict(build=_native.build_revision(),events=len(events),digest=digest(events),writer=summary["version"],
                  applied=len(applied),unused=len(rejected),proposals=sum(len(e["jobs"]) for e in events if e["event"]=="release"),
                  verified_history=active,costs=costs)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--seed",type=int,default=447)
    parser.add_argument("--observe",action="store_true")
    parser.add_argument("--expect",type=Path)
    print(json.dumps(run_case(parser.parse_args()),sort_keys=True))

