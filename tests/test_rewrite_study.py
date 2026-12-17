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


def test_replay_and_rule_trials_keep_the_historical_fuel(monkeypatch):
    events, records = case()
    record = next(iter(records.values()))
    for side in ("original", "proposed"):
        record[side]["executable"]["rules"]["fuel"] = 10_000_000
    guest = _native.guest_bytes()
    monkeypatch.setitem(replay.PINNED_FUEL, hashlib.sha256(guest).hexdigest(), 10_000_000)
    compare = _native.compare_frozen
    seen = []

    def observe(left, right, *args):
        seen.append([json.loads(code)["rules"]["fuel"] for code in (left, right)])
        return compare(left, right, *args)

    monkeypatch.setattr(_native, "compare_frozen", observe)
    rows = list(replay.reproduce(events, records, guest))
    replay.trial(rows[0], record, guest, ["compact"])
    assert seen == [[10_000_000, 10_000_000]] * 3 and _native.DEFAULT_FUEL == 16_000_000
    for side in ("proposed", "original"):
        record[side]["executable"]["rules"]["fuel"] = _native.DEFAULT_FUEL
        with pytest.raises(ValueError, match="package"):
            list(replay.reproduce(events, records, guest))
    assert len(seen) == 3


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


def test_bound_differential_on_disjoint_generated_structures():
    # Split by the canonical structure before fitting. Keep both fits in that split.
    sources = _native.draws([(48, seed) for seed in range(4052, 4148)])
    guest = _native.guest_bytes()
    rules = list(_native.REWRITE_RULES)
    switches = [rules, *([r] for r in rules), *([r for r in rules if r != skip] for skip in rules)]
    seen = {"evaluation": set(), "held_back": set()}
    for seed, source in enumerate(sources, start=4052):
        group = "held_back" if hashlib.sha256(source.encode()).digest()[0] < 64 else "evaluation"
        seen[group].add(source)
        slots = json.loads(_native.normalize(source, [], None))["slot_map"]
        for start in [0, 1]:
            values = ("0", "1", "-1")
            binding = [values[(i + start) % 3] for i in slots]
            original = _native.frozen_package(source, binding)
            tested = {original}
            for arm in switches:
                n = json.loads(_native.normalize(source, arm, binding))
                assert n["assignment"] == [binding[i] for i in n["slot_map"]]
                proposal = _native.frozen_package(n["structure"], n["assignment"])
                if proposal in tested:
                    continue
                tested.add(proposal)
                result = json.loads(_native.compare_frozen(original, proposal, guest, ["-7", "0", "1", "3"]))
                assert result["disposition"] in ("agreement", "improvement"), (
                    seed, group, source, binding, n, result)
    assert all(seen.values()) and seen["evaluation"].isdisjoint(seen["held_back"])


def test_isolation_reports_identical_targets_without_counting_a_recovery(tmp_path):
    events, records = case()
    guest = _native.guest_bytes()
    rows = list(replay.reproduce(events, records, guest))
    result = replay.isolate(rows, records, guest, tmp_path, ["branch", "compare"])
    assert set(result) == {"all", "only-branch", "only-compare", "without-branch", "without-compare"}
    assert result["all"]["events"] == {"identical": 2}
    assert result["all"]["ids"] == {"identical": 1}
    assert len((tmp_path / "isolation.jsonl").read_text().splitlines()) == 10


def test_round_tokens_regroup_merged_bindings_before_counting_draws():
    def candidate(key, s, value, eligible=True):
        return dict(entry="A000001", id=key, structure=s, assignment=[value],
                    qualification=dict(matched=25, eligible=eligible),
                    target=json.loads(_native.tokens(s)))

    short = "(program (return (param.get p0)))"
    long = "(program (return (add $index (param.get p0))))"
    rows = [candidate("a", short, "2"), candidate("b", short, "1"),
            candidate("c", long, "3"), candidate("d", long, "0", False),
            candidate("0", long, "3")]
    result = replay.round_tokens(rows, [("A000001", s) for s in (short, long, short)])
    assert result["merged"] == 2 and result["draws"] == 3
    assert result["winners"] == ["b", "c"]
    assert result["tokens"] == 2 * len(rows[0]["target"]) + len(rows[2]["target"])
    with pytest.raises(ValueError, match="draw"):
        replay.round_tokens(rows, [("A000002", short)])


