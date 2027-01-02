"""Stopped current publication with independently countable offers and one shared verdict."""

import hashlib
import json
from contextlib import closing
from types import SimpleNamespace

from oeis_learn import _native
from oeis_learn.run import Run

from .catalog import projection_digest
from .admission import proposal
from .drivers import drain_checks
from .publication import IDENTITY


def stopped(catalog, tmp_path, *, additional=0, length=32, simplified=False, trained=False, templates=False):
    root = catalog({"A000001": [(i, i) for i in range(length)]})
    state = tmp_path / "source"
    with closing(Run(root, state, "cpu", seed=27, fast_workers=1, solver_workers=1, check_workers=1)) as run:
        arc = run.archive
        for cursor in range(1, 6 + additional):
            program = "(program (return (add $index (int 0))))" if simplified and cursor == 1 else IDENTITY
            arc.enqueue([proposal(cursor, program)])
            drain_checks(arc)
            list(arc.deliveries())
        if templates:
            for key in ("a", "b", "c"):
                run.novelty.record_template(key * 64)
        if trained:
            arc.refresh()
            run.update_learner(1)
        run.save()
    return SimpleNamespace(state=state, catalog=root)


def identity_check(prompt, pairs):
    """Recorded identity answers on a known all-matching fixture."""
    if type(pairs) is int:
        pairs = [(i, i) for i in range(pairs)]
    n = min(len(pairs), 10_001)
    assert n >= 20 and all(i == v for i, v in pairs)
    package = json.loads(_native.frozen_package(IDENTITY, []))
    binding = dict(structure=IDENTITY, assignment=[], executable=package)
    history = dict(original=binding, guest_sha256=hashlib.sha256(bytes(_native.guest_bytes())).hexdigest(),
                   version="typed-rewrite/v4", disposition="identical", trace=[], rules=[])
    ended = n == len(pairs)
    check = dict(policy="oeis-indexed-prefix/v2", entry=prompt["entry"], revision=prompt["revision"],
                 checked_indices=[str(i) for i, _ in pairs[:n]], source_id=projection_digest(pairs),
                 matched=n, executed=n, held_out=n - len(prompt["terms"]), source_end=ended,
                 projection_receipt=projection_digest(pairs[:120]), eligible=True, first_failure=None,
                 band="20-99" if n < 100 else "100-999" if n < 1000 else "1000-10001",
                 stop_reason="source_end" if ended else "cap")
    return binding, history, check
