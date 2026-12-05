import copy
import json
import subprocess
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_maintenance_continuation_requires_an_idle_writer_and_the_same_checkpoint(catalog, tmp_path):
    import fcntl
    import os
    import shutil

    repo, report, state = (tmp_path / name for name in ("checkout", "report", "state"))
    for path in (repo / "assessment", report, state):
        path.mkdir(parents=True)
    launcher = repo / "assessment/spec002-hip-handoff.sh"
    shutil.copy2(SCRIPTS.parent / "assessment" / launcher.name, launcher)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "add", "assessment"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "handoff"], cwd=repo, check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    image = "sha256:" + "b" * 64
    cat = catalog({})
    mounts = [dict(Source=str(state), Destination="/state", RW=True),
              dict(Source=str(cat), Destination="/catalog", RW=False)]
    saved = dict(save_generation=81, discovery_policy="baseline", catalog_revision="pinned-fixture",
                 source_revision=revision, checkpoint_digest="a" * 64)
    (state / "archive.sqlite").write_bytes(b"fixture")
    (report / "source-revision").write_text(revision)
    (report / "build.iid").write_text(image)
    (report / "maintenance-end.json.exit").write_text("0")
    (report / "maintenance-end.json").write_text(json.dumps(saved))
    (report / "maintenance-end.json.container").write_text(json.dumps(dict(Mounts=mounts)))
    # Same generation and settings with a different checkpoint must stop before panel freeze.
    (state / "status.json").write_text(json.dumps(dict(saved, checkpoint_digest="c" * 64)))
    podman = tmp_path / "podman"
    podman.write_text("""#!/usr/bin/env bash
case "$*" in
  "container exists "*) exit 1 ;;
  "image inspect --format {{.Id}} "*) echo "$TEST_IMAGE" ;;
  "image inspect "*|*"print(_native.build_revision())"*) echo "$SPEC002_COMMIT" ;;
  *"torch.cuda.is_available()"*) exit 0 ;;
  *"oeis-learn "*" status --state "*) cat "$OEIS_RUN/status.json" ;;
  *) echo "unexpected operation: $*" >&2; exit 99 ;;
esac
""")
    podman.chmod(0o755)
    env = dict(os.environ, SPEC002_COMMIT=revision, TEST_IMAGE=image, OEIS_RUN=str(state),
               OEIS_CATALOG=str(cat), PATH=f"{tmp_path}:{os.environ['PATH']}")
    args = [launcher, "--continue-from", report]
    with (state / "writer.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        busy = subprocess.run(args, env=env, capture_output=True, text=True)
    assert busy.returncode == 1 and "A writer owns" in busy.stderr
    stale = subprocess.run(args, env=env, capture_output=True, text=True)
    assert stale.returncode == 1 and "differs from the maintenance endpoint" in stale.stderr
    assert not (report / "criteria.json").exists()


def test_discovery_rates_keep_zeroes_and_require_raw_counters_at_both_endpoints():
    def status(generation, seconds, original, recipient, proposals, checks):
        return dict(save_generation=generation, elapsed_seconds=seconds, run_id="G58-fixture",
                    solved_full=original + recipient, solved_short=4, catalog_revision="pinned-fixture",
                    independent_draw_rate=1, decoded_tokens=1000 * generation,
                    decoder_steps=50 * generation, worker_failures=0, model_version=10 * generation,
                    solver_capacity_skips=2 * generation, solver_capacity_recoveries=generation,
                    strategy_metrics=dict(start_generation=1, first_full_by_route=dict(
                        original=original, cross_target=recipient, unknown=0)),
                    matching_metrics=dict(checks_completed=checks), proposal_sources={
                        op: dict(submitted=proposals if op == "model" else 0)
                        for op in ("model", "independent", "edit", "archive_transfer", "unattributed")
                    })

    def compare(left, right):
        data = "\n".join(map(json.dumps, [left, right]))
        return json.loads(subprocess.check_output(["jq", "-csf", str(SCRIPTS / "compare-status.jq")],
                                                  input=data, text=True))

    g44 = status(44, 0, 20, 30, 1_000_000, 400_000)
    g51 = status(51, 25589.282, 92, 96, 43_249_009, 11_154_985)
    g58 = status(58, 51217.745, 140, 122, 84_047_182, 21_690_367)
    for before, after, expected in [(g44, g51, (19.41, 3.27, 72, 66)), (g51, g58, (10.39, 1.81, 48, 26))]:
        data = compare(before, after)
        assert expected == (round(data["full_per_hour"], 2), round(data["full_per_million_submissions"], 2),
                            data["first_full_by_route"]["original"], data["first_full_by_route"]["cross_target"])
    for data in (compare(dict(g44, matching_metrics={}), g51), compare(g44, dict(g51, matching_metrics={}))):
        assert data["matching"]["checks_completed"] is data["matching"]["first_full_per_completed_audit"] is None
        assert data["recipient_full_per_hour"] > 0
    for left, right in ((dict(g44, strategy_metrics={}), g51), (g44, dict(g51, strategy_metrics={})),
                        (g44, dict(g51, strategy_metrics=dict(start_generation=1, first_full_by_route=dict(
                            original=92, unknown=0))))):
        data = compare(left, right)
        assert data["original_full_per_hour"] is data["recipient_full_per_hour"] is None
        assert data["new_full"] == 138 and data["matching"]["checks_completed"] == 10_754_985
    assert compare(dict(g44, proposal_sources={}), g51)["full_per_million_submissions"] is None
    assert compare(g44, dict(g51, proposal_sources={}))["full_per_million_submissions"] is None
    assert compare(g44, dict(g51, elapsed_seconds=0))["full_per_hour"] is None

    affected = {
        "decoded_tokens": ("tokens_per_second", "mean_active_rows"),
        "decoder_steps": ("mean_active_rows",),
        "worker_failures": ("worker_failures",),
        "solver_capacity_skips": ("skips_per_second", "skips_per_1000_submissions"),
        "solver_capacity_recoveries": ("solver_capacity_recoveries", "recoveries_per_1000_submissions"),
        "model_version": ("updates_per_1000_model_proposals",),
    }
    measured = compare(g44, g51)
    for counter, metrics in affected.items():
        assert all(measured[metric] is not None for metric in metrics)
        for endpoint in (0, 1):
            window = [dict(g44), dict(g51)]
            del window[endpoint][counter]
            result = compare(*window)
            assert all(result[metric] is None for metric in metrics)
            assert round(result["full_per_hour"], 2) == 19.41
    for endpoint in (0, 1):
        window = copy.deepcopy([g44, g51])
        del window[endpoint]["proposal_sources"]["model"]["submitted"]
        result = compare(*window)
        assert result["updates_per_1000_model_proposals"] is None
        assert result["skips_per_1000_submissions"] is result["recoveries_per_1000_submissions"] is None
        assert result["full_per_hour"] == measured["full_per_hour"]

    zero = compare(g44, dict(g44, save_generation=45, elapsed_seconds=10))
    assert zero["new_full"] == zero["new_short"] == zero["full_per_hour"] == zero["original_full_per_hour"] == 0
    assert zero["full_per_million_submissions"] is zero["matching"]["first_full_per_completed_audit"] is None
    assert zero["tokens_per_second"] == zero["worker_failures"] == zero["solver_capacity_recoveries"] == 0
    assert zero["mean_active_rows"] is zero["updates_per_1000_model_proposals"] is None


def test_missing_lifetime_breakdowns_do_not_hide_measured_discovery_rates():
    def status(generation, full, checks):
        return dict(save_generation=generation, elapsed_seconds=generation * 60, solved_full=full,
                    independent_draw_rate=1, strategy_metrics=dict(
                        start_generation=25, first_full_by_route=dict(original=full - 10, cross_target=0, unknown=10),
                        by_strategy=dict(unknown=dict(first_full=10), model=dict(first_full=full - 10, submitted=full * 10))),
                    matching_metrics=dict(checks_completed=checks, same_probes=checks * 2,
                                          alternate_probes=checks, exact_hits=checks * 3),
                    proposal_sources=dict(model=dict(submitted=full * 10, first_full_solves=full - 10),
                                          unattributed=dict(submitted=500, first_full_solves=10),
                                          **{op: dict(submitted=0, first_full_solves=0)
                                             for op in ("independent", "edit", "archive_transfer")}))

    def compare(before, after):
        return json.loads(subprocess.check_output(["jq", "-csf", str(SCRIPTS / "compare-status.jq")],
                          input="\n".join(map(json.dumps, [before, after])), text=True))

    opening, ending = status(44, 50, 30), status(51, 58, 36)
    del opening["strategy_metrics"]["by_strategy"]["unknown"]
    tags = compare(opening, ending)
    assert tags["original_full_per_hour"] > 0
    assert tags["strategies"]["unknown"]["first_full"] is None
    assert tags["strategies"]["model"]["first_full"] == 8

    missing_tags = compare(dict(opening, strategy_metrics=None), ending)
    assert missing_tags["full_per_hour"] == tags["full_per_hour"]
    assert missing_tags["original_full_per_hour"] is None
    assert missing_tags["strategies"]["model"]["first_full"] is None

    missing_sources = compare(dict(opening, proposal_sources=None), ending)
    assert missing_sources["new_full"] == 8
    assert missing_sources["full_per_million_submissions"] is None
    assert missing_sources["proposal_sources"]["model"]["submitted"] is None
    no_sources = compare(dict(opening, proposal_sources=None), dict(ending, proposal_sources=None))
    assert no_sources["proposal_sources"]["model"]["submitted"] is None

    del opening["matching_metrics"]["same_probes"]
    matching = compare(opening, ending)["matching"]
    assert matching["checks_completed"] == 6
    assert matching["exact_hits_per_probe"] is None


def test_first_tagged_publication_accounts_for_legacy_unknown_solves():
    before = dict(save_generation=24, elapsed_seconds=100, solved_full=10)
    after = dict(save_generation=25, elapsed_seconds=200, solved_full=13, strategy_metrics=dict(
        start_generation=25, by_strategy=dict(unknown=dict(first_full=10),
                                          model=dict(first_full=3, submitted=100))))
    row = json.loads(subprocess.check_output(["jq", "-csf", str(SCRIPTS / "compare-status.jq")],
                     input="\n".join(map(json.dumps, [before, after])), text=True))
    assert row["strategies"]["unknown"]["first_full"] == 0
    assert row["strategies"]["model"]["first_full"] == 3


@pytest.mark.parametrize(("change", "diagnostic"), [
    ({}, None),
    ({"elapsed_seconds": 159.5}, "before the requested"),
    ({"proposal_batch_size": 32}, "saved settings differ"),
    ({"solver_workers": 2}, "saved settings differ"),
    ({"save_generation": 1}, "later completed checkpoint"),
    ({"solved_full": 2}, "counters went backwards"),
])
def test_timed_comparison_accepts_only_a_matching_completed_interval(change, diagnostic):
    before = dict(save_generation=1, elapsed_seconds=100, solved_full=3, decoded_tokens=0, decoder_steps=0)
    after = dict(save_generation=2, elapsed_seconds=160, solved_full=4, decoded_tokens=100,
                 decoder_steps=25, proposal_batch_size=16, solver_workers=8)
    after.update(change)
    args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "16", "--arg", "workers", "8",
            "-f", str(SCRIPTS / "compare-status.jq")]
    result = subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after),
                            text=True, capture_output=True)
    if diagnostic:
        assert result.returncode and diagnostic in result.stderr and not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        assert (row["full_per_hour"], row["mean_active_rows"]) == (60, 4)
        assert row["updates_per_1000_model_proposals"] is None


