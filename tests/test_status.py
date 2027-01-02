import json
import os

import pytest

from fixtures.drivers import drain_run, next_page
from fixtures.learner import command

from oeis_learn.run import Run


def test_live_readers_one_writer_and_distinct_counts(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(-8, 92)]})
    dest = tmp_path / "state"
    assert (
        json.loads(command("status", "--state", dest).stdout)["save_generation"] is None
    )
    with Run(root, dest, "cpu", seed=11) as r:
        loser = command(
            "run", "--catalog", root, "--state", dest, "--device", "cpu", ok=False
        )
        assert loser.returncode and "Resource temporarily unavailable" in loser.stderr
        prompt = next_page(r)[0]
        for s in ["$index", "(add $index (int 0))", "$index"]:
            r.submit(prompt, f"(program (return {s}))")
        drain_run(r)
        assert (
            json.loads(command("status", "--state", dest).stdout)["save_generation"]
            is None
        )
        r.save()
        summary = json.loads(command("status", "--state", dest).stdout)
        assert summary["worker_failures"] == 0, summary["last_worker_failure"]
        assert summary["visible_terms_matched"] == 20
        assert summary["reserved_terms_verified"] == 80
        assert summary["sequences_solved"] == summary["solved_full"] == 1
        assert summary["solved_short"] == 0
        assert summary["model_version"] >= 1 and summary["save_generation"] == 1
        assert (
            summary["elapsed_seconds"] > 0 and summary["new_full_solves_per_hour"] > 0
        )
    with Run(root, dest, "cpu") as r:
        r.submit(next_page(r)[0], "(program (return $index))")
        drain_run(r)
    records = json.loads(
        command(
            "replay", "--catalog", root, "--state", dest, "--entry", "A000001"
        ).stdout
    )
    assert {r["structure"] for r in records} == {"(program (return $index))"}
    from oeis_learn.state import RecoveryPoints
    status = json.loads(command("status", "--state", dest, "--entry", "A000001").stdout)
    item, = status["qualifications"]
    with RecoveryPoints(dest).publication() as (_, publisher):
        proof = publisher.verdict(item["audit_id"])
        assert {p["rewrite"]["original"]["structure"] for p in proof["proposals"]} == {
            "(program (return $index))", "(program (return (add $index (int 0))))",
        }
    row, = records
    assert row["ordinals"] == [0, 100] and row["outcome"] == "pass"
    assert row["recorded"] == item["qualification"]


