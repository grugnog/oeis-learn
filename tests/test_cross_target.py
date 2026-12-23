import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.parents import parent_choices
from fixtures.queues import take_handles, take_job, waiting
from oeis_learn import _native
from oeis_learn.matching import prepare_index
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status
from oeis_learn.workers import Workers

IDENTITY = "(program (return $index))"


def test_source_miss_recipient_audits_and_recovery(catalog, tmp_path):
    rows = [(i, i) for i in range(-7, 193, 2)]
    root = catalog({"A000001": [(i, i + 1) for i, _ in rows], "A000002": rows,
                    "A000003": rows[:-1] + [(191, 0)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu") as run:
        a, b, c = run.page()
        for prompt in (b, c):
            run.submit(prompt, "(program (return (int 1)))", source="model")
        run.drain(learn=False)
        assert not run.archive.examples
    with Run(root, dest, "cpu", cross_target_mode="full") as run:
        run.submit(a, IDENTITY, source="independent")
        while run.workers.depth("cross_admit") < 2:
            run.accept_results(run.workers.poll(.1))
            assert not run.worker_failures
        pending = run.workers.pending()
        assert len(pending) == 2 and run.ordinal == 5 and run.submitted == 3
        assert parent_choices(run.parents[b["entry"]])[0]["score"] == parent_choices(run.parents[c["entry"]])[0]["score"]
        assert run.tags.rows["independent"]["hits_20"] == 0
    with Run(root, dest, "cpu") as run:
        assert run.workers.pending() == pending
        run.drain()
        assert run.archive.entry_ids == [b["entry"]] and run.writer.version == 1
        assert run.tags.routes["cross_target"] == 1
        assert run.match_metrics["checks_completed"] == 2
        assert run.tags.rows["cross_target"]["contributed_full"] == 1
        assert run.tags.rows["independent"]["earlier_full"] == 0
        # Reusing the retained cross-target parent carries routing credit forward.
        tags = run.child_origin("expression_mutation", b["entry"], parent_choices(run.parents[b["entry"]])[0])
        assert tags["parents"] == ["cross_target", "independent"]
        run.submit(b, "(program (return (select (eq $index (int 0)) (int 1) $index)))",
                   source="edit", tags=tags)
        run.drain()
    view = saved_status(dest, b["entry"])
    first = view["first_solution"]
    assert first["operation"] == "independent" and first["route"] == "cross_target"
    assert first["audit_lane"] == "reserved"
    assert first["source_entry"] == a["entry"] and set(first["earlier"]) == {"model"}
    assert view["alternatives"][0]["parents"] == ["cross_target", "independent"]
    assert saved_status(dest, c["entry"])["first_solution"] is None
    assert [v["outcome"] for v in replay(root, dest, b["entry"])] == ["pass", "pass"]


def test_rotating_limit_different_bindings_and_digest_collision(catalog, tmp_path):
    _native.clear_tested()
    wide = str(2**130 + 1)
    root = catalog({f"A{i:06}": [(n, wide if i < 22 else "17") for n in range(6)] for i in range(1, 24)})
    dest = tmp_path / "state"
    dest.mkdir()
    reader = _native.CatalogReader(str(root))
    path, info = prepare_index(str(root), dest, reader.revision, lambda: False)
    assert (info["indexed_ids"], info["invalid_rows"], info["layouts"]) == (23, 0, 1)
    terms = json.loads(reader.prompt("A000023"))["terms"]

    def probe(value, cursor):
        ground = f"(program (return (int {value})))"
        return json.loads(reader.indexed_visible(path, "A000023", ground, terms, cursor, 1))

    before = json.loads(_native.tested_stats())["visible"]
    exe, score, first = probe(wide, 0)
    other, _, second = probe(wide, 15)
    repeated, = json.loads(_native.visible_batch([(f"(program (return (int {wide})))", terms)]))
    assert repeated == [exe, score]
    after = json.loads(_native.tested_stats())["visible"]
    assert after["score_computations"] - before["score_computations"] == 1
    assert after["completed_calls"] - before["completed_calls"] == len(terms)
    assert reader.visible_evaluations == 1
    assert score["exact"] == 0 and first["truncated"] == 5
    assert first["examined"] == second["examined"] == 16
    assert first["hits"] != second["hits"] and exe == other
    other, _, different = probe(17, 1)
    assert other["wasm"] == exe["wasm"] and other["literals"] != exe["literals"]
    assert different["hits"][0][1] == ["A000022"]
    assert probe(18, 0)[0] is None
    # Point one genuine hash bucket at an entry with different visible values.
    raw = wide.encode()
    key = hashlib.sha256((len(raw).to_bytes(8, "big") + raw) * 3).digest()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE members SET entry='A000022' WHERE digest=? AND ordinal=0", (key,))
    assert "A000022" not in probe(wide, 0)[2]["hits"][0][1]


def test_visible_cache_distinguishes_terms_and_evicts_oldest(catalog, tmp_path):
    _native.clear_tested()
    root = catalog({"A000001": [(i, i) for i in range(8)], "A000002": [(i, 0) for i in range(8)]})
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), tmp_path, reader.revision, lambda: False)
    a, b = [json.loads(reader.prompt(entry)) for entry in ("A000001", "A000002")]

    def probe(prompt, ground=IDENTITY):
        return json.loads(reader.indexed_visible(path, prompt["entry"], ground, prompt["terms"], 0, 1))

    first = probe(a)
    assert first[1]["exact"] == len(a["terms"])
    assert probe(b)[1]["exact"] < len(b["terms"])
    for value in range(30):
        probe(a, f"(program (return (int {value})))")
    assert probe(a) == first and reader.visible_evaluations == 32
    probe(a, "(program (return (int 30)))")
    assert probe(a) == first and reader.visible_evaluations == 34


def test_second_layout_reuses_shared_indices_and_isolates_failed_indices(catalog, tmp_path):
    root = catalog({"A000001": [(i, 55) for i in [-1, 2, 4, 7, 9, 13]],
                    "A000002": [(i, i) for i in [2, 3, 4, 6, 9, 10]]})
    dest = tmp_path / "state"
    dest.mkdir()
    reader = _native.CatalogReader(str(root))
    path, _ = prepare_index(str(root), dest, reader.revision, lambda: False)
    a = json.loads(reader.prompt("A000001"))
    ground = "(program (return (to_bigint (to_control $index))))"
    for serial in (63, 64):
        exe, _, report = json.loads(reader.indexed_visible(path, a["entry"], ground, a["terms"], 8, serial))
        assert report["failed_layouts"] == 1 and report["same_probes"] == 0
        assert report["extra_indices"] == report["alternate_probes"] == int(serial == 64)
        assert bool(exe) == (serial == 64)
        if exe:
            assert report["hits"][0][1] == ["A000002"]


def test_index_interruption_retry_and_revision_rebuild(catalog, tmp_path):
    root = catalog({"A000001": [(0, 1), (1, 1)], "A000002": [(0, 1)]})
    dest = tmp_path / "state"
    dest.mkdir()
    with pytest.raises(InterruptedError):
        prepare_index(str(root), dest, "pinned-fixture", lambda: True)
    assert not (dest / "visible-index.sqlite").exists()
    path, info = prepare_index(str(root), dest, "pinned-fixture", lambda: False)
    assert (info["indexed_ids"], info["invalid_rows"]) == (1, 1)
    assert prepare_index(str(root), dest, "pinned-fixture", lambda: True) == (path, info)
    fresh = catalog({"A000003": [(0, 3), (1, 3)]}, name="fresh", revision="different", source="missing")
    assert prepare_index(str(fresh), dest, "different", lambda: False)[1]["revision"] == "different"
    with sqlite3.connect(fresh / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=json_remove(result, '$.projections')")
    (fresh / "snapshot.json").write_text('{"commit":"unavailable"}')
    with pytest.raises(ValueError, match="retryable catalog read"):
        prepare_index(str(fresh), dest, "unavailable", lambda: False)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT revision FROM metadata").fetchone()[0] == "different"


@pytest.mark.parametrize("check_workers", [1, 4])
def test_optional_checker_fairness_with_both_queues_ready(check_workers, monkeypatch):
    assigned = []

    # Keep the real dispatch and collection path, suppress only the write.
    def send(self, slot, stage):
        assigned.extend([stage] * len(slot.active))

    monkeypatch.setattr(Workers, "_send", send)
    with closing(Workers(None, check_workers=check_workers)) as worker:
        for i in range(40):
            worker.submit("visible" if i < 32 else "cross_admit", {"cursor": i})
        for _ in range(6):
            worker.dispatch()
            for slot in worker.slots:
                while slot.active:
                    worker.receive(slot, "done", [None], 1000)
    assert assigned[:27] == (["visible"] * 8 + ["cross_admit"]) * 3


def test_fanout_capacity_and_pending_keys_include_the_binding(catalog, tmp_path):
    from oeis_learn.attribution import origin

    rows = [(n, 3 * max(n, 0)) for n in range(-9, 11)]
    entries = {f"A{i:06}": rows for i in range(1, 19)}
    root = catalog(entries)
    structure = "(program (return (select (le $index (int 0)) (int 0) (mul $index (param.get p0)))))"
    with Run(root, tmp_path / "state", "cpu", cross_target_mode="full") as run:
        prompt = json.loads(run.reader.prompt("A000018"))
        for binding in ("2", "2", "3", "4"):
            # All bindings agree throughout the ten nonpositive visible positions.
            ground = _native.validate_assignment(structure, [binding])
            fit = dict(structure=structure, ground=ground, assignment=[binding], outcome="fitted")
            run.submit(prompt, structure, source="model", tags=origin("model"))
            job = dict(take_job(run.workers, "fast"), fit=fit)
            exe, score, probe = json.loads(run.reader.indexed_visible(
                run.workers.index_path, prompt["entry"], ground, prompt["terms"], 1, 1))
            run.accept_results([("visible", job, (exe, score, probe), None)])
        queued = [j for s, j in run.workers.pending() if s == "cross_admit"]
        assert len(queued) == 6 and run.match_metrics["fanout_skips"] > 0
        assert run.match_metrics["pending_skips"] >= 4 and run.match_metrics["capacity_skips"] > 0
        run.drain()
        assert run.match_metrics["checks_completed"] == 6 and run.archive.short == 1

    # With room for both reservations, distinct frozen bindings on the same
    # structure/recipient compete. Only the one matching the continuation passes.
    with Run(root, tmp_path / "other", "cpu", cross_target_mode="full") as run:
        for binding in ("2", "3", "3"):
            ground = _native.validate_assignment(structure, [binding])
            fit = dict(structure=structure, ground=ground, assignment=[binding], outcome="fitted")
            run.submit(prompt, structure, source="independent")
            job = dict(take_job(run.workers, "fast"), fit=fit)
            exe, _, probe = json.loads(run.reader.indexed_visible(
                run.workers.index_path, prompt["entry"], ground, prompt["terms"], 1, 1))
            probe["hits"] = [(prompt["terms"], ["A000001"])]
            run.accept_hits(job, exe, probe, [])
        assert run.workers.depth("cross_admit") == 2
        assert run.match_metrics["pending_skips"] == 1
        run.drain()
        assert run.archive.short == 1 and run.archive.entry_ids == ["A000001"]


def test_reservations_recover_a_full_historical_queue(catalog, tmp_path, monkeypatch):
    import os
    import signal

    entries = [f"A{i:06}" for i in range(1, 13)]
    root = catalog({entry: [(n, n) for n in range(40 if entry == entries[-2] else 100)] for entry in entries})
    state = tmp_path / "state"

    def hit(run, recipients):
        prompt = json.loads(run.reader.prompt(entries[0]))
        run.ordinal += 1
        fit, = json.loads(_native.fit_batch([(IDENTITY, prompt["terms"])], False))
        (exe, _), = json.loads(_native.visible_batch([(fit["ground"], prompt["terms"])]))
        run.accept_hits(dict(cursor=run.ordinal, fit=fit, prompt=prompt), exe,
                        dict(hits=[(prompt["terms"], recipients)], layouts={}), [])

    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as baseline:
        # Recreate an older save with eight general jobs already in flight.
        with monkeypatch.context() as patch:
            patch.setattr("oeis_learn.run.OPTIONAL_AUDIT_CAPACITY", 10)
            patch.setattr(baseline, "reserve_recipient_hits",
                          lambda hits, fit, room: [(terms, ids, False) for terms, ids in hits])
            hit(baseline, entries[1:5])
            hit(baseline, entries[5:9])
        assert baseline.workers.depth("cross_admit") == 8
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        workers = run.workers
        # Hold the successors outside the slot while collecting one actual audit.
        first, *inherited = take_handles(workers, "cross_admit", 8)
        workers.scheduler.submit("cross_admit", first)
        run.drain(learn=False)
        for handle in inherited:
            workers.scheduler.submit("cross_admit", handle)
        assert run.archive.entry_ids == [entries[1]] and workers.depth("cross_admit") == 7
        short = entries[-2]
        hit(run, [entries[1], entries[2], entries[3], entries[4], short, short, entries[-1]])
        assert workers.reserved_recipients == {short} and workers.depth("cross_admit") == 8
        reserved = waiting(workers, "cross_admit")[-1]
        assert reserved["prompt"]["entry"] == short and reserved["reserved"]
        assert run.match_metrics["capacity_skips"] >= 1 and run.match_metrics["pending_skips"] >= 4
        slot_index = next(i for i, s in enumerate(workers.slots) if s.lane == "check")
        slot = workers.slots[slot_index]
        os.kill(slot.process.pid, signal.SIGSTOP)
        os.waitpid(slot.process.pid, os.WUNTRACED)
        # Force the reserved job to be interrupted before it can start.
        for handle in take_handles(workers, "cross_admit", len(inherited)):
            workers.scheduler.submit("cross_admit", handle)
        workers.dispatch()
        assert not workers.cancel(slot_index) and workers.reserved_recipients == {short}
        pending = workers.pending()
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as baseline:
        assert baseline.workers.pending() == pending and baseline.workers.reserved_recipients == {entries[-2]}
        baseline.drain()
        assert not baseline.workers.reserved_recipients and baseline.match_metrics["checks_completed"] == 9
        assert sum(baseline.recipient_audits[k]["completed"] for k in ("general", "reserved")) == 9
        assert baseline.recipient_audits["reserved"]["submitted"] == 1
        assert baseline.recipient_audits["reserved"]["completed"] == 1
        assert (baseline.archive.full, baseline.archive.short) == (8, 1)
        assert baseline.worker_failures == 0


def test_transfer_matching_fallback_restores_work_and_credit(catalog, tmp_path, monkeypatch):

    line = "(program (return (add $index (param.get p0))))"
    data = {f"A{i:06}": [(n, n + offset) for n in range(100)]
            for i, offset in enumerate([3, 7, 7], start=1)}
    root, dest = catalog(data), tmp_path / "state"
    with closing(Run(root, dest, "cpu", archive_transfer=True, cross_target_mode="full")) as run:
        donor, target, other = run.page()
        run.submit(donor, line, source="independent")
        run.submit(target, "(program (return (int 0)))", source="model")
        run.drain(learn=False)
        monkeypatch.setattr(run.rng, "randrange", lambda n: 0)
        _, change, tags = run.edit_proposals([target], [0])[0]
        run.propose(target, *change, tags=tags, source="archive_transfer")
        while not run.workers.depth("cross_admit"):
            run.accept_results(run.workers.poll(.1))
            assert not run.worker_failures
        run.save()
        pending = run.workers.pending()
        assert run.match_metrics["checks_submitted"] == 1
        run.drain()
        run.save()
        after = saved_status(dest)
        assert after["strategy_metrics"]["by_strategy"]["independent"]["contributed_full"] == 3
    (dest / "generation-00000002.pt").unlink()
    with Run(root, dest, "cpu") as run:
        assert run.archive.generation == 1 and run.workers.pending() == pending
        assert run.tags.rows["transfer_refit"]["full_coverage"] == 0
        assert saved_status(dest, other["entry"])["first_solution"] is None
        run.drain()
        assert run.match_metrics["checks_completed"] == 1
        assert run.tags.summary() == after["strategy_metrics"]
    receipt = saved_status(dest, other["entry"])["first_solution"]
    assert (receipt["route"], receipt["operation"], receipt["parents"]) == ("cross_target", "transfer_refit", ["independent"])
    assert receipt["source_entry"] == target["entry"] and receipt["parent"]["entry"] == donor["entry"]
    assert replay(root, dest, other["entry"])[0]["outcome"] == "pass"


def test_first_hit_at_capacity_keeps_parent_and_later_binding_is_verified(catalog, tmp_path):
    entries = [f"A{i:06}" for i in range(1, 11)]
    rows = [(n, 3 * max(n, 0)) for n in range(-9, 11)]
    root = catalog(dict.fromkeys(entries, rows))
    dest = tmp_path / "state"
    target, source = entries[-2:]
    structure = "(program (return (select (le $index (int 0)) (int 0) (mul $index (param.get p0)))))"

    def hit(run, recipients, binding, producer):
        prompt = json.loads(run.reader.prompt(source))
        ground = _native.validate_assignment(structure, [binding])
        run.submit(prompt, structure, source=producer)
        job = take_job(run.workers, "fast")
        job["fit"] = dict(structure=structure, ground=ground, assignment=[binding], outcome="fitted")
        exe, _, probe = json.loads(run.reader.indexed_visible(
            run.workers.index_path, source, ground, prompt["terms"], job["cursor"], 1))
        terms, matches = probe["hits"][0]
        assert set(recipients) <= set(matches)
        probe["hits"] = [(terms, recipients)]
        counts = []
        run.accept_hits(job, exe, probe, counts)
        run.counts.update(counts)

    with Run(root, dest, "cpu", cross_target_mode="full") as run:
        hit(run, entries[:4], "2", "model")
        hit(run, entries[4:8], "2", "model")
        hit(run, [target], "2", "independent")
        assert run.match_metrics["capacity_skips"] == 3
        assert run.counts.total == 90 and run.workers.depth("cross_admit") == 6
        first = parent_choices(run.parents[target])[0]
        assert first["assignment"] == ["2"] and first["origin"]["operation"] == "independent"
        prompt = json.loads(run.reader.prompt(source))
        miss = "(program (return (int 1)))"
        run.submit(prompt, miss)
        ordinary = take_job(run.workers, "fast")
        fit, = json.loads(_native.fit_batch([(miss, prompt["terms"])], False))
        run.accept_results([("fast", ordinary, fit, None)])
        pending = run.workers.pending()
        assert run.workers.depth("visible") == 1

    with Run(root, dest, "cpu", cross_target_mode="full", fast_workers=2, check_workers=4) as run:
        assert sum(slot.lane == "fast" for slot in run.workers.slots) == 2
        assert sum(slot.lane == "check" for slot in run.workers.slots) == 4
        assert run.workers.pending() == pending and run.workers.depth("cross_admit") == 6
        assert [p["settings"]["fast_workers"] for p in run.settings_history] == [1, 2]
        assert [p["settings"]["check_workers"] for p in run.settings_history] == [2, 4]
        pool = run.parents[target]
        assert pool.perfect and parent_choices(pool) == [first]
        run.drain(learn=False)
        assert not run.archive.entry_ids
        # Equal visible matches keep their original edit parent even if only the
        # later binding passes the reserved index. A duplicate must not
        # change the winner, witnesses or the order of tied bindings.
        original = pool.row(target)
        hit(run, [target], "2", "independent")
        assert pool.row(target) == original
        hit(run, [target], "3", "model")
        tied = pool.row(target)
        hit(run, [target], "3", "model")
        assert pool.row(target) == tied
        run.drain()
        assert run.match_metrics["exact_hits"] == 12 and run.match_metrics["pending_skips"] == 1
        assert run.counts.total == 90 and parent_choices(pool)[0] == first
        assert [p["assignment"] for p in parent_choices(pool)] == [["2"], ["3"]]
    assert saved_status(dest, target)["first_solution"]["operation"] == "model"
    # The two checkers can publish in either order. Both bindings must replay.
    bad, good = sorted(replay(root, dest, target), key=lambda row: row["matched"])
    assert (bad["outcome"], bad["matched"]) == ("mismatch", 10)
    assert bad["first_failure"] == dict(index="1", expected="3", actual="2", error=None)
    assert (good["outcome"], good["matched"]) == ("pass", 20)

def test_cross_target_reviews_archived_binding_under_current_rules(catalog, tmp_path):
    from oeis_learn.attribution import origin
    from oeis_learn.rewrite import review
    from oeis_learn.state import saved_status

    root = catalog({a: [(i, i) for i in range(24)] for a in ("A000001", "A000002")})
    state = tmp_path / "context"
    structure = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(structure, []))
    with Run(root, state, "cpu") as run:
        source, recipient = run.page()
        limits = dict(package, rules=dict(package["rules"], fuel=500_000))
        run.verified(review(run.reader, recipient, structure, [], limits, _native.guest_bytes(), rules=[]))
        for _ in range(2):
            run.ordinal += 1
            run.accept_hits(dict(cursor=run.ordinal, fit=dict(structure=structure, assignment=[]),
                                 prompt=source, origin=origin("independent")), package,
                            dict(hits=[(recipient["terms"], [recipient["entry"]])], layouts={}), [])
            run.drain(learn=False)
        run.submit(recipient, structure, tags=origin("model"))
        run.drain(learn=False)
        assert run.match_metrics["checks_submitted"] == 2
        assert len(run.archive.training_rows[recipient["entry"]]) == 2
    items = saved_status(state, recipient["entry"])["qualifications"]
    assert sum(item["rewrite"]["disposition"] == "identical" for item in items) == 1
    assert sum(item["rewrite"]["disposition"] != "identical" for item in items) == 3


def test_shared_execution_stops_per_recipient_and_preserves_comparison(catalog):
    indices = list(range(-4, 36))
    first, second = "A000001", "A000002"
    root = catalog({first: [(i, i + (i == 21)) for i in indices], second: [(i, i) for i in indices]})
    reader = _native.CatalogReader(str(root))
    guest = _native.guest_bytes()
    structure = "(program (return (add $index (param.get p0))))"
    exact, shifted = [_native.frozen_package(structure, [value]) for value in ("0", "1")]
    limited = json.loads(exact)
    limited["rules"]["fuel"] = 1
    cases = [(first, exact), (second, exact), (second, shifted), (second, json.dumps(limited))]

    def qualify(case):
        entry, executable = case
        return json.loads(reader.qualify(entry, reader.revision, executable, guest))

    controls = []
    for case in cases:
        _native.clear_indexed()
        controls.append(qualify(case))
    assert [q["stop_reason"] for q in controls] == ["mismatch", "source_end", "mismatch", "fuel_exhausted"]
    assert controls[0]["first_failure"]["index"] == "21" and controls[0]["executed"] == 26
    assert controls[1]["eligible"] and controls[1]["executed"] == 40
    assert controls[2]["first_failure"]["actual"] == "-3"
    for order in (range(4), reversed(range(4))):
        _native.clear_indexed()
        for index in order:
            assert qualify(cases[index]) == controls[index]
        # Both recipients stopped by 35. A rewrite may first diverge later.
        candidate = _native.frozen_package(
            "(program (return (select (eq $index (param.get p0)) (int 0) $index)))", ["41"])
        compared = json.loads(_native.compare_frozen(exact, candidate, guest, list(map(str, range(-4, 50)))))
        assert compared["disposition"] == "rejected" and compared["executed"] == 46
        assert [x["index"] for x in compared["first_difference"]] == ["41", "41"]


def test_reserved_recipients_repeated_across_restart_keep_single_credit(catalog, tmp_path):
    from oeis_learn.attribution import origin

    source, *targets = [f"A{i:06}" for i in range(1, 6)]
    root = catalog({aid: [(i, i + (i == 28 and aid == targets[0])) for i in range(40)]
                    for aid in [source, *targets]})
    state = tmp_path / "resume"
    executable = json.loads(_native.frozen_package(IDENTITY, []))

    def hit(run):
        prompt = json.loads(run.reader.prompt(source))
        assert len(prompt["terms"]) == 20
        run.ordinal += 1
        job = dict(cursor=run.ordinal, fit=dict(structure=IDENTITY, assignment=[], ground=IDENTITY, outcome="fitted"),
                   prompt=prompt, origin=origin("independent"))
        counts = []
        run.accept_hits(job, executable, dict(hits=[(prompt["terms"], targets)], layouts={}), counts)
        run.counts.update(counts)

    with Run(root, state, "cpu", check_workers=1) as run:
        hit(run)
        hit(run)
        assert run.workers.reserved_recipients == set(targets[:2])
        assert run.match_metrics["pending_skips"] == 4
        pending = run.workers.pending()
        assert len(pending) == 4
    with Run(root, state, "cpu", check_workers=1) as run:
        assert run.workers.pending() == pending
        run.drain(learn=False)
        assert set(run.archive.entry_ids) == set(targets[1:])
    with Run(root, state, "cpu", check_workers=2) as run:
        hit(run)
        run.drain(learn=False)
        assert run.match_metrics["checks_completed"] == 8
        assert run.tags.rows["independent"]["first_short"] == 3
        assert sum(len(rows) for rows in run.archive.training_rows.values()) == 3
    for aid in targets:
        rows = saved_status(state, aid)["qualifications"]
        assert len(rows) == 2
        assert sum(row["representative"] for row in rows) == int(aid != targets[0])
        assert rows[0]["qualification"] == rows[1]["qualification"]


def test_native_admission_meters_coverage_separately_from_execution(catalog):
    from oeis_learn.workers import audit_job

    ids = ["A000001", "A000002"]
    root = catalog({e: [(i, i + (i == 21 and e == ids[0])) for i in range(40)] for e in ids})
    reader = _native.CatalogReader(str(root))
    jobs = [dict(prompt=json.loads(reader.prompt(e)), fit=dict(structure=IDENTITY, assignment=[]),
                 executable=json.loads(_native.frozen_package(IDENTITY, []))) for e in ids]
    isolated = []
    try:
        for job in jobs:
            _native.clear_indexed()
            isolated.append(audit_job(reader, job)[0]["qualification"])
            assert _native.indexed_work() == (0, isolated[-1]["executed"])
        _native.clear_indexed()
        shared = [audit_job(reader, job)[0]["qualification"] for job in jobs]
        assert _native.indexed_work() == (22, 40)
        assert shared == isolated and [q["executed"] for q in shared] == [22, 40]
    finally:
        _native.clear_indexed()


@pytest.mark.parametrize("mode, hits, audits", [("full", 1, 1), ("visible-only", 1, 0), ("disabled", 0, 0)])
def test_cross_target_modes_keep_direct_checks_and_resume(catalog, tmp_path, mode, hits, audits):
    rows = [(i, i) for i in range(-7, 24)]
    root = catalog({"A000001": rows, "A000002": rows})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu", cross_target_mode=mode) as run:
        run.submit(run.page()[0], IDENTITY, source="independent")
        run.drain()
        assert run.match_metrics["exact_hits"] == hits
        assert run.match_metrics["checks_submitted"] == run.match_metrics["checks_completed"] == audits
        assert run.match_metrics.get("policy_skips", 0) == hits - audits
        assert ("A000002" in run.parents) == bool(hits)
        assert set(run.archive.entry_ids) == ({"A000001", "A000002"} if audits else {"A000001"})
        assert run.progress()["cross_target_mode"] == mode
        if mode == "visible-only":
            assert run.settings_history[-1]["settings"]["cross_target_mode"] == mode
    with Run(root, dest, "cpu", cross_target_mode="full") as run:
        assert run.progress()["cross_target_mode"] == "full"
        if hits:
            assert run.parents["A000002"].perfect
        assert run.match_metrics.get("policy_skips", 0) == hits - audits


def test_cli_cross_target_default_modes_and_full_shortcut(tmp_path):
    from unittest.mock import patch
    from oeis_learn import cli

    base = ["run", "--state", str(tmp_path), "--catalog", "unused", "--device", "cpu"]
    with patch("oeis_learn.run.dispatch_command", return_value=0) as call:
        cli.main(base)
        assert call.call_args.args[0].cross_target_mode == "disabled"
        for mode in ("full", "visible-only", "disabled"):
            cli.main(base + ["--cross-target-mode", mode])
            assert call.call_args.args[0].cross_target_mode == mode
        cli.main(base + ["--cross-target-matching"])
        assert call.call_args.args[0].cross_target_mode == "full"
        with pytest.raises(SystemExit):
            cli.main(base + ["--cross-target-mode", "disabled", "--cross-target-matching"])


def test_qualification_draws_follow_the_installed_row(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.attribution import CROSS, origin
    from oeis_learn.rewrite import review

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    branch = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"

    def replay(mode):
        monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
        state = tmp_path / mode
        with closing(Run(root, state, "cpu", seed=73)) as run:
            prompt, = run.page()
            statements = []
            for db in (run.archive.db, run.archive.staging):
                db.set_trace_callback(lambda sql: statements.append(sql.split()[0]))

            def publish(stage, source, *args):
                exe = json.loads(_native.frozen_package(source, list(args)))
                evidence = review(run.reader, prompt, source, list(args), exe, _native.guest_bytes(), rules=[])
                tags = origin("model")
                if stage == "cross_admit":
                    tags.update(route=CROSS, source_entry="A000002", source_cursor=1)
                run.workers.publish_audit(stage, dict(origin=tags), evidence)

            def report():
                capsys.readouterr()
                run.report()
                return json.loads(capsys.readouterr().out)

            publish("admit", branch, "40", "2")
            initial = report()
            publish("cross_admit", branch, "40", "2")  # unchanged
            run.update_learner(1)
            publish("cross_admit", branch, "40", "1")  # replace with an equal-valued row
            run.update_learner(1)
            interim = report()
            run.save()  # The live row keeps its owner across a periodic publication.
            publish("admit", branch, "40", "2")  # cannot steal credit from the replacement
            run.update_learner(1)
            publish("admit", IDENTITY)
            publish("cross_admit", "(program (return (int 0)))")
            final = report()
            if mode == "summary":
                assert initial["profile_draws"] == dict(report=0, admit={}, cross_admit={})
                assert interim["profile_draws"] == dict(report=1, admit={"0": 1}, cross_admit={"1": 1})
                assert final["profile_draws"] == dict(report=2, admit={}, cross_admit={"1": 1})
                counts = final["coordinator_timing"]["counters"]
                assert counts["admit.eligible"] == 3
                assert counts["admit.first"] == counts["admit.alternative"] == counts["admit.unchanged"] == 1
                assert counts["cross_admit.eligible"] == 2
                assert counts["cross_admit.ineligible"] == 1
                assert counts["cross_admit.replacement"] == counts["cross_admit.unchanged"] == 1
                live = run.archive.training_rows[prompt["entry"]]
                assert set(run.timing.qualifications.installed) == set(map(id, live))
            else:
                assert "profile_draws" not in final and run.timing.qualifications is None
            assert final["training_metrics"]["examples"] == 3
            assert "profile_draws" not in run.progress()
            outcome = (statements.copy(), run.archive.examples, run.events.snapshot(), run.learning_rng.getstate())
            run.save()
        with closing(Run(root, state, "cpu")) as run:
            run.update_learner(1)
            if mode == "summary":
                assert report()["profile_draws"] == dict(report=0, admit={}, cross_admit={})
        return outcome

    assert replay("summary") == replay("0")


def test_recipient_capacity_across_reports(monkeypatch):
    from oeis_learn import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY
    from oeis_learn.timing import CoordinatorTiming

    timing = CoordinatorTiming("summary")
    monkeypatch.setattr("oeis_learn.attribution.monotonic_ns", lambda: now)
    with closing(Workers(None, timing=timing)) as workers:
        now = 10
        jobs = [dict(prompt=dict(entry=i), fit=dict(structure=IDENTITY, assignment=[]),
                     reserved=i < DISCOVERY_ALLOCATIONS["reserved_recipient_slots"])
                for i in range(OPTIONAL_AUDIT_CAPACITY)]
        for job in jobs[1:]:
            workers.track_audit("cross_admit", job, 1)
        now = 20
        workers.track_audit("cross_admit", jobs[0], 1)
        now = 25
        timing.qualifications.report()
        assert timing.counters["recipient.capacity_full_ns"] == 5
        assert timing.counters["recipient.general_full_ns"] == 15
        now = 40
        workers.track_audit("cross_admit", jobs[0], -1)
        workers.track_audit("cross_admit", jobs[-1], -1)
        now = 60
        timing.qualifications.report()
        assert timing.counters["recipient.capacity_sample_ns"] == 35
        assert timing.counters["recipient.capacity_full_ns"] == 20
        assert timing.counters["recipient.general_full_ns"] == 30
