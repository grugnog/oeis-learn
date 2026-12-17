"""No trust or cost signal may silently relax the existing full-rate path."""
import json

import pytest

from oeis_learn import _native
from oeis_learn.rewrite import review


@pytest.mark.parametrize("rules", [None, ["add-zero"], ["add-zero", "compact"]])
def test_changed_binding_requires_full_check_even_with_no_gain(catalog, rules):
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
                        rules=rules, compare_pair=compare)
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
    result = review(reader, prompt, source, [], pkg, _native.guest_bytes(), rules=["compact"])
    assert result["structure"] == source
    assert result["rewrite"]["disposition"] == "rejected"
    assert result["rewrite"]["comparison"]["executed"] == len(indices)
    assert result["qualification"]["stop_reason"] == "mismatch"


@pytest.mark.parametrize("trusted,seconds", [(True, 100), (False, 70)])
def test_no_savings_or_missing_trust_keeps_full_comparison(catalog, trusted, seconds):
    from assessment.study import paired

    # Independent costs and safety guards. No lower production rate is configured.
    trial = paired([100] * 3, [seconds] * 3, lower=True, guards_ok=trusted)
    assert not trial["material"]
    assert (trial["median_gain"] > trial["margin"]) != trusted
    source = "(program (return (add $index (int 0))))"
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(35)]})))
    prompt = json.loads(reader.prompt("A000001"))
    pkg = json.loads(_native.frozen_package(source, []))
    result = review(reader, prompt, source, [], pkg, _native.guest_bytes())
    assert result["rewrite"]["comparison"]["executed"] == 35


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
                       cache=cache, compare_pair=pair)
        attempt = d["rewrite"]
        assert d["structure"] == source and attempt["disposition"] == "inconclusive"
        assert attempt["coverage"]["mode"] == mode and attempt["retry"] is retry
        if not retry:
            assert attempt["comparison"]["stop_reason"] == "dual_exhaustion"
            assert attempt["coverage"]["published"] == 1
            assert attempt["coverage"]["supplemental"] == 0
    assert len(calls) == 2


def test_supplemental_loss_never_affects_published_credit(catalog, monkeypatch):
    import sqlite3

    root = catalog({"A000001": [(i, i) for i in range(25)]})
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
    result = review(reader, prompt, source, [], package, _native.guest_bytes())
    attempt = result["rewrite"]
    assert attempt["disposition"] == "rejected" and not attempt["retry"]
    assert attempt["comparison"]["first_difference"][0]["index"] == "27"
    assert (attempt["coverage"]["published"], attempt["coverage"]["supplemental"]) == (25, 3)
    assert result["structure"] == source
    assert result["qualification"]["matched"] == 25 and result["qualification"]["eligible"]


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
                                rules=rules, cache=cache)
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
    result = review(reader, prompt, source, [], package, _native.guest_bytes(), rules=["control-literal"])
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


def test_copy_only_rates_and_fault_repair(catalog, monkeypatch):
    from assessment import comparison_rates as rates
    from oeis_learn.rebuild import withdraw
    import random

    root = catalog({f"A{i:06d}": [(j, j) for j in range(24)] for i in range(1, 6)})
    reader = _native.CatalogReader(str(root))
    guest = _native.guest_bytes()
    source = "(program (return (add $index (int 0))))"
    original = dict(structure=source, assignment=[], executable=json.loads(_native.frozen_package(source, [])))
    cases = [dict(id=str(i), prompt=json.loads(reader.prompt(f"A{i:06d}")), original=original)
             for i in range(1, 6)]
    # Inject a wrong proposal, even though its structure is well-formed.
    normalize = _native.normalize
    def wrong(s, rules, assignment):
        n = json.loads(normalize(s, rules, assignment))
        if "add-zero" in n["trace"]:
            n["structure"] = "(program (return (int 0)))"
        return json.dumps(n)
    monkeypatch.setattr(_native, "normalize", wrong)
    cases[0]["prior"] = True
    before = random.getstate()
    def run(order, rate):
        return rates.arm(reader, order, guest, ["add-zero"], rate, hypothetical=True)
    reference = {r: run(cases, r) for r in rates.RATES}
    for rate in reversed(rates.RATES):
        again = run(cases[::-1], rate)
        assert rates.decisions(again) == rates.decisions(reference[rate])
    assert before == random.getstate()
    first, *others = reference[0]["rows"]
    assert (first["mode"], first["outcome"]) == ("reused", "rejected")
    assert all(r["mode"] == "unchecked" and not r["eligible"] for r in others)
    assert all(r["outcome"] == "rejected" for r in reference[100]["rows"])
    assert rates.risk(reference[0], reference[100])["missed_events"] == 4
    repaired = withdraw(reader, cases, reference[0]["rows"], guest, _native.REWRITE_VERSION, ["add-zero"])
    assert len(repaired["affected"]) == 5 and len(repaired["winners"]) == 5
    assert repaired["rate"] == 100 and "add-zero" not in repaired["rules"]


