"""Original source verification across proposals, gaps, probe failures and restarts."""

import hashlib
import json

import pytest

from fixtures.drivers import advance_check, drain_checks
from fixtures.catalog import CatalogEntry
from fixtures.evaluation import evaluate
from oeis_learn import _native, matching

IDENTITY = "(program (return $index))"
COUNT = ("(program (local $b0 bigint) (local $c0 control) "
         "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
         "(return (get $b0)))")
# Exercise a costly final input after many inexpensive terms, including a sparse gap.
EXPENSIVE = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control (select (lt $index (param.get p0)) (int 0) $index)) "
             "(set $b0 (add (get $b0) (int 1)))) "
             "(return (select (lt $index (param.get p0)) $index (get $b0))))")


def indexed(root, store):
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        return _native.CatalogIndex(path, receipt["digest"]), snapshot["revision"]


def visible(index, entry, structure, assignment=()):
    assignment = list(assignment)
    package = _native.frozen_package(structure, assignment)
    work = index.start(structure, assignment, package, [entry])
    result = json.loads(work.advance(100))
    assert result["complete"] and entry in result["survivors"]
    return work


def test_source_changed_during_verification_is_unresolved(catalog, tmp_path):
    entry = "A000001"
    root = catalog({entry: ((i, i) for i in range(1400))})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    assert json.loads(checks.advance(19))["pending"] == {entry: 19}
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    verdict = json.loads(checks.advance(2000))["checks"][entry]
    assert verdict["stop_reason"] == "source_conflict" and not verdict["eligible"]
    assert verdict["first_unresolved"] == verdict["matched"]
    assert not verdict["source_end"] and verdict["first_failure"] is None


@pytest.mark.parametrize("errors", [(31, 72), (31,), ()])
def test_restart_on_each_probe_and_when_filling_the_gap(catalog, tmp_path, errors):
    entry = "A000001"
    pairs = [(n, -n if i in errors else n) for i, n in enumerate(range(-20, 151, 2))]
    root = catalog({entry: CatalogEntry(pairs, offset=0)})
    expected = evaluate(root, _native.frozen_package(IDENTITY, []))["checks"][entry]
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    checks.probe(entry, 72)
    cursor = 0
    for ordinal in [None, 0, 1, 10, 19, 30, 31]:
        saved = checks.checkpoint()
        del checks, work
        work = visible(index, entry, IDENTITY)
        checks = work.check(str(root), revision, [entry], checkpoint=saved)
        if ordinal is None:
            probe = json.loads(checks.advance(1))
            assert probe["pending"] == {entry: 0} and not probe["checks"]
            sample, = probe["sparse"][entry]
            assert sample["ordinal"] == 72 and sample["index"] == str(pairs[72][0])
            assert sample["matched"] == (72 not in errors)
        else:
            delta = json.loads(checks.advance(ordinal - cursor + 1))
            cursor = ordinal + 1
            if ordinal < 31:
                assert delta["pending"] == {entry: ordinal + 1}
    if not errors:
        delta = json.loads(checks.advance(100))
        assert delta["new_calls"] == len(pairs) - 32 - 1  # no rerun of the successful probe
    assert delta["checks"][entry] == expected
    if errors:
        assert delta["checks"][entry]["first_failure"]["ordinal"] == 31
        assert delta["sparse"][entry][0]["ordinal"] == 72


def test_unresolved_gap_preserves_later_counterexample(catalog, tmp_path):
    entry = "A000001"
    # The conversion fails definitively after the unresolved, costly input.
    pairs = [(n, n) for n in range(32)] + [(100000000, 0), (1 << 32, 0)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], escalating=True)
    checks.probe(entry, 33)
    assert json.loads(checks.advance(1))["pending"] == {entry: 0}
    saved = checks.checkpoint()
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
    delta = json.loads(checks.advance(100))
    verdict = delta["checks"][entry]
    assert verdict["stop_reason"] == "fuel_exhausted" and verdict["first_unresolved"] == 32
    assert verdict["first_failure"] is None and verdict["matched"] == 32
    assert not verdict["eligible"] and not verdict["weight"]
    assert delta["sparse"][entry][0]["error"] == "invalid_operation"


