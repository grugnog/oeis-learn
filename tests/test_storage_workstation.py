"""No operator state or GPU is required for the workstation capture contract."""

from contextlib import closing
import fcntl
import json
import sqlite3
import zipfile

import pytest

from fixtures import format6_cut
from fixtures.format6 import stopped
from fixtures.storage_oracle import inventory
from oeis_learn import archive_reader
from scripts import profile_storage, storage_workstation


def test_holdout_excludes_calibration_results_and_template_keys(catalog, tmp_path):
    old = stopped(catalog, tmp_path, additional=560)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("CREATE INDEX clean_event_result ON clean_events(result)")
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)",
                       [("operator-period", f"{i:03x}"+"0"*61) for i in range(4096)])
    before = inventory(old.state)
    seen = []
    for held_out in (False, True, True):
        root = tmp_path/f"cut{len(seen)}"
        cases = format6_cut.capture(old.state, old.catalog, root, size=256, held_out=held_out)
        sample = cases["spread"]
        folder = root/str(sample["events"])
        with closing(archive_reader.immutable_image(folder/"source/archive.sqlite")) as db:
            seen.append([set(db.execute(sql)) for sql in ("SELECT id FROM clean_events",
                                                          "SELECT result FROM clean_events",
                                                          "SELECT digest FROM proposal_templates")])
        assert sample["held_out"] == held_out
        assert sum(sample["rowid_thirds"]) == sample["events"]
        assert min(sample["rowid_thirds"]) > 0
        if held_out:
            assert sample["excluded_results"] == 256
            assert sample["excluded_templates"] > 0
    assert seen[1] == seen[2]
    assert all(a and b and not a & b for a, b in zip(*seen[:2], strict=True))
    assert before == inventory(old.state)


