"""Study 7 and 8 contracts. Exercise the controls before enabling the trial arms."""

import hashlib
import json
import math
import runpy
import sys
from pathlib import Path
from statistics import median

import pytest

from assessment import study


@pytest.fixture
def panel(tmp_path, catalog):
    from oeis_learn import _native

    ids = ["A000001", "A000002", "A000003"]
    root = catalog({aid: [(i, i + (aid == ids[-1] and i == 31)) for i in range(40)] for aid in ids})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt(ids[0]))
    structure = "(program (return $index))"
    rows = [dict(entry=ids[0], cursor=n, prompt=prompt, structure=structure, assignment=[],
                 executable=json.loads(_native.frozen_package(structure, [])),
                 hits=[[prompt["terms"], ids[1:]]], eligible=ids[1:], reserved_slots=2,
                 direct=[ids[0]], pending=[], opportunities=["admit", "cross_admit", "cross_admit"])
            for n in (41, 9)]
    path = tmp_path / "recipients.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path, root, rows


def test_panel_keeps_arrivals_and_opportunities_in_recorded_order(panel):
    path, _, rows = panel
    assert study.panel(path) == rows
    assert [row["cursor"] for row in rows] == [41, 9]
    original = study.digest(path)
    path.write_text("".join(json.dumps(row) + "\n" for row in reversed(rows)))
    assert study.digest(path) != original


def test_uncached_reference_accounts_for_every_recipient(panel):
    from assessment import recipient_study
    from oeis_learn import _native

    path, root, rows = panel
    reader = _native.CatalogReader(str(root))
    replay = recipient_study.prepare(reader, rows)
    control = recipient_study.control(reader, replay, _native.guest_bytes())
    assert [item["cursor"] for item in control] == [41]*3 + [9]*3
    assert [item["credit"] for item in control] == [True, True, False, False, False, False]
    assert control[2]["qualification"]["first_failure"]["index"] == "31"
    assert control[1]["qualification"]["possible_extension"]["index"] == "40"
    rows[0]["dispatch"] = [dict(order=i, worker=0) for i in (0, 2, 1)]
    with pytest.raises(ValueError, match="order"):
        recipient_study.prepare(reader, rows)
    rows[0].pop("dispatch")
    rows[0]["opportunities"].pop()
    with pytest.raises(ValueError, match="opportunit"):
        recipient_study.prepare(reader, rows)
    rows[0]["executable"]["wasm"][4] += 1
    with pytest.raises(ValueError, match="package"):
        recipient_study.prepare(reader, rows)


def observations():
    rows = []
    for repeat in range(3):
        arms = ["uncached", "shared"]
        if repeat % 2:
            arms.reverse()
        for arm in arms:
            shared = arm == "shared"
            rows.append(dict(arm=arm, repeat=repeat, inputs="fixed", outcomes="same", proposals=20,
                             completed=20, pending=0, seconds=8 if shared else 10, fanout=4, cap=8,
                             visible_hits=12, attempted=10, required=10, skipped={"pending": 2},
                             unique=30, duplicate=0 if shared else 10, hits=10 if shared else 0,
                             check_busy_s=2 if shared else 3, new_ids=2, direct_p95_ms=100,
                             failures=0, timeouts=0, peak_rss=100, save_pause_ms=10))
    return rows


