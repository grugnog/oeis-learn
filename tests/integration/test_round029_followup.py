"""The follow-up reads the original opportunity and owns a separate finite grant."""

import copy
from pathlib import Path
import runpy

import pytest

from oeis_learn.generalization.progressive.contracts import digest, load, seal
from oeis_learn.generalization.progressive.velocity_records import physical_root_id, validate_grant
from oeis_learn.pipeline_validation import progressive_velocity_followup as followup
from oeis_learn.pipeline_validation import progressive_velocity_followup_cpu as cpu
from oeis_learn.synthesis.contracts import ResourceProfile
from tests.unit.test_selector_validation import GOOD, envelope


ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "specs/016-measure-learning-velocity/validation/qualify_continuation.py"


def joint(status, equality):
    return dict(status=status, equality=equality, complete=status != "unresolved", closed=status != "unresolved")


def public_data():
    refs = {"00": digest("ordinary"), "04": digest("small batch"), "D": digest("D")}
    roster = list(refs.values())
    f = digest("family")[7:]
    panels = dict(rosters=roster, families=[dict(family=f, stratum="oeis", frozen_size=1,
        patterns=[dict(count=1, outcomes=[joint("miss", 0), joint("unresolved", 1), joint("miss", 2)])])])
    looks = {m: dict(look=4_000_000, charged_us=5_000_000) for m in refs}
    curves = {s: dict(endpoints=looks, curves={}, budgets={}) for s in ("oeis", "structural")}
    close, score = digest("delivery"), digest("score")
    accepted = seal(dict(supported=["00","04"], followup_us=11_000_000, seed=29,
        image=digest("image"), wheel=digest("wheel"), source=digest("source"), schedule=[
        dict(method=m, roster=ref, profile="full") for m, ref in refs.items()]))
    grant = seal(dict(holdback_us=11_000_000))
    science = seal(dict(version=followup.report.VERSION, accepted=accepted["identity"],
        grant=grant["identity"], direct={"04": {"00": {"oeis": dict(lower_pp=0, upper_pp=100),
            "structural": dict(observed_pp=0)}}}, curves=curves, statistics=dict(panels={"full":panels},
            points={ref: {"work":[score]} for ref in roster},
            costs={score:dict(role="score", charged_us=5_000_000)}), decision=dict(verdict="inconclusive")))
    frozen = seal(dict(preparation=accepted, grant=grant, families={"full":[dict(family=f, stratum="oeis")]},
                       operations={close: dict(coordinates=dict(stage="delivery"))}))
    account = seal(dict(grant=grant, report=science["identity"], remaining=dict(elapsed_us=400_000_000),
                        dispatches=[dict(logical=close,work=dict(elapsed_us=2_000_000))]))
    return (science, frozen, account), refs, f


def packet():
    choice = envelope(GOOD)
    seq = list(map(str,range(100)))
    truth = dict(id="opaque", indices=seq, values=seq)
    prompt = dict(id="opaque",indices=seq[:20],values=seq[:20])
    upstream = dict(complete=True)
    obs = dict(receipt=dict(identity=digest("measured"), truth_ref=digest(truth), choice_ref=digest(choice)),
               upstream=upstream, status="unresolved", scoring=dict(complete=False))
    record = dict(selections=dict(equal_budget=choice), arm_evidence=dict(equal_budget=upstream))
    return record, obs, prompt, truth