def test_installed_run_resumes_and_replay_distinguishes_failures(catalog, tmp_path):
    import signal
    import sqlite3
    import subprocess
    from selectors import DefaultSelector, EVENT_READ

    root = catalog({"A000001": [(i, i + 1) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu", seed=7) as run:
        run.submit(next_page(run)[0], "(program (return (add $index (param.get p0))))")
        drain_run(run)
    first = json.loads(command("status", "--state", dest).stdout)
    assert first["fast_workers"] == 1
    assert first["solver_workers"] == 2
    assert first["check_workers"] == 2
    assert first["proposal_batch_size"] == 64
    assert first["independent_draw_rate"] == 1.0
    child = subprocess.Popen(
        [
            "oeis-learn",
            "run",
            "--log-progress",
            "--catalog",
            str(root),
            "--state",
            str(dest),
            "--device",
            "cpu",
            "--fast-workers",
            "2",
            "--solver-workers",
            "4",
            "--check-workers",
            "3",
            "--proposal-batch-size",
            "32",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with DefaultSelector() as sel:
            sel.register(child.stdout, EVENT_READ)
            assert sel.select(60)
            first_line = child.stdout.readline()
            live = json.loads(first_line)
        assert live["save_generation"] == first["save_generation"]
        assert live["model_version"] >= first["model_version"] > 0
        assert live["fast_workers"] == 2
        assert live["solver_workers"] == 4
        assert live["check_workers"] == 3
        assert live["proposal_batch_size"] == 32
        assert live["independent_draw_rate"] == 1.0
        child.send_signal(signal.SIGINT)
        rest, errors = child.communicate(timeout=60)
        assert child.returncode == 0, errors
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    journal, = (dest / "progress").glob("*.jsonl")
    assert journal.read_text() == first_line + rest
    assert json.loads(journal.read_text().splitlines()[-1])["save_generation"] == first["save_generation"] + 1
    second = json.loads(command("status", "--state", dest).stdout)
    assert second["save_generation"] == first["save_generation"] + 1
    assert second["sequences_solved"] == 1
    assert second["fast_workers"] == 2
    assert second["solver_workers"] == 4
    assert second["check_workers"] == 3
    assert second["proposal_batch_size"] == 32
    assert second["independent_draw_rate"] == 1.0

    def outcomes():
        result = command(
            "replay", "--catalog", root, "--state", dest, "--entry", "A000001", ok=False
        )
        assert result.returncode
        assert "snapshot" in result.stderr or "catalog" in result.stderr
        return result.stderr

    # A changed reserved projection cannot alter the frozen audit for its pinned source.
    with sqlite3.connect(root / "inventory.sqlite") as db:
        original, = db.execute("SELECT result FROM processed").fetchone()
        from fixtures.catalog import projection_digest
        changed = json.loads(original)
        changed["values"][11] = "99"
        changed["projections"]["terms"]["sha256"] = projection_digest(zip(changed["indices"], changed["values"]))
        db.execute("UPDATE processed SET result=?", (json.dumps(changed),))
    assert outcomes()
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=?", (original,))


@pytest.mark.parametrize("option", ["--fast-workers", "--solver-workers", "--check-workers", "--proposal-batch-size",
                                     "--training-batch-size", "--run-seconds"])
@pytest.mark.parametrize("count", ["0", "-2", "1.5"])
def test_invalid_run_option_precedes_state_access(tmp_path, option, count):
    state = tmp_path / "state"
    result = command("run", "--catalog", tmp_path / "absent", "--state", state, "--device", "cpu",
                     option, count, ok=False)
    assert result.returncode and option in result.stderr
    assert not state.exists()


@pytest.mark.parametrize("limit", ["0", "-2", "nan", "inf", "-inf"])
def test_solver_deadline_requires_positive_finite_seconds(tmp_path, limit):
    result = command("run", "--catalog", tmp_path, "--state", tmp_path / "state", "--device", "cpu",
                     f"--solver-fit-seconds={limit}", ok=False)
    assert "--solver-fit-seconds" in result.stderr
    assert not (tmp_path / "state").exists()


def test_policy_settings_start_at_the_first_affected_save(catalog, tmp_path):
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=31) as first:
        rng = first.rng.getstate()
    with Run(root, state, "cpu", solver_fit_seconds=7.5, compare_rewrites=True) as resumed:
        assert resumed.rng.getstate() == rng
    with Run(root, state, "cpu") as restored:
        assert restored.rng.getstate() == rng
    history = saved_status(state)["settings_history"]
    from oeis_learn.allocation import Allocation
    assert [p["from_generation"] for p in history] == [1, 2, 3]
    assert {p["settings"]["discovery_policy"] for p in history} == {Allocation.identity}
    assert history[0]["settings"]["solver_fit_seconds"] == history[2]["settings"]["solver_fit_seconds"] == 5.0
    assert history[1]["settings"]["solver_fit_seconds"] == 7.5
    assert [p["settings"]["comparison_rate"] for p in history] == [0, 100, 0]
    assert [p["settings"]["rewrite_guard"] for p in history] == ["direct", "validation", "direct"]


def test_replay_rejects_damaged_publication_before_returning_any_alternative(catalog, tmp_path):
    from oeis_learn.state import RecoveryPoints, replay

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        for expr in ["$index", "(to_bigint (to_control $index))"]:
            run.submit(next_page(run)[0], f"(program (return {expr}))")
        drain_run(run)
    records = replay(root, dest, "A000001")
    assert len(records) == 2 and all(row["outcome"] == "pass" for row in records)
    points = RecoveryPoints(dest)
    record, _ = points.record()
    (points.root / record["work"]).write_bytes(b"damaged image")
    result = command("replay", "--catalog", root, "--state", dest, "--entry", "A000001", ok=False)
    assert result.returncode and not result.stdout and result.stderr


def test_first_verified_entry_and_later_proposal_survive_resume(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in range(1, 5)})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=13) as run:
        for prompt in reversed(next_page(run)):
            run.submit(prompt, "(program (return $index))")
        drain_run(run)
        first = run.archive.entry_ids[0]
        assert run.progress()["sequences_solved"] == 4
        assert run.progress()["first_verified_entry"] == first
        assert run.progress()["first_verified_model_version"] == 0
        run.batch()
        later = run.progress()["later_proposal_model_version"]
        assert later == run.proposal_version > 0
        tokens, steps = run.writer.decoded_tokens, run.writer.decoder_steps
        assert 0 < steps < tokens <= 4 * steps
    with Run(root, dest, "cpu") as resumed:
        progress = resumed.progress()
        assert (progress["first_verified_entry"], progress["first_verified_model_version"],
                progress["later_proposal_model_version"]) == (first, 0, later)
        assert (progress["decoded_tokens"], progress["decoder_steps"]) == (tokens, steps)


@pytest.mark.parametrize("unattributed", [False, True])
def test_proposal_source_credit_survives_queued_work_and_resume(catalog, tmp_path, unattributed):
    from oeis_learn.state import saved_status

    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": terms, "A000003": terms[:24]})
    dest = tmp_path / "run"
    identity = "(program (return $index))"
    with Run(root, dest, "cpu") as run:
        full, other, short = next_page(run)
        run.propose(full, identity, source=None if unattributed else "model")
        drain_run(run, learn=False)
        run.propose(other, identity, source=None if unattributed else "independent")
    before = saved_status(dest)
    assert (before["independent_draw_rate"], before["verified_structures"]) == (1.0, 3)
    with Run(root, dest, "cpu") as run:
        assert run.progress()["independent_draw_rate"] == 1.0
        assert run.progress()["decoder_steps"] == run.progress()["decoded_tokens"] == 0
        drain_run(run, learn=False)
        # The second structure passes. Resubmitting the first binding adds no representative.
        run.propose(full, "(program (return (select (lt $index (int 0)) (int 0) $index)))", source="edit")
        run.propose(full, identity, source="independent")
        run.propose(short, identity, source="model")
        drain_run(run, learn=False)
        progress = run.progress()
        assert progress["solved_full"] == 2 and progress["solved_short"] == 1
        assert len(run.archive.examples[full["entry"]]) == 2
        assert progress["possible_extensions"] == 3
        sources = progress["proposal_sources"]
        assert sources["edit"] == {"submitted": 1, "first_full_solves": 0}
        assert sources["model"] == {"submitted": 1 if unattributed else 2, "first_full_solves": 0 if unattributed else 2}
        assert sources["independent"] == {"submitted": 1 if unattributed else 2, "first_full_solves": 0}
        assert sources["unattributed"] == {"submitted": 2 if unattributed else 0, "first_full_solves": 2 if unattributed else 0}
    assert saved_status(dest)["proposal_sources"] == sources
    assert saved_status(dest)["verified_structures"] == 6


def launcher_env(**settings):
    # A workstation shell can have overrides exported for a real run.
    return {k: v for k, v in os.environ.items() if not k.startswith("OEIS_")} | settings


@pytest.mark.parametrize(("render_node", "build_status", "solver_workers", "variant"), [
    (None, 0, None, None), ("/dev/dri/renderD130", 0, 4, None), (None, 23, None, None),
    (None, 0, None, "compiled"), (None, 0, 4, "rust-expanded-graph"), (None, 0, None, "triton-fused-graph"),
])
def test_documented_container_command_matches_entrypoint_and_cli(
    tmp_path, profile_cli, render_node, build_status, solver_workers, variant
):
    from pathlib import Path
    import re
    import subprocess
    from unittest.mock import patch

    from oeis_learn import cli

    project = Path(__file__).resolve().parents[1]
    command = ["scripts/run-hip.sh", "--detach"]
    catalog, state = tmp_path / "catalog with spaces", tmp_path / "new state"
    catalog.mkdir()
    env = launcher_env(OEIS_CATALOG=str(catalog), OEIS_RUN=str(state))
    if variant:
        env["OEIS_ATTEMPT_SAMPLE_HOURS"] = "0"
    if variant is not None:
        env.update(OEIS_WRITER_BACKEND="device", OEIS_WRITER_VARIANT=variant)
    if render_node is not None:
        env["OEIS_RENDER_NODE"] = render_node
    if solver_workers is not None:
        env["OEIS_SOLVER_WORKERS"] = str(solver_workers)
        env.update(OEIS_FAST_WORKERS="3", OEIS_CHECK_WORKERS="4", OEIS_PROPOSAL_BATCH_SIZE="128", OEIS_TRAINING_BATCH_SIZE="16")
        env.update(OEIS_SOLVER_FIT_SECONDS="42.5", OEIS_COMPARE_REWRITES="1")
    env.update(OEIS_CODE_REVISION="previous", OEIS_IMAGE_DIGEST="previous", OEIS_PHASE_TIMING="1")
    binary = tmp_path / "podman"
    binary.write_text(f"""#!/usr/bin/env bash
if [[ $1 == image && $2 == inspect ]]; then
    if [[ $5 == oeis-learn:hip && $4 == '{{{{.Id}}}}' ]]; then echo sha256:built
    elif [[ $5 == built && $4 == *org.opencontainers.image.revision* ]]; then echo "$stub_revision"
    else exit 1
    fi
    exit 0
fi
printf '%s\\0' "$@" ''
if [ "$1" = build ]; then exit {build_status}; fi
""")
    binary.chmod(0o755)
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip()
    env["stub_revision"] = revision
    result = subprocess.run(command, cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    calls = [call.split("\0") for call in result.stdout.split("\0\0") if call]
    build = calls.pop(0)
    assert build == ["build", "--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", "oeis-learn:hip", str(project)]
    assert result.returncode == build_status
    if build_status:
        assert calls == []
        return
    argv, = calls
    image = argv.index("built")
    options = argv[:image]
    assert state.is_dir()
    assert options[options.index("--name") + 1] == env.get("OEIS_CONTAINER", "oeis-discovery")
    assert [options[i+1] for i, arg in enumerate(options) if arg == "--device"] == ["/dev/kfd", render_node or "/dev/dri/renderD128"]
    assert "--detach" in options
    assert (state/".scratch").is_dir() and not (state/".scratch").is_symlink()
    assert [options[i+1] for i, arg in enumerate(options) if arg == "-e"] == [
        "TMPDIR=/state/.scratch", "SQLITE_TMPDIR=/state/.scratch",
        f"OEIS_CODE_REVISION={revision}", "OEIS_IMAGE_DIGEST=sha256:built"]
    assert "--runtime=crun" in options and "--userns=keep-id" in options
    assert [arg for arg in options if arg.startswith("--group-add")] == ["--group-add=keep-groups"]
    assert not any(arg == "--user" or arg.startswith("--user=") for arg in options)
    mounts = [options[i+1] for i, arg in enumerate(options) if arg == "--mount"]
    assert sorted(mounts) == sorted([f"type=bind,src={catalog},dst=/catalog,readonly",
        f"type=bind,src={state},dst=/state"])
    assert not state.with_name(state.name + ".history").is_dir()
    dockerfile = (project / "Dockerfile").read_text()
    assert json.loads(re.search(r"^ENTRYPOINT (.+)$", dockerfile, re.M)[1]) == ["oeis-learn"]
    with patch("oeis_learn.run.dispatch_command", return_value=0) as dispatch:
        assert cli.main(argv[image+1:]) == 0
        args = dispatch.call_args.args[0]
        assert (args.command, args.catalog, args.state, args.device) == ("run", "/catalog", "/state", "hip")
        assert args.attempt_sample_hours == (0 if variant else 24)
        assert args.writer_backend == ("device" if variant else "reference")
        assert args.writer_variant == variant
        assert args.auto_workers == (solver_workers is None)
        assert args.fast_workers == (3 if solver_workers is not None else None)
        assert args.solver_workers == solver_workers
        assert args.archive_transfer and args.maintenance == "off"
        assert args.check_workers == (4 if solver_workers is not None else None)
        assert args.proposal_batch_size == (128 if solver_workers is not None else 64)
        assert args.training_batch_size == (16 if solver_workers is not None else 32)
        assert args.run_seconds is None
        assert args.log_progress
        assert args.solver_fit_seconds == (42.5 if solver_workers else 5.0)
        assert args.compare_rewrites is (solver_workers is not None)
        # Only the fresh launcher selects donors. Profiling always resumes
        # the stopped run and must inherit its archive-transfer setting.
        with patch.dict(os.environ, env, clear=True):
            assert cli.main(["run", *profile_cli.learner_options("/state", "/catalog", "hip")]) == 0
            assert vars(dispatch.call_args.args[0]) == dict(vars(args), archive_transfer=None, attempt_sample_hours=24)


def test_workstation_wrapper_reuses_only_a_matching_pinned_image(tmp_path):
    from pathlib import Path
    import subprocess
    from unittest.mock import patch

    from oeis_learn import cli

    repo = Path(__file__).resolve().parents[1]
    (tmp_path / "catalog").mkdir()
    stub = tmp_path / "podman"
    stub.write_text('''#!/usr/bin/env bash
case "$1" in
  build) printf '%s\\n' "$@"; exit "${TEST_BUILD_STATUS:-0}" ;;
  image)
    if [[ $5 == "$TEST_MISSING_IMAGE" ]]; then exit 1; fi
    if [[ $4 == '{{.Id}}' ]]; then echo "${TEST_IMAGE_ID:-sha256:fixed}"; else echo "$TEST_IMAGE_REVISION"; fi ;;
  --runtime=crun) printf '%s\\n' "$@" ;;
  *) exit 99 ;;
esac
''')
    stub.chmod(0o755)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    env = launcher_env(PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_CATALOG=str(tmp_path / "catalog"),
                       OEIS_RUN=str(tmp_path / "state"), OEIS_HIP_IMAGE="test:immutable", TEST_IMAGE_REVISION=head)
    first = subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=env, text=True, capture_output=True, check=True)
    assert "fixed\nrun\n" in first.stdout
    assert "--maintenance\noff" in first.stdout and "--cross-target-matching" not in first.stdout
    assert "--auto-workers" in first.stdout
    fixed = subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=dict(env, OEIS_AUTO_WORKERS="0"),
                           text=True, capture_output=True, check=True)
    assert "--fast-workers\n2\n--solver-workers\n16\n--check-workers\n12" in fixed.stdout
    automatic = subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=dict(env, OEIS_AUTO_WORKERS="1"),
                               text=True, capture_output=True, check=True)
    assert "--auto-workers" in automatic.stdout
    assert all(f"--{lane}-workers" not in automatic.stdout for lane in ("fast", "solver", "check"))
    conflict = subprocess.run([repo / "scripts/run-hip.sh"], text=True, capture_output=True,
                              env=dict(env, OEIS_AUTO_WORKERS="1", OEIS_SOLVER_WORKERS="14"))
    assert conflict.returncode == 2 and "conflicts" in conflict.stderr
    second = subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=dict(env, TEST_IMAGE_REVISION="old"),
                            text=True, capture_output=True)
    assert second.returncode == 1 and "differs from checkout" in second.stderr

    state = tmp_path / "state"
    (state / "recovery").mkdir()
    marker = state / "recovery" / ("0" * 15 + "1-" + "1" * 64 + ".commit")
    marker.touch()
    managed = dict(catalog=env["OEIS_CATALOG"], state=str(state), history=str(state / "history"),
                   image="sha256:" + "b" * 64, revision="a" * 40, history_roots=[])
    (state / "launch.json").write_text(json.dumps(managed))
    env.update(TEST_IMAGE_REVISION=managed["revision"], TEST_IMAGE_ID=managed["image"])
    def launch(*args):
        return subprocess.run([repo / "scripts/run-hip.sh", *args], env=env, text=True, capture_output=True)
    pinned = launch()
    assert pinned.returncode == 0 and managed["image"] in pinned.stdout
    assert f'\n{managed["image"][7:]}\nrun\n' in pinned.stdout
    assert "--archive-transfer" not in pinned.stdout
    assert "--attempt-sample-hours\n24" in pinned.stdout
    env["OEIS_ATTEMPT_SAMPLE_HOURS"] = "7"
    assert "--attempt-sample-hours\n7" in launch().stdout
    assert "--attempt-sample-hours\n0" in launch("--attempt-sample-hours", "0").stdout
    assert (state / "launch.json").read_text() == json.dumps(managed)
    del env["OEIS_ATTEMPT_SAMPLE_HOURS"]
    env["TEST_IMAGE_ID"] = "sha256:wrong"
    assert "differs from the validated launch" in launch().stderr

    # A missing pin never falls through to a build. An explicit rebuild must
    # ignore image and catalog overrides while preserving the managed paths.
    env.update(TEST_MISSING_IMAGE=managed["image"][7:], OEIS_CATALOG=str(tmp_path / "other"))
    missing = launch()
    assert missing.returncode and not missing.stdout and "--rebuild" in missing.stderr
    env.update(TEST_IMAGE_ID="c" * 64, TEST_BUILD_STATUS="23")
    failed = launch("--rebuild")
    assert failed.returncode == 23 and "--runtime=crun" not in failed.stdout
    env["TEST_BUILD_STATUS"] = "0"
    assert "differs from checkout" in launch("--rebuild").stderr
    env["TEST_IMAGE_REVISION"] = head
    rebuilt = launch("--rebuild", "--detach")
    assert rebuilt.returncode == 0, rebuilt.stderr
    args = rebuilt.stdout.splitlines()
    assert rebuilt.stderr.splitlines()[-6:] == [
        "build", "--build-arg", f"OEIS_CODE_REVISION={head}", "-t", "oeis-learn:hip", str(repo)]
    assert "--detach" in args and "--rebuild" not in args and "--auto-workers" in args
    assert f'type=bind,src={managed["catalog"]},dst=/catalog,readonly' in args
    assert f"type=bind,src={state},dst=/state" in args
    assert "--archive-transfer" not in args
    assert f"OEIS_CODE_REVISION={head}" in args and "OEIS_IMAGE_DIGEST=sha256:" + "c" * 64 in args
    assert args[args.index("c" * 64) + 1] == "run"
    draining = launch("--rebuild", "--detach", "--drain", "--retry-verification", "--extra-fuel-tiers", "1")
    assert draining.returncode == 0, draining.stderr
    argv = draining.stdout.splitlines()
    assert "--detach" in argv and "--rebuild" not in argv
    with patch("oeis_learn.run.dispatch_command", return_value=0) as dispatch:
        assert cli.main(argv[argv.index("c" * 64) + 1:]) == 0
        options = dispatch.call_args.args[0]
        assert options.drain and options.retry_verification and options.extra_fuel_tiers == 1
    foreground = launch("--rebuild")
    assert foreground.returncode == 0 and foreground.stdout.splitlines() == [v for v in args if v != "--detach"]
    assert (state / "launch.json").read_text() == json.dumps(managed)
    assert launch("--extra-fuel-tiers", "4").returncode == 2
    assert launch("--extra-fuel-tiers").returncode == 2
    assert "--rebuild" in launch().stderr
    marker.unlink()
    assert "Incomplete managed installation" in launch().stderr
    assert "Incomplete managed installation" in launch("--rebuild").stderr


