"""Validate indexed-prefix/v2 receipts embedded in installed history.

These checks authenticate historical observations only. The old ceiling
is never a stopping condition for a new qualification.
"""

from decimal import Decimal

from ._native import migration_indices_increase as increasing_indices
from .qualification import integer_key

BANDS = ("20-99", "100-999", "1000-10001")
POLICY = "oeis-indexed-prefix/v2"


def band_for(count):
    if count < 20:
        return None
    if count < 100:
        return BANDS[0]
    return BANDS[1] if count < 1000 else BANDS[2]


EXECUTION_STOPS = {"mismatch", "invalid_operation", "fuel_exhausted", "memory_exhausted", "worker_failure"}
SOURCE_STOPS = {"source_end", "cap", "source_conflict", "source_unavailable", "source_limited"}
FULL_MATCH_STOPS = ("source_end", "source_limited", "cap")
TERM_CAP = 10_001


def full_match(q):
    return q["matched"] > 0 and q["stop_reason"] in FULL_MATCH_STOPS


def validate(qualification, entry, revision, prompt):
    q = qualification
    n, executed, held = q["matched"], q["executed"], q["held_out"]
    indices = q["checked_indices"]
    if (q["policy"] != POLICY or q["entry"] != entry or q["revision"] != revision
            or any(type(v) is not int for v in (n, executed, held))
            or not 0 <= n <= executed <= TERM_CAP or executed - n > 1
            or type(indices) is not list or len(indices) != executed or q["band"] != band_for(n)
            or held != max(0, n - len(prompt))
            or list(indices[:min(executed, len(prompt))]) != [i for i, _ in prompt[:executed]]):
        raise ValueError("incompatible qualification evidence")
    stop = q["stop_reason"]
    eligible = bool(q["band"] and held and stop in ("source_end", "cap"))
    source_id = q["source_id"]
    if (type(q["eligible"]) is not bool or type(q["source_end"]) is not bool
            or not isinstance(source_id, str) or (eligible and not source_id)
            or eligible != q["eligible"] or (stop == "source_end") != q["source_end"]
            or (stop in ("source_end", "cap") and not source_id.startswith("sha256:"))
            or (stop == "cap" and n != TERM_CAP)):
        raise ValueError("incompatible qualification eligibility")
    failure = q["first_failure"]
    if not increasing_indices(indices):
        raise ValueError("incompatible qualification failure position")
    if (stop not in EXECUTION_STOPS | SOURCE_STOPS | {"worker_interrupted"}
            or (stop in EXECUTION_STOPS) != (executed == n + 1)
            or (executed > n) != isinstance(failure, dict)
            or (failure is not None and (not isinstance(failure, dict) or failure.get("index") != indices[-1]))):
        raise ValueError("incompatible qualification failure position")

    if failure is not None:
        if not {"expected", "actual", "error"} <= failure.keys():
            raise ValueError("incomplete qualification failure")
        expected = failure["expected"]
        integer_key(expected)
        if executed <= len(prompt) and expected != prompt[executed - 1][1]:
            raise ValueError("incompatible visible failure value")
        if stop == "mismatch":
            integer_key(failure.get("actual"))
            if failure["actual"] == expected or failure.get("error") is not None:
                raise ValueError("incompatible numerical mismatch")
        elif failure.get("error") != stop or failure.get("actual") is not None:
            raise ValueError("incompatible execution failure")

    if "possible_extension" in q:
        prediction = q["possible_extension"]
        if (not full_match(q) or n >= TERM_CAP or not isinstance(prediction, dict)
                or prediction.keys() != {"index", "value"}):
            raise ValueError("incompatible possible extension")
        integer_key(prediction["index"])
        integer_key(prediction["value"])
        # Parse through Decimal for exact indices beyond Python's decimal string limit.
        if int(Decimal(prediction["index"])) != int(Decimal(indices[-1])) + 1:
            raise ValueError("possible extension is not at the next index")
