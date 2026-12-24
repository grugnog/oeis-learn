"""Discover exact integer programs from indexed OEIS terms."""

from math import isfinite

# In an editable install the extension lives in the checkout. Load the native
# solver from the same distribution used by the wheel before resolving its ABI.
from z3 import z3core as _z3core  # noqa: F401

DEFAULT_FAST_WORKERS = 1
DEFAULT_SOLVER_WORKERS = 2
DEFAULT_SOLVER_FIT_SECONDS = 5.0
DEFAULT_CHECK_WORKERS = 2
OPTIONAL_AUDIT_CAPACITY = 8
CROSS_TARGET_MODES = ("full", "visible-only", "disabled")
DEFAULT_PROPOSAL_BATCH_SIZE = 64
TRAINING_DRAW_SIZE = 8
TRAINING_BATCH_SIZES = (8, 16, 32)
CATALOG_PAGE_SIZE = 8
ALLOCATION_VERSION = "visible-allocation/v1"
DISCOVERY_ALLOCATIONS = dict(stateful_edit_share=0.125, stateful_training_share=0.25, reserved_recipient_slots=2)
# The policy identifier is part of both saved settings and novelty keys.
DISCOVERY_SETTINGS = dict(discovery_policy="trial", independent_draw_rate=1.0,
                          random_proposal_policy="observe")


def validate_solver_fit_seconds(value):
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        raise ValueError("--solver-fit-seconds must be positive and finite")
    return float(value)
