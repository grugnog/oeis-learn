import json

import pytest
import torch

from fixtures.drivers import drain_run, next_page
from fixtures.receipts import learning_summary
from oeis_learn import _native
from oeis_learn.learning import targets, token_loss
from oeis_learn.run import Run
from oeis_learn.writer import BOS, EOS, PAD


def test_only_verified_identity_updates_both_halves(catalog, tmp_path, monkeypatch):
    pairs = [(i, i) for i in range(-3, 97)]
    root = catalog({"A000001": pairs})
    state = tmp_path / "learner"
    with Run(root, state, "cpu", seed=22) as r:
        assert r.learner.update(r.archive.view, r.learning_rng) == r.writer.version == 0
        prompt = json.loads(r.reader.page("", 1))[0]["prompt"]
        with torch.no_grad():
            memory, pad = r.encode([prompt])
            _, cache = r.writer.prefill(torch.tensor([[BOS]]), memory, pad)
        before = [
            [p.clone().detach() for p in m.parameters()] for m in (r.encoder, r.writer)
        ]
        r.submit(prompt, "(program (return $index))")
        drain_run(r)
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


def test_samples_uniform_entries_and_verified_alternatives(catalog, tmp_path, monkeypatch):
    from collections import Counter
    from random import Random
    from oeis_learn import learning

    full, short = "A000001", "A000002"
    root = catalog({full: [(i, i) for i in range(100)], short: [(i, i) for i in range(40)]})
    state = tmp_path / "state"
    identity = "(program (return $index))"
    live = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (param.get p0)))) (return (get $b)))")
    with Run(root, state, "cpu", solver_workers=1, check_workers=1, seed=11) as run:
        prompt, _ = next_page(run)
        run.submit(prompt, identity)
        drain_run(run)
        run.submit(prompt, live)
        drain_run(run, learn=False)
        view = run.archive.view
        assert [len(view.examples[e]) for e in (full, short)] == [2, 2]
        selected, = set(view.examples[full]) - {identity}
        assert "(loop " in selected
        live_tokens = tuple(json.loads(_native.tokens(selected)))
        rng = Random(473)
        ids, stateful = Counter(), Counter()
        for _ in range(1024):
            (entry, (_, tokens, weight)), = view.sample_batch(rng, (1,), run.writer.version)[1]
            ids[entry] += 1
            stateful[entry] += tokens == live_tokens
            assert weight == (0.5 if entry == full else 0.2)
        assert 450 <= ids[full] <= 575
        for entry in ids:
            assert .40 < stateful[entry] / ids[entry] < .60
        observed = []
        loss = learning.token_loss

        def record(logits, labels, weights):
            observed.extend(weights.tolist())
            return loss(logits, labels, weights)

        monkeypatch.setattr(learning, "token_loss", record)
        run.train_pending()
        assert sorted(observed) == pytest.approx([0.2, 0.5])
        saved_version = run.writer.version
        expected = view.sample_batch(Random(56), (2,), saved_version)[1]
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as resumed:
        assert resumed.writer.version == saved_version
        assert resumed.archive.view.sample_batch(Random(56), (2,), saved_version)[1] == expected


