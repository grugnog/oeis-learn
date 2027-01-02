"""Optional equivalence checks cover every change when enabled."""
import hashlib
import json
from contextlib import closing

import pytest

from fixtures.admission import indexed
from fixtures.drivers import drain_run, open_groups
from oeis_learn import _native, attribution, matching, qualification, rewrite
from oeis_learn.tested import TestedStore as ResultsStore


def bound_program(root, directory, entry="A000001"):
    index, snapshot = indexed(root, directory)

    def fit(structure, assignment=(), *, rules=None, fuel=_native.DEFAULT_FUEL):
        executable = json.loads(_native.frozen_package(structure, list(assignment)))
        executable["rules"]["fuel"] = fuel
        batch = matching.FittedBatch(index, snapshot, rules=rules)
        batch.register(run="comparison", cursor=1, entry=entry, origin=attribution.origin("model"),
                       model_version=0, solver="fast", policy="fixed", rng_ref="seed",
                       structure=structure, assignment=list(assignment), executable=executable)
        group, = open_groups(batch)
        return group

    return fit, snapshot


@pytest.mark.parametrize("compare", ["direct", "guard", "full"])
def test_training_comparison_policy(catalog, tmp_path, monkeypatch, compare):
    from oeis_learn.run import Run

    root = catalog({entry: [(i, i) for i in range(40)] for entry in ("A000001", "A000002")})
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    options = {"compare_rewrites": True} if compare == "full" else {"guard_rewrites": True} if compare == "guard" else {}
    with Run(root, tmp_path / "state", "cpu", **options) as run:
        prompt = json.loads(run.reader.prompt("A000001"))
        run.submit(prompt, "(program (return (add $index (int 0))))")
        drain_run(run, learn=False)
        flow = run.workers.flow
        assert flow["evaluation.entered"] == flow["evaluation.exited"] > 0
        assert run.timing.handoffs.snapshot(run.workers)["counts"]["evaluation.request_frames"] > 0
        metrics = run.progress()["rewrite_checks"]["training"]
        assert metrics["comparisons"] == (0 if compare == "direct" else 2)
        assert metrics["published"] == (0 if compare == "direct" else 80)
        assert set(run.archive.entry_ids) == {"A000001", "A000002"}
        run.submit(prompt, "(program (return (add (int 0) (int 1))))")
        drain_run(run, learn=False)
        final = run.progress()["rewrite_checks"]["training"]
        assert final["comparisons"] == {"direct": 0, "guard": 2, "full": 3}[compare]
        assert final["published"] == {"direct": 0, "guard": 80, "full": 120}[compare]


def test_unchecked_simplification_must_still_match_the_visible_terms(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(40)]})
    fit, _ = bound_program(root, tmp_path / "projection")
    source = "(program (return (add $index (int 0))))"
    proposal = json.loads(_native.normalize(source, ["add-zero"], []))
    proposal["structure"] = "(program (return (int 0)))"
    monkeypatch.setattr(_native, "normalize", lambda *args: json.dumps(proposal))
    group = fit(source, rules=["add-zero"])
    assert group.binding["structure"] == proposal["structure"]
    assert group.proposals[0]["rewrite"]["disposition"] == "unchecked"
    visible = group.advance(64)
    assert visible["complete"] and not visible["survivors"]
    assert visible["origins"]["A000001"]["exact"] == 1


