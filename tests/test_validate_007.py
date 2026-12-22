import json
import subprocess
import sys
from pathlib import Path


def cli(*args):
    script = Path(__file__).parents[1] / "scripts" / "validate-007.py"
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, timeout=90
    )


def test_cpu_round_reopens_offline_and_reuses_all(tmp_path):
    from assessment.trial_metrics import paired

    job = tmp_path / "cpu"
    args = ("cpu", "--output", job)
    assert cli("bogus").returncode == 2
    assert cli("qualify", "--output", job).returncode == 2
    for i in range(2):
        p = cli(*args)
        assert p.returncode == 0, p.stderr
        assert len(list((job / "attempts").glob("*/[0-9]*/receipt.json"))) == 18
    report = tmp_path / "review"
    p = cli("review", job / "review.zip", "--output", report)
    assert p.returncode == 0, p.stderr
    summary = json.loads((report / "summary.json").read_text())
    assert summary["complete"] and not summary["adopt"]
    # Scheduling noise can reverse these millisecond-scale timings. Check
    # the archived work and its reduction here. Use fixed costs below.
    for name, result in summary["comparisons"].items():
        pairs = result["pairs"]
        assert [row["order"] for row in pairs] == ["rc", "cr", "rc"]
        assert all(row["work"] == [48, 48] and row["guard"] for row in pairs)
        if name in ("cached", "extra"):
            assert result == paired(pairs)
    assert cli("review", job / "review.zip", "--output", report).returncode == 2


def test_replay_rejects_changed_choice_without_adoption(tmp_path, monkeypatch):
    from assessment import trial_workstation as controller
    from assessment.trial_review import reduce_rows

    plan = controller.schedule("cpu")

    def measure(a, path):
        candidate = a["role"] == "c"
        changed = candidate and a["contrast"] == "cached"
        cost = {"cached": 2, "extra": 200, "combined": 70}[a["contrast"]]
        return dict(
            ns=cost if candidate else 100, work=16, signature=("f" if changed else "a") * 64
        )

    rows = controller.execute(tmp_path, plan, "a" * 64, measure)
    report = reduce_rows(plan, rows, True)
    assert report["comparisons"]["cached"]["status"] == "rejected"
    assert report["comparisons"]["extra"]["status"] == "rejected"
    # The faster combination depends on the invalid cached control.
    assert report["comparisons"]["combined"]["status"] == "inconclusive"
    assert "cached" in report["comparisons"]["combined"]["dependency"]
    assert not report["adopt"]
    for _ in range(2):
        assert controller.execute(tmp_path, plan, "a" * 64, measure) == rows


def test_exit_guidance_keeps_manual_stops_resumable(tmp_path, monkeypatch, capsys):
    import runpy

    from assessment import trial_workstation as t

    main = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "validate-007.py"))["main"]

    def stop(a, p):
        if a["role"] == "c":
            raise KeyboardInterrupt
        return dict(work=1, ns=2, signature="a" * 64)

    def rehearse(root, plan):
        t.execute(root, plan, "e" * 64, stop)

    monkeypatch.setattr(t, "rehearse", rehearse)
    args = ["cpu", "--output", str(tmp_path / "round")]
    assert main(args) == 130
    error = capsys.readouterr().err
    assert "last valid cached-0-r" in error and "resume with" in error
    assert main(args) == 130
    assert "resume with" in capsys.readouterr().err
    assert main(args) == 130
    captured = capsys.readouterr()
    assert "resume with" in captured.err and "hard limit" not in captured.out


def test_interrupted_initial_restart_writes_receipt(monkeypatch, tmp_path):
    import pytest

    from assessment import trial_replay
    from assessment import trial_workstation as t
    from assessment.trial_review import read

    def stop(folder):
        raise KeyboardInterrupt

    monkeypatch.setattr(trial_replay, "continuation", stop)
    with pytest.raises(KeyboardInterrupt):
        t.rehearse(tmp_path, t.schedule("cpu"))
    assert read(tmp_path / "review.zip")["reason"] == "interrupted"


