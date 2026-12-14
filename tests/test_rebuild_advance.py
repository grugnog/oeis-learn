"""Disposable G1–G3 contract for the interval and cutover tasks."""
import json
import sqlite3
from contextlib import ExitStack, closing
import pytest

from oeis_learn import _native, clean_state
from oeis_learn.rebuild import rebuild
from oeis_learn.rewrite import review
from oeis_learn.run import Run
from oeis_learn.state import saved_status


@pytest.fixture
def advancing(catalog, tmp_path):
    root = catalog({"A000001": [(i, int(i >= 20)) for i in range(28)]})
    state = tmp_path / "source"
    structure = "(program (return (select (lt $index (param.get p0)) (int 0) (param.get p1))))"
    with ExitStack() as stack:
        run = stack.enter_context(closing(Run(root, state, "cpu", seed=31)))
        prompt, = run.page()
        def add(n):
            args = ["20", n]
            pkg = json.loads(_native.frozen_package(structure, args))
            run.verified(review(run.reader, prompt, structure, args, pkg, _native.guest_bytes()))
        add("0")
        run.save()
        early = tmp_path / "source.history"
        missing = tmp_path / "remounted"
        early.rename(missing)
        def advance(*, train=False):
            missing.rename(early)
            run.save()
            add("1")
            if train:
                run.submit(prompt, "(program (return (int 0)))")
                run.drain(learn=False)
                run.update_learner(1)
            run.save()
            stack.close()
        yield root, state, advance


def test_advancing_source_and_repaired_history(advancing):
    root, source, advance = advancing
    initial = rebuild(root, source)
    assert initial["receipt"]["generation"] == 1 and initial["dispositions"] == {"unresolved": 1}
    advance()
    final = rebuild(root, source, selective=False)
    assert final["receipt"]["generation"] == 3 and final["original_rows"] == 2
    assert final["eligible_representatives"] == 1
    winner, = [r for r in final["inputs"] if r["disposition"] == "representative"]
    assert winner["rewrite_evidence"]["original"]["assignment"] == ["20", "1"]


@pytest.mark.parametrize("clean", [False, True])
def test_interrupted_advance_preserves_frontier(advancing, tmp_path, clean):
    root, source, advance = advancing
    dest = tmp_path / "candidate"
    def build(**options):
        return rebuild(root, source, destination=dest, clean=clean,
                       history=tmp_path / "new-history" if clean else None, **options)
    build(generation=1)
    advance()
    assert build()["receipt"]["generation"] == 1
    def interrupt(generation):
        assert generation == 2
        raise InterruptedError
    with pytest.raises(InterruptedError):
        build(advance_to=3, after_interval=interrupt)
    with closing(sqlite3.connect(tmp_path / ".candidate.requalify" / "journal.sqlite")) as db:
        assert db.execute("SELECT frontier FROM advancing").fetchone() == (2,)
    final = build(advance_to=3)
    oracle = rebuild(root, source, selective=False)
    assert final["inputs"] == build(advance_to=3)["inputs"]
    for key in ("dispositions", "eligible_representatives", "original_rows", "bands"):
        assert final[key] == oracle[key]


IMAGE = "sha256:" + "a" * 64
REV = "a"*40


@pytest.fixture(autouse=True)
def image_store(monkeypatch):
    monkeypatch.setattr(clean_state, "image_identity", lambda image: (image, image[7:47]), raising=False)
    monkeypatch.setattr(_native, "build_revision", lambda: REV)