def test_stopping_needs_two_successive_small_gains():
    def step(before, after, saved=9, faster=False):
        return dict(baseline=before, candidate=after, baseline_tokens=1000,
                    candidate_tokens=1000 - saved, material_runtime_gain=faster)

    first = step("a", "b")
    assert replay.stop_rounds([first, step("b", "c")])
    assert not replay.stop_rounds([first, step("a", "c")])
    assert not replay.stop_rounds([first, step("b", "c", saved=10), step("c", "d")])
    assert not replay.stop_rounds([first, step("b", "c", faster=True), step("c", "d")])
    assert not replay.stop_rounds([first, step("b", "c", faster=None)])


def test_successive_rounds_reserve_structures_and_replay_draws(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, 0) for i in range(25)]})))
    prompt = json.loads(reader.prompt("A000001"))
    rows = []
    for i, split in enumerate(("evaluation", "held_back")):
        source = "(program (local $b0 bigint) " + "(local $b1 bigint) " * i + "(return (get $b0)))"
        rows.append(dict(id=str(i), prompt=prompt, split=split, draws=[0, 1],
                         original=dict(structure=source, assignment=[],
                                       executable=json.loads(_native.frozen_package(source, [])))))
    out = replay.rounds(reader, rows, _native.guest_bytes(), 7, [])
    assert len(out["rounds"]) >= 2
    first = out["rounds"][0]
    assert first["evaluation"]["baseline"]["draws"] == 2
    assert first["held_back"]["baseline"]["weights"] == "observed"
    assert out["decision"] == "defer"
    rows[1]["original"] = rows[0]["original"]
    with pytest.raises(ValueError, match="split"):
        replay.rounds(reader, rows, _native.guest_bytes(), 7, [])


def test_cost_breaks_tied_token_savings_and_guard_is_visible():
    a = dict(removable=7, frequency=1, seconds=0.2, rule="empty-loop")
    b = dict(a, seconds=0.8, rule="typed-default")
    assert sorted([a, b], key=replay.opportunity_key) == [b, a]
    live = "(program (local $b0 bigint) (set $b0 $index) (return (get $b0)))"
    cases = [dict(id="guard", original=dict(structure=live, assignment=[])),
             dict(id="absent", original=dict(structure="(program (return $index))", assignment=[]))]
    row = replay.opportunity("typed-default", [], cases, {"guard": 1, "absent": 2}, ["guard"])
    assert row["guarded"] == ["guard"] and row["absent"] == 1
    assert row["fallback_origins"] == ["guard"] and not row["frequency"]


def structural_row(key, source, draws, *, eligible=True, disposition="identical", entry="A000001"):
    return dict(id=key, entry=entry, structure=source, assignment=[], draws=draws, stateful=False,
                target=json.loads(_native.tokens(source)),
                qualification=dict(eligible=eligible, matched=25),
                rewrite=dict(disposition=disposition, retry=False, trace=[],
                             coverage=dict(rate=100, mode="identical")))


def test_structural_round_counts_selected_targets_and_merged_draws():
    long = "(program (return (add $index (int 0))))"
    short = "(program (return $index))"
    a = [structural_row("x", long, [0, 2]), structural_row("y", short, [1])]
    b = [structural_row("x", short, [0, 2]), a[1]]
    def score(after):
        return replay.structural_score(a, after, 7, 3)
    merged = score(b)
    assert merged["passed"] and merged["candidate"]["draws"] == 3
    assert merged["candidate"]["merged"] == 1
    assert merged["candidate"]["tokens"] == 3 * len(b[0]["target"])
    assert merged["wins"] == 1 and merged["ties"] == 1
    assert not score(a)["passed"]  # faster equal costs can never qualify
    lost = score([b[0], structural_row("y", short, [1], eligible=False)])
    assert not lost["passed"] and lost["lost"] == ["y"] and lost["candidate"]["missing_draws"] == 1
    rejected = score([structural_row("x", long, [0, 2], disposition="rejected"), a[1]])
    assert not rejected["passed"] and rejected["candidate"]["tokens"] == rejected["baseline"]["tokens"]
    assert not replay.structural_score(a, b, 7, 4)["passed"]
    with pytest.raises(ValueError, match="draw"):
        score([dict(b[0], draws=[0, 1]), b[1]])
    with pytest.raises(ValueError, match="origin"):
        score(b[:1])


