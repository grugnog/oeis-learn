"""Admission cases with independent expectations for comparison and qualification."""

from dataclasses import dataclass

from .drivers import open_groups
from oeis_learn import _native, attribution, matching

from .catalog import fixture_catalog


_IDENTITY = "(program (return (add $index (int 0))))"
_WIDE = "(program (return (add (mul $index (param.get p0)) (int 0))))"
_LOOP = (
    "(program (local $b0 bigint) (local $c0 control) "
    "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
    "(return (add (get $b0) (int 0))))"
)


@dataclass(frozen=True)
class _Case:
    indices: range
    structure: str = _IDENTITY
    scale: int = 1
    mismatch: int | None = None

    def terms(self):
        return [
            (i, self.scale * i + (pos == self.mismatch))
            for pos, i in enumerate(self.indices)
        ]


_CASES = {
    "signed20": _Case(range(-13, 7)),
    "shift20": _Case(range(-3, 17)),
    "far20": _Case(range(300, 320)),
    "sparse100": _Case(range(-123, 177, 3)),
    "wide100": _Case(range(-50, 50), _WIDE, -(2**256 + 1)),
    "loop100": _Case(range(100), _LOOP),
    "early100": _Case(range(40, 140), mismatch=0),
}


def proposal(cursor=1, structure="(program (return $index))", assignment=(), entry="A000001", *, solver="fast"):
    return dict(run="fits", cursor=cursor, entry=entry, solver=solver, model_version=1,
                policy="fit", origin=attribution.origin("model"), rng_ref=str(cursor),
                structure=structure, assignment=list(assignment))


def indexed(catalog, store):
    snapshot = matching.project_catalog(catalog, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        return _native.CatalogIndex(path, receipt["digest"]), snapshot


def fitted(index, snapshot, *proposals, rules=None):
    batch = matching.FittedBatch(index, snapshot, rules=rules)
    for request in proposals:
        batch.register(**request)
    group, = open_groups(batch)
    return group


def panel(tmp_path):
    """Exercise signed, sparse, wide and looping programs over the same recipients."""
    entries = list(enumerate(_CASES.values(), 1))
    root = fixture_catalog(tmp_path)({f"A{n:06d}": case.terms() for n, case in entries})
    return root, [
        proposal(n, case.structure, [str(case.scale)] if case.scale != 1 else [], f"A{n:06d}")
        for n, case in entries
    ]