def test_withdrawal_removes_eligible_unchecked_donor(catalog, monkeypatch):
    from assessment import comparison_rates as rates
    from oeis_learn.rebuild import withdraw
    import sqlite3

    root = catalog({"A000001": [(i, i) for i in range(-24, 0)]})
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain','infinite')")
    reader = _native.CatalogReader(str(root))
    guest = _native.guest_bytes()
    s = "(program (return (add $index (int 0))))"
    case = dict(id="one", prompt=json.loads(reader.prompt("A000001")),
                original=dict(structure=s, assignment=[], executable=json.loads(_native.frozen_package(s, []))))
    normalize = _native.normalize
    def fault(s, rules, assignment):
        n = json.loads(normalize(s, rules, assignment))
        if "add-zero" in n["trace"]:
            n["structure"] = "(program (return (select (eq $index (int 0)) (int 1) $index)))"
        return json.dumps(n)
    monkeypatch.setattr(_native, "normalize", fault)
    unchecked = rates.arm(reader, [case], guest, ["add-zero"], 0, hypothetical=True)
    full = rates.arm(reader, [case], guest, ["add-zero"], 100)
    assert rates.risk(unchecked, full)["eligible_exposures"] == ["one"]
    safe = dict(full["rows"][0], id="unrelated", entry="A000002", trace=[])
    repair = withdraw(reader, [case], unchecked["rows"]+[safe], guest, _native.REWRITE_VERSION, ["add-zero"])
    assert repair["pending_donors"] == repair["pending_examples"] == ["unrelated"]
    assert repair["attempts"][0]["structure"] == s and repair["attempts"][1] == safe
    assert repair["donors"] == ["one", "unrelated"]


def test_archive_withdrawal_survives_restart_and_both_admission_lanes(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn import compact, qualification
    from oeis_learn.attribution import origin
    from oeis_learn.run import Run
    from oeis_learn.rebuild import rebuild

    root = catalog({f"A{i:06}": [(j, j) for j in range(25)] for i in (1, 2)})
    source, dest, cold = [tmp_path / n for n in ("run", "dest", "cold")]
    src = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(src, []))
    with closing(Run(root, source, "cpu")) as run:
        p1, p2 = sorted(run.page(), key=lambda p: p["entry"])
        run.verified(review(run.reader, p1, src, [], package, _native.guest_bytes()))
        run.update_learner(1)
        fit = dict(structure=src, assignment=[], ground=_native.validate_assignment(src, []), outcome="fitted")
        for i, prompt in enumerate((p1, p2), 1):
            tags = origin("model")
            if i == 2:
                tags.update(route="cross_target", source_entry=p1["entry"], source_cursor=1)
            run.workers.submit("admit" if i == 1 else "cross_admit", dict(prompt=prompt, cursor=i, fit=fit,
                executable=package, structure=src, origin=tags, subset=list(range(len(prompt["terms"])))))
        run.ordinal = 2
        run.save()
    intermediate = tmp_path / "before-withdrawal"
    rebuild(root, source, destination=intermediate, history=tmp_path/"first", clean=True)
    result = rebuild(root, intermediate, destination=dest, history=cold, clean=True, withdraw_rules=["add-zero"])
    from pathlib import Path
    exposure = json.loads(Path(result["withdrawal"]["path"]).read_text())
    assert exposure["active_audit"] != exposure["attempts"][0]["audit"]
    assert exposure["active_audit"] == exposure["attempts"][-1]["audit"]
    assert exposure["representative"] == exposure["active_audit"] and exposure["donor"]
    assert result["withdrawal"]["attempts"] == len(exposure["attempts"]) >= 2
    assert result["withdrawal"]["count"] == 1
    assert "add-zero" in result["receipt"]["withdrawal"]["disabled"]
    for visit in range(2):
        with Run(root, dest, "cpu", archive_transfer=True) as run:
            assert run.writer.version == 1
            if visit:
                run.submit(p1, src)
            run.drain(learn=False)
            run.save()
            assert set(run.archive.examples) == {"A000001", "A000002"}
            for entry, examples in run.archive.examples.items():
                assert list(examples) == [src]
            for audit in qualification.rows(run.archive.db, run.archive.generation):
                data = qualification.read_record(audit, run.reader.revision)
                rw = compact.expand(data["rewrite"], [cold, tmp_path / "dest.history"])
                assert "add-zero" not in rw["rules"] and rw["coverage"]["rate"] == 100


