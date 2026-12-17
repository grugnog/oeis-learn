import json

import pytest

from conftest import command, legacy_archive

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
        assert loser.returncode and "writer" in loser.stderr
        prompt = r.page()[0]
        for s in ["$index", "(add $index (int 0))", "$index"]:
            r.submit(prompt, f"(program (return {s}))")
        r.drain()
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
        r.submit(r.page()[0], "(program (return $index))")
        r.drain()
    records = json.loads(
        command(
            "replay", "--catalog", root, "--state", dest, "--entry", "A000001"
        ).stdout
    )
    assert {r["structure"] for r in records} == {"(program (return $index))"}
    status = json.loads(command("status","--state",dest,"--entry","A000001").stdout)
    assert {a["rewrite"]["original"]["structure"] for a in status["qualifications"]} == {
        "(program (return $index))", "(program (return (add $index (int 0))))",
    }
    assert all(
        len(d["checked_indices"]) == 100 and d["outcome"] == "pass" for d in records
    )


def test_installed_run_resumes_and_replay_distinguishes_failures(catalog, tmp_path):
    import signal
    import sqlite3
    import subprocess
    from selectors import DefaultSelector, EVENT_READ

    root = catalog({"A000001": [(i, i + 1) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu", seed=7) as run:
        run.submit(run.page()[0], "(program (return (add $index (param.get p0))))")
        run.drain()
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
        return [r["outcome"] for r in json.loads(result.stdout)]

    # A changed reserved projection cannot alter the frozen audit for its pinned source.
    with sqlite3.connect(root / "inventory.sqlite") as db:
        original, = db.execute("SELECT result FROM processed").fetchone()
        from conftest import projection_digest
        changed = json.loads(original)
        changed["values"][11] = "99"
        changed["projections"]["terms"]["sha256"] = projection_digest(zip(changed["indices"], changed["values"]))
        db.execute("UPDATE processed SET result=?", (json.dumps(changed),))
    assert "unavailable" in outcomes()
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=?", (original,))
    # A historical executable uses the fuel recorded under its own rule digest.
    import hashlib
    with sqlite3.connect(dest / "archive.sqlite") as db:
        legacy_archive(db)
        guest, payload = db.execute("SELECT guest,payload FROM rules LIMIT 1").fetchone()
        rule = json.dumps(dict(json.loads(payload), fuel=1), sort_keys=True)
        key = hashlib.sha256((guest + rule).encode()).hexdigest()
        db.execute("INSERT INTO rules VALUES (?,?,?)", (key, guest, rule))
        db.execute("UPDATE discoveries SET rule=?", (key,))
    assert "fuel_exhausted" in outcomes()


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


def test_policy_settings_start_at_the_first_affected_save(catalog, tmp_path, monkeypatch):
    from oeis_learn.state import Archive, saved_status

    root = catalog({"A000001": [(0, 0), (1, 1)]})
    state = tmp_path / "state"
    publish = Archive.publish

    def legacy(archive, bundle, progress, elapsed):
        for key in ("discovery_policy", "solver_fit_seconds", "trial_allocations"):
            progress.pop(key, None)
            del progress["settings_history"][0]["settings"][key]
        return publish(archive, bundle, progress, elapsed)

    with monkeypatch.context() as patch:
        patch.setattr(Archive, "publish", legacy)
        with Run(root, state, "cpu", seed=31) as first:
            rng = first.rng.getstate()
    with Run(root, state, "cpu", solver_fit_seconds=7.5) as trial:
        assert trial.rng.getstate() == rng
        assert "discovery_policy" not in saved_status(state)
    with Run(root, state, "cpu") as restored:
        assert restored.rng.getstate() == rng
    history = saved_status(state)["settings_history"]
    assert [(p["from_generation"], p["settings"]["discovery_policy"]) for p in history] == [
        (1, "baseline"), (2, "trial"), (3, "trial")]
    assert "solver_fit_seconds" not in history[0]["settings"]
    assert history[1]["settings"]["solver_fit_seconds"] == 7.5
    assert history[1]["settings"]["trial_allocations"]["reserved_recipient_slots"] == 2


def test_legacy_two_checker_save_starts_timing_without_a_settings_change(catalog, tmp_path, monkeypatch):
    from oeis_learn.state import Archive, saved_status

    root, dest = catalog({"A000001": [(0, 0), (1, 1)]}), tmp_path / "state"
    publish = Archive.publish

    def legacy_publish(archive, bundle, progress, elapsed):
        for key in ("fast_workers", "check_workers", "proposal_deferrals", "proposal_deferral_seconds", "training_batch_size",
                    "training_metrics", "proposal_deferrals_from_generation", "proposal_deferral_depths",
                    "solver_capacity_recoveries"):
            del progress[key]
        del progress["settings_history"][0]["settings"]["fast_workers"]
        del progress["settings_history"][0]["settings"]["check_workers"]
        del progress["settings_history"][0]["settings"]["training_batch_size"]
        del bundle["pending_search"]["pending_training_examples"]
        return publish(archive, bundle, progress, elapsed)

    with monkeypatch.context() as patch:
        patch.setattr(Archive, "publish", legacy_publish)
        with Run(root, dest, "cpu"):
            pass
    assert "proposal_deferrals" not in saved_status(dest)
    with Run(root, dest, "cpu") as run:
        progress = run.progress()
        assert progress["proposal_deferrals"] == progress["proposal_deferral_seconds"] == 0
        assert progress["solver_capacity_recoveries"] == 0
        assert progress["proposal_deferrals_from_generation"] == 2
        assert progress["proposal_deferral_depths"] == dict(
            from_generation=2, samples=0, totals=dict(fast=0, visible=0, admit=0), last=None)
        assert progress["training_metrics"]["from_generation"] == 2
        assert progress["training_metrics"]["examples"] == progress["training_metrics"]["optimizer_steps"] == 0
        assert run.settings_history[0]["settings"]["training_batch_size"] == progress["training_batch_size"] == 8
        assert run.settings_history[0]["settings"]["fast_workers"] == progress["fast_workers"] == 1
        assert [(p["from_generation"], p["settings"]["check_workers"]) for p in run.settings_history] == [(1, 2)]


def test_replay_reports_each_alternative_with_damaged_evidence(catalog, tmp_path):
    import sqlite3

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    dest = tmp_path / "run"
    with Run(root, dest, "cpu") as run:
        for expr in ["$index", "(to_bigint (to_control $index))"]:
            run.submit(run.page()[0], f"(program (return {expr}))")
        run.drain()
    with sqlite3.connect(dest / "archive.sqlite") as db:
        from conftest import forensic_tables
        forensic_tables(db)
        entry, structure, rule, checked = db.execute(
            "SELECT entry,structure,rule,checked FROM discoveries ORDER BY structure LIMIT 1"
        ).fetchone()
        db.execute("INSERT INTO rules SELECT 'missing-guest','absent',payload FROM rules WHERE id=?", (rule,))
        for rule_id, indices in [("absent", checked), ("missing-guest", checked), (rule, "{")]:
            db.execute("UPDATE discoveries SET rule=?,checked=? WHERE structure=?", (rule_id, indices, structure))
            db.commit()
            p = command("replay", "--catalog", root, "--state", dest, "--entry", entry, ok=False)
            assert p.returncode and sorted(r["outcome"] for r in json.loads(p.stdout)) == ["pass", "unavailable"]

def test_first_verified_entry_and_later_proposal_survive_resume(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in range(1, 5)})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=13) as run:
        for prompt in reversed(run.page()):
            run.submit(prompt, "(program (return $index))")
        run.drain()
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


@pytest.mark.parametrize("legacy", [False, True])
def test_proposal_source_credit_survives_queued_work_and_resume(catalog, tmp_path, legacy):
    import sqlite3
    from oeis_learn.state import saved_status

    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": terms, "A000003": terms[:24]})
    dest = tmp_path / "run"
    identity = "(program (return $index))"
    with Run(root, dest, "cpu") as run:
        full, other, short = run.page()
        run.propose(full, identity, source=None if legacy else "model")
        run.drain(learn=False)
        run.propose(other, identity, source=None if legacy else "independent")
    if legacy:
        with sqlite3.connect(dest / "archive.sqlite") as db:
            db.execute("""UPDATE generations SET
                counts=json_remove(counts,'$.proposal_sources','$.decoded_tokens','$.decoder_steps','$.independent_draw_rate','$.verified_structures'),
                summary=json_remove(summary,'$.proposal_sources','$.decoded_tokens','$.decoder_steps','$.independent_draw_rate','$.verified_structures')""")
    before = saved_status(dest)
    assert (before["independent_draw_rate"], before["verified_structures"]) == (1.0, 1)
    with Run(root, dest, "cpu") as run:
        assert run.progress()["independent_draw_rate"] == 1.0
        assert run.progress()["decoder_steps"] == run.progress()["decoded_tokens"] == 0
        run.drain(learn=False)
        # The second structure passes. Resubmitting the first binding adds no representative.
        run.propose(full, "(program (return (select (lt $index (int 0)) (int 0) $index)))", source="edit")
        run.propose(full, identity, source="independent")
        run.propose(short, identity, source="model")
        run.drain(learn=False)
        progress = run.progress()
        assert progress["solved_full"] == 2 and progress["solved_short"] == 1
        assert len(run.archive.examples[full["entry"]]) == 2
        assert progress["full_matches"] == progress["possible_extensions"] == 3
        sources = progress["proposal_sources"]
        assert sources["edit"] == {"submitted": 1, "first_full_solves": 0}
        for origin in ("model", "independent"):
            assert sources[origin] == {"submitted": 1 if legacy else 2, "first_full_solves": 0 if legacy else 1}
        assert sources["unattributed"] == {"submitted": 2 if legacy else 0, "first_full_solves": 2 if legacy else 0}
    assert saved_status(dest)["proposal_sources"] == sources
    assert saved_status(dest)["verified_structures"] == 4



@pytest.mark.parametrize(("engine", "render_node", "build_status", "solver_workers"), [
    ("docker", "/dev/dri/renderD129", 0, None),
    ("podman", None, 0, None),
    ("podman", "/dev/dri/renderD130", 0, 4),
    ("podman", None, 23, None),
])
def test_documented_container_command_matches_entrypoint_and_cli(tmp_path, engine, render_node, build_status, solver_workers):
    import os
    from pathlib import Path
    import re
    import shlex
    import subprocess
    from unittest.mock import patch

    from oeis_learn import cli

    project = Path(__file__).resolve().parents[1]
    guide = (project / "specs/001-discover-oeis-programs/quickstart.md").read_text()
    blocks = re.findall(r"```bash\n(.*?)\n```", guide, re.S)
    if engine == "podman":
        command, = [s for s in blocks if "scripts/run-hip.sh --detach" in s]
    else:
        command, = [s for s in blocks if re.search(r"^docker ", s, re.M) and "oeis-learn:hip run --catalog" in s]
    catalog, state = tmp_path / "catalog with spaces", tmp_path / "new state"
    catalog.mkdir()
    env = dict(os.environ, OEIS_CATALOG=str(catalog), OEIS_RUN=str(state))
    if engine == "podman":
        # Redirect the guide's workstation paths into the temporary directory.
        for name, lab_path in (("OEIS_CATALOG", "/home/owen/oeis-corpus-001/"),
                               ("OEIS_RUN", "/home/owen/oeis-state")):
            assignment = f"export {name}={lab_path}"
            assert assignment in command
            command = command.replace(assignment, f"export {name}={shlex.quote(env.pop(name))}")
    env.pop("render_node", None)
    env.pop("OEIS_RENDER_NODE", None)
    env.pop("OEIS_FAST_WORKERS", None)
    env.pop("OEIS_SOLVER_WORKERS", None)
    env.pop("OEIS_CHECK_WORKERS", None)
    env.pop("OEIS_PROPOSAL_BATCH_SIZE", None)
    env.pop("OEIS_TRAINING_BATCH_SIZE", None)
    for name in ("OEIS_SOLVER_FIT_SECONDS", "OEIS_ASSESSMENT_DIR", "OEIS_HIP_IMAGE"):
        env.pop(name, None)
    if render_node is not None:
        env["OEIS_RENDER_NODE"] = render_node
    if solver_workers is not None:
        env["OEIS_SOLVER_WORKERS"] = str(solver_workers)
        env.update(OEIS_FAST_WORKERS="3", OEIS_CHECK_WORKERS="4", OEIS_PROPOSAL_BATCH_SIZE="128", OEIS_TRAINING_BATCH_SIZE="16")
        env.update(OEIS_SOLVER_FIT_SECONDS="42.5",
                   OEIS_ASSESSMENT_DIR="/state/capture test")
    env.update(OEIS_CODE_REVISION="previous", OEIS_IMAGE_DIGEST="previous", OEIS_PHASE_TIMING="1")
    binary = tmp_path / engine
    binary.write_text(f"""#!/usr/bin/env bash
if [[ $1 == image && $2 == inspect ]]; then
    if [[ $5 == oeis-learn:hip && $4 == '{{{{.Id}}}}' ]]; then echo sha256:built
    elif [[ $5 == sha256:built && $4 == *org.opencontainers.image.revision* ]]; then echo "$stub_revision"
    else exit 1
    fi
    exit 0
fi
printf '%s\\0' "$@" ''
if [ "$1" = build ]; then exit {build_status}; fi
""")
    binary.chmod(0o755)
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    # Model a pull advancing HEAD without changing the checkout running the tests.
    revision = "a" * 40
    harness = f"""set -u
export stub_revision=before-pull
git() {{
    if [ "$1" = -C ]; then shift 2; fi
    case "$*" in
        pull|"pull --ff-only") export stub_revision={revision} ;;
        "rev-parse HEAD") echo "$stub_revision" ;;
        *) return 1 ;;
    esac
}}
export -f git
stat() {{ echo 100; }}
"""
    result = subprocess.run(["bash", "-c", harness + command], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    calls = [call.split("\0") for call in result.stdout.decode().split("\0\0") if call]
    if engine == "podman":
        build = calls.pop(0)
        assert build == ["build", "--build-arg", f"OEIS_CODE_REVISION={revision}", "-t", "oeis-learn:hip", str(project)]
    assert result.returncode == build_status
    if build_status:
        assert calls == []
        return
    argv, = calls
    image = argv.index("sha256:built" if engine == "podman" else "oeis-learn:hip")
    options = argv[:image]
    assert state.is_dir()
    assert options[options.index("--name") + 1] == env.get("OEIS_CONTAINER", "oeis-discovery")
    assert [options[i+1] for i, arg in enumerate(options) if arg == "--device"] == ["/dev/kfd", render_node or "/dev/dri/renderD128"]
    if engine == "podman":
        assert "--detach" in options
        assert [options[i+1] for i, arg in enumerate(options) if arg == "-e"] == [
            "OEIS_HISTORY_DIR=/history", f"OEIS_CODE_REVISION={revision}", "OEIS_IMAGE_DIGEST=sha256:built"]
        assert "--runtime=crun" in options and "--userns=keep-id" in options
        assert [arg for arg in options if arg.startswith("--group-add")] == ["--group-add=keep-groups"]
        assert not any(arg == "--user" or arg.startswith("--user=") for arg in options)
    else:
        assert options[options.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
        assert [options[i+1] for i, arg in enumerate(options) if arg == "--group-add"] == ["100", "100"]
    mounts = [options[i+1] for i, arg in enumerate(options) if arg == "--mount"]
    assert sorted(mounts) == sorted([f"type=bind,src={catalog},dst=/catalog,readonly",
        f"type=bind,src={state},dst=/state", f"type=bind,src={state}.history,dst=/history"])
    assert state.with_name(state.name + ".history").is_dir()
    dockerfile = (project / "Dockerfile").read_text()
    assert json.loads(re.search(r"^ENTRYPOINT (.+)$", dockerfile, re.M)[1]) == ["oeis-learn"]
    with patch("oeis_learn.run.dispatch_command", return_value=0) as dispatch:
        assert cli.main(argv[image+1:]) == 0
        args = dispatch.call_args.args[0]
        assert (args.command, args.catalog, args.state, args.device) == ("run", "/catalog", "/state", "hip")
        assert args.auto_workers == (solver_workers is None)
        assert args.fast_workers == (3 if solver_workers is not None else None)
        assert args.solver_workers == solver_workers
        assert args.archive_transfer == args.cross_target_matching == (engine == "podman")
        assert args.check_workers == (4 if solver_workers is not None else None)
        assert args.proposal_batch_size == (128 if solver_workers is not None else 64)
        assert args.training_batch_size == (16 if solver_workers is not None else (32 if engine == "podman" else 8))
        assert args.run_seconds is None
        assert args.log_progress == (engine == "podman")
        assert args.assessment_dir == ("/state/capture test" if solver_workers else None)
        assert args.solver_fit_seconds == (42.5 if solver_workers else 30.0)


def test_workstation_wrapper_reuses_only_a_matching_pinned_image(tmp_path):
    import os
    from pathlib import Path
    import subprocess

    repo = Path(__file__).resolve().parents[1]
    (tmp_path / "catalog").mkdir()
    stub = tmp_path / "podman"
    stub.write_text('''#!/usr/bin/env bash
case "$1" in
  image)
    if [[ $4 == '{{.Id}}' ]]; then echo sha256:fixed; else echo "$TEST_IMAGE_REVISION"; fi ;;
  --runtime=crun) printf '%s\\n' "$@" ;;
  *) exit 99 ;;
esac
''')
    stub.chmod(0o755)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_CATALOG=str(tmp_path / "catalog"),
               OEIS_RUN=str(tmp_path / "state"), OEIS_HIP_IMAGE="test:immutable", TEST_IMAGE_REVISION=head)
    first = subprocess.run([repo / "scripts/run-hip.sh", "--detach"], env=env, text=True, capture_output=True, check=True)
    assert "sha256:fixed\nrun\n" in first.stdout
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


def test_same_band_reports_completion_and_partial_separately(catalog, tmp_path):
    from oeis_learn.state import replay, saved_status

    pairs = [(n, n) for n in range(100)]
    root = catalog({"A000001": pairs, "A000002": [*pairs, (100, -1)]})
    destination = tmp_path / "state"
    with Run(root, destination, "cpu", solver_workers=1, check_workers=1) as run:
        for prompt in run.page():
            run.submit(prompt, "(program (return $index))")
        run.drain()
        assert run.archive.entry_ids == ["A000001"]
    for entry, expected in [("A000001", "source_end"), ("A000002", "mismatch")]:
        item, = saved_status(destination, entry)["qualifications"]
        q = item["qualification"]
        assert q["band"] == "100-999" and q["matched"] == 100
        assert q["stop_reason"] == expected
        assert item["representative"] == (expected == "source_end")
        actual, = replay(root, destination, entry)
        assert actual["stop_reason"] == expected and actual["first_failure"] == q["first_failure"]