@pytest.mark.parametrize("fault", ["later_save", "different_run", "continuation", "pause", "space", "busy", "bulk", "corrupt"])
def test_refuse_unsafe_switch(advancing, tmp_path, fault):
    root, source, advance = advancing
    advance()
    candidate = tmp_path / "candidate"
    rebuild(root, source, destination=candidate, clean=True, history=tmp_path / "history")
    launch = tmp_path / "launch.json"
    launch.write_text(json.dumps(dict(state=str(source), history=str(tmp_path / "source.history"),
                                      history_roots=[], catalog=str(root), image=IMAGE, revision=REV)))
    prior = launch.read_bytes()
    pin = clean_state.selected(source, 3)[0]
    if fault == "different_run":
        pin["run_id"] = "unrelated"
    if fault == "later_save":
        with Run(root, source, "cpu") as live:
            live.save()
    visited = []
    def validate(clone):
        assert clone != candidate and clone.is_relative_to(tmp_path)
        visited.append(clone)
        if fault == "corrupt":
            with closing(sqlite3.connect(candidate / "archive.sqlite")) as db, db:
                db.execute("UPDATE clean_events SET extra=json_set(extra,'$.tampered',1)")
        return fault != "continuation"
    messages = dict(later_save="head", different_run="head", continuation="continuation",
                    pause="pause", space="space", busy="another writer", bulk="bulk", corrupt="digest|generation")
    with ExitStack() as stack:
        if fault == "busy":
            stack.enter_context(clean_state.lock(source / "writer.lock"))
        with pytest.raises((ValueError, RuntimeError, TimeoutError), match=messages[fault]):
            clean_state.cutover(root, source, candidate, launch, expected=pin, continuation=validate,
                                max_bulk_seconds=0 if fault == "bulk" else 180,
                                image=IMAGE, authorize=True, max_extra_bytes=1 if fault == "space" else 10**9,
                                pause_seconds=0 if fault == "pause" else 60)
    if fault in ("continuation", "corrupt"):
        assert visited
    assert launch.read_bytes() == prior
    assert saved_status(source)["save_generation"] >= 3