def test_paid_plan_uses_original_choice_and_rejects_a_different_grant(tmp_path):
    data, refs, family = public_data()
    record, obs, prompt, truth = packet()
    item = cpu.offer(record, obs, prompt, truth, 8)
    offers = {(refs["04"], family): [dict(item, family=family, method="04", ref=refs["04"])]}
    plan = cpu.private_plan(data, offers)
    choice = plan["decision"]["preferred"]
    assert choice["marginal_us"] == 7_000_000 and choice["families"] == [family]
    assert cpu.workload(data,plan,offers) == offers[refs["04"],family]
    folder = tmp_path / "study"
    folder.mkdir()
    (tmp_path/"run-state/discovery-authorizations").mkdir(parents=True)
    path = cpu.authority(tmp_path,folder,"c"*40,3,plan["identity"],data,offers,plan)
    grant = load(path)
    approval = load(path.parent/(grant["authorizing_record_ref"][7:]+".json"))
    validate_grant(grant,approval,root=physical_root_id(tmp_path),parent=plan["identity"],action="cpu")
    assert grant["resources"]["native_work"] == 2 and grant["resources"]["attempts"] == 0
    assert cpu.authority(tmp_path,folder,"c"*40,3,plan["identity"],data,offers,plan) == path
    with pytest.raises(ValueError):
        cpu.authority(tmp_path,folder,"c"*40,4,plan["identity"],data,offers,plan)
    with pytest.raises(ValueError):
        cpu.authority(tmp_path,folder,"c"*40,3,data[0]["identity"],data,offers,plan)
    with pytest.raises(ValueError, match="selection"):
        cpu.offer(record, obs, prompt, dict(truth,id="other"), 8)


def test_shared_unresolved_receipts_cancel_and_partial_family_credit_is_bounded():
    panel = dict(rosters=["a","b"], families=[dict(family="x",stratum="oeis",frozen_size=3,
        patterns=[dict(count=1,outcomes=[joint("unresolved",0),joint("unresolved",0)]),
                  dict(count=2,outcomes=[joint("unresolved",0),joint("miss",1)])])])
    result = followup.paired_families(panel,"a","b",["x"],lambda *a:10,{("a","x"):[{}]})
    assert result["bounds"] == pytest.approx([0,200/3])
    assert result["cases"][0]["upper_delta"] == pytest.approx(100/3)
    missing = followup.paired_families(panel,"a","b",["x"],lambda *a:10,{})
    assert missing["cases"] == [] and missing["bounds"] == result["bounds"]


def test_original_clock_and_owner_observation_limit_ordered_offers():
    def draw(i, end, owner):
        return dict(position=i, generation=dict(complete=True), fitting=dict(complete=False,
            clock=dict(admitted=2, completed=end, owner_observed=owner, deadline=6)))
    p = dict(details=[draw(0,5,7),draw(1,3,5),draw(2,4,6)])
    assert [(i,us) for i,_,us in cpu.remaining_ordinals(p,None)] == [(1,1_000_000)]
    assert cpu.remaining_ordinals(p, digest("already chosen")) == []
    with pytest.raises(ValueError,match="order"):
        cpu.remaining_ordinals(dict(details=p["details"][1:]),None)


def test_original_selected_scoring_replays_without_draws_and_binds_its_receipt(tmp_path):
    actions = runpy.run_path(str(HELPER))
    item = cpu.offer(*packet(), 8)
    item.update(family="opaque-family", method="04")
    class Native:
        limits = ResourceProfile()
        def execute(self, source, indices, *, deadline):
            assert source == GOOD
            return dict(outcome="ok", values=indices)
    request = seal(dict(test="original costed replay"))
    ref = actions["replay_issued_choices"](tmp_path,request,dict(rows=[item]),Native())["artifact"]
    result = load(tmp_path/"output"/ref["path"])
    assert cpu.checked_results(request,[item],result)[0]["status"] == "solve"
    changed = copy.deepcopy(result)
    changed["rows"][0]["ordinals"] = [0]
    with pytest.raises(ValueError,match="order"):
        cpu.checked_results(request,[item],seal(changed))
    with pytest.raises(ValueError,match="source"):
        actions["replay_issued_choices"](tmp_path,request,dict(rows=[dict(item,selected=digest("wrong"))]),Native())


