from copy import deepcopy

from assessment.trial_metrics import contention
from assessment.trial_workstation import schedule


def brackets(ns):
    return [
        dict(
            panel=p,
            order=order,
            i=i,
            idle=[100, 100],
            copy=ns,
            compute=100,
            pressure=[100, 100],
            issue=[50] * 4,
        )
        for p in ("full", "sparse", "inputs", "update")
        for order in (0, 1)
        for i in range(3)
    ]


def test_pressure_requires_both_orders_and_achieved_load():
    rows = brackets(106)
    assert contention(rows)["allocate"]
    assert not contention(brackets(105))["allocate"]
    for change in (dict(copy=105), dict(idle=[90, 120]), dict(pressure=[0, 0])):
        altered = deepcopy(rows)
        for row in altered:
            if row["order"] == 0:
                row.update(change)
        assert not contention(altered)["allocate"]
    assert not contention(rows[:-1])["allocate"]


def test_arms_known_in_advance_without_collection_deadlines():
    plan = schedule("screen")
    assert {"K", "B", "KB", "allocation"} <= plan["contrasts"].keys()
    assert plan["contrasts"]["allocation"]["conditional"]
    assert len(plan["orders"]) == 3 and plan["limit"] == 30
    assert not set(plan) & {
        "wall",
        "overhead",
        "arm_seconds",
        "panel_seconds",
        "build_seconds",
        "reserve_bytes",
        "copy_rate",
        "attempts",
        "replacements",
    }


def test_private_pipeline_on_real_cpu_children(trial_source, tmp_path, monkeypatch):
    import torch

    from assessment.trial_device import Work, block, mixed
    from assessment.trial_replay import capture
    from assessment.trial_review import check_attempts, check_metrics
    from assessment.trial_workstation import schedule

    plan = dict(schedule("screen"), capture_pages=4, split=[1, 1, 1], waves=[12, 20])
    source = trial_source
    cases = tmp_path / "cases.json"
    # A slow first release used to exhaust the capture loop after 10,000 polls.
    from oeis_learn.run import Run

    batch = Run.batch
    polls = 0

    def delayed(run):
        nonlocal polls
        polls += 1
        if polls > 10000:
            return batch(run)

    with monkeypatch.context() as patch:
        patch.setattr(Run, "batch", delayed)
        result = capture(source.catalog, source.clone("opening"), "cpu", cases, plan)
    assert polls > 10000 and all(r[2] > 0 for r in result["metrics"]["regions"])
    check_metrics(dict(result, name="capture"), plan)
    assert result["work"] >= 32
    replay = []
    for name in ("R", "B"):
        row = mixed(source.catalog, source.clone(name), torch.device("cpu"), cases, name, plan)
        check_metrics(dict(row, build=name, name=name), plan)
        check_attempts(row["metrics"], result["metrics"], plan)
        assert row["metrics"]["errors"] == 0 and row["metrics"]["pending"] == 0
        assert row["metrics"]["off_match"] and row["metrics"]["hooks"]
        replay.append(row["signature"])
    assert replay[0] == replay[1]
    work = Work(source.state, cases, torch.device("cpu"))
    for panel in ("inputs", "full", "sparse", "update"):
        ns, issue, units = block(work, panel, 1)
        assert ns >= issue > 0 and units > 0


def simulated_builds(plan):
    from assessment.trial_builds import expected_flags
    from assessment.trial_records import digest

    images = {k: f"{i:064x}" for i, k in enumerate(plan["builds"])}
    records = {
        name: dict(
            commit=rev,
            binary=digest(["native", name]),
            runtime=dict(image=images[name], package=digest(["wheel", name])),
            dependencies=dict.fromkeys(("libraries", "guest", "policy", "z3"), "d" * 64),
            device="c" * 64,
            flags=expected_flags(plan, name),
            solver=dict(name="z3", version="5.4.1.0", seconds=plan["limit"], work=1_000_000),
            writer="reference",
            controller="f" * 40,
            reader=plan["reader"],
        )
        for name, rev in plan["builds"].items()
    }
    return dict(images, controller=plan["reader"], host="b" * 64, probe=digest(records), records=records)


