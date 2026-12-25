"""Exercise the production count boundary and a reduced active byte budget on CPU."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fixtures.catalog import fixture_catalog
from test_evaluation_recovery import ENTRY, IDENTITY, PADDED, proposal
from oeis_learn.evaluation import FittedReplay

LOOP = ("(program (local $b0 bigint) (local $c0 control) "
        "(loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) "
        "(return (get $b0)))")


def observe(arc, stage):
    d = arc.stats()
    assert d['pending'] == d['work_added'] - d['work_removed']
    assert d['parked'] == d['work_parked'] - d['work_reactivated']
    assert d['active_bytes'] <= arc.ledger.max_bytes
    assert (d['active_bytes'], d['runnable']) == arc.db.execute("""
        SELECT coalesce(sum(bytes+extra),0),count(*) FROM work_items JOIN work_load USING(id)
        WHERE state!='parked'""").fetchone()
    keys = ('work_added', 'work_removed', 'work_parked', 'work_reactivated', 'pending', 'runnable',
            'pending_repairs', 'bytes', 'active_bytes', 'programs', 'checked', 'reused', 'offered', 'pending_visible')
    print(stage, json.dumps({k: d[k] for k in keys}), flush=True)


def exercise(base, n):
    root = fixture_catalog(base)({ENTRY: [(i, i) for i in range(24)],
                                  "A000002": [(i, i) for i in range(50000, 50004)]})
    options = dict(max_bytes=128 << 10, rules=['add-zero'])
    state = base / "state"
    feedback = sha256()
    def consume(arc):
        for rows, delta in arc.deliveries():
            feedback.update(json.dumps(([r['cursor'] for r in rows], delta), sort_keys=True).encode())

    with FittedReplay(root, state, **options) as arc:
        for i in range(1, n + 1):
            assert not arc.defer_intake(0, 1)
            arc.enqueue([proposal(i, LOOP)])
            arc.drain()
            consume(arc)
            if i % 1024 == 0:
                observe(arc, i)
                arc.enqueue([proposal(n + i, "(program (return (int 1)))")])
                arc.drain()
                consume(arc)
        observe(arc, "full")
        assert arc.stats()['parked'] == n and not arc.ledger.draining()
        if n > 8192:
            assert arc.stats()['bytes'] > 2 * arc.ledger.max_bytes
        arc.enqueue([proposal(2*n+1, PADDED)])
        assert arc.claim()  # In flight at the checkpoint.
        arc.save({})
    with FittedReplay(root, state, restore=True, **options) as arc:
        arc.drain()
        consume(arc)
        assert arc.publisher.training().entry_ids == [ENTRY]
        observe(arc, 'fresh-after-restart')
        assert arc.retry(extra_tiers=1) == n
        for _ in range(n // 2):
            assert arc.step()
            consume(arc)
        observe(arc, 'repair')
        arc.save({})
    with FittedReplay(root, state, restore=True, **options) as arc:
        while arc.step():
            consume(arc)
        observe(arc, 'drained')
        assert not arc.ledger.pending() and arc.stats()['work_reactivated'] == n
        assert arc.stats()['work_parked'] == n and not arc.stats()['pending_visible']
        assert arc.db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert not arc.db.execute("SELECT 1 FROM work_objects").fetchone()
        print('feedback', feedback.hexdigest(), 'roots', arc.publisher.roots())


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        exercise(Path(directory), int(sys.argv[1]) if len(sys.argv) > 1 else 8193)
