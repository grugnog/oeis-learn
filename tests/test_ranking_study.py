import pytest
from assessment import ranking_study as ranking


def test_join_needs_count_and_order():
    record = dict(entry="A000001", matched_target=3, matched_index_hash=ranking.index_hash(["-1","0","1"]),
                  indices=["-1","0","1"], values=["1","2","3"])
    audit = dict(entry=record["entry"], matched=3, index_hash=record["matched_index_hash"])
    assert ranking.aligned(audit, record)["source"] == "recomputed"
    assert not ranking.aligned(audit, dict(record, indices=["0","-1","1"]))
    assert not ranking.aligned(audit, dict(record, values=[]))
    assert not ranking.aligned(dict(audit, matched=2), record)
    assert ranking.aligned(audit, dict(record, values=[], magnitude_bits=5))["source"] == "supplied"


def test_residual_and_growth():
    linear = ranking.controls(list(range(32)))
    assert linear["affine"] < linear["constant"]
    assert linear["growth"] > 0
    assert ranking.controls([3]*32)["repetition"] > linear["repetition"]
    changed = ranking.controls(list(range(31)) + [100000])
    for key in ("affine", "difference", "constant"):
        assert changed[key] > linear[key]
    assert ranking.magnitude(["-" + "9"*5000]) > 16000


def test_retrospective_and_suffix_substitution():
    case = dict(entry="A000001", family="f", prefix=[1,2,3], suffix=[4], source="retrospective")
    assert ranking.prediction([case])["observations"] == 0
    case.update(source="prefix", training_unexposed=True, selection_unexposed=True)
    seen = []
    def predict(prefix):
        seen.append(prefix)
        return [prefix[-1] + 1]
    result = ranking.prediction([case], predict)
    assert result["observations"] == 1 and result["lift"] is None
    assert len(seen) >= 2 and all(list(p) == case["prefix"] for p in seen)
    assert ranking.prediction([case], lambda _: None)["abstentions"] == 1
    assert ranking.prediction([case], lambda _: [0])["failures"] == 1


def test_frozen_gate_and_family_pairing():
    case = dict(entry="A000001", family="f", prefix=[1, 2, 3], suffix=[50], forecast=[50], source="frozen",
                frozen_at=1, published_at=2, new_terms_only=True)
    result = ranking.prediction([case, case, dict(case, family="g"),
                                 dict(case, frozen_at=2), dict(case, new_terms_only=False)])
    assert (result["families"], result["observations"], result["excluded"]) == (1, 1, 4)
    assert result["identity_errors"] == 2 and not result["paired"]
    assert ranking.prediction([case, dict(case, family="g", forecast=None)])["lift"] is None


def test_detect_selection_drift_even_if_forecast_unchanged():
    case = dict(entry="A000001", family="f", prefix=[1, 2, 3], suffix=[4], source="prefix",
                training_unexposed=True, selection_unexposed=True)
    selections = iter(("a", "b"))
    with pytest.raises(ValueError, match="unstable selection"):
        ranking.prediction([case], lambda p: dict(selection=next(selections), forecast=[4]))


def test_independent_pinned_check(catalog):
    import sqlite3
    root = catalog({"A000001": [(0, 1)], "A000002": [(0, 2)], "A000003": [(0, 3)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("""UPDATE entries SET metadata=json_set(metadata,'$.keywords',json_array('easy'))
                      WHERE aid!='A000003'""")
        db.execute("""UPDATE processed SET result=json_set(result,'$.metadata.keywords',json_array('nonn'))
                      WHERE aid='A000002'""")
    _, counts = ranking.pinned_inventory(root, "pinned-fixture")
    assert counts == {"known": 1, "conflicting": 1, "unknown": 1}
    with pytest.raises(ValueError, match="revision"):
        ranking.pinned_inventory(root, "other")


def test_independent_family_minimum_and_exact_terms():
    case = dict(prefix=["1", "2", "3"], suffix=["50"], forecast=[50], source="frozen",
                frozen_at=10, published_at=20, new_terms_only=True)
    copies = [dict(case, entry="A000001", family=str(i)) for i in range(6)]
    assert ranking.prediction(copies)["lift"] is None
    cases = [dict(case, entry=f"A{i+1:06}", prefix=[1,2,3+i], family=str(i)) for i in range(6)]
    assert ranking.prediction(cases + [dict(cases[0])])["lift"] is None
    later = dict(cases[0], prefix=[1,2,3,50], frozen_at=22, published_at=25)
    assert ranking.prediction(cases+[later])["observations"] == 7
    assert ranking.prediction(cases+[dict(later, frozen_at=15)])["lift"] is None
    assert ranking.prediction(cases[:2])["lift"] is None
    assert ranking.prediction(cases)["lift"] is True
    with pytest.raises(ValueError, match="integer"):
        ranking.prediction([dict(cases[0], suffix=[50.1])])
    assert ranking.prediction([dict(cases[0], frozen_at="10")])["excluded"] == 1