def test_holdout_excludes_siblings_even_with_sparse_rowids():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE clean_events(result INTEGER)")
        db.execute("CREATE INDEX clean_event_result ON clean_events(result)")
        db.executemany("INSERT INTO clean_events(rowid,result) VALUES(?,?)",
                       [(10*i, i%13) for i in range(1, 101)])
        cuts = dict(format6_cut.selections(db, 10, 17, exclude={1, 4, 6, 10}))
        assert set(cuts["spread"]) < set(cuts["reuse"])
        assert all((key//10) % 13 not in {1, 4, 6, 10} for key in cuts["reuse"])


def test_cut_forecast_separates_late_slowdown_partial_groups_and_missing_coverage():
    commits = [dict(events=256, seconds=2), dict(events=256, seconds=8), dict(events=1, seconds=.5)]
    row = dict(migration=dict(preview={"preparing_evidence": 11, "audit_order": 3}, install={"fresh_restore": 2},
                              commits=commits), first={"discovery_bytes": 1026},
               peaks={"test": dict(conversion=4096, next_save=8192)})
    case = dict(graph={"events": 513}, settings=dict(rows=128, shard_groups=2), arms={"sqlite": row})
    plan = storage_workstation._forecast({"spread": case}, target=1026)["sqlite"]
    observed = plan["cuts"]["spread"]
    assert (observed["first_events_s"], observed["late_events_s"]) == (128, 32)
    assert observed["projected_discovery_if_unchanged_bytes"] == 2052
    assert observed["sensitivity_hours"]["fixed_residual"] == [(1026/128+5.5)/3600, (1026/32+5.5)/3600]
    assert observed["sensitivity_hours"]["proportional_residual"][1] == (1026/32+11)/3600
    assert observed["after_commits_s"] == .5 and observed["interior_events_s"] is None
    assert plan["machine"]["upper_hours"] is None and "cold_restore" in plan["machine"]["unknown"]
    assert plan["machine"]["remaining_ranges_s"]["publication"] == (1026/128, 1026/32)
    commits.pop()
    with pytest.raises(ValueError, match="missing migration commits"):
        storage_workstation._forecast({"spread": case})
    commits[1:1] = [dict(events=256, seconds=s) for s in (4, 2)]
    row["migration"]["preview"]["preparing_evidence"] = 17
    case["graph"]["events"] = 1024
    cut = storage_workstation._forecast({"spread": case})["sqlite"]["cuts"]["spread"]
    assert cut["interior_events_s"] == 512/6 and cut["after_commits_s"] == 1


def _forecast_pair():
    # A stopped sample has two results on both cuts. The earlier recorder
    # retained only outer wall/CPU pairs in ns, not migration phases.
    cases = {}
    for name, events in (("spread", 4), ("reuse", 6)):
        source = 10*events+8
        discovery = 5*events+4
        rollback = source+50
        stage = discovery+100+events
        copies = []
        row = dict(timing=dict(preview=[[2_000_000_000, 1]], install=[[3_000_000_000, 1]],
                               restore=[[8_000_000_000, 1]], save=[[250_000_000, 1]]),
                   peaks={"test": dict(conversion=600, next_save=550)})
        for generation, cut in enumerate(("first", "second"), 1):
            copies = [dict(allocated=dict(learner=100), discovery=discovery, additional=discovery+100), *copies]
            recovery = generation*(discovery+100)
            row[cut] = dict(installed=dict(allocated=rollback+recovery+3*events),
                            rollback=dict(allocated=rollback), stage=dict(allocated=stage),
                            recovery=dict(allocated=recovery), copies=copies, discovery_bytes=discovery)
        cases[name] = dict(graph=dict(events=events, results=2), settings=dict(rows=1, shard_groups=2),
                           arms={"sqlite": row}, source_bytes=source)
    return cases


def test_census_mix_changes_occurrences_and_results_independently():
    cases = _forecast_pair()
    plan = storage_workstation._forecast(cases, target=40, target_results=5)["sqlite"]
    cut = plan["cuts"]["reuse"]
    assert cut["coverage"]["events_per_result"] == 3
    assert cut["coverage"]["event_fraction"] == .15 and cut["coverage"]["result_fraction"] == .4
    assert cut["observed_machine_s"] == 5 and cut["phase_s"] is None
    assert cut["next_save_s"] == .25
    assert cut["through_save_bytes"] == {"test": 600}
    assert cut["retained_bytes"]["after_save"] == 140+118+268+18
    assert "publication" in plan["machine"]["unknown"] and plan["machine"]["review"]
    assert plan["machine"]["upper_hours"] is None and plan["peak_upper_bytes"] is None
    assert plan["fit"] == "unknown"
    mix = plan["census_mix"]
    assert mix["events_per_result"] == 8
    assert mix["per_event_bytes"]["discovery"] == 5
    assert mix["per_result_bytes"]["discovery"] == 2
    # Only one retained stage, one rollback and one learner per recovery
    # copy. The existing source and discovery image are not additional.
    expected = mix["retained_bytes"]
    assert expected["discovery"] == 210 and expected["stage"] == 350
    assert expected["rollback"] == 470 and expected["first_recovery"] == 310
    assert expected["both_recoveries"] == 620
    assert expected["after_install"] == 350+470+310+120
    assert expected["after_save"] == 350+470+620+120
    assert expected["next_save_growth"] == 310


def test_census_mix_replaces_sample_rollback_and_all_test_learners():
    cases = _forecast_pair()
    population = dict(events=40, results=5, learner=1_000, rollback=6_000)
    samples = {"spread": {"population": population}}
    plan = storage_workstation._forecast(cases, target=40, target_results=5, samples=samples)["sqlite"]
    mix = plan["census_mix"]
    assert mix["per_event_bytes"]["rollback"] == mix["per_result_bytes"]["rollback"] == 0
    assert mix["fixed_bytes"]["rollback"] == 6_000
    assert mix["fixed_bytes"]["after_save"] == 6_000+3*1_000
    expected = mix["retained_bytes"]
    assert expected["discovery"] == 210 and expected["stage"] == 1_250
    assert expected["rollback"] == 6_000 and expected["first_recovery"] == 1_210
    assert expected["both_recoveries"] == 2_420
    assert expected["after_install"] == 1_250+6_000+1_210+120
    assert expected["after_save"] == 1_250+6_000+2_420+120
    assert expected["next_save_growth"] == 1_210
    assert plan["cuts"]["reuse"]["retained_bytes"]["rollback"] == 118
    assert plan["fit"] == "unknown" and plan["peak_upper_bytes"] is None


@pytest.mark.parametrize("change", [dict(events=39), dict(results=4), dict(learner=None),
                                    dict(rollback=999), dict(learner=True)])
def test_census_mix_rejects_incomplete_or_unrelated_population(change):
    population = dict(events=40, results=5, learner=1_000, rollback=6_000) | change
    plan = storage_workstation._forecast(_forecast_pair(), target=40, target_results=5,
                                         samples={"spread": {"population": population}})["sqlite"]
    assert plan["census_mix"] is None and plan["fit"] == "unknown"


def test_missing_or_incompatible_cuts_keep_full_volume_unknown():
    cases = _forecast_pair()
    row = cases["reuse"]["arms"]["sqlite"]
    row["peaks"] = {"a": dict(conversion=512), "b": dict(next_save=800)}
    row["timing"].pop("install")
    row.pop("second")
    plan = storage_workstation._forecast(cases)["sqlite"]
    cut = plan["cuts"]["reuse"]
    assert not cut["through_save_bytes"] and cut["observed_machine_s"] is None
    assert cut["conversion_bytes"] == {"a": 512} and cut["next_save_bytes"] == {"b": 800}
    assert plan["census_mix"] is None and plan["fit"] == "unknown"
    assert plan["next_save_upper_bytes"] is plan["peak_upper_bytes"] is plan["machine"]["upper_hours"] is None
    cases = _forecast_pair()
    cases["reuse"]["arms"]["sqlite"]["revision"] = "another-build"
    assert storage_workstation._forecast(cases)["sqlite"]["census_mix"] is None
    cases = _forecast_pair()
    cases["reuse"]["graph"]["results"] = 3
    with pytest.raises(ValueError, match="nested"):
        storage_workstation._forecast(cases)


def test_phase_scaling_charges_fresh_restore_once_and_keeps_save_separate():
    case = _forecast_pair()["spread"]
    row = case["arms"]["sqlite"]
    row["migration"] = dict(preview=dict(preparing_evidence=1.5, audit_order=.5),
                            install=dict(restore_stage=1, fresh_restore=2),
                            commits=[dict(events=2, seconds=.5), dict(events=2, seconds=.75)])
    plan = storage_workstation._forecast({"spread": case}, target=40)["sqlite"]
    cut = plan["cuts"]["spread"]
    assert cut["phase_s"]["install.fresh_restore"] == 2
    assert sum(cut["phase_s"].values()) == cut["observed_machine_s"] == 5
    assert cut["proportional_phase_hours"]["preview.audit_order"] == 5/3600
    assert cut["proportional_phase_hours"]["install.restore_stage"] == 10/3600
    assert cut["fixed_restore_hours"] == 32/3600
    assert plan["census_mix"] is None and plan["fit"] == "unknown"
    row["migration"]["install"].pop("fresh_restore")
    partial = storage_workstation._forecast({"spread": case}, target=40)["sqlite"]
    assert "fixed_restore_hours" not in partial["cuts"]["spread"]
    assert "sensitivity_hours" not in partial["cuts"]["spread"]
    assert "cold_restore" in partial["machine"]["unknown"]
    row["migration"]["commits"][0]["seconds"] = 5
    with pytest.raises(ValueError, match="preparing_evidence"):
        storage_workstation._forecast({"spread": case})


def test_stratified_sample_preserves_occurrences_and_bootstrap_inputs(catalog, tmp_path):
    old = stopped(catalog, tmp_path, shared=130)
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("CREATE INDEX clean_event_result ON clean_events(result)")
        db.execute("UPDATE clean_events SET rowid=rowid+500 WHERE rowid>64")
        db.executemany("INSERT INTO proposal_templates VALUES(?,?,1)",
                       [("operator-period", f"{i:02x}"+"0"*62) for i in range(256)])
        originals = dict(db.execute("SELECT id,extra FROM clean_events"))
    before = inventory(tmp_path)
    root = tmp_path/"samples"
    cases = format6_cut.capture(old.state, old.catalog, root, size=12)
    assert set(cases) == {"spread", "reuse"}
    baseline = None
    for name, sample in cases.items():
        folder = root/str(sample["events"])
        source = profile_storage.format6_inventory(folder/"source")
        assert source["graph"]["events"] == sample["events"]
        assert not source["graph"]["unreferenced"] and not source["graph"]["missing"]
        assert source["templates"] and source["period"] == "operator-period"
        assert source["publication"]["run_id"] == "storage-sample"
        assert sample["target_matches_source"] and sample["generations"] == 2
        with closing(archive_reader.immutable_image(folder/"source/archive.sqlite")) as db:
            rows = list(db.execute("SELECT rowid,id,extra,result FROM clean_events ORDER BY generation,rowid"))
        assert all(originals[key] == raw for _, key, raw, _ in rows)
        if name == "spread":
            baseline = rows
        else:
            assert len(baseline) < len(rows) <= 2*len(baseline)
            assert [row for row in rows if row in baseline] == baseline
            assert {r[-1] for r in baseline} == {r[-1] for r in rows}
    assert {p: v for p, v in inventory(tmp_path).items() if not p.startswith("samples/")} == before


def test_subset_seals_cannot_repair_changed_event_bytes(stopped_publication, tmp_path):
    old = stopped_publication
    with closing(sqlite3.connect(old.state/"archive.sqlite")) as db, db:
        db.execute("""UPDATE clean_events SET extra=json_set(extra,'$.model_version',42)""")
    root = tmp_path/"sample"
    format6_cut.capture(old.state, old.catalog, root)
    with pytest.raises(ValueError, match="archived qualification digest"):
        profile_storage.format6_inventory(root/"5/source")


def test_sample_keeps_catalog_pins_and_rejects_substituted_inputs(stopped_publication, tmp_path):
    old = stopped_publication
    with closing(sqlite3.connect(old.catalog/"inventory.sqlite")) as db, db:
        db.execute("CREATE TABLE objects(path TEXT PRIMARY KEY,oid,storage,error)")
        item = json.loads(db.execute("SELECT result FROM processed").fetchone()[0])
        db.execute("INSERT INTO objects VALUES('files/A000/b000001.txt',?,'git',NULL)", (item["bfile"]["oid"],))
    root = tmp_path/"good"
    format6_cut.capture(old.state, old.catalog, root)
    with closing(archive_reader.immutable_image(root/"5/catalog/inventory.sqlite")) as db:
        assert db.execute("SELECT oid FROM objects").fetchone() == (item["bfile"]["oid"],)
    assert (root/"5/catalog"/item["raw_path"]).read_bytes() == (old.catalog/item["raw_path"]).read_bytes()
    oid = item["bfile"]["oid"]
    lfs = f"oeisdata.git/lfs/objects/{oid[:2]}/{oid[2:4]}/{oid}"
    for n, (storage, path) in enumerate((
        ("git", "../source/archive.sqlite"), ("git", "oeisdata.git/config"), ("git", lfs),
        ("lfs", "oeisdata.git/config"), ("lfs", lfs.replace(oid, "0"*64)),
        ("lfs", f"oeisdata.git/lfs/objects/{oid}"),
    )):
        with closing(sqlite3.connect(old.catalog/"inventory.sqlite")) as db, db:
            item["bfile"]["storage"] = storage
            item["raw_path"] = path
            db.execute("UPDATE processed SET result=?", (json.dumps(item),))
        with pytest.raises(ValueError, match="b-file path for A000001"):
            format6_cut.capture(old.state, old.catalog, tmp_path/f"escape-{n}")


@pytest.mark.parametrize("bad_path", [None, "oeisdata.git/lfs/objects/wrong"])
def test_failed_catalog_sample_identifies_dependency_in_storage_only_review(stopped_publication, tmp_path, bad_path):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    with closing(sqlite3.connect(old.catalog/"inventory.sqlite")) as db, db:
        if bad_path:
            db.execute("UPDATE processed SET result=json_set(result,'$.raw_path',?)", (bad_path,))
        else:
            db.execute("UPDATE entries SET entry_oid=?, error='malformed explicit offset'", ("a"*40,))
    reason = "invalid sampled b-file path" if bad_path else "retryable catalog read"
    with pytest.raises(ValueError, match=f"{reason} for A000001"):
        storage_workstation.compare(tmp_path/"comparison", old.state, old.catalog)
    (tmp_path/"trial").mkdir()
    (tmp_path/"trial/raw.jsonl").write_text("unrelated")
    storage_workstation.pack(tmp_path, 1)
    with zipfile.ZipFile(tmp_path/"review.zip") as archive:
        assert set(archive.namelist()) == {"status.json", "comparison/error.json"}
        assert json.loads(archive.read("status.json")) == dict(storage_exit=1, trace_exit=None)
        error = json.loads(archive.read("comparison/error.json"))
        assert "A000001" in error["reason"] and (bad_path or "oeisdata.git") in error["reason"]


def test_stopped_cut_refuses_active_mixed_or_changed_sources(stopped_publication, tmp_path):
    old = stopped_publication
    with (old.state/"writer.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="stopped publication"):
            format6_cut.capture(old.state, old.catalog, tmp_path/"busy")
    with pytest.raises(ValueError, match="changed during capture"):
        with format6_cut.pinned(old.state, old.catalog):
            (old.catalog/"snapshot.json").write_text("{}")
    (old.state/"history/lineage.sqlite-wal").write_bytes(b"uncheckpointed")
    with pytest.raises(ValueError, match="nonempty SQLite WAL"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"dirty")
    (old.state/"recovery").mkdir()
    with pytest.raises(ValueError, match="standalone"):
        format6_cut.capture(old.state, old.catalog, tmp_path/"mixed")
    with pytest.raises(ValueError, match="disjoint"):
        storage_workstation.compare(old.state/"new", old.state, old.catalog)
    assert not (old.state/"new").exists()


@pytest.mark.parametrize("history", [True, False])
def test_workstation_installs_both_layouts_and_keeps_raw_inputs_private(stopped_publication, tmp_path, history):
    pytest.importorskip("pyarrow.parquet")
    old = stopped_publication
    if not history:
        # Format 6 can lack old comparisons. Keep the events and measure their
        # pending classification, without adding a synthetic eligible donor.
        with closing(sqlite3.connect(old.state/"history/lineage.sqlite")) as db, db:
            db.execute("DELETE FROM rewrites")
    before = inventory(old.state)
    folder = tmp_path/"review"
    folder.mkdir()
    report = storage_workstation.compare(folder/"comparison", old.state, old.catalog)
    assert inventory(old.state) == before
    case = report["cases"]["spread"]
    assert report["matched"] and case["matched"] and case["source_bytes"] > 0
    sqlite, parquet = case["arms"]["sqlite"], case["arms"]["parquet"]
    assert sqlite["work"] == parquet["work"]
    assert bool(sqlite["work"]["learner"]) == history
    assert bool(sqlite["work"]["support_keys"]) == history
    assert case["graph"]["missing"] == (0 if history else 5)
    assert case["positions"]["sampled"] == 5 and report["growth"] is None
    assert not sqlite["first"]["segment_count"] and parquet["first"]["segment_count"]
    for name, row in case["arms"].items():
        assert row["peaks"] and len(row["second"]["copies"]) == 2
        sample = row["migration"]
        assert sample["preview"]["audit_indexes"] > 0
        assert sample["preview"]["proposal_templates"] > 0
        assert sample["install"]["fresh_restore"] > 0
        assert sample["commits"][0]["events"] == 5
        for phase in ("preview", "install"):
            assert sum(sample[phase].values()) == pytest.approx(row["timing"][phase][0][0]/1e9, abs=.01)
        plan = report["forecast"][name]
        assert plan["machine"]["upper_hours"] is None and plan["machine"]["review"]
        assert "publication" in plan["machine"]["unknown"]
        assert plan["peak_upper_bytes"] is None
        assert plan["cuts"]["spread"]["next_save_bytes"] == {
            device: peak["next_save"] for device, peak in row["peaks"].items()}
        assert case["summary"][name]["proc_gaps"] == {
            device: peak["proc_gaps"] for device, peak in row["peaks"].items() if peak["proc_gaps"]
        }
        assert ("donor" in row["timing"]) == ("receipt" in row["timing"]) == history
        for key in ("point", "page", "aggregate", "review", "save", "restore", "restore_export"):
            assert row["timing"][key][0][0] > 0
    assert [p.name for p in (folder/"comparison").iterdir()] == ["storage.json"]
    storage_workstation.pack(folder, 0, 1)
    with zipfile.ZipFile(folder/"review.zip") as archive:
        info = archive.read("comparison/storage.json")
        assert b"A000001" not in info and b"(program" not in info and str(tmp_path).encode() not in info


def test_review_keeps_completed_rows_without_scratch_or_failure_logs(tmp_path):
    (tmp_path/"trial").mkdir()
    (tmp_path/"comparison").mkdir()
    (tmp_path/"trial/raw.jsonl").write_text("completed observations\n")
    for name in ("trial/failure.log", "comparison.log", "comparison/archive.sqlite", "operator.pt"):
        (tmp_path/name).write_bytes(b"private")
    (tmp_path/"comparison/storage.json").symlink_to(tmp_path/"operator.pt")
    storage_workstation.pack(tmp_path, 13, 1)
    with zipfile.ZipFile(tmp_path/"review.zip") as archive:
        assert set(archive.namelist()) == {"status.json", "trial/raw.jsonl"}
        assert json.loads(archive.read("status.json")) == {"storage_exit": 13, "trace_exit": 1}


def test_long_comparison_on_disposable_cpu_copy(tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from oeis_learn import _native

    monkeypatch.setenv("OEIS_CODE_REVISION", _native.build_revision())
    # Match the launcher's read-only fixtures mount in the child interpreter.
    monkeypatch.setenv("PYTHONPATH", profile_storage.live_env()["PYTHONPATH"])
    target = tmp_path/"comparison"
    report = storage_workstation.long_positions(target, [64])
    assert report["matched"] and report["build"]["hardware"]["accelerator"] == "cpu"
    assert report["build"]["revision"] == _native.build_revision()
    assert 0 < report["case_seconds"]["long-64"] <= report["elapsed_seconds"]
    storage_workstation.pack(tmp_path, 0)
    with zipfile.ZipFile(tmp_path/"review.zip") as review:
        assert json.loads(review.read("comparison/storage.json")) == report
        case = json.loads(review.read("comparison/cuts/long-64.json"))
        assert case["fixture"]["sqlite"] == sqlite3.sqlite_version
        assert len(case["fixture"]["inventory_sha256"]) == 64
        assert case["arms"]["sqlite"]["work"] == case["arms"]["parquet"]["work"]
        assert case["arms"]["sqlite"]["work"]["learner"]["next_step"]
        for arm, row in case["arms"].items():
            assert len(row["second"]["copies"]) == 2
            assert report["summary"]["cases"]["long-64"][arm]["d10"] == row["first"]["discovery_bytes"]
        assert b"preparing_evidence" in review.read("comparison/progress.jsonl")
        assert not any(name.endswith((".sqlite", ".pt", ".parquet", ".log")) for name in review.namelist())


def test_long_comparison_rejects_wrong_build_and_retains_partial_evidence(tmp_path, monkeypatch):
    pytest.importorskip("pyarrow.parquet")
    from scripts import storage_peak

    def fail(output, cases, **kwargs):
        assert cases == ["long-2048", "long-401000"]
        output.mkdir()
        for name in ("long-2048.json", "long-401000-inputs.json", "long-401000-sqlite.json",
                     "long-401000-unrelated.json", "archive.sqlite"):
            (output/name).write_text("{}")
        (output/"long-401000-parquet.json").symlink_to(output/"archive.sqlite")
        raise RuntimeError("trial interrupted")

    monkeypatch.setattr(storage_peak, "run_cases", fail)
    monkeypatch.setenv("OEIS_CODE_REVISION", "wrong")
    with pytest.raises(ValueError, match="wheel"):
        storage_workstation.long_positions(tmp_path/"wrong", [401000])
    monkeypatch.delenv("OEIS_CODE_REVISION")
    with pytest.raises(ValueError, match="cut"):
        storage_workstation.long_positions(tmp_path/"bad", [400000])
    with pytest.raises(RuntimeError, match="trial interrupted"):
        storage_workstation.long_positions(tmp_path/"comparison", [2048, 401000])
    storage_workstation.pack(tmp_path, 1)
    with zipfile.ZipFile(tmp_path/"review.zip") as review:
        assert not json.loads(review.read("comparison/storage.json"))["matched"]
        assert "trial interrupted" in review.read("comparison/error.json").decode()
        assert {f for f in review.namelist() if "/cuts/" in f} == {
            "comparison/cuts/long-2048.json", "comparison/cuts/long-401000-inputs.json",
            "comparison/cuts/long-401000-sqlite.json"}


def test_long_comparison_keeps_trial_failure_context(tmp_path):
    import sys

    script = "print('long-64 sqlite | preview', flush=True); raise ValueError('broken control')"
    with pytest.raises(RuntimeError, match=r"(?s)sqlite \| preview exited 1.*ValueError: broken control"):
        storage_workstation._monitor(tmp_path, "long-64", [sys.executable, "-c", script], None)