def test_same_band_reports_completion_and_partial_separately(catalog, tmp_path):
    from oeis_learn.qualification import current_band
    from oeis_learn.state import replay, saved_status

    pairs = [(n, n) for n in range(100)]
    root = catalog({"A000001": pairs, "A000002": [*pairs, (100, -1)]})
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        for prompt in next_page(run):
            run.submit(prompt, "(program (return $index))")
        drain_run(run)
        assert run.archive.entry_ids == ["A000001"]
    for entry, expected in [("A000001", "source_end"), ("A000002", "mismatch")]:
        item, = saved_status(destination, entry)["qualifications"]
        q = item["qualification"]
        assert current_band(q["matched"]) == "100-999" and q["matched"] == 100
        assert q["stop_reason"] == expected
        assert item["representative"] == (expected == "source_end")
        actual, = replay(root, destination, entry)
        assert actual["outcome"] == "pass" and actual["recorded"] == q


@pytest.mark.parametrize(("backend", "variant"), [
    ("reference", "compiled"), ("device", "unknown"), ("invalid", ""),
])
def test_current_writer_settings_fail_before_launch(tmp_path, profile_cli, backend, variant):
    from pathlib import Path
    import subprocess
    from unittest.mock import patch

    state = tmp_path / "state"
    project = Path(__file__).resolve().parents[1]
    env = launcher_env(OEIS_RUN=str(state), OEIS_CATALOG=str(tmp_path),
                       OEIS_WRITER_BACKEND=backend, OEIS_WRITER_VARIANT=variant)
    cmd = subprocess.run(["scripts/run-hip.sh"], cwd=project, env=env, text=True, capture_output=True)
    assert cmd.returncode == 2 and "OEIS_WRITER" in cmd.stderr
    assert not state.exists()
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValueError, match="OEIS_WRITER"):
        profile_cli.learner_options(state, tmp_path, "cpu")