def test_proposal_deferral_interval_including_legacy_and_zero():
    before = dict(save_generation=4, elapsed_seconds=100, solved_full=3,
                  proposal_deferrals_from_generation=2, proposal_deferrals=6, proposal_deferral_seconds=7)
    after = dict(before, save_generation=5, elapsed_seconds=160, proposal_deferrals=9, proposal_deferral_seconds=22)

    def compare(left, right):
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")],
                              input="\n".join(map(json.dumps, (left, right))), text=True, capture_output=True)

    row = json.loads(compare(before, after).stdout)
    fields = ("proposal_deferrals", "proposal_deferral_seconds", "proposal_deferral_fraction")
    assert [row[k] for k in fields] == [3, 15, .25]
    idle = dict(after, proposal_deferrals=6, proposal_deferral_seconds=7)
    row = json.loads(compare(before, idle).stdout)
    assert [row[k] for k in fields] == [0, 0, 0]
    legacy = {k: v for k, v in before.items() if not k.startswith("proposal_deferral")}
    for left in (legacy, dict(before, proposal_deferrals_from_generation=1)):
        row = json.loads(compare(left, after).stdout)
        assert all(row[k] is None for k in fields) and row["seconds"] == 60
    assert "went backwards" in compare(before, dict(after, proposal_deferral_seconds=5)).stderr


