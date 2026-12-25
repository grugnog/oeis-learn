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
    from fixtures.format6 import stopped
    return stopped(catalog, tmp_path)


@pytest.fixture
def profile_cli():
    import importlib.util
    script = Path(__file__).parents[1] / "scripts/profile-hip.py"
    spec = importlib.util.spec_from_file_location("profile_hip", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
