"""End-to-end recipient discovery through the live search and recovery path."""

from fixtures.drivers import drain_run, next_page
from fixtures.parents import parent_choices
from oeis_learn.attribution import origin
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status


IDENTITY = "(program (return $index))"


def test_source_miss_recipient_audits_and_recovery(catalog, tmp_path):
    rows = [(i, i) for i in range(-7, 193, 2)]
    root = catalog({"A000001": [(i, i + 1) for i, _ in rows], "A000002": rows,
                    "A000003": rows[:-1] + [(191, 0)]})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu") as run:
        a, b, c = next_page(run)
        for prompt in (b, c):
            run.submit(prompt, "(program (return (int 1)))", source="model")
        drain_run(run, learn=False)
        assert not run.archive.examples
    with Run(root, dest, "cpu", check_workers=1) as run:
        run.submit(a, IDENTITY, source="independent")
        pending = run.workers.pending()
        assert len(pending) == 1 and run.ordinal == run.submitted == 3
    with Run(root, dest, "cpu", check_workers=2) as run:
        assert run.workers.pending() == pending
        drain_run(run)
        assert run.archive.entry_ids == [b["entry"]] and run.writer.version == 1
        assert run.tags.rows["independent"]["hits_20"] == 0
        counts = run.progress()["current_discovery"]
        assert counts["first_current"] == 1
        assert counts["by_route"] == {"cross_target": 1}
        assert counts["full_by_source"] == {"independent": 1}
        # A hidden failure cannot change a recipient's visible parent.
        good, bad = [parent_choices(run.parents[p["entry"]])[0] for p in (b, c)]
        assert good["score"] == bad["score"]
        assert good["score"]["exact"] == 20
        tags = run.child_origin("expression_mutation", b["entry"], good)
        assert tags["parents"] == ["cross_target", "independent"]
        run.submit(b, "(program (return (select (eq $index (int 0)) (int 1) $index)))",
                   source="edit", tags=tags)
        drain_run(run)
    view = saved_status(dest, b["entry"])
    receipts = [view["first_solution"], *view["alternatives"]]
    donor, = [candidate["origin"] for candidate in receipts if candidate["structure"] == IDENTITY]
    assert (donor["operation"], donor["route"]) == ("independent", "cross_target")
    assert any(candidate["origin"]["parents"] == ["cross_target", "independent"] for candidate in receipts)
    assert saved_status(dest, c["entry"])["first_solution"] is None
    assert [v["outcome"] for v in replay(root, dest, b["entry"])] == ["pass", "pass"]
    for row in replay(root, dest, c["entry"]):
        assert row["outcome"] == "pass" and row["recorded"]["first_failure"]["ordinal"] == 99


def test_equal_visible_prompts_keep_distinct_qualifications_across_restart(catalog, tmp_path):
    entries = [f"A{i:06}" for i in range(1, 22)]
    wide = 2**130 + 1
    rows = [(3 * i - 11, wide) for i in range(40)]
    data = dict.fromkeys(entries, rows)
    data[entries[-1]] = rows[:-1] + [(106, wide + 1)]
    data[entries[-2]] = rows[:17]
    state = tmp_path / "state"
    root = catalog(data)
    expected = entries[:-2]
    proposal = dict(run="wide", entry=entries[-1], solver="fast", model_version=0,
                    policy="fixed", origin=origin("independent"), rng_ref="seed",
                    structure="(program (return (param.get p0)))", assignment=[str(wide)])
    for cursor in (1, 2):
        with Run(root, state, "cpu", check_workers=cursor) as run:
            run.archive.enqueue([dict(proposal, cursor=cursor)])
            drain_run(run, learn=False)
            assert run.archive.entry_ids == expected
            assert sum(map(len, run.archive.examples.values())) == len(expected)
            counts = run.progress()["current_discovery"]
            assert counts["first_current"] == len(expected)
            assert counts["by_route"] == {"cross_target": len(expected)}
            assert counts["repeat"] == (cursor - 1) * len(entries)
            assert all(run.parents[entry].perfect for entry in entries)
    for entry in (entries[0], *entries[-2:]):
        status = saved_status(state, entry)
        assert bool(status["first_solution"]) == (entry in expected)
        candidate, = status["qualifications"]
        assert candidate["representative"] == (entry in expected)
        record, = replay(root, state, entry)
        assert record["outcome"] == "pass"
        assert record["recorded"]["matched"] == len(data[entry]) - int(entry == entries[-1])