def check_pairs(rows):
    """Independent checks on raw denominators and equivalence before any gain claim."""
    assert len(rows) == 6
    rates = {"uncached": [], "shared": []}
    for repeat in range(3):
        pair = rows[2*repeat:2*repeat+2]
        assert [r["arm"] for r in pair] == list(rates)[::(-1 if repeat % 2 else 1)]
        for r in pair:
            assert r["repeat"] == repeat
            for key in ("inputs", "outcomes", "proposals", "required", "skipped", "new_ids", "unique"):
                assert r[key] == rows[0][key]
            assert r["pending"] == 0 and r["completed"] == r["proposals"] > 0
            assert r["failures"] == r["timeouts"] == 0
            assert (r["fanout"], r["cap"]) == (4, 8)
            assert r["required"] == r["attempted"] == r["visible_hits"] - sum(r["skipped"].values())
            assert r["unique"] + r["duplicate"] + r["hits"] == sum(
                rows[0][k] for k in ("unique", "duplicate", "hits"))
            assert all(math.isfinite(r[k]) and r[k] > 0 for k in ("seconds", "check_busy_s"))
            rates[r["arm"]].append(r["completed"] / r["seconds"])

    def typical(arm, metric):
        return median(r[metric] for r in rows if r["arm"] == arm)

    guards = all(typical("shared", k) <= 1.05 * typical("uncached", k)
                 for k in ("direct_p95_ms", "save_pause_ms", "peak_rss"))
    less_work = typical("shared", "duplicate") < typical("uncached", "duplicate")
    return study.paired(rates["uncached"], rates["shared"], guards_ok=guards and less_work)


@pytest.mark.parametrize("key,value", [
    ("pending", 1), ("completed", 19), ("attempted", 9), ("inputs", "reordered"),
    ("outcomes", "different first failure"), ("new_ids", 3), ("repeat", 1),
    ("arm", "uncached"), ("hits", 11), ("seconds", float("nan")), ("check_busy_s", 0),
    ("timeouts", 1), ("failures", 1), ("cap", 9), ("fanout", 5)])
def test_contract_rejects_invalid_pairs(key, value):
    rows = observations()
    assert check_pairs(rows)["material"]
    rows[1][key] = value
    with pytest.raises(AssertionError):
        check_pairs(rows)
    from assessment.recipient_study import compare_pairs
    with pytest.raises(ValueError):
        compare_pairs(rows)


@pytest.mark.parametrize("metric", ["direct_p95_ms", "save_pause_ms", "peak_rss"])
def test_five_percent_regression_limit(metric):
    rows = observations()
    for row in rows:
        if row["arm"] == "shared":
            row[metric] *= 1.05
    assert check_pairs(rows)["material"]
    for row in rows:
        if row["arm"] == "shared":
            row[metric] += .01
    assert not check_pairs(rows)["material"]
    from assessment.recipient_study import compare_pairs
    assert not compare_pairs(rows)["material"]


def test_recipients_cli_replays_the_fixed_panel(panel, tmp_path, monkeypatch):
    from oeis_learn import _native

    path, catalog, rows = panel
    guest = tmp_path / "guest.wasm"
    guest.write_bytes(_native.guest_bytes())
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    monkeypatch.setattr(study, "inventory", lambda _: dict(publication={"catalog_revision": "pinned-fixture"}))
    monkeypatch.setattr(study, "GUEST", hashlib.sha256(guest.read_bytes()).hexdigest())
    output = tmp_path / "study"
    script = Path(__file__).resolve().parents[1] / "scripts/discovery-study.py"
    monkeypatch.setattr(sys, "argv", [str(script), "recipients", "--evidence", str(evidence),
                                    "--panel", str(path), "--catalog", str(catalog),
                                    "--guest", str(guest), "--output", str(output)])
    before = study.digest(path)
    main = runpy.run_path(str(script))["main"]
    main()
    result = json.loads((output / "result.json").read_text())
    assert result["study"] == "recipients" and result["seed"] == 4052
    assert result["panel"] == rows and before == study.digest(path)
    assert len((output / "control.jsonl").read_text().splitlines()) == 6
    assert result["decision"] in ("keep", "change", "defer", "open")
    assert result["reason"] and not result["differences"]
    for row in result["trials"]:
        assert row["unique"] == 40
        assert row["hits"] == (0 if row["arm"] == "uncached" else 184)
        assert row["inputs"] == before
        assert row["attempted"] == 4 and row["new_ids"] == 1
        assert row["recipients_per_busy_second"] == pytest.approx(row["attempted"]/row["check_busy_s"])
        assert row["new_ids_per_busy_second"] == pytest.approx(row["new_ids"]/row["check_busy_s"])
    if result["decision"] == "change":
        assert check_pairs(result["trials"])["material"]
    else:
        check_pairs(result["trials"])


