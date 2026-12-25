"""Real visible, original-source and frozen binding inputs for publication tests."""

from contextlib import closing

from oeis_learn import _native, attribution, matching, qualification
from oeis_learn.tested import TestedStore

from .catalog import CatalogEntry

IDENTITY = "(program (return $index))"
BRANCH = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
SHORT, LONG = "A000002", "A000003"


def evaluated(catalog, tmp_path):
    root = catalog({
        "A000001": [(i, -i) for i in range(21)],
        SHORT: [(i, i) for i in range(20)],
        LONG: [(i, i) for i in range(40)],
        "A000004": [(i, 99 if i == 27 else i) for i in range(40)],
        "A000005": CatalogEntry([(i, i) for i in range(20)], source="main"),
        "A000006": CatalogEntry([(i, i) for i in range(20)], source="missing"),
    })
    store = tmp_path / "projection"
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])

    def evaluate(cursor=1, *, assignment=None, origin="A000001", escalating=False):
        policy = "prefix-fuel/v1" if escalating else "ordinary/v1"
        batch = matching.FittedBatch(index, snapshot, rules=[], policy=policy)
        batch.register(run="fixture", cursor=cursor, entry=origin, origin=attribution.origin("model"),
                       model_version=4, solver="fast", policy="fixed", rng_ref="rng/0",
                       structure=IDENTITY if assignment is None else BRANCH,
                       assignment=assignment or [])
        group, = batch.start()
        assert group.advance(100)["complete"]
        with closing(TestedStore(tmp_path / "reuse.sqlite")) as cache:
            verifier = qualification.OriginalVerifier(root, snapshot, cache)
            ready = verifier.start(group, escalating=escalating).advance(100)
        assert not ready["pending"]
        return group, ready["checks"]

    return snapshot, evaluate


def saved_payload():
    """Representative saved member. Keep integer, escape and float spelling stable."""
    return {
        "assignment": [-(1 << 280) - 9, 0, (1 << 180) + 7],
        "origin": 'é/"\n\\\t\U0001f701',
        "progress": [None, -0.0, 1e-7, 15 / 95],
    }
