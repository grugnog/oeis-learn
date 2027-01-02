"""Current publication requires ordered source evidence under every fuel policy."""

import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.drivers import advance_check, drain_checks, open_groups
from fixtures.catalog import CatalogEntry
from fixtures.publication import EXPENSIVE, IDENTITY, LONG, SHORT, evaluated
from oeis_learn import _native, attribution, evidence, matching, publication, qualification
from fixtures.publication import create_history
from oeis_learn.tested import TestedStore as Results

def group_for(root, tmp_path, entry, program=IDENTITY, assignment=(), *, policy="prefix-fuel/v1"):
    path = tmp_path / "projection"
    manifest = matching.project_catalog(root, path)
    receipt = matching.build_ranges(path, manifest)
    with matching.open_ranges(path, receipt) as mapping:
        index = _native.CatalogIndex(mapping, receipt["digest"])
    batch = matching.FittedBatch(index, manifest, rules=[], policy=policy)
    batch.register(run="receipts", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=1, solver="fixed", policy="test", rng_ref="rng",
                   structure=program, assignment=list(assignment))
    group, = open_groups(batch)
    return group, manifest


@pytest.mark.parametrize("escalating", [False, True])
def test_verify_coverage_before_credit_even_when_counts_match(catalog, tmp_path, escalating):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=escalating)
    result = checks[LONG]
    assert result["coverage"]["count"] == 40
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        source = result["coverage"]
        for forged in [
            {k: v for k, v in result.items() if k != "coverage"},
            dict(result, coverage=dict(source, count=30, visible_count=15), matched=30, executed=30,
                 held_out=15, weight=15 / 95),
            *[dict(result, coverage={**source, key: "sha256:" + "0" * 64})
              for key in ("chain", "context", "pair_digest")],
        ]:
            with pytest.raises(ValueError, match="coverage"):
                publisher.publish(publication.prepare(group, {LONG: forged}))
        assert not publisher.training().examples
        alternate, _ = evaluate(cursor=2, assignment=["80", "0"], escalating=escalating)
        with pytest.raises(ValueError, match="coverage"):
            publisher.publish(publication.prepare(alternate, checks))
        assert not publisher.training().examples