def test_clean_publication_and_second_conversion(advancing, tmp_path):
    from oeis_learn import compact
    root, source, advance = advancing
    dest = tmp_path / "first"
    history = tmp_path / "cold"
    def build():
        return rebuild(root, source, destination=dest, clean=True, history=history)
    assert not build()["published"] and not dest.exists()
    advance()
    first = build()
    assert first["published"] and first["receipt"]["generation"] == 1
    assert build() == first
    with closing(sqlite3.connect(dest / "archive.sqlite")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (6,)
        extra, = db.execute("SELECT extra FROM clean_events").fetchone()
        assert json.loads(extra)["rebuild_input"] == first["inputs"][0]["input"]
        prior, = compact.expand(json.loads(extra)["rewrite"], [history])["prior_attempts"]
        assert "missing key" in prior["detail"]
    (tmp_path / "source.history").rename(tmp_path / "unmounted")
    again = rebuild(root, dest, destination=tmp_path / "second", clean=True, history=tmp_path / "second-cold")
    assert again["inputs"] == first["inputs"]
    assert saved_status(tmp_path / "second")["verified_structures"] == first["eligible_representatives"]
    with pytest.raises(ValueError, match="history|overlap"):
        rebuild(root, source, destination=tmp_path / "bad", clean=True, history=dest / "nested",
                history_roots=[dest])


def test_refuse_changed_prefix(advancing, tmp_path):
    root, source, advance = advancing
    options = dict(destination=tmp_path / "dest", clean=True, history=tmp_path / "history")
    rebuild(root, source, **options)
    advance()
    with closing(sqlite3.connect(source / "archive.sqlite")) as db, db:
        db.execute("UPDATE generations SET summary=json_set(summary,'$.model_extra',1) WHERE id=1")
    with pytest.raises(ValueError, match="prefix"):
        rebuild(root, source, advance_to=3, **options)
    assert not options["destination"].exists()


def test_preserve_pending_search_and_novelty(catalog, tmp_path, monkeypatch):
    from oeis_learn.workers import Workers
    from oeis_learn.state import load_checkpoint
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, dest = tmp_path / "source", tmp_path / "dest"
    with closing(Run(root, source, "cpu")) as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return $index))")
        run.drain(learn=False)
        run.save()
        run.novelty.record_template("a" * 64)
        run.submit(prompt, "(program (return (add $index (int 0))))")
        run.pending_training_draws = [1]
        run.learn_due = True
        run.workers.ordinary_since_optional = 4
        run.save()

    monkeypatch.setattr(Workers, "submit", lambda *a: pytest.fail("dispatched during publication"))
    def bundle(path, n):
        return load_checkpoint(path / f"generation-{n:08d}.pt", saved_status(path)["checkpoint_digest"])
    before = bundle(source, 2)
    assert before["pending_search"]["jobs"]
    options = dict(destination=dest, clean=True, history=tmp_path / "cold")
    rebuild(root, source, generation=1, **options)
    rebuild(root, source, advance_to=2, **options)
    after = bundle(dest, 1)
    for key in ("pending_search", "random_proposals", "catalog_order_cursor", "best_visible"):
        assert before[key] == after[key]
    for key in ("search", "learning"):
        assert before["rng"][key] == after["rng"][key]
    assert before["rng"]["torch"].equal(after["rng"]["torch"])
    with closing(sqlite3.connect(dest / "archive.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM proposal_templates").fetchone() == (1,)


def test_revisit_changed_evidence_on_advance(catalog, tmp_path, monkeypatch):
    from oeis_learn import rebuild as migration
    root = catalog({"A000001": [(i, i) for i in range(25)]})
    source = tmp_path / "source"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
        run.save()
    opts = dict(destination=tmp_path / "dest", clean=True, history=tmp_path / "history")
    rebuild(root, source, generation=1, **opts)
    with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain','infinite')")
    calls = []
    review_one = migration.review
    def observe(*args, **kwargs):
        calls.append(args[1]["entry"])
        return review_one(*args, **kwargs)
    monkeypatch.setattr(migration, "review", observe)
    for _ in range(2):
        assert rebuild(root, source, advance_to=2, **opts)["original_rows"] == 1
    assert calls == ["A000001"]


@pytest.mark.parametrize("learn", [False, True])
def test_switch_only_the_untouched_candidate_and_rollback(advancing, tmp_path, learn):
    root, source, advance = advancing
    candidate, history, launch = (tmp_path / name for name in ("prepared", "new-history", "launch.json"))
    rebuild(root, source, destination=candidate, clean=True, history=history,
            history_roots=[tmp_path / "remounted"])
    advance()
    old = dict(state=str(source), catalog=str(root), history=str(tmp_path / "source.history"),
               history_roots=[], image="sha256:" + "b" * 64, revision="b"*40)
    launch.write_text(json.dumps(old))
    before = launch.read_bytes()
    pin = clean_state.selected(source, None)[0]
    options = dict(expected=pin, image=IMAGE, pause_seconds=60, max_extra_bytes=10**9)
    with pytest.raises(ValueError, match="authorization"):
        clean_state.cutover(root, source, candidate, launch, **options)
    assert launch.read_bytes() == before
    selection = clean_state.cutover(root, source, candidate, launch, authorize=True, **options)
    assert json.loads(launch.read_bytes()) == selection
    assert selection["state"] == str(candidate) and selection["history"] == str(history)
    assert selection["image"] == IMAGE and selection["catalog"] == str(root)
    assert selection["revision"] == REV
    assert selection["source"] == pin and selection["target"]["generation"] == 1
    assert selection["validation"]["model_version"] == pin["model_version"] + 1
    assert saved_status(candidate)["model_version"] == pin["model_version"]
    assert saved_status(candidate)["rebuild_source"]["generation"] == 3
    assert saved_status(source)["save_generation"] == 3
    if learn:
        with Run(root, candidate, "cpu") as run:
            run.update_learner(1)
        with pytest.raises(ValueError, match="advanced"):
            clean_state.rollback(launch, authorize=True)
        assert json.loads(launch.read_bytes()) == selection
    else:
        from unittest.mock import patch
        with patch.object(clean_state, "image_identity", return_value=(old["image"], REV)):
            with pytest.raises(ValueError, match="image"):
                clean_state.rollback(launch, authorize=True)
        assert json.loads(launch.read_bytes()) == selection
        clean_state.rollback(launch, authorize=True)
        assert launch.read_bytes() == before


def test_launcher_reads_one_locked_selection(tmp_path):
    import os
    import subprocess
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    for directory in ("active", "catalog", "earlier", "writable"):
        (tmp_path / directory).mkdir()
    config = tmp_path / "launch.json"
    config.write_text(json.dumps(dict(state=str(tmp_path / "active"), catalog=str(tmp_path / "catalog"),
                                     image=IMAGE, revision=REV, history=str(tmp_path / "writable"),
                                     history_roots=[str(tmp_path / "earlier")])))
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    stub = tmp_path / "podman"
    stub.write_text("""#!/usr/bin/env bash
case $1 in
  image) if [[ $4 == '{{.Id}}' ]]; then echo "$5"; else echo "$REV"; fi ;;
  --runtime=crun) printf '%s\\n' "$@" ;;
  *) exit 99 ;;
esac
""")
    stub.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", REV=head, OEIS_LAUNCH_FILE=str(config),
               OEIS_RUN="/unused", OEIS_HISTORY_DIR="/unused")
    def start():
        return subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=env, text=True, capture_output=True)
    with clean_state.lock(tmp_path / "launch.json.lock"):
        assert start().returncode != 0
    mismatch = start()
    assert mismatch.returncode == 1 and "differs from validated launch selection" in mismatch.stderr
    env["REV"] = REV
    result = start()
    assert result.returncode == 0, result.stderr
    assert "OEIS_CODE_REVISION=" + REV in result.stdout
    assert "/unused" not in result.stdout and IMAGE in result.stdout
    for folder in ("active", "catalog", "writable", "earlier"):
        assert f"src={tmp_path / folder}," in result.stdout