def test_expensive_end_recovered_after_speculative_exhaustion(catalog, tmp_path):
    entry = "A000001"
    pairs = [(n, n) for n in range(10002)] + [(245060, 245060)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, EXPENSIVE, ["10002"])
    checks = work.check(str(root), revision, [entry], escalating=True)
    checks.probe(entry, len(pairs) - 1)
    first = json.loads(checks.advance(1))
    assert first["sparse"][entry][0]["error"] == "fuel_exhausted"
    head = json.loads(checks.advance(10001))
    assert head["pending"] == {entry: 10001}
    saved = checks.checkpoint()
    assert len(saved) < 8192
    del checks, work
    work = visible(index, entry, EXPENSIVE, ["10002"])
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
    final = json.loads(checks.advance(10))
    verdict = final["checks"][entry]
    assert verdict["eligible"] and verdict["matched"] == len(pairs)
    assert verdict["source_end"] and verdict["held_out"] == len(pairs) - 20
    assert verdict["weight"] == verdict["held_out"] / (verdict["held_out"] + 80)
    assert final["receipts"][entry]["count"] == len(pairs)
    assert final["receipts"][entry]["verified_end"]
    assert not final["pending"]


def test_reject_changed_source_binding_or_cursor_on_restart(catalog, tmp_path):
    entry = "A000001"
    root = catalog({entry: [(n, n) for n in range(40)]})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry])
    checks.advance(14)
    saved = checks.checkpoint()
    forged = saved.replace('"matched":14', '"matched":15')
    assert forged != saved
    with pytest.raises(ValueError):
        work.check(str(root), revision, [entry], checkpoint=forged)
    different = visible(index, entry, COUNT)
    with pytest.raises(ValueError):
        different.check(str(root), revision, [entry], checkpoint=saved)
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    reopened = work.check(str(root), revision, [entry], checkpoint=saved)
    delta = json.loads(reopened.advance(30))
    assert delta["checks"][entry]["stop_reason"] == "source_conflict"
    assert delta["checks"][entry]["first_unresolved"] == 14
    assert entry in delta["suspended"]


def test_late_divergence_after_reopening_a_signed_binding(catalog, tmp_path):
    entry, count = "A000001", 245060
    source = "(program (return (add $index (param.get p0))))"
    assignment = ["-37"]
    pairs = ((i, i - 37 + (i == 11362)) for i in range(1, count + 1))
    root = catalog({entry: pairs})
    with next((root / "git-bfiles").iterdir()).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    index, revision = indexed(root, tmp_path / "index")
    assert index.prompt(entry) == [(str(i), str(i - 37)) for i in range(1, 21)]
    work = visible(index, entry, source, assignment)
    checks = work.check(str(root), revision, [entry], escalating=True)
    before = json.loads(checks.advance(10001))
    assert not before["checks"] and before["pending"] == {entry: 10001}
    saved = checks.checkpoint()
    del checks, work
    work = visible(index, entry, source, assignment)
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True)
    prefix = json.loads(checks.advance(1360))
    assert not prefix["checks"] and prefix["pending"] == {entry: 11361}
    result = json.loads(checks.advance(2000))
    assert result["positions"] == result["new_calls"] == 1
    assert result["receipts"][entry]["count"] == count
    verdict = result["checks"][entry]
    assert verdict["source_id"] == "sha256:" + digest
    assert verdict["matched"] == 11361 and verdict["executed"] == 11362
    assert verdict["held_out"] == 11341 and verdict["stop_reason"] == "mismatch"
    assert verdict["first_failure"] == dict(
        ordinal=11361, index="11362", expected="11326", actual="11325", error=None)
    assert not verdict["weight"] and not verdict["eligible"] and not verdict["source_end"]


