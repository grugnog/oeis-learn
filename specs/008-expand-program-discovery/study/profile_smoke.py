"""Recover a portable CPU review from a temporary current-policy training run."""

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zipfile

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "tests")]
from fixtures.catalog import fixture_catalog
from oeis_learn.run import Run
import profile_capture as capture
import profile_report as report
import profile_review as review


def sample(run):
    output = io.StringIO()
    with redirect_stdout(output):
        run.report()
    return json.loads(output.getvalue().strip().splitlines()[-1])


def exercise(directory):
    catalog = fixture_catalog(directory)({
        "A000001": [(n, n) for n in range(40)],
        "A000002": [(n, n) for n in range(48)],
        "A000003": [(n, n * 3 + 2) for n in range(40)],
    })
    state = directory / "state"
    reports = []
    with patch.dict(os.environ, OEIS_PHASE_TIMING="1", OEIS_HANDOFF_METRICS="1"), Run(
            catalog, state, "cpu", current=True, seed=8, fast_workers=1,
            solver_workers=1, check_workers=1) as run:
        first, _, other = run.page()
        reports.append(sample(run))
        run.submit(other, "(program (return (add $index (int 0))))")
        run.drain()
        run.update_learner(1)
        reports.append(sample(run))
        run.submit(first, "(program (return (mul (param.get p0) $index)))")
        run.drain()
        run.update_learner(1)
        run.save()
        reports.append(sample(run))
    record, _ = capture.committed_files(state)
    window = report.training(reports)
    identity = capture.current_identity(state, record, verification=window["verification"])
    if identity["generation"] < 2 or identity["model_version"] != reports[-1]["model_version"]:
        raise ValueError("final publication differs from the measured model")
    system = dict(start_ns=reports[0]["monotonic_ns"], end_ns=reports[-1]["monotonic_ns"],
                  representative=False, training=window)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    return dict(modes=["system"], device="cpu", revision=revision, source_verified=False,
                profile_id=capture.digest(identity), passes={"system": dict(status="limited", number=1)},
                results={"system": system})


def smoke(root):
    root.mkdir(mode=0o700)
    with TemporaryDirectory() as scratch:
        summary = exercise(Path(scratch))
        review.export(root, summary)
    # Only the portable archive remains. The source database is gone.
    archive = root / "review.zip"
    with zipfile.ZipFile(archive) as frozen:
        for name in frozen.namelist():
            raw = frozen.read(name)
            if any(s in raw for s in (b"A000001", b"A000002", b"A000003", b"(program", b"state/current.sqlite")):
                raise ValueError("fixture identifiers or program text in portable archive")
    restored = review.rebuild(archive, root / "summary")
    work = restored["windows"]["system"]["verification"]
    if (work["net"] != 2 or work["gauges"]["pending"][-1] or work["counters"]["checked"] != 4
            or not 0 < work["counters"]["new_offers_used"] <= work["counters"]["offered"]
            or work["counters"]["offers_first_used"] != work["counters"]["new_offers_used"]
            or work["counters"].get("rewrite.training.comparisons", 0) < 3
            or not any(k.endswith(".sqlite_ns") for k in work["details"])):
        raise ValueError("unexpected publication, pending work or missing detailed counters")
    return dict(net=work["net"], pending=work["gauges"]["pending"][-1],
                counters=work["counters"], histograms=sorted(work["details"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new private output directory")
    print(json.dumps(smoke(parser.parse_args().directory), sort_keys=True))
