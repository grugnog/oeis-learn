"""Recover the original private choices needed for a separately funded CPU replay."""

import hmac
from collections import defaultdict

from oeis_learn.generalization.progressive.contracts import digest, load, read_bound_record, seal
from oeis_learn.generalization.progressive.trials import integer
from oeis_learn.generalization.progressive.velocity_records import operation_key

from . import progressive_velocity_followup as planning
from . import progressive_velocity_wave as wave
from . import progressive_velocity_wave_host as physical
from .identity import confined
from .progressive_round028_pilot import outcome_channels
from .progressive_velocity_broad_host import MAX_INPUT


def search_choices(area, frozen, account, method):
    for logical, item in frozen["operations"].items():
        coords = item["coordinates"]
        if (coords["stage"], coords["method"], coords["profile"], coords["role"]) != (
                "exploration", method, "full", "search"):
            continue
        block = confined(area, "operations/" + logical[7:])
        receipt = load(confined(block, "receipt.json"))
        if (receipt != seal(receipt) or receipt["grant"] != account["grant"]["identity"]
                or receipt["coordinates"] != coords
                or operation_key(coords, receipt["attempt"]) != receipt["operation"]
                or not any(d["logical"] == logical and d["operation"] == "dispatch" and
                           d["attempt"] == receipt["attempt"] for d in account["dispatches"])):
            raise ValueError("original paid search receipt differs from the settled operation")
        out = confined(block, f"attempt-{receipt['attempt']:04d}")
        registered = load(confined(block, "input.json"))
        request = registered["request"]
        projection = load(confined(area, "projections/" + request["data"][7:] + ".json"), maximum=MAX_INPUT)
        if (registered != seal(registered) or request != seal(request) or request["identity"] != receipt["request"]
                or request["coordinate"] != digest(coords) or digest(projection) != request["data"]):
            raise ValueError("retained search policy differs from its original request")
        recipe = projection["recipe"]
        ref = receipt["evidence"]["artifact"]
        return (read_bound_record(out, ref, version="discovery-candidates/v1"), ref,
                recipe.get("base_recipe", recipe).get("pipeline"))
    raise ValueError("missing full-profile search receipt")


def remaining_ordinals(portfolio, chosen):
    """Only issued fits with provably unused service time can consume it once more."""
    if chosen is not None or "details" not in portfolio:
        return []
    packets = []
    for i, draw in enumerate(portfolio["details"]):
        if i != draw["position"]:
            raise ValueError("original attempt order differs")
        fit = draw["fitting"]
        clock = fit.get("clock", {})
        if (fit["complete"] or not draw["generation"]["complete"] or
                not {"completed", "admitted", "deadline"} <= clock.keys() or
                not clock["admitted"] <= clock["completed"] < clock["deadline"]):
            continue
        spent_until = max(clock["completed"], clock.get("owner_observed", clock["completed"]))
        if spent_until < clock["deadline"]:
            packets.append((i, draw, int(1_000_000 * (clock["deadline"] - spent_until))))
    return packets


