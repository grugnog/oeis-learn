"""Model retention and explicit cleanup of disposable copies."""
import hashlib
import json
import shutil
import zlib
from contextlib import closing

import pytest

from oeis_learn.cli import main
from oeis_learn.run import Run


def test_missing_export_protects_last_full_copy(stopped_publication):
    c = stopped_publication
    (c.state / "model-00000001.pt").unlink()
    with closing(Run(c.catalog, c.state, "cpu")) as run:
        run.save()
    assert (c.state / "generation-00000001.pt").exists()


def test_score_current_and_retained_model(stopped_publication, capsys):
    c = stopped_publication
    capsys.readouterr()
    args = ["score-model", "--state", str(c.state)]
    assert main([*args, "--generation", "2"]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["score"]["entry"] == "A001477" and receipt["score"]["tokens"] == 4
    key = receipt["checkpoint_digest"]
    models = c.state / "models"
    models.mkdir()
    receipt["file"] = key + ".pt"
    path = models / receipt["file"]
    shutil.copyfile(c.state / "model-00000002.pt", path)
    (c.state / "models.json").write_text(json.dumps([receipt]))
    (c.state / "archive.sqlite").rename(c.state / "hidden")
    assert main([*args, "--checkpoint", key]) == 0
    assert json.loads(capsys.readouterr().out) == receipt
    receipts = models.parent / "models.json"
    receipts.write_text("[{}]")
    assert main([*args, "--checkpoint", key]) != 0
    assert "publication receipt" in capsys.readouterr().err
    receipts.write_text(json.dumps([receipt]))
    path.write_bytes(b"corrupt")
    assert main([*args, "--checkpoint", key]) != 0
    assert "digest" in capsys.readouterr().err


def test_restore_evidence_checks_manifest_and_blocks(stopped_publication, tmp_path):
    c = stopped_publication
    cold = c.state / "cold"
    cold.mkdir()
    raw = (c.state / "archive.sqlite").read_bytes()
    key = hashlib.sha256(raw).hexdigest()
    chunk = cold / (key + ".z")
    chunk.write_bytes(zlib.compress(raw))
    manifest = json.dumps({"source/archive.sqlite": [key], "source.history/lineage.sqlite": [key]}).encode()
    pin = hashlib.sha256(manifest).hexdigest()
    (cold / "manifest.json").write_bytes(manifest)
    out = tmp_path / "restored"
    args = ["restore-evidence", "--state", str(c.state), "--destination", str(out), "--manifest-sha256"]
    assert main([*args, "0" * 64]) != 0 and not out.exists()
    chunk.write_bytes(zlib.compress(b"corrupt"))
    assert main([*args, pin]) != 0 and not out.exists()
    chunk.write_bytes(zlib.compress(raw))
    assert main([*args, pin]) == 0
    assert (out / "archive.sqlite").read_bytes() == (out / "history/lineage.sqlite").read_bytes() == raw
    assert main([*args, pin]) != 0


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 999])
def test_unrecognized_archive_is_untouched(stopped_publication, version):
    import sqlite3
    from oeis_learn.state import saved_status

    c = stopped_publication
    with closing(sqlite3.connect(c.state / "archive.sqlite")) as db:
        db.execute(f"PRAGMA user_version={version}")
    (c.state / "writer.lock").unlink()

    def inventory_files():
        return {p.name: p.read_bytes() for p in c.state.iterdir() if p.is_file()}

    before = inventory_files()
    for visit in (lambda: saved_status(c.state), lambda: Run(c.catalog, c.state, "cpu")):
        with pytest.raises(ValueError, match=rf"unsupported archive format {version}.*Git revision 535462c4"):
            visit()
        assert before == inventory_files()


def test_current_public_commands(stopped_publication, capsys):
    import json
    from oeis_learn.cli import main
    c = stopped_publication
    state = ["--state", str(c.state)]
    capsys.readouterr()
    assert main(["status", *state]) == 0
    assert json.loads(capsys.readouterr().out)["save_generation"] == 2
    assert main(["benchmark", *state, "--start", "1", "--end", "2"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["decoded_tokens"] == 0 and stats["optimizer_steps"] == 1
    assert stats["end_generation"] == 2
    assert main(["benchmark", *state, "--start", "2", "--end", "1"]) != 0
    assert "earlier" in capsys.readouterr().err
    for kind in ("sequences", "programs"):
        assert main(["list", kind, *state, "--format", "jsonl"]) == 0
        assert "A000001" in capsys.readouterr().out
    status = main(["replay", *state, "--catalog", str(c.catalog), "--entry", "A000001"])
    rows = json.loads(capsys.readouterr().out)
    assert any(row["outcome"] == "pass" for row in rows)
    assert status == int(any(row["outcome"] != "pass" for row in rows))
    for command in ("run", "build-catalog", "export-rewrite-failures", "replay-rewrite-failures"):
        with pytest.raises(SystemExit) as exit_code:
            main([command, "--help"])
        assert exit_code.value.code == 0

@pytest.mark.parametrize("command", ["requalify", "clean-state"])
def test_retired_commands_are_absent(command, capsys):
    with pytest.raises(SystemExit) as exc:
        main([command, "--help"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_permanent_suites_do_not_import_temporary_studies():
    """A source-only checkout must build and collect after retiring the experiments."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    dependency = re.compile(r"\bspecs[/\\.][\w-]+[/\\.]study\b")
    example = "/".join(("specs", "008-example", "study"))
    assert dependency.search(f'#[path = "../../../{example}/proofs.rs"]')
    assert dependency.search(f'monkeypatch.syspath_prepend("{example}")')
    assert dependency.search("from " + example.replace("/", ".") + " import witness")
    offenders = [str(path.relative_to(root)) for area in ("crates", "tests")
                 for path in (root / area).rglob("*") if path.suffix in {".py", ".rs"}
                 and dependency.search(path.read_text())]
    assert not offenders
