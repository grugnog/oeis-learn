"""Re-assess stopped historical proofs independently against the new snapshot."""

import json

import pytest

from fixtures.drivers import open_groups
from fixtures.activation import identity_check
from oeis_learn import _native


def test_reassess_requires_a_proven_ordered_prefix(catalog, monkeypatch):
    from oeis_learn import evidence

    entry = "A000001"
    pairs = [(i * 2, i * 2) for i in range(50)]

    def pinned(name, rows):
        root = catalog({entry: rows}, name=name, revision=name)
        reader = _native.CatalogReader(str(root))
        return reader, json.loads(reader.prompt(entry))

    original, prompt = pinned("old", pairs)
    guest = _native.guest_bytes()
    binding, history, previous = identity_check(prompt, pairs)
    assert previous["eligible"]

    def assess(name, rows, **changes):
        reader, current = pinned(name, rows)
        kwargs = dict(previous_prompt=prompt["terms"], previous_binding=binding, guest=guest,
                      history=history, old_reader=original)
        kwargs.update(changes)
        return evidence.reassess(reader, entry, current["terms"], binding, previous, **kwargs)

    monkeypatch.setattr(_native, "execute_frozen", lambda *args: pytest.fail("unexpected execution"))
    fresh = assess("new", pairs, old_reader=None)
    assert fresh["status"] == "reusable" and fresh["prefix"] == 50
    assert fresh["check"]["eligible"] and fresh["check"]["coverage"]["revision"] == "new"
    for name, changed, prefix in [
        ("extend", [*pairs, (100, 100)], 50),
        ("correct", [*pairs[:35], (70, 0), *pairs[36:]], 35),
        ("insert", [*pairs[:35], (69, 69), *pairs[35:]], 35),
        ("shorten", pairs[:43], 43),
        ("new-split", pairs[1:], 0),
    ]:
        decision = assess(name, changed)
        assert decision["status"] == "pending" and decision["prefix"] == prefix
        assert decision["check"] is None
    assert assess("missing-history", pairs, history=None)["status"] == "pending"
    assert assess("revoked", pairs, revoked=True)["status"] == "pending"
    assert assess("old-guest", pairs, guest=b"previous")["reason"] == "changed_guest"
    assert assess("no-original", pairs, history=dict(history, original=None))["reason"] == "missing_history"
    assert fresh["check"]["weight"] == (50-len(prompt["terms"])) / (130-len(prompt["terms"]))
    changed = json.loads(json.dumps(binding))
    changed["executable"]["rules"]["fuel"] += 1
    assert assess("budget", pairs, previous_binding=changed)["prefix"] == 0
    bad = assess("wrong-source", [*pairs[:-1], (98, 0)], old_reader=None)
    assert bad["status"] == "pending" and bad["prefix"] == 0


def test_reassessment_continues_at_authenticated_suffix(catalog, tmp_path):
    from oeis_learn import attribution, evidence, matching, qualification
    from oeis_learn.tested import TestedStore

    entry = "A000001"
    # A warm guest result from a different test would make the call
    # count depend on which worker ran the preceding test.
    rows = [(i, i) for i in range(300_750, 300_796)]
    old = _native.CatalogReader(str(catalog({entry: rows[:40]}, name="old", revision="old")))
    prompt = json.loads(old.prompt(entry))
    structure = "(program (return $index))"
    guest = _native.guest_bytes()
    binding, history, previous = identity_check(prompt, rows[:40])
    root = catalog({entry: rows}, name="append", revision="append")
    directory = tmp_path / "visible"
    snapshot = matching.project_catalog(root, directory)
    receipt = matching.build_ranges(directory, snapshot)
    with matching.open_ranges(directory, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot, rules=[], policy="prefix-fuel/v1")
    batch.register(run="source", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/1",
                   structure=structure, assignment=[])
    group, = open_groups(batch)
    assert group.advance(20)["survivors"] == [entry]
    store = TestedStore(tmp_path / "tested.sqlite")
    try:
        verifier = qualification.OriginalVerifier(root, snapshot, store)
        reassessed = evidence.reassess(
            verifier.reader, entry, index.prompt(entry), group.binding, previous,
            previous_prompt=prompt["terms"], previous_binding=binding,
            guest=guest, history=history, old_reader=old)
        assert reassessed["status"] == "pending" and reassessed["prefix"] == 40
        assert reassessed["check"] is None and reassessed["checkpoint"]
        proof = reassessed["checkpoint"]
        damaged = json.loads(proof)
        damaged[1]["pending"][entry]["matched"] += 1
        with pytest.raises(ValueError, match="checkpoint"):
            verifier.start(group, checkpoint=json.dumps(damaged), escalating=True)
        resumed = verifier.start(group, checkpoint=proof, escalating=True)
        tail = resumed.advance(6)
        assert tail["positions"] == tail["new_calls"] == 6
        assert tail["checks"][entry]["eligible"] and tail["checks"][entry]["matched"] == 46
    finally:
        store.close()

