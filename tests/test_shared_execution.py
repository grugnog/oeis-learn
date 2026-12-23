"""Private execution pages may save work, never settle an audit."""

import json
import os
import subprocess
import sys

import pytest

from oeis_learn import _native as native
from oeis_learn.workers import audit_job

IDENTITY = "(program (return $index))"


@pytest.fixture
def pages(tmp_path):
    path = tmp_path / "pages"
    path.touch(mode=0o600)
    try:
        yield str(path)
    finally:
        native.configure_indexed(None)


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
n.configure_indexed(sys.argv[1])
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

    native.configure_indexed(None)
    reference = run()
    native.configure_indexed(pages)
    assert run() == reference
    assert native.indexed_work() == (27, 328)
    assert json.loads(native.tested_stats())["shared"]["hits"] == 27
    native.configure_indexed(pages)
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

    native.configure_indexed(None)
    reference = compare(b, 257)
    native.configure_indexed(pages)
    assert compare(b, 200)["disposition"] == "agreement"
    native.configure_indexed(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (400, 28)
    native.configure_indexed(pages)
    assert compare(c, 200)["executed"] == 18
    assert native.indexed_work() == (18, 18)
    native.configure_indexed(pages)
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
    native.configure_indexed(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (0, 428)
    # Eviction and partial writes cannot grant credit.
    with open(pages, "r+b") as f:
        f.truncate(17)
    native.configure_indexed(pages)
    assert compare(b, 257) == reference
    assert native.indexed_work() == (0, 428)
    assert os.stat(pages).st_size <= 32 << 20


def test_pool_preserves_guest_boundary(pages):
    left = native.frozen_package(IDENTITY, [])
    right = native.frozen_package("(program (return (add $index (int 0))))", [])

    def compare(guest):
        return json.loads(native.compare_frozen(left, right, guest, ["-1", "0", str(2**300)]))

    guest = native.guest_bytes()
    native.configure_indexed(pages)
    expected = compare(guest)
    assert expected["disposition"] == "agreement"
    # A valid module without the arithmetic ABI cannot reuse the first verdict.
    assert compare(b"\0asm\1\0\0\0")["stop_reason"] == "worker_failure"
    assert compare(guest) == expected


def test_execution_profile_counts_distinct_reuse_layers(pages, monkeypatch):
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    native.configure_indexed(pages)
    guest = native.guest_bytes()
    a = native.frozen_package(IDENTITY, [])
    b = native.frozen_package("(program (return (add $index (int 0))))", [])
    c = json.loads(b)
    c["literals"][0] = "1"

    assert native.compare_frozen(a, b, guest, ["0"]) == native.compare_frozen(a, b, guest, ["0"])
    native.compare_frozen(a, json.dumps(c), guest, ["0"])
    stats = json.loads(native.tested_stats())
    assert stats["profile.indexed"] == dict(local_hits=3, shared_hits=0, executions=3)
    wasm = stats["profile.wasm"]
    assert wasm["executions"] == 3 and wasm["compilations"] == 2
    assert wasm["prepared_hits"] == 3 and wasm["module_hits"] == 1
    assert native.indexed_work() == (3, 3)
