"""Independent controls for exact and estimated template counts."""


def test_legacy_text_and_estimator_switch_oracle():
    from fixtures.storage_variety import LEGACY, bucket, estimate, registers
    assert bucket("0"*64) == (0, 50)
    assert bucket("f"*64) == (32767, 1)
    assert bucket("0001000000000000"+"0"*48) == (0, 1)
    for key in LEGACY:
        assert bucket(key) != bucket("a"*64)
    assert len(set(map(bucket, LEGACY))) == len(LEGACY)
    expected = registers(LEGACY)
    assert registers(reversed(LEGACY*2)) == expected
    assert estimate(bytes(32768)) == 0
    assert estimate(registers(["a"*64]*10)) == 1
    for empty, value in [(1025, 113533), (1024, 113565), (1023, 45839)]:
        assert estimate(bytes(empty) + bytes([1])*(32768-empty)) == value


def test_native_variety_cross_reader_and_malformed_states():
    import hashlib
    import pytest
    from fixtures.storage_variety import LEGACY, registers, estimate
    from oeis_learn import _native

    keys = [*LEGACY, "0"*64, "f"*64]
    def encode(state):
        head = b"hll-v1\0\x0f\0\x06period"+state
        return head + hashlib.sha256(head).digest()
    live = _native.TemplateVariety("period")
    assert live.snapshot() == encode(bytes(32768))
    assert live.estimate() == 0
    second = _native.TemplateVariety("period")
    for key in keys[::2]:
        live.observe(key)
    restored = _native.TemplateVariety("period", live.snapshot())
    for key in keys[1::2]:
        restored.observe(key)
        second.observe(key)
    live.merge(second.snapshot())
    expected = registers(keys)
    assert restored.snapshot() == live.snapshot() == encode(expected)
    assert live.estimate() == estimate(expected)
    assert live.snapshot()[-32:].hex() == "f15c980729609c1f714e10d7724662b66eeb5d14e60de5690d37782c06401e60"
    assert len(live.snapshot()) < 65536
    for v in (1025, 1024, 1023, 0):
        state = bytes(v) + bytes([1])*(32768-v)
        assert _native.TemplateVariety("period", encode(state)).estimate() == estimate(state)
    blob = live.snapshot()
    other = _native.TemplateVariety("other").snapshot()
    for bad in (b"", blob[1:], blob[:-1], blob+b"x", other, b"?" + blob[1:],
                encode(bytes([51])+bytes(32767)), encode(expected[:-1]), encode(expected+b"x")):
        with pytest.raises(ValueError):
            _native.TemplateVariety("period", bad)
        with pytest.raises(ValueError):
            live.merge(bad)
        assert live.snapshot() == blob
    for bad in (b"key", 1, None):
        with pytest.raises(TypeError):
            live.observe(bad)


def test_estimator_switch_can_lower_the_report_after_one_more_distinct_key():
    from hashlib import sha256
    from struct import pack
    from fixtures.storage_variety import estimate, estimated_observer, registers
    from oeis_learn.novelty import Novelty

    observer = estimated_observer("switch")
    # This fixed sequence crosses the hll-v1 correction boundary on the final key.
    keys = [sha256(pack(">II", 26001, i)).hexdigest() for i in range(111806)]
    assert len(set(keys)) == len(keys)
    for key in keys[:-1]:
        observer.record_template(key)
    before = observer.report()
    resumed = Novelty.restore(observer.snapshot(), before)
    for instance in (observer, resumed):
        instance.record_template(keys[-1])
    after = observer.report()
    assert resumed.snapshot() == observer.snapshot()
    assert Novelty.restore(resumed.snapshot(), after).report() == after
    field = "estimated_canonical_submissions"
    low, high = registers(keys[:-1]), registers(keys)
    assert (low.count(0), high.count(0)) == (1024, 1023)
    assert before[field] == estimate(low) == 113565
    assert after[field] == estimate(high) == 113345
    assert after.pop(field)-before.pop(field) == -220
    assert before == after and before["variety"]["estimated"]


def test_imported_templates_keep_their_first_generation_and_period(tmp_path):
    from contextlib import closing
    import pytest
    from fixtures.storage_variety import LEGACY, import_templates
    from oeis_learn import _native, novelty

    keys = (*LEGACY, "a"*64, "a"*64+"\0extra")
    with closing(_native.Store(tmp_path/"history")) as db:
        db.executescript("""
            CREATE TABLE proposal_templates(period,digest,generation,PRIMARY KEY(period,digest));
            CREATE TABLE templates(period,digest,PRIMARY KEY(period,digest));
        """)
        db.execute("BEGIN")
        novelty.install_index(db)
        rows = [(p, k, n+2) for p in ("one", "two") for n,k in enumerate(keys)]
        import_templates(db, rows)
        db.execute("COMMIT")
        assert set(db.execute("SELECT period,digest,source_generation FROM template_history")) == set(rows)
        assert {x[0] for x in db.execute("SELECT generation FROM proposal_templates")} == {1}
        assert db.execute("SELECT count(*) FROM template_keys WHERE typeof(key)='blob'").fetchone() == (2,)
        assert sum(1 for _ in db.execute("PRAGMA index_list(template_keys)")) == 1
        for _, key, _ in rows:
            assert not _native.record_template(db, "one", key, 1)
        assert _native.record_template(db, "one", "b"*64, 1)
        db.execute("BEGIN")
        _native.promote_templates(db, 2)
        db.execute("COMMIT")
        assert db.execute("SELECT source_generation,generation FROM template_history WHERE digest=?",
                          ("b"*64,)).fetchone() == (2, 2)
        saved = dict(template_period="one", template_count=len(keys),
                     template_digest=novelty.commitment("one", len(keys),
                                                        sum(novelty.template_term("one", k) for k in keys)))
        novelty.verify_templates(saved, db, 1)
        db.execute("UPDATE template_keys SET key=? WHERE key=?", (b"z"*32, bytes.fromhex("a"*64)))
        with pytest.raises(ValueError, match="membership"):
            novelty.verify_templates(saved, db, 1)
