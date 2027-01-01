"""Re-assess stopped historical proofs independently against the new snapshot."""

import json

import pytest

from fixtures.drivers import open_groups
from fixtures.activation import identity_check
from oeis_learn import _native


def test_reassess_requires_a_proven_ordered_prefix(catalog, monkeypatch):
    from oeis_learn import evidence

    entry = "A000001"
    pairs = [(i * 2, i * 2) for i in range(50)]

    def pinned(name, rows):
        root = catalog({entry: rows}, name=name, revision=name)
        reader = _native.CatalogReader(str(root))
        return reader, json.loads(reader.prompt(entry))

    original, prompt = pinned("old", pairs)
    guest = _native.guest_bytes()
    binding, history, previous = identity_check(prompt, pairs)
    assert previous["eligible"]

    def assess(name, rows, **changes):
        reader, current = pinned(name, rows)
        kwargs = dict(previous_prompt=prompt["terms"], previous_binding=binding, guest=guest,
                      history=history, old_reader=original)
        kwargs.update(changes)
        return evidence.reassess(reader, entry, current["terms"], binding, previous, **kwargs)

    monkeypatch.setattr(_native, "execute_frozen", lambda *args: pytest.fail("unexpected execution"))
    fresh = assess("new", pairs, old_reader=None)
    assert fresh["status"] == "reusable" and fresh["prefix"] == 50
    assert fresh["check"]["eligible"] and fresh["check"]["coverage"]["revision"] == "new"
    for name, changed, prefix in [
        ("extend", [*pairs, (100, 100)], 50),
        ("correct", [*pairs[:35], (70, 0), *pairs[36:]], 35),
        ("insert", [*pairs[:35], (69, 69), *pairs[35:]], 35),
        ("shorten", pairs[:43], 43),
        ("new-split", pairs[1:], 0),
    ]:
        decision = assess(name, changed)
        assert decision["status"] == "pending" and decision["prefix"] == prefix
        assert decision["check"] is None
    assert assess("missing-history", pairs, history=None)["status"] == "pending"
    assert assess("revoked", pairs, revoked=True)["status"] == "pending"
    assert assess("old-guest", pairs, guest=b"previous")["reason"] == "changed_guest"
    assert assess("no-original", pairs, history=dict(history, original=None))["reason"] == "missing_history"
    assert fresh["check"]["weight"] == (50-len(prompt["terms"])) / (130-len(prompt["terms"]))
    changed = json.loads(json.dumps(binding))
    changed["executable"]["rules"]["fuel"] += 1
    assert assess("budget", pairs, previous_binding=changed)["prefix"] == 0
    bad = assess("wrong-source", [*pairs[:-1], (98, 0)], old_reader=None)
    assert bad["status"] == "pending" and bad["prefix"] == 0


def test_reassessment_continues_at_authenticated_suffix(catalog, tmp_path):
    from oeis_learn import attribution, evidence, matching, qualification
    from oeis_learn.tested import TestedStore

    entry = "A000001"
    # A warm guest result from a different test would make the call
    # count depend on which worker ran the preceding test.
    rows = [(i, i) for i in range(300_750, 300_796)]
    old = _native.CatalogReader(str(catalog({entry: rows[:40]}, name="old", revision="old")))
    prompt = json.loads(old.prompt(entry))
    structure = "(program (return $index))"
    guest = _native.guest_bytes()
    binding, history, previous = identity_check(prompt, rows[:40])
    root = catalog({entry: rows}, name="append", revision="append")
    directory = tmp_path / "visible"
    snapshot = matching.project_catalog(root, directory)
    receipt = matching.build_ranges(directory, snapshot)
    with matching.open_ranges(directory, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot, rules=[], policy="prefix-fuel/v1")
    batch.register(run="source", cursor=1, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/1",
                   structure=structure, assignment=[])
    group, = open_groups(batch)
    assert group.advance(20)["survivors"] == [entry]
    store = TestedStore(tmp_path / "tested.sqlite")
    try:
        verifier = qualification.OriginalVerifier(root, snapshot, store)
        reassessed = evidence.reassess(
            verifier.reader, entry, index.prompt(entry), group.binding, previous,
            previous_prompt=prompt["terms"], previous_binding=binding,
            guest=guest, history=history, old_reader=old)
        assert reassessed["status"] == "pending" and reassessed["prefix"] == 40
        assert reassessed["check"] is None and reassessed["checkpoint"]
        proof = reassessed["checkpoint"]
        damaged = json.loads(proof)
        damaged[1]["pending"][entry]["matched"] += 1
        with pytest.raises(ValueError, match="checkpoint"):
            verifier.start(group, checkpoint=json.dumps(damaged), escalating=True)
        resumed = verifier.start(group, checkpoint=proof, escalating=True)
        tail = resumed.advance(6)
        assert tail["positions"] == tail["new_calls"] == 6
        assert tail["checks"][entry]["eligible"] and tail["checks"][entry]["matched"] == 46
    finally:
        store.close()
