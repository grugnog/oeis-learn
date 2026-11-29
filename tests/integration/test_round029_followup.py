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
    accepted = seal(dict(supported=["00","04"], followup_us=11_000_000, schedule=[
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
    (tmp_path/"run-state/discovery-authorizations").mkdir(parents=True)
    path = cpu.authority(tmp_path,folder,"c"*40,3,plan["identity"],data,offers,plan)
    grant = load(path)
    approval = load(path.parent/(grant["authorizing_record_ref"][7:]+".json"))
    validate_grant(grant,approval,root=physical_root_id(tmp_path),parent=plan["identity"],action="cpu")
    assert grant["resources"]["native_work"] == 1 and grant["resources"]["attempts"] == 0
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