def test_private_prefix_consumes_only_the_first_original_ordinal_and_shared_setup_once():
    data, refs, family = public_data()
    base = dict(cpu.offer(*packet(), 8), selected=None, programs=[], family=family, method="04")
    fits = [dict(ordinal=1, remaining_us=3), dict(ordinal=5, remaining_us=10)]
    offers = {(refs["04"], family): [dict(base, fits=fits)]}
    plan = cpu.private_plan(data, offers)
    assert plan["decision"]["preferred"]["marginal_us"] == 7_000_003
    assert cpu.workload(data, plan, offers)[0]["fits"] == fits[:1]
    shared = cpu.Opportunities(offers)
    for method in ("04", "00"):
        shared.receipts[refs[method], family, 0] = base["original"]
    assert cpu.private_plan(data, shared)["decision"]["preferred"]["work"] == []


def bank_rows(ref):
    from oeis_learn.generalization.progressive.program_search_selector import fit_ranker
    from tests.unit.test_selector_validation import BAD, PROMPT
    values = list(PROMPT.values)
    fixed, other = envelope(BAD), envelope(GOOD)
    programs = [c["selected"] for c in (fixed, other)]
    portfolio = dict(complete=True, equal_budget=fixed, archive=dict(omitted=[], retained=[
        dict(id=p["source_sha256"], source=p["source"], cost=p["cost"]) for p in programs]),
        details=[dict(position=i, fitting=dict(admission=[dict(outcome="verified_solution",
            source_sha256=p["source_sha256"])])) for i, p in enumerate(programs)])
    rows = []
    for name, choice, outcome in [("04", fixed, "miss"), ("D", other, "solve")]:
        receipt = digest(["paid", name])
        rows.append(dict(method=name, ref=ref, family="family", expected=2,
                         selection=choice, portfolio=portfolio if name == "04" else {},
                         prompt=dict(id="opaque", indices=list(PROMPT.indices), values=values),
                         witness=dict(id="case", indices=list(map(str, range(100))), values=list(map(str, range(100)))),
                         observation=dict(receipt=dict(identity=receipt), candidate_sha256=choice["selected"]["source_sha256"],
                             scoring=dict(complete=True, outcome="success" if outcome == "solve" else "continuation_mismatch",
                                          production=dict(coverage=100, outcome="ok"), reference=dict(coverage=100, outcome="ok")),
                             status=outcome)))
    model = fit_ranker([dict(case="independent training case", values=values, positive=GOOD, negative=BAD)])
    return rows, model


def test_only_an_entire_paid_original_bank_earns_visible_only_reselection(tmp_path):
    from shutil import copyfile
    data, refs, _ = public_data()
    rows, model = bank_rows(refs["04"])
    offers = cpu.Opportunities()
    cpu.assess_banks(offers, {"case": rows}, lambda: (model, 30, digest("previous selector"), set()))
    plan = cpu.private_plan(data, offers)
    choice = plan["decision"]["preferred"]
    assert (choice["action"], choice["comparator"], choice["marginal_us"]) == ("same_bank_selection", "04", 7_000_030)
    assert choice["evidence"]["shared_scored_sources"] == 2
    item, = cpu.workload(data, plan, offers)
    projection = dict(rows=[dict(original=item["original"], **item["selector"])])
    path = tmp_path / "inputs/frozen-selector.py"
    path.parent.mkdir()
    copyfile(ROOT / "src/oeis_learn/generalization/progressive/program_search_selector.py", path)
    request = seal(dict(data=digest(projection)))
    api = runpy.run_path(str(HELPER))
    ref = api["select_original_bank"](tmp_path, request, projection)["artifact"]
    outcome, = cpu.checked_results(request, [item], load(tmp_path / "output" / ref["path"]))
    assert outcome["status"] == "solve" and outcome["incumbent"] == "miss"
    assert outcome["reused_score"] == rows[1]["observation"]["receipt"]["identity"]
    projection["rows"][0]["verdicts"] = item["verdicts"]
    with pytest.raises(ValueError, match="visible"):
        api["select_original_bank"](tmp_path, request, projection)

    from oeis_learn.pipeline_validation.progressive_research_inputs import ExposureIndex
    overlap = cpu.Opportunities()
    trained_here = set(ExposureIndex.keys(rows[0]["witness"]))
    cpu.assess_banks(overlap, {"case": rows}, lambda: (model, 30, digest("previous selector"), trained_here))
    assert not overlap.selections and "overlaps" in overlap.diagnostics[0]["limitation"]
    rows[0]["portfolio"]["complete"] = False
    offers = cpu.Opportunities()
    cpu.assess_banks(offers, {"case": rows}, lambda: (model, 30, digest("previous selector"), set()))
    assert not offers.diagnostics and not offers.selections
    rows[0]["portfolio"]["complete"] = True
    rows[0]["portfolio"]["archive"]["retained"].pop()
    rows[0]["portfolio"]["details"] = rows[0]["portfolio"]["details"][:1]
    rows[0]["expected"] = 1
    cpu.assess_banks(offers, {"case": rows}, lambda: (model, 30, digest("previous selector"), set()))
    assert offers.diagnostics[0]["proposal_failures"] == 1 and not offers.selections
    assert any(o["action"] == "structure_search" for o in cpu.private_plan(data, offers)["decision"]["options"])


