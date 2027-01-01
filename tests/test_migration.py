"""Reactivation preserves a historical range checkpoint after repacking."""

from fixtures.recovery_ranges import archived_ranges
from oeis_learn import migration, migration_source


def test_split_recovery_survives_reactivation_without_old_or_stage(stopped_publication, tmp_path):
    from fixtures.admission import proposal
    from fixtures.drivers import drain_checks
    from oeis_learn import review, state
    from oeis_learn.evidence import score_model
    from oeis_learn.repack import repack

    old = stopped_publication
    installed, stage = tmp_path/"installed", tmp_path/"stage"
    options = dict(stage=stage, rows=2, shard_groups=1)
    report = migration.migrate(old.state, old.catalog, installed, **options)
    migration.migrate(old.state, old.catalog, installed, report["digest"], stage=stage)
    stage.rename(tmp_path/"stage-offline")
    old.state.rename(tmp_path/"source-offline")
    with migration.CurrentArchive(old.catalog, installed) as live:
        live.enqueue([proposal(120)])
        drain_checks(live)
        list(live.deliveries())
        review.checkpoint(live)
        review.checkpoint(live)
        for n in (2, 3):
            row = live.points.record(n)[0]
            assert row["evidence"]["through"] == 5
            assert "ranges" not in row
        assert live.points.cleanup_report(apply=True)["status"] == "complete"
    converted = archived_ranges(live.points, first=2)
    assert [row["tail"]["receipts"] for row in converted] == [1, 1]
    expected = state.replay(old.catalog, installed, "A000001", generation=2)
    score = score_model(installed, 2)["score"]
    portable = tmp_path/"portable"
    repack(installed, portable)
    installed.rename(tmp_path/"installed-offline")
    with migration_source.read(portable) as source:
        keys = [row[0][0] for row in migration._active_events(source)]
        assert len(keys) > 5 and len(set(keys)) == len(keys)
        source.evidence.verify()
    activated, preview = tmp_path/"activated", tmp_path/"next-stage"
    options["stage"] = preview
    approved = migration.migrate(portable, old.catalog, activated, **options)
    migration.migrate(portable, old.catalog, activated, approved["digest"], stage=preview)
    portable.rename(tmp_path/"portable-offline")
    preview.rename(tmp_path/"next-stage-offline")
    with migration_source.read(activated) as active:
        assert [row[0][0] for row in migration._active_events(active)] == keys
    rollback = activated/"history/epoch-2"
    assert state.replay(old.catalog, rollback, "A000001", generation=2) == expected
    assert score_model(rollback, 2)["score"] == score
    points = state.RecoveryPoints(rollback)
    for damaged, intact in ((2, 3), (3, 2)):
        row, _ = points.record(damaged)
        for component in [points.work_paths(row)[0], *points.evidence_paths(row)[:1]]:
            backup = component.rename(tmp_path/"damaged")
            assert points.record()[0]["generation"] == intact
            backup.rename(component)