def test_repeats_attach_across_lease_and_cold_restart(catalog, tmp_path):
    from fixtures.qualification_cases import entries, proposal
    from qualification_replay import replay, effects
    from oeis_learn.evaluation import CurrentArchive

    root = catalog(entries())
    path = tmp_path / "repeat"
    with CurrentArchive(root, path) as a:
        a.guard_rewrites = False
        def join(archive, lease):
            archive.enqueue([proposal(2)])
            assert archive.ledger.pending() == 1
        delivery, = replay(a, [[proposal(1)]], after_claim=join)
        assert [p["cursor"] for group, _ in delivery for p in group] == [1, 2]
        before = effects(a)
        assert len(before) == 5
        a.publish({}, {}, lambda: 0)
    for name in ("executions.sqlite", "cache.sqlite"):
        (path / name).unlink(missing_ok=True)
    with CurrentArchive(root, path) as a:
        a.guard_rewrites = False
        count = a.stats()["checked"]
        deliveries, = replay(a, [[proposal(3, entry="A000006")]])
        assert set(deliveries[0][1]["origins"]) == {"A000006"}
        assert a.stats()["checked"] == count and effects(a) == before
        assert a.stats()["screen_attachments"] == 2
        assert a.db.execute("SELECT count(*) FROM fitted_proposals").fetchone() == (3,)


def test_probe_lookup_reuses_only_a_compatible_paid_answer(catalog, tmp_path):
    from fixtures.admission import indexed

    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(1200)]})
    index, manifest = indexed(root, tmp_path / "projection")
    path = str(tmp_path / "pages.sqlite")
    structure = "(program (return $index))"

    def opened(name, source=structure):
        work = index.start(source, [], _native.frozen_package(source, []), [entry])
        work.share(path, name)
        assert json.loads(work.advance(100))["survivors"] == [entry]
        return work

    def check(work):
        return work.check(str(root), manifest["revision"], [entry],
                          escalating=True, grant_policy="prefix-fuel/v1")

    expensive = opened("expensive")
    paid = check(expensive)
    assert json.loads(paid.advance(1100))["pending"] == {entry: 1100}
    del paid, expensive
    work = opened("cheaper")
    cursor = check(work)
    cursor.advance(100)
    before = json.loads(work.stats())["calls"]
    assert not cursor.probe_compatible(entry, 1099)  # authorized 4x, stored 16x
    assert not cursor.probe_compatible(entry, 1199)  # absent
    assert cursor.probe_compatible(entry, 999)
    assert not cursor.probe_compatible(entry, 999)  # already covered
    assert json.loads(work.stats())["calls"] == before
    other = opened("different", "(program (return (add $index (int 0))))")
    wrong = check(other)
    wrong.advance(100)
    assert not wrong.probe_compatible(entry, 999)
    result = json.loads(cursor.advance(1200))
    assert result["checks"][entry]["matched"] == 1200
    assert result["sparse"][entry][0]["issue"]["prefix"] == 100
    raw, = (root / "git-bfiles").iterdir()
    raw.write_bytes(b"0 0\n")
    assert not wrong.probe_compatible(entry, 999)
    assert json.loads(wrong.advance(10))["checks"][entry]["stop_reason"] == "source_conflict"


def test_study_schedules_use_source_ordinals_and_skip_collisions():
    from oeis_learn.qualification import probe_ordinals

    for variant in ("ordered", "reuse", "thousand", "last", "both", "geometric"):
        assert probe_ordinals(variant, 99, 1000) == ()
        assert probe_ordinals(variant, 100, None) == ()
        assert probe_ordinals(variant, 100, 101) == ()
    assert probe_ordinals("geometric", 100, 10_000) == (999, 9999)
    assert probe_ordinals("geometric", 999, 10_000) == (9999,)
    assert probe_ordinals("both", 100, 1000) == (999,)
    assert probe_ordinals("reuse", 100, 1001) == (999, 1000)
    assert probe_ordinals("ordered", 100, 1001) == ()


