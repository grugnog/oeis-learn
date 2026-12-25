"""Current publication requires ordered source evidence under every fuel policy."""

import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.catalog import CatalogEntry
from fixtures.publication import IDENTITY, LONG, SHORT, evaluated
from oeis_learn import _native, attribution, evidence, matching, publication, qualification
from oeis_learn.tested import TestedStore as Results

EXPENSIVE = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control (select (lt $index (param.get p0)) (int 0) $index)) "
             "(set $b0 (add (get $b0) (int 1)))) "
             "(return (select (lt $index (param.get p0)) $index (get $b0))))")


def group_for(root, tmp_path, entry, program=IDENTITY, assignment=()):
    path = tmp_path / "projection"
    manifest = matching.project_catalog(root, path)
    receipt = matching.build_ranges(path, manifest)
    with matching.open_ranges(path, receipt) as mapping:
        index = _native.CatalogIndex(mapping, receipt["digest"])
    batch = matching.FittedBatch(index, manifest, rules=[], policy="prefix-fuel/v1")
    batch.register(run="receipts", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=1, solver="fixed", policy="test", rng_ref="rng",
                   structure=program, assignment=list(assignment))
    group, = batch.start()
    return group, manifest


@pytest.mark.parametrize("escalating", [False, True])
def test_verify_coverage_before_credit_even_when_counts_match(catalog, tmp_path, escalating):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=escalating)
    result = checks[LONG]
    assert result["coverage"]["count"] == 40
    with closing(sqlite3.connect(":memory:")) as db:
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
        with closing(sqlite3.connect(":memory:")) as db:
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
    with closing(Results(tmp_path / "cache")) as store, closing(sqlite3.connect(":memory:")) as db:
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
        group, = batch.start()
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
    assert group.advance(1)["complete"]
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
    from oeis_learn.evaluation import FittedReplay

    rows = [(n, -n if i in (31, 72) else n) for i, n in enumerate(range(-20, 151, 2))]
    root = catalog({LONG: CatalogEntry(rows, offset=0)})
    save = tmp_path / "live"
    fit = dict(run="probe", cursor=1, entry=LONG, solver="fast", model_version=1,
               policy="fit", origin=attribution.origin("model"), rng_ref="seed/2",
               structure=IDENTITY, assignment=[])
    with FittedReplay(root, save, slice_limit=7, rules=[]) as replay:
        assert replay.enqueue([fit], probes=[(LONG, 72)]) == 1
        while not replay.stats()["positions"]:
            assert replay.step()
        assert replay.stats()["checked"] == 0
        replay.save({})
    with FittedReplay(root, save, slice_limit=7, rules=[], restore=True) as replay:
        replay.drain()
        assert not replay.publisher.training().entry_ids
        assert replay.stats()["sparse"] == 1
        assert replay.enqueue([dict(fit, cursor=2)], probes=[(LONG, 65)]) == 1
        replay.drain()
        replay.save({})
    report, = state.replay_current(root, save, LONG, 2)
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
    for _ in range(2):
        partial = json.loads(current.advance(1))
        assert partial["new_calls"] == 1 and partial["pending"] == {LONG: 40}
        saved = current.checkpoint()
        del current
        worker = index.start(EXPENSIVE, ["1002"], _native.frozen_package(EXPENSIVE, ["1002"]), [LONG])
        assert json.loads(worker.advance(20))["complete"]
        current = worker.check(*args, checkpoint=saved, **options)
        del worker
    final = json.loads(current.advance(1))
    assert final["new_calls"] == 1 and final["checks"][LONG]["eligible"]
    assert final["retries"][LONG] == [dict(start=40, end=41, attempts=[
        [16000000, "fuel_exhausted"], [64000000, "fuel_exhausted"], [256000000, "value"]])]


def test_more_allowance_and_probes_preserve_one_immutable_verdict(catalog, tmp_path):
    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(Results(tmp_path / "cache")) as store, closing(sqlite3.connect(":memory:")) as db:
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


def test_execution_page_pressure_keeps_live_owners_and_rejects_damage(catalog, tmp_path):
    from oeis_learn.evaluation import EvaluationWorker

    root = catalog({LONG: [(i, i) for i in range(40)]})
    group, manifest = group_for(root, tmp_path, LONG)
    del group
    receipt = matching.build_ranges(tmp_path / "projection", manifest)
    with matching.open_ranges(tmp_path / "projection", receipt) as mapping:
        worker = EvaluationWorker(root, manifest, mapping, receipt["digest"], tmp_path / "cache.sqlite")
    assert worker.live(["unknown"]) == []
    pages = tmp_path / "executions.sqlite"
    current = tmp_path / "current.sqlite"
    data = ["-101", "-1", "0", "99", "100", "1048577"]
    parked = [f"active-{n}" for n in range(260)]
    with closing(sqlite3.connect(current)) as db:
        db.execute("CREATE TABLE work_items(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO work_items VALUES(?)", [(key,) for key in ["parked", *parked]])
        db.commit()
    sizes = []

    def active(candidates):
        sizes.append(len(candidates))
        return worker.live(candidates)

    def predict(program, work):
        owner = worker.index.start(program, [], _native.frozen_package(program, []), [LONG])
        owner.share(str(pages), work, active)
        return json.loads(owner.predict(data))

    with closing(worker):
        constant, other = "(program (return (int 0)))", "(program (return (int 1)))"
        assert all(called for _, called in predict(IDENTITY, "parked"))
        assert all(called for _, called in predict(constant, "finished"))
        with closing(sqlite3.connect(pages)) as db:
            # The first batch contains only active dependencies.
            identity, = db.execute("SELECT id FROM owners WHERE work='parked'").fetchone()
            db.executemany("INSERT INTO owners VALUES(?,?)", [(identity, key) for key in parked])
            # Cross the pressure threshold without allocating a large synthetic database.
            db.execute("UPDATE usage SET bytes=?", (129 << 20,))
            db.commit()
        assert all(called for _, called in predict(other, "new"))
        with closing(sqlite3.connect(pages)) as db:
            remaining = {work for work, in db.execute("SELECT work FROM owners")}
            assert remaining == {"parked", "new", *parked}
            assert sizes == [256, 6]
        loaded = predict(IDENTITY, "restored")
        assert [answer["value"] for answer, _ in loaded] == data
        assert not any(called for _, called in loaded)
        with closing(sqlite3.connect(pages)) as db:
            assert db.execute("UPDATE pages SET seal='invalid'").rowcount > 0
            db.commit()
        with pytest.raises(ValueError, match="damaged execution page"):
            predict(IDENTITY, "restored")


def test_ordinary_check_cannot_claim_automatic_prefix_retry(catalog, tmp_path):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=False)
    fuel = group.binding["executable"]["rules"]["fuel"]
    retry = dict(start=20, end=21, attempts=[[fuel, "fuel_exhausted"], [4 * fuel, "value"]])
    altered = dict(checks[LONG], retries=[retry])
    qualification.attest(group, LONG, altered)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        with pytest.raises(ValueError, match="retry tier"):
            publisher.publish(publication.prepare(group, {LONG: altered}))
        assert not publisher.training().examples


def test_live_recipient_windows_keep_only_visible_answers_while_layout_stalls(catalog, tmp_path, monkeypatch):
    """A stalled prompt cannot force the other 130 recipients' answers into every successor."""
    from oeis_learn import native_workers
    from oeis_learn.evaluation import FittedReplay, unpack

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
