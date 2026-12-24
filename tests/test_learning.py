import json

import pytest
import torch

from oeis_learn import _native
from oeis_learn.learning import targets, token_loss
from oeis_learn.run import Run
from oeis_learn.writer import BOS, EOS, PAD


def test_only_verified_identity_updates_both_halves(catalog, tmp_path, monkeypatch):
    pairs = [(i, i) for i in range(-3, 97)]
    root = catalog({"A000001": pairs})
    state = tmp_path / "learner"
    with Run(root, state, "cpu", seed=22) as r:
        assert r.learner.update(r.archive, r.learning_rng) == r.writer.version == 0
        prompt = json.loads(r.reader.page("", 1))[0]["prompt"]
        with torch.no_grad():
            memory, pad = r.encode([prompt])
            _, cache = r.writer.prefill(torch.tensor([[BOS]]), memory, pad)
        before = [
            [p.clone().detach() for p in m.parameters()] for m in (r.encoder, r.writer)
        ]
        r.submit(prompt, "(program (return $index))")
        r.drain()
        assert len(r.archive.examples["A000001"]) == 1
        assert r.writer.version >= 1
        for initial, model in zip(before, (r.encoder, r.writer)):
            assert any(
                not torch.equal(p, q) for p, q in zip(initial, model.parameters())
            )
        with pytest.raises(ValueError, match="earlier"):
            r.writer.decode_step(torch.tensor([BOS]), cache)
        assert tuple(json.loads(_native.tokens("(program (return $index))"))) in [
            v[1] for v in r.archive.examples["A000001"].values()
        ]
        proposed_at = []
        sample = r.writer.sample

        def observe(*args, **kw):
            proposed_at.append(r.writer.version)
            return sample(*args, **kw)

        monkeypatch.setattr(r.writer, "sample", observe)
        r.batch()
        assert proposed_at == [r.writer.version] or proposed_at[0] >= 1
        assert r.archive.generation == 0
        assert not list(state.glob("*.pt"))


def test_samples_uniform_ids_and_prefers_only_verified_live_alternatives(catalog, tmp_path, monkeypatch):
    from collections import Counter
    from random import Random
    from oeis_learn import learning

    full, short = "A000001", "A000002"
    root = catalog({full: [(i, i) for i in range(100)], short: [(i, i) for i in range(40)]})
    state = tmp_path / "state"
    identity = "(program (return $index))"
    live = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (param.get p0)))) (return (get $b)))")
    dead = live.replace("(return (get $b))", "(return $index)")
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, seed=11) as baseline:
        for prompt in baseline.page():
            baseline.submit(prompt, identity)
        baseline.drain()
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        for entry in (full, short):
            p = json.loads(run.reader.prompt(entry))
            run.submit(p, live)
            if entry == full:
                # A constant assignment in an otherwise dead loop still passes verification.
                run.submit(p, dead.replace("(param.get p0)", "(int 1)"))
        run.drain(learn=False)
        assert [len(run.archive.training_rows[e]) for e in (full, short)] == [3, 2]
        # Eligibility is computed on a CPU worker. Collect bounded requests
        # before measuring the steady-state training draw.
        for _ in range(3):
            list(run.archive.sample_examples(Random(0), 2))
            run.drain(learn=False)
        live_tokens = tuple(json.loads(_native.tokens(live)))
        rng = Random(473)
        ids, stateful = Counter(), Counter()
        for _ in range(4000):
            (entry, (_, tokens, reserved)), = run.archive.sample_examples(rng, 1)
            ids[entry] += 1
            stateful[entry] += tokens == live_tokens
            assert reserved == (80 if entry == full else 20)
        assert 1850 <= ids[full] <= 2150
        assert .45 < stateful[full] / ids[full] < .55
        assert .575 < stateful[short] / ids[short] < .675
        assert [len(run.archive.loop_pools[e]) for e in (full, short)] == [1, 1]
        observed = []
        loss = learning.token_loss

        def record(logits, labels, weights):
            observed.extend(weights.tolist())
            return loss(logits, labels, weights)

        monkeypatch.setattr(learning, "token_loss", record)
        run.train_pending()
        assert sorted(observed) == pytest.approx([0.2, 0.5])
        saved_version = run.writer.version
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as baseline:
        assert baseline.writer.version == saved_version
        assert [len(baseline.archive.examples[e]) for e in (full, short)] == [3, 2]
        for rows in baseline.archive.training_rows.values():
            assert all(prompt is rows[0][0] for prompt, _, _ in rows)
        for entry, example in baseline.archive.sample_examples(Random(56), 2):
            assert example in baseline.archive.training_rows[entry]