@pytest.mark.parametrize("mode", ["resolve_missing", "reproduced_fault", "same_bank_selection"])
def test_funded_cpu_entry_point_is_single_use_and_reopens_the_same_result(tmp_path, monkeypatch, mode):
    from shutil import copyfile
    from types import SimpleNamespace
    from zipfile import ZipFile
    from oeis_learn.generalization.progressive.campaign import velocity_policy
    from oeis_learn.generalization.progressive.contracts import atomic_write
    from oeis_learn.generalization.progressive.velocity_records import SESSION
    from oeis_learn.pipeline_validation import progressive_handoff as handoff
    from oeis_learn.pipeline_validation import progressive_round028 as donor
    from oeis_learn.pipeline_validation import progressive_round029 as command

    data, refs, family = public_data()
    wheel = tmp_path / "science.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("worker.py", "")
    offers = cpu.Opportunities()
    if mode == "same_bank_selection":
        matched, model = bank_rows(refs["04"])
        cpu.assess_banks(offers, {"case": matched}, lambda: (model, 30, digest("previous selector"), set()))
    else:
        offers[refs["04"], family] = [dict(cpu.offer(*packet(), 8), family=family, method="04")]
    plan = cpu.private_plan(data, offers)
    revision = "b" * 40
    folder = tmp_path / "run-state/discovery" / SESSION
    folder.mkdir(parents=True)
    (tmp_path / "run-state/discovery-authorizations").mkdir()
    grant = cpu.authority(tmp_path, folder, revision, 3, plan["identity"], data, offers, plan)
    monkeypatch.setattr(cpu, "review", lambda *_: (data, offers, plan))
    monkeypatch.setattr(command, "candidate_revision", lambda *_: revision)
    monkeypatch.setattr(donor, "git", lambda root, cmd, *a: velocity_policy()["donor_revision"] if cmd == "rev-parse" else None)
    monkeypatch.setattr(cpu.physical, "runtime", lambda *_: wheel)
    host = SimpleNamespace(policy=dict(free_disk_floor_bytes=0, runtime=dict(adapter_sha256="fixture")))
    api = runpy.run_path(str(HELPER))
    monkeypatch.setitem(api["run_control_stage"].__globals__, "control_capacity",
                        lambda *a, **kw: [dict(deficit_bytes=0, deficit_inodes=0)])
    monkeypatch.setattr(runpy, "run_path", lambda path: api)
    calls = []
    class Native:
        limits = ResourceProfile()
        def execute(self, source, indices, *, deadline):
            return dict(outcome="ok", values=indices if mode != "reproduced_fault" else ["0"] * 100)

    def stage(host, source, image, out, argv, *, gpu, seconds, readonly_inputs):
        assert not gpu and seconds <= 8
        mounts = {k: p for p, k in readonly_inputs}
        req = load(mounts["/work/inputs/request.json"])
        payload = load(mounts["/work/inputs/data.json"])
        calls.append(req["identity"])
        role = tmp_path / "child"
        if mode == "same_bank_selection":
            assert set(payload["rows"][0]) == {"original", "model", "values", "candidates"}
            target = role / "inputs/frozen-selector.py"
            target.parent.mkdir(parents=True)
            copyfile(mounts["/work/inputs/frozen-selector.py"], target)
            ref = api["select_original_bank"](role, req, payload)["artifact"]
        else:
            ref = api["replay_issued_choices"](role, req, payload, Native())["artifact"]
        target = out / ref["path"]
        target.parent.mkdir(parents=True)
        copyfile(role / "output" / ref["path"], target)
        binds = [dict(Type="bind", Source=str(p), Destination=k, RW=False) for k, p in mounts.items()]
        binds.append(dict(Type="bind", Source=str(out), Destination="/work/output", RW=True))
        atomic_write(out / "container-inspect.json", [dict(Image=image, Mounts=binds,
            HostConfig=dict(NetworkMode="none", ReadonlyRootfs=True, Privileged=False, Devices=[]))])
        atomic_write(out / "process.json", dict(outcome="COMPLETE", returncode=0, cleanup_failure=False))
        atomic_write(out / "cleanup.json", dict(acknowledged=True, within_bound=True))
        atomic_write(out / "producer.json", seal(dict(artifact=ref, native=digest("native"),
                                                      request=req["identity"], worker_us=1)))
    monkeypatch.setattr(handoff, "stage", stage)
    args = SimpleNamespace(action="cpu", workspace=str(tmp_path), archive=None, qualification_archive=None,
                           authority=str(grant))
    def launch():
        result, exit_code = command.execute(args, ROOT, host_factory=lambda *a, **kw: host)
        assert exit_code == 0, result
        return result
    result = launch()
    assert launch() == launch() == result and len(calls) == 1
    args.action, args.authority = "plan-followup", None
    inspected, code = command.execute(args, ROOT)
    assert code == 0, inspected["reason"]
    assert inspected["receipt"] == result["receipt"] and inspected["next_action"] == result["next_action"]
    assert result["receipt"] == load(tmp_path / result["receipt_path"])
    assert result["receipt"]["outcomes"][0]["status"] == ("reproduced_fault" if mode == "reproduced_fault" else "solve")
    assert result["next_action"] == ("qualify_repair" if mode == "reproduced_fault" else "review_measurement")
    assert result["receipt"]["elapsed_us"] > 0 and result["remaining_authority"] > 0