def offer(record, observed, prompt, truth, expected, policies=None, snapshot=None):
    """Derive the work from already issued sources. This stage does no private rescoring."""
    from oeis_learn.fresh.synthesis_policy import validate_selection_envelope
    from oeis_learn.generalization.selector_fit_replay import original_attempt
    from oeis_learn.synthesis.admission import VisiblePrompt, source_identity

    receipt = observed["receipt"]
    chosen = record["selections"]["equal_budget"]
    if ((digest(chosen) if chosen is not None else None) != receipt["choice_ref"]
            or digest(truth) != receipt["truth_ref"] or observed["upstream"] != record["arm_evidence"]["equal_budget"]):
        raise ValueError("original selection, scoring recipient or evidence differs")
    if observed["status"] != "unresolved":
        return None
    visible = VisiblePrompt(tuple(prompt["indices"]), tuple(prompt["values"]))
    base = dict(id=truth["id"], truth=truth, selected=None, fits=[], programs=[],
                original=receipt["identity"], expected=expected)
    if chosen is not None:
        item = validate_selection_envelope(chosen)
        sha = item["source_sha256"]
        if (source_identity(item["source"]) != sha or chosen["prompt_sha256"] != visible.sha256
                or observed["scoring"]["complete"]):
            raise ValueError("unresolved sealed choice differs from the original admission")
        return dict(base, selected=sha, programs=[dict(source=item["source"], sha256=sha)])
    portfolio = record.get("costs", {}).get("correct", {})
    fits = []
    for ordinal, draw, remaining in remaining_ordinals(portfolio, chosen):
        if remaining < 1:
            continue
        packet = original_attempt(prompt["id"], draw, ordinal, draw["fitting"]["outcome"], visible)
        fits.append(dict(ordinal=ordinal, source=packet["source"], seed=packet["seed"],
                         source_sha256=packet["source_sha256"], original_clock=packet["original_clock"],
                         job_id=draw["fitting"].get("job_id"),
                         remaining_us=min(remaining, int(packet["service_seconds"] * 1_000_000))))
    # New fits can inform a prospective measurement. They cannot replace the original
    # selection or recover its historical bank unless the original admitted hash agrees.
    if not fits or policies and (not snapshot or any(not f["job_id"] for f in fits)):
        return None
    return dict(base, fits=fits, policies=policies, snapshot=snapshot,
                selection="visible-only/v2" if policies else "visible-only/v1")


def inventory(root, folder, area, data):
    science, frozen, account = data
    accepted = frozen["preparation"]
    regdir = confined(folder, "registrations/" + accepted["registration"][7:])
    reg = load(confined(regdir, "velocity-registration.json"))
    if reg != seal(reg) or reg["identity"] != accepted["registration"] or reg["scope"] != "exploration":
        raise ValueError("original development registration required")
    witnesses = physical.panel(root, folder, reg)
    key = wave.family_key(folder)
    if key["identity"] != frozen["controller"]["family_labels"]:
        raise ValueError("original private family crosswalk required")
    secret = bytes.fromhex(key["key"])
    offered = defaultdict(list)
    for row in accepted["schedule"]:
        if row["profile"] != "full":
            continue
        ref, method = row["roster"], row["method"]
        point = science["statistics"]["points"][ref]
        measurement = load(confined(regdir, "measurements/" + point["measurement"][7:] + ".json"), maximum=MAX_INPUT)
        scored, look = measurement["scores"], measurement["probe"]["look"]
        if (measurement != seal(measurement) or measurement["identity"] != point["measurement"]
                or scored != seal(scored) or scored["identity"] != point["score"] or look["identity"] != ref):
            raise ValueError("private measurement differs from the attested publication")
        choices, origin, policies = search_choices(area, frozen, account, method)
        if scored["candidates"] != origin["sha256"]:
            raise ValueError("private choice bytes differ from the published measurement")
        prompts, truths = outcome_channels(look, witnesses)
        for member, prompt, truth in zip(look["members"], prompts, truths, strict=True):
            if member["stratum"] != "oeis":
                continue
            case = member["task"]
            handle = hmac.digest(secret, b"case\0" + case.encode(), "sha256").hex()
            family = hmac.digest(secret, member["group"].encode(), "sha256").hex()
            item = offer(choices["records"][handle], scored["outcomes"][case]["equal_budget"],
                         dict(prompt, id=handle), dict(truth, id=handle), look["attempts"],
                         policies=policies, snapshot=choices.get("model"))
            if item:
                offered[ref, family].append(dict(item, method=method, ref=ref, family=family))
    return offered


