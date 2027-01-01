"""Current proposal replay uses visible inputs and the actual supporting binding."""

from contextlib import closing
import hashlib
import json
import random
import zlib

import pytest

from fixtures.drivers import drain_checks, drain_run, next_page, open_groups
from oeis_learn import _native, attribution, compact, evidence, matching
from oeis_learn.run import Run
from oeis_learn.tested import encode
from oeis_learn.workers import fit_inputs


CAST = "(program (return (to_bigint (to_control (param.get p0)))))"
SLOT = "(program (return (param.get p0)))"
IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"
CURRENT = dict(fast_workers=1, solver_workers=1, check_workers=1, seed=17)


def test_original_traps_survive_retained_and_donor_refits(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, 2) for i in range(40)], "A000002": [(i, -1) for i in range(40)],
                    "A000003": [(i, 2**32) for i in range(40)]})
    with Run(root, tmp_path / "state", "cpu", archive_transfer=True, **CURRENT) as run:
        first, second, _ = next_page(run)
        archive = run.archive
        args = dict(run="import", cursor=1, entry=second["entry"], solver="fixed",
                    model_version=0, policy="fixed", origin=attribution.origin("model"),
                    rng_ref="fixture", structure=CAST, assignment=["2"])
        # A cross-recipient donor is first supported by a higher-sorting run.
        archive.enqueue([args])
        drain_run(run, learn=False)
        archive.enqueue([dict(args, run="earlier", entry=first["entry"], origin=attribution.origin("independent"))])
        drain_run(run, learn=False)
        donor = archive.donor_parent(first["entry"], SLOT)
        assert donor["origin"]["route"] == attribution.CROSS
        assert donor["origin"]["operation"] == "model"

        # Exercise a retained selected candidate independently of live
        # retention of unsimplified visible originals.
        batch = matching.FittedBatch(archive.index, archive.snapshot)
        batch.register(**args)
        group, = open_groups(batch)
        assert group.binding["structure"] == SLOT
        run.parents.clear()
        for entry, fit, score, tags, proposal, encode in matching.visible_parents(
                archive.index, group.proposals, group.advance(100)):
            run.record_visible(entry, fit, score, tags, proposal["cursor"], encode)
        monkeypatch.setattr(run.allocation, "transfer", lambda **kwargs: False)
        monkeypatch.setattr(run.rng, "random", lambda: 0.)
        _, parent, tags = run.edit_proposals([first], [0])[0]
        monkeypatch.setattr(run.allocation, "transfer", lambda **kwargs: True)
        _, direct, transferred = run.edit_proposals([second], [0])[0]
        assert transferred["parents"] == [attribution.CROSS, "model"]
        assert transferred["parent_proposal"] == donor["proposal"]
        assert transferred["parent"] == attribution.reference(first["entry"], SLOT, ["2"])
        for structure, source in ((parent[0], tags), (direct[0], transferred)):
            assert structure == CAST
            refit = source["refit"]
            assert refit["slot_map"] == [0] and refit["preconditions"]["assignment"] == ["2"]
            assert "cast-round-trip" in refit["trace"]
            for value in ("-1", str(2**32)):
                new = matching.FittedBatch(archive.index, archive.snapshot)
                request = dict(args, run="child", assignment=[value], origin=source, structure=structure)
                with pytest.raises(ValueError, match="refit"):
                    new.register(**dict(request, structure=SLOT))
                new.register(**request)
                actual, = open_groups(new)
                assert actual.binding["structure"] == CAST
                assert actual.proposals[0]["rewrite"]["preconditions"]["assignment"] == [value]
                selected = json.dumps(actual.binding["executable"])
                out, = json.loads(_native.execute_frozen(selected, _native.guest_bytes(), ["0"]))
                assert out["outcome"] == "invalid_operation"
                assert not actual.advance(100)["survivors"]
        # The same slot proposed independently is a genuine new program.
        standalone = matching.FittedBatch(archive.index, archive.snapshot)
        standalone.register(**dict(args, structure=SLOT, assignment=["-1"]))
        assert next(open_groups(standalone)).advance(100)["survivors"] == [second["entry"]]


