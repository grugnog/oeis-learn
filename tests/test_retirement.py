"""Only the migration reader may interpret pre-cutover save layouts."""
import json

import pytest

from fixtures.drivers import drain_run, next_page
from oeis_learn.cli import main
from oeis_learn.run import Run


def test_historical_archive_is_read_only_and_requires_migration(stopped_publication):
    from oeis_learn.state import saved_status

    source = stopped_publication
    (source.state / "writer.lock").unlink()

    def inventory():
        return {p.relative_to(source.state): p.read_bytes() for p in source.state.rglob("*") if p.is_file()}

    before = inventory()
    for visit in (lambda: saved_status(source.state), lambda: Run(source.catalog, source.state, "cpu")):
        with pytest.raises(ValueError, match="migrate --preview"):
            visit()
        assert before == inventory()


def test_saved_public_commands(catalog, tmp_path, capsys):
    root = catalog({"A000001": [(i, i) for i in range(41)]})
    directory = tmp_path / "state"
    with Run(root, directory, "cpu", fast_workers=1, solver_workers=1, check_workers=1) as run:
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
        run.save()
    state = ["--state", str(directory)]
    capsys.readouterr()
    assert main(["status", *state]) == 0
    generation = json.loads(capsys.readouterr().out)["save_generation"]
    assert generation >= 2
    assert main(["benchmark", *state, "--start", "1", "--end", str(generation)]) == 0
    assert json.loads(capsys.readouterr().out)["end_generation"] == generation
    assert main(["benchmark", *state, "--start", "2", "--end", "1"]) != 0
    assert "earlier" in capsys.readouterr().err
    for kind in ("sequences", "programs"):
        assert main(["list", kind, *state, "--format", "jsonl"]) == 0
        assert "A000001" in capsys.readouterr().out
    assert main(["replay", *state, "--catalog", str(root), "--entry", "A000001"]) == 0
    assert "pass" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [
    ["run", "--cross-target-matching"], ["run", "--cross-target-mode", "full"],
    ["score-model", "--checkpoint", "a" * 64], ["list", "programs", "--min-savings", "1"],
    ["list", "programs", "--min-ratio", "1"], ["list", "programs", "--rank", "ratio"],
])
def test_retired_flags_are_not_public(argv, capsys):
    with pytest.raises(SystemExit) as error:
        main([*argv, "--help"])
    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert next(arg for arg in argv if arg.startswith("--")) not in help_text


@pytest.mark.parametrize("command", ["requalify", "clean-state", "restore-evidence"])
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
    offenders = [str(path.relative_to(root)) for area in ("crates", "tests", "scripts", "src")
                 for path in (root / area).rglob("*") if path.suffix in {".py", ".rs"}
                 and dependency.search(path.read_text())]
    assert not offenders
