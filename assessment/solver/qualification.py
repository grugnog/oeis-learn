"""Qualify complete visible fits after both private solver replays have finished."""

import json
from collections import Counter
from pathlib import Path

ARMS = ("reference", "cv100_z3")
PAIRS = ("neither", "candidate_only", "reference_only", "both")
UNRESOLVED = {"source_unavailable", "source_conflict", "worker_failure", "worker_interrupted"}


def _cohort(data, reader):
    from . import cases, replay

    fitting = data["fitting"]
    requests, ids = fitting["requests"], fitting["assignment_ids"]
    if (
        data["revision"] != reader.revision
        or any(type(i) is not int for i in ids)
        or len(ids) != len(set(ids))
        or set(ids) != {i for i, r in enumerate(requests) if "solver" in r["attempts"]}
    ):
        raise ValueError("inconsistent solver assignments")
    # A physical replacement does not create another logical assignment.
    # Preserve dispatch order even when it differs from proposal order.
    if (events := fitting.get("dispatch_order")) is not None:
        jobs = {requests[i]["attempts"]["solver"]: i for i in ids}
        order = dict.fromkeys(jobs[d["job"]] for d in events if d["job"] in jobs)
        if list(order) != ids:
            raise ValueError("inconsistent solver dispatch order")
    selected, prompts, retries = [], {}, []
    for i in ids:
        row = requests[i]
        entry = row["entry"]
        if entry not in prompts:
            prompts[entry] = json.loads(reader.prompt(entry))
        if (
            type(row["id"]) is not int
            or row["id"] != i
            or row["skipped"]
            or row["revision"] != reader.revision
            or prompts[entry]["terms"] != row["terms"]
        ):
            raise ValueError("captured assignment differs from visible catalog")
        case = cases._case(
            "assigned", i, entry, reader.revision, row["structure"], row["terms"], row["subset"]
        )
        if case:
            selected.append(case)
            retries.append(row["parent"] is not None)
    inputs = replay._inputs(selected) if selected else []
    for case, retry in zip(inputs, retries, strict=True):
        case.update(retry=retry, skipped=False)
    return inputs


def _audit(reader, case, row):
    from oeis_learn import _native, qualification, workers

    from ..trial_fitting import verify

    if row["status"] != "verified":
        if row["binding"] is not None or row["full"]:
            raise ValueError("unexpected answer on failed solver request")
        return None
    # Repeat the independent oracle even when the solver receipt was resumed.
    binding = row["binding"]
    if verify(case, binding) != {"status": "verified", "full": row["full"]}:
        raise ValueError("inconsistent visible evidence")
    if not row["full"]:
        return None
    prompt = dict(entry=case["entry"], revision=reader.revision, terms=case["terms"])
    job = dict(
        prompt=prompt,
        fit=dict(structure=case["structure"], assignment=binding),
        executable=json.loads(_native.frozen_package(case["structure"], binding)),
    )
    # Never grant qualification from a prior win or from the other arm's answer.
    evidence, _ = workers.audit_job(reader, job)
    if evidence is None:
        raise ValueError("invalid frozen fit")
    result = evidence["qualification"]
    qualification.validate(result, case["entry"], reader.revision, case["terms"])
    return result


def _rate(count, denominator):
    return count / denominator if denominator else None


def _status(arms):
    if any(not m["full"] or m["unresolved"] for m in arms.values()):
        return "inconclusive"
    return "exploratory"


def _paired(indices, eligible):
    cohort = set(indices)
    left, right = (eligible[name] & cohort for name in ARMS)
    return dict(
        both=len(left & right),
        reference_only=len(left - right),
        candidate_only=len(right - left),
        neither=len(cohort - left - right),
    )


def run(data, catalog, directory):
    from oeis_learn import _native

    from ..sampler_files import file_digest, write_json
    from ..trial_records import digest, freeze
    from ..trial_workstation import milestone
    from . import compare, policies, replay

    reader = _native.CatalogReader(str(catalog))
    inputs = _cohort(data, reader)
    n = len(inputs)
    # These requests have already passed the common fast stage. Replaying it
    # again would give some subset retries a different route.
    plans = {name: list(policies.plans()[name][1:]) for name in ARMS}
    key = freeze(
        directory / "manifest.json",
        dict(
            opening=data["opening"],
            revision=data["revision"],
            assignments=digest(data["fitting"]["assignment_ids"]),
            pin=replay._pin(inputs, 30),
            code=_native.build_revision(),
            policies=file_digest(Path(policies.__file__)),
            plans=plans,
        ),
    )["id"]
    answered = compare._measure(inputs, directory, plans, key)
    summary = compare.summary(inputs, answered)["arms"]
    if not all(m["safe"] for m in summary.values()):
        raise ValueError("unsafe solver result in paired qualification")

    arms, eligible, changed = {}, {}, []
    for name in ARMS:
        milestone(f"qualifying {summary[name]['full_visible']} full visible fits | {name}")
        passed, stops, audits = set(), Counter(), []
        for i, (case, row) in enumerate(zip(inputs, answered[name], strict=True)):
            result = _audit(reader, case, row)
            if result is None:
                continue
            if result["eligible"]:
                passed.add(i)
            stops[result["stop_reason"]] += 1
            audits.append(dict(id=case["id"], qualification=result))
            ref = answered["reference"][i]
            if name != "reference" and ref["full"] and ref["binding"] != row["binding"]:
                changed.append(i)
        write_json(directory / name / "qualification.json", dict(source=key, audits=audits))
        eligible[name] = passed
        m = summary[name]
        arms[name] = dict(
            verified=m["verified"],
            full=len(audits),
            eligible=len(passed),
            eligible_per_assigned=_rate(len(passed), n),
            eligible_per_full=_rate(len(passed), len(audits)),
            stops=dict(stops),
            unresolved=sum(stops[k] for k in UNRESOLVED),
            outcomes=m["status"],
            service_ns=m["service_total_ns"],
            total_ns=m["total_ns"],
            cpu_ns=m["cpu_ns"],
            calls=m["calls"],
            calls_unknown=m["calls_unknown"],
            second_attempts=m["second_attempts"],
            rescued=m["rescued"],
        )
    return dict(
        n=n,
        retries=sum(case["retry"] for case in inputs),
        without_parameters=len(data["fitting"]["assignment_ids"]) - n,
        arms=arms,
        paired=_paired(range(n), eligible),
        # Keep failures with unknown call counts in the main denominator.
        # This subset indicates how much common presolving dilutes a difference.
        reference_calls=_paired(
            (i for i, row in enumerate(answered["reference"]) if row["stages"][-1]["calls"] == 1),
            eligible,
        ),
        changed_bindings=_paired(changed, eligible),
        status=_status(arms),
    )


