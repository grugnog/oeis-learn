"""Create tiny predecessor publications, then check private conversion with another build.

Run produce and rollback using the producing wheel. Run verify using the candidate.
The working directory must be disposable and absent before produce.
"""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile

from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from fixtures.drivers import drain_checks, drain_run, next_page
from oeis_learn import cli
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.run import Run

IDENTITY = "(program (return $index))"


def history(root, state):
    digests = {}
    for command in ("replay", "score-model"):
        for generation in (1, 2):
            args = [command, "--state", str(state), "--generation", str(generation)]
            if command == "replay":
                args += ["--catalog", str(root / "catalog"), "--entry", "A000001"]
            output = io.StringIO()
            with redirect_stdout(output):
                assert cli.main(args) == 0
            digests[f"{command}-{generation}"] = sha256(output.getvalue().encode()).hexdigest()
    return digests


def produce(root):
    root.mkdir()
    catalog = fixture_catalog(root)({f"A{j:06}": [(i, i) for i in range(-2, 400+j)] for j in range(1, 9)})
    with Run(catalog, root / "training", "cpu", seed=59, fast_workers=1, check_workers=1, solver_workers=1) as run:
        for step in range(2):
            run.submit(next_page(run)[0], IDENTITY)
            drain_run(run)
            if not step:
                run.save()
    (root / "readers.json").write_text(json.dumps(history(root, root / "training")))
    with CurrentArchive(catalog, root / "overlap") as archive:
        for i in (1, 2):
            archive.enqueue([proposal(i)])
        for _ in range(2):
            job = archive.claim()
            assert job.queue == "fresh"
            archive.receive(job, archive.worker.advance(job))
        archive.publish({}, {}, lambda: 0)
        archive.enqueue([proposal(4, "(program (return (add $index (int 0))))")])
        archive.publish({}, {}, lambda: 0)


def exercise(root, clone, generation, training):
    from oeis_learn import consolidate

    if generation == 1:
        latest = json.loads(max((clone / "recovery").glob("*.commit")).read_bytes())
        path = consolidate.CheckpointVerifier(clone).learner_path(latest)
        path.write_bytes(b"broken")
    if not training:
        with CurrentArchive(root / "catalog", clone) as archive:
            assert archive.generation == generation
            drain_checks(archive)
            assert [p["cursor"] for rows, _ in archive.deliveries() for p in rows] == (
                [1, 2, 4] if generation == 2 else [1, 2])
            assert not archive.ledger.pending()
            archive.publish({}, {}, lambda: 0)
        return
    with Run(root / "catalog", clone, "cpu") as run:
        assert run.archive.generation == generation and run.writer.version == 1
        run.submit(next_page(run)[0], IDENTITY)
        drain_run(run)
        run.save(periodic=True)
        run.settle_checkpoint(wait=True)
    with Run(root / "catalog", clone, "cpu", drain=True) as run:
        drain_run(run)
        assert run.archive.generation > generation and not run.archive.ledger.pending()


def verify(root):
    from oeis_learn import consolidate
    from qualification_replay import verify_routes

    for name in ("overlap", "training"):
        source = root / name
        catalog = root / "catalog"
        before = consolidate.study(source, catalog)
        dest = root / ("prepared-" + name)
        report = consolidate.study(source, catalog, dest, before["digest"])
        verify_routes(source, dest, report)
        if name == "training":
            assert history(root, dest) == json.loads((root / "readers.json").read_text())
        else:
            assert [row["dispositions"]["attached"] for row in report["generations"]] == [1, 1]
        print(json.dumps(report), flush=True)
        for generation in (2, 1):
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                exercise(root, shutil.copytree(dest, Path(tmp) / "exercise"), generation, name == "training")
        assert before["digest"] == consolidate.study(source, catalog)["digest"]


def rollback(root):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        state = shutil.copytree(root / "training", Path(tmp) / "rollback")
        assert history(root, state) == json.loads((root / "readers.json").read_text())
        with Run(root / "catalog", state, "cpu") as run:
            assert run.writer.version == 1 and run.archive.generation == 2


if __name__ == "__main__":
    {"produce": produce, "verify": verify, "rollback": rollback}[sys.argv[1]](Path(sys.argv[2]).absolute())
