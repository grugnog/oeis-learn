import json
import sqlite3

import pytest

from fixtures.drivers import drain_run, next_page
from fixtures.learner import command, sample_tokens
from fixtures.queues import take_job
from fixtures.visible import visible_batch
from oeis_learn import _native, matching, qualification
from oeis_learn.run import Run
from oeis_learn.workers import fit_inputs


def frozen_value(source, assignment, index):
    executable = _native.frozen_package(source, assignment)
    answer, = json.loads(_native.execute_frozen(executable, _native.guest_bytes(), [index]))
    assert answer["outcome"] == "value"
    return answer["value"]


def test_edit_and_held_out_recurrence_control(catalog, tmp_path, discovery_yield, monkeypatch):
    rows = {entry: [tuple(map(int, row)) for row in discovery_yield[entry]["visible"] +
                   discovery_yield[entry]["reserved_audit_only"]] for entry in ("A003462", "A019482")}
    root, state = catalog(rows), tmp_path / "state"
    parent = "(program (return (int 0)))"
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
        witness, control = next_page(run)
        run.propose(witness, parent, source="model")
        drain_run(run, learn=False)
        assert witness["entry"] not in run.archive.examples
        with monkeypatch.context() as patch:
            patch.setattr(run.allocation, "stateful", lambda: True)
            patch.setattr(run.rng, "getrandbits", lambda bits: 8 if bits == 64 else 0)
            _, (source, subset), tags = run.edit_proposals([witness], [0])[0]
        assert subset == list(range(20)) and tags["operation"] == "stateful_mutation"
        run.propose(witness, source, subset, source="edit", tags=tags)
        drain_run(run)
        assert run.archive.full == 1 and run.writer.version > 0
        jobs = [dict(structure=source, prompt=witness, subset=subset)]
        fit, = json.loads(_native.fit_batch(fit_inputs(jobs), True))
        # Keep the fitted initial state and loop bound, changing only the update.
        update = "(add (add (add (get $b0) (get $b0)) (get $b0)) (param.get p0))"
        assert update in source
        neutral = source.replace(update, "(get $b0)")
        actual = frozen_value(source, fit["assignment"], "4")
        assert actual == dict(witness["terms"])["4"] == "40"
        assert frozen_value(neutral, [], "4") == "0"

        # The order-three recurrence uses only visible terms to choose its
        # coefficients. Qualification first sees the reserved continuation.
        candidate = ("(program (local $b0 bigint) (local $b1 bigint) (local $b2 bigint) (local $b3 bigint) "
                     "(local $c0 control) (set $b0 (param.get p0)) (set $b1 (param.get p1)) (set $b2 (param.get p2)) "
                     "(loop $c0 (to_control $index) (set $b3 (add (add (mul (param.get p3) (get $b2)) (get $b1)) "
                     "(mul (param.get p4) (get $b0)))) (set $b0 (get $b1)) (set $b1 (get $b2)) (set $b2 (get $b3))) "
                     "(return (get $b0)))")
        from oeis_learn.attribution import origin

        binding = [y for _, y in control["terms"][:3]] + ["7", "-5"]
        ground = _native.validate_assignment(candidate, binding)
        (_, score), = json.loads(visible_batch([(ground, control["terms"])]))
        assert score["exact"] == 20
        run.ordinal += 1
        run.archive.enqueue([dict(run=run.run_id, cursor=run.ordinal, entry=control["entry"], solver="fast",
                                  model_version=run.writer.version, policy=run.allocation.identity,
                                  origin=origin("independent"), rng_ref="reference",
                                  structure=candidate, assignment=binding)])
        drain_run(run)
        assert run.archive.entry_ids == ["A003462"] and run.parents[control["entry"]].perfect
    passed, = json.loads(command("replay", "--catalog", root, "--state", state, "--entry", "A003462").stdout)
    assert passed["outcome"] == "pass" and passed["ordinals"] == [0, 100]
    assert passed["recorded"]["matched"] == passed["executed"] == 100
    with Run(root, state, "cpu", solver_workers=1, check_workers=1) as resumed:
        assert resumed.archive.entry_ids == ["A003462"] and resumed.writer.version > 0
        assert resumed.progress()["current_discovery"]["by_strategy"]["stateful_mutation"] == 1


