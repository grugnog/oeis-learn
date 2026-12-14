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
        def advance():
            missing.rename(early)
            run.save()
            add("1")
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


@pytest.mark.parametrize("fault", ["later_save", "different_run", "continuation", "pause"])
@pytest.mark.skipif(not hasattr(clean_state, "cutover"), reason="T045 implements the locked cutover")
def test_refuse_unsafe_switch(advancing, tmp_path, fault):
    root, source, advance = advancing
    advance()
    candidate = tmp_path / "candidate"
    rebuild(root, source, destination=candidate)
    launch = tmp_path / "launch.json"
    launch.write_text(json.dumps(dict(state=str(source))))
    prior = launch.read_bytes()
    pin = clean_state.selected(source, 3)[0]
    if fault == "different_run":
        pin["run_id"] = "unrelated"
    if fault == "later_save":
        with Run(root, source, "cpu") as live:
            live.save()
    def validate(clone):
        assert clone != candidate and clone.is_relative_to(tmp_path)
        return fault != "continuation"
    with pytest.raises((ValueError, RuntimeError, TimeoutError)):
        clean_state.cutover(root, source, candidate, launch, expected=pin, continuation=validate,
                            pause_seconds=0 if fault == "pause" else 60)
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
