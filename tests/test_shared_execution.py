"""Private execution pages may save work, never settle an audit."""

import json
import os
import subprocess
import sys

import pytest

from oeis_learn import _native as native
from oeis_learn.workers import audit_job

pytestmark = pytest.mark.skipif(not hasattr(native, "configure_indexed"), reason="trial wheel")
IDENTITY = "(program (return $index))"


@pytest.fixture
def pages(tmp_path):
    path = tmp_path / "pages"
    path.touch(mode=0o600)
    try:
        yield str(path)
    finally:
        native.configure_indexed(4, False)


def configure(path):
    native.configure_indexed(32, True, True, path)


def test_independent_workers_share_only_executed_values(catalog, pages):
    root = catalog(
        {
            "A000001": [(i, i + int(i == 21)) for i in range(-7, 350)],
            "A000002": [(i, i) for i in range(-5, 350)],
        }
    )
    # Real independent interpreter. No tested store and no catalog answer
    # can travel with this page of signed-index WASM values.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys, json
from oeis_learn import _native as n
n.configure_indexed(32, True, True, sys.argv[1])
r = n.CatalogReader(sys.argv[2])
e = n.frozen_package(sys.argv[3], [])
q = json.loads(r.qualify('A000001', r.revision, e, n.guest_bytes()))
assert q['matched'] == 28 and q['stop_reason'] == 'mismatch'
""",
            pages,
            str(root),
            IDENTITY,
        ],
        check=True,
    )
    reader = native.CatalogReader(str(root))
    job = dict(
        prompt=json.loads(reader.prompt("A000002")),
        fit=dict(structure=IDENTITY, assignment=[]),
        executable=json.loads(native.frozen_package(IDENTITY, [])),
    )

    def run():
        progress = []
        answer, errors = audit_job(
            native.CatalogReader(str(root)), job, lambda *args: progress.append(args)
        )
        assert not errors and answer["qualification"]["eligible"]
        assert answer["qualification"]["matched"] == 355 and progress
        return answer, progress

    native.configure_indexed(32, True, True)
    reference = run()
    configure(pages)
    assert run() == reference
    assert native.indexed_work() == (27, 328)
    assert native.shared_work()[0] == 27
    configure(pages)
    assert run() == reference
    assert native.indexed_work() == (355, 0)


def test_pair_keeps_late_difference_and_corrupt_pages_miss(pages):
    a = native.frozen_package(IDENTITY, [])
    b = native.frozen_package(
        "(program (return (select (eq $index (param.get p0)) (int 0) $index)))", ["213"]
    )
    c = b.replace('"213"', '"17"')
    assert b != c

    def compare(right, stop, left=a):
        return json.loads(
            native.compare_frozen(left, right, native.guest_bytes(), list(map(str, range(stop))))
        )

    native.configure_indexed(32, True, True)
    reference = compare(b, 257)
    configure(pages)
    assert compare(b, 200)["disposition"] == "agreement"
    configure(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (400, 28)
    configure(pages)
    assert compare(c, 200)["executed"] == 18
    assert native.indexed_work() == (18, 18)
    configure(pages)
    limited = json.loads(a)
    limited["rules"]["fuel"] = 1
    limited_b = json.loads(b)
    limited_b["rules"]["fuel"] = 1
    assert (
        compare(json.dumps(limited_b), 50, json.dumps(limited))["stop_reason"] == "dual_exhaustion"
    )
    assert native.indexed_work() == (0, 2)
    # Simulate a torn write with the original executable key and intact
    # JSON. Even padding covered by the page checksum must invalidate it.
    with open(pages, "r+b") as f:
        offset = 0
        while block := f.read(8192):
            offset += len(block)
            if any(block):
                f.seek(offset - 1)
                f.write(b"!")
    configure(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (0, 428)
    # Eviction and partial writes cannot grant credit.
    with open(pages, "r+b") as f:
        f.truncate(17)
    configure(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (0, 428)
    assert os.stat(pages).st_size <= 32 << 20
