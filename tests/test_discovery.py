import json
import sqlite3

from conftest import command

from oeis_learn import _native
from oeis_learn.run import Run


def test_discovery_and_replay(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(-7, 93)]
    path = catalog(
        {"A000001": terms, "A000002": terms[:12], "A000003": terms[:-1] + [(92, 93)]}
    )
    state = tmp_path / "run"
    # Choose tokens through the ordinary incremental grammar and decoder.
    from oeis_learn.writer import Writer

    original = Writer.sample

    def controlled(self, memory, padding, budgets, **kwargs):
        return original(self, memory, padding, budgets, choices=forced, **kwargs)

    programs = iter(
        ["(program (return $index))", "(program (return (add $index (int 0))))"] * 8
    )

    def forced(prefix, allowed):
        return [target[len(prefix[i])] for i, target in enumerate(targets)]

    targets = []

    def batch(self, memory, padding, budgets, **kwargs):
        target = json.loads(_native.tokens(next(programs)))
        targets[:] = [target] * len(budgets)
        return controlled(self, memory, padding, [128] * len(budgets), **kwargs)

    monkeypatch.setattr(Writer, "sample", batch)
    with Run(path, state, "cpu", seed=4) as run:
        assert not run.archive.examples
        for _ in range(2):
            run.batch()
            run.drain()
        assert "A000003" not in run.archive.examples
    for aid, kind, count in [("A000001", "full", 100), ("A000002", "short", 12)]:
        rows = json.loads(
            command(
                "replay", "--state", state, "--catalog", path, "--entry", aid
            ).stdout
        )
        assert len(rows) >= 2
        for row in rows:
            assert row["outcome"] == "pass" and row["kind"] == kind
            assert row["checked_indices"] == [str(i) for i, _ in terms[:count]]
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
    assert proc.returncode and "unavailable" in proc.stdout