@pytest.mark.parametrize("rules,version", [
    ([], "typed-rewrite/v4"),
    (["compact", "dead-store"], "typed-rewrite/v4"),
    (["control-small", "dead-store"], "typed-rewrite/v5"),
    (["control-small", "bound-conversion"], "typed-rewrite/v6"),
])
def test_rewrite_version_survives_refusal_and_empty_selection(rules, version, monkeypatch):
    source = "(program (local $b0 bigint) (set $b0 (param.get p0)) (return (param.get p1)))"
    values = ["-3", "7"]
    executable = json.loads(_native.frozen_package(source, values))
    guest = _native.guest_bytes()
    selected, history = rewrite.select_bound(source, values, executable, guest, rules=rules)
    assert rewrite.rule_version(rules) == history["version"] == version
    if not rules:
        assert selected == history["original"] and history["disposition"] == "identical"
        assert history["trace"] == [] and history["slot_map"] == [0, 1]
    if "compact" in rules:
        assert history["rules"] == ["dead-store", "compact"]
        assert history["slot_map"] == [1] and selected["assignment"] == ["7"]

    def refuse(*args):
        raise ValueError("unavailable rewrite")

    monkeypatch.setattr(_native, "normalize", refuse)
    original, history = rewrite.select_bound(source, values, executable, guest, rules=rules)
    assert original == history["original"] and history["disposition"] == "inconclusive"
    assert history["retry"] and history["version"] == version and history["rules"] == rules
    with pytest.raises(ValueError, match="unknown rewrite rule"):
        rewrite.select_bound(source, values, executable, guest, rules=[*rules, "unknown"])


def test_known_compaction_loss_rejected_on_a_gapped_window(catalog, tmp_path, monkeypatch):
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[1] / "crates/oeis-core/tests/g52-boundaries.jsonl"
    witness = next(r for r in map(json.loads, fixture.read_text().splitlines())
                   if r["entry"] == "A096053")
    indices = [*range(20), int(witness["index"])]
    root = catalog({"A096053": [(i, 0) for i in indices]})
    fit, _ = bound_program(root, tmp_path / "projection", "A096053")
    source = witness["original"]
    guarded = json.loads(_native.normalize(source, ["compact"], []))
    assert guarded["structure"] == source and not guarded["trace"]
    # Reintroduce the archived unsafe proposal to exercise the independent backstop.
    old = dict(guarded, structure=witness["proposal"], trace=witness["trace"])
    monkeypatch.setattr(_native, "normalize", lambda *args: json.dumps(old))
    group = fit(source, rules=["compact"], fuel=10_000_000)
    visible = group.advance(20)
    result = rewrite.advance_comparison(_native.CatalogReader(str(root)), group, visible, None, 100)
    assert result["complete"] and not result["accepted"]
    row, = result["comparisons"]
    assert row["evidence"]["disposition"] == "rejected"
    assert row["evidence"]["published"] == len(indices)
    witness_pair = row["evidence"]["first_difference"]
    assert witness_pair["original"]["index"] == witness["index"]
    assert [witness_pair[k]["outcome"] for k in ("original", "replacement")] == witness["outcomes"]


