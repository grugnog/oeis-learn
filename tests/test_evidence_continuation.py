"""Compare a transferred donor and the next CPU update against the stopped producer."""

import json
import random
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from fixtures.activation import stopped
from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from fixtures.drivers import advance_check, drain_checks
from fixtures.evaluation import evaluate
from fixtures.publication import BRANCH, IDENTITY
from fixtures.shards import staged_reader, expected_offers, assert_record
from fixtures.storage_oracle import digest, retention_deliveries, verify_deliveries
from oeis_learn import (
    _native, attempt_samples, attribution, cli, learning, migration, novelty, review, migration_source,
)


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    pytest.importorskip("pyarrow.parquet")
    root = tmp_path_factory.mktemp("installed")
    catalog = fixture_catalog(root)
    old = stopped(catalog, root, simplified=True, trained=True)
    rows = {"A000001": [(i, i) for i in range(32)],
            "A000002": [(i, i+(i == 8)) for i in range(-16, 16)],
            "A000003": [(i, i) for i in range(-16, 16)]}
    target = catalog(rows, name="signed", revision="extended")
    stage, path = root/"preview", root/"installed"
    args = old.state, target, path
    options = dict(stage=stage, previous_catalog=old.catalog)
    report = migration.migrate(*args, **options, rows=128, shard_groups=8, workers=1)
    migration.migrate(*args, report["digest"], **options)
    return SimpleNamespace(old=old, target=target, path=path, stage=stage, rows=rows)


def test_simplify_preview_start_and_live_revocation(visibility_copy, capsys):
    target, state = visibility_copy

    def command(action):
        args = ["review", action, "--state", str(state), "--catalog", str(target), "--operation", "simplify"]
        if action == "start":
            args.extend(["--scope", "once"])
        assert cli.main(args) == 0
        return json.loads(capsys.readouterr().out)

    # Hold the actual training writer. Start submits the request to that
    # writer instead of spawning an offline solver.
    with migration.CurrentArchive(target, state) as archive:
        db = archive.db
        original = list(review.sources(db, "simplify"))
        key, version = db.execute("""SELECT lower(hex(o.identity)),json_extract(a.data,'$.history.version')
            FROM audit_events o JOIN audit_profiles a ON o.profile=a.id
            WHERE json_array_length(a.data,'$.history.trace')>0""").fetchone()
        assert (key, "A000001", "reusable") in original
        preview = command("preview")
        assert preview["stale"] == len(original) == 5 and preview["unavailable"] == 0
        response = command("start")
        assert response["operation"] == "simplify" and response["requested"] == "running"
        service = review.Service(archive)
        request = service.inbox.execute("SELECT * FROM requests WHERE id=?", (response["id"],)).fetchone()
        db.execute("BEGIN")
        try:
            db.execute("INSERT INTO rewrite_revocations VALUES(?, 'irrelevant', 'w')", (version,))
            assert list(review.sources(db, "simplify")) == original
            db.execute("INSERT INTO rewrite_revocations VALUES(?, 'add-zero', 'w')", (version,))
            blocked = [(k, entry, "unavailable" if k == key else status) for k, entry, status in original]
            assert list(review.sources(db, "simplify")) == blocked
            service.enroll(request)
            enrolled = list(db.execute("SELECT source,state FROM review_items ORDER BY number"))
            assert enrolled == [(k, "unavailable" if k == key else "queued") for k, _, _ in original]
        finally:
            db.execute("ROLLBACK")
        assert list(review.sources(db, "simplify")) == original


@pytest.fixture
def visibility_copy(installed, tmp_path):
    return installed.target, shutil.copytree(installed.path, tmp_path/"trainer")


def test_reference_detects_shared_perturbation(installed, tmp_path):

    expected = expected_offers(installed.old)
    with migration_source.read(installed.path) as candidate:
        for record, old in zip(candidate.evidence.records(), expected, strict=True):
            assert_record(record, old)
        assert [candidate.evidence.audit(i)[1]["attempt"]["cursor"] for i in (4, 1, 4, 2)] == [4, 1, 4, 2]

    # The writer and independent reopen both use _task. A perturbation
    # there can leave both internally consistent but equally wrong.
    task = migration._task

    def wrong(*args):
        key, data, guest = task(*args)
        data["attempt"] = dict(data["attempt"], cursor=99)
        return key, data, guest

    with patch.object(migration, "_task", wrong), staged_reader(installed.old, tmp_path, rows=3) as reader:
        with pytest.raises(AssertionError, match="producer attempt"):
            assert_record(reader.page([1])[0], expected[0])


class SignedTraining:
    """The one qualifying program has two fully matching recipients after delivery."""

    revision = "extended"

    def __init__(self, producer):
        structure, target = producer.db.execute("SELECT structure,target FROM fitted_evaluations").fetchone()
        assert structure == IDENTITY
        self.examples = {
            entry: {structure: (tuple((str(i), str(i)) for i in range(start, start+16)),
                                tuple(json.loads(target)), 16 / 96)}
            for entry, start in (("A000001", 0), ("A000003", -16))
        }

    def sample_batch(self, rng, sizes, version):
        choices = sorted(self.examples)
        rows = []
        for size in sizes:
            for entry in rng.sample(choices, min(size, len(choices))):
                group = self.examples[entry]
                rows.append((entry, group[rng.choice(sorted(group))]))
        return version, rows

    def apply(self, sampled, version, optimizer_step):
        assert sampled == version
        optimizer_step()
        return True