def test_archived_alternatives_preserve_different_visible_terms(tmp_path):
    import gc
    from contextlib import closing
    from oeis_learn.state import Archive

    with closing(Archive(tmp_path / "state", "revision")) as archive:
        archive.add_example("A000001", "first", [["0", "1"]], [3, 7], 80, "100-999")
        archive.add_example("A000001", "next", [["0", "2"]], [3, 8], 80, "100-999")
        rows = archive.training_rows["A000001"]
        assert rows == [
            ((("0", "1"),), (3, 7), 80),
            ((("0", "2"),), (3, 8), 80),
        ]
        expected = targets([[3, 7], [3, 8]], "cpu")
        actual = targets([row[1] for row in rows], "cpu")
        assert all(torch.equal(a, b) for a, b in zip(expected, actual, strict=True))
        # A nested tuple can leave tracking one collection after its children.
        for _ in range(3):
            gc.collect(2)
        assert all(not gc.is_tracked(row) for row in rows)


def test_can_train_and_publish_while_witness_compilation_is_stalled(catalog, tmp_path, monkeypatch):
    import time
    from contextlib import closing
    from functools import partial
    from oeis_learn.state import saved_status
    from oeis_learn.workers import Workers
    from worker_fixture import blocked_witness, compile_gate

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(40)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return $index))")
        # Import a qualified loop without an admission-time witness, as in an older archive.
        from oeis_learn.rewrite import review
        structure = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
                     "(set $b (add (get $b) (int 1)))) (return (get $b)))")
        run.verified(review(run.reader, prompt, structure, [], json.loads(_native.frozen_package(structure, [])),
                            _native.guest_bytes()))
        run.drain()
        assert len(run.archive.examples[entry]) == 2
        version = run.writer.version

    ready = tmp_path / "compiling"
    monkeypatch.setenv("OEIS_TEST_READY", str(ready))
    monkeypatch.setenv("OEIS_TEST_COMPILER", compile_gate())
    monkeypatch.setattr("oeis_learn.run.Workers", partial(Workers, handler=blocked_witness))
    with closing(Run(root, state, "cpu", solver_workers=1, check_workers=1,
                     solver_fit_seconds=1.5)) as run:
        run.update_learner(1)
        run.workers.dispatch()
        limit = time.monotonic() + 8
        while not ready.exists() and time.monotonic() < limit:
            time.sleep(0.01)
        assert ready.exists()
        run.update_learner(1)
        assert run.workers.depth("stateful") == 1 and not run.workers.pending()
        run.save()
        assert saved_status(state)["model_version"] == version + 2
        assert run.progress()["sequences_solved"] == 1
        run.drain(learn=False)
        assert not any(run.archive.loop_pools.values())
        assert run.last_worker_failure["cause"] == "stateful_wall_timeout"