def private_plan(data, offered, *, remaining_us=None, holdback_us=None, allowed=()):
    science, frozen, account = data
    full = [r for r in frozen["preparation"]["schedule"] if r["profile"] == "full"]
    panels = {r["roster"]: r for r in full}
    # Charge a conservative measured full scoring pass per participating method,
    # including cold startup, and both original publication stages. Previously
    # selected cases with a settled score are reused at zero incremental cost.
    score_us = {}
    for ref in panels:
        spans = [science["statistics"]["costs"][key] for key in science["statistics"]["points"][ref]["work"]]
        score_us[ref] = sum(s["charged_us"] for s in spans if s["role"] == "score")
    closing = sum(d["work"]["elapsed_us"] for d in account["dispatches"] if
                  frozen["operations"][d["logical"]]["coordinates"]["stage"] in {"publication", "delivery"})
    prices = {}
    for l in panels:
        for r in panels:
            for f in frozen["families"]["full"]:
                fam = f["family"]
                sides = [ref for ref in (l, r) if (ref, fam) in offered]
                if not sides:
                    continue
                fit_us = sum(p["remaining_us"] for ref in sides for item in offered[ref, fam] for p in item["fits"])
                prices[l, r, fam] = (sum(score_us[ref] for ref in sides) + closing + fit_us
                                      if closing and all(score_us[ref] > 0 for ref in sides) else None)
    return planning.project(*data, eligible=offered, prices=prices, remaining_us=remaining_us,
                            holdback_us=holdback_us, allowed=allowed)


def workload(data, plan, offered):
    choice = plan["decision"]["preferred"]
    if not choice or choice["action"] != "resolve_missing" or not choice["families"] or not choice["marginal_us"]:
        raise ValueError("no priced decision-changing CPU measurement on original opportunities")
    refs = {r["method"]: r["roster"] for r in data[1]["preparation"]["schedule"] if r["profile"] == "full"}
    return [item for family in choice["families"] for method in (choice["method"], choice["comparator"])
            for item in offered.get((refs[method], family), [])]


def review(root, folder):
    data, area = planning.original(root, folder)
    offers = inventory(root, folder, area, data)
    return data, offers, private_plan(data, offers)


def authority(root, folder, revision, minutes, expected, data, offers, plan):
    """Bind one operator decision to the original report, exact inputs and finite ceiling."""
    from oeis_learn.generalization.progressive.budgets import KEYS
    from oeis_learn.generalization.progressive.velocity_records import SESSION, physical_root_id
    from .preparation_recovery import retain

    if expected != plan["identity"] or plan != private_plan(data, offers):
        raise ValueError("the operator's reviewed private plan differs")
    if plan["decision"]["preferred"] and plan["decision"]["preferred"]["funding"] == "insufficient":
        raise ValueError("the priced follow-up exceeds the spendable balance after holdback")
    work = workload(data, plan, offers)
    price = plan["decision"]["preferred"]["marginal_us"]
    total = integer(minutes, 1) * 60_000_000
    # The existing role supervisor reserves 120 seconds for proven container cleanup.
    if total < price + 120_000_000 or total < 121_000_000:
        raise ValueError(f"CPU grant needs {max(price + 120_000_000, 121_000_000)} microseconds including cleanup")
    terms = dict(version="round029-grant/v1", study_id=SESSION, scope="cpu",
                 registration_or_parent_ref=expected, state_root_id=physical_root_id(root),
                 controller_ref=digest([revision, expected, digest(work)]), total_us=total,
                 holdback_us=0, allowed_operations=["cpu", "resolve_missing"],
                 resources=dict(dict.fromkeys(KEYS, 0), elapsed_us=total,
                                native_work=sum(len(i["programs"]) + 2 * len(i["fits"]) for i in work),
                                attempts=sum(len(i["fits"]) for i in work)))
    approval = seal(dict(version="round029-authorization/v1", terms=digest(terms)))
    grant = seal(dict(terms, authorizing_record_ref=approval["identity"]))
    base = confined(root, "run-state/discovery-authorizations")
    # One authority for this reviewed decision, even if a later invocation changes minutes.
    retain(folder / "followup" / expected[7:] / "grant.json", grant)
    retain(base / (approval["identity"][7:] + ".json"), approval)
    target = base / ("grant-" + grant["identity"][7:] + ".json")
    retain(target, grant)
    return target


