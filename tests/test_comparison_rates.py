"""Optional equivalence checks cover every change when enabled."""
import hashlib
import json

import pytest

from oeis_learn import _native
from oeis_learn.rewrite import review


@pytest.mark.parametrize("compare", [False, True])
def test_direct_and_recipient_qualification_follow_comparison_setting(catalog, tmp_path, compare):
    from oeis_learn.run import Run

    root = catalog({entry: [(i, i) for i in range(40)] for entry in ("A000001", "A000002")})
    options = {"compare_rewrites": True} if compare else {}
    with Run(root, tmp_path / "state", "cpu", cross_target_mode="full", **options) as run:
        run.submit(json.loads(run.reader.prompt("A000001")), "(program (return (add $index (int 0))))")
        run.drain(learn=False)
        metrics = run.progress()["pending_rewrite_metrics"]
        assert metrics["comparisons"] == (2 if compare else 0)
        assert metrics["unchecked"] == (0 if compare else 2)
        assert set(run.archive.entry_ids) == {"A000001", "A000002"}


def test_skipping_comparison_still_qualifies_the_simplified_program(catalog, monkeypatch):
    from unittest.mock import Mock

    reader = Mock(wraps=_native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(40)]}))))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    proposal = json.loads(_native.normalize(source, ["add-zero"], []))
    proposal["structure"] = "(program (return (int 0)))"
    monkeypatch.setattr(_native, "normalize", lambda *args: json.dumps(proposal))
    monkeypatch.setattr(_native, "compare_frozen", lambda *args: pytest.fail("unexpected comparison"))
    result = review(reader, prompt, source, [], package, _native.guest_bytes())
    reader.comparison_inputs.assert_not_called()
    assert result["structure"] == proposal["structure"]
    assert result["rewrite"]["disposition"] == "unchecked"
    assert result["rewrite"]["coverage"]["rate"] == 0
    assert "comparison" not in result["rewrite"]
    assert not result["qualification"]["eligible"]
    assert result["qualification"]["stop_reason"] == "mismatch"


@pytest.mark.parametrize("rules", [None, ["add-zero"], ["add-zero", "compact"]])
def test_comparison_mode_checks_changed_binding_even_with_no_gain(catalog, rules):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(30)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (param.get p0))))"
    calls = []

    def compare(*args):
        calls.append(args[-1])
        return _native.compare_frozen(*args)

    for x in ["0", "1", "0"]:
        pkg = json.loads(_native.frozen_package(source, [x]))
        result = review(reader, prompt, source, [x], pkg, _native.guest_bytes(),
                        rules=rules, compare=True, compare_pair=compare)
        if x == "0":
            assert result["rewrite"]["comparison"]["executed"] == 30
            assert result["qualification"]["eligible"]
        else:
            assert result["assignment"] == ["1"]
            assert not result["qualification"]["eligible"]
    assert calls == [[str(i) for i in range(30)]] * 2


def test_every_ordered_rule_has_an_audited_guard():
    guards = dict(_native.REWRITE_GUARDS)
    assert list(guards) == list(_native.REWRITE_RULES)
    assert all(guards.values())


def test_known_compaction_loss_keeps_original_on_a_gapped_window(catalog, monkeypatch):
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[1] / "crates/oeis-core/tests/g52-boundaries.jsonl"
    witness = next(r for r in map(json.loads, fixture.read_text().splitlines())
                   if r["entry"] == "A096053")
    indices = [*range(20), int(witness["index"])]
    reader = _native.CatalogReader(str(catalog({"A096053": [(i, 0) for i in indices]})))
    prompt = json.loads(reader.prompt("A096053"))
    source = witness["original"]
    pkg = json.loads(_native.frozen_package(source, []))
    pkg["rules"]["fuel"] = 10_000_000  # Reproduce the historical boundary.
    guarded = json.loads(_native.normalize(source, ["compact"], []))
    assert guarded["structure"] == source and not guarded["trace"]
    # Reintroduce the archived unsafe proposal to exercise the independent backstop.
    old = dict(guarded, structure=witness["proposal"], trace=witness["trace"])
    monkeypatch.setattr(_native, "normalize", lambda *args: json.dumps(old))
    result = review(reader, prompt, source, [], pkg, _native.guest_bytes(), rules=["compact"], compare=True)
    assert result["structure"] == source
    assert result["rewrite"]["disposition"] == "rejected"
    assert result["rewrite"]["comparison"]["executed"] == len(indices)
    assert result["qualification"]["stop_reason"] == "mismatch"


