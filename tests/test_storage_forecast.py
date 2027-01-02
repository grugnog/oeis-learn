"""Operator forecasts never participate in a migration receipt or capacity guard."""

import json
import sys
from copy import deepcopy

import pytest

from oeis_learn import migration
from oeis_learn.migration_capacity import IMPORT_PHASES
from oeis_learn.migration_io import Progress
from scripts import storage_forecast


def matched():
    estimate = dict(source=dict(run_id="r", generation=5, checkpoint_digest="1"*64),
                    build="a", policy="p", target_revision="c", layout="parquet",
                    requested_storage=dict(rows=128, shard_groups=8), sample=dict(events=1000),
                    volumes={"data": dict(roles=["work"], free=5000, reserve=100),
                             "logs": dict(roles=["stage"], free=6000, reserve=200)})
    inputs = storage_forecast.template(estimate)
    for device in inputs["devices"].values():
        device.update(conversion=4400, next_save=4500)
    clocks = inputs["duration"]
    clocks.update(spent=80, resumed=True, excluded_operator_wait=1800)
    clocks["phases"] = {name: dict(seconds=[10, 12]) for name in IMPORT_PHASES}
    clocks["phases"]["publication"] = dict(total=1000, completed=100, early=[9, 10], late=[1, 2])

    def cut(i):
        def device(free):
            return dict(free=free-100*i, allocated=100*i, categories={"discovery": {"allocated": 100*i}})
        return dict(source=inputs["pins"]["source"], run="r", policy="p", build="a", catalog="c", layout="parquet",
                    mix="ordinary", phase="retired", vanished=0, end_ns=i*3600*10**9,
                    volumes={"data": device(4000), "logs": device(3500)},
                    work=dict(events=i*1000, saves=i, active_seconds=i*3600))

    inputs["training"] = dict(mix="ordinary", cuts=[cut(1), cut(2), cut(3)],
                              peaks=[dict(data=260, logs=240), dict(data=320, logs=350)],
                              bursts=[dict(data=20, logs=10), dict(data=10, logs=50)])
    return estimate, inputs


def test_matched_intervals_budget_growth_rotation_and_burst_once():
    estimate, inputs = matched()
    report = storage_forecast.forecast(estimate, inputs)
    assert not report["review"]
    assert report["migration"]["upper_hours"] == pytest.approx((80+900+12*(len(IMPORT_PHASES)-1))/3600)
    training = report["training"]
    assert training["status"] == "fit" and training["hours"] == 24
    assert training["limiting"] == "logs" and training["crossing_hours"] == 29
    assert training["volumes"]["logs"]["next_save_margin"] == 2800
    assert training["volumes"]["logs"]["per_unit"]["events"] == .1
    inputs["training"]["hours"] = 30
    assert storage_forecast.forecast(estimate, inputs)["training"]["status"] == "insufficient"
    inputs["devices"]["data"]["next_save"] = 4950
    report = storage_forecast.forecast(estimate, inputs)
    assert report["migration"]["conversion"] == "fit" and report["migration"]["next_save"] == "insufficient"
    assert report["review"]


def test_incomplete_or_unmatched_forecasts_keep_review_open():
    estimate, inputs = matched()
    for change in (lambda i: i["training"]["cuts"].pop(),
                   lambda i: i["training"]["cuts"][1].update(mix="burst"),
                   lambda i: i["training"]["cuts"][1].update(source="b"*64),
                   lambda i: i["training"]["cuts"][1]["volumes"]["logs"].pop("free"),
                   lambda i: i["training"]["bursts"][0].pop("logs"),
                   lambda i: i["training"]["peaks"].clear(),
                   lambda i: i["training"]["cuts"][1].update(layout="sqlite"),
                   lambda i: i["pins"].update(generation=6),
                   lambda i: i["pins"]["storage"].update(rows=64)):
        bad = deepcopy(inputs)
        change(bad)
        report = storage_forecast.forecast(estimate, bad)
        assert report["review"] and report["training"]["status"] == "unknown"
    inputs["duration"]["spent"] = 48*3600
    assert "48 hours" in str(storage_forecast.forecast(estimate, inputs)["reasons"])
    del inputs["duration"]["phases"]["cold_restore"]
    report = storage_forecast.forecast(estimate, inputs)
    assert report["review"] and report["migration"]["remaining_upper_s"] is None