def test_current_profile_preserves_saved_transfer_and_review_settings(tmp_path, profile_cli):
    from unittest.mock import patch
    from oeis_learn import cli

    (tmp_path / "recovery").mkdir()
    env = launcher_env(OEIS_WRITER_BACKEND="device", OEIS_WRITER_VARIANT="compiled",
                       OEIS_MAINTENANCE="off", OEIS_REVIEW_WORKERS="1", OEIS_REVIEW_BYTES="32768")
    with patch.dict(os.environ, env, clear=True), patch("oeis_learn.run.dispatch_command", return_value=0) as run:
        options = profile_cli.learner_options(tmp_path, "/catalog", "cpu", [1, 2, 3])
        assert cli.main(["run", *options]) == 0
        args = run.call_args.args[0]
        assert args.archive_transfer is None and not args.auto_workers
        assert (args.fast_workers, args.solver_workers, args.check_workers) == (1, 2, 3)
        assert (args.maintenance, args.review_workers, args.review_bytes) == ("off", 1, 32768)
        assert args.writer_backend == "device" and args.writer_variant == "compiled"


@pytest.mark.parametrize("value", ["", "1.0", "-1", "+1", " 2", "NaN", "1e3", "٢"])
def test_invalid_sample_hours_fail_before_creating_state(tmp_path, value):
    from pathlib import Path
    import subprocess
    from oeis_learn import cli

    state = tmp_path / "missing"
    project = Path(__file__).resolve().parents[1]
    env = launcher_env(OEIS_RUN=str(state), OEIS_ATTEMPT_SAMPLE_HOURS=value)
    launch = subprocess.run(["scripts/run-hip.sh"], cwd=project, env=env, text=True, capture_output=True)
    assert launch.returncode == 2 and "OEIS_ATTEMPT_SAMPLE_HOURS" in launch.stderr
    with pytest.raises(SystemExit) as invalid:
        cli.main(["run", "--state", str(state), "--catalog", str(tmp_path), "--device", "cpu",
                  "--attempt-sample-hours", value])
    assert invalid.value.code == 2 and not state.exists()