def test_domain_receipts_supplement_only_documented_infinite_inputs(catalog):
    import sqlite3

    terms = [(-7, -7), (-1, -1), (5, 5)]
    for i, (meta, domain) in enumerate([
        ({}, "unknown"), ({"domain": "infinite"}, "infinite"),
        ({"finite": True, "domain": "infinite"}, "finite"),
        ({"keywords": ["full"]}, "finite"),
    ]):
        root = catalog({"A000001": terms}, name=f"domain{i}")
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.execute("UPDATE entries SET metadata=?", (json.dumps(dict(meta, offset=-7)),))
        reader = _native.CatalogReader(str(root))
        inputs = json.loads(reader.comparison_inputs("A000001", reader.revision))
        assert inputs["domain"] == domain
        assert inputs["source_id"].startswith("sha256:")
        assert inputs["domain_exhausted"] == (domain == "finite")
        assert inputs["indices"][:3] == ["-7", "-1", "5"]
        assert inputs["published"] == 3
        if domain == "infinite":
            assert inputs["supplemental"] == 9998 and inputs["indices"][3] == "6"
        else:
            assert inputs["supplemental"] == 0


def test_full_rate_keeps_dual_exhaustion_across_restart_but_retries_interruptions(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore

    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    package["rules"]["fuel"] = 1
    calls = []

    def pair(*args):
        calls.append(args[-1])
        if len(calls) == 1:
            raise TimeoutError("worker interrupted")
        return _native.compare_frozen(*args)

    for mode, retry in [("fresh", True), ("fresh", False), ("reused", False)]:
        with closing(TestedStore(tmp_path / "cache")) as cache:
            d = review(reader, prompt, source, [], package, _native.guest_bytes(),
                       cache=cache, compare=True, compare_pair=pair)
        attempt = d["rewrite"]
        assert d["structure"] == source and attempt["disposition"] == "inconclusive"
        assert attempt["coverage"]["mode"] == mode and attempt["retry"] is retry
        if not retry:
            assert attempt["comparison"]["stop_reason"] == "dual_exhaustion"
            assert attempt["coverage"]["published"] == 1
            assert attempt["coverage"]["supplemental"] == 0
    assert len(calls) == 2


@pytest.mark.parametrize("first_wrong", [None, 20])
def test_supplemental_loss_never_affects_published_credit(catalog, monkeypatch, first_wrong):
    import sqlite3

    # An ineligible original can still expose a later regression in a rewrite.
    root = catalog({"A000001": [(i, i + int(i == first_wrong)) for i in range(25)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("""UPDATE entries SET metadata=json_set(metadata, '$.domain', 'infinite')""")
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return $index))"
    norm = json.loads(_native.normalize(source, None, []))
    norm.update(structure="(program (return (select (eq $index (param.get p0)) (int 0) $index)))",
                assignment=["27"])
    monkeypatch.setattr(_native, "normalize", lambda *args: json.dumps(norm))
    package = json.loads(_native.frozen_package(source, []))
    result = review(reader, prompt, source, [], package, _native.guest_bytes(), compare=True)
    attempt = result["rewrite"]
    assert attempt["disposition"] == "rejected" and not attempt["retry"]
    assert attempt["comparison"]["first_difference"][0]["index"] == "27"
    assert (attempt["coverage"]["published"], attempt["coverage"]["supplemental"]) == (25, 3)
    assert result["structure"] == source
    q = result["qualification"]
    expected = (25, "source_end", True) if first_wrong is None else (20, "mismatch", False)
    assert (q["matched"], q["stop_reason"], q["eligible"]) == expected


def test_full_rate_selection_is_stable_across_order_and_restart(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (param.get p0))))"
    runs = [("0", ["add-zero"]), ("1", ["add-zero"]), ("0", ["add-zero", "compact"])]
    decisions = []
    for batch in [runs, reversed(runs)]:
        selected = {}
        with closing(TestedStore(tmp_path / "cache", fingerprint=lambda _: b"collision")) as cache:
            for value, rules in batch:
                package = json.loads(_native.frozen_package(source, [value]))
                result = review(reader, prompt, source, [value], package, _native.guest_bytes(),
                                rules=rules, cache=cache, compare=True)
                attempt = result["rewrite"]
                if value == "0":
                    assert attempt["coverage"]["mode"] == ("reused" if decisions else "fresh")
                    assert "binding" in attempt["coverage"]["reasons"]
                selected[value, tuple(rules)] = (
                    result["structure"], result["assignment"], attempt["disposition"],
                    attempt.get("comparison"), result["qualification"],
                )
        decisions.append(selected)
    assert decisions[0] == decisions[1]


@pytest.mark.parametrize("value", [0, 1])
def test_control_literal_has_a_loading_cost_even_on_a_single_call(value):
    source = f"(program (return (to_bigint (control {value}))))"
    normal = json.loads(_native.normalize(source, ["control-literal"], []))
    assert normal["trace"] == ["control-literal"]
    original, proposal = [json.loads(_native.frozen_package(s, []))
                          for s in (source, normal["structure"])]
    assert original["literals"] == [] and proposal["literals"] == [str(value)]
    guest = _native.guest_bytes()

    def compare():
        return json.loads(_native.compare_frozen(json.dumps(original), json.dumps(proposal), guest, ["0"]))

    assert compare()["numeric"] == 1
    original["rules"]["fuel"] = proposal["rules"]["fuel"] = 2100
    pair = compare()["first_difference"]
    assert [s["outcome"] for s in pair] == ["value", "fuel_exhausted"]