def test_saved_retry_replays_edit_and_constraints_in_reverse_order(catalog, tmp_path, monkeypatch):
    # Four stored terms give two visible terms. Both proper subsets fit.
    root = catalog({"A000001": [(i, i) for i in range(4)], "A000002": [(i, i + 10) for i in range(4)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", **CURRENT) as run:
        prompts = next_page(run)
        assert [len(p["terms"]) for p in prompts] == [2, 2]
        for prompt in prompts:
            run.submit(prompt, IDENTITY)
        drain_run(run, learn=False)
        monkeypatch.setattr(run.allocation, "stateful", lambda: False)
        monkeypatch.setattr(run, "edit_input", lambda prompt, parent: (IDENTITY, len(prompt["terms"]), 5, False))
        edits = run.edit_proposals(prompts, range(len(prompts)))
        for prompt, change, tags in edits.values():
            assert change[0] == SLOT
            run.propose(prompt, *change, source="edit", tags=tags)
        # Before retry records, a pending job held only this flag and the subset.
        run.submit(prompts[0], SLOT, subset=[0], tags=dict(attribution.origin("model"), retry=True))
        drain_run(run, learn=False)
    with Run(root, state, "cpu", **CURRENT) as run:
        legacy, = run.archive.db.execute("""
            SELECT data FROM fitted_proposals WHERE json_extract(data,'$.origin.operation')='model'
            AND json_extract(data,'$.origin.retry')""").fetchone()
        restored = json.loads(legacy)["fit_inputs"]["retry"]
        assert restored["legacy"] and restored["seed"] is None and restored["subset"] == [0]
        rows = [json.loads(data) for data, in run.archive.db.execute("""
            SELECT data FROM fitted_proposals WHERE json_extract(data,'$.origin.operation')='expression_mutation'
            ORDER BY json_extract(data,'$.cursor') DESC""")]
        assert len(rows) == 2
        jobs = []
        for row in rows:
            inputs = row["fit_inputs"]
            op = row["origin"]["operator"]
            assert op["kind"] == "expression" and op["seed"] == 5
            child, full = _native.edits([(op["structure"], len(row["prompt"]["terms"]), op["seed"], False)])[0]
            assert full == inputs["initial_subset"] and child == inputs["structure"] == row["structure"]
            assert inputs["solver_work_limit"] == run.solver_work_limit
            assert inputs["solver_fit_seconds"] == run.solver_fit_seconds
            assert inputs["retry"]["subset"] == inputs["subset"] and len(inputs["subset"]) == 1
            assert inputs["retry"]["outcome"] == "inconsistent"
            rng = random.Random(inputs["retry"]["seed"])
            assert sorted(rng.sample(full, rng.randrange(1, len(full)))) == inputs["subset"]
            assert row["rng_ref"].startswith("fit-inputs/v1/")
            jobs.append(dict(prompt=row["prompt"], structure=child, subset=inputs["subset"]))
        replayed = json.loads(_native.fit_batch(fit_inputs(jobs), False))
        assert [r["assignment"] for r in replayed] == [r["assignment"] for r in rows]


def test_buffered_proposals_keep_producing_versions_and_pending_mutations(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{i:06}": [(n, i*n) for n in range(24)] for i in range(1, 10)})
    state = tmp_path / "state"
    with Run(root, state, "cpu", archive_transfer=True, **CURRENT) as run:
        first = json.loads(run.reader.prompt("A000001"))
        run.submit(first, IDENTITY)
        drain_run(run, learn=False)
        monkeypatch.setattr(run.writer, "sample", lambda memory, padding, budgets: [IDENTITY] * len(budgets))
        run.decode_pages()
        old = run.proposal_version
        assert len(run.decoded_pages) == 2
        monkeypatch.setattr(run, "propose", lambda *args, **kwargs: None)
        run.release_page()
        run.update_learner(1)
        assert run.writer.version > old
        queued = dict(prompt=first, structure=IDENTITY, origin=attribution.origin("transfer_refit"))
        run.schedule_mutation(queued)

    with Run(root, state, "cpu", **CURRENT) as run:
        assert run.proposal_version == old < run.writer.version
        assert list(run.transfer_ready) == [queued]
        current = run.writer.version
        monkeypatch.setattr(run.writer, "sample", lambda memory, padding, budgets: [ZERO] * len(budgets))
        prompt, old_structure = run.decoded_pages[0][0]
        assert prompt["entry"] == "A000009" and old_structure == IDENTITY
        jobs = []
        monkeypatch.setattr(run.workers, "submit", lambda stage, job: jobs.append(job))
        run.release_page()
        assert [(j["proposal_source"], j["model_version"]) for j in jobs] == [
            ("model", old), ("independent", old)]
        assert jobs[0]["prompt"] == prompt and jobs[0]["structure"] == old_structure
        refreshed = run._sample_prompts([prompt])
        assert refreshed == [(prompt, ZERO)] and run.proposal_version == current
        run.update_learner(1)
        run.submit(prompt, ZERO, source="model")
        assert jobs[-1]["model_version"] == current < run.writer.version
        assert list(run.transfer_ready) == [queued]


def test_hidden_revision_cannot_select_refit_parent(catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.related import _archive_donors
    from oeis_learn import retained

    results = []
    for i in range(2):
        root = catalog({"A000001": [(n, 2) for n in range(40)],
                        "A000002": [(n, -1 - (n == 39) * i) for n in range(40)]}, f"c{i}")
        path = tmp_path / f"s{i}"
        with CurrentArchive(root, path) as arc:
            for j, structure in enumerate((CAST, SLOT)):
                if j:
                    arc.rules = ()
                arc.enqueue([dict(run="a", cursor=j, entry="A000001", solver="fast",
                                  model_version=0, policy="fixed", origin=attribution.origin("model"),
                                  rng_ref=str(j), structure=structure, assignment=["2"])])
                drain_checks(arc)
            assert arc.db.execute("SELECT count(*) FROM current_support").fetchone()[0] == 2
            arc.publish({}, {}, lambda: 0)
        with CurrentArchive(root, path) as arc:
            donors, _, ids = _archive_donors(arc.db, arc.snapshot)
            assert len(donors) == 1
            assert ids[donors[0].id] == arc.view.support["A000001", SLOT]
            parent = arc.donor_parent("A000001", SLOT)
            structure = retained.refit_request(parent, SLOT, {})
            rng = random.Random(5)
            results.append((structure, _native.edits([(structure, 20, rng.getrandbits(64), False)]), rng.getstate()))
    assert results[0] == results[1]


def test_malformed_fit_queue_restores_predecessor(catalog, tmp_path, monkeypatch):
    from fixtures.drivers import corrupt_publication
    from contextlib import closing
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    path = tmp_path / "state"
    with closing(Run(root, path, "cpu", **CURRENT)) as run:
        run.save()
        bundle = run.capture()
        bundle["pending_search"]["ready_fits"] = [{}]
        corrupt_publication(run, bundle, monkeypatch)
    from oeis_learn.state import saved_status
    assert saved_status(path)["save_generation"] == 1
    with closing(Run(root, path, "cpu", **CURRENT)) as run:
        assert run.archive.generation == 1 and not run.ready_fits
        assert run.archive.rejected[0][0] == 2


def test_pending_retry_without_seed_keeps_its_positions_and_read_ahead(catalog, tmp_path, monkeypatch):
    import hashlib
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "old-retry"
    with closing(Run(root, path, "cpu", **CURRENT)) as run:
        monkeypatch.setattr(run.writer, "sample", lambda memory, padding, budgets: [IDENTITY] * len(budgets))
        run.decode_pages()
        prompt, _ = run.decoded_pages[0][0]
        run.submit(prompt, SLOT, subset=[2], tags=dict(attribution.origin("model"), retry=True))
        saved = run.capture()
        del saved["retry_seed"]
        run.archive.publish(saved, run.progress(), run.elapsed)
    with closing(Run(root, path, "cpu", **dict(CURRENT, seed=369))) as run:
        assert not run.archive.rejected
        current = run.capture()
        assert current["pending_search"]["jobs"] == saved["pending_search"]["jobs"]
        assert current["catalog_order_cursor"] == saved["catalog_order_cursor"]
        assert current["allocation"] == saved["allocation"]
        assert run.rng.getstate() == saved["rng"]["search"]
        raw = json.dumps(saved["rng"]["search"], separators=(",", ":")).encode()
        assert run.retry_seed == hashlib.sha256(raw).hexdigest()
        drain_run(run, learn=False)
        data, = run.archive.db.execute("SELECT data FROM fitted_proposals").fetchone()
        inputs = json.loads(data)["fit_inputs"]
        assert inputs["initial_subset"] == list(range(len(prompt["terms"])))
        assert inputs["retry"] == dict(legacy=True, subset=[2], seed=None, stage=None, outcome=None)


def test_subset_retries_paired_across_runs_completion_order_and_restore(catalog, tmp_path, monkeypatch):
    from contextlib import closing

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    results = []
    for n in range(3):
        path = tmp_path / str(min(n, 1))
        with closing(Run(root, path, "cpu", **dict(CURRENT, seed=17 if n < 2 else 789))) as run:
            if n == 1:
                run.rng.random()
                run.save()
            prompt = json.loads(run.reader.prompt("A000001"))
            jobs = [dict(prompt=prompt, cursor=i, subset=list(range(20)), origin=attribution.origin("model"),
                         model_version=0, structure=SLOT) for i in range(1, 5)]
            emitted = {}
            order = reversed(jobs) if n else jobs
            before = run.rng.getstate()
            monkeypatch.setattr(run.workers, "submit", lambda stage, job: emitted.update(
                {job["cursor"]: job["fit_retry"]}))
            run.accept_results([("fast", j, dict(outcome="inconsistent"), None) for j in order])
            assert run.rng.getstate() == before
            results.append(emitted)
            initial = list(range(20))
            for seed in (emitted[1]["seed"], f"{run.run_id}/1/retry"):
                rng = random.Random(seed)
                chosen = sorted(rng.sample(initial, rng.randrange(1, len(initial))))
                retry = dict(emitted[1], seed=seed, subset=chosen)
                inputs = dict(structure=SLOT, initial_subset=initial, subset=chosen, retry=retry,
                              solver_fit_seconds=run.solver_fit_seconds, solver_work_limit=run.solver_work_limit,
                              fast_only=False, retry_position=None)
                row = dict(run=run.run_id, cursor=1, entry=prompt["entry"], model_version=0,
                           structure=SLOT, assignment=None, policy=run.allocation.identity, rng_ref=None,
                           solver="fast", origin=dict(attribution.origin("model"), retry=True), fit_inputs=inputs)
                def check():
                    archive = run.archive
                    matching.validate_ready_fits(archive.db, archive.index, archive.snapshot,
                                                [row], run.run_id, 1, set(), 0,
                                                run.allocation.identity, retry_seed=run.retry_seed)
                check()
                retry["subset"] = inputs["subset"] = initial
                with pytest.raises(ValueError, match="retry subset"):
                    check()
    assert len(results[0]) == 4 and results[0] == results[1] == results[2]


def test_completed_fit_constraints_and_duplicate_cursors(catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    with CurrentArchive(root, tmp_path / "state") as arc:
        exe = json.loads(_native.frozen_package(IDENTITY, []))
        converted = dict(run="r", cursor=2, entry="A000001", solver="admit", model_version=3,
                         policy="converted-fit/v1", origin=attribution.origin("model"),
                         rng_ref="r/2", structure=IDENTITY, assignment=[], executable=exe)
        def validate(rows, pending=()):
            matching.validate_ready_fits(arc.db, arc.index, arc.snapshot, rows, "r", 2, set(pending), 3, "normal")
        validate([converted])
        with pytest.raises(ValueError):
            validate([converted], [2])
        with pytest.raises(ValueError):
            validate([converted, converted])
        with pytest.raises(ValueError, match="policy"):
            validate([dict(converted, policy="alien")])
        for change in (dict(assignment=None), dict(run="other"), dict(model_version=4),
                       dict(entry="A000007"), dict(executable=dict(exe, rules=dict(exe["rules"], fuel=0)))):
            with pytest.raises((ValueError, KeyError)):
                validate([dict(converted, **change)])


def test_two_settled_origins_keep_both_mutations_and_revoked_edits_reopen_original(catalog, tmp_path, monkeypatch):
    from contextlib import closing
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    with closing(Run(root, tmp_path / "state", "cpu", **CURRENT)) as run:
        prompt = next_page(run)[0]
        proposals = [dict(run="r", cursor=i, entry=prompt["entry"], solver="fast", model_version=0,
                          policy="fixed", origin=attribution.origin("transfer_refit"),
                          rng_ref=str(i), structure=CAST, assignment=["2"]) for i in (1, 2)]
        run.archive.enqueue(proposals)
        drain_checks(run.archive)
        recorded = []
        original = run.record_visible

        def record(*args):
            recorded.append(args[4])
            original(*args)
        monkeypatch.setattr(run, "record_visible", record)
        run.accept_results([])
        assert recorded == [1, 2]
        assert len(run.transfer_ready) == 2
        run.transfer_ready.clear()
        parent = run.parents[prompt["entry"]].choose(run.rng)
        assert parent["structure"] == SLOT
        run.archive.revoked.add((parent["refit"]["version"], "cast-round-trip"))
        starts = []
        def edit(_, parent):
            starts.append(parent["structure"])
            return parent["structure"], 20, 5, False
        monkeypatch.setattr(run, "edit_input", edit)
        monkeypatch.setattr(run.allocation, "transfer", lambda **kwargs: False)
        for stateful in (False, True):
            monkeypatch.setattr(run.allocation, "stateful", lambda: stateful)
            run.edit_proposals([prompt], [0])
        assert starts == [CAST, CAST]


def test_hidden_failures_and_check_order_leave_visible_edits_and_donors_unchanged(catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn import retained

    observed = []
    for arm, failure in enumerate((21, 37)):
        root = catalog({
            "A000001": [(n, n + (n == 2) + (n == failure)) for n in range(40)],
            "A000002": [(n, n) for n in range(40)],
            "A000003": [(n, n + (n == failure)) for n in range(40)],
        }, name=f"c{arm}")
        with CurrentArchive(root, tmp_path / f"o{arm}") as arc:
            args = dict(run="visible", entry="A000001", solver="fast", model_version=0,
                        policy="fixed", origin=attribution.origin("model"), structure=IDENTITY,
                        assignment=[], rng_ref="fixture")
            for cursor in (1, 2):
                arc.enqueue([dict(args, cursor=cursor)])
                # Warm the repeat only in one arm. The same admissions yield
                # the same visible delivery order despite different checks.
                if not arm:
                    drain_checks(arc)
            drain_checks(arc)
            arc.refresh()
            assert arc.entry_ids == ["A000002"]
            donor = arc.donor_parent("A000002", IDENTITY)
            outputs, parents, rng = [], {}, random.Random(22)
            for proposals, delta in arc.deliveries():
                for entry, fit, score, tags, proposal, encode in matching.visible_parents(
                        arc.index, proposals, delta):
                    outputs.append((entry, score, proposal["cursor"]))
                    retained.remember(parents, entry, fit, score, tags, encoder=encode)
            parent = parents["A000001"].choose(rng)
            assert parent["score"]["match_mask"] == [True, True, False] + [True] * 17
            edit = _native.edits([(parent["structure"], 20, rng.getrandbits(64), False)])
            subset = sorted(rng.sample(range(20), rng.randrange(1, 20)))
            observed.append((outputs, donor, parent, edit, subset, rng.getstate()))
    assert observed[0] == observed[1]


def request(cursor, *, assignment="2", run="trial"):
    key = evidence.receipt_key("proposal/v1", run.encode(), str(cursor).encode())
    # Distinct original parameter bindings may simplify to one selection.
    original = dict(structure="(program (return (mul (param.get p0) (int 0))))",
                    assignment=[assignment])
    selected = dict(structure=ZERO, assignment=[])
    return key, encode(dict(run=run, cursor=cursor, id=key, rewrite=dict(original=original, selected=selected)))


def submit(db, rows, failed=False):
    with compact.publication_transaction(db):
        return _native.admit_proposals(db, rows, failed)


@pytest.mark.parametrize("binary", [False, True])
def test_failed_receipt_after_move_requires_the_original_bytes_and_outcome(tmp_path, binary):
    source = tmp_path / "source"
    failed = request(1, assignment="77")
    with closing(_native.Store(source)) as db:
        db.initialize_work()
        if binary:
            compact.enable_live_trial(db, receipts=True)
        assert submit(db, [failed], failed=True) == [True]
    moved = tmp_path / "relocated"
    source.rename(moved)
    with closing(_native.Store(moved)) as db:
        db.initialize_work()
        assert submit(db, [failed], failed=True) == [False]
        with pytest.raises(ValueError, match="conflicting proposal"):
            submit(db, [failed], failed=False)
        original, = db.execute("SELECT failed FROM proposals_seen").fetchone()
        assert zlib.decompress(original) == failed[1]
        encoded = zlib.compress(failed[1], 9)
        assert encoded != original and zlib.decompress(encoded) == failed[1]
        for changed in (encoded, original[:-1], None):
            db.execute("UPDATE proposals_seen SET failed=?", (changed,))
            with pytest.raises(ValueError, match="conflicting proposal"):
                submit(db, [request(2), failed], failed=True)
            assert not compact.proposal_seen(db, request(2)[0])
        db.execute("UPDATE proposals_seen SET failed=?", (original,))
        assert submit(db, [failed], failed=True) == [False]


@pytest.mark.parametrize("binary", [False, True])
def test_delivery_round_trip_and_conflicts(tmp_path, binary):
    path = tmp_path / "work"
    first, second, third = request(70), request(2, assignment="7"), request(2, run="next")
    with closing(_native.Store(path)) as db:
        db.initialize_work()
        if binary:
            compact.enable_live_trial(db, receipts=True)
        assert submit(db, [first, second, first]) == [True, True, False]
        assert submit(db, [third], True) == [True]
        with pytest.raises(ValueError, match="nonempty"):
            compact.enable_live_trial(db, receipts=True)
    with closing(_native.Store(path)) as db:
        db.initialize_work()
        assert submit(db, [first, second]) == [False, False]
        assert submit(db, [third], True) == [False]
        for changed, failed in [(request(70, assignment="3"), False), (first, True),
                                (third, False), ((second[0], first[1]), False), ((first[0].upper(), first[1]), False),
                                (request(2, assignment="3", run="next"), True)]:
            with pytest.raises(ValueError, match="conflicting proposal"):
                submit(db, [request(4), changed], failed)
        # Even the first insert in each rejected batch rolled back.
        order = "ordinal" if binary else "rowid"
        rows = db.execute(f"SELECT id,digest,failed FROM proposals_seen ORDER BY {order}").fetchall()
        expected = []
        for key, raw in (first, second, third):
            packed = zlib.compress(raw, 1)
            digest = hashlib.sha256(packed)
            expected.append((bytes.fromhex(key) if binary else key,
                             digest.digest() if binary else digest.hexdigest(),
                             packed if key == third[0] else None))
        assert rows == expected
        for key, *_ in rows:
            assert compact.proposal_seen(db, key.hex() if binary else key)
        assert not compact.proposal_seen(db, request(4)[0])
        db.execute("UPDATE proposals_seen SET failed=x'00' WHERE failed IS NOT NULL")
        with pytest.raises(ValueError, match="conflicting proposal"):
            submit(db, [third], True)


@pytest.mark.parametrize("change", [
    "DROP TABLE storage_trial",
    "UPDATE storage_trial SET version=17",
    "UPDATE storage_trial SET receipts=0,steps=1",
    "DELETE FROM storage_trial",
    "ALTER TABLE proposals_seen DROP COLUMN failed",
])
def test_damaged_layout_is_rejected_at_open(tmp_path, change):
    path = tmp_path / "work"
    with closing(_native.Store(path)) as db:
        db.initialize_work()
        compact.enable_live_trial(db, receipts=True)
        assert submit(db, [request(70)]) == [True]
        db.execute(change)
        receipts = db.execute("SELECT id,digest FROM proposals_seen").fetchall()
        schema = db.execute("SELECT name,sql FROM sqlite_schema ORDER BY name").fetchall()
    with closing(_native.Store(path)) as db:
        with pytest.raises(ValueError, match="layout"):
            db.initialize_work()
        assert db.execute("SELECT name,sql FROM sqlite_schema ORDER BY name").fetchall() == schema
        assert db.execute("SELECT id,digest FROM proposals_seen").fetchall() == receipts


def test_terminal_receipt_never_needs_an_example_or_relaxes_old_retries(tmp_path):
    path = tmp_path/"work"
    key, raw = request(31)
    message = dict(json.loads(raw), assignment=None, solver="solver", terminal_reason="inconsistent")
    del message["rewrite"]
    wire = encode(message)
    legacy = request(88)
    with closing(_native.Store(path)) as db:
        db.initialize_work()
        compact.enable_live_trial(db, receipts=True, terminal=True)
        assert submit(db, [(key, wire), legacy], True) == [True, True]
        first, old = list(db.execute("SELECT ordinal,id,digest,failed,codec,encoded_bytes FROM proposals_seen ORDER BY ordinal"))
        assert first == (1, bytes.fromhex(key), hashlib.sha256(zlib.compress(wire, 1)).digest(),
                         None, 2, len(zlib.compress(wire, 1)))
        assert old[3] and zlib.decompress(old[3]) == legacy[1] and old[4] == 1
        assert not compact.proposal_seen(db, request(1)[0])
    new = path.rename(tmp_path/"moved")
    with closing(_native.Store(new)) as db:
        db.initialize_work()
        assert submit(db, [(key, wire), legacy], True) == [False, False]
        for raw, failed in ((wire, False), (encode(dict(message, terminal_reason="invalid_operation")), True),
                            (encode(dict(message, extra=1)), True)):
            with pytest.raises(ValueError, match="conflicting proposal"):
                submit(db, [request(1), (key, raw)], failed)
            assert not compact.proposal_seen(db, request(1)[0])
        db.execute("PRAGMA ignore_check_constraints=ON")
        for change in ("codec=9", "encoded_bytes=0", "digest=x'00'", "failed=x'01'",
                       "digest=zeroblob(32)", "encoded_bytes=encoded_bytes+1",
                       "outcome='invalid_source'", "generation=7", "cursor=32"):
            db.execute("BEGIN")
            db.execute("UPDATE proposals_seen SET " + change + " WHERE ordinal=1")
            with pytest.raises(ValueError, match="invalid storage"):
                db.initialize_work()
            with pytest.raises(ValueError, match="invalid storage"):
                db.verify_ledger()
            db.execute("ROLLBACK")
        db.execute("UPDATE proposals_seen SET failed=NULL WHERE ordinal=2")
        with pytest.raises(ValueError, match="invalid storage"):
            db.initialize_work()


def test_solver_transfer_and_retry_keep_owned_inputs_through_restart(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    state = tmp_path / "trial"
    with closing(Run(root, state, "cpu", attempt_sample_hours=0, **CURRENT)) as run:
        archive = run.archive
        compact.enable_live_trial(archive.db, receipts=True, terminal=True)
        prompt = json.loads(run.reader.prompt("A000001"))
        sent = []
        monkeypatch.setattr(run.workers, "submit", lambda stage, job: sent.append((stage, job)))
        run.submit(prompt, SLOT, source="model")
        stage, job = sent.pop()
        run._fit_result(stage, job, dict(outcome="needs_solver"))
        stage, job = sent.pop()
        assert stage == "solver" and not run.ready_fits
        run._fit_result(stage, job, dict(outcome="resource_exhausted"))
        stage, retry = sent.pop()
        assert stage == "solver" and retry["subset"] != job["subset"]
        assert not run.ready_fits and not archive.db.execute("SELECT * FROM proposals_seen").fetchall()
        run._fit_result(stage, retry, dict(outcome="resource_exhausted", ground=None))
        ready, = run.ready_fits
        assert ready["fit_inputs"]["retry"] == retry["fit_retry"]
        assert ready["terminal_reason"] == "resource_exhausted"
        assert not archive.attempt_samples.rows()
        archive.publish(run.capture(), run.progress(), run.elapsed)
    with closing(Run(root, state, "cpu", attempt_sample_hours=12, **CURRENT)) as run:
        assert run.ready_fits == [ready] and not run.archive.rejected
        assert run.allocation.counts["solver_handoffs"] == run.allocation.counts["subset_retries"] == 1
        archive = run.archive
        run.accept_results([])
        assert not run.ready_fits
        assert archive.db.execute("SELECT generation,codec,failed FROM proposals_seen").fetchall() == [(1, 2, None)]
        assert archive.stats()["no_assignment.solver.resource_exhausted"] == 1
        with pytest.raises(ValueError, match="already admitted"):
            matching.validate_ready_fits(archive.db, archive.index, archive.snapshot, [ready],
                                         run.run_id, run.ordinal, set(), run.writer.version,
                                         run.allocation.identity, retry_seed=run.retry_seed)
        run.save()
    with closing(Run(root, state, "cpu", attempt_sample_hours=0, **CURRENT)) as run:
        assert run.archive.generation == 2 and run.archive.enqueue([ready]) == 0
        assert run.archive.stats()["failed_fits"] == 1
        assert run.archive.db.execute("SELECT generation FROM proposals_seen").fetchall() == [(1,)]
        assert run.progress()["attempt_samples"]["hours"] == 0


def test_ticket_identity_and_missing_terminal_proof_are_not_inferred(tmp_path):
    with closing(_native.Store(tmp_path / "work")) as db:
        db.initialize_work()
        compact.enable_live_trial(db, receipts=True, terminal=True)
        key, raw = request(42)
        message = dict(json.loads(raw), assignment=None, solver="fast", terminal_reason="future_reason")
        del message["rewrite"]
        for changed in (dict(message, id="0"*64), dict(message, cursor=43), dict(message, run="wrong")):
            with pytest.raises(ValueError, match="conflicting proposal"):
                submit(db, [(key, encode(changed))], True)
        assert submit(db, [(key, encode(message))], True) == [True]
        payload, codec = db.execute("SELECT failed,codec FROM proposals_seen").fetchone()
        assert codec == 1 and zlib.decompress(payload) == encode(message)
        db.execute("UPDATE storage_trial SET version=3")
        with pytest.raises(ValueError):
            submit(db, [request(27)], True)