def test_installed_cold_start(catalog, tmp_path):
    import signal
    import subprocess
    from selectors import EVENT_READ, DefaultSelector
    from time import monotonic

    path = catalog(
        {
            f"A{i:06d}": [(j, j if i % 2 else 0) for j in range(-4, 8)]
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


def test_checker_binds_the_writer_target_to_the_frozen_package(catalog):
    pairs = [(i, i) for i in range(12)]
    reader = _native.CatalogReader(str(catalog({"A000001": pairs})))
    identity = "(program (return $index))"
    exe, _ = json.loads(_native.visible_batch([(identity, [("0", "0")])]))[0]
    encoded = json.dumps(exe)
    jobs = [
        ("A000001", "(program (return (int 0)))", [], encoded),
        ("A000001", identity, [], encoded),
    ]
    (rejected, failures), (accepted, healthy) = json.loads(reader.audit_batch(reader.revision, jobs))
    assert rejected is None and failures == {"invalid_source": 1}
    assert accepted["structure"] == identity and not healthy


def test_old_width_exclusion_uses_the_pinned_main_entry(catalog):
    import hashlib
    import subprocess

    from oeis_learn import _native

    root = catalog({"A000001": []})
    repo = root / "oeisdata.git"
    subprocess.run(["git", "init", "--bare", "--quiet", str(repo)], check=True)
    wide = "9" * 4200
    raw = (
        f"%S A000001 0,0,0\n%V A000001 -{wide},2,3\n%O A000001 -4,1\n%K A000001 fini\n"
    )
    oid = subprocess.check_output(
        ["git", "--git-dir", str(repo), "hash-object", "-w", "--stdin"],
        input=raw,
        text=True,
    ).strip()
    with sqlite3.connect(root / "inventory.sqlite") as db:
        reason = "non-integer or oversized main-entry term"
        db.execute(
            "UPDATE entries SET metadata=?,error=?,entry_oid=?",
            (json.dumps({"offset": -4}), reason, oid),
        )
        db.execute(
            "UPDATE processed SET result=?",
            (
                json.dumps(
                    dict(
                        aid="A000001",
                        status="PROCESSED",
                        reasons=[reason, "incomplete100", "no_bfile_main_terms_only"],
                        entry_oid=oid,
                        bfile=None,
                        raw_path=None,
                        indices=[],
                        values=[],
                        available_terms=0,
                    )
                ),
            ),
        )
        db.execute("CREATE TABLE identity(value TEXT)")
        digest = hashlib.sha256(b'{"commit":"pinned-fixture"}').hexdigest()
        db.execute("INSERT INTO identity VALUES (?)", ("sha256:" + digest,))
    reader = _native.CatalogReader(str(root))
    assert json.loads(reader.page("", 1))[0]["prompt"]["terms"] == [["-4", "-" + wide]]
    (root / "snapshot.json").write_text('{"commit":"another revision"}')
    import pytest

    with pytest.raises(ValueError, match="revision"):
        _native.CatalogReader(str(root))

def test_raw_cardinality_identity_and_prefix(catalog):
    import hashlib
    import pytest

    root = catalog({"A000001": [(0, 0), (3, 3)]})
    raw = b"-2 -2\n0 0\n3 3\n140 140\n"
    (root / "data").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    identity = "(program (return $index))"
    exe = json.dumps(json.loads(_native.visible_batch([(identity, [("0", "0")])]))[0][0])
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
        job = [("A000001", identity, [], exe)]
        if valid:
            assert page["prompt"]["terms"] == [["0", "0"]]
            assert json.loads(reader.audit_batch(reader.revision, job))[0][0]["checked_indices"] == ["0", "3", "140"]
        else:
            assert page["error"]
            with pytest.raises(ValueError):
                reader.audit_batch(reader.revision, job)


def test_replacement_worker_uses_submitted_revision_and_rules(catalog, tmp_path):
    import pytest
    from oeis_learn.state import Archive
    from oeis_learn.workers import native_stage

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    original = _native.CatalogReader(str(root))
    prompt = json.loads(original.page("", 1))[0]["prompt"]
    identity = "(program (return $index))"
    exe, _ = json.loads(_native.visible_batch([(identity, prompt["terms"])]))[0]
    job = dict(prompt=prompt, fit=dict(structure=identity, assignment=[]), executable=exe)
    (root / "snapshot.json").write_text('{"commit":"replacement"}')
    replacement = _native.CatalogReader(str(root))
    with pytest.raises(ValueError, match="revision"):
        native_stage(replacement, "admit", [job])
    discovery = json.loads(original.audit_batch(original.revision, [
        ("A000001", identity, [], json.dumps(exe))
    ]))[0][0]
    archive = Archive(tmp_path / "foreign", replacement.revision)
    try:
        with pytest.raises(ValueError, match="revision"):
            archive.accept(discovery)
        assert archive.entry_ids == [] and not archive.pending
    finally:
        archive.close()
    exe["rules"]["fuel"] += 1
    assert json.loads(original.audit_batch(original.revision, [("A000001", identity, [], json.dumps(exe))])) == [[None, {"invalid_source": 1}]]


def test_row_error_is_local_and_empty_pass_reports_source(catalog, tmp_path):
    import pytest

    root = catalog({"A000001": [(0, 0), (1, 1)], "A000002": [(0, 0), (1, 1)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=NULL WHERE aid='A000001'")
    with Run(root, tmp_path / "mixed", "cpu") as run:
        assert [p["entry"] for p in run.page()] == ["A000002"]
        assert run.progress()["source_errors"] == 1
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=NULL")
    with Run(root, tmp_path / "bad", "cpu") as run:
        assert run.page() == []
        with pytest.raises(ValueError, match="no usable prompts.*A000002"):
            run.page()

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
    raw.write_bytes(original)
    assert json.loads(retry.page("", 8)) == first



def test_catalog_checks_authoritative_objects_on_both_read_paths(catalog):
    import hashlib
    import pytest

    root = catalog({aid: [(0, 0), (3, 3)] for aid in ("A000001", "A000002")})
    raw = b"0 0\n3 3\n140 140\n"
    (root / "cached").write_bytes(raw)
    oid = hashlib.sha256(raw).hexdigest()
    main = "a" * 40
    source = "(program (return $index))"
    package = json.dumps(json.loads(_native.visible_batch([(source, [("0", "0")])]))[0][0])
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
                    reader.audit_batch(reader.revision, [("A000001", source, [], package)])
            db.execute("UPDATE processed SET result=json_set(result,?,?) WHERE aid='A000001'", (field, original))
            db.commit()
    reader = _native.CatalogReader(str(root))
    evidence, failures = json.loads(reader.audit_batch(reader.revision, [("A000001", source, [], package)]))[0]
    assert evidence["checked_indices"] == ["0", "3", "140"] and not failures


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
            run.page()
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
    import pytest
    from conftest import projection_digest

    raw = [(i, i + int(i == 99)) for i in range(100)]
    healthy = [(i, i) for i in range(100)]
    root = catalog({"A000001": raw, "A000002": healthy})
    original = "".join(f"{i} {v}\n" for i, v in raw).encode()
    (root / "pinned").write_bytes(original)
    identity = "(program (return $index))"
    exe = json.dumps(json.loads(_native.visible_batch([(identity, [("0", "0")])]))[0][0])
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
            with pytest.raises(ValueError):
                reader.audit_batch(reader.revision, [(bad["entry"], identity, [], exe)])
            with pytest.raises(ValueError):
                reader.replay(bad["entry"], reader.revision, exe, _native.guest_bytes())
            admitted, failures = json.loads(reader.audit_batch(reader.revision, [(good["entry"], identity, [], exe)]))[0]
            assert admitted["kind"] == "full" and not failures
            assert json.loads(reader.replay(good["entry"], reader.revision, exe, _native.guest_bytes()))["outcome"] == "pass"
        saved["values"][-1] = "100"
        db.execute("UPDATE processed SET result=? WHERE aid='A000001'", (json.dumps(saved),))
    assert json.loads(_native.CatalogReader(str(root)).page("", 1))[0]["prompt"]