def test_deferral_depth_interval_uses_sample_deltas_and_covers_first_measured_window():
    old = dict(from_generation=4, samples=9, totals=dict(fast=99, visible=495, admit=540))
    new = dict(from_generation=4, samples=12, totals=dict(fast=129, visible=645, admit=720))
    before = dict(save_generation=5, elapsed_seconds=100, solved_full=3, proposal_deferral_depths=old)
    after = dict(before, save_generation=6, elapsed_seconds=160, proposal_deferral_depths=new)

    def compare(left, right):
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")],
                              input="\n".join(map(json.dumps, (left, right))), text=True, capture_output=True)

    def depths(left, right):
        return json.loads(compare(left, right).stdout)["proposal_deferral_depths"]

    assert depths(before, after) == dict(samples=3, mean=dict(fast=10, visible=50, admit=60))
    assert depths(before, dict(after, proposal_deferral_depths=old)) == dict(
        samples=0, mean=dict(fast=None, visible=None, admit=None))
    del before["proposal_deferral_depths"]
    first = dict(after, proposal_deferral_depths=dict(new, from_generation=6))
    assert depths(before, first) == dict(samples=12, mean=dict(fast=10.75, visible=53.75, admit=60))
    assert depths(dict(before, save_generation=4), first) is None
    assert depths(before, dict(after, proposal_deferral_depths=None)) is None
    before["proposal_deferral_depths"] = old
    assert depths(before, first) is None
    assert "went backwards" in compare(before, dict(after, proposal_deferral_depths=dict(new, samples=8))).stderr