@pytest.mark.parametrize("body,index,disposition", [
    ("(if (false) (then (set $b0 XX)) (else ))", 908870, "rejected"),
    ("(set $b0 (select (true) (get $b0) XX))", 100000, "improvement"),
])
def test_literal_loading_in_lazy_statement_and_eager_select(catalog, body, index, disposition):
    # Historical limits. Literals load before entering even a never-taken arm.
    # In an eager arm the saved per-iteration conversions can outweigh that cost.
    statement = body.replace("XX", "(to_bigint (control 1))")
    source = ("(program (local $b0 bigint) (local $c0 control) "
              f"(loop $c0 (to_control $index) {statement}) (return (get $b0)))")
    entries = [(i, 0) for i in [*range(20), index]]
    reader = _native.CatalogReader(str(catalog({"A000001": entries})))
    prompt = json.loads(reader.prompt("A000001"))
    package = json.loads(_native.frozen_package(source, []))
    package["rules"]["fuel"] = 10_000_000
    result = review(reader, prompt, source, [], package, _native.guest_bytes(), rules=["control-literal"], compare=True)
    assert result["rewrite"]["disposition"] == disposition
    comparison = result["rewrite"]["comparison"]
    assert comparison["executed"] == 21
    if disposition == "rejected":
        assert result["structure"] == source
        assert comparison["first_difference"][1]["outcome"] == "fuel_exhausted"
    else:
        assert result["structure"] != source
        assert comparison["recoveries"] == [dict(index=str(index), value="0", outcome="value")]
    assert result["qualification"]["eligible"] and result["qualification"]["matched"] == 21


def test_experiments_require_explicit_selection_and_do_not_change_default_order():
    experiments = {"loop-liveness", "typed-default", "empty-loop", "empty-branch", "control-literal"}
    defaults = list(_native.DEFAULT_REWRITE_RULES)
    assert set(_native.REWRITE_RULES) - set(defaults) == experiments | set(_native.STRUCTURAL_REWRITE_RULES)
    source = "(program (return (to_bigint (control 1))))"
    assert json.loads(_native.normalize(source, None, []))["rules"] == defaults
    arm = json.loads(_native.normalize(source, list(reversed(_native.REWRITE_RULES)), []))
    assert arm["rules"] == list(_native.REWRITE_RULES)
    assert arm["structure"] == "(program (return (int 1)))"


def test_product_challenge_both_signs_positions_and_carried_reads():
    from itertools import product

    k = "(param.get p0)"
    guest = _native.guest_bytes()
    indices = ["-3", "-1", "0", "1", "2", "3", "7", "12"]

    def mul(other, flip):
        return f"(mul {k} {other})" if flip else f"(mul {other} {k})"

    def check(source, value):
        n = json.loads(_native.normalize(source, ["factor-product"], [value]))
        assert n["trace"] == ["factor-product"] and n["slot_map"] == [0]
        assert len(json.loads(_native.tokens(n["structure"]))) < len(json.loads(_native.tokens(source)))
        left, right = [_native.frozen_package(s, [value]) for s in [source, n["structure"]]]
        verdict = json.loads(_native.compare_frozen(left, right, guest, indices))
        assert verdict["disposition"] == "agreement" and verdict["executed"] == len(indices)

    for op, left, right, loop in product(("add", "sub"), [False, True], [False, True], [False, True]):
        operand = "(get $b0)" if loop else "(int 1)"
        expr = f"({op} {mul(operand, left)} {mul('$index', right)})"
        src = (f"(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) "
               f"(set $b0 {expr})) (return (get $b0)))" if loop else f"(program (return {expr}))")
        for value in ["0", "121", "-123456789012345678901234567890"]:
            check(src, value)