def test_learning_and_publication_while_a_recipient_check_is_in_flight(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.attribution import origin
    from oeis_learn.state import saved_status

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(40)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", solver_workers=1, check_workers=1)) as run:
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
        version = run.writer.version
        # A repeat of the first binding can attach to its settled screen.
        # Keep an independent check in flight while learning and saving.
        other = "(program (return (to_bigint (to_control $index))))"
        run.archive.enqueue([dict(run="pending", cursor=1, entry=entry, solver="fast",
                                  model_version=version, policy="fixed", origin=origin("model"),
                                  rng_ref="seed", structure=other, assignment=[])])
        lease = run.archive.claim("stalled")
        assert lease
        run.update_learner(1)
        run.save()
        saved = saved_status(state)
        assert saved["model_version"] == version + 1
        assert saved["sequences_solved"] == 1
    with Run(root, state, "cpu") as resumed:
        drain_run(resumed, learn=False)
        assert resumed.archive.ledger.pending() == 0
        assert resumed.archive.entry_ids == [entry]
        assert resumed.progress()["current_discovery"]["first_current"] == 1


@pytest.mark.parametrize("due_at_resume", [False, True])
def test_paired_updates_preserve_exposure_and_resume_an_unfinished_pair(catalog, tmp_path, due_at_resume):
    root = catalog({f"A{i:06}": [(n, n + i) for n in range(24)] for i in range(1, 10)})
    dest = tmp_path / "paired"
    offset = "(program (return (add $index (param.get p0))))"

    def totals(run):
        metrics = run.progress()["training_metrics"]
        return metrics["examples"], metrics["optimizer_steps"]

    with Run(root, dest, "cpu", training_batch_size=16, seed=22) as run:
        prompts = [row["prompt"] for row in json.loads(run.reader.page("", 9))]
        run.submit(prompts[0], offset)
        drain_run(run)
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
            run.submit(prompt, offset)
        drain_run(run)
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
    root = catalog({f"A{i:06}": [(n, n + i) for n in range(24)] for i in range(1, 9)})
    state = tmp_path / "four-draws"
    offset = "(program (return (add $index (param.get p0))))"
    with Run(root, state, "cpu", training_batch_size=32, seed=22) as run:
        prompts = next_page(run)
        run.submit(prompts[0], offset)
        drain_run(run)
        assert run.writer.version == 1 and run.training_metrics["examples"] == 1
        rng = run.learning_rng.getstate()
        run.learn_due = True
        run.train_pending()
        for group in (prompts[1:3], prompts[3:]):
            for prompt in group:
                run.submit(prompt, offset)
            drain_run(run)
        assert run.pending_training_draws == [1, 3, 8] and run.writer.version == 1

    with Run(root, state, "cpu", training_batch_size=32) as run:
        run.train_pending()  # An idle poll cannot finish a group.
        assert run.pending_training_draws == [1, 3, 8] and run.learning_rng.getstate() == rng
        sizes = []
        sample = run.archive.view.sample_batch

        def observe(rng, group, version):
            sizes.extend(group)
            return sample(rng, group, version)

        monkeypatch.setattr(run.archive.view, "sample_batch", observe)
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
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run, learn=False)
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

    counts = [1, 10, 80, 980, 9981, 99981, 1_000_000]
    weights = [evidence_weight(n) for n in counts]
    assert 0 < weights[0] < weights[-1] < 1
    assert all(a < b for a, b in zip(weights, weights[1:]))


@pytest.mark.parametrize("fallback", [False, True])
def test_ordered_training_draws_survive_restart(catalog, tmp_path, fallback):
    from contextlib import closing
    from fixtures.learner import same_checkpoint_value

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    state = tmp_path / "run"

    def exercise(run):
        rows = [run.archive.view.sample_batch(run.learning_rng, (1,), run.writer.version)[1][0] for _ in range(32)]
        run.update_learner(1)
        return rows, run.learning_rng.getstate(), run.learner.capture()

    with closing(Run(root, state, "cpu", seed=47)) as run:
        prompt, = next_page(run)
        for src in ("(program (return $index))",
                    "(program (return (select (lt $index (int 0)) (int 0) $index)))"):
            run.submit(prompt, src)
        drain_run(run, learn=False)
        assert len(run.archive.examples["A000001"]) == 2
        run.save()
        expected = exercise(run)
        if fallback:
            run.save()
            points = run.archive.points
            (points.root / points.head["learner"]).write_bytes(b"damaged")
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.generation == 1
        observed = exercise(run)
        assert observed[:2] == expected[:2]
        assert same_checkpoint_value(expected[2], observed[2])


