import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest

from oeis_learn import compact, qualification


def test_recovery_times_the_checked_index_walk(monkeypatch):
    from oeis_learn import timing

    entry, revision = "A000001", "fixture"
    prompt = [["0", "7"]]
    verdict = qualification.interrupted(entry, revision, prompt, qualification.POLICY,
                                        ["0", "1"], "sha256:fixture", None, "interrupted")
    payload = qualification.encode(dict(storage_format=6, prompt=prompt, qualification=verdict))
    identity = qualification.identifier(entry, "$index", "rule", b"wasm", payload)
    audit = qualification.AuditRow(identity, 1, entry, "$index", "rule", b"wasm", payload, 0)
    now = 0
    increasing = qualification.increasing_indices

    def check(indices):
        nonlocal now
        now += 1_000_000_000
        return increasing(indices)

    monkeypatch.setattr(timing.time, "monotonic_ns", lambda: now)
    monkeypatch.setattr(qualification, "increasing_indices", check)
    timer = timing.RecoveryTimer()
    for _ in range(2):
        assert qualification.read_record(audit, revision, timer=timer)["qualification"] == verdict
    seconds = timer.seconds()
    assert seconds["index_validation"] == sum(seconds.values()) == 2
    with pytest.raises(ValueError, match="digest"):
        qualification.read_record(audit._replace(id="damaged"), revision, timer=timer)


def test_shared_indices_preserve_per_audit_validation():
    entry, revision = "A000001", "fixture"
    prompt = [["-3", "7"]]
    q = qualification.interrupted(entry, revision, prompt, qualification.POLICY,
                                  ["-3", "5"], "sha256:fixture", None, "interrupted")

    def receipt(verdict, visible):
        data = qualification.encode(dict(storage_format=6, qualification=verdict, prompt=visible))
        key = qualification.identifier(entry, "$index", "rule", b"wasm", data)
        return qualification.AuditRow(key, 1, entry, "$index", "rule", b"wasm", data, 0)

    audit = receipt(q, prompt)
    qualification.read_record(audit, revision)
    with pytest.raises(ValueError, match="digest"):
        qualification.read_record(audit._replace(id="damaged"), revision, indices_validated=True)
    with pytest.raises(ValueError, match="qualification evidence"):
        qualification.read_record(receipt(q, [["0", "7"]]), revision, indices_validated=True)
    for bad_index in ("-3", "-4", "05"):
        with pytest.raises(ValueError):
            qualification.read_record(receipt(dict(q, checked_indices=["-3", bad_index]), prompt), revision)


def test_compact_objects_resolve_collisions_and_share_selected_programs(monkeypatch):
    monkeypatch.setattr(compact, "fingerprint", lambda value: b"collision")
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("CREATE TABLE generations(id INTEGER PRIMARY KEY); CREATE TABLE info(key,value);"
                         "CREATE TABLE rules(id TEXT PRIMARY KEY);"+compact.SCHEMA)
        core = dict(assignment=["3"], literals=["3"], target=[4, 5], prompt=[["0", "3"]],
                    qualification={"eligible":False, "band":None, "held_out":0, "stop_reason":"mismatch", "checked_indices":["0"]},
                    storage_format=6)
        for i in range(3):
            payload = qualification.encode(dict(core, attempt=i))
            key = qualification.identifier("A000001", "program", "rules", b"wasm", payload)
            compact.put(db, qualification.AuditRow(key, 1, "A000001", "program", "rules", b"wasm", payload, 0))
        assert db.execute("SELECT count(*) FROM clean_results").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM clean_programs").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM clean_events").fetchone() == (3,)
        for row in db.execute("SELECT * FROM qualification_audits"):
            audit = qualification.AuditRow(*row)
            assert qualification.identifier(audit.entry, audit.structure, audit.rule, audit.wasm,
                                            qualification.encode(json.loads(audit.payload))) == audit.id


def test_lineage_is_separate_immutable_and_replayable(tmp_path):
    original=dict(disposition="equivalent", version="typed/v1", original={"structure":"raw"}, proposed={"structure":"selected"})
    with closing(compact.Lineage(tmp_path)) as history:
        first=history.store(original)
        assert history.store(original) == first
        history.flush()
    assert "raw" not in json.dumps(first)
    assert compact.expand(first, (tmp_path,)) == original
    with closing(sqlite3.connect(tmp_path / "lineage.sqlite")) as db:
        with db:
            db.execute("UPDATE rewrites SET data=X'00'")
    with pytest.raises(ValueError, match="changed rewrite"):
        compact.expand(first, (tmp_path,))