@pytest.mark.parametrize("due_at_resume", [False, True])
def test_paired_updates_preserve_exposure_and_resume_an_unfinished_pair(catalog, tmp_path, due_at_resume):
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 10)})
    dest = tmp_path / "paired"
    identity = "(program (return $index))"

    def totals(run):
        metrics = run.progress()["training_metrics"]
        return metrics["examples"], metrics["optimizer_steps"]

    with Run(root, dest, "cpu", training_batch_size=16, seed=22) as run:
        prompts = [row["prompt"] for row in json.loads(run.reader.page("", 9))]
        run.submit(prompts[0], identity)
        run.drain()
        assert totals(run) == (1, 1) and run.writer.version == run.first_verified_version + 1
        run.learn_due = True
        run.train_pending()
        run.train_pending()  # An idle poll cannot complete a pair.
        assert totals(run) == (1, 1) and run.pending_training_draws == [1]
        assert run.capture()["pending_search"]["pending_training_examples"] == 1
        rng = run.learning_rng.getstate()

    with Run(root, dest, "cpu", training_batch_size=16) as run:
        assert run.pending_training_draws == [1] and run.learning_rng.getstate() == rng
        for prompt in prompts[1:]:
            run.submit(prompt, identity)
        run.drain()
        assert totals(run) == (10, 2)  # One row from the first opportunity, eight from the next.
        for _ in range(3):
            run.learn_due = True
            run.train_pending()
        assert totals(run) == (26, 3) and run.pending_training_draws == [8]
        run.learn_due = due_at_resume

    with Run(root, dest, "cpu") as run:
        expected = (42, 5) if due_at_resume else (34, 4)
        run.train_pending()
        assert totals(run) == expected and not run.pending_training_draws
        run.train_pending()
        assert totals(run) == expected


def test_four_draws_keep_their_sizes_across_growth_resume_and_smaller_batches(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, 9)})
    state = tmp_path / "four-draws"
    identity = "(program (return $index))"
    with Run(root, state, "cpu", training_batch_size=32, seed=22) as run:
        prompts = run.page()
        run.submit(prompts[0], identity)
        run.drain()
        assert run.writer.version == 1 and run.training_metrics["examples"] == 1
        rng = run.learning_rng.getstate()
        run.learn_due = True
        run.train_pending()
        for group in (prompts[1:3], prompts[3:]):
            for prompt in group:
                run.submit(prompt, identity)
            run.drain()
        assert run.pending_training_draws == [1, 3, 8] and run.writer.version == 1

    with Run(root, state, "cpu", training_batch_size=32) as run:
        run.train_pending()  # An idle poll cannot finish a group.
        assert run.pending_training_draws == [1, 3, 8] and run.learning_rng.getstate() == rng
        sizes = []
        sample = run.archive.sample_examples
        def observe(rng, size):
            sizes.append(size)
            return sample(rng, size)
        monkeypatch.setattr(run.archive, "sample_examples", observe)
        for _ in range(8):
            run.learn_due = True
            run.train_pending()
        assert sizes == [1, 3, 8, 8] + [8] * 4
        assert run.writer.version == 3 and run.training_metrics["examples"] == 53
        assert run.pending_training_draws == [8, 8, 8]

    with Run(root, state, "cpu", training_batch_size=16) as run:
        run.train_pending()
        assert run.writer.version == 4 and run.training_metrics["examples"] == 69
        assert run.pending_training_draws == [8]
    with Run(root, state, "cpu", training_batch_size=8) as run:
        run.train_pending()
        assert run.writer.version == 5 and run.training_metrics["examples"] == 77
        assert not run.pending_training_draws


