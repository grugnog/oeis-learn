"""Join a stopped migration estimate to matched measurements for operator review."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from oeis_learn.migration_capacity import IMPORT_PHASES, horizon
from oeis_learn.migration_io import forecast_pins
from oeis_learn.tested import encode
from scripts.profile_report import migration_forecast, stopped_growth

INVALID = (KeyError, ValueError, OverflowError, TypeError, IndexError, AttributeError)


def template(estimate):
    """Freeze the stopped context before collecting the measurements."""
    return dict(pins=forecast_pins(estimate),
                devices={key: dict(free=row["free"], conversion=None, next_save=None)
                         for key, row in estimate["volumes"].items()},
                duration=dict(phases={name: {} for name in IMPORT_PHASES}, spent=0,
                              resumed=False, excluded_operator_wait=0),
                training=dict(hours=24, mix=None, cuts=[], peaks=[], bursts=[]))


def _bytes(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid allocation sample")
    return value


def _training(estimate, observations):
    """Charge an observed burst above the rotation and retained growth once."""
    data = dict(observations)
    hours = data.setdefault("hours", 24)
    if type(hours) not in (float, int) or not math.isfinite(hours) or hours <= 0:
        raise ValueError("invalid horizon")
    cuts = data["cuts"]
    source = forecast_pins(estimate)["source"]
    devices = cuts[0]["volumes"].keys()
    for cut in cuts:
        if cut["source"] != source or cut["volumes"].keys() != devices:
            raise ValueError("changed source or volumes")
        for row in cut["volumes"].values():
            _bytes(row["allocated"])
            _bytes(row["free"])
    for samples in (data["peaks"], data["bursts"]):
        if len(samples) != len(cuts)-1 or any(row.keys() != devices for row in samples):
            raise ValueError("incomplete samples")
    result = stopped_growth(estimate, data)
    volumes = result["volumes"]
    for key, row in volumes.items():
        burst = max(_bytes(point[key]) for point in data["bursts"])
        margin = cuts[-1]["volumes"][key]["free"] - estimate["volumes"][key]["reserve"]
        row.update(horizon(margin, row["rotation"], row["hourly"], hours=hours, burst=burst))
        row["next_save_margin"] -= burst
        if row["next_save_margin"] < 0:
            row.update(status="insufficient", crossing_hours=0)
    limiting = min((k for k, v in volumes.items() if v["crossing_hours"] is not None),
                   key=lambda k: volumes[k]["crossing_hours"], default=None)
    states = {v["status"] for v in volumes.values()}
    status = "insufficient" if "insufficient" in states else "fit" if states == {"fit"} else "unknown"
    return dict(status=status, hours=hours, limiting=limiting, volumes=volumes,
                crossing_hours=volumes[limiting]["crossing_hours"] if limiting else None)


def forecast(estimate, observations):
    pins = forecast_pins(estimate)
    matched = observations.get("pins") == pins
    reasons = []
    try:
        if not matched or observations["devices"].keys() != estimate["volumes"].keys():
            raise ValueError("changed study")
        devices = {}
        for key, volume in estimate["volumes"].items():
            observed = observations["devices"][key]
            free = min(_bytes(observed["free"]), _bytes(volume["free"]))
            devices[key] = dict(free=free, reserve=volume["reserve"],
                                conversion=observed["conversion"], next_save=observed["next_save"])
        clocks = observations["duration"]
        resumed = clocks["resumed"]
        publication = clocks["phases"].get("publication", {})
        completed = _bytes(publication.get("completed", 0))
        if ((resumed and not clocks["spent"]) or (completed and not resumed)
                or "total" in publication and publication["total"] != pins["events"]):
            raise ValueError("unmatched publication prefix")
        machine = migration_forecast(clocks, devices)
        machine["completed"] = completed
        machine["basis"] = devices
        if machine["upper_hours"] is None:
            reasons.append("missing phase measurements")
        elif machine["upper_hours"] >= 48:
            reasons.append("projected machine time reaches 48 hours")
        if machine["conversion"] != "fit" or machine["next_save"] != "fit":
            reasons.append("unverified conversion or next save margin")
    except INVALID:
        machine = dict(review=True, remaining_upper_s=None, unknown=["unmatched or incomplete observations"])
        reasons.append("unmatched or incomplete migration measurements")
    try:
        if not matched:
            raise ValueError("changed study")
        training = _training(estimate, observations["training"])
    except INVALID:
        training = dict(status="unknown", reason="need matched retired saves, device peaks, bursts and free space")
    if training["status"] != "fit":
        reasons.append("training horizon requires review")
    report = dict(format="migration-forecast/v1", pins=pins, migration=machine, training=training,
                  review=bool(reasons), reasons=reasons)
    return dict(report, digest=hashlib.sha256(encode(report)).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("estimate", type=Path, help="JSON from oeis-learn migrate --estimate")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", action="store_true", help="print the matching observation template")
    group.add_argument("--observations", type=Path, help="completed observation JSON")
    args = parser.parse_args()
    estimate = json.loads(args.estimate.read_bytes())
    result = template(estimate) if args.template else forecast(estimate, json.loads(args.observations.read_bytes()))
    print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