def test_resume_suspended_check_at_its_exact_ordinal(catalog, tmp_path):
    entry = "A000001"
    pairs = [(n, n) for n in range(32)] + [(50000, 50000)]
    root = catalog({entry: pairs})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], release_completed=True)
    delta = json.loads(checks.advance(50))
    assert delta["checks"][entry]["first_unresolved"] == 32
    saved = delta["suspended"][entry]
    del checks, work
    work = visible(index, entry, COUNT)
    checks = work.check(str(root), revision, [entry], checkpoint=saved, escalating=True,
                        release_completed=True)
    result = json.loads(checks.advance(1))
    assert result["pairs"] == result["positions"] == result["new_calls"] == 1
    assert not result["suspended"] and result["checks"][entry]["eligible"]
    assert result["checks"][entry]["held_out"] == 17
    retry, = result["retries"][entry]
    assert retry == dict(start=32, end=33, attempts=[[16000000, "fuel_exhausted"], [64000000, "value"]])


@pytest.mark.parametrize("disprove", [False, True])
def test_ordered_failure_between_geometric_probes(catalog, tmp_path, disprove):
    entry = "A000001"
    errors = {69, 128} if disprove else {69}
    root = catalog({entry: [(n, -n if n in errors else n) for n in range(300)]})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entry, IDENTITY)
    checks = work.check(str(root), revision, [entry], release_completed=True)
    for ordinal in [32, 64, 128, 256]:
        checks.probe(entry, ordinal)
    delta = json.loads(checks.advance(300))
    # A known miss at 128 cancels the more distant probe, yet a success at
    # both endpoints of [64,128] does not settle the hole inside.
    samples = delta["sparse"][entry]
    assert [s["ordinal"] for s in samples] == ([32, 64, 128] if disprove else [32, 64, 128, 256])
    assert samples[2]["matched"] is not disprove
    assert delta["checks"][entry]["first_failure"]["ordinal"] == 69
    assert delta["checks"][entry]["executed"] == 70
    assert delta["speculative_calls"] == len(samples)
    assert delta["calls"] == 70 + len(samples) - 2
    assert delta["pairs"] == 70 + len(samples)


def test_restart_after_the_shorter_source_finished(catalog, tmp_path):
    entries = ["A000001", "A000002"]
    root = catalog({e: [(i, i) for i in range(n)] for e, n in zip(entries, (20, 60), strict=True)})
    index, revision = indexed(root, tmp_path / "index")
    work = visible(index, entries[0], IDENTITY)
    checks = work.check(str(root), revision, entries, release_completed=True)
    first = json.loads(checks.advance(20))
    assert list(first["checks"]) == entries[:1] and first["pending"] == {entries[1]: 20}
    assert first["pairs"] == 40 and first["calls"] == 20
    saved = checks.checkpoint()
    with pytest.raises(ValueError):
        work.check(str(root), revision, entries[:1], checkpoint=saved, release_completed=True)
    for rest in (entries, entries[1:]):
        resumed = work.check(str(root), revision, rest, checkpoint=saved, release_completed=True)
        last = json.loads(resumed.advance(100))
        assert last["pairs"] == last["new_calls"] == 40
        assert list(last["checks"]) == entries[1:] and last["checks"][entries[1]]["eligible"]
        assert not last["pending"]