def _next_step(bundle, training):
    import torch

    with torch.random.fork_rng(devices=[]):
        learner = learning.Learner("cpu")
        learner.restore(bundle["learner"], trained=True)
        rng = random.Random()
        rng.setstate(bundle["rng"]["learning"])
        torch.set_rng_state(bundle["rng"]["torch"])
        assert learner.update(training, rng, (2, 2)) == 4
        return digest((learner.capture(), rng.getstate(), torch.get_rng_state()))


def _continue(installed, state, hours, training, step):
    failed = dict(proposal(8, "(program (return (param.get p0)))", solver="solver"),
                  assignment=None, terminal_reason="inconsistent")
    fit = proposal(1)
    empty = proposal(6, "(program (return (int 0)))")
    arrivals = [failed, fit, empty, dict(proposal(5), assignment=None),
                dict(fit, cursor=2, entry="A000003"), proposal(3, BRANCH, ["3", "2"]), failed]
    prompts = {k: [[str(i), str(v)] for i, v in pairs[:16]] for k, pairs in installed.rows.items()}
    trace = list(retention_deliveries(arrivals, prompts, "extended", ()))
    references = {}
    for failure, wire in trace:
        if not failure:
            row = json.loads(wire)
            references[row["id"]] = evaluate(
                installed.target, row["rewrite"]["selected"]["executable"], [row["prompt"]["entry"]])

    with migration.CurrentArchive(installed.target, state) as live:
        live.rules = ()
        live.attempt_samples = attempt_samples.Examples(state, hours)
        parents = [live.donor_parent(*key) for key in sorted(live.view.support)]
        assert sum(p["refit"] is not None for p in parents) == 1
        live.ledger.slice_limit = 1
        assert [live.enqueue([row]) for row in arrivals[:2]] == [0, 1]
        captured = live.attempt_samples.report()["bytes"]
        assert (captured > 0) == bool(hours)
        assert sum(p.stat().st_size for p in (state/"attempt-samples").glob("*.jsonl")) == captured
        verify_deliveries(live.db, trace[:2])
        # The first visible scan is partial. Interrupt before its work image
        # is durable, then finish the same checkpoint and restore cold.
        assert advance_check(live)
        assert live.ledger.pending() and not list(live.deliveries())
        assert [live.enqueue([row]) for row in arrivals[2:]] == [1, 0, 1, 1, 0]
        with patch.object(live.points, "save", side_effect=InterruptedError), pytest.raises(InterruptedError):
            review.checkpoint(live)
        with live.points._select() as (prior, _, _, _):
            assert prior["generation"] == 1
        review.checkpoint(live)
    if captured:
        (state/"attempt-samples").rename(state.with_name(state.name+"-samples"))
    for name in ("executions.sqlite", "cache.sqlite"):
        (state/name).unlink(missing_ok=True)
    with migration.CurrentArchive(installed.target, state) as resumed:
        assert resumed.generation == 2 and resumed.ledger.pending() and not resumed.rejected
        resumed.rules = ()
        resumed.attempt_samples = attempt_samples.Examples(state, hours+7)
        resumed.ledger.slice_limit = 256
        drain_checks(resumed)
        feedback = [(p[0]["id"], d) for p, d in resumed.deliveries()]
        assert [k for k, _ in feedback] == list(references)
        for key, delta in feedback:
            reference = references[key]
            assert delta["complete"] and delta["excluded"] == len(installed.rows)-len(reference["survivors"])
            for field in ("origins", "survivors"):
                assert delta[field] == reference[field]
        assert feedback[1][1]["survivors"] == []
        assert not resumed.ledger.pending()
        db = resumed.db
        receipts = verify_deliveries(db, trace)
        counts = dict(db.execute("SELECT * FROM evaluation_counts"))
        assert counts["failed_fits"] == 2 and counts["arrivals"] == 4 and counts["empty_screens"] == 1
        assert counts["no_assignment.solver.inconsistent"] == counts["no_assignment.fast.unknown"] == 1
        assert not resumed.enqueue([failed]) and not resumed.enqueue([fit])
        for conflict in (dict(failed, rng_ref="wrong"), dict(failed, terminal_reason="invalid_operation")):
            with pytest.raises(ValueError, match="conflicting proposal"):
                resumed.enqueue([conflict])
        assert not resumed.attempt_samples.report()["bytes"]
        assert verify_deliveries(db, trace) == receipts
        assert counts == dict(db.execute("SELECT * FROM evaluation_counts"))
        resumed.refresh()
        verdicts = [resumed.publisher.verdict(k) for k, in db.execute(
            "SELECT id FROM recipient_verdicts ORDER BY rowid")]
        siblings = {v["entry"]: v for v in verdicts if v["binding"]["structure"] == fit["structure"]}
        for entry in ("A000002", "A000003"):
            assert sorted(p["cursor"] for p in siblings[entry]["proposals"]) == [1, 2]
        assert siblings["A000002"]["check"]["first_failure"] == dict(
            actual="8", error=None, expected="9", index="8", ordinal=24)
        assert siblings["A000003"]["check"]["eligible"]
        credit = attribution.CurrentDiscovery(db).report()
        assert credit["by_route"] == {attribution.CROSS: 1}
        sample = novelty.Novelty(resumed.saved["bundle"]["random_proposals"])
        sample.attach(resumed)
        assert not sample.observe(["fixture", 1], fit["structure"])[0]
        assert sample.observe(["fixture", 1], fit["structure"])[0]
        assert not sample.observe(["fixture", 3], fit["structure"])[0]
        assert sample.report()["exact_repeats"] == 1
        diversity = db.execute("SELECT shapes,repeats FROM discovery_totals").fetchone()
        # The two live identity offers overlap on all three recipients.
        # Their supplier on A000001 also repeats the imported verdict.
        assert diversity == (3, 4)
        assert resumed.view.examples == training.examples
        # A new policy cannot rewrite an old successful delivery in place.
        resumed.rules = _native.DISCOVERY_REWRITE_RULES
        with pytest.raises(ValueError, match="conflicting proposal"):
            resumed.enqueue([fit])
        assert _next_step(resumed.saved["bundle"], resumed.view) == step
        return digest((parents, feedback, receipts, counts, verdicts, diversity, credit, sample.snapshot()))


