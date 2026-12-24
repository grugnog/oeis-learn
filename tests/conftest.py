import json
import os
from pathlib import Path

import pytest

from fixtures.catalog import fixture_catalog

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")


@pytest.fixture
def discovery_yield():
    return json.loads((Path(__file__).parent / "fixtures/discovery-yield.json").read_text())


@pytest.fixture
def catalog(tmp_path):
    return fixture_catalog(tmp_path)


@pytest.fixture
def structural_rules():
    """Structural rewrite rules excluding control literals and the strict cost guard."""
    from oeis_learn import _native

    return [name for name in _native.REWRITE_RULES if name not in ("control-literal", "strict-cost")]


@pytest.fixture
def stopped_publication(catalog, tmp_path):
    """Two real saves. The first binding loses and the two index templates merge."""
    from contextlib import closing
    from types import SimpleNamespace

    from oeis_learn import _native
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(32)]})
    state = tmp_path / "source"
    index = "(program (return $index))"
    add = "(program (return (add $index (int 0))))"
    branch = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
    with closing(Run(root, state, "cpu", seed=321)) as run:
        prompt, = run.page()

        def admit(structure, args=(), **options):
            pkg = json.loads(_native.frozen_package(structure, list(args)))
            pkg["rules"]["fuel"] = 10_000_000
            result = review(run.reader, prompt, structure, list(args), pkg,
                            bytes(_native.guest_bytes()), **options)
            run.verified(result)
            return result

        def unavailable(*_):
            raise OSError("comparison interrupted")

        admit(branch, ["40", "2"], rules=[])
        admit(index)
        assert not admit("(program (return (int 0)))")["qualification"]["eligible"]
        run.update_learner(1)
        run.save()
        assert admit(add, compare=True, compare_pair=unavailable)["rewrite"]["retry"]
        admit(branch, ["40", "1"], rules=[])
        run.update_learner(1)
        run.submit(prompt, index)
        run.pending_training_draws = [1]
        run.save()
        assert run.archive.verified_structures == 3
        return SimpleNamespace(catalog=root, state=state)


@pytest.fixture
def profile_cli():
    import importlib.util
    script = Path(__file__).parents[1] / "scripts/profile-hip.py"
    spec = importlib.util.spec_from_file_location("profile_hip", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