def test_conversion_continues_checkpoint_and_reopens_without_history(catalog, tmp_path, monkeypatch):
    import torch
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run
    from oeis_learn.state import load_checkpoint, replay, saved_status

    root = catalog({"A000001":[(i, i) for i in range(24)], "A000002":[(i, i+1) for i in range(24)],
                    "A000003":[(i, i) for i in range(19)]})
    source, dest, history = (tmp_path / p for p in ("source", "clean", "cold"))
    with Run(root, source, "cpu", seed=11, forensic=True) as run:
        prompts=run.page()
        for expr in ("$index", "(add $index (int 0))", "(int 0)"):
            run.submit(prompts[0], f"(program (return {expr}))")
        run.submit(prompts[2], "(program (return $index))")
        run.drain()
        # Preserve the opaque saved device stream even on a CPU-only test runner.
        run.saved_hip_rng = torch.arange(32, dtype=torch.uint8)
    args=(root, source, dest, history)
    before=cleaner.selected(source, 1)
    src_bundle=load_checkpoint(source/before[2], before[0]["checkpoint_digest"])
    assert src_bundle["learner"]["optimizer"]["state"]
    assert cleaner.clean_state(*args, dry_run=True)["pin"]["learner"] == "continue"
    assert not dest.exists() and not history.exists()
    monkeypatch.setattr(cleaner, "BATCH", 1)
    def stop(n):
        raise InterruptedError(n)
    with pytest.raises(InterruptedError):
        cleaner.clean_state(*args, after_batch=stop)
    assert not dest.exists()
    result=cleaner.clean_state(*args)
    assert cleaner.clean_state(*args, verify_only=True) == result
    assert cleaner.selected(source, 1) == before
    clean_bundle=load_checkpoint(dest/"generation-00000001.pt", result["checkpoint_digest"])
    for key in ("search", "learning"):
        assert clean_bundle["rng"][key] == src_bundle["rng"][key]
    assert torch.equal(clean_bundle["rng"]["torch"], src_bundle["rng"]["torch"])
    assert torch.equal(clean_bundle["rng"]["hip"], src_bundle["rng"]["hip"])
    assert clean_bundle["catalog_order_cursor"] == src_bundle["catalog_order_cursor"]
    assert clean_bundle["pending_search"] == src_bundle["pending_search"]
    for k in ("encoder", "writer"):
        assert all(torch.equal(v, clean_bundle["learner"][k][name]) for name, v in src_bundle["learner"][k].items())
    for k, values in src_bundle["learner"]["optimizer"]["state"].items():
        for name, tensor in values.items():
            assert torch.equal(tensor, clean_bundle["learner"]["optimizer"]["state"][k][name])
    assert result["eligible_representatives"] == 1
    assert result["events"]>result["distinct_evaluations"]
    totals = saved_status(dest)
    assert totals["discovery_events"]["conversions"] == 1
    assert totals["discovery_events"]["first_ids"] == before[1]["discovery_events"]["first_ids"]
    assert totals["full_matches"] == totals["possible_extensions"] == 2
    assert any(r["rewrite"]["original"]["structure"].find("(add ") >= 0 for r in saved_status(dest, "A000001")["qualifications"])
    history.rename(tmp_path/"offline")
    assert saved_status(dest, "A000001")["first_solution"]
    assert any(row["outcome"] == "pass" for row in replay(root, dest, "A000001"))
    with closing(sqlite3.connect(dest / "archive.sqlite")) as db:
        audits, distinct = db.execute("""SELECT count(*),count(DISTINCT r.verdict) FROM clean_events e
            JOIN clean_results r ON r.id=e.result WHERE e.generation<=1""").fetchone()
    assert 0 < distinct < audits
    with (
        patch.object(qualification, "increasing_indices", wraps=qualification.increasing_indices) as walk,
        Run(root, dest, "cpu") as run,
    ):
        progress = run.progress()
        assert walk.call_count == distinct
        assert progress["archive_index_checks"] == {"walked": distinct, "reused": audits - distinct}
        assert progress["full_matches"] == progress["possible_extensions"] == 2
        archive_times = progress["archive_recovery_seconds"]
        for phase in ("sqlite_read", "json_decode", "index_validation", "digests", "training_pool"):
            assert archive_times[phase] > 0
        assert all(seconds >= 0 for seconds in archive_times.values())
        assert sum(archive_times.values()) == pytest.approx(progress["recovery_seconds"]["archive_examples"])
        start=run.writer.version
        run.update_learner(1)
        assert run.writer.version == start+1
    assert saved_status(dest)["clean_source"] == before[0]
    (tmp_path/"offline").rename(history)
    head = saved_status(dest)["save_generation"]
    path = dest / f"generation-{head:08d}.pt"
    path.write_bytes(b"damaged")
    with pytest.raises(ValueError,match="verification"):
        cleaner.clean_state(*args,verify_only=True)
    assert path.read_bytes() == b"damaged"
    assert saved_status(dest)["save_generation"] == head


