import json

from oeis_learn import _native
from oeis_learn.run import Parents, Run


def test_visible_error_and_rare_parent():
    a = "(program (return (int 0)))"
    data = [(str(i), str(x)) for i, x in enumerate([0, 0, 0, 1, 0, 0])]

    def score(source):
        return json.loads(_native.visible_batch([(source, data)]))[0][1]

    zero = score(a)
    rare = score("(program (return (int 1)))")
    assert rare["match_mask"] == [False, False, False, True, False, False]
    pool = Parents()

    def add(name, sc):
        pool.add(dict(structure=name, assignment=[], score=sc))

    add("zero", zero)
    add("rare", rare)
    assert [p["structure"] for p in pool.choices()] == ["zero", "rare"]
    add("tie", zero)
    assert pool.choices()[0]["structure"] == "zero"
    worse = dict(match_mask=zero["match_mask"], errors=[0, 0, 0, 0.5, 0, 0])
    add("closer", worse)
    assert pool.choices()[0]["structure"] == "closer"
    wide = str(10**250)
    rows = json.loads(
        _native.visible_batch(
            [
                (
                    "(program (return (to_bigint (to_control $index))))",
                    [("-1", "3"), ("1", "1"), ("2", wide)],
                )
            ]
        )
    )[0][1]
    assert rows["match_mask"] == [False, True, False]
    assert rows["errors"] == [1.0, 0.0, 1.0]


def test_subset_fit_and_checker_do_not_choose_next_edit(catalog, tmp_path):
    p = "(program (return (mul (param.get p5) $index)))"
    pairs = [(i, 3 * i) for i in range(-2, 98)]
    masks = []
    next_edits = []
    for flip in [False, True]:
        final = pairs[:-1] + [(97, pairs[-1][1] + int(flip))]
        root = catalog({"A000001": final}, name=str(flip))
        with Run(root, tmp_path / ("r" + str(flip)), "cpu", seed=14) as run:
            prompt = json.loads(run.reader.page("", 1))[0]["prompt"]
            run.submit(prompt, p, subset=[1, 4, 7])
            run.drain(learn=False)
            parents = run.parents[prompt["entry"]].choices()
            masks.append(parents)
            next_edits.append(run.edit(prompt, parents[0]))
            assert bool(run.archive.examples) == (not flip)
            assert parents[0]["assignment"] == ["3"]
    assert masks[0] == masks[1]
    assert next_edits[0] == next_edits[1]


def test_cpu_workers_survive_cancellation(tmp_path):
    from worker_fixture import exercise_blocked

    for lane in ("solver", "admit"):
        exercise_blocked(tmp_path, lane)


def test_refit_an_outlier_subset_scores_the_whole_visible_prompt():
    p = "(program (return (mul $index (param.get p0))))"
    terms = [(str(i), str(2 * i if i != 3 else 10000)) for i in range(1, 8)]
    assert (
        json.loads(_native.fit_batch([(p, terms)], True))[0]["outcome"]
        == "inconsistent"
    )
    f = json.loads(_native.fit_batch([(p, terms[:2])], True))[0]
    score = json.loads(_native.visible_batch([(f["ground"], terms)]))[0][1]
    assert score["exact"] == 6 and score["match_mask"] == [
        True,
        True,
        False,
        True,
        True,
        True,
        True,
    ]
    assert 0.99 < score["errors"][2] < 1