def validate(metrics, capture):
    """Check all portable counters and reproduce both rate denominators offline."""
    outcomes = {
        "verified",
        "inconsistent",
        "unsupported",
        "indeterminate",
        "resource_exhausted",
        "invalid_operation",
        "invalid_source",
        "timeout",
    }
    stops = UNRESOLVED | {
        "mismatch",
        "invalid_operation",
        "fuel_exhausted",
        "memory_exhausted",
        "source_end",
        "source_limited",
        "cap",
    }

    def count(v):
        return type(v) is int and v >= 0

    def table(t, keys):
        return isinstance(t, dict) and set(t) <= keys and all(count(v) for v in t.values())

    try:
        original = capture["metrics"]
        n, missing, retries = (metrics[k] for k in ("n", "without_parameters", "retries"))
        paired, changed, arms = (metrics[k] for k in ("paired", "changed_bindings", "arms"))
        called = metrics["reference_calls"]
        if (
            set(metrics)
            != {
                "n",
                "without_parameters",
                "retries",
                "paired",
                "reference_calls",
                "changed_bindings",
                "arms",
                "status",
            }
            or not all(
                count(v)
                for v in (n, missing, retries, original["assignments"], original["retries"])
            )
            or n + missing != original["assignments"]
            or retries > min(n, original["retries"])
            or set(arms) != set(ARMS)
            or any(
                not table(t, set(PAIRS)) or len(t) != len(PAIRS) for t in (paired, changed, called)
            )
            or sum(paired.values()) != n
            or sum(called.values()) != arms["reference"]["calls"]["z3"]
            or any(max(changed[k], called[k]) > paired[k] for k in PAIRS)
        ):
            raise ValueError("inconsistent paired qualification cohort")
        fields = {
            "verified",
            "full",
            "eligible",
            "unresolved",
            "cpu_ns",
            "service_ns",
            "total_ns",
            "calls_unknown",
            "second_attempts",
            "rescued",
        }
        for name, win in zip(ARMS, ("reference_only", "candidate_only"), strict=True):
            m = arms[name]
            fit, audit, calls = m["outcomes"], m["stops"], m["calls"]
            if (
                set(m)
                != fields
                | {"eligible_per_assigned", "eligible_per_full", "outcomes", "stops", "calls"}
                or not all(count(m[k]) for k in fields)
                or not table(fit, outcomes)
                or sum(fit.values()) != n
                or not table(audit, stops)
                or sum(audit.values()) != m["full"]
                or not table(calls, {"cvc5", "z3"})
                or len(calls) != 2
                or not m["eligible"] <= m["full"] <= m["verified"] == fit.get("verified", 0)
                or m["eligible"] != paired["both"] + paired[win]
                or m["eligible"] > audit.get("source_end", 0) + audit.get("cap", 0)
                or m["unresolved"] != sum(audit.get(k, 0) for k in UNRESOLVED)
                or sum(changed.values()) > m["full"]
                or type(m["eligible_per_assigned"]) is bool
                or type(m["eligible_per_full"]) is bool
                or m["eligible_per_assigned"] != _rate(m["eligible"], n)
                or m["eligible_per_full"] != _rate(m["eligible"], m["full"])
                or m["calls_unknown"] > fit.get("timeout", 0)
                or max(calls.values()) > n - m["calls_unknown"]
                or not m["rescued"] <= m["second_attempts"] <= n
                or (name == "reference" and (calls["cvc5"] or m["second_attempts"]))
                or (name != "reference" and calls["z3"] > m["second_attempts"])
                or not int(n > 0) <= m["service_ns"] <= m["total_ns"]
            ):
                raise ValueError("inconsistent solver qualification metrics")
        if metrics["status"] != _status(arms):
            raise ValueError("inconsistent solver qualification status")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("missing solver qualification evidence") from exc