def test_semantic_seed_repair_survives_eviction(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore, encode
    import hashlib
    root = catalog({"A000001": [(i,i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(source, []))
    def request(cache):
        return review(reader, prompt, source, [], package, _native.guest_bytes(),
                      rules=["add-zero"], cache=cache)
    seed = tmp_path/"seed"
    opts = dict(fingerprint=lambda _: b"collision")
    with closing(TestedStore(seed, **opts)) as cache:
        original = request(cache)
        for identity, packed in cache.db.execute("SELECT identity,value FROM completed").fetchall():
            stage = json.loads(identity)[1]
            if stage not in ("comparison", "qualification"):
                continue
            row = json.loads(packed[32:])
            if stage == "comparison":
                row["numeric"] = -1
            else:
                row["checked_indices"][0] = "invalid"
            data = encode(row)
            cache.db.execute("UPDATE completed SET value=? WHERE identity=?",
                             (hashlib.sha256(identity+data).digest()+data, identity))
    before = seed.read_bytes()
    for entries in (10, 1, 0):
        with closing(TestedStore(tmp_path/"cache", seed=seed, entries=entries, **opts)) as cache:
            for attempt in range(3):
                result = request(cache)
                assert result["qualification"] == original["qualification"]
                assert result["rewrite"]["coverage"]["mode"] == (
                    "fresh" if entries == 10 and attempt == 0 else "reused")
            assert cache.stats["qualification.avoided_calls"] == (2 if entries == 10 else 3)*24
    assert seed.read_bytes() == before


def test_structural_fallback_replays_v4_without_granting_trust(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore
    from oeis_learn.workers import audit_job

    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(25)]})))
    prompt = json.loads(reader.prompt("A000001"))
    src = "(program (return (add $index (param.get p0))))"
    def evaluate(rules, value, **kwargs):
        job = dict(prompt=prompt, fit=dict(structure=src, assignment=[value]),
                   executable=json.loads(_native.frozen_package(src, [value])), rewrite_rules=rules)
        return audit_job(reader, job, **kwargs)[0]
    selected = []
    v4 = ["add-zero"]
    v5 = v4 + ["strict-cost"]
    path = tmp_path / "cache"
    with closing(TestedStore(path)) as cache:
        old = evaluate(v4, "0", cache=cache, selected=selected.append)
        assert old["rewrite"]["version"] == "typed-rewrite/v4"
        first = evaluate(v5, "0", cache=cache)
        assert first["rewrite"]["version"] == "typed-rewrite/v5"
        assert first["rewrite"]["coverage"]["mode"] == "fresh"
        assert first["rewrite"]["comparison"]["executed"] == 25
        assert first["qualification"] == old["qualification"]
        assert evaluate(v5, "1", cache=cache)["structure"] == src
    interrupted = selected[0]["rewrite"]
    restored = review(reader, prompt, src, ["0"], json.loads(_native.frozen_package(src, ["0"])),
                      _native.guest_bytes(), rules=v5, interrupted=interrupted)
    assert restored["rewrite"]["version"] == "typed-rewrite/v4"
    assert restored["structure"] == src and restored["rewrite"]["retry"]
    assert restored["qualification"]["eligible"]
    with closing(TestedStore(path)) as reopened:
        for rules, prior in [(v5, first), (v4, old)]:
            again = evaluate(rules, "0", cache=reopened)
            assert again["rewrite"]["coverage"]["mode"] == "reused"
            for k in ("trace", "slot_map", "comparison", "version"):
                assert again["rewrite"][k] == prior["rewrite"][k]

