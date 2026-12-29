"""Independent controls for Spec 010 variety measurement."""


def test_draw_mixes_are_reproducible_and_not_part_of_the_learner_rng():
    import random
    from fixtures.storage_variety import SIZES, SEEDS, draws, exact, mixes

    state = random.getstate()
    assert len(SEEDS) == len(set(SEEDS)) == 100
    assert not set(SEEDS).intersection((*range(24000, 24100), *range(26000, 26100)))
    assert {0, 1, 32, 100, 1000, 10000, 80000, 110000, 113500, 120000, 1000000} == set(SIZES)
    for size in (0, 1, 32, 100):
        keys = set(draws(size, SEEDS[0], "unique"))
        assert len(keys) == size
        assert keys.isdisjoint(draws(size, SEEDS[1], "unique"))
        for mode, multiplier in mixes.items():
            stream = list(draws(size, SEEDS[0], mode))
            assert len(stream) == size * multiplier
            assert stream == list(draws(size, SEEDS[0], mode)) and set(stream) == keys
            assert exact(stream + stream) == size
    assert random.getstate() == state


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


def test_oracle_rejects_biased_oversized_or_incomplete_results():
    from fixtures.storage_variety import SEEDS, evaluate_cell
    exact = {k: (1000, 65536) for k in SEEDS}
    accepted = {k: (1030 if k < SEEDS[-5] else 1031, 65536) for k in SEEDS}
    assert evaluate_cell(exact, 1000)["pass"]
    assert evaluate_cell(accepted, 1000)["pass"]
    for bad in ({k: (1040, 32768) for k in SEEDS}, {**exact, SEEDS[0]: (1000, 65537)},
                {k: v for k, v in exact.items() if k != SEEDS[0]},
                {**accepted, SEEDS[0]: (1031, 65536)}):
        assert not evaluate_cell(bad, 1000)["pass"]
    zeros = {k: (0, 32768) for k in SEEDS}
    assert evaluate_cell(zeros, 0)["pass"]
    assert not evaluate_cell({**zeros, SEEDS[-1]: (1, 32768)}, 0)["pass"]


def test_compact_trial_keeps_typed_keys_and_periods_in_one_primary_tree():
    import sqlite3
    from contextlib import closing
    from fixtures.storage_variety import compact_trial_schema, LEGACY, storage_key

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE proposal_templates(period, digest, generation)")
        compact_trial_schema(db)
        keys = (*LEGACY, "a"*64+"\0hidden", "a"*64)
        for period in ("one", "two"):
            for generation in (1, 2):
                db.executemany("INSERT OR IGNORE INTO proposal_templates VALUES(?,?,?)",
                               ((period, key, generation) for key in keys))
        assert db.execute("SELECT count(*) FROM trial_periods").fetchone() == (2,)
        assert set(db.execute("SELECT * FROM proposal_templates")) == {
            (period, key, 1) for period in ("one", "two") for key in keys}
        assert dict(db.execute("SELECT typeof(key), count(*) FROM trial_members GROUP BY 1")) == {
            "blob": 2, "text": (len(LEGACY)+1)*2}
        assert list(db.execute("SELECT 1 FROM trial_members WHERE period=1 AND key=?", (storage_key("a"*64),)))
        assert sum(1 for _ in db.execute("PRAGMA index_list(trial_members)")) == 1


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
    from fixtures.storage_variety import draws, estimate, estimated_observer, registers
    from oeis_learn.novelty import Novelty

    observer = estimated_observer("switch")
    keys = list(draws(111806, 26001, "unique"))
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
    from fixtures.storage_variety import LEGACY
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
        novelty.import_templates(db, rows)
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


def test_frozen_variety_matrix_counts_every_seed_and_duplicate(tmp_path):
    import json
    import pytest
    from fixtures.storage_variety import SEEDS, SIZES, mixes, accuracy_run
    from scripts.compare_storage import variety_accuracy

    raw = tmp_path / "draws"
    cases = accuracy_run(SEEDS[0], sizes=SIZES[:5])
    assert len(cases) == len(mixes)*5
    raw.write_text("".join(json.dumps(row)+"\n" for row in cases))
    assert not any(cell["pass"] for cell in variety_accuracy(raw).values())
    with raw.open("a") as stream:
        print(json.dumps(cases[0]), file=stream)
    with pytest.raises(ValueError, match="duplicate"):
        variety_accuracy(raw)
    rows = [dict(count=size, mode=mix, seed=seed, observations=size*copies,
                 estimate=size, bytes=33000)
            for size in SIZES for mix, copies in mixes.items() for seed in SEEDS]
    raw.write_text("".join(json.dumps(row)+"\n" for row in rows))
    assert all(cell["pass"] for cell in variety_accuracy(raw).values())
    for change in (dict(observations=1), dict(observations=False), dict(count=False), dict(seed=True)):
        raw.write_text(json.dumps(dict(rows[0], **change)))
        with pytest.raises(ValueError, match="missing draws"):
            variety_accuracy(raw)