def test_installed_screen_resume_and_next_update(installed, tmp_path):
    with migration_source.read(installed.old.state) as producer:
        training = SignedTraining(producer)
        step = _next_step(producer.bundle, training)
    controls = []
    for hours in (24, 0):
        state = shutil.copytree(installed.path, tmp_path/f"capture-{hours}")
        controls.append(_continue(installed, state, hours, training, step))
    assert len(set(controls)) == 1


def test_owner_fanout_cost_is_linear_across_groups(installed):
    """Measure the actual recovery join. Vary the total siblings of one owner."""
    from contextlib import closing
    import sqlite3

    path = installed.stage/"work.sqlite"
    with closing(_native.Store(path, readonly=True, immutable=True)) as db:
        db.trace(True)
        invalid = (("bad", 1, "A", 0), ("pending", "wrong", 0, 0, "", 1), None)
        with pytest.raises(ValueError, match="occurrence 1"):
            _native.recover_publication(db, 1, [invalid])
        statement, = [s for s in db.trace(False) if "LEFT JOIN audit_events first" in s]
        plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN "+statement, (1, 5))]
        assert any("SEARCH first USING INTEGER PRIMARY KEY" in op for op in plan), plan
        assert all("SCAN" not in op and "AUTOMATIC" not in op for op in plan), plan

    # Keep the real schema, indexes and owner rows. Count SQLite instructions
    # on an isolated copy, excluding CPU spent inside the scalar codecs.
    with closing(sqlite3.connect(":memory:")) as db:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as source:
            source.backup(db)
        db.create_function("oeis_binding", 3, lambda raw, *_: raw)
        db.create_function("oeis_result", 3, lambda raw, *_: raw)
        previous = steps = 0

        def step():
            nonlocal steps
            steps += 1
            return 0

        for size in (16, 64, 256):
            db.executemany("""INSERT INTO audit_events
                SELECT ?,?,generation,?,representative,status,prefix,matched,block,
                       slot,binding,proof,selection,owner,profile,logical_bytes FROM audit_events WHERE ordinal=1""",
                           [(i, i.to_bytes(32), f"B{i}") for i in range(6+previous, 6+size)])
            last, steps = steps, 0
            db.set_progress_handler(step, 1)
            for first in range(6, 6+size, 8):
                assert len(db.execute(statement, (first, first+7)).fetchall()) == 8
            db.set_progress_handler(None, 0)
            assert not last or steps < 5*last
            previous = size


def test_stopped_installed_pairs_account_for_each_request(installed, tmp_path):
    from oeis_learn import consolidate
    from oeis_learn.run import Run
    from fixtures.drivers import next_page, drain_run

    original, clone = tmp_path/"source", tmp_path/"private"
    shutil.copytree(installed.path, original)
    with Run(installed.target, original, "cpu") as run:
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
        run.save()
        version = run.writer.version
    before = consolidate.study(original, installed.target)
    prepared = consolidate.study(original, installed.target, clone, before["digest"])
    assert prepared["operation"] == "prepared"
    from qualification_replay import verify_routes
    verify_routes(original, clone, prepared)
    with Run(installed.target, clone, "cpu") as live:
        assert live.writer.version == version
        assert live.archive.generation == prepared["generations"][0]["generation"]
        drain_run(live)
    assert consolidate.study(original, installed.target)["digest"] == before["digest"]