def test_convert_qualified_rebuild_keeps_originals_and_visible_parents(catalog, tmp_path):
    from oeis_learn import clean_state as cleaner
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    root = catalog({"A000001":[(n, n) for n in range(24)], "A000002":[(n, n*n) for n in range(24)]})
    source, rebuilt, clean, history = [tmp_path / p for p in ("source", "rebuilt", "clean", "history")]
    with Run(root, source, "cpu", forensic=True, seed=43) as run:
        prompts = {p["entry"]:p for p in run.page()}
        for expr in ("$index", "(add $index (int 0))", "(int 0)"):
            run.submit(prompts["A000001"], f"(program (return {expr}))")
        run.submit(prompts["A000002"], "(program (return $index))")
        run.drain()
    report = rebuild(root, source, destination=rebuilt, generation=1)
    before = saved_status(rebuilt, "A000001")
    result = cleaner.clean_state(root, rebuilt, clean, history, original_state=source, generation=1)
    assert result["original_rows"] == report["original_rows"]
    assert result["dispositions"] == report["dispositions"]
    assert result["eligible_representatives"] == report["eligible_representatives"]
    assert result["original_publication"]["checkpoint_digest"] == cleaner.selected(source, 1)[0]["checkpoint_digest"]
    after = saved_status(clean, "A000001")
    def winners(status):
        return [(r["structure"], r["assignment"], r["qualification"]) for r in status["qualifications"] if r["representative"]]
    assert winners(before) == winners(after)
    assert any(r["outcome"] == "pass" for r in replay(root, history/"original", "A000001", generation=1))
    with closing(Run(root, clean, "cpu")) as run:
        assert "A000002" in run.parents
    with closing(sqlite3.connect(clean/"archive.sqlite")) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='rebuild_inputs'").fetchone()
    assert (history/"qualified"/"archive.sqlite").is_file()
    assert cleaner.clean_state(root, rebuilt, clean, history, original_state=source, generation=1, verify_only=True) == result
    (history/"original"/"snapshot.json").write_text("{}")
    with pytest.raises(ValueError, match="historical seal"):
        cleaner.clean_state(root, rebuilt, clean, history, original_state=source, generation=1, verify_only=True)