def authorize(root, source, minutes, expected):
    from oeis_learn.generalization.progressive.lifecycle import RunStore
    from oeis_learn.generalization.progressive.velocity_records import SESSION
    from .progressive_round028 import candidate_revision

    folder = confined(root, "run-state/discovery/" + SESSION)
    with RunStore.owner(folder):
        data, offers, plan = review(root, folder)
        return authority(root, folder, candidate_revision(source, root), minutes, expected, data, offers, plan)


def checked_results(request, work, value):
    if value != seal(value) or value["request"] != request["identity"] or len(value["rows"]) != len(work):
        raise ValueError("CPU result differs from its frozen workload")
    outcomes = []
    for item, row in zip(work, value["rows"], strict=True):
        statuses = {"solve", "miss", "unresolved", "reproduced_fault"}
        if (set(row) != {"original", "status", "ordinals"} or row["original"] != item["original"]
                or row["status"] not in statuses or row["ordinals"] != [f["ordinal"] for f in item["fits"]]):
            raise ValueError("CPU result differs from original case and ordinal order")
        outcomes.append(dict(method=item["method"], family=item["family"], **row))
    return outcomes


def execute(args, root, folder, source, revision, grant, host_factory):
    import runpy
    from oeis_learn.generalization.progressive.budgets import BudgetJournal
    from . import progressive_round029 as command
    from .preparation_recovery import retain
    from .progressive_handoff import stage

    data, offers, plan = review(root, folder)
    accepted = data[1]["preparation"]
    work = workload(data, plan, offers)
    parent = plan["identity"]
    area = confined(folder, "followup/" + parent[7:])
    if (grant["scope"] != "cpu" or parent != grant["registration_or_parent_ref"]
            or "resolve_missing" not in grant["allowed_operations"]
            or grant["controller_ref"] != digest([revision, parent, digest(work)])
            or grant != load(confined(area, "grant.json"))):
        raise ValueError("original separately authorized CPU work required")
    journal = BudgetJournal(area / "accounting", grant["identity"], grant["resources"])
    operator = runpy.run_path(str(confined(source, "specs/016-measure-learning-velocity/validation/qualify_continuation.py")))
    wheel = physical.runtime(root, folder, accepted)
    runtime = dict(path=wheel, wheel=accepted["wheel"], source=accepted["source"], image=accepted["image"],
                   installation=operator["control_installation_peak"](wheel, area))
    host = command.comparative_host(host_factory, accepted, args, source_root=source, workspace=root, revision=revision)
    projection = dict(rows=work)
    choice = plan["decision"]["preferred"]
    request = seal(dict(version=operator["FOLLOWUP"], phase="resolve_missing", method=choice["method"],
                        comparator=choice["comparator"], seed=accepted["seed"], plan=parent, candidate=revision,
                        data=digest(projection), source=accepted["source"], wheel=accepted["wheel"], image=accepted["image"]))
    cost = {k: grant["resources"][k] for k in ("attempts","native_work")}
    paid, _ = operator["run_control_stage"](
        root, source, area, grant, journal, host, runtime, request, projection, cost, [],
        lambda value: dict(outcomes=checked_results(request, work, value)), stage)
    balance = journal.snapshot()
    result = seal(dict(version="round029-followup-result/v1", parent_report=data[0]["identity"],
                       plan=parent, grant=grant["identity"], operation=paid["identity"],
                       method=choice["method"], comparator=choice["comparator"], action=choice["action"],
                       outcomes=paid["evidence"]["outcomes"], marginal_us=choice["marginal_us"],
                       elapsed_us=balance["consumed"]["elapsed_us"], remaining=balance["remaining"],
                       verdict=data[0]["decision"]["verdict"]))
    path = area / "result.json"
    retain(path, result)
    following = "qualify_repair" if any(r["status"] == "reproduced_fault" for r in result["outcomes"]) else "review_measurement"
    return command.result("cpu", "COMPLETE", "Verified original-opportunity CPU follow-up", following,
                          last=result["identity"], remaining=balance["remaining"]["elapsed_us"],
                          receipt=result, receipt_path=str(path.relative_to(root)), report_ref=result["identity"]), 0