def test_first_saved_verified_update_is_immediate_when_pairing(catalog, tmp_path):
    root = catalog({"A000001": [(n, n) for n in range(24)]})
    dest = tmp_path / "verified"
    with Run(root, dest, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
    with Run(root, dest, "cpu", training_batch_size=16) as run:
        run.train_pending()
        assert run.progress()["training_metrics"]["examples"] == run.writer.version == 1
        assert not run.pending_training_draws


def test_weight_padding_and_shared_structure():
    a = json.loads(_native.tokens("(program (return $index))"))
    b = json.loads(
        _native.tokens("(program (return (add (param.get p33) (param.get p33))))")
    )
    inputs, labels = targets([a, b], "cpu")
    assert inputs[0, 0] == BOS and labels[0, len(a) - 1] == EOS
    assert torch.all(labels[0, len(a) :] == PAD)
    logits = torch.randn(1, len(a), 40)
    full = token_loss(logits, labels[:1, : len(a)], torch.tensor([1.0]))
    short = token_loss(logits, labels[:1, : len(a)], torch.tensor([6 / 80]))
    torch.testing.assert_close(short, full * 0.075)
    assert b.count(_native.vocabulary().index("new_slot")) == 1
    assert b.count(_native.vocabulary().index("slot")) == 1


def test_encoder_only_update_expires_learned_memory(catalog, tmp_path):
    root = catalog({"A000001": [(i, 2 * i) for i in range(12)]})
    with Run(root, tmp_path / "state", "cpu", seed=2) as r, torch.no_grad():
        p = json.loads(r.reader.page("", 1))[0]["prompt"]
        first, pad = r.encode([p])
        _, cache = r.writer.prefill(torch.tensor([[BOS]]), first, pad)
        next(r.encoder.parameters()).add_(0.75)
        second, _ = r.encode([p])
        assert not torch.allclose(first, second)
        with pytest.raises(ValueError, match="earlier"):
            r.writer.decode_step(torch.tensor([BOS]), cache)

def test_feature_cpu_timer_ends_before_upload_and_skips_encoding_cache_hits(monkeypatch):
    from oeis_learn import learning

    learner = learning.Learner(torch.device("cpu"))
    now = 0

    def charge(fn, cost):
        def measured(*args):
            nonlocal now
            now += cost
            return fn(*args)
        return measured

    monkeypatch.setattr(learning, "thread_time", lambda: now)
    monkeypatch.setattr(_native, "features", charge(_native.features, 2))
    monkeypatch.setattr(_native, "pack_features", charge(_native.pack_features, 3))
    monkeypatch.setattr(learning, "upload_features", charge(learning.upload_features, 20))
    prompts = [dict(revision="r", entry="A000001", terms=[("0", "0")])]
    learner.encode(prompts)
    learner.encode(prompts)
    assert learner.feature_prep_cpu_seconds == 5 and now == 25
    learner.invalidate()
    learner.encode(prompts)
    assert learner.feature_prep_cpu_seconds == 8 and now == 48


def test_preparation_survives_regrouping_and_model_updates(monkeypatch):
    from oeis_learn.learning import Learner

    learner = Learner(torch.device("cpu"))
    original = _native.features
    prepared = []

    def track(rows):
        prepared.extend(rows)
        return original(rows)

    monkeypatch.setattr(_native, "features", track)
    prompts = [dict(revision="r", entry=f"A{i:06d}", terms=[("0", str(i))]) for i in range(264)]
    for _ in range(2):
        for i in range(0, 264, 8):
            learner.encode(prompts[i:i+8])
    assert len(prepared) == len(learner.prepared) == 264
    assert len(learner.memories) <= 32
    learner.invalidate()
    assert not learner.memories
    learner.encoder(learner.inputs(prompts[::33]))[0].sum().backward()
    assert len(prepared) == 264
    learner.encode([dict(prompts[0], revision="new")])
    assert len(prepared) == 265



def test_evidence_weight_is_monotone_and_bounded_at_full_horizon():
    from oeis_learn.learning import evidence_weight

    counts = [1, 10, 80, 980, 9981]
    weights = [evidence_weight(n) for n in counts]
    assert 0 < weights[0] < weights[-1] < 1
    assert all(a < b for a, b in zip(weights, weights[1:]))


@pytest.mark.parametrize("mode", ["ordinary", "fallback"])
def test_ordered_loop_pool_and_pending_probe_survive(catalog, tmp_path, mode):
    from contextlib import closing
    from oeis_learn.rewrite import review
    from oeis_learn.workers import WITNESS_POLICY
    root = catalog({"A000001": [(i, i) for i in range(32)]})
    state = tmp_path / "run"
    entry = "A000001"
    loop = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (int 1)))) (return (get $b)))")
    dead = loop.replace("(return (get $b))", "(return $index)")
    later = loop.replace("(get $b) (int 1)", "(int 1) (get $b)")

    def exercise(run):
        rows = [next(run.archive.sample_examples(run.learning_rng, 1)) for _ in range(32)]
        run.update_learner(1)
        return rows, run.learning_rng.getstate(), run.learner.capture()

    with closing(Run(root, state, "cpu", seed=47)) as run:
        prompt, = run.page()
        for src in (dead, loop, later):
            d = review(run.reader, prompt, src, [], json.loads(_native.frozen_package(src, [])),
                       _native.guest_bytes(), rules=[])
            if src == loop:
                d.update(loop_witness=True, loop_witness_policy=WITNESS_POLICY)
            run.verified(d)
        for _ in range(3):
            list(run.archive.sample_examples(run.learning_rng, 1))
            if _ == 0:
                run.drain(learn=False)
        assert len(run.archive.loop_pools[entry]) == 1
        assert run.workers.depth("stateful") == 1
        if mode == "ordinary":
            from unittest.mock import patch
            from oeis_learn import qualification

            with patch.object(qualification, "increasing_indices", wraps=qualification.increasing_indices) as walk:
                saved = run.archive.capture_loops(run.workers.pending_probes())
                assert len(saved["records"]) == 3 and walk.call_count == 1
                saved["records"][-1][3] = "0" * 64
                with pytest.raises(ValueError, match="loop witness binding"):
                    run.archive.restore_loops(saved)
                assert walk.call_count == 2
        run.save()
        expected = exercise(run)
        if mode == "fallback":
            run.save()
            (state / "generation-00000002.pt").write_bytes(b"damaged")
    with closing(Run(root, state, "cpu")) as run:
        assert run.workers.depth("stateful") == 1
        assert len(run.archive.loop_pools[entry]) == 1
        observed = exercise(run)
        assert observed[:2] == expected[:2]
        from fixtures.learner import same_checkpoint_value
        assert same_checkpoint_value(expected[2], observed[2])


