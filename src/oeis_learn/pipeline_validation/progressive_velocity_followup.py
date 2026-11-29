"""Plan the next experiment against an authenticated, already published screen."""

from fractions import Fraction
from math import isclose

from oeis_learn.generalization.progressive.contracts import seal
from oeis_learn.generalization.progressive.trials import integer
from oeis_learn.generalization.progressive.velocity_metrics import spending_decision

from . import progressive_velocity_wave_commitment as commitment
from . import progressive_velocity_wave_report as report


def paired_families(panel, arm, comparator, order, price, eligible=None, units=None):
    """Keep shared missing receipts coupled, including when comparing two challengers."""
    indices = [panel["rosters"].index(ref) for ref in (arm, comparator)]
    families = {f["family"]: f for f in panel["families"] if f["stratum"] == "oeis"}
    if set(order) != families.keys() or len(order) != len(families):
        raise ValueError("full OEIS panel differs from frozen family order")
    if not families:
        return dict(observed_pp=None, bounds=[None, None], leave_one_out=[None, None], cases=[], shared_cases=0, support=0)
    means, cases = [], []
    lower = upper = Fraction()
    shared = 0
    case_units = units(arm, comparator) if units is not None else None
    for label in order:
        f = families[label]
        mean = low = high = Fraction()
        actionable_low = actionable_high = Fraction()
        for p in f["patterns"]:
            left, right = [p["outcomes"][i] for i in indices]
            weight = Fraction(100 * p["count"], f["frozen_size"])
            mean += weight * ((left["status"] == "solve") - (right["status"] == "solve"))
            if left["equality"] == right["equality"]:
                shared += p["count"]
                continue
            for ref, outcome, sign in zip((arm, comparator), (left, right), (1, -1)):
                if outcome["status"] != "unresolved":
                    continue
                delta = sign * weight / len(order)
                low += min(0, delta)
                high += max(0, delta)
                if eligible is None or eligible.get((ref, label)):
                    actionable_low += min(0, delta)
                    actionable_high += max(0, delta)
        if eligible is not None:
            # A partially recoverable multi-case family cannot promise resolution
            # of the other recipients. Each verified private packet covers one vote.
            unit = Fraction(100, len(order) * f["frozen_size"])
            actionable_high = min(actionable_high, len(eligible.get((arm, label), ())) * unit)
            actionable_low = max(actionable_low, -len(eligible.get((comparator, label), ())) * unit)
        means.append(mean)
        lower += low
        upper += high
        if case_units is not None:
            private = case_units(label, Fraction(100, len(order) * f["frozen_size"]))
            if (sum(r["upper_delta"] for r in private) > float(high) + 1e-9 or
                    sum(r["lower_delta"] for r in private) < float(low) - 1e-9):
                raise ValueError("eligible private case effects exceed authenticated family bounds")
            cases.extend(private)
        elif actionable_low or actionable_high:
            cases.append(dict(family=label, lower_delta=float(actionable_low),
                              upper_delta=float(actionable_high),
                              marginal_us=price(arm, comparator, label, f["frozen_size"])))
    total = sum(means)
    observed = total / len(order)
    leave = [(total - m) / (len(order) - 1) for m in means] if len(order) > 1 else []
    # With a single supporting family its removal leaves no estimate.
    return dict(observed_pp=float(observed), bounds=[float(observed + lower), float(observed + upper)],
                leave_one_out=[float(min(leave)), float(max(leave))] if leave else [None, None],
                cases=cases, shared_cases=shared, support=len(order))


def crossing(curves, method, comparator):
    """Check matched common looks on both exposure and charged-time axes."""
    arms = curves["curves"]
    if method not in arms or comparator not in arms:
        return False
    signs = set()

    def compare(a, b):
        if a and b and a["verified"] and b["verified"]:
            av, bv = a["yield"]["observed"], b["yield"]["observed"]
            if av is not None and bv is not None and av != bv:
                signs.add(1 if av > bv else -1)

    other = {p["look"]: p for p in arms[comparator]["looks"]}
    for point in arms[method]["looks"]:
        if point["look"] > 0:
            compare(point, other.get(point["look"]))
    for batch in curves["budgets"].get("charged_us", ()):
        points = batch["points"]
        compare(points.get(method), points.get(comparator))
    return len(signs) == 2


def minimum_grant_us(price):
    # The accepted control supervisor needs a full second for a role and 120 for cleanup.
    return max(121_000_000, price + 120_000_000)