def test_advancing_quickstart_and_next_draws(advancing, tmp_path):
    from conftest import command
    from oeis_learn.rebuild import rebuild
    from oeis_learn.state import load_checkpoint

    root, source, advance = advancing
    earlier = tmp_path / "remounted"
    candidate = tmp_path / "candidate"
    cli = ("requalify", "--catalog", root, "--state", source, "--history-root", earlier)
    target = ("--destination", candidate, "--clean", "--history", tmp_path / "history")
    def invoke(*args):
        return json.loads(command(*args).stdout)

    first = invoke(*cli, "--report-only", "--generation", 1)
    assert first["original_rows"] == 1 and not first["unresolved"]
    initial = invoke(*cli, *target, "--generation", 1)
    # Rotate G1 out of live retention during a separate initial evaluation.
    other = tmp_path / "concurrent"
    pinned = rebuild(root, source, destination=other, history_roots=[earlier], clean=True,
                     history=tmp_path / "other-history", after_batch=lambda _: advance(train=True))
    assert pinned["inputs"] == initial["inputs"]
    resumed = invoke(*cli, *target, "--generation", 1, "--rebuild-workers", 2)
    assert resumed["target"] == initial["target"]
    final = invoke(*cli, *target, "--advance-to", 3)
    assert invoke("status", "--state", candidate)["rebuild_source"]["generation"] == 3
    assert invoke(*cli, *target, "--advance-to", 3)["target"] == final["target"]
    oracle = tmp_path / "exhaustive"
    full = rebuild(root, source, destination=oracle, history=tmp_path / "oracle-history",
                   clean=True, selective=False)
    second = tmp_path / "second"
    repeated = rebuild(root, candidate, destination=second, history=tmp_path / "second-history", clean=True)
    assert final["inputs"] == full["inputs"] == repeated["inputs"]

    def next_work(path):
        receipt, _, name = clean_state.selected(path, None)
        bundle = load_checkpoint(path / name, receipt["checkpoint_digest"])
        with closing(Run(root, path, "cpu", inspect_only=True)) as run:
            assert run.writer.version == 1 and run.parents
            draws = [list(run.archive.sample_examples(run.learning_rng, 1)) for _ in range(4)]
            assert draws[0]
            return (bundle["learner"], bundle["pending_search"], run.rng.random(), draws,
                    run.archive.training_rows, run.parents["A000001"].winner)
    expected = next_work(source)
    for path in (candidate, oracle, second):
        assert clean_state.same_checkpoint_value(expected, next_work(path))


@pytest.mark.parametrize("damage", ["snapshot", "target", "winner", "retry", "context"])
def test_reject_damaged_pin_or_batch(advancing, tmp_path, damage):
    root, source, advance = advancing
    advance()
    dest = tmp_path / "verified"
    options = dict(clean=True, destination=dest, history=tmp_path / "hist")
    rebuild(root, source, generation=2, **options)
    rebuild(root, source, advance_to=3, **options)
    before = saved_status(dest)
    work = tmp_path / ".verified.requalify"
    file = "advance-3/source.sqlite" if damage == "snapshot" else "journal.sqlite"
    with closing(sqlite3.connect(work / file)) as db, db:
        if damage == "context":
            from oeis_learn.rebuild import seal_input
            identity, = db.execute("SELECT id FROM inputs WHERE rowid=2").fetchone()
            seal_input(db, identity, "other-policy")
        else:
            db.execute(dict(snapshot="UPDATE generations SET counts='{}' WHERE id=1",
                            target="UPDATE inputs SET data=json_set(data,'$.evidence.target',json('[99]')) WHERE rowid=2",
                            winner="UPDATE inputs SET representative='invalid' WHERE rowid=2",
                            retry="INSERT INTO retries SELECT id,'{}' FROM inputs WHERE rowid=2")[damage])
        assert db.total_changes
    with pytest.raises(ValueError, match="pin|batch|journal"):
        rebuild(root, source, **options)
    assert saved_status(dest) == before