def test_v5_boundary_losses_restore_and_requalify_originals(catalog, tmp_path, structural_rules):
    from contextlib import closing
    from pathlib import Path
    from oeis_learn.tested import TestedStore
    from oeis_learn.workers import audit_job

    path = Path(__file__).parents[1] / "crates/oeis-core/tests/phase12-boundaries.jsonl"
    from assessment.structural_report import variants

    arms = variants([r for r in structural_rules if r not in _native.DEFAULT_REWRITE_RULES])
    cases = [w for w in map(json.loads, path.read_text().splitlines()) if w.get("trials")]
    assert len(cases) == 32 and sum("combined" in w["trials"] for w in cases) == 12
    readers = {}
    for w in cases:
        if w["audit_id"] not in readers:
            terms = [(i, i + 100) for i in range(24)] + [(int(w["index"]), 0)]
            root = catalog({w["entry"]: terms}, name=w["audit_id"])
            readers[w["audit_id"]] = _native.CatalogReader(str(root))
    for mode, batch in [("fresh", cases), ("reused", reversed(cases))]:
        with closing(TestedStore(tmp_path/"ledger", fingerprint=lambda _: b"collision")) as cache:
            for w in batch:
                original, binding = w["original"], w["assignment"]
                reader = readers[w["audit_id"]]
                job = dict(prompt=json.loads(reader.prompt(w["entry"])),
                           fit=dict(structure=original, assignment=binding),
                           executable=json.loads(_native.frozen_package(original, binding)),
                           rewrite_rules=arms[w["trials"][0]])
                job["executable"]["rules"] = w["limits"]
                row = audit_job(reader, job, cache=cache)[0]
                attempt = row["rewrite"]
                assert attempt["disposition"] == "rejected" and not attempt["retry"]
                assert attempt["coverage"]["mode"] == mode and attempt["coverage"]["rate"] == 100
                assert attempt["proposed"]["structure"] == w["proposal"]
                assert attempt["comparison"]["executed"] == 25
                assert attempt["comparison"]["first_difference"][0]["index"] == w["index"]
                assert (row["structure"], row["assignment"]) == (original, binding)
                baseline = review(reader, job["prompt"], original, binding, job["executable"],
                                  _native.guest_bytes(), rules=[])
                assert row["qualification"] == baseline["qualification"]
                assert row["qualification"]["executed"] < attempt["comparison"]["executed"]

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
    job = dict(prompt=json.loads(reader.prompt("A000001")), fit=dict(structure=source, assignment=[]))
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


def test_previous_withdrawal_keeps_exact_switches_on_restart(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.run import Run
    from oeis_learn.rewrite import withdrawal_rules

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    disabled = ["add-zero"]
    legacy = withdrawal_rules(disabled, legacy=True)
    assert len(legacy["rules"]) == 11 and len(withdrawal_rules(disabled)["rules"]) == 26
    with closing(Run(root, state, "cpu")) as run:
        run.withdrawal = legacy
        run.save()
    with closing(Run(root, state, "cpu")) as run:
        assert run.workers.rewrite_rules == legacy["rules"]
        assert run.settings_history[-1]["settings"]["rewrite_rules"] == legacy["rules"]