def test_allocation_trigger_needs_different_winners_and_consecutive_congestion():
    from assessment import recipient_study
    trigger = recipient_study.allocation_trigger
    windows = [dict(seconds=60, pool="check", busy=.91, p95_wait_ms=11, median_service_ms=10,
                    queue_start=i, queue_end=i+1) for i in range(3)]
    winners = {"solver-heavy": (2, 16, 12), "check-heavy": (2, 12, 16), "mixed": (2, 16, 12)}
    assert trigger(winners, windows)
    assert not trigger(dict.fromkeys(winners, (2, 16, 12)), windows)
    assert not trigger(winners, windows[:2])
    for changed in (dict(seconds=59), dict(busy=.90), dict(p95_wait_ms=10),
                    dict(queue_end=1), dict(pool="solver")):
        assert not trigger(winners, [windows[0], dict(windows[1], **changed), windows[2]])


def test_poor_overlap_only_groups_already_eligible_siblings(panel, tmp_path):
    from assessment.recipient_study import recipients, grouped_workers, prepare
    from oeis_learn import _native

    path, root, rows = panel
    row = rows[0]
    row.update(arrival=0, dispatch=[dict(order=i, worker=i, ordinary_waiting=False) for i in range(3)])
    reader = _native.CatalogReader(str(root))
    assert grouped_workers(prepare(reader, [row])) == [0, 1, 1]
    row["dispatch"][2]["ordinary_waiting"] = True
    assert grouped_workers(prepare(reader, [row])) == [0, 1, 2]
    row["dispatch"][2]["ordinary_waiting"] = False
    path.write_text(json.dumps(row) + "\n")
    out = tmp_path / "reports"
    out.mkdir()
    result = recipients(reader, reader.revision, path, _native.guest_bytes(), out, root)
    assert result["grouping"]["triggered"]
    assert len(result["grouping"]["trials"]) == 6
    assert result["grouping"]["comparison"]["guards"]["less_work"]
    assert not result["differences"]


def test_split_pairs_require_three_workloads_and_matching_outcomes():
    from assessment import recipient_study as workers
    settings = workers.worker_settings(3)
    pairs = []
    for repeat, split in workers.order(workers.SPLITS):
        if repeat == len(pairs):
            pairs.append(dict(repeat=repeat + 1, arms=[]))
        streams = []
        for name, solver in workers.MIXES.items():
            row = dict(observations()[0], split=list(split), workload=name, proposals=8, completed=8,
                       pools={lane: dict(pending=0, failures={}) for lane in ("fast", "solver", "check")},
                       windows=[], solver_proposals=solver, seconds=10 if split == workers.SPLITS[0] else 8)
            streams.append(row)
        pairs[-1]["arms"].append(dict(settings=settings, streams=streams, startup_s=.1, pending=0, submitted=24))
    result = workers.compare_splits(pairs, settings)
    assert set(result["winners"].values()) == {"2/12/16"}
    pairs[1]["arms"][1]["restored"] = dict(grounded=1)
    with pytest.raises(ValueError, match="unmatched"):
        workers.compare_splits(pairs, settings)
    del pairs[1]["arms"][1]["restored"]
    pairs[1]["arms"][1]["streams"][0]["outcomes"] = "different"
    with pytest.raises(ValueError, match="unmatched"):
        workers.compare_splits(pairs, settings)
    pairs[1]["arms"][1]["streams"].pop()
    with pytest.raises(ValueError, match="workload"):
        workers.compare_splits(pairs, settings)