def test_draw_readout_uses_interval_counts_and_checks_realized_rate():
    before = dict(save_generation=6, elapsed_seconds=200, solved_full=9, solved_short=2,
                  sequences_solved=11, verified_structures=16, model_version=8, solver_capacity_skips=0)
    after = dict(save_generation=7, elapsed_seconds=260, solved_full=12, solved_short=4,
                 sequences_solved=16, verified_structures=24, model_version=10,
                 proposal_batch_size=64, solver_workers=8, solver_capacity_skips=80, solver_capacity_recoveries=8,
                 independent_draw_rate=0.5, proposal_sources={
                     "model": {"submitted": 400, "first_full_solves": 2},
                     "independent": {"submitted": 200, "first_full_solves": 0},
                     "edit": {"submitted": 200, "first_full_solves": 1},
                     "unattributed": {"submitted": 9000, "first_full_solves": 9},
                 })
    def compare(rate):
        args = ["jq", "-ces", "--arg", "seconds", "60", "--arg", "width", "64", "--arg", "workers", "8",
                "--arg", "rate", str(rate), "-f", str(SCRIPTS / "compare-status.jq")]
        return subprocess.run(args, input=json.dumps(before) + "\n" + json.dumps(after), text=True, capture_output=True)

    row = json.loads(compare(0.5).stdout)
    assert (row["start_generation"], row["end_generation"], row["new_short"], row["new_full"]) == (6, 7, 2, 3)
    assert (row["new_structures"], row["additional_structures"], row["independent_per_model"]) == (8, 3, 0.5)
    assert row["skips_per_1000_submissions"] is row["updates_per_1000_model_proposals"] is None
    assert row["solver_capacity_recoveries"] is row["recoveries_per_1000_submissions"] is None
    before["solver_capacity_recoveries"] = 9
    assert "went backwards" in compare(0.5).stderr
    before["solver_capacity_recoveries"] = 6
    resumed = json.loads(compare(0.5).stdout)
    assert (resumed["solver_capacity_recoveries"], resumed["recoveries_per_1000_submissions"]) == (2, None)
    assert row["proposal_sources"]["unattributed"] == {"submitted": 0, "first_full_solves": 0}
    assert "saved independent draw rate differs" in compare(1).stderr
    after["proposal_sources"]["independent"]["submitted"] = 399
    assert "binomial" in compare(0.5).stderr
    after["independent_draw_rate"] = 1
    assert "one independent draw" in compare(1).stderr


