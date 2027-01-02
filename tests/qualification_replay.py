"""Deterministic publication driver without training or worker wall clocks."""
from fixtures.drivers import advance_check


def replay(archive, waves, *, after_claim=None):
    for requests in waves:
        archive.enqueue(requests)
        if after_claim:
            lease = archive.claim()
            if lease:
                frame = archive.worker.advance(lease)
                after_claim(archive, lease)
                archive.receive(lease, frame)
        while advance_check(archive):
            pass
        yield list(archive.deliveries())


def effects(archive):
    return list(archive.db.execute(
        "SELECT entry,evaluation,result FROM recipient_verdicts ORDER BY entry,evaluation"))


def complete_fits(run, stage, count, *, decisions=None):
    """Replay a fixed queue prefix, retaining cursor, subset and decoder version."""
    from fixtures.queues import take_handles
    from oeis_learn.workers import native_stage

    if stage not in ("fast", "solver"):
        raise ValueError("expected fitting work")
    jobs = [run.workers.jobs.pop(k) for k in take_handles(run.workers, stage, count)]
    if decisions is None:
        results = native_stage(run.reader, stage, jobs)
        decisions = [(j["cursor"], reply, None) for j, reply in zip(jobs, results, strict=True)]
    events = []
    for job, (cursor, reply, failure) in zip(jobs, decisions, strict=True):
        assert job["cursor"] == cursor and (reply is None) != (failure is None)
        events.append((stage, job, reply, failure))
    run.accept_results(events)
    return [(j["cursor"], tuple(j["subset"]), j["model_version"]) for j in jobs]


def verify_routes(source, destination, report):
    """Enumerate immutable source claims without the conversion or dispatch code."""
    from contextlib import closing
    import json
    from oeis_learn import archive_reader, checkpoint_pages, consolidate

    verifier = consolidate.CheckpointVerifier(source)
    commits = {int(p.name[:16]): json.loads(p.read_bytes()) for p in verifier._records()}
    with (destination / consolidate.MAP).open() as stream:
        mappings = [json.loads(row) for row in stream]
    assert len(mappings) == sum(point["owners"] for point in report["generations"])
    for point in report["generations"]:
        generation = point["generation"]
        rows = [r for r in mappings if r["generation"] == generation]
        routes = {r["work"]: r for r in rows}
        assert len(routes) == len(rows) == point["owners"]
        record = commits[generation]
        assert (record["learner"], record["work"]) == (point["learner"], point["work"])
        with (checkpoint_pages.readable(verifier.work_path(record), header=record.get("ranges")) as path,
              closing(archive_reader.immutable_image(path)) as db):
            expected = {r[0]: r[1:] for r in db.execute("""
                SELECT w.id,w.queue,w.allowance,w.execution,w.born,l.recipients,w.state,w.epoch,w.waiting
                FROM work_items w JOIN work_load l USING(id)""")}
            assert expected.keys() == routes.keys()
            assert db.execute("SELECT count(*) FROM visible_order").fetchone()[0] == point["deliveries"]
        for key, (kind, grant, execution, born, count, state, epoch, waiting) in expected.items():
            row = routes[key]
            assert (row["duty"], row["grant"], row["execution"], row["born"], row["recipients"]) == (
                kind, grant, execution.hex(), born, count)
            if state != "leased":
                assert (row["epoch"], row["waiting"]) == (epoch, waiting)
            leader = routes[row["owner"]]
            assert leader["owner"] == row["owner"]
            assert leader["execution"] == row["execution"] and leader["grant"] == grant
            if row["owner"] != key:
                assert kind == leader["duty"] == "check" and row["disposition"] == "attached"
            else:
                assert row["disposition"] == ("suspended" if state == "parked" else "retained")
        assert sum(r["recipients"] for r in rows) == point["recipients"]
        assert sum(r["disposition"] == "attached" for r in rows) == point["dispositions"]["attached"]