@pytest.mark.serial
def test_replay_largest_generated_sources_in_bounded_slices(catalog, tmp_path):
    """Scale control, with a fresh execution owner after every source boundary."""
    short, long = "A000001", "A000002"
    sizes = {short: 500001, long: 1578727}
    root = catalog({e: ((i, i) for i in range(n)) for e, n in sizes.items()})
    index, revision = indexed(root, tmp_path / "index")
    entries = list(sizes)
    work = visible(index, short, IDENTITY)
    options = dict(escalating=True, release_completed=True)
    checks = work.check(str(root), revision, entries, **options)
    checks.probe(long, sizes[long] - 1)
    calls = json.loads(work.stats())["calls"]
    total = pairs = 0
    for stop in (10001, 500000, 500001, 1500000, 1578727):
        while total < stop:
            # The first allowance includes one speculative tail position.
            budget = min(stop - total, 16384) + int(total == 0)
            delta = json.loads(checks.advance(budget))
            total += delta["positions"] - int(total == 0)
            calls += delta["new_calls"]
            pairs += delta["pairs"]
            assert delta["positions"] == budget
            assert json.loads(work.stats())["pinned"] <= 21
            for entry, verdict in delta["checks"].items():
                assert sizes[entry] == total == verdict["matched"]
                assert verdict["eligible"] and verdict["source_end"]
                assert verdict["held_out"] == total - 20
                assert verdict["weight"] == (total - 20) / (total + 60)
                assert delta["receipts"][entry]["count"] == total
                entries.remove(entry)
            assert delta["pending"] == dict.fromkeys(entries, total)
        if entries:
            cursor, owner = checks.checkpoint(), work.snapshot()
            assert len(cursor) < 8192 and len(owner) < 65536
            del checks, work
            work = index.start(IDENTITY, [], _native.frozen_package(IDENTITY, []), [entries[0]])
            work.restore(owner)
            assert json.loads(work.stats())["calls"] == 0
            checks = work.check(str(root), revision, entries, checkpoint=cursor, **options)
    assert not entries and calls == sizes[long]
    assert pairs == sum(sizes.values()) + 1


def test_reactivated_owner_resumes_last_unresolved_pair(catalog, tmp_path, monkeypatch):
    from oeis_learn import attribution, qualification
    from fixtures.drivers import FittedReplay

    root = catalog({"A000001": [(i, i) for i in range(32)] + [(50000, 50000)]})
    state = tmp_path / "work"
    start = qualification.OriginalVerifier.start

    def fixed(self, group, **options):
        # Emulate a predecessor limited to base fuel. A direct-tier
        # permission would be inconsistent with a fixed allowance.
        return start(self, group, **dict(options, escalating=False, direct=False))

    with FittedReplay(root, state, rules=[], slice_limit=50) as replay:
        replay.enqueue([dict(run="recheck", cursor=1, entry="A000001", solver="fast", model_version=2,
                             policy="fit", origin=attribution.origin("model"), rng_ref="sealed/1",
                             structure=COUNT, assignment=[])])
        with monkeypatch.context() as patch:
            patch.setattr(qualification.OriginalVerifier, "start", fixed)
            drain_checks(replay)
        assert not replay.publisher.training().entry_ids
        assert replay.stats()["parked"] == 1
        replay.save(dict(position=32))
    with FittedReplay(root, state, rules=[], restore=True, slice_limit=50) as replay:
        assert replay.ledger.request_repair(0) == 1
        before = replay.stats()
        drain_checks(replay)
        assert replay.stats()["pairs"] - before["pairs"] == 1
        assert replay.stats()["guest_calls"] - before["guest_calls"] == 1
        assert replay.publisher.training().entry_ids == ["A000001"]
        assert not replay.ledger.pending()