def test_training_interval_counts_completed_examples_steps_pages_and_cpu_time():
    old = dict(from_generation=4, examples=80, optimizer_steps=10, released_pages=12,
               result_cpu_seconds=7, proposal_cpu_seconds=5, feature_prep_cpu_seconds=3)
    new = dict(old, examples=128, optimizer_steps=13, released_pages=18,
               result_cpu_seconds=9.5, proposal_cpu_seconds=9, feature_prep_cpu_seconds=4)
    before = dict(save_generation=4, elapsed_seconds=100, solved_full=3, training_metrics=old)
    after = dict(before, save_generation=5, elapsed_seconds=110, training_batch_size=16, training_metrics=new)

    def compare(left, right):
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")],
                              input="\n".join(map(json.dumps, (left, right))), text=True, capture_output=True)

    row = json.loads(compare(before, after).stdout)
    assert row["training_batch_size"] == 16
    assert row["training"] == dict(examples=48, optimizer_steps=3, released_pages=6,
                                   result_cpu_seconds=2.5, proposal_cpu_seconds=4, feature_prep_cpu_seconds=1,
                                   examples_per_second=4.8, examples_per_page=8, examples_per_step=16,
                                   optimizer_steps_per_second=.3)
    idle = json.loads(compare(before, dict(after, training_metrics=old)).stdout)["training"]
    assert idle["examples_per_second"] == 0 and idle["examples_per_page"] is None and idle["examples_per_step"] is None
    for baseline in (None, dict(old, from_generation=1), dict(old, feature_prep_cpu_seconds=None)):
        assert json.loads(compare(dict(before, training_metrics=baseline), after).stdout)["training"] is None
    assert "went backwards" in compare(before, dict(after, training_metrics=dict(new, examples=79))).stderr


@pytest.mark.parametrize(("counts", "seconds", "rate", "reason"), [
    ([10, 11, 11, 10], [60]*4, 0.5, "two_wins_and_pooled_gain"),  # Exact 10% boundary.
    ([0, 1, 2, 0], [60]*4, 0.5, "two_wins_and_pooled_gain"),
    ([0, 0, 0, 0], [60]*4, 1, "half_did_not_win_both_pairs"),
    ([10, 30, 10, 11], [60]*4, 1, "half_did_not_win_both_pairs"),
    ([20, 21, 22, 20], [60]*4, 1, "pooled_gain_below_10_percent"),
    ([1, 15, 11, 100], [60, 600, 60, 600], 1, "pooled_gain_below_10_percent"),
])
def test_draw_rate_selection_pools_elapsed_time(counts, seconds, rate, reason):
    settings = [("A", 1, 6), ("A", 0.5, 6), ("B", 0.5, 8), ("B", 1, 8)]
    rows = [dict(pair=p, independent_draw_rate=r, start_generation=g, new_full=n, seconds=s, outcome="completed")
            for (p, r, g), n, s in zip(settings, counts, seconds, strict=True)]
    raw = "\n".join(map(json.dumps, rows))
    result = subprocess.run(["jq", "-cesf", str(SCRIPTS / "select-draw-rate.jq")],
                            input=raw, text=True, capture_output=True, check=True)
    decision = json.loads(result.stdout)
    assert (decision["independent_draw_rate"], decision["reason"]) == (rate, reason)
    assert decision["half_rate"]["new_full"] == counts[1] + counts[2]