def test_direct_sparse_replay_uses_grant_at_issue_and_pays_once(catalog, tmp_path):
    from contextlib import closing
    from copy import deepcopy

    from fixtures.publication import LONG
    from oeis_learn import checkpoint_reports, evidence, qualification
    from oeis_learn.tested import TestedStore
    from test_verification_receipts import group_for

    rows = [(i, i + int(i == 200)) for i in range(1250)]
    root = catalog({LONG: rows})
    group, manifest = group_for(root, tmp_path, LONG)
    assert group.advance(20)["complete"]
    with closing(TestedStore(tmp_path / "cache")) as store:
        verifier = qualification.OriginalVerifier(root, manifest, store)
        cursor = verifier.start(group, escalating=True, direct=True)
        assert cursor.advance(100)["pending"] == {LONG: 100}
        group.work.trace_attempts(2)
        cursor.pending.probe(LONG, 999)
        delta = cursor.advance(110)
        check = delta["checks"][LONG]
        assert check["matched"] == 200
        assert check["sparse"][0]["issue"]["fuel"] == 64_000_000
        trace = json.loads(group.work.take_attempt_trace())
        assert [row["purpose"] for row in trace["records"]] == ["probe", "ordered"]
        assert trace["dropped"] + 2 == delta["new_calls"]
        assert all(0 < r["spent"] <= r["limit"] for r in trace["records"])
        for damage in (lambda sample: sample.pop("issue"),
                       lambda sample: sample["issue"].update(prefix=201),
                       lambda sample: sample["issue"].update(fuel=256_000_000),
                       lambda sample: sample["issue"]["grant"].update(limit=256_000_000)):
            forged = deepcopy(check)
            damage(forged["sparse"][0])
            qualification.attest(group, LONG, forged)
            with pytest.raises(ValueError, match="grant"):
                evidence._coverage(forged, LONG, manifest["revision"], 20, 16_000_000)
        del cursor, group
        group, _ = group_for(root, tmp_path / "again", LONG)
        assert group.advance(20)["complete"]
        replay = checkpoint_reports._replay_check(verifier, group, LONG, check)
        assert check == replay


def test_parked_founder_releases_fifo_then_repairs_each_occurrence_in_order(catalog, tmp_path):
    from fixtures.drivers import FittedReplay, drain_checks
    from fixtures.qualification_cases import entries, proposal

    root = catalog(entries())
    path = tmp_path / "founder"
    with FittedReplay(root, path) as session:
        session.guard_rewrites = False
        session.enqueue([proposal(1)])
        owner = session.claim()
        session.enqueue([proposal(2)])
        session.enqueue([proposal(3, entry="A000006")])
        session._failed(owner, "execution_full")
        session.enqueue([proposal(4)])
        session.enqueue([proposal(5, "(program (return (int 0)))")])
        drain_checks(session)
        assert [p["cursor"] for rows, _ in session.deliveries() for p in rows] == [5]
        assert session.ledger.pending() == 1 and not session.stats()["pending_visible"]
        session.save({})
    # Capacity is now smaller than the number of pending attachments.
    with FittedReplay(root, path, restore=True, max_pending=1) as resumed:
        assert resumed.retry() == 1
        drain_checks(resumed)
        deliveries = []
        while resumed.feedback_ready():
            deliveries.extend(resumed.deliveries())
        assert [p["cursor"] for rows, _ in deliveries for p in rows] == [1, 2, 3, 4]
        assert [set(delta["origins"]) for _, delta in deliveries] == [
            {"A000001"}, {"A000001"}, {"A000006"}, {"A000001"}]
        assert all(len(delta["survivors"]) == 5 for _, delta in deliveries)
        supporters = resumed.db.execute("""SELECT DISTINCT json_extract(p.data,'$.cursor')
            FROM recipient_verdicts v JOIN fitted_proposals p ON p.id=v.proposal""").fetchall()
        assert supporters == [(1,)]
        assert not resumed.db.execute("SELECT 1 FROM screen_waiters").fetchone()
        assert not resumed.ledger.pending() and not resumed.stats()["pending_visible"]
        resumed.save({})