def test_conversion_rejects_overlaps_stale_pins_and_resumes_publication(catalog, tmp_path, monkeypatch):
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run

    root = catalog({"A000001":[(n, n) for n in range(24)]})
    source, dest, history = (tmp_path / p for p in ("source", "clean", "cold"))
    with Run(root, source, "cpu", forensic=True) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    alias = tmp_path/"alias"
    alias.symlink_to(source, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink|overlapping"):
        cleaner.clean_state(root, source, alias, history)
    args = root, source, dest, history
    original = cleaner.write_json
    def no_space(path, data):
        if path.name == "conversion.receipt.json":
            raise OSError(28, "No space left on device")
        original(path, data)
    monkeypatch.setattr(cleaner, "write_json", no_space)
    with pytest.raises(OSError, match="No space"):
        cleaner.clean_state(*args)
    assert not dest.exists()
    with pytest.raises(ValueError, match="pinned"):
        cleaner.clean_state(*args, generation=2)
    monkeypatch.setattr(cleaner, "write_json", original)
    with cleaner.lock(tmp_path/".clean.cleaning"/"writer.lock"):
        with pytest.raises(ValueError, match="another writer"):
            cleaner.clean_state(*args)
    result = cleaner.clean_state(*args)
    assert cleaner.clean_state(*args) == result


def test_qualified_and_new_admission_use_the_same_storage(catalog, tmp_path):
    from oeis_learn.clean_state import clean_state
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status
    root = catalog({"A000001":[(n, n) for n in range(24)]})
    old, fresh, clean = [tmp_path/p for p in ("old", "fresh", "clean")]
    for path in (old, fresh):
        with Run(root, path, "cpu", seed=19, forensic=(path == old)) as run:
            prompt = run.page()[0]
            for expr in ("(add $index (int 0))", "$index", "(int 0)"):
                run.submit(prompt, f"(program (return {expr}))")
                # First provenance follows the receipt order at admission. Drive both
                # runs through the same order regardless of worker completion timing.
                run.drain(learn=False)
            run.train_pending()
    clean_state(root, old, clean, tmp_path/"history")
    def logical(path):
        rows = saved_status(path, "A000001")["qualifications"]
        return sorted((r["structure"], qualification.encode(r["assignment"]), r["representative"],
                       qualification.encode(r["qualification"]), r["rewrite"]["disposition"]) for r in rows)
    assert logical(old) == logical(clean)
    assert logical(fresh) == logical(clean)
    for path in (clean, fresh):
        with closing(Run(root, path, "cpu", archive_transfer=True)) as run:
            assert len(run.archive.training_rows["A000001"]) == 1
            assert run.archive.donor_parent("A000001", "(program (return $index))")["reference"]["entry"] == "A000001"


def test_interrupted_snapshot_and_changed_audit_do_not_publish(catalog, tmp_path, monkeypatch):
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run
    root = catalog({"A000001":[(n, n) for n in range(24)]})
    source, dest, history = [tmp_path/p for p in ("source", "clean", "cold")]
    with Run(root, source, "cpu", forensic=True) as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain()
    args = root, source, dest, history
    original = cleaner.write_json
    def stop(path, data):
        if path.name == "snapshot.json":
            raise InterruptedError("snapshot unpublished")
        original(path, data)
    monkeypatch.setattr(cleaner, "write_json", stop)
    with pytest.raises(InterruptedError):
        cleaner.clean_state(*args)
    assert not dest.exists() and not (history/"qualified").exists()
    monkeypatch.setattr(cleaner, "write_json", original)
    with sqlite3.connect(source/"archive.sqlite") as db:
        db.execute("""UPDATE qualification_audits SET payload=json_set(payload,'$.attempt','changed')""")
    with pytest.raises(ValueError, match="digest"):
        cleaner.clean_state(*args)
    assert not dest.exists()


def test_requalify_relocated_compact_baseline_and_new_admissions(catalog, tmp_path, monkeypatch):
    from oeis_learn import _native
    from oeis_learn.clean_state import clean_state
    from oeis_learn.rewrite import review
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    catalog_path = catalog({"A000001": [(i, i) for i in range(24)],
                            "A000002": [(i, i + 1) for i in range(24)]})
    source = tmp_path / "source"
    with Run(catalog_path, source, "cpu", seed=31) as run:
        prompt, later = run.page()
        for expression in ("$index", "(add $index (int 0))"):
            run.submit(prompt, f"(program (return {expression}))")
            run.drain(learn=False)
        # Separate historical attempts can produce one identical compact event.
        structure = "(program (return (int 1)))"
        package = json.loads(_native.frozen_package(structure, []))
        verdict = review(run.reader, prompt, structure, [], package, _native.guest_bytes())
        for attempt in (1, 2):
            run.verified(dict(verdict, attempt=attempt))
    forensic = tmp_path / "forensic"
    first = rebuild(catalog_path, source, destination=forensic)
    packed, cold = tmp_path / "packed", tmp_path / "cold"
    preview = clean_state(catalog_path, forensic, packed, cold, original_state=source, rules=[], dry_run=True)
    assert not preview["reuse_qualified"]
    receipt = clean_state(catalog_path, forensic, packed, cold, original_state=source)
    assert receipt["events"] < first["original_rows"]
    active = tmp_path / "relocated"
    packed.rename(active)
    cold.rename(tmp_path / "relocated-cold")
    monkeypatch.setenv("OEIS_CONVERSION_HISTORY", str(tmp_path / "relocated-cold"))
    with Run(catalog_path, active, "cpu") as run:
        run.submit(later, "(program (return (add $index (int 1))))")
        run.drain(learn=False)
        run.submit(prompt, "(program (return (int 0)))")
        pending = run.workers.pending()
        assert pending
    head = saved_status(active)
    with closing(sqlite3.connect(active / "archive.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM clean_events WHERE generation>1").fetchone()[0] >= 1
    result = rebuild(catalog_path, active, rules=[], workers=2, destination=tmp_path / "changed")
    original_ids = {row["input"] for row in first["inputs"]}
    new_ids = {row["input"] for row in result["inputs"]}
    assert original_ids < new_ids
    assert result["original_rows"] == len(new_ids)
    assert result["dispositions"].get("unresolved", 0) == 0
    next_clean, next_history = tmp_path / "second", tmp_path / "second-history"
    final = clean_state(catalog_path, tmp_path / "changed", next_clean, next_history,
                        original_state=active, rules=[])
    assert final["original_rows"] == len(new_ids)
    assert final["model_version"] == head["model_version"]
    with Run(catalog_path, next_clean, "cpu") as run:
        assert run.workers.pending() == pending
        run.drain(learn=False)
        run.update_learner(1)
        assert run.writer.version == head["model_version"] + 1


def test_interrupted_sealing_and_converted_rollback(catalog, tmp_path, monkeypatch):
    from conftest import admit_identity, training_signature
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in range(1, 5)})
    source, dest, history = (tmp_path / p for p in ("source", "clean", "cold"))
    with closing(Run(root, source, "cpu", seed=17, forensic=True)) as run:
        for aid in ("A000003", "A000001", "A000002"):
            admit_identity(run, aid)
        run.update_learner(2)
        run.save()
        expected = training_signature(run)
    args = root, source, dest, history
    # Simulate loss of the converter after the generation exists in staging.
    with monkeypatch.context() as patcher:
        def interrupt(*args, **kw):
            raise InterruptedError("sealed")
        patcher.setattr(cleaner, "verify_active", interrupt)
        with pytest.raises(InterruptedError, match="sealed"):
            cleaner.clean_state(*args)
    assert not dest.exists()
    done = cleaner.clean_state(*args)
    assert cleaner.clean_state(*args, verify_only=True) == done
    seal = history / "qualified/snapshot.json"
    original = seal.read_bytes()
    seal.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="historical seal"):
        cleaner.clean_state(*args, verify_only=True)
    seal.write_bytes(original)
    with closing(Run(root, dest, "cpu")) as run:
        assert training_signature(run) == expected
        admit_identity(run, "A000004")
        run.update_learner(1)
        run.save()
    (dest / "generation-00000002.pt").write_bytes(b"torn")
    with closing(Run(root, dest, "cpu")) as run:
        assert run.archive.generation == 1
        assert training_signature(run) == expected


