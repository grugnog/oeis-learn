from copy import deepcopy

from assessment.trial_metrics import contention
from assessment.trial_workstation import budget, schedule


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


def test_arms_and_limits_known_in_advance():
    plan = schedule("screen")
    assert {"K", "B", "KB", "allocation"} <= plan["contrasts"].keys()
    assert plan["contrasts"]["allocation"]["conditional"]
    assert budget(plan) <= 12 * 3600


def test_private_pipeline_on_real_cpu_children(trial_source, tmp_path):
    import torch

    from assessment.trial_device import Work, block, mixed
    from assessment.trial_replay import capture
    from assessment.trial_review import check_metrics
    from assessment.trial_workstation import schedule

    plan = dict(schedule("screen"), capture_pages=4, split=[1, 1, 1], waves=[12, 20])
    source = trial_source
    cases = tmp_path / "cases.json"
    result = capture(source.catalog, source.clone("opening"), "cpu", cases, plan)
    check_metrics(dict(result, name="capture"), plan)
    assert result["work"] >= 32
    replay = []
    for name in ("R", "B"):
        row = mixed(source.catalog, source.clone(name), torch.device("cpu"), cases, name, plan)
        check_metrics(dict(row, build=name, name=name), plan)
        assert row["metrics"]["errors"] == 0 and row["metrics"]["pending"] == 0
        assert row["metrics"]["off_match"] and row["metrics"]["hooks"]
        replay.append(row["signature"])
    assert replay[0] == replay[1]
    work = Work(source.state, cases, torch.device("cpu"))
    for panel in ("inputs", "full", "sparse", "update"):
        ns, issue, units = block(work, panel, 1)
        assert ns >= issue > 0 and units > 0


def simulated(arm, plan, pressure_ns):
    from assessment.trial_workstation import ROUTES

    row = dict(ns=1000, work=1, signature="d" * 64)
    if arm["name"] == "capture":
        row.update(
            metrics=dict(
                routes={k: int(k == "fast") for k in ROUTES},
                pages=plan["capture_pages"],
                skips=0,
                retries=0,
                assignments=0,
                requests=1,
                probes=0,
            )
        )
    elif arm["name"] == "pressure":
        row.update(brackets=[dict(r, clocks=[{}] * 4, units=1) for r in brackets(pressure_ns)], work=24)
    else:
        n = sum(plan["waves"])
        row.update(
            work=n,
            metrics=dict(
                split=plan["alternate" if arm["build"].startswith("allocation") else "split"],
                replacements=0,
                cpu_ns=200,
                components=dict(inputs=[101, 99, 1024], update=[102, 98, 128]),
                errors=0,
                pending=0,
                routes={k: [n if k == "fast" else 0, 1, 2, 3, 5] for k in ROUTES},
                waves=[[i, 50, 0, 1] for i in plan["waves"]],
                off_ns=999,
                off_work=n,
                tokens=len(plan["waves"]),
                updates=len(plan["waves"]),
                off_match=True,
                hooks=True,
                handoffs={},
                audits={
                    k: dict(
                        signature="a" * 64, errors=0, samples={}, service_ns=dict(admit=0, cross_admit=0)
                    )
                    for k in plan["audit_loads"]
                },
            ),
        )
    return row


def test_reconstruct_both_closed_schedules(tmp_path):
    from assessment.trial_review import read, write_archive
    from assessment.trial_workstation import execute

    plan = schedule("screen")
    builds = {k: f"{i:064x}" for i, k in enumerate((*plan["builds"], "host", "controller", "probe"))}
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
    capture(trial_source.catalog, trial_source.clone("draw"), "cpu", cases,
            dict(schedule("screen"), capture_pages=2, split=[1, 1, 1]))
    work = trial_device.Work(trial_source.state, cases, torch.device("cpu"))
    versions = []

    def checked(writer, case, backend):
        prompts = work.prompts[:len(case["budgets"])]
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