def test_extension_projection_is_separate_reusable_and_uncapped(catalog, tmp_path, monkeypatch, capsys):
    import sqlite3
    from oeis_learn import attribution, cli, qualification
    from fixtures.drivers import FittedReplay

    rows = {"A000001": [(-i, -i) for i in range(10002, 0, -1)],
            "A000002": [(i, i) for i in range(-19, 0)],
            "A000003": [(i, i) for i in (1, 3, 5)],
            "A000004": [(i, i) for i in (1, 3, 5)],
            "A000005": [(i, i) for i in range(25)],
            "A000006": [(i, i) for i in range(100)],
            "A000007": [(i, i) for i in range(21)],
            "A000008": CatalogEntry([(i, i) for i in range(30)], source="main"),
            "A000009": [(i, i) for i in range(20)] + [(20, -1)]}
    root = catalog(rows)
    with sqlite3.connect(root / "inventory.sqlite") as db:
        for entry, domain in (("A000004", "infinite"), ("A000005", "finite")):
            db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain',?) WHERE aid=?", (domain, entry))
        db.execute("UPDATE entries SET main_terms=? WHERE aid='A000006'", (json.dumps(list(map(str, range(101)))),))
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.keywords',json_array('full')) WHERE aid='A000007'")
    state = tmp_path / "state"
    proposal = dict(run="observer", cursor=1, entry="A000001", solver="fast", model_version=0,
                    policy="fixed", origin=attribution.origin("model"), rng_ref="seed/0",
                    structure=IDENTITY, assignment=[])
    with FittedReplay(root, state, rules=[], slice_limit=128) as session:
        session.enqueue([proposal])
        assert advance_check(session) and advance_check(session)
        assert session.stats()["pending_checks"] > 0
        session.save({})
    with FittedReplay(root, state, rules=[], restore=True, slice_limit=128) as session:
        drain_checks(session)
        counts = session.stats()
        # Both successor indices (0 and 6) were already mandatory inputs.
        assert counts["extension_calls"] == 0 and counts["extension_reused"] == 3
        assert counts["extension_failures"] == 0
        assert qualification.current_progress(session.db, counts)["possible_extensions"] == 3
        ids = dict(session.db.execute("SELECT entry,id FROM recipient_verdicts"))
        assert session.publisher.verdict(ids["A000001"])["check"]["executed"] == 10002
        assert session.publisher.verdict(ids["A000002"])["check"]["eligible"] is False
        first = session.publisher.roots()
        session.enqueue([dict(proposal, cursor=2)])
        drain_checks(session)
        assert session.stats()["extension_calls"] == 0 and session.stats()["extension_reused"] == 6
        assert session.publisher.verify()["membership"] == first["membership"]
        session.save({})
        session.publisher.publish(withdraw=[ids["A000001"]])
        assert qualification.current_progress(session.db, session.stats())["possible_extensions"] == 2
        session.save({})

    monkeypatch.setattr(_native, "execute_frozen", lambda *_: pytest.fail("listing executed an extension"))
    def listed(generation, kind, category):
        capsys.readouterr()
        assert cli.main(["list", kind, "--state", str(state), "--generation", str(generation),
                         "--format", "jsonl", "--category", category]) == 0
        return {r["entry"]: r for r in map(json.loads, capsys.readouterr().out.splitlines())}

    programs = listed(2, "programs", "possible-extension")
    assert {k: p["possible_extension"] for k, p in programs.items()} == {
        "A000001": dict(index="0", value="0"), "A000002": dict(index="0", value="0"),
        "A000004": dict(index="6", value="6")}
    assert programs["A000001"]["audit_id"] == ids["A000001"]
    assert programs["A000001"]["matched"] == 10002
    assert programs["A000001"]["source_id"].startswith("sha256:")
    current = listed(3, "sequences", "possible-extension")
    assert set(current) == {"A000002", "A000004"} and all(r["possible_extension"] for r in current.values())
    full = listed(2, "sequences", "full-match")
    assert set(full) == set(rows) - {"A000009"}
    assert {k for k, v in full.items() if v["possible_extension"]} == set(programs)


def test_failed_successor_observation_keeps_full_evidence(catalog, tmp_path):
    from oeis_learn import attribution, qualification
    from fixtures.drivers import FittedReplay

    root = catalog({"A000001": [(n, -n) for n in range(-23, 1)]})
    program = "(program (return (to_bigint (to_control (sub (int 0) $index)))))"
    with FittedReplay(root, tmp_path / "state", rules=[]) as session:
        session.enqueue([dict(run="observer", cursor=1, entry="A000001", solver="fast", model_version=0,
                              policy="fixed", origin=attribution.origin("model"), rng_ref="seed/0",
                              structure=program, assignment=[])])
        drain_checks(session)
        stats = session.stats()
        assert stats["guest_calls"] == 24
        assert stats["extension_calls"] == stats["extension_failures"] == 1
        verdict, = session.db.execute("SELECT verdict FROM current_examples").fetchone()
        assert qualification.read_extension(session.db, verdict) is None
        assert session.publisher.verdict(verdict)["check"]["matched"] == 24