def test_conversion_can_resume_without_optional_export(catalog, tmp_path, monkeypatch):
    from conftest import admit_identity
    from oeis_learn import clean_state as cleaner
    from oeis_learn.run import Run
    from oeis_learn.state import Archive, latest, open_reader

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, dest, history = (tmp_path / p for p in ("source", "clean", "history"))
    with Run(root, source, "cpu", forensic=True) as run:
        admit_identity(run, "A000001")

    def fail(archive, model):
        with closing(open_reader(archive.root)) as db:
            assert latest(db)[0] == 1
        raise OSError("optional disk full")

    monkeypatch.setattr(Archive, "export_model", fail)
    args = root, source, dest, history
    receipt = cleaner.clean_state(*args)
    assert not (dest / "model-00000001.pt").exists()
    assert cleaner.clean_state(*args, verify_only=True) == receipt
    with closing(Run(root, dest, "cpu")) as recovered:
        assert recovered.archive.entry_ids == ["A000001"]


def test_direct_activation_matches_exhaustive_in_event_order(catalog, tmp_path, monkeypatch):
    from conftest import admit_identity, training_signature
    from oeis_learn import _native
    from oeis_learn.run import Run
    from oeis_learn.state import Archive
    from oeis_learn.rewrite import review

    root = catalog({f"A{i:06}": [(j, j) for j in range(32)] for i in (1, 2)})
    state = tmp_path / "state"
    parameter = "(program (return (select (lt $index (int 0)) (param.get p0) $index)))"
    loop = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (int 1)))) (return (get $b)))")
    with closing(Run(root, state, "cpu", seed=7)) as run:
        prompt = json.loads(run.reader.prompt("A000001"))

        def admit(source, binding):
            package = json.loads(_native.frozen_package(source, binding))
            verdict = review(run.reader, prompt, source, binding, package, _native.guest_bytes(), rules=[])
            run.verified(dict(verdict, attempt={"note": "unicode Δ and a \"quote\""}))

        admit_identity(run, "A000002")
        admit(parameter, ["9"])
        admit(loop, [])
        run.save()
        admit(parameter, ["2"])
        admit_identity(run, "A000001")
        admit("(program (return (int 0)))", [])
        run.save()

    def inspect(path):
        monkeypatch.setenv("OEIS_EXHAUSTIVE_RECOVERY", str(int(path == "exhaustive")))
        monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", str(int(path == "snapshot")))
        with closing(Run(root, state, "cpu", inspect_only=True, archive_transfer=True)) as run:
            a = run.archive
            assert a.recovery_path == path
            assert a.entry_ids == ["A000002", "A000001"]
            assert json.loads(a.representatives["A000001", parameter][-2]) == ["2"]
            assert all(row[0] is a.training_rows["A000001"][0][0] for row in a.training_rows["A000001"])
            return (a.stats(), a.representatives, a.origin_records, a.initial_bands,
                    a.full_matches, a.possible_extensions, list(a.stateful_candidates["A000001"]),
                    a.stateful_input("A000001", a.stateful_candidates["A000001"][0]),
                    [a.donor_parent(*key) for key in a.representatives],
                    [run.donors.choose("A000001", prompt["terms"], n) for n in range(5)],
                    training_signature(run))

    expected = inspect("exhaustive")
    with (patch.object(Archive, "check_membership_joins", side_effect=AssertionError("extra membership join")),
          patch.object(Archive, "check_archive_counts", side_effect=AssertionError("extra coverage scan"))):
        assert inspect("direct") == expected
        with patch.object(Archive, "activate_direct", side_effect=AssertionError("expanded events")):
            assert inspect("snapshot") == expected


