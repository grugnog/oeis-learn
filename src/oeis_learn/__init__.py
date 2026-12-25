"""Discover exact integer programs from indexed OEIS terms."""

from math import isfinite

# In an editable install the extension lives in the checkout. Load the native
# solver from the same distribution used by the wheel before resolving its ABI.
from z3 import z3core as _z3core  # noqa: F401

DEFAULT_FAST_WORKERS = 1
DEFAULT_SOLVER_WORKERS = 2
DEFAULT_SOLVER_FIT_SECONDS = 5.0
DEFAULT_CHECK_WORKERS = 2
DEFAULT_PROPOSAL_BATCH_SIZE = 64
TRAINING_DRAW_SIZE = 8
TRAINING_BATCH_SIZES = (8, 16, 32)
CATALOG_PAGE_SIZE = 8
ALLOCATION_VERSION = "visible-allocation/v1"


def validate_solver_fit_seconds(value):
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        raise ValueError("--solver-fit-seconds must be positive and finite")
    return float(value)