def test_fit_reuses_source_seed_and_both_original_deadlines(tmp_path):
    from oeis_learn.synthesis.admission import source_identity
    record, obs, prompt, truth = packet()
    obs["receipt"]["choice_ref"] = None
    record["selections"]["equal_budget"] = None
    sha = source_identity(GOOD)
    draw = dict(position=0, seed=37, source=GOOD, source_sha256=sha, generation=dict(complete=True),
                fitting=dict(outcome="resource_exhausted", complete=False,
                             clock=dict(admitted=0., deadline=4., completed=2., owner_observed=3.)))
    record["costs"] = {"correct": {"details": [draw]}}
    clock = seal(dict(mode="correct", prompt=prompt["id"], snapshot=digest("original snapshot"),
                      start=0., finish=59.75, effective_deadline=60., expected=8))
    item = cpu.offer(record, obs, prompt, truth, 8, snapshot=clock["snapshot"], case_clock=clock)
    assert item["fits"][0]["remaining_us"] == 250_000
    exhausted = seal(dict(clock, finish=60.))
    assert cpu.offer(record, obs, prompt, truth, 8, snapshot=clock["snapshot"], case_clock=exhausted) is None
    calls = []
    class Native:
        limits = ResourceProfile()
        def fit(self, source, visible, *, policy, seed, deadline):
            calls.append((seed, list(visible.values)))
            return dict(admitted=[dict(source=source, source_sha256=sha, transformed_source=source,
                                       original_source_sha256=sha, verification={}, assignment={})])
        def execute(self, source, indices, *, deadline):
            assert source == GOOD
            return dict(outcome="ok", values=indices)
    req = seal(dict(data=digest([item])))
    role = runpy.run_path(str(HELPER))
    ref = role["replay_issued_choices"](tmp_path, req, dict(rows=[item]), Native())["artifact"]
    assert load(tmp_path / "output" / ref["path"])["rows"] == [
        dict(original=obs["receipt"]["identity"], ordinals=[0], status="solve")]
    assert calls == [(37, prompt["values"])]


