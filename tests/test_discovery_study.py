import hashlib
import json

import pytest

from assessment import study


def endpoint(n, generation=52):
    return dict(run_id="a", save_generation=generation, fast_workers=2, elapsed_seconds=n * 3,
                proposal_sources={"model": {"submitted": n * 10}}, sequences_solved=n,
                training_metrics={"optimizer_steps": n * 2}, random={"active_seconds": n * 2},
                strategy_metrics={"by_strategy": {"model": {"first_short": n, "first_full": 0}}})


def test_windows_do_not_count_overlapping_tail():
    before, after = endpoint(5, 51), endpoint(8)
    result = study.windows([before, after], [endpoint(7), endpoint(9)])
    assert result["saved"]["first_ids"] == 3
    assert result["saved"]["first_short"] == 3
    assert result["live_tail"]["first_ids"] == 1
    assert result["saved"]["per_step"] == .5
    assert result["saved"]["save_stalls"] is None
    zero = study.window(after, after)
    assert zero["per_step"] is zero["per_million"] is zero["per_active_hour"] is None
    assert zero["undefined"]
    for changed in (dict(run_id="b"), dict(fast_workers=3), dict(elapsed_seconds=0),
                    dict(training_metrics={"optimizer_steps": 0}), dict(sequences_solved=2)):
        with pytest.raises(ValueError):
            study.window(before, dict(after, **changed))


def test_inventory_integrity_and_missing_optional_inputs(tmp_path, monkeypatch):
    part = tmp_path / "part.zip"
    part.write_bytes(b"hello")
    meta = dict(pin_rechecked=True, scan={"complete": True}, pinned={"run_id": "a"},
                files=[dict(file=part.name, bytes=5, sha256=hashlib.sha256(b"hello").hexdigest())])
    summary = tmp_path / "00-summary.json"
    summary.write_text(json.dumps(meta))
    monkeypatch.setattr(study, "SUMMARY", study.digest(summary))
    assert "model" in study.inventory(tmp_path)["missing"]
    part.write_bytes(b"other")
    with pytest.raises(ValueError, match="part.zip"):
        study.inventory(tmp_path)
    with pytest.raises(ValueError, match="publication"):
        study.check_model({"publication": {"run_id": "b"}}, meta["pinned"])


def test_panel_and_trial_boundaries(tmp_path):
    panel = tmp_path / "cases.jsonl"
    panel.write_text('{"entry":"A000001","split":"test"}\n')
    assert study.panel(panel)[0]["entry"] == "A000001"
    with pytest.raises(ValueError):
        study.output_root(tmp_path / "results", [tmp_path])
    assert study.paired([100, 101, 100], [105, 106, 105])["material"]
    assert not study.paired([100, 108, 100], [105, 113, 105])["material"]
    assert not study.paired([100]*3, [105]*3, guards_ok=False)["material"]


def test_current_window_and_clock_period():
    def row(n):
        return dict(endpoint(n),
                    discovery_clock=dict(active_seconds=n, save_stalls=n/10,
                                         from_generation=5, scope="incl saves"),
                    discovery_events=dict(first_ids=n, repeats=n*3,
                                          first_by_band={"20-99": n},
                                          first_by_source={"model": n},
                                          first_by_route={"original": n}))
    a, b = row(5), row(10)
    result = study.window(a, b)
    assert result["save_stalls"] == .5
    assert result["events"]["repeats"] == 15
    assert result["per_active_hour"] == 3600
    b["discovery_clock"]["from_generation"] += 1
    with pytest.raises(ValueError):
        study.window(a, b)


def test_source_resets_and_mixed_clock_periods_are_not_net_increases():
    a, b = endpoint(3), endpoint(4)
    a["proposal_sources"] = {"model": {"submitted": 20}, "edit": {"submitted": 2}}
    b["proposal_sources"] = {"model": {"submitted": 0}, "edit": {"submitted": 24}}
    with pytest.raises(ValueError, match="reset"):
        study.window(a, b)
    b["proposal_sources"]["model"]["submitted"] = 21
    with pytest.raises(ValueError, match="clock"):
        study.window(a, dict(b, discovery_clock={}))
    assert study.window(a, b)["proposals"] == 23
