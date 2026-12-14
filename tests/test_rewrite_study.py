import hashlib
import json

import pytest

from assessment import rewrite_study as replay
from oeis_learn import _native


def case():
    def side(expr):
        s = f"(program (return {expr}))"
        return dict(structure=s, assignment=[], executable=json.loads(_native.frozen_package(s, [])))
    original, proposed = side("$index"), side("(int 0)")
    first = [dict(index="-4", outcome="value", value=x) for x in ("-4", "0")]
    data = dict(original=original, proposed=proposed, rules=list(_native.REWRITE_RULES),
                version=_native.REWRITE_VERSION, policy="frozen-comparison/v1", trace=["compact"],
                slot_map=[], comparison=dict(first_difference=first))
    key = hashlib.sha256(json.dumps(data).encode()).hexdigest()
    events = [dict(generation=g, entry="A000001", history_ref=key,
                   disposition="rejected", audit_id=g) for g in ("1", "2")]
    return events, {key: data}


def test_altered_guest_or_package_rejected(tmp_path):
    guest = tmp_path / "guest"
    guest.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="guest"):
        replay.guest_bytes(guest)
    _, records = case()
    original = next(iter(records.values()))["original"]
    original["executable"]["wasm"].append(0)
    with pytest.raises(ValueError, match="package"):
        replay.package(original)


def test_distinct_origins_share_a_pair_without_inflating_coverage():
    events, records = case()
    rows = list(replay.reproduce(events, records, _native.guest_bytes()))
    summary = replay.summarize(rows)
    assert summary["all"]["events"] == 2
    assert summary["all"]["pairs"] == summary["all"]["ids"] == 1
    assert summary["converted"]["events"] == summary["live"]["events"] == 1
    assert rows[0]["history_ref"] == events[0]["history_ref"]
    assert rows[0]["index"] == "-4" and summary["scope"] == "recorded first differences"
    with pytest.raises(ValueError, match="history"):
        list(replay.reproduce(events, {}, _native.guest_bytes()))
    next(iter(records.values()))["comparison"]["first_difference"][0]["value"] = "100"
    with pytest.raises(ValueError, match="difference"):
        list(replay.reproduce(events, records, _native.guest_bytes()))


def test_history_must_finish_before_new_rules(tmp_path, monkeypatch):
    events, records = case()
    guest = _native.guest_bytes()
    path = tmp_path / "guest"
    path.write_bytes(guest)
    monkeypatch.setattr(replay.study, "GUEST", hashlib.sha256(guest).hexdigest())
    monkeypatch.setattr(replay.study, "history", lambda _: (events, records))
    events.append(dict(events[0], history_ref="missing"))
    with pytest.raises(ValueError, match="history"):
        replay.replay(tmp_path, path, tmp_path, ["compact"])
    assert not (tmp_path / "trials.jsonl").exists()
    events.pop()
    for e in events:
        e["qualification_stop"] = "mismatch"
    events.append(dict(disposition="", qualification_stop="worker_interrupted", history_ref=""))
    result = replay.replay(tmp_path, path, tmp_path, ["compact"])
    assert result["missing_history"] == {"worker_interrupted": 1}
    assert result["all"]["qualification_stops"] == {"mismatch": 2}
    assert result["decision"] == "open"
    assert result["trial"]["outcomes"] == {"agreement": 2}
    cases = list(map(json.loads, (tmp_path / "cases.jsonl").read_text().splitlines()))
    probes = list(map(json.loads, (tmp_path / "trials.jsonl").read_text().splitlines()))
    assert [p["audit_id"] for p in probes] == [c["audit_id"] for c in cases] == ["1", "2"]
    assert probes[0]["trace"] == [] and cases[0]["trace"] == ["compact"]


def test_changed_limits_or_unknown_policy_are_not_historical_evidence():
    events, records = case()
    record = next(iter(records.values()))
    record["proposed"]["executable"]["rules"]["fuel"] += 1
    with pytest.raises(ValueError, match="package"):
        list(replay.reproduce(events, records, _native.guest_bytes()))
    record["policy"] = "future"
    with pytest.raises(ValueError, match="policy"):
        list(replay.reproduce(events, records, _native.guest_bytes()))


def test_pinned_g52_first_indices_and_regression_sources(tmp_path):
    """Run with the quickstart evidence and path-matched guest on CPU."""
    import os
    from pathlib import Path

    if not (os.getenv("EVIDENCE") and os.getenv("GUEST")):
        pytest.skip("requires the external G52 evidence and historical guest")
    root = Path(os.environ["EVIDENCE"])
    replay.study.inventory(root)
    summary = replay.replay(root, Path(os.environ["GUEST"]), tmp_path)
    assert [summary["all"][k] for k in ("events", "pairs", "ids")] == [574, 494, 277]
    assert summary["all"]["outcomes"] == {
        "value -> fuel_exhausted": 571, "fuel_exhausted -> invalid_operation": 3,
    }
    assert summary["converted"]["events"] == 114 and summary["live"]["events"] == 460
    assert summary["inconclusive"]["all"]["outcomes"] == {"fuel_exhausted -> fuel_exhausted": 256}
    assert summary["missing_history"] == {"worker_interrupted": 8}
    rows = list(map(json.loads, (tmp_path / "cases.jsonl").read_text().splitlines()))
    assert len({r["audit_id"] for r in rows}) == len(rows) == 830
    by_key = {r["history_ref"]: r for r in rows}
    _, records = replay.study.history(root)
    fixture = Path(__file__).resolve().parents[1] / "crates/oeis-core/tests/g52-boundaries.jsonl"
    for witness in map(json.loads, fixture.read_text().splitlines()):
        key = witness["history_ref"]
        assert all(witness[k] == by_key[key][k] for k in ("entry", "index", "trace", "outcomes"))
        for field, name in (("original", "original"), ("proposal", "proposed")):
            side = records[key][name]
            assert not side["assignment"] and witness[field] == side["structure"]