def test_profile_training_stages(catalog, tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: pytest.fail("unexpected fence"))
    root = catalog({"A000001": [(i, i) for i in range(50)]})
    with Run(root, tmp_path / "profile", "cpu", seed=9) as r:
        r.submit(next_page(r)[0], "(program (return $index))")
        drain_run(r)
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
    def apply(sampled, version, step):
        assert sampled == [p["terms"] for p in rows]
        step()
        return True

    def sample_batch(rng, sizes, version):
        assert sizes == (2,)
        draws = [(p["entry"], (p["terms"], [3, 7], 0.5)) for p in rows]
        return [p["terms"] for p in rows], draws

    archive = SimpleNamespace(examples=True, revision="r", apply=apply, sample_batch=sample_batch)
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
    with closing(_native.Store(path)) as db:
        publisher = publication.Publisher(db, snapshot)
        receipts = publisher.publish(batch)
        assert publisher.publish(batch) == receipts
        assert learning_summary(publisher.db)["offered"] == [SHORT, LONG]
        assert learning_summary(publisher.db)["sampled"] == learning_summary(publisher.db)["used"] == []
        active = publisher.training()
        assert model.writer.version == 0
        # A failure before authorization charges the sample and leaves the model usable.
        with monkeypatch.context() as patch:
            backward = torch.Tensor.backward

            def fail(*args, **kwargs):
                backward(*args, **kwargs)
                raise RuntimeError("backward failed")

            patch.setattr(torch.Tensor, "backward", fail)
            with pytest.raises(RuntimeError, match="backward failed"):
                model.update(active, rng, (2,))
        learning = learning_summary(publisher.db)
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
        assert model.writer.version == 0 and not learning_summary(publisher.db)["used"]
        assert all(torch.equal(p, q) for p, q in zip(model.parameters, before))
        assert model.update(publisher.training(), rng, (2,)) == 1
        assert any(not torch.equal(p, q) for p, q in zip(model.parameters, before))
        assert model.optimizer.state and model.writer.version == 1
        learning = learning_summary(publisher.db)
        assert learning["step"] == 1 and learning["used"] == [LONG]
        applied = learning["by_verdict"][receipts[LONG]]
        assert applied["used"] == 1 and applied["sampled"] == 3
        assert applied["weight"] == 20 / 100 and applied["source"] == "model"
        assert applied["route"] == "cross_target" and applied["model_version"] == 1
        assert applied["applied_generation"] == publisher.training().generation
        saved, state, roots = model.capture(), rng.getstate(), publisher.verify()
    with closing(_native.Store(path)) as db:
        publisher = publication.Publisher(db, snapshot)
        assert publisher.verify() == roots and learning_summary(publisher.db) == learning
        restored = Learner("cpu")
        restored.restore(saved, trained=True)
        rng.setstate(state)
        assert restored.update(publisher.training(), rng, (2,)) == 1
        assert learning_summary(publisher.db)["step"] == restored.writer.version == 2
        assert learning_summary(publisher.db)["used"] == [LONG]


def test_entry_draw_does_not_multiply_family_mass_by_bindings(catalog, tmp_path):
    from contextlib import closing
    from random import Random

    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import learning, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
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
        summary = learning_summary(publisher.db)
        assert summary["offered"] == [SHORT, LONG]
        assert len(summary["by_verdict"]) == 3
        view = publisher.training()
        assert len(view.examples[SHORT]) == 2 and len(view.examples[LONG]) == 1
        rng = Random(913)
        for _ in range(8):
            draws = dict(view.sample_batch(rng, (8,), 0)[1])
            assert set(draws) == {SHORT, LONG}
            assert draws[SHORT][2] < draws[LONG][2]
            assert draws[LONG][2] == learning.evidence_weight(20)
        sampled = learning_summary(publisher.db)["by_verdict"]
        assert {entry: sum(x["sampled"] for x in sampled.values() if x["entry"] == entry)
                for entry in (SHORT, LONG)} == {SHORT: 8, LONG: 8}
        assert not learning_summary(publisher.db)["used"]