def test_operator_progress_rechecks_prefix_budget_and_mix(tmp_path, monkeypatch, capsys):
    estimate, inputs = matched()
    report = storage_forecast.forecast(estimate, inputs)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(report))
    monkeypatch.setenv("OEIS_MIGRATION_FORECAST", str(path))
    progress = Progress(True, interval=0)
    progress.load_forecast(estimate, True)
    progress.begin("capacity")
    row = json.loads(capsys.readouterr().err)
    assert row["measured_forecast"]["training"]["limiting"] == "logs"
    assert row["prior_machine_s"] == 80 and row["excluded_operator_wait_s"] == 1800
    assert "unknown_phases" in row
    progress.begin("preparing_evidence", last_committed_ordinal=100)
    assert progress.forecast_fields(70)["estimate_remaining_s"] == 900+12*(len(IMPORT_PHASES)-1)-70
    progress.update(120, 1000, prefix_pairs=12000, reusable=100, last_committed_ordinal=100)
    progress.update(140, 1000, prefix_pairs=40000, reusable=120, last_committed_ordinal=140)
    assert progress.committed == 140 and progress.forecast_fields(90)["operator_review"]
    assert progress.forecast_fields(90)["unknown_phases"] == ["changed publication mix"]
    estimate["volumes"]["data"]["free"] = 2000
    progress.load_forecast(estimate, True)
    assert progress.forecast["conversion"] == "insufficient"
    progress.begin("preparing_evidence", last_committed_ordinal=200)
    assert progress.forecast_fields(80)["unknown_phases"] == ["changed restart prefix"]
    progress.load_forecast(estimate, False)
    assert progress.forecast_fields(80)["operator_review"]
    estimate["source"]["generation"] += 1
    progress.load_forecast(estimate, True)
    assert progress.forecast_fields(80)["operator_review"]


def test_stopped_estimate_cli_and_staged_progress(tmp_path, stopped_publication, monkeypatch, capsys):
    old = stopped_publication
    pytest.importorskip("pyarrow.parquet")
    options = dict(stage=tmp_path/"stage", rows=128, shard_groups=8)
    estimate = migration.migrate(old.state, old.catalog, tmp_path/"new", estimate=True, **options)
    assert estimate["layout"] == "parquet"
    assert estimate["requested_storage"].items() >= dict(layout="parquet", rows=128, shard_groups=8).items()
    local = estimate["volumes"][str(tmp_path.stat().st_dev)]
    assert {"work", "stage"} <= set(local["roles"])
    assert not options["stage"].exists() and not (tmp_path/"new").exists()
    base = tmp_path/"estimate.json"
    base.write_text(json.dumps(estimate))
    monkeypatch.setattr(sys, "argv", ["storage_forecast", str(base), "--template"])
    storage_forecast.main()
    inputs = json.loads(capsys.readouterr().out)
    for name in IMPORT_PHASES:
        inputs["duration"]["phases"][name] = dict(seconds=[1, 2])
    observations = tmp_path/"observations.json"
    observations.write_text(json.dumps(inputs))
    monkeypatch.setattr(sys, "argv", ["storage_forecast", str(base), "--observations", str(observations)])
    storage_forecast.main()
    plan = tmp_path/"plan.json"
    plan.write_text(capsys.readouterr().out)
    monkeypatch.setenv("OEIS_MIGRATION_FORECAST", str(plan))

    class Stop(Exception):
        pass

    def checked(*args, **kwargs):
        raise Stop

    monkeypatch.setattr(migration, "_build_stage", checked)
    with pytest.raises(Stop):
        migration.migrate(old.state, old.catalog, tmp_path/"new", progress=True, **options)
    capacity, = [r for r in map(json.loads, capsys.readouterr().err.splitlines()) if r["phase"] == "capacity"]
    assert capacity["measured_forecast"]["remaining_upper_s"] == 2*len(IMPORT_PHASES)
    assert capacity["operator_review"] and capacity["measured_forecast"]["training"]["status"] == "unknown"