def test_donor_inventory_binds_the_private_recipient_search_and_debit(tmp_path, monkeypatch):
    import hmac
    from oeis_learn.generalization.progressive.budgets import KEYS
    from oeis_learn.generalization.progressive.contracts import atomic_write, reference
    from oeis_learn.generalization.progressive.velocity_records import operation_key
    from oeis_learn.pipeline_validation.progressive_velocity_operations import input_record, operation_receipt

    folder, area = tmp_path / "study", tmp_path / "operations-root"
    folder.mkdir()
    area.mkdir()
    key = cpu.wave.family_key(folder, create=True)
    case, family = "private-recipient", "original-family"
    secret = bytes.fromhex(key["key"])
    handle = hmac.digest(secret, b"case\0" + case.encode(), "sha256").hex()
    label = hmac.digest(secret, family.encode(), "sha256").hex()
    record, obs, _, truth = packet()
    truth["id"] = handle
    obs["receipt"].update(truth_ref=digest(truth), scorer_ref=digest("native + independent"))
    reg = seal(dict(scope="exploration"))
    regdir = folder / "registrations" / reg["identity"][7:]
    atomic_write(regdir / "velocity-registration.json", reg)
    look = seal(dict(members=[dict(task=case, group=family, stratum="oeis")], attempts=8))
    ref = look["identity"]
    accepted = seal(dict(registration=reg["identity"], schedule=[dict(profile="full", method="04", roster=ref)]))
    grant = seal(dict(holdback_us=0))
    coords = dict(study=grant["identity"], stage="exploration", method="04", seed=29,
                  look=4_000_000, panel="development", profile="full", input_mode="true", role="search", ordinal=0)
    logical = operation_key(coords, 0)["logical"]
    work = dict.fromkeys(KEYS, 0)
    projection = dict(recipe={}, prompts=[])
    request = seal(dict(coordinate=digest(coords), data=digest(projection), accepted=accepted["identity"]))
    block = area / "operations" / logical[7:]
    out = block / "attempt-0000"
    generated = seal(dict(version="discovery-candidates/v1", records={handle: record}, clock=dict(clocks=[])))
    atomic_write(out / "generated/candidates.json", generated)
    artifact = reference(out, out / "generated/candidates.json")
    atomic_write(block / "input.json", input_record(coords, request, work, grant))
    atomic_write(block / "receipt.json", operation_receipt(coords, request, grant, 0, seal(dict(artifact=artifact))))
    atomic_write(area / "projections" / (request["data"][7:] + ".json"), projection)
    score = seal(dict(outcomes={case: dict(equal_budget=obs)}, candidates=artifact["sha256"]))
    measurement = seal(dict(probe=dict(look=look), scores=score))
    atomic_write(regdir / "measurements" / (measurement["identity"][7:] + ".json"), measurement)
    science = dict(statistics=dict(points={ref: dict(measurement=measurement["identity"], score=score["identity"])}))
    frozen = dict(preparation=accepted, controller=dict(family_labels=key["identity"]),
                  operations={logical: dict(coordinates=coords)})
    account = dict(grant=grant, dispatches=[dict(logical=logical, operation="dispatch", attempt=0)])
    monkeypatch.setattr(cpu.physical, "panel", lambda *_: {case: dict(truth, id=case)})
    offers = cpu.inventory(tmp_path, folder, area, (science, frozen, account))
    assert list(offers) == [(ref, label)]
    assert offers[ref, label][0]["selected"] == record["selections"]["equal_budget"]["selected"]["source_sha256"]
    account["dispatches"].clear()
    with pytest.raises(ValueError, match="settled"):
        cpu.inventory(tmp_path, folder, area, (science, frozen, account))