def test_profile_training_stages(catalog, tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: pytest.fail("unexpected fence"))
    root = catalog({"A000001": [(i, i) for i in range(50)]})
    with Run(root, tmp_path / "profile", "cpu", seed=9) as r:
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
        snap = r.timing.snapshot()
        for phase in ("chunk_encoding", "sequence_encoding", "prediction", "targets", "loss",
                      "clear_gradients", "backward", "optimizer"):
            assert snap["phase_ns"][phase][0] > 0
        assert snap["counters"]["input_bytes"] > 0 and snap["updates"][-1]["published"] == r.writer.version


@pytest.mark.parametrize("reverse", [False, True])
def test_prompt_identity_survives_batch_update_and_restore(reverse):
    from random import Random
    from types import SimpleNamespace
    from oeis_learn.learning import Learner
    from oeis_learn.encoder import features

    a = dict(revision="r", entry="A000001", terms=[["-1", "-9"], ["0", "0"]])
    b = dict(a, terms=[["-2", "9"], ["0", "0"]])
    rows = [b, a] if reverse else [a, b]
    model = Learner("cpu")
    archive = SimpleNamespace(examples=True, revision="r",
        sample_examples=lambda rng, n: [(p["entry"], (p["terms"], [3, 7], 80)) for p in rows])
    for phase in range(3):
        with torch.no_grad():
            for batch in (rows, rows[::-1], rows[:1], rows[1:]):
                fresh = features(batch, "cpu")
                torch.testing.assert_close(model.inputs(batch), fresh, rtol=0, atol=0)
                cached = model.encode(batch)
                torch.testing.assert_close(cached, model.encoder(fresh), rtol=0, atol=0)
                assert model.encode([dict(p, terms=tuple(map(tuple, p["terms"]))) for p in batch]) is cached
            assert len(model.prepared) == 2
        if phase == 0:
            model.update(archive, Random(1), (2,))
        elif phase == 1:
            saved = model.capture()
            model = Learner("cpu")
            model.restore(saved, trained=True)


