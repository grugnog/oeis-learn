import random

from assessment.proposal_loss import classify, concentration, edits, paired

INDEX = "(program (return $index))"
P = "(program (return (param.get p0)))"


def test_erase_and_partial():
    assert classify(INDEX, None) == "invalid"
    assert classify(INDEX, INDEX) == "unchanged"
    assert classify(INDEX, "(program (return (add $index (int 0))))") == "reverted"
    assert classify(INDEX, "(program (return (add $index (int 1))))") == "retained"
    assert classify(INDEX, "(program (return (add (add $index (int 0)) (int 1))))") == "partial"
    assert classify(None, INDEX) == "simple"
    assert classify(None, "(program (local $b0 bigint) (return $index))") == "declarations"
    assert classify(None, "(program (return (add $index (int 0))))") == "collapsed"
    assert classify(P, "(program (return (add (param.get p0) (int 0))))",
                    bindings=(["1"], ["2"])) == "different_fit"
    assert classify(P, "(program (return (add (param.get p0) (int 0))))",
                    bindings=(["1"], ["1"])) == "reverted"
    assert classify(P, "(program (return (mul (int 0) (param.get p0))))") != "reverted"


def test_repeats_are_opportunity_specific():
    a = "(program (return (add $index (int 0))))"
    assert concentration([INDEX, INDEX, a])["extra"] == 1
    assert concentration([])["rate"] is None


def test_offline_pair_and_edit_streams(catalog):
    from oeis_learn import _native
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    reader = _native.CatalogReader(str(root))
    before = random.getstate()
    panel = [("A000001", INDEX, 20)]
    assert edits(panel, 215)["expression"]["attempts"] == 1
    result = paired(reader, ["A000001"], 215, draws=20)
    assert all(row["attempts"] == 20 for row in result.values())
    assert result["redraw"]["generated"] >= 20
    assert random.getstate() == before