def test_neutralizing_a_loop_update_keeps_the_remaining_bound_slot():
    source = ("(program (local $a bigint) (local $c control) (loop $c (control 1) (set $a (param.get p0))) "
              "(return (add (get $a) (param.get p1))))")
    neutral = source.replace("(set $a (param.get p0))", "(set $a (get $a))").replace("p1", "p0")
    assert frozen_value(source, ["7", "13"], "-4") == "20"
    assert frozen_value(neutral, ["13"], "-4") == "13"
    for program, values in ((source, ["7", "13"]), (neutral, ["13"])):
        dead = program.replace("(return", "(set $a (int 0)) (return")
        assert frozen_value(dead, values, "-4") == "13"


def test_discovery_and_replay(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(-7, 93)]
    path = catalog(
        {"A000001": terms, "A000002": terms[:24], "A000003": terms[:-1] + [(92, 93)]}
    )
    state = tmp_path / "run"
    # Choose tokens through the ordinary incremental grammar and decoder.
    from oeis_learn.writer import Writer

    original = Writer.sample

    programs = iter(
        ["(program (return $index))", "(program (return (add $index (int 0))))"] * 8
    )

    def batch(self, memory, padding, budgets):
        labels = [json.loads(_native.tokens(next(programs)))] * len(budgets)
        return sample_tokens(original.__get__(self), memory, padding, [128] * len(budgets), labels)

    monkeypatch.setattr(Writer, "sample", batch)
    with Run(path, state, "cpu", seed=4) as run:
        assert not run.archive.examples
        for _ in range(2):
            run.batch()
            drain_run(run)
        assert "A000003" not in run.archive.examples
    for aid, kind, count in [("A000001", "100-999", 100), ("A000002", "20-99", 24)]:
        rows = json.loads(
            command(
                "replay", "--state", state, "--catalog", path, "--entry", aid
            ).stdout
        )
        verified = [row for row in rows if row["outcome"] == "pass"]
        assert verified and len(verified) == len(rows)
        for row in verified:
            assert qualification.current_band(row["recorded"]["matched"]) == kind
            assert row["ordinals"] == [0, count]
            assert row["executed"] == row["recorded"]["matched"] == count
    assert command(
        "replay", "--state", state, "--catalog", path, "--entry", "A000000", ok=False
    ).returncode
    with sqlite3.connect(path / "inventory.sqlite") as db:
        db.execute(
            "UPDATE processed SET result=json_set(result,'$.available_terms',200,'$.indices',json_array('0'),'$.values',json_array('0')) WHERE aid='A000001'"
        )
    proc = command(
        "replay", "--catalog", path, "--state", state, "--entry", "A000001", ok=False
    )
    assert proc.returncode != 0
    assert "wrong original source snapshot" in proc.stderr


