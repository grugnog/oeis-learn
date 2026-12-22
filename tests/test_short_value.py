"""Observe eligible publications without changing the archive, draws or SQL."""

import json
from contextlib import closing, nullcontext
from random import Random

import pytest

from assessment.short.value import ValueWindow, validate
from oeis_learn import _native
from oeis_learn.rewrite import review
from oeis_learn.run import Run


def test_observe_real_archive_replacements_and_draws(catalog, tmp_path):
    root = catalog({"A000001": [(i, i) for i in range(32)]})
    branch = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"

    def replay(observe):
        with closing(Run(root, tmp_path / str(observe), "cpu", seed=73)) as app:
            (prompt,) = app.page()
            pool, archive = app.workers, app.archive
            rng, statements, draws = Random(67), [], []

            def publish(stage, source, *args):
                exe = json.loads(_native.frozen_package(source, list(args)))
                row = review(
                    app.reader,
                    prompt,
                    source,
                    list(args),
                    exe,
                    _native.guest_bytes(),
                    rules=[],
                )
                pool.publish_audit(stage, {}, row)

            with ValueWindow(app) if observe else nullcontext() as value:
                for db in (archive.db, archive.staging):
                    db.set_trace_callback(lambda sql: statements.append(sql.split()[0]))
                publish("admit", branch, "40", "2")
                if value:
                    value.begin()  # A prior publication supplies training data.
                publish("cross_admit", branch, "40", "2")
                draws.extend(archive.sample_examples(rng, 1))
                publish("cross_admit", branch, "40", "1")
                draws.extend(archive.sample_examples(rng, 1))
                publish("admit", branch, "40", "2")
                draws.extend(archive.sample_examples(rng, 1))
                app.learn_due = False
                publish("admit", "(program (return $index))")
                publish("cross_admit", "(program (return (int 0)))")
            if value:
                data = value.results()
                cross, direct = data["cross_admit"], data["admit"]
                assert cross["unchanged"] == cross["replacement"] == cross["ineligible"] == 1
                assert cross["draws"] == cross["replacement_draws"] == 2
                assert cross["repeat_draws"] == 1 and cross["weight_changes"] == 0
                assert direct["repeat_draws"] == direct["alternative"] == direct["triggered"] == 1
                assert direct["unchanged"] == data["existing_draws"] == 1
                assert "A000001" not in json.dumps(data)
            assert "publish_audit" not in vars(pool) and "sample_examples" not in vars(archive)
            return (
                statements,
                draws,
                rng.getstate(),
                archive.examples,
                app.events.snapshot(),
            )

    assert replay(True) == replay(False)


def test_value_window_uses_distinct_arrival_and_publication_boundaries(catalog, tmp_path):
    root = catalog({f"A{i:06}": [(n, n) for n in range(40)] for i in range(1, 6)})
    with closing(Run(root, tmp_path / "run", "cpu", seed=44)) as app:
        prompts = {entry: json.loads(app.reader.prompt(entry)) for entry in ("A000001", "A000002")}
        app.events.inherit("A000002", "unknown")
        source = "(program (return $index))"
        exe = json.loads(_native.frozen_package(source, []))
        fit = {"structure": source, "assignment": []}
        # Two earlier submissions finish inside measurement. A third exits
        # without publication. New cross jobs are still pending at the cut.
        pool = app.workers
        for i, prompt in enumerate(prompts.values()):
            pool.submit("admit", {"prompt": prompt, "fit": fit, "cursor": i})
        with ValueWindow(app) as value:
            for prompt in prompts.values():
                job = pool.queues["admit"].popleft()
                pool.track_audit("admit", job, -1)
                evidence = review(app.reader, prompt, source, [], exe, _native.guest_bytes())
                pool.publish_audit("admit", job, evidence)
            prompt = prompts["A000001"]
            pool.submit("admit", {"prompt": prompt, "fit": fit, "cursor": 2})
            pool.track_audit("admit", pool.queues["admit"].popleft(), -1)
            for i in (3, 4):
                probe = {
                    "hits": [(prompt["terms"], [f"A{j:06}" for j in range(2, 6)])],
                    "layouts": {},
                }
                app.accept_hits({"prompt": prompt, "cursor": i, "fit": fit}, exe, probe, [])
            app.update_learner(2)
            assert pool.depth("cross_admit") == 4
        metrics = {
            "value": value.results(),
            "examples": 2,
            "events": {"first_ids": 1},
            "coverage": {
                "hit_probes": 2,
                "matching": {"checks_submitted": 4},
                "work": {"admit": {"eligible": 2, "published": 2}, "cross_admit": {}},
            },
        }
        assert metrics["value"]["fanout"] == [1, 0, 0, 0, 1]
        assert metrics["value"]["admit"]["reactivated"] == 1
        assert metrics["value"]["admit"]["first"] == 1
        assert metrics["value"]["admit"]["draws"] == 2
        validate(metrics)
        # Scheduled jobs can still be pending or be interrupted without publication.
        for path, invalid in [
            (("admit", "first"), True),
            (("admit", "draws"), 0),
            (("cross_admit", "unchanged"), 1),
            (("cross_admit", "triggered"), 1),
            (("admit", "first"), -1),
            (("fanout", 4), 0),
        ]:
            section, field = path
            row = metrics["value"][section]
            prior, row[field] = row[field], invalid
            with pytest.raises(ValueError):
                validate(metrics)
            row[field] = prior
        metrics["value"]["admit"]["private"] = 1
        with pytest.raises(ValueError):
            validate(metrics)
