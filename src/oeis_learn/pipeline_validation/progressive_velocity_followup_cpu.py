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


class Opportunities(dict):
    """Private packets indexed by their original full look and opaque family."""

    def __init__(self, cases=()):
        super().__init__(cases)
        self.diagnostics = []
        self.selections = {}
        self.receipts = {}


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
        if (registered != seal(registered) or registered["coordinates"] != coords
                or registered["grant"] != receipt["grant"] or request != seal(request)
                or request["accepted"] != frozen["preparation"]["identity"] or request["identity"] != receipt["request"]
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


def offer(record, observed, prompt, truth, expected, policies=None, snapshot=None, case_clock=None):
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
    remaining_case_us = 0
    if case_clock and "effective_deadline" in case_clock:
        if (case_clock != seal(case_clock) or case_clock["snapshot"] != snapshot
                or case_clock["prompt"] != prompt["id"] or case_clock["expected"] != expected
                or case_clock["mode"] != "correct" or case_clock["finish"] < case_clock["start"]):
            raise ValueError("original portfolio clock differs from the retained search")
        remaining_case_us = int(1_000_000 * max(0, case_clock["effective_deadline"] - case_clock["finish"]))
    fits = []
    for ordinal, draw, remaining in remaining_ordinals(portfolio, chosen):
        if not draw.get("source") or "seed" not in draw:
            continue
        remaining = min(remaining, remaining_case_us)
        if remaining < 1:
            continue
        packet = original_attempt(prompt["id"], draw, ordinal, draw["fitting"]["outcome"], visible)
        remaining = min(remaining, int(packet["service_seconds"] * 1_000_000))
        remaining_case_us -= remaining
        fits.append(dict(ordinal=ordinal, source=packet["source"], seed=packet["seed"],
                         source_sha256=packet["source_sha256"], original_clock=packet["original_clock"],
                         job_id=draw["fitting"].get("job_id"),
                         remaining_us=remaining))
    # New fits can inform a prospective measurement. They cannot replace the original
    # selection or recover its historical bank unless the original admitted hash agrees.
    if not fits or policies and (not snapshot or any(not f["job_id"] for f in fits)):
        return None
    return dict(base, fits=fits, policies=policies, snapshot=snapshot,
                selection="visible-only/v2" if policies else "visible-only/v1")


def prior_ranker(root):
    """The previously published ranker was fit on the round028 training partition."""
    from oeis_learn.generalization.progressive.program_search_selector import verify_selector
    from .progressive_round028_audit import SESSION as earlier

    share = confined(root, earlier + "/share/round028-selector.zip", exists=False)
    if not share.is_file():
        return None
    area = confined(root, earlier + "/private/cpu-selector-v2", exists=False)
    if not (area / "freeze.json").is_file():
        return None
    verified = verify_selector(share)
    frozen = load(confined(area, "freeze.json"))
    design = load(confined(area, "design.json"))
    model = frozen["model"]
    report = load(confined(area, "result.json"), maximum=MAX_INPUT)
    if (frozen != seal(frozen) or design != seal(design) or model != seal(model)
            or model["version"] != "round028-pairwise-selector/v2"
            or design["identity"] != verified["design"] or model["identity"] != design["model"]
            or frozen["registration"] != design["registration"] or report != seal(report)
            or report["identity"] != verified["report"] or report["design"] != design):
        raise ValueError("selector training freeze differs from the earlier published design")
    from .progressive_research_inputs import ExposureIndex
    training_area = confined(area, "training-0", exists=False)
    if not (training_area / "training-boundary.json").is_file():
        return None
    boundary = load(confined(training_area, "training-boundary.json"))
    training = read_bound_record(training_area, boundary["training"], version="round028-pilot-training/v1")
    stream = training["stream"]
    if (boundary != seal(boundary) or boundary["registration"] != frozen["registration"] or
            stream != seal(stream) or model["stream"] != stream["identity"] or
            stream["seeds"]["training_families"] != model["seed"]):
        raise ValueError("previous selector training cut differs from its published model")
    rows = {r["draw_identity"]: r for r in training["rows"]}
    examples = [dict(case=p["positive_row"], values=rows[p["positive_row"]]["values"][:20],
                     positive=rows[p["positive_row"]]["source"], negative=rows[p["negative_row"]]["source"])
                for p in stream["pairs"]]
    if digest(examples) != model["training"]:
        raise ValueError("previous selector training pairs differ from its published model")
    used = {p[k] for p in stream["pairs"] for k in ("positive_row", "negative_row")}
    exposure = set()
    for key in used:
        exposure.update(ExposureIndex.keys(dict(rows[key], id=key)))
    return model, report["costs"]["bank"], report["identity"], exposure


def assess_banks(offered, observations, load_ranker):
    """Reuse only native/reference verdicts already paid for on this exact recipient."""
    from oeis_learn.fresh.synthesis_policy import validate_selection_envelope
    from oeis_learn.generalization.progressive.program_search_selector import original_bank

    for matched in observations.values():
        known = {}
        conflict = False
        for row in matched:
            obs, selected = row["observation"], row["selection"]
            if selected is None or not obs["scoring"]["complete"] or obs["status"] not in {"solve", "miss"}:
                continue
            sha = validate_selection_envelope(selected)["source_sha256"]
            outcome = obs["status"]
            scoring = obs["scoring"]
            if (obs["candidate_sha256"] != sha or
                    scoring["outcome"] != {"solve": "success", "miss": "continuation_mismatch"}[outcome]
                    or any(scoring[side]["coverage"] != 100 or scoring[side]["outcome"] != "ok"
                           for side in ("production", "reference"))):
                raise ValueError("complete original native and reference verdicts are required")
            if sha in known and known[sha]["status"] != outcome:
                offered.diagnostics.append(dict(method=row["method"], comparator=known[sha]["method"],
                    ref=row["ref"], family=row["family"], invalid_evidence=True, original_scores=[
                        known[sha]["receipt"], obs["receipt"]["identity"]]))
                conflict = True
            known.setdefault(sha, dict(status=outcome, receipt=obs["receipt"]["identity"], method=row["method"]))
        if conflict:
            continue
        witness = next((v["receipt"] for v in known.values() if v["status"] == "solve"), None)
        if witness is None:
            continue
        for row in matched:
            if row["observation"]["status"] != "miss":
                continue
            pool = original_bank(row["portfolio"], row["selection"], row["expected"])
            if pool is None or any(c["source_sha256"] not in known for c in pool):
                continue
            verdicts = {c["source_sha256"]: known[c["source_sha256"]] for c in pool}
            passed = sum(v["status"] == "solve" for v in verdicts.values())
            original = row["observation"]["receipt"]["identity"]
            evidence = dict(method=row["method"], comparator=row["method"], ref=row["ref"],
                            family=row["family"], bank_complete=True, passed_over=passed,
                            proposal_failures=int(not passed), shared_scored_sources=len(verdicts),
                            gap_pp=100 if passed else 0, witness=witness, bank=digest(pool),
                            comparator_policy="original_visible_selection")
            prior = load_ranker() if passed else None
            if passed and prior is not None:
                from .progressive_research_inputs import ExposureIndex
                model, ranking_us, training_report, exposure = prior
                if not exposure.isdisjoint(ExposureIndex.keys(row["witness"])):
                    evidence["limitation"] = "previous selector training overlaps this development case"
                    offered.diagnostics.append(evidence)
                    continue
                evidence.update(ranking_us=integer(ranking_us), training_report=training_report)
                item = dict(original=original, id=row["prompt"]["id"], family=row["family"],
                            method=row["method"], fits=[], programs=[], selected=None,
                            selector=dict(candidates=pool, values=row["prompt"]["values"], model=model),
                            verdicts=verdicts, incumbent=row["observation"]["status"])
                key = digest([original, evidence["bank"], model["identity"]])
                offered.selections[key] = item
                evidence["work"] = [key]
            elif passed:
                evidence["limitation"] = "previously frozen training-only ranker unavailable"
            offered.diagnostics.append(evidence)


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
    offered = Opportunities()
    observations = defaultdict(list)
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
        clocks = {c["prompt"]: c for c in choices["clock"]["clocks"] if c.get("mode") == "correct"}
        prompts, truths = outcome_channels(look, witnesses)
        for position, (member, prompt, truth) in enumerate(zip(look["members"], prompts, truths, strict=True)):
            if member["stratum"] == "retention":
                continue
            case = member["task"]
            handle = hmac.digest(secret, b"case\0" + case.encode(), "sha256").hex()
            family = hmac.digest(secret, member["group"].encode(), "sha256").hex()
            record = choices["records"][handle]
            observed = scored["outcomes"][case]["equal_budget"]
            prompt, truth = dict(prompt, id=handle), dict(truth, id=handle)
            item = offer(record, observed, prompt, truth, look["attempts"],
                         policies=policies, snapshot=choices.get("model"), case_clock=clocks.get(handle))
            receipt = observed["receipt"]
            offered.receipts[ref, family, position] = receipt["identity"]
            observations[handle, receipt["truth_ref"], receipt["scorer_ref"]].append(
                dict(observation=observed, selection=record["selections"]["equal_budget"],
                     portfolio=record.get("costs", {}).get("correct", {}), expected=look["attempts"],
                     method=method, ref=ref, family=family, prompt=prompt, witness=witnesses[case]))
            if item and member["stratum"] == "oeis":
                offered.setdefault((ref, family), []).append(
                    dict(item, method=method, ref=ref, family=family, position=position))
    from functools import cache
    assess_banks(offered, observations, cache(lambda: prior_ranker(root)))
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
    def prefix_units(left, right):
        charged = set()

        def family_units(family, mass):
            # Interleave paired methods at each pre-score case and original ordinal.
            # More attempts on the same recipient can add cost but never another vote.
            cases = defaultdict(dict)
            for ref in (left, right):
                for position, item in enumerate(offered.get((ref, family), ())):
                    cases[item.get("position", position)][ref] = item
            result = []
            for position, pair in sorted(cases.items()):
                receipts = getattr(offered, "receipts", {})
                if ((left, family, position) in receipts and
                        receipts[left, family, position] == receipts.get((right, family, position))):
                    continue
                if len({i["original"] for i in pair.values()}) < len(pair):
                    continue
                steps = defaultdict(list)
                for ref, item in pair.items():
                    for ordinal, amount in original_units(item):
                        steps[ordinal].append((ref, item, amount))
                counted = set()
                for ordinal, entries in sorted(steps.items()):
                    keys, price = [], 0
                    valid = bool(closing)
                    deltas = {left: 0, right: 0}
                    for ref, item, amount in entries:
                        valid &= score_us[ref] > 0
                        keys.append(unit_key(item, ordinal))
                        if not charged:
                            price += closing
                        if ref not in charged:
                            price += score_us[ref]
                        charged.add(ref)
                        price += amount
                        if ref not in counted:
                            deltas[ref] = float(mass)
                        counted.add(ref)
                    result.append(dict(family=family, unit=digest(keys), work=keys,
                                       lower_delta=-deltas[right], upper_delta=deltas[left],
                                       marginal_us=price if valid else None))
            return result
        return family_units

    diagnostics = []
    for row in getattr(offered, "diagnostics", ()):
        price = (score_us[row["ref"]] + closing + row["ranking_us"]
                 if row.get("work") and score_us[row["ref"]] and closing and row["ranking_us"] else None)
        diagnostics.append(dict(row, marginal_us=price))
    return planning.project(*data, eligible=offered, units=prefix_units, diagnostics=diagnostics,
                            remaining_us=remaining_us, holdback_us=holdback_us, allowed=allowed)


def original_units(item):
    if item["fits"]:
        return [(f["ordinal"], f["remaining_us"]) for f in item["fits"]]
    return [(-1, 0)]


def unit_key(item, ordinal):
    return digest([item["original"], ordinal])


def workload(data, plan, offered):
    choice = plan["decision"]["preferred"]
    if not choice or not choice["marginal_us"] or not choice["work"]:
        raise ValueError("no priced decision-changing CPU measurement on original opportunities")
    keys = choice["work"]
    if choice["action"] == "same_bank_selection":
        return [offered.selections[k] for k in keys]
    if choice["action"] != "resolve_missing":
        raise ValueError("measurement needs its own qualified worker and grant")
    refs = {r["method"]: r["roster"] for r in data[1]["preparation"]["schedule"] if r["profile"] == "full"}
    by_key = {unit_key(item, ordinal): (item, ordinal) for family in choice["families"]
              for method in (choice["method"], choice["comparator"])
              for item in offered.get((refs[method], family), ()) for ordinal, _ in original_units(item)}
    packets = {}
    for key in keys:
        item, ordinal = by_key[key]
        packet = packets.setdefault(item["original"], dict(item, fits=[]))
        if ordinal >= 0:
            packet["fits"].append(next(f for f in item["fits"] if f["ordinal"] == ordinal))
    return list(packets.values())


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
    if total < planning.minimum_grant_us(price):
        raise ValueError(f"CPU grant needs {plan['minimum_grant_minutes']} whole minutes including cleanup")
    terms = dict(version="round029-grant/v1", study_id=SESSION, scope="cpu",
                 registration_or_parent_ref=expected, state_root_id=physical_root_id(root),
                 controller_ref=digest([revision, expected, digest(work)]), total_us=total,
                 holdback_us=0, allowed_operations=["cpu", plan["decision"]["preferred"]["action"]],
                 resources=dict(dict.fromkeys(KEYS, 0), elapsed_us=total,
                                native_work=sum(len(i["fits"]) + 2 for i in work if "selector" not in i),
                                attempts=sum(len(i["fits"]) for i in work)))
    approval = seal(dict(version="round029-authorization/v1", terms=digest(terms)))
    grant = seal(dict(terms, authorizing_record_ref=approval["identity"]))
    base = confined(root, "run-state/discovery-authorizations")
    # One authority for this reviewed decision, even if a later invocation changes minutes.
    area = confined(folder, "followup/" + expected[7:], exists=False)
    retain(area / "reviewed-plan.json", plan)
    retain(area / "original-work.json", work)
    retain(area / "parent-preparation.json", data[1]["preparation"])
    retain(area / "grant.json", grant)
    retain(base / (approval["identity"][7:] + ".json"), approval)
    target = base / ("grant-" + grant["identity"][7:] + ".json")
    retain(target, grant)
    return target


def authorize(root, source, minutes, expected):
    from oeis_learn.generalization.progressive.lifecycle import RunStore
    from oeis_learn.generalization.progressive.velocity_records import SESSION
    from .progressive_round028 import candidate_revision

    folder = confined(root, "run-state/discovery/" + SESSION)
    from oeis_learn.generalization.progressive.contracts import _check, schema
    revision = candidate_revision(source, root)
    _check(schema("common")["$defs"]["hash"], expected, {})
    with RunStore.owner(folder):
        area = confined(folder, "followup/" + expected[7:], exists=False)
        if (area / "grant.json").is_file():
            grant = load(confined(area, "grant.json"))
            target = confined(root, "run-state/discovery-authorizations/grant-" + grant["identity"][7:] + ".json",
                              exists=False)
            if target.is_file():
                work = load(confined(area, "original-work.json"), maximum=MAX_INPUT)
                if (grant != seal(grant) or grant != load(target) or grant["registration_or_parent_ref"] != expected
                        or grant["total_us"] != integer(minutes, 1) * 60_000_000
                        or grant["controller_ref"] != digest([revision, expected, digest(work)])):
                    raise ValueError("reopening requires the original reviewed plan, revision and grant")
                return target
        data, offers, plan = review(root, folder)
        return authority(root, folder, revision, minutes, expected, data, offers, plan)


def checked_results(request, work, value):
    if value != seal(value) or value["request"] != request["identity"] or len(value["rows"]) != len(work):
        raise ValueError("CPU result differs from its frozen workload")
    outcomes = []
    for item, row in zip(work, value["rows"], strict=True):
        if "selector" in item:
            from oeis_learn.generalization.progressive.program_search_selector import choose_admissions
            chosen = choose_admissions(**item["selector"])
            if (set(row) != {"original", "selected"} or row["original"] != item["original"] or
                    row["selected"] != chosen or chosen not in item["verdicts"]):
                raise ValueError("selector choice outside its original complete bank")
            original = item["verdicts"][row["selected"]]
            outcomes.append(dict(method=item["method"], family=item["family"], **row,
                                 status=original["status"], reused_score=original["receipt"],
                                 incumbent=item["incumbent"]))
            continue
        statuses = {"solve", "miss", "unresolved", "reproduced_fault"}
        fields = {"original", "status", "ordinals"}
        if row["status"] == "reproduced_fault":
            fields.add("fault")
            fault = row["fault"]
            traces = fault["first"], fault["repeat"]
            if (traces[0] != traces[1] or set(traces[0]) != {"native", "reference", "native_prefix"}
                    or traces[0]["native"] == traces[0]["reference"] and
                    traces[0]["native_prefix"] == digest(item["truth"]["values"][:20])):
                raise ValueError("reproduced fault needs two matching contradictions on the original case")
        if (set(row) != fields or row["original"] != item["original"]
                or row["status"] not in statuses or row["ordinals"] != [f["ordinal"] for f in item["fits"]]):
            raise ValueError("CPU result differs from original case and ordinal order")
        outcomes.append(dict(method=item["method"], family=item["family"], **row))
    return outcomes


def next_action(result):
    return ("qualify_repair" if any(r["status"] == "reproduced_fault" for r in result["outcomes"])
            else "review_measurement")


def completed(root, folder, plan):
    from oeis_learn.generalization.progressive.budgets import BudgetJournal
    from oeis_learn.generalization.progressive.velocity_records import physical_root_id, validate_grant

    path = confined(folder, "followup/" + plan["identity"][7:] + "/result.json", exists=False)
    if not path.is_file():
        return None
    area = path.parent
    record = load(path)
    grant = load(confined(area, "grant.json"))
    approval = load(confined(root, "run-state/discovery-authorizations/" + grant["authorizing_record_ref"][7:] + ".json"))
    validate_grant(grant, approval, root=physical_root_id(root), parent=plan["identity"], action="cpu")
    journal = BudgetJournal.inspect_existing(area / "accounting", grant["identity"], grant["resources"])
    choice = plan["decision"]["preferred"]
    request = load(confined(area, "inputs/" + choice["method"] + "/" + choice["action"] + "/request.json"))
    work = load(confined(area, "original-work.json"), maximum=MAX_INPUT)
    coords = dict(study=grant["identity"], stage="development_followup", method=choice["method"],
                  seed=request["seed"], look=4_000_000, panel="development", profile="full",
                  input_mode="true", role=choice["action"], ordinal=0)
    block = confined(area, "operations/" + operation_key(coords, 0)["logical"][7:])
    paid = load(confined(block, "receipt.json"))
    artifact = read_bound_record(confined(block, f"attempt-{paid['attempt']:04d}"), paid["evidence"]["artifact"],
                                 version="round029-original-opportunity-results/v1")
    if (record != seal(record) or record["plan"] != plan["identity"] or record["parent_report"] != plan["report"]
            or record["grant"] != grant["identity"] or request != seal(request) or request["plan"] != plan["identity"]
            or grant["controller_ref"] != digest([request["candidate"], plan["identity"], digest(work)])
            or paid != seal(paid) or paid["coordinates"] != coords or paid["request"] != request["identity"]
            or record["operation"] != paid["identity"] or record["outcomes"] != paid["evidence"]["outcomes"]
            or record["outcomes"] != checked_results(request, work, artifact) or journal["pending"]
            or journal["remaining"] != record["remaining"] or journal["consumed"]["elapsed_us"] != record["elapsed_us"]):
        raise ValueError("completed CPU measurement differs from its original operation and debit")
    return record, path


def execute(args, root, folder, source, revision, grant, host_factory):
    import runpy
    from oeis_learn.generalization.progressive.budgets import BudgetJournal
    from . import progressive_round029 as command
    from .preparation_recovery import retain
    from .progressive_handoff import stage

    parent = grant["registration_or_parent_ref"]
    area = confined(folder, "followup/" + parent[7:])
    plan = load(confined(area, "reviewed-plan.json"))
    work = load(confined(area, "original-work.json"), maximum=MAX_INPUT)
    accepted = load(confined(area, "parent-preparation.json"))
    choice = plan["decision"]["preferred"]
    if (plan != seal(plan) or plan["identity"] != parent or accepted != seal(accepted)
            or accepted["identity"] != plan["preparation"] or grant["scope"] != "cpu"
            or choice["action"] not in grant["allowed_operations"]
            or grant["controller_ref"] != digest([revision, parent, digest(work)])
            or grant != load(confined(area, "grant.json"))):
        raise ValueError("original separately authorized CPU work required")
    journal = BudgetJournal(area / "accounting", grant["identity"], grant["resources"])
    operator = runpy.run_path(str(confined(source, "specs/016-measure-learning-velocity/validation/qualify_continuation.py")))
    wheel = physical.runtime(root, folder, accepted)
    runtime = dict(path=wheel, wheel=accepted["wheel"], source=accepted["source"], image=accepted["image"],
                   installation=operator["control_installation_peak"](wheel, area))
    host = command.comparative_host(host_factory, accepted, args, source_root=source, workspace=root, revision=revision)
    extra = []
    if choice["action"] == "same_bank_selection":
        # Scoring stays with the custodian. The selector can see only the original
        # bank, the previously frozen ranker and the recipient's 20 visible values.
        projection = dict(rows=[dict(original=i["original"], **i["selector"]) for i in work])
        selector = confined(source, "src/oeis_learn/generalization/progressive/program_search_selector.py")
        extra = [(selector, "/work/inputs/frozen-selector.py")]
    else:
        projection = dict(rows=work)
    request = seal(dict(version=operator["FOLLOWUP"], phase=choice["action"], method=choice["method"],
                        comparator=choice["comparator"], seed=accepted["seed"], plan=parent, candidate=revision,
                        data=digest(projection), source=accepted["source"], wheel=accepted["wheel"], image=accepted["image"],
                        maximum_us=planning.minimum_grant_us(choice["marginal_us"])))
    cost = {k: grant["resources"][k] for k in ("attempts","native_work")}
    paid, _ = operator["run_control_stage"](
        root, source, area, grant, journal, host, runtime, request, projection, cost, extra,
        lambda value: dict(outcomes=checked_results(request, work, value)), stage)
    balance = journal.snapshot()
    result = seal(dict(version="round029-followup-result/v1", parent_report=plan["report"],
                       plan=parent, grant=grant["identity"], operation=paid["identity"],
                       method=choice["method"], comparator=choice["comparator"], action=choice["action"],
                       outcomes=paid["evidence"]["outcomes"], evidence=choice["evidence"],
                       reused_search=True, marginal_us=choice["marginal_us"], marginal_hours=choice["marginal_hours"],
                       elapsed_us=balance["consumed"]["elapsed_us"], remaining=balance["remaining"],
                       verdict=plan["decision"]["scientific_verdict"]))
    path = area / "result.json"
    retain(path, result)
    return command.result("cpu", "COMPLETE", "Verified original-opportunity CPU follow-up", next_action(result),
                          last=result["identity"], remaining=balance["remaining"]["elapsed_us"],
                          receipt=result, receipt_path=str(path.relative_to(root)), report_ref=result["identity"],
                          verdict=result["verdict"]), 0
