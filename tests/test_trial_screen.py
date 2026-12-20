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