def test_allocation_simulation_charges_idle_startup_and_refuses_saturation():
    from assessment import recipient_study as workers

    winners = {"solver-heavy": "2/16/12", "mixed": None, "check-heavy": "2/12/16"}
    windows = []
    for i in range(16):
        for lane in ("fast", "solver", "check"):
            busy = lane == "check"
            windows.append(dict(pool=lane, seconds=60, window=i, busy=.98 if busy else .20,
                                busy_worker_s=705 if busy else 12, arrivals=160 if busy else 80,
                                completed=100, queue_start=i if busy else 0, queue_end=i+1 if busy else 0,
                                p95_wait_ms=20, median_service_ms=10))
    report = dict(winners=winners, trials={"mixed": [dict(windows=windows, startup_s=2)]})
    result = workers.allocation_study(report)
    assert result["triggered"]
    simulation, = result["simulations"]
    run = simulation["increase"]
    assert run["startup_worker_s"] >= 8 and run["idle_worker_s"] > 0
    assert not run["beats_fixed"] and run["saturated"]
    assert [step["after_window"] for step in run["changes"]] == [3, 6, 9, 12]
    assert [step["split"] for step in run["changes"]] == [[2, 12, n] for n in range(13, 17)]
    assert "scale_down" not in simulation  # no idle time on any enlarged pool
    for item in windows[27:]:
        if item["pool"] == "check":
            item.update(busy=.1, busy_worker_s=1, arrivals=5, queue_start=0, queue_end=0)
    result = workers.allocation_study(report)
    assert any(step["delta"] == -1 for step in result["simulations"][0]["scale_down"]["changes"])
    report["winners"] = dict.fromkeys(winners, "2/16/12")
    assert not workers.allocation_study(report)["simulations"]


def test_allocation_never_stitches_separate_runs_or_skips_a_window():
    from assessment import recipient_study as workers

    winners = {"solver-heavy": "2/16/12", "mixed": "2/12/16"}
    windows = [dict(seconds=60, pool="solver", busy=.99, p95_wait_ms=11, median_service_ms=1,
                    queue_start=i, queue_end=i+1, window=i) for i in range(3)]
    assert not workers.allocation_trigger(winners, [*windows[:2], dict(windows[2], window=4)])
    assert not workers.allocation_trigger(winners, [*windows[:2], dict(windows[2], repeat=1)])
    assert not workers.allocation_trigger(winners, [*windows[:2], dict(windows[2], p95_wait_ms=None)])


def test_stateful_receipts_never_compare_string_and_numeric_cursors():
    from assessment.recipient_study import completion_key
    replies = [("stateful", dict(cursor="A000021", audit_id="a"), True, None),
               ("visible", dict(cursor=10), {}, None),
               ("stateful", dict(cursor="A000020", audit_id="b"), True, None),
               ("fast", dict(cursor=2), {}, None)]
    for order in (replies, reversed(replies)):
        assert [row[1]["cursor"] for row in sorted(order, key=completion_key)] == [
            2, 10, "A000020", "A000021"]


def test_learner_probe_during_proposals_matches_after_reopen(tmp_path, catalog, monkeypatch):
    from contextlib import closing
    from oeis_learn.run import Run
    from assessment.recipient_study import worker_stream, worker_settings
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")
    root = catalog({"A000001": [(i, i) for i in range(26)]})
    loop = ("(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (int 1)))) (return (get $b)))")
    rows = []
    for split in (1,2):
        state = tmp_path/str(split)
        with closing(Run(root, state, "cpu", seed=11, solver_workers=split, check_workers=3-split)) as run:
            prompt, = run.page()
            plain = "(program (return $index))"
            from oeis_learn import _native
            from oeis_learn.rewrite import review
            for program in (plain, loop):
                package = json.loads(_native.frozen_package(program, []))
                run.verified(review(run.reader, prompt, program, [], package, _native.guest_bytes(), rules=[]))
            assert len(run.archive.examples["A000001"]) == 2
            row = worker_stream(run, "probe", [(prompt,plain,None)]*2, worker_settings(1), lambda: None)
            assert row["stateful_probes"] == 1 and row["completed"] == 2
            run.save()
            rows.append((row["outcomes"], run.learning_rng.getstate(), run.writer.version))
        with closing(Run(root, state, "cpu", inspect_only=True)) as run:
            assert run.learning_rng.getstate() == rows[-1][1] and run.writer.version == rows[-1][-1]
    assert rows[0] == rows[1]