def test_inconclusive_comparisons_cannot_be_reused_as_agreement(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    fit, _ = bound_program(root, tmp_path / "projection")
    group = fit("(program (return (add $index (int 0))))", fuel=1)
    visible = group.advance(24)
    for _ in range(2):
        with closing(ResultsStore(tmp_path / "cache")) as cache:
            result = rewrite.advance_comparison(reader, group, visible, None, 24, cache=cache)
        assert result["complete"] and not result["accepted"]
        assert result["positions"] == 24 and not result["reused"]
        row, = result["comparisons"]
        assert row["evidence"]["disposition"] == "inconclusive"
        assert row["evidence"]["effects"]["dual_fuel"]["count"] == 24


@pytest.mark.parametrize("first_wrong", [None, 20])
def test_supplemental_loss_never_affects_published_credit(catalog, tmp_path, monkeypatch, first_wrong):
    root = catalog({"A000001": [(i, i + int(i == first_wrong)) for i in range(25)]})
    reader = _native.CatalogReader(str(root))
    fit, snapshot = bound_program(root, tmp_path / "projection")
    source = "(program (return $index))"
    norm = json.loads(_native.normalize(source, _native.DISCOVERY_REWRITE_RULES, []))
    norm.update(structure="(program (return (select (eq $index (param.get p0)) (int 0) $index)))",
                assignment=["27"])
    with monkeypatch.context() as patch:
        patch.setattr(_native, "normalize", lambda *args: json.dumps(norm))
        group = fit(source)
    proposal, = group.proposals
    pair = rewrite.FullComparison(reader, group, proposal, "A000001", supplemental=["25", "26", "27"])
    result = pair.advance(28)
    assert result["disposition"] == "rejected"
    difference = result["first_difference"]
    assert difference["supplemental"] and difference["original"]["index"] == "27"
    assert (result["published"], result["supplemental"]) == (25, 3)
    assert result["original"]["matched"] == result["replacement"]["matched"] == (first_wrong or 25)
    original = fit(source, rules=[])
    assert original.advance(20)["complete"]
    with closing(ResultsStore(tmp_path / "cache")) as cache:
        check = qualification.OriginalVerifier(root, snapshot, cache).start(original)
        verified = check.advance(100)["checks"]["A000001"]
    assert verified["matched"] == (first_wrong or 25)
    assert verified["eligible"] == (first_wrong is None)


def test_comparisons_preserve_limits_and_survive_cache_collisions_and_reordering(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    fit, _ = bound_program(root, tmp_path / "projection")
    source = "(program (return (add $index (param.get p0))))"
    assert _native.DEFAULT_FUEL == 16_000_000
    runs = [("0", ("add-zero",), 10_000_000), ("0", ("add-zero",), _native.DEFAULT_FUEL),
            ("1", ("add-zero",), _native.DEFAULT_FUEL), ("0", ("add-zero", "compact"), _native.DEFAULT_FUEL)]
    decisions = []
    for batch in (runs, reversed(runs)):
        selected = {}
        with closing(ResultsStore(tmp_path / "cache", fingerprint=lambda _: b"collision")) as cache:
            for value, rules, fuel in batch:
                group = fit(source, [value], rules=rules, fuel=fuel)
                assert group.binding["executable"]["rules"]["fuel"] == fuel
                visible = group.advance(24)
                result = rewrite.advance_comparison(reader, group, visible, None, 24, cache=cache)
                assert result["complete"] and result["accepted"]
                if value == "0":
                    row, = result["comparisons"]
                    assert row["status"] == ("reused" if decisions else "fresh")
                    assert row["evidence"]["published"] == 24
                    assert result["positions"] == (0 if decisions else 24)
                else:
                    assert not result["comparisons"] and not visible["survivors"]
                selected[value, rules, fuel] = group.binding, [r["evidence"] for r in result["comparisons"]]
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
def test_literal_loading_in_lazy_statement_and_eager_select(catalog, tmp_path, body, index, disposition):
    # Historical limits. Literals load before entering even a never-taken arm.
    # In an eager arm the saved per-iteration conversions can outweigh that cost.
    statement = body.replace("XX", "(to_bigint (control 1))")
    source = ("(program (local $b0 bigint) (local $c0 control) "
              f"(loop $c0 (to_control $index) {statement}) (return (get $b0)))")
    entries = [(i, 0) for i in [*range(20), index]]
    root = catalog({"A000001": entries})
    fit, _ = bound_program(root, tmp_path / "projection")
    group = fit(source, rules=["control-literal"], fuel=10_000_000)
    pair = rewrite.FullComparison(_native.CatalogReader(str(root)), group, group.proposals[0], "A000001")
    result = pair.advance(100)
    assert result["complete"] and result["disposition"] == disposition
    assert result["published"] == 21
    if disposition == "rejected":
        assert result["original"]["matched"] == 21
        assert result["first_difference"]["replacement"]["outcome"] == "fuel_exhausted"
    else:
        assert result["replacement"]["matched"] == 21
        assert result["first_recovery"]["replacement"] == dict(index=str(index), value="0", outcome="value")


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


def test_bound_differential_on_disjoint_generated_structures():
    # Split by the canonical structure before fitting. Keep both fits in that split.
    sources = _native.draws([(48, seed) for seed in range(4052, 4148)])
    guest = _native.guest_bytes()
    rules = list(_native.DISCOVERY_REWRITE_RULES)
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
    group, = open_groups(batch)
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
