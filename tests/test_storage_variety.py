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