@pytest.mark.parametrize("damage", ["target", "verdict", "index", "guest"])
def test_existing_clean_candidate_checks_payloads(advancing, tmp_path, damage):
    root, source, advance = advancing
    advance()
    dest = tmp_path / "verified"
    opts = dict(clean=True, destination=dest, history=tmp_path / "hist")
    assert rebuild(root, source, **opts)["published"]
    import os
    path = dest / "archive.sqlite"
    stamp = path.stat()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(dict(target="UPDATE clean_objects SET value='[42]' WHERE id IN (SELECT target FROM clean_programs)",
                        verdict="UPDATE clean_objects SET value='{}' WHERE id IN (SELECT verdict FROM clean_results)",
                        index="UPDATE clean_results SET held_out=held_out+1",
                        guest="UPDATE guests SET bytes=x'01'")[damage])
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with pytest.raises(ValueError, match="qualification|guest|compact|recovery|candidate"):
        rebuild(root, source, **opts)


def test_live_event_survives_policy_change_and_second_conversion(advancing, tmp_path):
    from oeis_learn import compact, qualification
    root, source, advance = advancing
    advance()
    with closing(sqlite3.connect(source / "archive.sqlite")) as db:
        original = {a[0]: a for a in db.execute("SELECT * FROM qualification_audits")}
    for i, rules in enumerate(([], None)):
        dest, history = tmp_path / f"out{i}", tmp_path / f"cold{i}"
        assert rebuild(root, source, destination=dest, clean=True, history=history, rules=rules)["published"]
        if not i:
            (tmp_path / "source.history").rename(tmp_path / "detached")
        with closing(sqlite3.connect(dest / "archive.sqlite")) as db:
            seen = set()
            for raw, in db.execute("SELECT extra FROM clean_events"):
                full = compact.expand(json.loads(raw)["rewrite"], [history])
                row = full["incoming_audit"]
                audit = qualification.AuditRow(**{k: row[k] for k in qualification.AuditRow._fields})
                audit = audit._replace(wasm=bytes(audit.wasm))
                assert audit == original[audit.id]
                assert qualification.read_record(audit, _native.CatalogReader(str(root)).revision)
                assert row["rewrite"]["original"] == full["original"]
                seen.add(audit.id)
            assert seen == original.keys()
        source = dest


def test_ordinary_resume_rechecks_source_and_refuses_moving_batch(advancing, tmp_path, monkeypatch):
    from oeis_learn import rebuild as migration
    root, source, advance = advancing
    advance()
    opts = dict(destination=tmp_path / "dest", clean=True, history=tmp_path / "cold")
    def change(value):
        with closing(sqlite3.connect(root / "inventory.sqlite")) as db, db:
            db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain',?)", (value,))
    assert rebuild(root, source, **opts)["published"]
    change("infinite")
    real = migration.evaluate_one
    def moving(*args):
        result = real(*args)
        change("finite")
        return result
    with monkeypatch.context() as m:
        m.setattr(migration, "evaluate_one", moving)
        with pytest.raises(ValueError, match="catalog changed"):
            rebuild(root, source, batch_size=1, **opts)
    result = rebuild(root, source, **opts)
    oracle = rebuild(root, source, selective=False)
    assert result["dispositions"] == oracle["dispositions"]


def test_superseded_snapshots_retire_after_durable_advance(advancing, tmp_path):
    root, source, advance = advancing
    opts = dict(destination=tmp_path / "dest", clean=True, history=tmp_path / "history",
                history_roots=[tmp_path / "remounted"])
    rebuild(root, source, generation=1, **opts)
    advance()
    rebuild(root, source, advance_to=2, **opts)
    work = tmp_path / ".dest.requalify"
    assert (work / "advance-2/source.sqlite").exists()
    assert not (work / "source.sqlite").exists()
    rebuild(root, source, advance_to=3, **opts)
    assert not (work / "advance-2/source.sqlite").exists()
    assert rebuild(root, source, **opts)["receipt"]["generation"] == 3