@pytest.mark.parametrize("consume", [True, False])
def test_origin_only_and_owner_visible_gaps_repair_independently(catalog, tmp_path, consume):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay, drain_checks
    from oeis_learn.matching import visible_parents

    short, long = "A000001", "A000002"
    root = catalog({short: [(n, n) for n in range(24)], long: [(n, n) for n in range(50000, 50004)]})
    path = tmp_path / "gaps"
    loop = ("(program (local $b0 bigint) (local $c0 control) "
            "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))")
    deliveries = []
    with FittedReplay(root, path, rules=[]) as session:
        session.guard_rewrites = False
        for cursor, entry in enumerate((short, long), 1):
            session.enqueue([proposal(cursor, loop, entry=entry)])
            drain_checks(session)
        assert session.stats()["parked"] == 2 and session.stats()["origin_jobs"] == 1
        if consume:
            deliveries.extend(session.deliveries())
        session.save({})
    with FittedReplay(root, path, rules=[], restore=True) as resumed:
        assert resumed.retry(extra_tiers=1) == 2
        drain_checks(resumed)
        deliveries.extend(resumed.deliveries())
        assert not resumed.ledger.pending() and not resumed.stats()["pending_visible"]
        assert not resumed.db.execute("SELECT 1 FROM screen_waiters").fetchone()
        # The repaired match has no base origin score and cannot re-enter
        # training as a fabricated perfect candidate on the same prompt.
        delivered = [(entry, p["cursor"]) for group, delta in deliveries
                     for entry, _, _, _, p, _ in visible_parents(resumed.index, group, delta)]
        assert delivered == [(short, 1), (short, 2)]
        for cursor in (1, 2):
            hits = [entry for rows, d in deliveries if rows[0]["cursor"] == cursor for entry in d["survivors"]]
            assert sorted(hits) == [short, long]
        # A sealed, repaired member set has wider verification coverage
        # than its original scoring permission, even for a late arrival.
        resumed.guard_rewrites = False
        assert resumed.enqueue([proposal(3, loop, entry=short)]) == 0
        (rows, delta), = resumed.deliveries()
        assert delta["survivors"] == [short, long]
        assert [p[0] for p in visible_parents(resumed.index, rows, delta)] == [short]


def test_shared_screen_retires_solver_profile_once_without_an_extra_publication(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay, drain_checks
    from oeis_learn.attribution import SolverProfile

    root = catalog({"A000001": [(n, n) for n in range(24)], "A000002": [(n, n) for n in range(10, 40)]})
    with FittedReplay(root, tmp_path / "profile") as session:
        session.guard_rewrites = False
        profile = session.solver_profile = SolverProfile()

        def submit(cursor, entry="A000001"):
            profile.complete(cursor, 1, "fitted")
            return session.enqueue([proposal(cursor, entry=entry, solver="solver")])

        assert submit(1) == 1
        owner = session.claim()
        assert submit(2) == 0  # Pending founder owns all scoring.
        assert submit(3, "A000002") == 1  # This occurrence has its own origin job.
        session.receive(owner, session.worker.advance(owner))
        drain_checks(session)
        assert set(profile.pending) == {2}
        assert submit(4) == 0  # Sealed and immediately reusable.
        page = session.deliveries()
        assert [next(page)[0][0]["cursor"] for _ in range(2)] == [1, 2]
        page.close()  # The second result can be delivered again.
        assert set(profile.pending) == {4}
        assert [rows[0]["cursor"] for rows, _ in session.deliveries()] == [2, 3, 4]
        assert not profile.pending
        (_, _, counts), = profile.report()["rows"]
        assert counts["fitted"] == counts["full_visible"] == 4
        assert counts["admit.published"] == counts["cross_admit.published"] == 1
        assert not counts["censored"]


def test_shared_screen_profiles_partial_correction_only_once(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay, drain_checks
    from oeis_learn.attribution import SolverProfile

    root = catalog({"A000001": [(n, n) for n in range(24)],
                    "A000002": [(n, n) for n in range(50000, 50004)]})
    loop = ("(program (local $b0 bigint) (local $c0 control) "
            "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))")
    with FittedReplay(root, tmp_path / "profile", rules=[]) as session:
        session.guard_rewrites = False
        profile = session.solver_profile = SolverProfile()
        session.enqueue([proposal(1, loop)])
        profile.complete(2, 1, "fitted")
        assert session.enqueue([proposal(2, loop, solver="solver")]) == 0
        drain_checks(session)
        assert [delta["complete"] for _, delta in session.deliveries()] == [False, False]
        assert not profile.pending
        assert session.retry(extra_tiers=1) == 1
        drain_checks(session)
        assert [delta["complete"] for _, delta in session.deliveries()] == [True, True]
        (_, _, counts), = profile.report()["rows"]
        assert counts["fitted"] == counts["full_visible"] == counts["censored"] == 1