def test_workstation_proposals_preserve_slopes_and_support_writer_targets(catalog, monkeypatch):
    from types import SimpleNamespace
    from assessment import recipient_study as workers
    from assessment.rewrite_validation import ALL_RULES
    from oeis_learn import _native

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(24)]})
    archive = SimpleNamespace(entry_ids=[entry], examples={entry: ["(program (return $index))"]})
    run = SimpleNamespace(archive=archive, reader=_native.CatalogReader(str(root)))
    settings = workers.worker_settings(240)
    streams = workers.frozen_streams(run, settings)
    assert sum(map(len, streams.values())) == 1440
    distinct = {}
    for name, jobs in streams.items():
        for i, (prompt, source, subset) in enumerate(jobs):
            if i % 8 < workers.MIXES[name]:
                assert subset == [i % len(prompt["terms"])]
                assert distinct.setdefault(i, source) == source
            else:
                assert subset is None
    assert len(distinct) == 420
    for i, source in distinct.items():
        # A zero residual exposes the slope after the nonlinear term disappears.
        result = json.loads(_native.normalize(source, ALL_RULES["rules"], ["0", "1"]))
        _native.tokens(result["structure"])
        ground = _native.validate_assignment(source, ["0", "1"])
        values = json.loads(_native.execute(ground, ["-1", "1"]))
        assert [int(v["value"]) for v in values] == [-(i + 2), i + 2]

    # The canary must catch malformed candidates even without a matching recipient.
    monkeypatch.setattr(workers, "worker_coefficient", lambda _: "(int 2)")
    with pytest.raises(ValueError, match="nonstructural literal"):
        workers.frozen_streams(run, settings)


def test_restored_fits_are_independent_of_arrival_and_solver_capacity(tmp_path, catalog, monkeypatch):
    from contextlib import closing
    from assessment.recipient_study import prepare_workers
    from oeis_learn import run as engine

    # Three inconsistent fits generate fast retries. If those are requeued
    # before both solver fits, the second hits the combined cap with just
    # one solver job queued and is skipped only on the one-solver split.
    monkeypatch.setattr(engine, "FIT_BACKLOG_LIMIT", 4)
    root = catalog({f"A{i:06d}": [(j, j) for j in range(24)] for i in range(1, 5)})
    retry = "(program (return (add (param.get p0) (add $index $index))))"
    solve = "(program (return (add (mul (param.get p0) (param.get p1)) $index)))"
    results = []
    for split in (1, 2):
        with closing(engine.Run(root, tmp_path / str(split), "cpu", seed=73, solver_workers=split,
                                check_workers=3-split, cross_target_matching=True)) as run:
            prompt = run.page()[0]
            for _ in range(3):
                run.submit(prompt, retry)
            run.submit(prompt, solve, [0])
            run.submit(prompt, solve, [1], fast_only=True)
            verified = run.workers.on_verified
            if split == 2:
                run.workers.queues["fast"].reverse()
            restored = prepare_workers(run)
            assert run.workers.on_verified == verified and run.workers.depth() == 0
            assert run.solver_capacity_skips == 0 and restored["pending"] == 5
            assert restored["outcomes"]["matching"]["exact_hits"] >= 6
            results.append((restored, run.archive.entry_ids))
    assert results[0] == results[1]


def test_worker_difference_reports_the_first_divergent_wave():
    from assessment.recipient_study import worker_difference
    left = dict(observations()[0], workload="mixed", waves=[dict(start=0), dict(start=96, cursor=30)])
    right = dict(left, outcomes="different", waves=[dict(start=0), dict(start=96, cursor=32)])
    changes = worker_difference(dict(streams=[left]), dict(streams=[right]))
    assert changes == {"mixed": {"outcomes": [left["outcomes"], "different"],
                                 "first_wave": {"start": 96, "fields": {"cursor": [30, 32]}}}}