def test_live_policy_keeps_pending_limits_and_distinguishes_cache_keys(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore
    from oeis_learn.workers import audit_job

    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    assert package["rules"]["fuel"] == _native.DEFAULT_FUEL == 16_000_000
    job = dict(prompt=json.loads(reader.prompt("A000001")), fit=dict(structure=source, assignment=[]), compare_rewrites=True)
    with closing(TestedStore(tmp_path / "cache")) as cache:
        for fuel, mode in [(10_000_000, "fresh"), (16_000_000, "fresh"), (16_000_000, "reused")]:
            package["rules"]["fuel"] = fuel
            row, _ = audit_job(reader, dict(job, executable=package), cache=cache)
            audit = row["rewrite"]
            assert audit["rules"] == list(_native.REWRITE_RULES) and len(audit["rules"]) == 27
            assert audit["coverage"]["rate"] == 100 and audit["coverage"]["mode"] == mode
            assert audit["comparison"]["executed"] == 24
            assert audit["proposed"]["executable"]["rules"]["fuel"] == fuel
        package["rules"]["fuel"] += 1
        assert audit_job(reader, dict(job, executable=package))[0] is None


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


def test_full_comparison_restarts_with_the_same_pair_and_verified_source(catalog, tmp_path):
    from oeis_learn import attribution, matching, rewrite

    entry = "A000001"
    root = catalog({entry: [(i, 99 if i == 22 else i) for i in range(41)]})
    store = tmp_path / "projection"
    snapshot = matching.project_catalog(root, store)
    receipt = matching.build_ranges(store, snapshot)
    with matching.open_ranges(store, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    batch = matching.FittedBatch(index, snapshot)
    batch.register(run="test", cursor=7, entry=entry, origin=attribution.origin("model"),
                   model_version=0, solver="fast", policy="sample", rng_ref="seed/22",
                   structure="(program (return (add $index (int 0))))", assignment=[])
    group, = batch.start()
    assert group.advance(20)["survivors"] == [entry]
    proposal, = group.proposals
    reader = _native.CatalogReader(str(root))
    pair = rewrite.FullComparison(reader, group, proposal, entry, supplemental=["42"])
    head = pair.advance(23)
    assert head["original"]["matched"] == head["replacement"]["matched"] == 22
    assert not head["complete"] and head["disposition"] == "inconclusive"
    saved = pair.checkpoint()
    assert len(saved) < 8192
    final = pair.advance(100)
    assert final["complete"] and final["disposition"] == "agreement"
    assert final["published"] == 41 and final["supplemental"] == 1
    assert "eligible" not in final["replacement"]
    assert proposal["rewrite"]["disposition"] == "unchecked"
    # The warm path must validate against the same fresh pair without
    # opening either execution owner or installing rejected progress.
    fresh = rewrite.FullComparison(reader, group, proposal, entry, supplemental=["42"])
    assert fresh.completed(saved) is None
    assert fresh.completed(pair.checkpoint()) == final
    damaged = json.loads(pair.checkpoint())
    damaged[1]["original"]["matched"] += 1
    with pytest.raises(ValueError, match="checkpoint"):
        fresh.completed(json.dumps(damaged))
    assert fresh.advance(23) == head
    again = rewrite.FullComparison(reader, group, proposal, entry, supplemental=["42"], checkpoint=saved)
    assert again.advance(19) == final
    with pytest.raises(ValueError, match="checkpoint"):
        rewrite.FullComparison(reader, group, proposal, entry, checkpoint=saved)
    with pytest.raises(ValueError, match="supplemental"):
        rewrite.FullComparison(reader, group, proposal, entry, supplemental=["39"])
    stale_hit = rewrite.FullComparison(reader, group, proposal, entry, supplemental=["42"])
    stale = rewrite.FullComparison(reader, group, proposal, entry)
    stale.advance(1)
    next((root / "git-bfiles").iterdir()).write_bytes(b"0 0\n")
    with pytest.raises(ValueError, match="changed"):
        stale.advance(41)
    with pytest.raises(ValueError, match="changed"):
        stale_hit.completed(pair.checkpoint())


def test_current_discovery_rates_include_pauses_separate_losses_and_reject_resets():
    from oeis_learn.discovery_windows import allocation_window

    def endpoint(t, attempts, first):
        return dict(run_id="trial", policy_epoch=1, discovery_policy="policy", catalog_snapshot="catalog",
                    allocation=dict(counts=dict(fit_attempts=attempts, fitted=attempts // 2)),
                    current_discovery=dict(first_current=first, by_route={"original": first},
                                           by_strategy={"model": first}, reclassifications=2),
                    discovery_clock=dict(active_seconds=t, save_stalls=t / 4, from_generation=1,
                                         scope="dispatch through commit, including saves"))

    initial = endpoint(10, 100, 1)
    final = endpoint(130, 600, 3)
    report = allocation_window(initial, final)
    assert report["per_active_hour"] == 60
    assert report["per_1000_fits"] == 4
    assert report["active_seconds"] == 120 and report["save_stalls"] == 30
    assert report["events"]["reclassifications"] == 0
    assert report["events"]["by_route"] == {"original": 2}
    assert allocation_window(initial, endpoint(130, 600, 1))["per_1000_fits"] == 0
    assert allocation_window(initial, initial)["per_active_hour"] is None
    with pytest.raises(ValueError, match="reset"):
        allocation_window(final, initial)
    with pytest.raises(ValueError, match="period"):
        allocation_window(initial, dict(final, policy_epoch=2))