@pytest.mark.parametrize("change", ["withdraw", "generation", "cancel", "complete", "early_error", "late_error", "lost_ack"])
def test_ordered_optimizer_permit(catalog, tmp_path, monkeypatch, change):
    from contextlib import closing
    from random import Random

    from fixtures.publication import SHORT, evaluated
    from oeis_learn import publication
    from oeis_learn.learning import Learner

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(str(tmp_path / "live"))) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        view = publisher.training()
        learner = Learner("cpu")
        before = [p.detach().clone() for p in learner.parameters]
        rng = Random(42)
        initial_rng = rng.getstate()
        backward, step = torch.Tensor.backward, learner.optimizer.step
        calls = []

        def during_backward(*args, **kwargs):
            backward(*args, **kwargs)
            if change == "withdraw":
                publisher.publish(withdraw=[ids[SHORT]])
            if change == "generation":
                publisher.publish(publication.prepare(*evaluate(2, assignment=["80", "1"])))
            if change == "cancel":
                raise KeyboardInterrupt()

        def after_authorization():
            assert not db.in_transaction
            with pytest.raises(RuntimeError, match="permit"):
                publisher.publish(withdraw=[ids[SHORT]])
            calls.append("step")
            if change == "early_error":
                raise RuntimeError("optimizer failed")
            step()
            if change == "late_error":
                raise RuntimeError("late error")

        monkeypatch.setattr(torch.Tensor, "backward", during_backward)
        monkeypatch.setattr(learner.optimizer, "step", after_authorization)
        if change == "lost_ack":
            finish = _native.finish_update

            def lose(*args):
                finish(*args)
                raise RuntimeError("lost acknowledgment")

            monkeypatch.setattr(_native, "finish_update", lose)
        if change in ("early_error", "late_error", "lost_ack"):
            with pytest.raises(RuntimeError, match="optimizer failed|late error|lost acknowledgment"):
                learner.update(view, rng, (2,))
            assert learner.writer.version == 0 and calls == ["step"]
            with pytest.raises(RuntimeError, match="recover"):
                learner.update(view, rng, (2,))
            with pytest.raises(RuntimeError, match="recover"):
                learner.capture()
            with pytest.raises(RuntimeError, match="recover"):
                db.execute("SELECT 1")
            # Direct callers may catch the error and try work outside batch().
            # No member, dispatch or draw should reach the worker pools.
            run = Run.__new__(Run)
            run.learner = learner
            for operation, args in ((run.submit, ({}, "")), (run.poll_results, ()),
                                    (run.accept_results, ([],)), (run.train_pending, ())):
                with pytest.raises(RuntimeError, match="recover"):
                    operation(*args)
            return
        if change == "cancel":
            with pytest.raises(KeyboardInterrupt):
                learner.update(view, rng, (2,))
        else:
            assert learner.update(view, rng, (2,)) == (2 if change == "complete" else 0)
        assert initial_rng != rng.getstate()
        assert not learner.encoder.training and not learner.writer.training
        if change == "complete":
            publisher.publish(withdraw=[ids[SHORT]])
            assert learner.writer.version == 1 and calls == ["step"]
            assert learner.optimizer.state and any(not torch.equal(p, q) for p, q in zip(before, learner.parameters))
            assert db.execute("SELECT step,sampled,used FROM learning_state").fetchone() == (1, 2, 2)
        else:
            assert learner.writer.version == 0 and not learner.optimizer.state and not calls
            assert all(torch.equal(p, q) and q.grad is None for p, q in zip(before, learner.parameters))
            assert db.execute("SELECT step,sampled,used FROM learning_state").fetchone() == (0, 2, 0)

def test_blocked_rotation_needs_work_and_never_replays_on_restart():
    from oeis_learn.training_snapshot import LearningRotation
    arm = LearningRotation()
    assert not arm.observe(7, 4, 20)
    assert not arm.observe(11, 4, 20)
    assert arm.observe(12, 4, 24)
    restored = LearningRotation(*arm.snapshot())
    assert not restored.observe(12, 4, 24)
    assert not restored.observe(14, 4, 26)
    assert restored.observe(16, 4, 26)
    assert not restored.observe(17, 4, 27, blocked=False)
    assert not restored.observe(100, 1, 35)
    assert restored.observe(101, 1, 36)


def test_learning_cohorts_separate_sample_from_success_and_leave_prior_age_unknown():
    from oeis_learn.training_snapshot import Exposure
    rows = Exposure(["A000001", "A000002"])
    rows.offer(["A000003"], 100)
    rows.sample(["A000003", "A000003", "A000001"], 105)
    assert rows.report(110)["new"]["used"] == 0
    rows.applied(["A000001"], 115)
    rows.applied(["A000003"], 120)
    rows.applied(["A000003"], 125)
    observed = rows.report(128)
    assert observed["new"]["recurrent"] == 1
    assert observed["new"]["oldest_use_s"] == 3
    assert observed["opening"]["unknown"] == 1
    assert observed["opening"]["oldest_use_s"] == 13


def test_exposure_separates_withdrawal_replacement_and_first_use():
    from oeis_learn.training_snapshot import Exposure

    rows = Exposure(["a", "b"], now=10)
    rows.offer(["b", "c"], 12, withdrawn=["a"])
    rows.sample(["a", "c"], 14)  # the model did not commit this step
    rows.sample(["c"], 15)
    rows.applied(["c"], 16)
    rows.offer(["a"], 18)
    rows.sample(["b", "a"], 19)
    rows.applied(["b", "a"], 20)
    data = rows.report(22)
    assert data["opening"]["continuous"] == 1
    assert data["opening"]["restored"] == data["opening"]["replaced"] == 1
    assert data["opening"]["eligible_seconds"] == 18
    assert data["opening"]["first_use_s"] is None
    assert data["new"]["first_use_s"]["p50"] == 4
    assert data["new"]["first_use_steps"]["p99"] == 1
    assert data["new"]["eligible_seconds"] == 10
    assert data["new"]["unknown"] == 0