def test_pending_cpu_resume_checks_continuation_receipt(tmp_path, monkeypatch):
    import pytest

    from assessment import trial_records as records, trial_replay as replay, trial_workstation as ws

    plan = ws.schedule("cpu")
    calls = []

    def verified(folder):
        calls.append(folder)
        return "f" * 64

    def interrupt(*a, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(replay, "continuation", verified)
    monkeypatch.setattr(ws, "cpu_arm", lambda *_: dict(work=1, ns=10, signature="c" * 64))
    with monkeypatch.context() as m:
        m.setattr(records, "freeze", interrupt)
        with pytest.raises(KeyboardInterrupt):
            ws.rehearse(tmp_path, plan)
    receipt = tmp_path / "restart.json"
    original = receipt.read_bytes()
    assert json.loads((tmp_path / "manifest.json").read_bytes()) == {"pending": "cpu"}
    for bad in [b"arbitrary text", b'{"signature":"pass"}', original.replace(b"ffff", b"eeee")]:
        receipt.write_bytes(bad)
        with pytest.raises(ValueError, match="continuation"):
            ws.rehearse(tmp_path, plan)
    for field in ("controller", "fixture", "native"):
        stale = json.loads(original)
        del stale["checksum"]
        stale[field] = "d" * 64
        receipt.write_text(json.dumps(dict(stale, checksum=records.digest(stale))))
        with pytest.raises(ValueError, match="continuation"):
            ws.rehearse(tmp_path, plan)
    receipt.write_bytes(original)
    for _ in range(2):
        assert ws.rehearse(tmp_path, plan)
    assert len(calls) == 1


def test_slower_prerequisite_may_enable_a_better_combination(tmp_path):
    from test_trial_screen import measured_screen
    from assessment.trial_review import reduce_rows

    for price, expected in ((95, "supported"), (84, "inconclusive"), (85, "inconclusive")):
        plan, rows = measured_screen(tmp_path / str(price), dict(K=price, KB=104, inputs=85))
        results = reduce_rows(plan, rows, True)["comparisons"]
        assert results["KB"]["status"] == "rejected"
        combo = results["inputs"]
        assert combo["status"] == expected
        assert round(combo["combined"]["gain"], 3) == 0.15
        assert combo["best_simpler"] == ("K" if price <= 85 else "B")


def test_review_names_blocked_guards_and_recovery_and_safe_combinations(tmp_path):
    from test_trial_screen import measured_screen, simulated_builds

    from assessment.trial_review import read, review, write_archive

    plan, rows = measured_screen(tmp_path, dict(KB=104, inputs=85))
    archive = tmp_path / "review.zip"

    def render(name, *, drift=False):
        write_archive(
            tmp_path,
            plan,
            rows,
            not drift,
            "b" * 64,
            builds=simulated_builds(plan),
            reason="drift" if drift else None,
        )
        path = tmp_path / name
        result = review(archive, path)
        assert result == read(archive)
        return result, (path / "review.md").read_text()

    report, markdown = render("ok")
    assert report["comparisons"]["inputs"]["status"] == "supported"
    for term in ("Control spread", "2/12/12", "mixed", "cross_admit", "15.00%", "visible_prompt_key"):
        assert term in markdown
    for row in rows:
        if row["name"] == "K-0-c":
            row["metrics"]["passes"]["diagnostic"]["replacements"] = 1
    report, markdown = render("blocked")
    for contrast in ("K", "KB", "inputs"):
        assert report["comparisons"][contrast]["mixed"]["status"] != "supported"
    assert report["comparisons"]["B"]["mixed"]["status"] == "supported"
    assert "diagnostic" in markdown and "replacement" in markdown
    report, markdown = render("drift", drift=True)
    assert not report["complete"] and "fresh output" in markdown
    assert "'status': 'supported'" not in str(report)


def test_cpu_combination_uses_real_simpler_cost(tmp_path):
    from assessment.trial_review import read, write_archive
    from assessment.trial_workstation import execute, schedule

    plan = schedule("cpu")
    for price, expected in ((104, "supported"), (84, "inconclusive"), (85, "inconclusive")):
        root = tmp_path / str(price)

        def cost(arm, path):
            ns = {"scalar": 100, "memo": price, "grouped": 85}[arm["build"]]
            return dict(work=1, ns=ns, signature="a" * 64)

        rows = execute(root, plan, "b" * 64, cost)
        write_archive(root, plan, rows, True, "b" * 64)
        assert read(root / "review.zip")["comparisons"]["combined"]["status"] == expected


def test_screen_stop_guidance_distinguishes_confirmed_drift(tmp_path, monkeypatch, capsys):
    import runpy
    from assessment import trial_hip

    main = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "validate-007.py"))["main"]
    root = tmp_path / "trial with spaces"
    root.mkdir()
    args = ["screen", "--output", str(root)]
    monkeypatch.setattr(trial_hip, "screen", lambda *args: False)
    for _ in range(2):
        assert main(args) == 1
        assert "resume with" in capsys.readouterr().err
    (root / "invalid.json").write_text('{"reason":"drift"}')
    assert main(args) == 1
    stderr = capsys.readouterr().err
    assert "fresh output" in stderr and "resume with" not in stderr