def simulated(arm, plan, pressure_ns):
    from assessment.trial_metrics import FRAMES, PARITY
    from assessment.trial_records import digest
    from assessment.trial_workstation import ROUTES

    build = {"allocation": "R", "allocationKB": "KB"}.get(arm["build"], arm["build"])
    row = dict(
        ns=10000,
        work=1,
        signature="d" * 64,
        identity=dict(
            opening="a" * 64,
            history="b" * 64,
            runtime=plan["builds"][build],
            device="hip",
            index=0,
            build=digest(simulated_builds(plan)["records"][build]),
        ),
    )
    n = sum(plan["waves"])
    counts = dict.fromkeys(ROUTES, 0)
    counts["fast"] = n
    if arm["name"] == "capture":
        warm = dict(counts, fast=plan["warm_jobs"])
        total = n + plan["warm_jobs"]
        row.update(
            work=total,
            metrics=dict(
                routes=dict(counts, fast=total),
                pages=plan["capture_pages"],
                skips=0,
                retries=0,
                assignments=0,
                requests=total,
                probes=0,
                split=plan["split"],
                device="hip",
                regions=[[x, x + 2560, total // 2] for x in plan["positions"]],
                opening="a" * 64,
                identities=dict(mixed=[], suffix=[]),
                coverage=dict(mixed=counts, warm=warm, suffix=dict.fromkeys(ROUTES, 0)),
            ),
        )
    elif arm["name"] == "pressure":
        row.update(
            brackets=[
                dict(
                    r,
                    clocks=[{}] * 4,
                    units={"inputs": 4096, "update": 128, "full": 1024, "sparse": 32}[r["panel"]],
                )
                for r in brackets(pressure_ns)
            ],
            work=24,
            ns=100000,
        )
    else:
        row.update(
            work=n,
            metrics=dict(
                split=plan["alternate" if arm["build"].startswith("allocation") else "split"],
                replacements=0,
                cpu_ns=200,
                coordination=dict(owner_ns=70, relay_ns=30),
                passes={
                    k: dict(work=n, errors=0, replacements=0, pending=0) for k in ("off", "diagnostic")
                },
                components=dict(inputs=[101, 99, 1024], update=[102, 98, 128]),
                errors=0,
                pending=0,
                routes={k: [v, 1, 2, 3, 5] if v else [0] * 5 for k, v in counts.items()},
                waves=[[i, 10, 0, 4 if j % 2 else 256, i, [0] * 6] for j, i in enumerate(plan["waves"])],
                deferrals=dict.fromkeys(ROUTES, 0),
                off_ns=999,
                off_work=n,
                tokens=sum(4 if j % 2 else 256 for j in range(len(plan["waves"]))),
                updates=len(plan["waves"]),
                off_match=True,
                hooks=True,
                handoffs={
                    "fast." + k: [n, 1, 2, 3, 5]
                    for k in ("wait_ns", "queue_ns", "native_ns", "ready_refill_ns")
                },
                parity=dict.fromkeys(PARITY, "c" * 64),
                frames=dict.fromkeys(FRAMES, n * 4),
                resources=dict(
                    samples=[[30, 20, 10] for _ in range(1 + len(plan["waves"]))],
                    input_bytes=20,
                    synchronization_ns={"inputs": 2, "update": 4},
                    traffic=None,
                    tpu=None,
                ),
                checks=[],
                audits={
                    k: dict(
                        signature="a" * 64,
                        errors=0,
                        samples={},
                        overlap=[],
                        service_ns=dict(admit=0, cross_admit=0),
                        checks=[],
                        oracle_ns=[0] * 3,
                        costs={},
                    )
                    for k in plan["audit_loads"]
                },
            ),
        )
    if "brackets" in row:
        row["signature"] = digest(row["brackets"])
    return row


def test_reconstruct_both_closed_schedules(tmp_path):
    from assessment.trial_review import read, write_archive
    from assessment.trial_workstation import execute

    plan = schedule("screen")
    builds = simulated_builds(plan)
    for ns, count in [(105, 26), (106, 38)]:
        root = tmp_path / str(ns)
        rows = execute(root, plan, "a" * 64, lambda arm, path: simulated(arm, plan, ns))
        assert len(rows) == count
        write_archive(root, plan, rows, True, "a" * 64, builds=builds)
        report = read(root / "review.zip")
        assert report["complete"] and not report["adopt"]
        assert (report["comparisons"]["allocation"]["status"] == "skipped") == (ns == 105)


def test_audit_stress_keeps_route_order_and_does_not_reuse_reservations():
    from assessment.trial_device import audit_batches

    jobs = [
        (
            stage,
            dict(
                cursor=i, prompt={"entry": str(i % 2)}, reserved=(stage == "cross_admit" and i % 2 == 1)
            ),
        )
        for i in range(20)
        for stage in ("admit", "cross_admit")
    ]
    for width in (1, 8):
        groups = list(audit_batches(jobs, 17, width))
        assert all(len(group) <= 2 * width for group in groups)
        for group in groups:
            reserved = [job["prompt"]["entry"] for stage, job in group if job["reserved"]]
            assert len(set(reserved)) == len(reserved) <= 2
            assert sum(stage == "cross_admit" and not job["reserved"] for stage, job in group) <= 6
        for stage in ("admit", "cross_admit"):
            assert [j["cursor"] for group in groups for s, j in group if s == stage] == list(range(17))
    assert not list(audit_batches([], 17, 8))


def test_audit_guard_blocks_mismatched_work_and_missing_tails(tmp_path):
    from assessment.trial_review import reduce_rows
    from assessment.trial_workstation import execute

    plan = schedule("screen")
    rows = execute(tmp_path, plan, "a" * 64, lambda a, p: simulated(a, plan, 105))
    for row in rows:
        if row["role"] == "c":
            row["ns"] = 500
            row["metrics"]["off_ns"] = 500
    summary = reduce_rows(plan, rows, True)
    assert summary["comparisons"]["K"]["tails"]["sparse.admit.arrival_ns_p99"] == "uncertain"
    next(r for r in rows if r["name"] == "K-1-c")["metrics"]["audits"]["burst"]["signature"] = "b" * 64
    assert reduce_rows(plan, rows, True)["comparisons"]["K"]["status"] == "rejected"


def test_admission_wave_respects_earlier_active_recipients():
    from types import SimpleNamespace

    from assessment.trial_device import blocked

    pool = SimpleNamespace(reserved_recipients={"A"}, depth=lambda *stage: 7)
    assert blocked(pool, "cross_admit", dict(reserved=True, prompt=dict(entry="A")))
    assert not blocked(pool, "cross_admit", dict(reserved=True, prompt=dict(entry="B")))
    assert blocked(pool, "cross_admit", {})
    assert not blocked(pool, "admit", {})
    pool.reserved_recipients.add("B")
    assert blocked(pool, "cross_admit", dict(reserved=True, prompt=dict(entry="C")))
    assert not blocked(pool, "cross_admit", {})


def test_draws_follow_joint_version_and_reset(trial_source, tmp_path, monkeypatch):
    import torch

    from assessment import trial_device
    from assessment.replay_sampler import observed_case
    from assessment.trial_replay import capture
    from oeis_learn.encoder import features

    cases = tmp_path / "cases"
    capture(
        trial_source.catalog,
        trial_source.clone("draw"),
        "cpu",
        cases,
        dict(schedule("screen"), capture_pages=2, split=[1, 1, 1]),
    )
    work = trial_device.Work(trial_source.state, cases, torch.device("cpu"))
    versions = []

    def checked(writer, case, backend):
        prompts = work.prompts[: len(case["budgets"])]
        with torch.no_grad():
            fresh = work.learner.encoder(features(prompts, "cpu"))
        torch.testing.assert_close((case["memory"], case["padding"]), fresh, rtol=0, atol=0)
        control = dict(case, memory=fresh[0], padding=fresh[1])
        expected, trace = observed_case(writer, control, backend)
        actual, steps = observed_case(writer, case, backend)
        assert expected == actual and steps and not actual["error"]
        for a, b in zip(steps, trace, strict=True):
            assert a["version"] == b["version"] == writer.version
            assert torch.equal(a["probabilities"], b["probabilities"])
        versions.append(writer.version)
        return actual

    monkeypatch.setattr(trial_device, "sample_case", checked)
    initial = work.step("full")
    for name in ["sparse", "full"]:
        work.step("update")
        work.step(name)
    work.reset()
    assert work.step("full") == initial
    assert [x - versions[0] for x in versions] == [0, 1, 2, 0]


def test_guest_checks_actual_device_and_split(monkeypatch):
    from types import SimpleNamespace

    import pytest
    import torch

    from assessment import trial_device as guest
    from assessment.trial_replay import check_run

    selected = []
    monkeypatch.setattr(
        guest, "capture", lambda a, b, selector, *args, **kwargs: selected.append(selector)
    )
    guest.collect("capture", "R", "renderD128", schedule("screen"), {})
    assert selected == ["hip"]
    slot = SimpleNamespace(lane="fast", process=SimpleNamespace(is_alive=lambda: True))
    run = SimpleNamespace(device=torch.device("cpu"), workers=SimpleNamespace(slots=[slot]))
    with pytest.raises(ValueError, match="device"):
        check_run(run, {}, "hip", [1, 0, 0])
    with pytest.raises(ValueError, match="allocation"):
        check_run(run, {}, "cpu", [1, 1, 1])


def test_mixed_and_component_claims_and_unverified_source(tmp_path):
    from assessment.trial_review import reduce_rows
    from assessment.trial_workstation import execute

    plan = schedule("screen")
    rows = execute(tmp_path, plan, "a" * 64, lambda arm, path: simulated(arm, plan, 105))
    for row in rows:
        if row["role"] == "c":
            row.update(ns=6000)
            m = row["metrics"]
            m.update(off_ns=600, cpu_ns=100)
            m["components"]["inputs"] = [50, 48, 1024]
    results = reduce_rows(plan, rows, True)["comparisons"]
    assert results["inputs"]["status"] != "supported"
    assert results["inputs"]["components"]["update"]["status"] == "rejected"
    assert results["B"]["preflight"] and results["B"]["status"] != "supported"
    assert "'status': 'supported'" not in str(reduce_rows(plan, rows, False)["comparisons"])
    for row in rows:
        if row["name"] == "inputs-1-c":
            row["metrics"]["parity"]["moments"] = "a" * 64
    assert reduce_rows(plan, rows, True)["comparisons"]["inputs"]["status"] == "rejected"


def test_bound_pairs_allow_valid_reuse_only():
    import pytest

    from assessment.trial_review import comparable, verify_checks

    expected = [[0, "admit", "b" * 64], [1, "cross_admit", "c" * 64]]
    rows = [[i, s, "fresh", "agreement", 20, 20, False, "a" * 64, token] for i, s, token in expected]
    verify_checks(rows, expected)
    hits = deepcopy(rows)
    for r in hits:
        r[2] = "reused"
    verify_checks(hits, expected)
    assert comparable(hits) == comparable(rows)
    for bad in (rows[:1], rows * 2):
        with pytest.raises(ValueError):
            verify_checks(bad, expected)
    hits[1][5] = 19
    with pytest.raises(ValueError):
        verify_checks(hits, expected)


def test_fixed_solver_history_keeps_cross_route_live():
    from collections import Counter

    from assessment.trial_device import release_wave

    class Pool:
        active = []
        batches = []

        def depth(self, *stages):
            assert set(stages) == {"solver", "stateful"}
            return len(self.active)

        def submit(self, stage, job):
            if stage in ("solver", "stateful"):
                self.active.append((stage, job["_trial"]))

        def dispatch(self):
            if self.active:
                self.batches.append(self.active.copy())

    pool = Pool()
    submitted = []

    def submit(stage, job):
        submitted.append(job["_trial"])
        pool.submit(stage, job)

    def drain():
        pool.active.clear()

    rows = [("solver", dict(cursor=0))] * 10 + [
        ("stateful", dict(cursor=1)),
        ("visible", dict(cursor=2)),
    ]
    release_wave(pool, rows, 0, 1, submit, drain, Counter())
    assert pool.batches == [
        [("solver", i) for i in range(8)],
        [("solver", 8), ("solver", 9)],
        [("stateful", 10)],
    ]
    assert sorted(submitted) == list(range(12)) and pool.active


def test_guest_entrypoint_proves_runtime_and_refuses_cpu(monkeypatch, tmp_path):
    import json
    import sys
    from pathlib import Path

    import pytest

    from assessment import trial_builds, trial_device as g
    from assessment.trial_records import digest
    from oeis_learn import _native

    plan = schedule("screen")
    monkeypatch.setattr(sys, "argv", ["trial", "capture", "R", "renderD128"])
    monkeypatch.setattr(g, "Path", lambda v: tmp_path / Path(v).name)
    monkeypatch.setattr(_native, "build_revision", lambda: plan["builds"]["R"])
    monkeypatch.setattr(g.torch.version, "hip", "fixture")
    monkeypatch.setattr(g.torch.cuda, "device_count", lambda: 1)
    monkeypatch.setattr(g.torch.cuda, "current_device", lambda: 0)
    monkeypatch.setattr(g.torch.cuda, "is_available", lambda: False)
    with pytest.raises(ValueError, match="runtime"):
        g.main()
    monkeypatch.setattr(g.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(g, "opening", lambda path: "opening")
    record = simulated_builds(plan)["records"]["R"]
    actual = {k: v for k, v in record.items() if k not in ("flags", "reader", "controller")}
    monkeypatch.setattr(trial_builds, "installed", lambda: actual)
    proof = dict(opening=digest("opening"), history="d" * 64, controller=plan["reader"], record=record)
    (tmp_path / "opening.json").write_text(json.dumps(proof))
    calls = []

    def capture(catalog, state, device, out, plan, *, verified):
        assert verified == "opening"
        calls.append(device)
        return {}

    monkeypatch.setattr(g, "capture", capture)
    g.main()
    identity = json.loads((tmp_path / "measurement.json").read_bytes())["identity"]
    assert calls == ["hip"] and identity["runtime"] == plan["builds"]["R"]
    assert identity["build"] == digest(record)
    actual["binary"] = "9" * 64
    with pytest.raises(ValueError, match="installed"):
        g.main()
    assert calls == ["hip"]
    monkeypatch.setattr(_native, "build_revision", lambda: plan["builds"]["B"])
    with pytest.raises(ValueError, match="runtime"):
        g.main()
    assert len(calls) == 1


def test_bundle_factors_do_not_attribute_the_prompt_fix_to_one_optimization():
    plan = schedule("screen")
    from assessment.trial_workstation import arm_count

    # The live equal and aliasing cache cases run through both encode and
    # inputs in test_learning.test_prompt_identity_survives_batch_update_and_restore.
    assert [arm_count(plan, allocation=b) for b in (False, True)] == [26, 38]
    assert plan["factors"]["R"] == []
    for name in ("K", "B", "KB", "inputs"):
        assert {"visible_prompt_key", "worker_recovery"} <= set(plan["factors"][name])
    assert set(plan["factors"]["inputs"]) - set(plan["factors"]["KB"]) == {"feature_inputs"}


def test_worker_cpu_excludes_model_and_frames_exclude_warmup():
    from collections import Counter
    from assessment.trial_device import frame_delta
    from assessment.trial_review import coordination_ns

    before = Counter({"admit.reply_frames": 10, "solver.request_frames": 30})
    measured = Counter({"admit.reply_frames": 11, "solver.request_frames": 33})
    for warm in (Counter(), Counter({"solver.request_frames": 90, "fast.reply_frames": 13})):
        delta = frame_delta(before + warm, measured + warm)
        assert delta["reply_frames"] == 1 and delta["request_frames"] == 3
    m = dict(cpu_ns=200, coordination=dict(owner_ns=40, relay_ns=60))
    assert coordination_ns(m) == coordination_ns(dict(m, cpu_ns=999)) == 100
    m["coordination"]["owner_ns"] += 10
    assert coordination_ns(m) == 110
    m["coordination"]["relay_ns"] = None
    assert coordination_ns(m) is None


def test_secondary_passes_reject_replacements(tmp_path):
    from assessment.trial_records import measured_status

    plan = schedule("screen")
    arm = dict(name="B-0-c", build="B", role="c")
    row = dict(simulated(arm, plan, 105), **arm, status="ok")
    assert measured_status(row) == "ok"
    for load in ("off", "diagnostic"):
        for key in ("errors", "pending", "replacements"):
            changed = deepcopy(row)
            changed["metrics"]["passes"][load][key] += 1
            assert measured_status(changed) == "guard"


def measured_screen(tmp_path, costs=None, *, allocation=False):
    """A feasible, fully covered fixed-work control with measured simpler alternatives."""
    from assessment.trial_workstation import ROUTES, execute

    plan = schedule("screen")
    prices = dict(R=100, K=95, B=94, KB=90, inputs=85, allocation=92, allocationKB=81)
    prices.update(costs or {})
    n, warm, suffix = sum(plan["waves"]), plan["warm_jobs"], plan["audit_count"]
    mixed = dict.fromkeys(ROUTES, 120)
    mixed["fast"] = n - 5 * 120
    extra = dict(dict.fromkeys(ROUTES, 0), admit=suffix, cross_admit=suffix)
    total = n + warm + 2 * suffix

    def identities(start, length):
        return [
            [i, "cross_admit" if i % 2 else "admit", f"{i:064x}"]
            for i in range(start, start + 2 * length)
        ]

    ids = dict(mixed=identities(0, 120), suffix=identities(n + warm, suffix))

    def proofs(part):
        return [
            [i, stage, "fresh", "agreement", 20, 20, False, "e" * 64, h] for i, stage, h in ids[part]
        ]

    def measure(arm, path):
        data = simulated(arm, plan, 106 if allocation else 105)
        if arm["name"] == "pressure":
            return data
        m = data["metrics"]
        if arm["name"] == "capture":
            data["work"] = total
            routes = {s: mixed[s] + extra[s] + (warm if s == "fast" else 0) for s in ROUTES}
            m.update(
                identities=ids,
                routes=routes,
                requests=routes["fast"],
                probes=routes["stateful"],
                assignments=routes["solver"],
                regions=[[p, p + 2560, total // 2] for p in plan["positions"]],
            )
            m["coverage"].update(mixed=mixed, suffix=extra)
            return data
        price = prices[arm["build"]]
        data["ns"] = m["off_ns"] = price * 1_000_000
        m.update(
            checks=proofs("mixed"),
            cpu_ns=200_000_000,
            coordination=dict(owner_ns=price * 1000, relay_ns=price * 500),
            routes={s: [k, 500, 800, 900, 1000] for s, k in mixed.items()},
            handoffs={
                s + "." + k: [c, 1, 2, 3, 5]
                for s, c in mixed.items()
                for k in ("native_ns", "wait_ns", "queue_ns", "ready_refill_ns")
            },
        )
        m["components"]["update"] = [price, price - 4, 128]
        for load, width in plan["audit_loads"].items():
            audit = m["audits"][load]
            audit["checks"] = proofs("suffix")
            audit["overlap"] = [
                dict(
                    direct=width,
                    cross=width,
                    carried=int(width > 1 and i > 0),
                    reserved=min(width, 2),
                    general=max(0, width - 2),
                    overlap=width,
                    wait=[5, 5],
                    deferred=[0, 0],
                    bypass=[0, 0],
                )
                for i in range(suffix // width)
            ]
            for stage in ("admit", "cross_admit"):
                audit["service_ns"][stage] = suffix * price
                for label in ("wait_ns", "native_ns", "arrival_ns", "ready_refill_ns"):
                    quantiles = (
                        [price] * 4
                        if label == "native_ns"
                        else [200] * 4
                        if label == "arrival_ns"
                        else [5] * 4
                    )
                    audit["samples"][stage + "." + label] = [suffix, *quantiles]
        return data

    return plan, execute(tmp_path, plan, "b" * 64, measure)
