"""Discover exact integer programs from indexed OEIS terms."""

# In an editable install the extension lives in the checkout. Load the native
# solver from the same distribution used by the wheel before resolving its ABI.
from z3 import z3core as _z3core

DEFAULT_SOLVER_WORKERS = 2
DEFAULT_CHECK_WORKERS = 2
DEFAULT_PROPOSAL_BATCH_SIZE = 64
TRAINING_DRAW_SIZE = 8
TRAINING_BATCH_SIZES = (TRAINING_DRAW_SIZE, 2 * TRAINING_DRAW_SIZE)
CATALOG_PAGE_SIZE = 8
INDEPENDENT_DRAW_RATES = (1.0, 0.5)