def test_proxy_does_not_promote_lost_or_new_entries_or_claim_adoption():
    src = "(program (return (add $index (int 0))))"
    dst = "(program (return $index))"
    a = [structural_row("x", src, None), structural_row("y", src, None, entry="A000002")]
    b = [structural_row("x", dst, None), dict(a[1], qualification={"eligible": False}),
         structural_row("z", dst, None, entry="A000003")]
    r = replay.structural_score([*a, dict(b[2], qualification={"eligible": False})], b, 4052, 50)
    assert not r["passed"] and r["weights"] == "proxy"
    assert r["common_ids"] == ["A000001"] and r["lost_ids"] == ["A000002"]
    assert r["gained_ids"] == ["A000003"] and r["baseline"]["draws"] == r["candidate"]["draws"] == 50
    assert not replay.structural_score(a, [b[0], a[1]], 4052, 50)["passed"]


def test_structural_stopping_ignores_speed_and_skipped_probes():
    def step(a, b, saving, accepted=True):
        return dict(baseline=a, candidate=b, accepted=accepted, baseline_tokens=1000,
                    candidate_tokens=1000-saving, material_runtime_gain=True)
    first = step("a", "b", 9)
    assert replay.structural_stop([first, step("b", "z", 0, False), step("b", "c", 5)])
    assert not replay.structural_stop([first, step("b", "c", 10), step("c", "d", 1)])
    assert not replay.structural_stop([first, step("a", "c", 1)])
    assert not replay.structural_stop([first, step("b", "c", 0)])


def test_structural_mode_preserves_components_and_requires_both_splits(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, 0) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    def item(i, s):
        return dict(id=str(i), prompt=prompt, split=["evaluation","held_back"][i], draws=[0,1],
                    stateful=False, original=dict(structure=s, assignment=[],
                    executable=json.loads(_native.frozen_package(s, []))))
    a = item(0, "(program (local $b0 bigint) (return (get $b0)))")
    b = item(1, "(program (local $b0 bigint) (local $b1 bigint) (return (get $b1)))")
    def run(panel):
        return replay.structural_rounds(reader, panel, _native.guest_bytes(), 8,
                                        candidates=["typed-default"], budget=2)
    with pytest.raises(ValueError, match="split"):
        run([a,b])  # both compact to the same v4 target
    b = item(1, "(program (local $b0 bigint) (return (add (get $b0) (get $b0))))")
    r = run([a,b])
    assert r["rounds"][0]["accepted"]
    assert r["rounds"][0]["held_back"]["candidate"]["tokens"] == 8
    c = item(1, "(program (return (int 0)))")
    assert not run([a,c])["rounds"][0]["accepted"]

def test_observed_schedule_requires_contiguous_receipts_and_stateful_membership():
    a = structural_row("x", "(program (return (add $index (int 0))))", [0, 1])
    b = structural_row("x", "(program (return $index))", [0, 1])
    score = replay.structural_score([a], [b], 1, 2)
    assert score["passed"] and score["draw_wins"] == 2
    assert score["candidate"]["draw_counts"] == {"x": 2}
    for fields in [dict(draws=[0, 2]), dict(stateful=None)]:
        assert not replay.structural_score([dict(a, **fields)], [dict(b, **fields)], 1, 2)["passed"]
    with pytest.raises(ValueError, match="stateful"):
        replay.structural_score([a], [dict(b, stateful=True)], 1, 2)


def test_structural_inventory_covers_families_and_records_declines(structural_rules):
    from assessment import structural_report

    names = [name for name in structural_rules if name not in _native.DEFAULT_REWRITE_RULES]
    assert set(names) == set(replay.FORMS) - {"control-literal"}
    arms = structural_report.variants(names)
    assert len(arms) == 28 and arms["combined"] == structural_rules
    assert "control-literal" not in arms["combined"]
    with pytest.raises(ValueError):
        structural_report.variants(["range-proof", "range-proof"])
    case = dict(id="load", original=dict(structure="(program (return (to_bigint (control 1))))",
                                         assignment=[]))
    row = replay.opportunity("literal-neutral", [], [case], {"load": 0.1}, [])
    assert row["age"] == "v5 opt-in" and row["declined"] == {"load": "literal-load"}