def test_installed_cold_start(catalog, tmp_path):
    import signal
    import subprocess
    from selectors import EVENT_READ, DefaultSelector
    from time import monotonic

    path = catalog(
        {
            f"A{i:06d}": [(j, j if i % 2 else 0) for j in range(-4, 16)]
            for i in range(1, 9)
        }
    )
    state = tmp_path / "cold"
    proc = subprocess.Popen(
        [
            "oeis-learn",
            "run",
            "--catalog",
            str(path),
            "--state",
            str(state),
            "--device",
            "cpu",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        with DefaultSelector() as selector:
            selector.register(proc.stdout, EVENT_READ)
            deadline = monotonic() + 90
            while monotonic() < deadline and selector.select(
                max(0, deadline - monotonic())
            ):
                line = proc.stdout.readline()
                assert line, proc.stderr.read()
                progress = json.loads(line)
                if progress["sequences_solved"]:
                    break
            else:
                raise AssertionError("cold run did not report a discovery")
        proc.send_signal(signal.SIGINT)
        _, errors = proc.communicate(timeout=60)
        assert proc.returncode == 0, errors
        saved = json.loads(command("status", "--state", state).stdout)
        assert saved["sequences_solved"] >= 1
        result = command(
            "replay",
            "--catalog",
            path,
            "--state",
            state,
            "--entry",
            progress["example_ids"][0],
        )
        assert all(r["outcome"] == "pass" for r in json.loads(result.stdout))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def source_receipt(reader, entry, visible, checked):
    """Validate the actual source and each supplied index against its authenticated range."""
    identity = "(program (return $index))"
    binding = bytes(_native.binding_identity(identity, [], _native.frozen_package(identity, []), _native.guest_bytes()))
    receipt, _, _ = json.loads(reader.source_prefix(entry, visible, "", 0, binding, "[]"))
    _, count, _ = json.loads(reader.source_prefix(
        entry, visible, receipt["source_id"], len(checked), binding, "[]", checked))
    assert count == receipt["count"] == len(checked)
    return receipt


def test_checker_binds_the_writer_target_to_the_frozen_package():
    identity = "(program (return $index))"
    package = _native.frozen_package(identity, [])
    guest = _native.guest_bytes()
    with pytest.raises(ValueError):
        _native.binding_identity("(program (return (int 0)))", [], package, guest)
    assert _native.binding_identity(identity, [], package, guest)


def test_old_width_exclusion_uses_the_pinned_main_entry(tmp_path):
    from workstation_smoke import check_pinned_main

    check_pinned_main(tmp_path)
    (tmp_path / "snapshot.json").write_text('{"commit":"another revision"}')
    with pytest.raises(ValueError, match="revision"):
        _native.CatalogReader(str(tmp_path))


def test_raw_cardinality_identity_and_prefix(catalog):
    import hashlib

    root = catalog({"A000001": [(0, 0), (3, 3)]})
    raw = b"-2 -2\n0 0\n3 3\n140 140\n"
    (root / "data").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    for count, oid, reasons, valid in [
        (100, digest, ["table"], False),
        (4, "0" * 64, ["table"], False),
        (4, digest, ["table"], True),
        (1, digest, ["oversized b-file line"], True),
    ]:
        with sqlite3.connect(root / "inventory.sqlite") as db:
            (raw_row,) = db.execute("SELECT result FROM processed").fetchone()
            row = dict(json.loads(raw_row), raw_path="data", bfile={"oid": oid},
                       available_terms=count, reasons=reasons)
            db.execute("UPDATE processed SET result=?", (json.dumps(row),))
        reader = _native.CatalogReader(str(root))
        page = json.loads(reader.page("", 1))[0]
        if valid:
            assert page["prompt"]["terms"] == [["0", "0"]]
            receipt = source_receipt(reader, "A000001", page["prompt"]["terms"], ["-2", "0", "3", "140"])
            assert receipt["prompt_start"] == 1 and receipt["verified_end"]
        else:
            assert page["error"]
            with pytest.raises(ValueError):
                source_receipt(reader, "A000001", [("0", "0")], [])


def test_replacement_worker_uses_submitted_revision_and_rules(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    snapshot = matching.project_catalog(root, tmp_path / "prompts")
    identity = "(program (return $index))"
    package = json.loads(_native.frozen_package(identity, []))
    guest = _native.guest_bytes()
    first = _native.binding_identity(identity, [], json.dumps(package), guest)
    package["rules"]["fuel"] -= 1
    assert _native.binding_identity(identity, [], json.dumps(package), guest) != first
    (root / "snapshot.json").write_text('{"commit":"replacement"}')
    with closing(TestedStore(tmp_path / "cache.sqlite")) as cache:
        with pytest.raises(ValueError, match="snapshot"):
            qualification.OriginalVerifier(root, snapshot, cache)


def test_row_error_is_local_and_empty_pass_reports_source(catalog, tmp_path):

    root = catalog({"A000001": [(0, 0), (1, 1)], "A000002": [(0, 0), (1, 1)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=NULL WHERE aid='A000001'")
    with Run(root, tmp_path / "mixed", "cpu") as run:
        assert [p["entry"] for p in next_page(run)] == ["A000002"]
        assert run.progress()["source_errors"] == 1
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=NULL")
    with Run(root, tmp_path / "bad", "cpu") as run:
        assert next_page(run) == []
        with pytest.raises(ValueError, match="no usable prompts.*A000002"):
            next_page(run)

def test_repeat_catalog_pass_reuses_prepared_original(catalog):
    import hashlib

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    raw = root / "original"
    raw.write_bytes(b"0 0\n1 1\n2 2\n")
    with sqlite3.connect(root / "inventory.sqlite") as db:
        (saved,) = db.execute("SELECT result FROM processed").fetchone()
        row = dict(json.loads(saved), raw_path=raw.name, available_terms=3,
                   bfile={"oid": hashlib.sha256(raw.read_bytes()).hexdigest()})
        db.execute("UPDATE processed SET result=?", (json.dumps(row),))
    reader = _native.CatalogReader(str(root))
    first = json.loads(reader.page("", 8))
    assert first[0]["prompt"]["terms"] == [["0", "0"]]
    original = raw.read_bytes()
    raw.unlink()
    assert json.loads(reader.page("", 8)) == first
    retry = _native.CatalogReader(str(root))
    assert json.loads(retry.page("", 8))[0]["error"]
    # A present but incomplete cache copy may even contain a malformed line.
    raw.write_bytes(b"partially copied\xff")
    assert "digest mismatch" in json.loads(retry.page("", 8))[0]["error"]
    raw.write_bytes(original)
    assert json.loads(retry.page("", 8)) == first


def test_catalog_checks_authoritative_objects_on_both_read_paths(catalog):
    import hashlib

    root = catalog({aid: [(0, 0), (3, 3)] for aid in ("A000001", "A000002")})
    raw = b"0 0\n3 3\n140 140\n"
    (root / "cached").write_bytes(raw)
    oid = hashlib.sha256(raw).hexdigest()
    main = "a" * 40
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("CREATE TABLE objects(path TEXT PRIMARY KEY, oid TEXT, bytes INTEGER, error TEXT, storage TEXT)")
        db.execute("UPDATE entries SET entry_oid=?", (main,))
        for n in (1, 2):
            db.execute("INSERT INTO objects VALUES (?,?,?,NULL,'git')",
                       (f"files/A000/b{n:06}.txt", oid, len(raw)))
        db.execute("""UPDATE processed SET result=json_set(result,'$.entry_oid',?,
                   '$.bfile.oid',?,'$.raw_path','cached','$.available_terms',3)""", (main, oid))
        db.commit()
        for field, wrong, original in [("$.entry_oid", "b"*40, main), ("$.bfile.oid", "0"*64, oid)]:
            for count in (2, 3):  # complete projection and original-file path
                db.execute("UPDATE processed SET result=json_set(result,?,?,'$.available_terms',?) WHERE aid='A000001'",
                           (field, wrong, count))
                db.commit()
                reader = _native.CatalogReader(str(root))
                bad, good = json.loads(reader.page("", 8))
                assert bad["error"] and good["prompt"]
                with pytest.raises(ValueError):
                    source_receipt(reader, "A000001", [("0", "0")], [])
            db.execute("UPDATE processed SET result=json_set(result,?,?) WHERE aid='A000001'", (field, original))
            db.commit()
    reader = _native.CatalogReader(str(root))
    evidence = source_receipt(reader, "A000001", [("0", "0")], ["0", "3", "140"])
    assert evidence["verified_end"]


def test_bad_keys_progress_across_pages_and_passes(catalog, tmp_path):
    root = catalog({f"A{i:06d}": [(0, 0), (1, 1)] for i in range(1, 9)})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        for bad in [None, None, "", "A000005x", b"last"]:
            db.execute("INSERT INTO entries(aid) VALUES (?)", (bad,))
    reader = _native.CatalogReader(str(root))
    for _ in range(2):
        cursor, found, errors = "", [], []
        for _ in range(20):
            page = json.loads(reader.page(cursor, 1))
            if not page:
                break
            row, = page
            cursor = row["entry"]
            reader.validate_cursor(cursor)
            (errors if row["error"] else found).append(cursor)
        else:
            raise AssertionError("cursor failed to advance")
        assert found == [f"A{i:06d}" for i in range(1, 9)]
        assert len(set(errors)) == len(errors) == 5
    with Run(root, tmp_path / "run", "cpu") as run:
        while run.passes < 1:
            next_page(run)
        assert run.source_errors >= 5 and "key" in run.last_source_error


def test_warm_page_reads_only_uncached_inventory_payloads(catalog):
    root = catalog({f"A{i:06d}": [(0, 0)] if i % 2 else [(0, 0), (1, 1)] for i in range(129)})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=json_set(result, '$.payload', ?)", ("x" * 65536,))
    reader = _native.CatalogReader(str(root))
    first = json.loads(reader.page("", 128))
    # Linux pread accounting includes reads served from the OS page cache.
    def bytes_read():
        with open("/proc/self/io") as f:
            return int(f.readline().split()[1])
    before = bytes_read()
    mixed = json.loads(reader.page("", 129))
    assert first[1]["error"] == "insufficient terms" and first[0]["prompt"]
    assert mixed[:128] == first and mixed[-1]["entry"] == "A000128"
    assert bytes_read() - before < 512 * 1024


def test_complete_projection_bound_to_receipt_or_original(catalog):
    import hashlib
    from fixtures.catalog import projection_digest

    raw = [(i, i + int(i == 99)) for i in range(100)]
    healthy = [(i, i) for i in range(100)]
    root = catalog({"A000001": raw, "A000002": healthy})
    original = "".join(f"{i} {v}\n" for i, v in raw).encode()
    (root / "pinned").write_bytes(original)
    with sqlite3.connect(root / "inventory.sqlite") as db:
        saved = json.loads(db.execute("SELECT result FROM processed WHERE aid='A000001'").fetchone()[0])
        saved.update(values=[str(v) for _, v in healthy], raw_path="pinned",
                     bfile={"oid": hashlib.sha256(original).hexdigest()})
        for receipt in ({"terms": {"sha256": projection_digest(raw)}}, {"terms": {}}, {}):
            saved["projections"] = receipt
            db.execute("UPDATE processed SET result=? WHERE aid='A000001'", (json.dumps(saved),))
            db.commit()
            reader = _native.CatalogReader(str(root))
            bad, good = json.loads(reader.page("", 8))
            assert bad["error"] and good["prompt"]
            assert json.loads(reader.page("", 8)) == [bad, good]
            indices = [str(i) for i, _ in healthy]
            with pytest.raises(ValueError):
                source_receipt(reader, bad["entry"], good["prompt"]["terms"], indices)
            assert source_receipt(reader, good["entry"], good["prompt"]["terms"], indices)["verified_end"]
        saved["values"][-1] = "100"
        db.execute("UPDATE processed SET result=? WHERE aid='A000001'", (json.dumps(saved),))
    assert json.loads(_native.CatalogReader(str(root)).page("", 1))[0]["prompt"]


def test_refinement_uses_a_visible_miss_and_preserves_the_independent_control(catalog, tmp_path, monkeypatch):
    parent = "(program (local $b bigint) (local $c control) (loop $c (to_control $index) (set $b (add (get $b) (int 1)))) (return (get $b)))"
    ys = [(i, i + 3 * i * (i - 1) // 2) for i in range(100)]
    root = catalog({"A000001": ys, "A000002": ys[:-1] + [(99, -1)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=0, solver_workers=1) as run:
        prompts = next_page(run)
        for prompt in prompts:
            run.submit(prompt, parent, source="model")
        drain_run(run, learn=False)
        assert not run.archive.entry_ids
        seed = next(i for i in range(64) if "(mul " in _native.edits([(parent, 20, i, False)], [0], [0])[0][0])
        monkeypatch.setattr(run.allocation, "stateful", lambda: True)
        monkeypatch.setattr(run, "edit_input", lambda prompt, p: (p["structure"], 20, seed, False))
        for _, (prompt, (source, positions, retry), tags) in run.edit_proposals(prompts, range(2)).items():
            assert retry >= 2 and tags["operation"] == "stateful_mutation"
            run.propose(prompt, source, positions, retry, source="edit", tags=tags)
        pending = run.workers.pending()
    with Run(root, dest, "cpu", solver_workers=1) as run:
        assert run.workers.pending() == pending
        drain_run(run, learn=False)
        assert run.archive.entry_ids == ["A000001"] and run.parents["A000002"].perfect
        # A failed full fit has exactly one retry at the saved visible miss.
        old = pending[0][1]
        run.accept_results([("solver", old, dict(outcome="inconsistent", ground=None), None)])
        retry = take_job(run.workers, "solver")
        assert retry["subset"] == [old["retry_position"]]
    assert json.loads(command("replay", "--state", dest, "--catalog", root, "--entry", "A000001").stdout)[0]["outcome"] == "pass"