def test_shortened_prefix_with_unchanged_prompt_is_not_an_end(catalog, tmp_path):
    root = catalog({LONG: [(n, n) for n in range(80)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        valid = verifier.start(group, escalating=True).advance(80)["checks"][LONG]
        bad = dict(valid, matched=40, executed=40, held_out=20, weight=.2,
                   coverage=dict(valid["coverage"], count=40))
        with closing(_native.Store(":memory:")) as db:
            publisher = publication.Publisher(db, manifest)
            with pytest.raises(ValueError, match="coverage"):
                publisher.publish(publication.prepare(group, {LONG: bad}))
            assert publisher.generation == 0
        pending = verifier.start(group, escalating=True)
        assert pending.reused
        # Even a freshly checksummed cache entry must agree with the
        # independent native directory for this exact original.
        qualification.attest(group, LONG, bad)
        pending.reused[LONG] = bad
        with pytest.raises(ValueError, match="substituted ordered source coverage"):
            pending.advance(1)


@pytest.mark.parametrize("start,limits", [(0, [100, 101]), (19, [100, 400]), (20, [100, 399]),
                                            (20, [100, 400, 1600]), (20, [100, 1600])])
def test_retry_budget_must_be_a_versioned_allowed_sequence(catalog, tmp_path, start, limits):
    _, evaluate = evaluated(catalog, tmp_path)
    result = evaluate(escalating=True)[1][LONG]
    attempts = [[n, "fuel_exhausted"] for n in limits[:-1]] + [[limits[-1], "value"]]
    forged = dict(result, retries=[dict(start=start, end=start + 1, attempts=attempts)])
    with pytest.raises(ValueError, match="retry"):
        evidence._coverage(forged, LONG, result["coverage"]["revision"], 20, 100)


def test_sibling_tiers_and_resumed_ordinal_have_independent_retry_receipts(catalog, tmp_path):
    # LONG reaches the shared index first and can afford one extra tier.
    root = catalog({entry: [(n, n) for n in positions] + [(200000, 200000)]
                    for entry, positions in ((LONG, range(1000)), (SHORT, range(2000, 2022)))})
    group, manifest = group_for(root, tmp_path, LONG, EXPENSIVE, ["1002"])
    assert group.advance(50)["complete"]
    options = dict(escalating=True, release_completed=True)
    checks = group.work.check(str(root), manifest["revision"], [LONG, SHORT], **options)
    delta = json.loads(checks.advance(1100))
    assert delta["checks"][LONG]["eligible"]
    assert delta["checks"][SHORT]["first_unresolved"] == 22
    failures = [[16000000, "fuel_exhausted"], [64000000, "fuel_exhausted"]]
    assert delta["retries"][SHORT] == [dict(start=22, end=23, attempts=failures)]
    saved = delta["suspended"][SHORT]
    resumed = group.work.check(str(root), manifest["revision"], [SHORT],
                               checkpoint=saved, allowance=1, **options)
    final = json.loads(resumed.advance(1))
    assert final["new_calls"] == 1
    assert final["checks"][SHORT]["eligible"]
    assert final["retries"][SHORT] == [dict(start=22, end=23, attempts=[*failures, [256000000, "value"]])]


def test_visible_answer_is_still_pinned_after_resuming_a_sparse_probe(catalog, tmp_path):
    root = catalog({LONG: [(n, n) for n in range(60)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    args = str(root), manifest["revision"], [LONG]
    verifier = group.work.check(*args, release_completed=True)
    verifier.probe(LONG, 7)
    assert json.loads(verifier.advance(1))["speculative_calls"] == 0
    resumed = group.work.check(*args, checkpoint=verifier.checkpoint(), release_completed=True)
    assert json.loads(resumed.advance(60))["checks"][LONG]["eligible"]
    assert json.loads(group.work.stats())["pinned"] == 20


@pytest.mark.parametrize("remove", [False, True])
def test_stale_source_resumes_at_gap_without_holding_sibling(catalog, tmp_path, remove):
    root = catalog({SHORT: [(n, n) for n in range(24)], LONG: [(n, n) for n in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    args = str(root), manifest["revision"], [SHORT, LONG]
    verifier = group.work.check(*args, release_completed=True)
    verifier.advance(13)
    checkpoint = verifier.checkpoint()
    replace = next(p for p in (root / "git-bfiles").iterdir() if len(p.read_bytes().splitlines()) == 24)
    original = replace.read_bytes()
    if remove:
        replace.unlink()
    else:
        replace.write_bytes(b"0 0\n")
    resumed = group.work.check(*args, checkpoint=checkpoint, release_completed=True)
    delta = json.loads(resumed.advance(50))
    assert delta["checks"][LONG]["eligible"]
    assert delta["checks"][SHORT]["first_unresolved"] == 13
    assert delta["checks"][SHORT]["stop_reason"] == ("source_unavailable" if remove else "source_conflict")
    replace.write_bytes(original)
    restored = group.work.check(str(root), manifest["revision"], [SHORT],
                                checkpoint=delta["suspended"][SHORT], release_completed=True)
    last = json.loads(restored.advance(11))
    assert last["positions"] == 11 and last["checks"][SHORT]["eligible"]


def test_sparse_hole_and_two_disproofs_survive_publication(catalog, tmp_path):
    rows = [(n, -n if i in (31, 72) else n) for i, n in enumerate(range(-20, 151, 2))]
    root = catalog({LONG: CatalogEntry(rows, offset=0)})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store, closing(_native.Store(":memory:")) as db:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        cursor = verifier.start(group, escalating=True, probes=[(LONG, 72)], exclusive=True)
        delta = cursor.advance(1)
        assert delta["pending"] == {LONG: 0} and not delta["checks"]
        saved = cursor.pending.checkpoint()
        resumed = verifier.start(group, escalating=True, checkpoint=saved, exclusive=True)
        answer = resumed.advance(100)
        assert not verifier.stale(answer["stamps"])
        publisher = publication.Publisher(db, manifest)
        ids = publisher.publish(publication.prepare(group, answer["checks"]))
        result = publisher.verdict(ids[LONG])["check"]
        assert result["matched"] == 31 and result["first_failure"]["ordinal"] == 31
        sample, = result["sparse"]
        assert not sample["matched"] and (sample["ordinal"], sample["index"]) == (72, "124")
        assert not result["eligible"] and not publisher.training().examples
        next((root / "git-bfiles").iterdir()).unlink()
        assert verifier.stale(answer["stamps"]) == {LONG}


def test_comparison_qualification_and_extension_share_one_execution_per_budget(catalog, tmp_path):
    """Restart with no in-memory sets, no reusable verdicts and a different owner."""
    from oeis_learn import rewrite

    left = [(i, i) for i in range(-4, 26)]
    right = [(i, i) for i in range(-4, 48) if i not in (4, 6, 12, 36)]
    root = catalog({SHORT: left, LONG: right})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain',?) WHERE aid=?", ("infinite", LONG))
    path = tmp_path / "prompts"
    snapshot = matching.project_catalog(root, path)
    receipt = matching.build_ranges(path, snapshot)
    reader = _native.CatalogReader(str(root))
    source = "(program (return (add $index (int 0))))"
    schedule = str(tmp_path / "executions.sqlite")
    indices = {str(i) for i, _ in left + right}

    def open_slice(work_id):
        with matching.open_ranges(path, receipt) as mapping:
            index = _native.CatalogIndex(mapping, receipt["digest"], cache_entries=0)
        batch = matching.FittedBatch(index, snapshot, rules=["add-zero"], policy="prefix-fuel/v1")
        batch.register(run="guard", cursor=1, entry=SHORT, origin=attribution.origin("model"),
                       model_version=1, solver="fast", policy="fixed", rng_ref="rng",
                       structure=source, assignment=[])
        group, = open_groups(batch)
        group.work.share(schedule, work_id)
        return group

    group = open_slice("initial")
    delta = group.advance(100)
    assert delta["complete"] and delta["survivors"] == [SHORT, LONG]
    pair = rewrite.advance_comparison(reader, group, delta, None, 27)
    assert pair["checkpoint"] and not pair["complete"]
    calls = json.loads(group.work.stats())
    del group
    group = open_slice("initial")
    assert group.advance(100)["new_calls"] == 0
    final = rewrite.advance_comparison(reader, group, delta, pair["checkpoint"], 200)
    assert final["accepted"] and len(final["comparisons"]) == 2
    with closing(Results(tmp_path / "cold-cache")) as cache:
        verifier = qualification.OriginalVerifier(root, snapshot, cache)
        result = verifier.start(group, escalating=True, exclusive=True).advance(150)
        assert all(check["eligible"] for check in result["checks"].values())
        assert result["new_calls"] == 0
        observations = qualification.observe_extensions(cache, group, result["checks"])
        assert observations == dict(extension_calls=1, extension_reused=1, extension_failures=0)
        assert result["checks"][SHORT]["extension_observation"]["prediction"]["value"] == "26"
    later = json.loads(group.work.stats())
    assert calls["calls"] + calls["comparison_calls"] + later["calls"] + later["comparison_calls"] == 2 * len(indices)
    del group
    group = open_slice("different")
    assert group.advance(100)["new_calls"] == 0
    with closing(Results(tmp_path / "fresh-cache")) as cache:
        verifier = qualification.OriginalVerifier(root, snapshot, cache)
        result = verifier.start(group, escalating=True, exclusive=True).advance(150)
        assert result["new_calls"] == 0
        assert qualification.observe_extensions(cache, group, result["checks"])["extension_calls"] == 0


def test_raised_visible_fuel_advances_with_a_one_call_slice(catalog, tmp_path):
    root = catalog({LONG: [(50000 + i, 50000 + i) for i in range(4)]})
    group, manifest = group_for(root, tmp_path, LONG, EXPENSIVE, ["1002"])
    initial = group.advance(10)
    assert not initial["complete"] and initial["new_calls"] == 2
    with pytest.raises(ValueError):
        group.work.allowance(4)
    group.work.allowance(1)
    first = group.advance(1)
    assert first["new_calls"] == 1 and not first["complete"]
    repaired = group.advance(1)
    assert repaired["complete"]
    assert repaired["origins"][LONG] == initial["origins"][LONG]
    assert repaired["origins"][LONG]["outcomes"] == ["fuel_exhausted"] * 2
    # An inherited request predating base-only feedback retains its exact
    # scoring semantics on the same repaired inputs.
    group.work.allowance(1, legacy_origin=True)
    prior = group.advance(1)
    assert prior["origins"][LONG]["outcomes"] == ["value"] * 2
    group.work.allowance(1)
    with closing(Results(tmp_path / "cache")) as cache:
        verifier = qualification.OriginalVerifier(root, manifest, cache)
        cursor = verifier.start(group, escalating=True, exclusive=True, allowance=1)
        while True:
            delta = cursor.advance(1)
            assert delta["new_calls"] <= 1
            if delta["checks"]:
                break
        check = delta["checks"][LONG]
        assert check["matched"] == 4 and check["allowance"] == 1
        assert check["retries"] == [dict(start=0, end=4, attempts=[[16000000, "fuel_exhausted"],
                                                                  [64000000, "value"]])]


def test_worker_replays_a_later_sparse_disproof_after_save(catalog, tmp_path):
    from oeis_learn import state
    from fixtures.drivers import FittedReplay

    rows = [(n, -n if i in (31, 72) else n) for i, n in enumerate(range(-20, 151, 2))]
    root = catalog({LONG: CatalogEntry(rows, offset=0)})
    save = tmp_path / "live"
    fit = dict(run="probe", cursor=1, entry=LONG, solver="fast", model_version=1,
               policy="fit", origin=attribution.origin("model"), rng_ref="seed/2",
               structure=IDENTITY, assignment=[])
    with FittedReplay(root, save, slice_limit=7, rules=[]) as replay:
        assert replay.enqueue([fit], probes=[(LONG, 72)]) == 1
        while not replay.stats()["positions"]:
            assert advance_check(replay)
        assert replay.stats()["checked"] == 0
        replay.save({})
    with FittedReplay(root, save, slice_limit=7, rules=[], restore=True) as replay:
        drain_checks(replay)
        assert not replay.publisher.training().entry_ids
        assert replay.stats()["sparse"] == 1
        assert replay.enqueue([dict(fit, cursor=2)], probes=[(LONG, 65)]) == 1
        drain_checks(replay)
        replay.save({})
    report, = state.replay(root, save, LONG, generation=2)
    assert report["outcome"] == "pass"
    assert report["ordinals"] == [0, 32]
    assert report["recorded"]["matched"] == 31
    assert report["recorded"]["first_failure"]["ordinal"] == 31
    later, = report["recorded"]["sparse"]
    assert not later["matched"] and later["ordinal"] == 72 and later["index"] == "124"
    supplement, = report["supplements"]
    assert supplement["sparse"][0]["ordinal"] == 65 and supplement["matched"] == 31


def test_preempted_retry_reopens_without_the_previous_owner(catalog, tmp_path):
    root = catalog({LONG: [(i, i) for i in range(40)] + [(200000, 200000)]})
    group, manifest = group_for(root, tmp_path, LONG, EXPENSIVE, ["1002"])
    assert group.advance(20)["complete"]
    options = dict(allowance=1, escalating=True, release_completed=True)
    args = str(root), manifest["revision"], [LONG]
    index = group.index
    current = group.work.check(*args, **options)
    assert json.loads(current.advance(40))["pending"] == {LONG: 40}
    del group
    for fuel in (16000000, 64000000):
        partial = json.loads(current.advance(1))
        assert partial["new_calls"] == 1 and partial["pending"] == {LONG: 40}
        assert partial["observations"] == {f"tier_{fuel}": 1}
        saved = current.checkpoint()
        del current
        worker = index.start(EXPENSIVE, ["1002"], _native.frozen_package(EXPENSIVE, ["1002"]), [LONG])
        assert json.loads(worker.advance(20))["complete"]
        current = worker.check(*args, checkpoint=saved, **options)
        del worker
    final = json.loads(current.advance(1))
    assert final["new_calls"] == 1 and final["checks"][LONG]["eligible"]
    assert final["observations"] == {"tier_256000000": 1}
    assert final["retries"][LONG] == [dict(start=40, end=41, attempts=[
        [16000000, "fuel_exhausted"], [64000000, "fuel_exhausted"], [256000000, "value"]])]


def test_transient_sparse_outcome_cannot_settle_or_withdraw_a_discovery(catalog, tmp_path):
    from oeis_learn.tested import RecipientResults

    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store, closing(_native.Store(":memory:")) as db:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        publisher = publication.Publisher(db, manifest)
        prior = verifier.start(group, escalating=True).advance(40)["checks"]
        ids = publisher.publish(publication.prepare(group, prior))

        def interrupted(sample):
            return dict(sample, actual=None, error="worker_failure", matched=False)

        checking = verifier.start(group, escalating=True, probes=[(LONG, 32)])
        first = checking.advance(1)
        sample, = first["sparse"][LONG]
        bad = dict(prior[LONG], sparse=[interrupted(sample)])
        qualification.attest(group, LONG, bad)
        assert not RecipientResults._settled(bad)
        key = checking.resolved._pending[LONG]
        store.reject("recipient", key, prior[LONG])
        store.put("recipient", key, bad)
        assert store.get("recipient", key) == bad
        assert verifier.start(group, escalating=True).resolved.missing == [LONG]
        assert store.get("recipient", key) is None
        with pytest.raises(ValueError, match="sparse"):
            evidence._sparse(bad, 40)
        with pytest.raises(ValueError, match="inconsistent ordered source coverage"):
            publisher.publish(publication.prepare(group, {LONG: bad}))

        # A pre-fix sealed cursor can contain a transient outcome. Reopen the
        # requested probe under the exact binding without retaining its failure.
        _, state = json.loads(checking.pending.checkpoint())
        state["pending"][LONG]["sparse"] = [interrupted(sample)]
        raw = json.dumps(state, separators=(",", ":")).encode()
        digest = evidence.receipt_key("recipient-check/v1", group.work.identity, raw)
        reopened = verifier.start(group, escalating=True, checkpoint=json.dumps([digest, state]))
        delta = reopened.advance(1)
        assert delta["sparse"][LONG] == [sample] and delta["observations"] == {"sparse": 1}
        clean = reopened.advance(40)
        assert clean["observations"] == {}
        assert publisher.publish(publication.prepare(group, clean["checks"])) == ids
        assert not db.execute("SELECT 1 FROM verdict_conflicts").fetchone()
        assert publisher.training().entry_ids == [LONG]


def test_more_allowance_and_probes_preserve_one_immutable_verdict(catalog, tmp_path):
    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store, closing(_native.Store(":memory:")) as db:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        publisher = publication.Publisher(db, manifest)

        def checked(allowance=0, probes=()):
            answer = verifier.start(group, escalating=True, allowance=allowance, probes=probes).advance(80)
            qualification.observe_extensions(store, group, answer["checks"])
            return publication.prepare(group, answer["checks"])

        original = checked()
        ids = publisher.publish(original)
        first = publisher.verdict(ids[LONG])
        before = publisher.verify()
        assert publisher.publish(checked(allowance=1)) == ids
        assert publisher.verify() == before
        extra = checked(allowance=1, probes=[(LONG, 32)])
        assert publisher.publish(extra) == ids
        after = publisher.verify()
        assert before["evidence"] != after["evidence"]
        assert {**before, "evidence": after["evidence"]} == after
        assert publisher.publish(original) == publisher.publish(extra) == ids
        assert publisher.verify() == after
        latest = publisher.verdict(ids[LONG])
        assert first["check"] == latest["check"] and first["digest"] == latest["digest"]
        assert latest["supplements"] == [qualification.validation_only(extra["checks"][LONG])]
        assert not latest["conflicts"]
        assert publisher.training().entry_ids == [LONG]
        assert qualification.read_extension(db, ids[LONG]) == dict(index="40", value="40")
        db.execute("UPDATE verdict_supplements SET result=json_set(result,'$.matched',39)")
        with pytest.raises(ValueError):
            publisher.verdict(ids[LONG])


def test_execution_page_pressure_keeps_live_owners_and_repairs_only_damage(catalog, tmp_path):
    import subprocess
    import sys
    from oeis_learn.evaluation import EvaluationWorker

    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    del group
    receipt = matching.build_ranges(tmp_path / "projection", manifest)
    with matching.open_ranges(tmp_path / "projection", receipt) as mapping:
        worker = EvaluationWorker(root, manifest, mapping, receipt["digest"], tmp_path / "cache.sqlite")
    assert worker.live(["unknown"]) == []
    # Use a separate file for fault injection so Python never opens the
    # worker's persistent connection with a second SQLite implementation.
    pages = tmp_path / "shared.sqlite"
    current = tmp_path / "current.sqlite"
    data = ["-101", "-1", "0", "99", "100", "1048577"]
    parked = [f"active-{n}" for n in range(260)]
    with closing(sqlite3.connect(current)) as db:
        db.execute("CREATE TABLE work_items(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO work_items VALUES(?)", [(key,) for key in ["parked", *parked]])
        db.commit()
    sizes = []
    ceiling = 128 << 20

    def active(candidates):
        # The publication reader and Python callback cannot run while holding
        # a SQLite writer reservation on the execution store.
        subprocess.run([sys.executable, "-c",
            "import sqlite3,sys\ndb=sqlite3.connect(sys.argv[1], timeout=.1)\ndb.execute('BEGIN IMMEDIATE')",
            str(pages)], check=True, timeout=5)
        sizes.append(len(candidates))
        return worker.live(candidates)

    def predict(program, work):
        owner = worker.index.start(program, [], _native.frozen_package(program, []), [LONG])
        owner.share(_native.ExecutionPages(str(pages), ceiling), work, active)
        return json.loads(owner.predict(data))

    with closing(worker):
        constant, other = "(program (return (int 0)))", "(program (return (int 1)))"
        assert all(called for _, called in predict(IDENTITY, "parked"))
        assert all(called for _, called in predict(constant, "finished"))
        with closing(sqlite3.connect(pages)) as db:
            # An expired link in the first batch shares a program still
            # in use. The evictable program is in the next batch.
            identity, = db.execute("SELECT id FROM owners WHERE work='parked'").fetchone()
            db.executemany("INSERT INTO owners VALUES(?,?)", [(identity, key) for key in parked])
            db.execute("INSERT INTO owners VALUES(?,?)", (identity, "abandoned"))
            db.commit()
            ceiling, = db.execute("SELECT bytes FROM usage").fetchone()
        assert all(called for _, called in predict(other, "new"))
        with closing(sqlite3.connect(pages)) as db:
            assert db.execute("SELECT bytes FROM usage").fetchone()[0] <= ceiling
            remaining = {work for work, in db.execute("SELECT work FROM owners")}
            assert remaining == {"parked", "new", *parked}
            assert sizes == [256, 7]
        loaded = predict(IDENTITY, "parked")
        assert [answer["value"] for answer, _ in loaded] == data
        assert not any(called for _, called in loaded)
        with closing(sqlite3.connect(pages)) as db:
            assert db.execute("UPDATE pages SET seal='invalid' WHERE id=? AND bucket='1'", (identity,)).rowcount == 1
            db.commit()
        repaired = predict(IDENTITY, "parked")
        assert [answer["value"] for answer, _ in repaired] == data
        assert [answer["index"] for answer, called in repaired if called] == ["100"]
        assert not any(called for _, called in predict(IDENTITY, "parked"))


def test_concurrent_execution_pages_share_guest_calls_and_warm_reads_need_no_writer(catalog, tmp_path):
    import fcntl
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, _ = group_for(root, tmp_path, LONG)
    index = group.index
    stripe = _native.identity_digest(group.work.identity)[:2]
    del group
    path = tmp_path / "executions.sqlite"
    start = Barrier(3)

    def predict(offset, cold):
        store = _native.ExecutionPages(str(path))
        owner = index.start(IDENTITY, [], _native.frozen_package(IDENTITY, []), [LONG])
        owner.share(store, str(offset))
        if cold:
            start.wait(timeout=10)
        return json.loads(owner.predict([str(i) for i in range(offset, offset + 20)]))

    with ThreadPoolExecutor(max_workers=3) as pool:
        with path.with_suffix(f".{stripe}.lock").open("ab") as legacy:
            fcntl.flock(legacy, fcntl.LOCK_EX)
            cold = [pool.submit(predict, i, True) for i in (0, 10, 20)]
            assert sum(called for f in cold for _, called in f.result(timeout=10)) == 40
        with closing(sqlite3.connect(path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            answers = pool.submit(predict, 10, False).result(timeout=5)
            assert [a["value"] for a, _ in answers] == list(map(str, range(10, 30)))
            assert not any(called for _, called in answers)


def test_live_pages_spill_and_survive_the_same_budget_restart(catalog, tmp_path):
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

    root = catalog({LONG: [(i, i) for i in range(300)]})
    state = tmp_path / "archive"
    proposal = dict(run="pressure", cursor=1, entry=LONG, solver="fast", model_version=1,
                    policy="fit", origin=attribution.origin("model"), rng_ref="seed",
                    structure=IDENTITY, assignment=[])
    options = dict(rules=[], slice_limit=25, execution_bytes=5000)
    with FittedReplay(root, state, **options) as run:
        run.enqueue([proposal])
        while run.stats()["execution_bytes"] <= options["execution_bytes"]:
            assert advance_check(run)
        work, = run.db.execute("SELECT id FROM work_items").fetchone()
        saved = run.ledger.get(work)
        assert saved.cursor > 1 and unpack(saved.results[1])["remaining"] == 1
        assert not run.defer_intake(1, 2, fitting=1)
        assert run.defer_intake(2, 2, fitting=1)
        assert not run.defer_intake(2, 2)  # A long continuation alone leaves room for one fresh page.
        assert not run.publisher.training().entry_ids
        run.save({})
    with FittedReplay(root, state, restore=True, **options) as run:
        assert run.ledger.get(work).results == saved.results
        run.enqueue([dict(proposal, cursor=n, structure="(program (return (param.get p0)))",
                          assignment=[str(n)]) for n in range(2, 10)])
        drain_checks(run)
        counts = run.stats()
        assert counts["programs"] == 9 and not counts["pending"]
        assert not counts["pressure_events"] and counts["reclaimed_bytes"] > 0
        assert counts["guest_calls"] == 300 + 8 * 20
        assert run.publisher.training().entry_ids == [LONG]


def test_worker_cache_authenticates_hot_entries_and_bounds_residence(catalog, tmp_path):
    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, _ = group_for(root, tmp_path, LONG)
    store = _native.ExecutionPages(str(tmp_path / "shared.sqlite"), 5000, resident_bytes=24000)
    group.work.share(store, "active")
    indices = list(map(str, range(20)))
    def predict():
        return json.loads(group.work.predict(indices))
    assert all(call for _, call in predict())
    assert not any(call for _, call in predict())
    assert store.take_counters()["resident_hits"] > 0
    # Keep the second SQLite implementation out of the worker process.
    import subprocess
    import sys
    subprocess.run([sys.executable, "-c",
        "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute(\"UPDATE pages SET data=x'0102'\"); db.commit()",
        str(tmp_path / "shared.sqlite")], check=True, timeout=10)
    assert all(call for _, call in predict())
    for i in range(1, 10):
        indices = list(map(str, range(100*i, 100*i + 20)))
        predict()
    assert 0 < store.resident_bytes() <= 24000


def test_trainer_resume_rebuilds_damaged_execution_bucket_and_keeps_neighbor(catalog, tmp_path):
    from oeis_learn.run import Run

    root = catalog({LONG: [(i, i) for i in range(40)]})
    state = tmp_path / "train"
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)

    def arrivals(start):
        return [dict(run="repair", cursor=start + n, entry=LONG, solver="fast", model_version=1,
                     policy="fit", origin=attribution.origin("model"), rng_ref="seed",
                     structure=program, assignment=[])
                for n, program in enumerate((IDENTITY, "(program (return (int 1)))"))]

    with closing(Run(root, state, "cpu", seed=21, **options)) as trainer:
        archive = trainer.archive
        # Force worker visits. Reusing a complete screen would leave both
        # execution buckets untouched, including the deliberately bad one.
        archive.share_screens = False
        archive.enqueue(arrivals(1))
        drain_checks(archive)
        archive.refresh()
        assert archive.entry_ids == [LONG]
        initial = archive.stats()["guest_calls"]
        archive.enqueue(arrivals(3))
        trainer.save()

    pages = state / "executions.sqlite"
    identity = _native.identity_digest(_native.binding_identity(
        IDENTITY, [], _native.frozen_package(IDENTITY, []), _native.guest_bytes()))
    with closing(sqlite3.connect(pages)) as db:
        damaged, = db.execute("SELECT data FROM pages WHERE id=? AND bucket=''", (identity,)).fetchone()
        rows = json.loads(damaged)
        rows[0][1]["value"] = "999"
        db.execute("UPDATE pages SET data=?,seal='bad' WHERE id=? AND bucket=''",
                   (json.dumps(rows).encode(), identity))
        db.commit()
    for _ in range(2):
        with closing(Run(root, state, "cpu", **options)) as trainer:
            archive = trainer.archive
            drain_checks(archive)
            archive.refresh()
            assert archive.entry_ids == [LONG] and archive.publisher.generation == 1
            assert archive.stats()["guest_calls"] == initial + 20
            assert archive.db.execute("SELECT count(*) FROM recipient_verdicts").fetchone() == (1,)
            assert archive.db.execute("SELECT repeats FROM discovery_totals").fetchone() == (1,)
            trainer.save()
        with closing(sqlite3.connect(pages)) as db:
            data, = db.execute("SELECT data FROM pages WHERE id=? AND bucket=''", (identity,)).fetchone()
            assert all(item["index"] == item["value"] for _, item in json.loads(data))


def test_ordinary_check_cannot_claim_automatic_prefix_retry(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=False)
    fuel = group.binding["executable"]["rules"]["fuel"]
    retry = dict(start=20, end=21, attempts=[[fuel, "fuel_exhausted"], [4 * fuel, "value"]])
    altered = dict(checks[LONG], retries=[retry])
    qualification.attest(group, LONG, altered)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        with pytest.raises(ValueError, match="inconsistent execution retry range"):
            publisher.publish(publication.prepare(group, {LONG: altered}))
        assert not publisher.training().examples


def test_live_recipient_windows_keep_only_visible_answers_while_layout_stalls(catalog, tmp_path, monkeypatch):
    """A stalled prompt cannot force the other 130 recipients' answers into every successor."""
    from oeis_learn import native_workers
    from oeis_learn.evaluation import unpack
    from fixtures.drivers import FittedReplay

    pairs = tuple((i, i) for i in range(384))
    entries = [f"A{i:06}" for i in range(1, 131)]
    root = catalog({**dict.fromkeys(entries, pairs), "A000131": [(i, i) for i in range(50000, 50004)]})
    fit = dict(run="window", cursor=1, entry=entries[0], solver="fast", model_version=1,
               policy="fit", origin=attribution.origin("model"), rng_ref="seed/2",
               structure=EXPENSIVE, assignment=["1002"])
    sizes, owners, spills = [], set(), []
    start = qualification.OriginalVerifier.start

    def window(verifier, group, **options):
        assert options["exclusive"] and len(group.recipients) <= 64
        if not options["checkpoint"]:
            sizes.append(len(group.recipients))
        return start(verifier, group, **options)

    def step(session):
        lease = session.claim()
        if lease is None:
            return False
        job = session.job(lease)
        reply = session.worker.advance(lease, staging=job["staging"])
        if reply is None:
            spills.append(job["staging"].stat().st_size)
        session.complete(job, reply, None)
        assert not job["staging"].exists()
        assert session.ledger.stats()["bytes"] <= session.ledger.max_bytes
        current = session.ledger.get(lease.work_id)
        progress = unpack(current.results[1])
        if "visible" in progress:
            owners.add(progress["owner"])
        return True

    monkeypatch.setattr(qualification.OriginalVerifier, "start", window)
    monkeypatch.setattr(native_workers, "MAX", 32 << 10)
    limits = dict(rules=[], max_bytes=64 << 10, slice_limit=47)
    state = tmp_path / "state"
    with FittedReplay(root, state, **limits) as session:
        session.enqueue([fit])
        for _ in range(5):
            assert step(session)
        assert sizes == [64] and not session.publisher.training().entry_ids
        session.save({})
    with FittedReplay(root, state, **limits, restore=True) as session:
        for _ in range(40):
            if not step(session):
                break
        assert sizes == [64, 64, 2] and len(owners) == 1 and spills
        stats = session.stats()
        assert stats["parked"] == stats["pending_layouts"] == 1
        assert stats["checked"] == len(entries)
        assert stats["pairs"] == len(entries) * len(pairs)
        assert len(pairs) < stats["guest_calls"] <= len(pairs) + 2
        assert session.publisher.training().entry_ids == entries


@pytest.mark.parametrize("remove", [False, True])
def test_source_moves_at_cache_write_keeps_last_safe_cursor_and_sibling(catalog, tmp_path, monkeypatch, remove):
    root = catalog({SHORT: [(n, n) for n in range(24)], LONG: [(n, n) for n in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    path = next(p for p in (root / "git-bfiles").iterdir() if len(p.read_bytes().splitlines()) == 24)
    original = path.read_bytes()
    with closing(Results(tmp_path / "verified")) as store:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        checking = verifier.start(group)
        first = checking.advance(13)
        assert first["pending"][SHORT] == 13
        put = store.put

        def change_after_put(kind, key, value):
            put(kind, key, value)
            if kind == "recipient" and value["matched"] == 24:
                if remove:
                    path.unlink()
                else:
                    path.write_bytes(b"0 0\n")

        with monkeypatch.context() as patch:
            patch.setattr(store, "put", change_after_put)
            result = checking.advance(40)
        assert result["checks"][LONG]["eligible"] and set(result["stamps"]) == {LONG}
        got = result["checks"][SHORT]
        assert got["first_unresolved"] == 13 and not got["eligible"]
        assert got["stop_reason"] == ("source_unavailable" if remove else "source_conflict")
        path.write_bytes(original)
        group.recipients = (SHORT,)
        resume = verifier.start(group, checkpoint=result["suspended"][SHORT])
        repaired = resume.advance(11)
        assert repaired["checks"][SHORT]["eligible"] and repaired["positions"] == 11


@pytest.mark.parametrize("fault", ["length", "key", "origin", "future_origin", "weight", "transition", "gap",
                                   "aggregate", "underdrawn", "rounded", "marker"])
def test_step_history_binds_order_origin_and_usage_after_withdrawal(catalog, tmp_path, fault):
    from random import Random
    from oeis_learn import training_snapshot

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(str(tmp_path / "live"))) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        publisher.publish(publication.prepare(*evaluate(2)))
        view = publisher.training()
        for version in range(3):
            sampled, rows = view.sample_batch(Random(version), (2, 2), version)
            assert view.apply(sampled, version, lambda: None)
            with pytest.raises(ValueError, match="consumed"):
                view.apply(sampled, version, lambda: pytest.fail("duplicate completion"))
        publisher.publish(withdraw=[ids[SHORT]])
        marker = training_snapshot.step_coverage(db)
        assert (marker["first"], marker["last"], marker["uses"], marker["supports"]) == (1, 3, 12, 2)
        training_snapshot.verify_steps(db, {"step_history": marker})
        step = training_snapshot.learning_step(db, 3)
        assert step["draws"] == [2, 2] and (step["consumed"], step["produced"]) == (2, 3)
        assert [support["verdict"] for support in step["supports"]] == [ids[entry] for entry, _ in rows]
        assert [support["weight"] for support in step["supports"]] == [row[-1] for _, row in rows]
        if fault == "rounded":
            # A floating-point sum rounds 2**53 + 1 to 2**53.
            db.execute("UPDATE learning_state SET sampled=9007199254740992")
        db.execute({
            "underdrawn": "UPDATE learning_use SET sampled=sampled+CASE WHEN verdict="
                          "(SELECT min(verdict) FROM learning_use) THEN 1 ELSE -1 END",
            "rounded": "UPDATE learning_use SET sampled=CASE WHEN verdict="
                       "(SELECT min(verdict) FROM learning_use) THEN 9007199254740987 ELSE 6 END",
            "length": "UPDATE learning_steps SET draws=x'ff' WHERE step=2",
            "key": "UPDATE learning_steps SET refs=zeroblob(32) WHERE step=2",
            "origin": "UPDATE learning_supports SET proposal=(SELECT id FROM fitted_proposals ORDER BY rowid DESC LIMIT 1)",
            "future_origin": "UPDATE origin_summary SET generation=(SELECT max(generation)+1 FROM learning_steps)",
            "weight": "UPDATE learning_supports SET weight=1",
            "transition": "UPDATE learning_steps SET consumed=5 WHERE step=2",
            "gap": "DELETE FROM learning_steps WHERE step=2",
            "aggregate": "UPDATE learning_use SET used=used-1",
            "marker": "DELETE FROM learning_coverage",
        }[fault])
        with pytest.raises(ValueError, match="history"):
            training_snapshot.verify_steps(db, {"step_history": marker})


def test_step_history_checks_reattestation_for_each_recipient(catalog, tmp_path):
    from random import Random
    from oeis_learn import training_snapshot

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        view = publisher.training()
        sampled, _ = view.sample_batch(Random(0), (2, 2), 0)
        assert view.apply(sampled, 0, lambda: None)
        marker = training_snapshot.step_coverage(db)
        step = training_snapshot.learning_step(db, 1)

        # A shared proposal needs a separate link for each re-attested recipient.
        create_history(db)
        db.execute("UPDATE origin_summary SET solver='reattest'")
        db.execute("INSERT INTO attested_links(verdict,proposal) SELECT verdict,proposal FROM learning_supports")
        assert training_snapshot.step_coverage(db) == marker
        assert training_snapshot.learning_step(db, 1) == step
        db.execute("DELETE FROM attested_links WHERE verdict=?", (ids[SHORT],))
        with pytest.raises(ValueError, match="history"):
            training_snapshot.step_coverage(db)
        with pytest.raises(ValueError, match="history"):
            training_snapshot.learning_step(db, 1)


def test_sparse_grants_cannot_be_forged_by_resealing_the_page(catalog, tmp_path):
    import copy

    root = catalog({LONG: [(i, i) for i in range(1200)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        opts = dict(escalating=True, direct=True)
        pending = verifier.start(group, **opts)
        delta = pending.advance(1000, target_ns=1)
        assert 0 < delta["pending"][LONG] < 1000
        saved = pending.previous
        resumed = verifier.start(group, checkpoint=saved, **opts)
        check = resumed.advance(1200)["checks"][LONG]
        assert check["grants"][-1]["attempts"] == [[256_000_000, "value"]]
        assert not check["retries"]
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, manifest)
        for mutate in (lambda runs: runs.pop(1),
                       lambda runs: runs[-1].update(end=1199),
                       lambda runs: runs[1]["grants"][0].update(limit=16_000_000),
                       lambda runs: runs[-1]["attempts"][0].__setitem__(0, 128_000_000),
                       lambda runs: runs[-1]["attempts"].insert(0, [16_000_000, "fuel_exhausted"]),
                       lambda runs: runs[1]["attempts"][0].__setitem__(1, "fuel_exhausted")):
            forged = copy.deepcopy(check)
            mutate(forged["grants"])
            qualification.attest(group, LONG, forged)
            with pytest.raises(ValueError, match="grant|attempt"):
                publisher.publish(publication.prepare(group, {LONG: forged}))
            with pytest.raises(ValueError, match="grant|attempt"):
                evidence._coverage(forged, LONG, manifest["revision"], 20, 16_000_000)
        assert publisher.generation == 0
        publisher.publish(publication.prepare(group, {LONG: check}))
        assert publisher.training().entry_ids == [LONG]


@pytest.mark.parametrize("staircase", [False, True])
def test_deliberate_upgrade_preserves_actual_attempts_at_the_gap(catalog, tmp_path, staircase):
    root = catalog({LONG: [(i, i) for i in range(1000)] + [(800_000, 800_000)]})
    group, manifest = group_for(root, tmp_path, LONG, EXPENSIVE, ["1002"])
    assert group.advance(20)["complete"]
    args = str(root), manifest["revision"], [LONG]
    old = group.work.check(*args, escalating=True, release_completed=True,
                           grant_policy=None if staircase else "prefix-fuel/v1")
    progress = json.loads(old.advance(1010))
    assert progress["checks"][LONG]["first_unresolved"] == 1000
    saved = progress["suspended"][LONG]
    index = group.index
    del group, old
    worker = index.start(EXPENSIVE, ["1002"], _native.frozen_package(EXPENSIVE, ["1002"]), [LONG])
    assert json.loads(worker.advance(20))["complete"]
    options = dict(escalating=True, checkpoint=saved, release_completed=True)
    # A parked v1 gap is still exhausted on reopening with identical rights.
    again = worker.check(*args, **options, grant_policy=None if staircase else "prefix-fuel/v1")
    assert json.loads(again.advance(1))["new_calls"] == 0
    new = worker.check(*args, **options, grant_policy="prefix-fuel/v2", priority={LONG: (0, False, 13)})
    final = json.loads(new.advance(1))
    assert final["new_calls"] == 1 and final["checks"][LONG]["eligible"]
    if staircase:
        assert final["inherited"][LONG] == 1000
    row = final["grants"][LONG][-1]
    assert row["start"] == 1000 and row["end"] == 1001
    assert row["grants"][-1]["priority"] == [0, False, 13]
    assert row["attempts"] == ([[16_000_000, "fuel_exhausted"], [64_000_000, "fuel_exhausted"]]
                                if staircase else []) + [[256_000_000, "fuel_exhausted"], [1_024_000_000, "value"]]


def test_authorized_input_keeps_a_priority_grant_across_support_changes(catalog, tmp_path):
    rows = [(i, i) for i in range(1000)] + [(i, i) for i in range(3_000_000, 3_000_300)]
    root = catalog({LONG: rows})
    group, manifest = group_for(root, tmp_path, LONG, EXPENSIVE, ["1002"])
    assert group.advance(20)["complete"]
    options = dict(escalating=True, release_completed=True, grant_policy="prefix-fuel/v2")
    args = str(root), manifest["revision"], [LONG]
    first = group.work.check(*args, priority={LONG: (0, False, 10)}, **options)
    result = json.loads(first.advance(1001))
    original = result["grants"][LONG][-1]
    assert original["grants"][-1]["limit"] == 1_024_000_000
    assert result["checks"][LONG]["first_unresolved"] == 1000
    index = group.index
    del first, group
    worker = index.start(EXPENSIVE, ["1002"], _native.frozen_package(EXPENSIVE, ["1002"]), [LONG])
    assert json.loads(worker.advance(20))["complete"]
    resumed = worker.check(*args, priority={LONG: (3, False, 11)}, checkpoint=result["suspended"][LONG], **options)
    again = json.loads(resumed.advance(100))
    assert again["new_calls"] == 0 and again["grants"][LONG][-1] == original
    assert again["checks"][LONG]["first_unresolved"] == 1000


def test_changed_source_retains_only_compatible_direct_attempts(catalog, tmp_path):
    rows = [(i, i) for i in range(1_250)]
    root = catalog({LONG: rows[:1_200]}, name="previous", revision="previous")
    mode = _native.PREFIX_FUEL_V2
    group, manifest = group_for(root, tmp_path / "previous-index", LONG, policy=mode)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "old-cache")) as store:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        options = dict(escalating=True, priority={LONG: (1, False, 7)})
        check = verifier.start(group, **options).advance(1_200)["checks"][LONG]
        manual = verifier.start(group, **options, allowance=1).advance(1_200)["checks"][LONG]
    old = _native.CatalogReader(str(root))
    prompt = group.index.prompt(LONG)
    assert [r["end"] for r in check["grants"]] == [20, 1_000, 1_080, 1_200]

    def assess(target, prior):
        return evidence.reassess(
            target, LONG, prompt, group.binding, prior, previous_prompt=prompt, previous_binding=group.binding,
            guest=_native.guest_bytes(), history=group.proposals[0]["rewrite"], old_reader=old)

    # A complete re-attestation preserves explicit grants. They cannot
    # authorize a single new call on a different source.
    assert assess(old, manual)["check"]["grants"] == manual["grants"]
    for length, prefix in [(1_140, 1_026), (1_250, 1_080)]:
        target = catalog({LONG: rows[:length]}, name=f"next-{length}", revision=f"next-{length}")
        current = _native.CatalogReader(str(target))
        no_import = assess(current, manual)
        assert no_import["prefix"] == 0 and no_import["checkpoint"] is None
        decision = assess(current, check)
        assert decision["status"] == "pending" and decision["prefix"] == prefix
        saved = json.loads(decision["checkpoint"])[1]["pending"][LONG]
        prior = check["grants"][:3]
        assert saved["grants"] == [*prior[:2], dict(prior[2], end=prefix)]
        resumed, snapshot = group_for(target, tmp_path / f"next-index-{length}", LONG, policy=mode)
        assert resumed.advance(20)["complete"]
        with closing(Results(tmp_path / f"cache-{length}")) as store:
            verifier = qualification.OriginalVerifier(target, snapshot, store)
            cursor = verifier.start(resumed, checkpoint=decision["checkpoint"], **options)
            delta = cursor.advance(length - prefix)
            assert delta["positions"] == length - prefix
            assert delta["checks"][LONG]["matched"] == length and delta["checks"][LONG]["eligible"]