@pytest.mark.parametrize("point", ["before_writer", "validate_clone", "same_head", "delta"])
def test_pause_deadline_interrupts_slow_clone_and_releases_lock(advancing, tmp_path, monkeypatch, point):
    import time
    root, source, advance = advancing
    if point != "delta":
        advance()
    dest = tmp_path / "dest"
    history = tmp_path / "history"
    rebuild(root, source, destination=dest, clean=True, history=history, history_roots=[tmp_path / "remounted"])
    if point == "delta":
        advance()
    launch = tmp_path / "launch.json"
    launch.write_text(json.dumps(dict(catalog=str(root), state=str(source), history_roots=[],
                                      history=str(tmp_path / "source.history"), image=IMAGE, revision=REV)))
    original = launch.read_bytes()
    reached = []
    lock = clean_state.lock
    writer = source / "writer.lock"
    launcher = launch.with_name(launch.name + ".lock")
    # Repacking needs a real G1 -> G3 advance before the injected delay.
    budget = 5 if point == "delta" else 1

    def slow(*args, **kwargs):
        reached.append(point)
        with pytest.raises(ValueError, match="another writer"):
            with lock(launcher if point == "before_writer" else writer):
                pass
        time.sleep(budget + 4)
        pytest.fail("blocked operation exceeded deadline")

    if point == "before_writer":
        def delay_writer(path, **kwargs):
            if path == writer:
                slow()
            return lock(path, **kwargs)
        monkeypatch.setattr(clean_state, "lock", delay_writer)
    elif point == "same_head":
        monkeypatch.setattr("oeis_learn.rebuild.rebuild", slow)
    else:
        monkeypatch.setattr(clean_state, "validate_clone" if point == "validate_clone" else "import_selected", slow)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="pause"):
        clean_state.cutover(root, source, dest, launch, authorize=True, image=IMAGE,
                            max_extra_bytes=10**9, pause_seconds=budget)
    with lock(launcher), lock(writer):
        assert reached == [point]
        assert budget <= time.monotonic() - started < budget + 1
        assert launch.read_bytes() == original


def test_same_head_skips_population_and_delta_uses_new_events_only(advancing, tmp_path, monkeypatch):
    from oeis_learn import rebuild as migration
    from oeis_learn.rebuild_inventory import Progress
    root, source, advance = advancing
    opts = dict(destination=tmp_path / "dest", clean=True, history=tmp_path / "history",
                history_roots=[tmp_path / "remounted"])
    rebuild(root, source, generation=1, **opts)
    real = migration.inputs
    seen = []
    def counted(*args, **kwargs):
        for item in real(*args, **kwargs):
            seen.append(item[2])
            yield item
    monkeypatch.setattr(migration, "inputs", counted)
    rebuild(root, source, advance_to=1, progress=Progress(), **opts)
    assert not seen
    advance()
    result = rebuild(root, source, advance_to=3, **opts)
    assert seen == [3]
    assert result["dispositions"] == rebuild(root, source, selective=False)["dispositions"]


@pytest.mark.parametrize("damage", ["verdict", "program", "object"])
def test_dangling_nonwinner_blocks_rebuild(advancing, tmp_path, damage):
    root, source, advance = advancing
    advance()
    dest = tmp_path / "out"
    with closing(sqlite3.connect(source / "archive.sqlite")) as db, db:
        key, result = db.execute("SELECT id,result FROM clean_events WHERE representative=0").fetchone()
        program, obj = db.execute("SELECT program,verdict FROM clean_results WHERE id=?", (result,)).fetchone()
        table, identity = dict(verdict=("clean_results", result), program=("clean_programs", program),
                               object=("clean_objects", obj))[damage]
        db.execute(f"DELETE FROM {table} WHERE id=?", (identity,))
    with pytest.raises(ValueError, match=key):
        rebuild(root, source, clean=True, destination=dest, history=tmp_path/"hist")
    assert not (dest/"archive.sqlite").exists()


