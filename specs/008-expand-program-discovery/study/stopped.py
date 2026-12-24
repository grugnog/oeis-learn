"""Produce a disposable predecessor at the pinned revision. Run outside the destination."""
import argparse
import hashlib
import json
from contextlib import closing
from pathlib import Path

from conftest import stopped_publication
from fixtures.catalog import fixture_catalog
from fixtures.learner import training_signature
from oeis_learn import _native
from oeis_learn.run import Run


def manifest(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def check(root):
    # Always restore a separate working copy. Opening a real state takes a writer lock.
    with closing(Run(root / "catalog", root / "source", "cpu", seed=321)) as run:
        assert run.archive.generation == 2
        assert run.archive.verified_structures == 3
        assert run.pending_training_draws == [1]
        assert run.workers.pending()
        assert run.learner.optimizer.state
        print("Restored", run.archive.generation, run.learner.writer.version,
              hashlib.sha256(repr(training_signature(run)).encode()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    if args.restore:
        check(args.root)
    else:
        args.root.mkdir(mode=0o700)
        stopped_publication.__wrapped__(fixture_catalog(args.root), args.root)
        print(json.dumps(dict(revision=_native.build_revision(), files=manifest(args.root)), sort_keys=True))