def test_live_strategy_interval_uses_distinct_ids_and_real_exposure(catalog, tmp_path):
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    entries = {"A000001": [(n, n + 1) for n in range(100)], "A000002": [(n, n) for n in range(100)]}
    root, dest = catalog(entries), tmp_path / "state"
    with Run(root, dest, "cpu"):
        pass
    before = saved_status(dest)
    with Run(root, dest, "cpu", cross_target_matching=True) as run:
        a, b = run.page()
        run.submit(a, "(program (return $index))", source="independent")
        run.drain()
        run.submit(b, "(program (return $index))", source="model")
        run.drain()
    after = saved_status(dest)

    def compare(left, right, *opts):
        raw = "\n".join(map(json.dumps, (left, right)))
        return subprocess.run(["jq", "-ces", *opts, "-f", str(SCRIPTS / "compare-status.jq")],
                              input=raw, text=True, capture_output=True)

    row = json.loads(compare(before, after).stdout)
    independent = row["strategies"]["independent"]
    assert independent["first_full_cross_target"] == independent["submitted_20"] == 1
    assert independent["first_full_per_million_submissions"] == 1_000_000
    assert independent["original_20_per_completed_score"] == 0
    assert row["strategies"]["model"]["original_20_per_submission"] == 1
    assert row["strategies"]["model"]["first_full"] == 0
    assert row["strategies"]["model"]["full_coverage"] == 1
    assert row["strategies"]["transfer_refit"]["original_20_per_submission"] is None
    assert row["matching"]["indexed_id_coverage"] == row["matching"]["first_full_per_completed_audit"] == 1
    assert row["matching"]["checks_completed_per_second"] == 1 / row["seconds"]
    assert sum(op["first_full"] for op in row["strategies"].values()) == row["new_full"] == 1
    assert row["strategies"]["cross_target"]["contributed_full"] == 1
    assert row["settings"][0]["settings"]["cross_target_matching"] and not row["mixed_settings"]
    assert row["training"]["examples"] == row["training"]["optimizer_steps"] == 1
    assert "training settings" in compare(before, after, "--arg", "training", "16").stderr
    assert "checker settings" in compare(before, after, "--arg", "checkers", "4").stderr
    with Run(root, dest, "cpu"):
        pass
    assert json.loads(compare(before, saved_status(dest)).stdout)["mixed_settings"]
    assert "training settings" in compare(before, saved_status(dest), "--arg", "training", "8").stderr
    assert "checker settings" in compare(before, saved_status(dest), "--arg", "checkers", "2").stderr
    assert "revisions differ" in compare(dict(before, catalog_revision="different"), after).stderr