@pytest.mark.parametrize("fault", ["verdict", "program", "result_entry", "member", "tag", "extra"])
def test_direct_reader_verifies_the_actual_interned_content(catalog, tmp_path, fault, monkeypatch):
    from conftest import admit_identity
    from oeis_learn.run import Run

    root = catalog({"A000001": [(j, j) for j in range(24)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu", seed=7)) as run:
        admit_identity(run, "A000001")
        run.save()
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        db.execute({
            "verdict": """UPDATE clean_objects SET value=json_set(value,'$.checked_indices[23]','88')
                            WHERE id IN (SELECT verdict FROM clean_results)""",
            "program": "UPDATE clean_objects SET value=X'00' WHERE id IN (SELECT wasm FROM clean_programs)",
            "result_entry": "UPDATE clean_results SET entry='A000002'",
            "member": "UPDATE discovery_members SET audit_id='wrong'",
            "tag": "UPDATE solution_tags SET first_solution=0",
            "extra": """UPDATE clean_events SET extra=json_set(extra,'$.attempt','changed')""",
        }[fault])
    for exhaustive in ("0", "1"):
        monkeypatch.setenv("OEIS_EXHAUSTIVE_RECOVERY", exhaustive)
        with pytest.raises(ValueError, match="digest|membership|indexed|first solution"):
            Run(root, state, "cpu")


def test_stateful_read_rechecks_winner_after_activation(catalog, tmp_path):
    from conftest import admit_identity
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
    with closing(Run(root, state, "cpu")) as run:
        key, = run.archive.representatives
        with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
            db.execute("UPDATE clean_events SET extra=json_set(extra,'$.loop_witness',1)")
        with pytest.raises(ValueError, match="digest"):
            run.archive.stateful_input(*key)


def test_direct_verdict_cache_eviction_rechecks_indices(tmp_path, monkeypatch):
    from assessment.storage_study import fixture
    from conftest import training_signature
    from oeis_learn.run import Run

    root, state = tmp_path / "catalog", tmp_path / "state"
    fixture(root, state, 256)
    monkeypatch.setenv("OEIS_EXHAUSTIVE_RECOVERY", "1")
    with closing(Run(root, state, "cpu")) as run:
        expected = training_signature(run)
    monkeypatch.setenv("OEIS_EXHAUSTIVE_RECOVERY", "0")
    monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", "0")
    monkeypatch.setattr(compact.DirectReader, "MAX_VERDICTS", 3)
    with closing(Run(root, state, "cpu")) as run:
        # Both 128-event batches include the same three verdicts.
        assert run.archive.recovery_index_checks == {"walked": 6, "reused": 250}
        assert training_signature(run) == expected