def test_source_change_between_commits(advancing, tmp_path):
    root, source, advance = advancing
    advance()
    dest = tmp_path/"dest"
    opts = dict(destination=dest, history=tmp_path/"hist", clean=True, batch_size=1)
    def change(n):
        if n == 1:
            with closing(sqlite3.connect(root/"inventory.sqlite")) as db, db:
                db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain','finite')")
    with pytest.raises(ValueError, match="catalog changed"):
        rebuild(root, source, after_batch=change, **opts)
    assert not (dest/"archive.sqlite").exists()
    assert rebuild(root, source, **opts)["inputs"] == rebuild(
            root, source, destination=tmp_path/"oracle", selective=False)["inputs"]


@pytest.mark.parametrize("damage", ["marker", "stage"])
def test_grouping_restart_recovers_or_rejects(advancing, tmp_path, damage):
    root, source, advance = advancing
    advance()
    dest = tmp_path/"dest"
    opts = dict(destination=dest, history=tmp_path/"hist", clean=True)
    def interrupt(n):
        assert n == 2
        raise InterruptedError
    with pytest.raises(InterruptedError):
        rebuild(root, source, after_batch=interrupt, **opts)
    with closing(sqlite3.connect(tmp_path/".dest.requalify"/"journal.sqlite")) as db, db:
        db.execute("DELETE FROM dirty_groups")
        if damage == "stage":
            db.execute("UPDATE progress SET stage='published'")
    if damage == "stage":
        with pytest.raises(ValueError, match="cursor|journal"):
            rebuild(root, source, **opts)
        assert not dest.exists()
    else:
        actual = rebuild(root, source, **opts)
        assert actual["inputs"] == rebuild(
            root, source, destination=tmp_path/"oracle", selective=False)["inputs"]
        assert actual["donors"] == 1


def test_spill_over_limit_prevents_promotion_and_can_resume(advancing, tmp_path, monkeypatch):
    import tempfile
    from oeis_learn.rebuild_inventory import Progress
    root, source, advance = advancing
    advance()
    dest = tmp_path / "bounded"
    opts = dict(destination=dest, history=tmp_path/"cold", clean=True)
    original = clean_state.import_selected
    monitor = Progress(max_bytes=64<<20)
    def spike(*args):
        with tempfile.TemporaryFile(dir=tmp_path) as spill:
            import os
            os.posix_fallocate(spill.fileno(), 0, 70<<20)
            args[2].execute("""WITH RECURSIVE steps(x) AS (VALUES(1) UNION ALL
                              SELECT x+1 FROM steps WHERE x<2000) SELECT sum(x) FROM steps""").fetchone()
        original(*args)
    with monkeypatch.context() as patch:
        patch.setattr(clean_state, "import_selected", spike)
        with pytest.raises(ValueError, match="space"):
            rebuild(root, source, progress=monitor, **opts)
    assert not dest.exists() and sum(monitor.peak.values()) >= 70<<20
    assert rebuild(root, source, progress=Progress(max_bytes=64<<20), **opts)["published"]


@pytest.mark.parametrize("when", ["interval", "clone"])
def test_dependency_drift_between_intervals_or_during_validation(advancing, tmp_path, when):
    root, source, advance = advancing
    candidate = tmp_path/"prepared"
    opts = dict(destination=candidate, history=tmp_path/"history", clean=True)
    rebuild(root, source, history_roots=[tmp_path/"remounted"], **opts)
    advance()
    launch = tmp_path/"launch.json"
    launch.write_text(json.dumps(dict(catalog=str(root), state=str(source), history_roots=[],
                                      history=str(tmp_path/"source.history"), image=IMAGE, revision=REV)))
    before = launch.read_bytes()
    def change(_):
        with closing(sqlite3.connect(root/"inventory.sqlite")) as db, db:
            db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain','finite')")
        return True
    # Clone replay may independently catch a changed verdict before the final seal.
    with pytest.raises(ValueError, match="catalog changed|replayed qualification differs"):
        if when == "interval":
            rebuild(root, source, advance_to=3, after_interval=change, **opts)
        else:
            clean_state.cutover(root, source, candidate, launch, authorize=True, image=IMAGE,
                                pause_seconds=60, max_extra_bytes=10**9, continuation=change)
    assert launch.read_bytes() == before
    assert rebuild(root, source, advance_to=3, **opts)["inputs"] == rebuild(
            root, source, destination=tmp_path/"oracle", selective=False)["inputs"]
