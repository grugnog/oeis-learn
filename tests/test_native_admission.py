"""Private native admission must retain each publication and independent receipt."""

import json
from collections import Counter
from contextlib import closing
from copy import deepcopy

import pytest

from oeis_learn import _native
from oeis_learn.tested import TestedStore as Store
from oeis_learn.workers import audit_job

pytestmark = pytest.mark.skipif(
    not hasattr(_native, "admit"), reason="requires the native admission trial"
)


def _candidate():
    from assessment.cache_trial.admission import audit

    return audit


class Steps:
    def __init__(self):
        self.labels = []
        self.prefix = "audit."
        self.totals = Counter()

    def finish(self, label):
        self.labels.append(label)


def observe(fn, reader, job, cache=None):
    events = []
    steps = Steps()
    answer = fn(
        reader,
        job,
        lambda *args: events.append(("progress", deepcopy(args))),
        lambda item: events.append(("selected", deepcopy(item))),
        cache,
        steps,
    )
    return answer, events, steps.labels, steps.totals


def job(reader, structure, assignment=()):
    return {
        "prompt": json.loads(reader.prompt("A000001")),
        "fit": {"structure": structure, "assignment": list(assignment)},
        "executable": json.loads(_native.frozen_package(structure, list(assignment))),
    }


def test_native_audit_cold_hot_reopen_and_source(catalog, tmp_path):
    candidate = _candidate()
    root = catalog({"A000001": [(i, i) for i in range(-4, 535)]})
    trials = []
    for fn in (audit_job, candidate):
        reader = _native.CatalogReader(str(root))
        path = tmp_path / (fn.__name__ + ".sqlite")
        log = []
        for _ in range(2):
            with closing(Store(path)) as store:
                for expression, values in [
                    ("$index", []),
                    ("(add $index (param.get p0))", ["0"]),
                    ("(add $index (param.get p0))", ["0"]),
                    ("(sub $index (int 1))", []),
                    ("(add $index (int 0))", []),
                ]:
                    item = job(reader, f"(program (return {expression}))", values)
                    log.append(observe(fn, reader, item, store))
                log.append(dict(store.stats))
                log.append(
                    store.db.execute("SELECT * FROM completed ORDER BY 1,2").fetchall()
                )
        trials.append(log)
    assert trials[0] == trials[1]


def test_native_audit_failure_and_interruption(catalog):
    candidate = _candidate()
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    reader = _native.CatalogReader(str(root))
    item = job(reader, "(program (return (add $index (int 0))))")
    for change in (None, "invalid", "historical", "retry", "missing"):
        case = deepcopy(item)
        if change == "invalid":
            case["executable"]["wasm"][-1] ^= 1
        elif change == "historical":
            case["executable"]["rules"]["fuel"] = 10_000_000
        elif change == "retry":
            case["rewrite_fallback"] = {"detail": "interrupted"}
        elif change == "missing":
            next((root / "git-bfiles").iterdir()).rename(root / "removed")
        assert observe(audit_job, reader, case) == observe(candidate, reader, case)


def test_native_immutable_identity(tmp_path):
    from assessment.cache_trial.admission import IdentityPool
    from oeis_learn.tested import encode

    ids = IdentityPool(capacity=2, fingerprint=lambda _: b"collision")
    x = {"field": [0], "payload": "ß"}
    one = ids.prepare("comparison", x)
    x["field"][0] = 1
    two = ids.prepare("comparison", x)
    assert two != one
    assert two.key == encode(["tested/v2", "comparison", x])
    assert two is ids.prepare("comparison", dict(reversed(list(x.items()))))
    assert ids.prepare("qualification", x) != two
    assert len(ids) == 2
