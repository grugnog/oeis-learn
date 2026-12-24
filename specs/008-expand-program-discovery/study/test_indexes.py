"""Check the study challengers independently of historical inputs and clocks."""
from array import array
import json

import pytest

from probe_inputs import orders


def test_challengers(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("polars")
    from index_comparison import check_all, compile_indexes

    # Duplicate, disjoint, sparse and prefix rows, with a second Roaring
    # container and a missing value. No query hits the last sparse value.
    idx = [0, 2, -90, 2**80]
    layouts = {(0, 1): 65_536, (1,): 1, (2, 3): 1, (0, 3): 1}
    for name, order in orders(layouts, idx).items():
        (tmp_path / name).write_bytes(array("I", order).tobytes())
    grid = array("I", [2, 0, 2, 1, 3]) * 65_536
    grid.extend([1, 1, 3, 2, 2, 8, 3, 9, 2, 0, 2, 3, 4])
    (tmp_path / "grid").write_bytes(grid.tobytes())
    (tmp_path / "idx.json").write_text(json.dumps(idx))
    (tmp_path / "controls").write_bytes(array("I", [1, 0, 2, 3, 8, 4, 0, 0, 0, 0, 0]).tobytes())
    (tmp_path / "real").write_bytes(array("I", [1, 1, 0, 3, 8, 0]).tobytes())
    truth = [[*range(65_537), 65_538], [], [65_536]]
    (tmp_path / "truth.json").write_text(json.dumps(truth))
    compile_indexes(tmp_path)
    metrics = check_all(tmp_path)
    assert len(metrics) >= 12
    assert all(sum(m["queries"] for m in result) == 3 for result in metrics.values())