def test_current_offers_draws_withdrawals_and_committed_use(catalog, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from random import Random

    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import publication
    from oeis_learn.learning import Learner

    snapshot, evaluate = evaluated(catalog, tmp_path)
    batch = publication.prepare(*evaluate())
    model = Learner("cpu")
    rng = Random(11)
    path = tmp_path / "current.sqlite"
    with closing(sqlite3.connect(path)) as db:
        publisher = publication.Publisher(db, snapshot)
        receipts = publisher.publish(batch)
        assert publisher.publish(batch) == receipts
        assert publisher.learning()["offered"] == [SHORT, LONG]
        assert publisher.learning()["sampled"] == publisher.learning()["used"] == []
        active = publisher.training()
        assert model.writer.version == 0
        # Drawn and differentiated, but the optimizer never commits.
        with monkeypatch.context() as patch:
            def fail():
                raise RuntimeError("optimizer failed")

            patch.setattr(model.optimizer, "step", fail)
            with pytest.raises(RuntimeError, match="optimizer failed"):
                model.update(active, rng, (2,))
        learning = publisher.learning()
        assert learning["sampled"] == [SHORT, LONG] and not learning["used"]
        assert learning["step"] == model.writer.version == 0
        assert not model.encoder.training and not model.writer.training
        before = [p.detach().clone() for p in model.parameters]
        # Withdraw after sampling, just before applying gradients.
        with monkeypatch.context() as patch:
            backward = torch.Tensor.backward

            def withdraw(*args, **kwargs):
                backward(*args, **kwargs)
                publisher.publish(withdraw=[receipts[SHORT]])

            patch.setattr(torch.Tensor, "backward", withdraw)
            assert model.update(active, rng, (2,)) == 0
        assert model.writer.version == 0 and not publisher.learning()["used"]
        assert all(torch.equal(p, q) for p, q in zip(model.parameters, before))
        assert model.update(publisher.training(), rng, (2,)) == 1
        assert any(not torch.equal(p, q) for p, q in zip(model.parameters, before))
        assert model.optimizer.state and model.writer.version == 1
        learning = publisher.learning()
        assert learning["step"] == 1 and learning["used"] == [LONG]
        applied = learning["by_verdict"][receipts[LONG]]
        assert applied["used"] == 1 and applied["sampled"] == 3
        assert applied["weight"] == 20 / 100 and applied["source"] == "model"
        assert applied["route"] == "cross_target" and applied["model_version"] == 1
        assert applied["applied_generation"] == publisher.training().generation
        saved, state, roots = model.capture(), rng.getstate(), publisher.verify()
    with closing(sqlite3.connect(path)) as db:
        publisher = publication.Publisher(db, snapshot)
        assert publisher.verify() == roots and publisher.learning() == learning
        restored = Learner("cpu")
        restored.restore(saved, trained=True)
        rng.setstate(state)
        assert restored.update(publisher.training(), rng, (2,)) == 1
        assert publisher.learning()["step"] == restored.writer.version == 2
        assert publisher.learning()["used"] == [LONG]


def test_entry_draw_does_not_multiply_family_mass_by_bindings(catalog, tmp_path):
    import sqlite3
    from contextlib import closing
    from random import Random

    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import learning, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        first = publication.prepare(*evaluate())
        publisher.publish(first)
        publisher.publish(first)
        # A separate successful template for SHORT reaches only the first
        # 20 positions of LONG and fails at the following index.
        extra = publication.prepare(*evaluate(2, assignment=["20", "0"]))
        assert extra["checks"][SHORT]["eligible"]
        assert not extra["checks"][LONG]["eligible"]
        publisher.publish(extra)
        summary = publisher.learning()
        assert summary["offered"] == [SHORT, LONG]
        assert len(summary["by_verdict"]) == 3
        view = publisher.training()
        assert len(view.examples[SHORT]) == 2 and len(view.examples[LONG]) == 1
        rng = Random(913)
        for _ in range(8):
            draws = dict(view.sample_examples(rng, 8))
            assert set(draws) == {SHORT, LONG}
            assert draws[SHORT][2] < draws[LONG][2]
            assert draws[LONG][2] == learning.evidence_weight(20)
        sampled = publisher.learning()["by_verdict"]
        assert {entry: sum(x["sampled"] for x in sampled.values() if x["entry"] == entry)
                for entry in (SHORT, LONG)} == {SHORT: 8, LONG: 8}
        assert not publisher.learning()["used"]