def project(science, frozen, account, *, eligible=None, prices=None, units=None, diagnostics=(),
            remaining_us=None, holdback_us=None, allowed=()):
    if science["version"] != report.VERSION:
        raise ValueError("a completed comparative screen is required for follow-up")
    accepted = frozen["preparation"]
    panel = science["statistics"]["panels"]["full"]
    refs = {row["method"]: row["roster"] for row in accepted["schedule"] if row["profile"] == "full"}
    order = [f["family"] for f in frozen["families"]["full"] if f["stratum"] == "oeis"]
    direct, curves = science["direct"], science["curves"]
    endpoints = curves["oeis"]["endpoints"]
    grant = account["grant"]
    if (account["report"] != science["identity"] or science["accepted"] != accepted["identity"]
            or science["grant"] != grant["identity"] or grant != frozen["grant"]):
        raise ValueError("screen, prospective roster and settled account must agree")
    published = sum(d["work"]["elapsed_us"] for d in account["dispatches"] if
                    frozen["operations"][d["logical"]]["coordinates"]["stage"] in {"publication", "delivery"})

    def price(a, b, label, members):
        if prices is not None:
            return prices.get((a, b, label))
        # The frozen reserve is for a new full ordinary/challenger OEIS comparison.
        # It does not price replaying particular historical ordinals or bank contents.
        return None

    comparisons, quotes = [], {}
    methods = accepted["supported"]
    for method, against in direct.items():
        if method == "00":
            continue
        comparator = "00" if method in methods else "D"
        gains = against[comparator]
        pair = paired_families(panel, refs[method], refs[comparator], order, price, eligible, units)
        if any(a != b and (a is None or b is None or not isclose(a, b, abs_tol=1e-12))
               for a, b in zip(pair["bounds"], (gains["oeis"]["lower_pp"], gains["oeis"]["upper_pp"]))):
            raise ValueError("paired bounds differ from the published direct comparison")
        target, reference = endpoints[method], endpoints[comparator]
        axes = [k for k in ("inference_us", "charged_us") if target.get(k) is not None and
                reference.get(k) is not None and target[k] <= reference[k]]
        if method in methods and target["look"] == reference["look"]:
            axes.append("useful_tokens")
        comparisons.append(dict(method=method, comparator=comparator, oeis_pp=pair.pop("observed_pp"),
                                structural_pp=gains["structural"]["observed_pp"], **pair, cost_axes=axes,
                                crossing=method in methods and any(crossing(curves[s], method, comparator)
                                                                  for s in ("oeis", "structural"))))
        if order and comparator == "00":
            for action in ("oeis_measurement", "matched_family_repeat"):
                quotes[method, action] = accepted["followup_us"] + published
    learners = [r for r in comparisons if r["method"] in methods and r["oeis_pp"] is not None]
    if learners:
        leader = min(learners, key=lambda r: (-r["oeis_pp"], r["method"]))
        for row in learners:
            if row is not leader and leader["oeis_pp"] > 0:
                pair = paired_families(panel, refs[row["method"]], refs[leader["method"]], order,
                                       price, eligible, units)
                row["rivals"] = [dict(pair, comparator=leader["method"])]
    balance = account["remaining"]["elapsed_us"] if remaining_us is None else integer(remaining_us)
    reserve = grant["holdback_us"] if holdback_us is None else integer(holdback_us)
    decision = spending_decision(comparisons, quotes=quotes, diagnostics=diagnostics,
                                remaining_us=balance, holdback_us=reserve, allowed=allowed,
                                verdict=science["decision"]["verdict"])
    choice = decision["preferred"]
    minimum = (minimum_grant_us(choice["marginal_us"]) if choice and choice.get("work")
               and choice["marginal_us"] and choice["funding"] != "insufficient" else None)
    return seal(dict(version="round029-followup-plan/v1", report=science["identity"],
                     minimum_grant_minutes=(minimum + 59_999_999) // 60_000_000 if minimum else None,
                     prescore=frozen["identity"], preparation=accepted["identity"], accounting=account["identity"],
                     matched_oeis_family_us=accepted["followup_us"], publication_us=published,
                     scope="private_opportunities" if eligible is not None else "copied_archives",
                     decision=decision))


def archives(path, qualification):
    science, account = report.verify_release(path, qualification)
    return science, commitment.read(qualification), account


def original(root, folder):
    from oeis_learn.generalization.progressive.contracts import load
    from . import progressive_velocity_wave as wave
    from .identity import confined
    from .progressive_velocity_donation import retained_qualification

    marker = load(confined(folder, wave.MARKER))
    if marker != seal(marker):
        raise ValueError("original comparative controller record required")
    area = confined(folder, "comparative/" + marker["grant"][7:])
    grant = load(confined(area, "grant.json"))
    data = archives(confined(area, "share/" + report.ARCHIVE), retained_qualification(root, grant))
    if data[0]["controller"] != marker or data[2]["grant"] != grant:
        raise ValueError("returned evidence differs from the original donor grant")
    return data, area


def inspected(plan):
    from .progressive_round029 import result

    decision = plan["decision"]
    value = result("plan-followup", "INSPECTED", "Recomputed the next use of the development evidence",
                  decision["spending_action"], last=plan["report"], remaining=decision["remaining_us"],
                  report_ref=plan["report"], receipt=plan, verdict=decision["scientific_verdict"])
    return value, 0


def inspect_archives(path, qualification):
    return inspected(project(*archives(path, qualification)))


def inspect_donor(root, folder):
    from . import progressive_velocity_followup_cpu as cpu

    _, _, plan = cpu.review(root, folder)
    saved = cpu.completed(root, folder, plan)
    if saved is None:
        return inspected(plan)
    from .progressive_round029 import result
    record, path = saved
    return result("plan-followup", "INSPECTED", "Reopened the settled development follow-up",
                  cpu.next_action(record), last=record["identity"], report_ref=plan["report"],
                  remaining=record["remaining"]["elapsed_us"], verdict=record["verdict"],
                  receipt=record, receipt_path=str(path.relative_to(root))), 0