@pytest.mark.parametrize("iterations,invalid,expected", [
    (100_000_000, False, "source_end"),
    (100_000_001, False, "mismatch"),
    (100_000_001, True, "invalid_operation"),
    (250_000_000, False, "fuel_exhausted"),
])
def test_deep_prospective_trial_through_publication_and_cold_replay(
        catalog, tmp_path, iterations, invalid, expected):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn import state
    from test_tiered_qualification import binding, deep_case

    entry = "A016825"
    root = catalog({entry: [(i, 4*i+2) for i in range(20_001)]})
    directory = tmp_path / "live"
    source, assignment = binding(deep_case(iterations, invalid))
    options = dict(rules=[], slice_limit=5000)
    with FittedReplay(root, directory, **options) as archive:
        archive.grant_policy = "prefix-fuel/v2"
        archive.enqueue([proposal(1, source, assignment, entry)])
        while archive.stats()["positions"] < 5000:
            assert advance_check(archive)
        list(archive.deliveries())
        assert not archive.publisher.training().entry_ids
        archive.save({})
    for name in ("executions.sqlite", "cache.sqlite"):
        (directory / name).unlink(missing_ok=True)
    with FittedReplay(root, directory, restore=True, **options) as archive:
        drain_checks(archive)
        assert archive.stats()["pairs"] == archive.stats()["guest_calls"] == 20_001
        assert archive.publisher.training().entry_ids == ([entry] if expected == "source_end" else [])
        if expected == "fuel_exhausted":
            assert archive.stats()["parked"] == 1
            assert not archive.db.execute("SELECT 1 FROM recipient_verdicts").fetchone()
            calls = archive.stats()["guest_calls"]
            assert archive.retry() == 1
            drain_checks(archive)
            assert archive.stats()["guest_calls"] == calls
            assert archive.stats()["parked"] == 1
        else:
            assert not archive.ledger.pending()
        archive.save({})
    if expected != "fuel_exhausted":
        row, = state.replay(root, directory, entry, generation=2)
        assert row["outcome"] == "pass"
        result = row["recorded"]
        assert result["stop_reason"] == expected
        assert result["matched"] == 20_000 + int(expected == "source_end")
        assert result["grants"][-1]["grants"][0]["limit"] == 2_048_000_000
        assert not result.get("allowance") and not result["retries"]
        if expected != "source_end":
            assert result["first_failure"]["index"] == "20000"


def test_new_policy_separates_current_claim_from_parked_v1(catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay

    entry = "A000001"
    rows = [(n, n) for n in range(1000)] + [(800_000, 800_000)]
    root = catalog({entry: rows})
    with FittedReplay(root, tmp_path / "live", rules=[], slice_limit=256) as archive:
        archive.grant_policy = "prefix-fuel/v1"
        archive.enqueue([proposal(1, EXPENSIVE, ["1002"])])
        drain_checks(archive)
        assert archive.stats()["parked"] == 1
        assert not archive.publisher.training().entry_ids
        archive.grant_policy = "prefix-fuel/v2"
        archive.enqueue([proposal(2, EXPENSIVE, ["1002"])])
        drain_checks(archive)
        assert archive.publisher.training().entry_ids == [entry]
        assert archive.stats()["parked"] == 1
        verdict, = archive.db.execute("SELECT verdict FROM current_examples").fetchone()
        grant = archive.publisher.verdict(verdict)["check"]["grants"][-1]["grants"][-1]
        assert grant["policy"] == "prefix-fuel/v2" and grant["limit"] == 1_024_000_000
        calls = archive.stats()["guest_calls"]
        assert archive.retry() == 1
        drain_checks(archive)
        assert archive.stats()["parked"] == 1
        assert archive.stats()["guest_calls"] == calls