@pytest.mark.parametrize("has_training_metrics", [True, False])
def test_lab_window_upgrades_and_measures_the_same_state(catalog, tmp_path, monkeypatch, has_training_metrics):
    import os
    from oeis_learn.state import Archive, saved_status
    from oeis_learn.run import Run

    root = catalog({"A000001": [(n, n) for n in range(100)]})
    state = tmp_path / "saved state"
    publish = Archive.publish
    def legacy(archive, bundle, progress, elapsed):
        del progress["proposal_deferral_depths"]
        if not has_training_metrics:
            del progress["training_metrics"]
        publish(archive, bundle, progress, elapsed)
    with monkeypatch.context() as patch:
        patch.setattr(Archive, "publish", legacy)
        with Run(root, state, "cpu") as run:
            run.submit(run.page()[0], "(program (return $index))")
            run.drain()
    initial = saved_status(state)

    # Stand in for Podman and the render device. Use the installed CLI, real
    # learner, archives and comparison on CPU for the baseline and both settings.
    podman = tmp_path / "podman"
    podman.write_text("""#!/usr/bin/env python3
import os, sys
if sys.argv[1] == 'image':
    print('pinned-test-image')
    sys.exit(0)
args = sys.argv[sys.argv.index('pinned-test-image') + 1:]
paths = {'/state': os.environ['OEIS_RUN'], '/catalog': os.environ['OEIS_CATALOG'], 'hip': 'cpu'}
os.execvp('oeis-learn', ['oeis-learn', *(paths.get(arg, arg) for arg in args)])
""")
    podman.chmod(0o755)
    render = tmp_path / "test-render-node"
    render.touch()
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", OEIS_CATALOG=str(root),
               OEIS_RUN=str(state), OEIS_RENDER_NODE=str(render), OEIS_SOLVER_WORKERS="16", OEIS_FAST_WORKERS="2")
    previous = None
    for size in (16, 32):
        result = subprocess.run(["bash", str(SCRIPTS / "measure-hip-window.sh"), "64", "8", "1"],
                                env=dict(env, OEIS_TRAINING_BATCH_SIZE=str(size)), capture_output=True, text=True, check=True)
        output, = (state / "throughput").glob(f"w64-c8-t{size}-*")
        before, after = [json.loads((output / name).read_text()) for name in ("before.json", "after.json")]
        metrics = json.loads(result.stdout)
        assert metrics == json.loads((output / "metrics.json").read_text())
        assert metrics["image_id"] == "pinned-test-image" and metrics["mean_gpu_busy_pct"] is None
        assert metrics["fast_workers"] == 2
        assert (metrics["proposal_batch_size"], metrics["check_workers"], metrics["solver_workers"]) == (64, 8, 16)
        assert metrics["training_batch_size"] == size and metrics["training"]["optimizer_steps"] >= 0
        assert metrics["proposal_deferral_fraction"] is not None and not metrics["mixed_settings"]
        assert metrics["proposal_deferral_depths"]["samples"] >= 0
        assert (output / "baseline.jsonl").exists() == (previous is None and not has_training_metrics)
        if previous is None:
            assert metrics["start_generation"] == (1 if has_training_metrics else 2)
        else:
            assert before == previous
        assert initial["run_id"] == before["run_id"] == after["run_id"]
        assert before["solved_full"] == after["solved_full"] == 1
        previous = after


def test_recipient_and_failure_counters_require_coverage():
    opening = dict(save_generation=95, elapsed_seconds=20, solved_full=3)
    general = dict(submitted=10, completed=8, first_full=2)
    audits = dict(from_generation=96, general=general, reserved=dict(submitted=2, completed=0, first_full=0))
    ending = dict(opening, save_generation=96, elapsed_seconds=60, recipient_audits=audits,
                  worker_failure_causes=dict(from_generation=96, solver_wall_timeout=2))

    def compare(before, after):
        return subprocess.run(["jq", "-cesf", str(SCRIPTS / "compare-status.jq")], text=True,
                              input=json.dumps(before) + "\n" + json.dumps(after), capture_output=True)

    first = json.loads(compare(opening, ending).stdout)
    assert first["recipient_audits"]["general"] == dict(general, first_full_per_1000_audits=250)
    assert first["recipient_audits"]["reserved"]["first_full_per_1000_audits"] is None
    assert first["worker_failure_causes"] == dict(solver_wall_timeout=2)
    early = json.loads(compare(dict(opening, save_generation=94), ending).stdout)
    assert early["worker_failure_causes"] is None and early["recipient_audits"]["general"] is None
    missing = dict(opening, recipient_audits={"from_generation": 96})
    assert json.loads(compare(missing, ending).stdout)["recipient_audits"]["general"] is None
    previous = dict(opening, recipient_audits=dict(audits, general=dict(general, completed=9)))
    assert "went backwards" in compare(previous, ending).stderr
