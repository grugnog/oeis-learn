"""Aggregate paired development receipts without exporting problems or solutions."""

from collections import Counter

from scripts.profile_report import distribution

GENERAL = {"z3", "cvc5", "presolve", "policy"}


def _verified(row):
    return row["status"] == "verified"


def _calls(row):
    return row["stages"][-1]["calls"]


def _rate(n, denominator):
    return n / denominator if denominator else None


def _counts(pairs):
    shared = [(a, b) for a, b in pairs if _verified(a) and _verified(b)]
    wins = sum(not _verified(a) and _verified(b) for a, b in pairs)
    losses = sum(_verified(a) and not _verified(b) for a, b in pairs)
    equivalent = sum(a["binding"] == b["binding"] for a, b in shared)
    return {
        "n": len(pairs),
        "verified": len(shared) + wins,
        "wins": wins,
        "losses": losses,
        "shared": len(shared),
        "alternate": len(shared) - equivalent,
        "unresolved": len(pairs) - len(shared) - wins - losses,
        "different_status": sum(a["status"] != b["status"] for a, b in pairs),
        "disputed": sum(
            {a["status"], b["status"]} == {"verified", "inconsistent"} for a, b in pairs
        ),
        "full_visible": sum(b["full"] for _, b in pairs),
        "full_gained": sum(not a["full"] and b["full"] for a, b in pairs),
        "full_lost": sum(a["full"] and not b["full"] for a, b in pairs),
    }


def _cost(rows):
    count = sum(map(_verified, rows))
    total = sum(r["total_ns"] for r in rows)
    cpu = sum(r["cpu_ns"] for r in rows)
    return {
        "total_ns": total,
        "cpu_ns": cpu,
        "ns_per_solve": _rate(total, count),
        "service_ns_per_solve": _rate(sum(r["service_ns"] for r in rows), count),
        "cpu_ns_per_solve": _rate(cpu, count),
        "service_ns": distribution(r["service_ns"] for r in rows),
        "started_ns": distribution(r["elapsed_ns"] for r in rows if r["elapsed_ns"] is not None),
        "timeouts": sum(r["status"] == "timeout" for r in rows),
        "retirement_ns": sum(r["retirement_ns"] for r in rows),
    }


def _wins(pairs):
    # The denominator stays fixed even for failed or invalid candidate attempts.
    shared = [(a, b) for a, b in pairs if _verified(b)]

    def matched(field):
        left, right = ([pair[i][field] for pair in shared] for i in (0, 1))
        return {
            "reference": distribution(left),
            "candidate": distribution(right),
            "ratio": _rate(sum(right), sum(left)),
        }

    return {
        "n": len(pairs),
        "matched": len(shared),
        "coverage": _rate(len(shared), len(pairs)),
        "reference": _cost([a for a, _ in pairs]),
        "candidate": _cost([b for _, b in pairs]),
        "shared_service_ns": matched("service_ns"),
        "shared_cpu_ns": matched("cpu_ns"),
        "shared_fit_cpu_ns": matched("fit_cpu_ns"),
    }


def _row(pairs):
    rows = [b for _, b in pairs]
    return dict(
        **_counts(pairs),
        **_cost(rows),
        status=dict(Counter(r["status"] for r in rows)),
        engine_calls=sum(_calls(r) or 0 for r in rows),
        calls_unknown=sum(_calls(r) is None for r in rows),
        fallback=sum(r["stages"][-1]["mode"] in GENERAL for r in rows),
        z3_avoided=sum(
            _calls(a) == 1
            and b["stages"][-1]["mode"] in ("fast", "bounded")
            and b["status"] in ("inconsistent", "verified")
            for a, b in pairs
        ),
    )


def _stages(rows):
    groups = {}
    for row in rows:
        for stage in row["stages"]:
            groups.setdefault(stage["mode"], []).append(stage)
    return {
        mode: {
            "outcomes": dict(Counter(s["outcome"] for s in stages)),
            "service_ns": distribution(s["ns"] for s in stages if "ns" in s),
            "cpu_ns": distribution(s["cpu_ns"] for s in stages if "cpu_ns" in s),
        }
        for mode, stages in groups.items()
    }


def _arm(pairs, witnessed, known):
    rows = [b for _, b in pairs]
    wins = [(a, b) for a, b in pairs if _verified(a)]
    statuses = sorted({a["status"] for a, _ in pairs})
    families = sorted({a["family"] for a, _ in pairs})
    summary = _row(pairs)
    known_hits = [known[r["id"]] for r in rows if r["id"] in known and _verified(r)]
    contradicted = sum(r["status"] == "inconsistent" and r["id"] in witnessed for r in rows)
    return dict(
        **summary,
        starts=sum(r["cold"] for r in rows),
        coverage=_rate(summary["verified"], summary["n"]),
        known_verified=len(known_hits),
        known_templates_solved=len(set(known_hits)),
        known_coverage=_rate(len(known_hits), len(known)),
        setup_ns=sum(r["setup_ns"] for r in rows),
        queue_ns=sum(r["queue_ns"] for r in rows),
        oracle_ns=sum(r["oracle_ns"] for r in rows),
        contradicted_proofs=contradicted,
        safe=not (
            summary["disputed"]
            or contradicted
            or {"invalid", "oracle", "infrastructure"}.intersection(summary["status"])
        ),
        reference_wins=_wins(wins),
        z3_wins=_wins([(a, b) for a, b in wins if _calls(a) == 1]),
        by_reference_status={
            s: _counts([(a, b) for a, b in pairs if a["status"] == s]) for s in statuses
        },
        by_reference_engine={
            label: _counts([(a, b) for a, b in pairs if _calls(a) == count])
            for count, label in ((0, "presolve"), (1, "z3"), (None, "unknown"))
        },
        by_family={f: _row([(a, b) for a, b in pairs if a["family"] == f]) for f in families},
        stages=_stages(rows),
    )


def _first_pass(arms):
    def solved(name):
        return {
            r["id"] for r in arms[name] if _verified(r) and r["stages"][-1]["mode"] not in GENERAL
        }

    fast, bounded = solved("reference"), solved("replace")
    reference = {r["id"] for r in arms["reference"] if _verified(r)}
    z3 = {r["id"] for r in arms["reference"] if _verified(r) and _calls(r) == 1}
    combined = solved("supplement") if "supplement" in arms else set()

    def overlap(cohort):
        return {
            "n": len(cohort),
            "fast": len(fast & cohort),
            "bounded": len(bounded & cohort),
            "supplemented": len(combined & cohort),
        }

    return {
        "shared_time_ns": {
            label: distribution(
                r["stages"][0]["ns"] for r in arms[name] if r["id"] in fast & bounded
            )
            for label, name in (("fast", "reference"), ("bounded", "replace"))
        },
        "reference_wins": overlap(reference),
        "z3_wins": overlap(z3),
        "fast": len(fast),
        "bounded": len(bounded),
        "fast_only": len(fast - bounded),
        "bounded_only": len(bounded - fast),
        "shared": len(fast & bounded),
        "neither": len(arms["reference"]) - len(fast | bounded),
        "supplemented": len(combined),
    }


def summary(arms, known):
    witnessed = set(known) | {r["id"] for rows in arms.values() for r in rows if _verified(r)}
    return {
        "status": "exploratory",
        "known": len(known),
        "known_templates": len(set(known.values())),
        "first_pass": _first_pass(arms),
        "arms": {
            name: _arm(list(zip(arms["reference"], rows, strict=True)), witnessed, known)
            for name, rows in arms.items()
        },
    }
