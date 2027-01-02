"""Independent queries for inspecting persisted coordinator outcomes."""

import json


def membership_events(db):
    for generation, entry, verdict, kind, proposal in db.execute("""
        SELECT m.generation,v.entry,m.verdict,m.kind,m.proposal FROM membership_events m
        JOIN recipient_verdicts v ON v.id=m.verdict
        UNION ALL SELECT max(a.generation,coalesce((SELECT min(generation) FROM membership_events
            WHERE verdict=v.id),0)),v.entry,v.id,'repeat',p.id
            FROM fitted_proposals p JOIN origin_summary a ON a.proposal=p.id
            JOIN recipient_verdicts v ON p.evaluation=v.evaluation AND p.id!=v.proposal
            WHERE a.solver!='reattest'
        ORDER BY 1,2,4,3,5"""):
        yield dict(generation=generation, entry=entry, verdict=verdict, kind=kind, proposal=proposal)


def affected_records(db):
    """Enumerate each original once, preserving every recipient and prior verdict."""
    query = f"""SELECT r.proposal,r.data,r.witness, json_group_array(v.id) FILTER(WHERE v.id IS NOT NULL)
        FROM original_rechecks r LEFT JOIN fitted_proposals p ON p.id=r.proposal
        LEFT JOIN recipient_verdicts v ON v.evaluation=p.evaluation AND {db.proposal_link()}
        GROUP BY r.proposal ORDER BY r.proposal"""
    for proposal, data, witness, verdicts in db.execute(query):
        saved = json.loads(data)
        yield dict(proposal=proposal, witness=witness, entry=saved["prompt"]["entry"],
                   original=saved["rewrite"]["original"], verdicts=sorted(json.loads(verdicts)))


def learning_summary(db):
    """One aggregate per supporting verdict, including its last successful use."""
    from oeis_learn.attribution import recipient_route

    step, version = db.execute("SELECT step,version FROM learning_state").fetchone()
    records, offered, sampled, used = {}, set(), set(), set()
    for row in db.execute("""SELECT v.entry,p.data,json_extract(v.result,'$.weight'),u.*
            FROM learning_use u JOIN recipient_verdicts v ON v.id=u.verdict
            JOIN fitted_proposals p ON p.id=v.proposal ORDER BY v.entry,v.id"""):
        entry, proposal, weight, verdict, first, draws, last_draw, count, applied, last, model, *start = row
        p = json.loads(proposal)
        records[verdict] = dict(entry=entry, weight=weight, source=p["origin"]["operation"],
                                route=recipient_route(p, entry), offered_generation=first,
                                sampled=draws, sampled_generation=last_draw, used=count,
                                applied_generation=applied, step=last, model_version=model,
                                first_step=start[0] if start else None)
        offered.add(entry)
        if draws:
            sampled.add(entry)
        if count:
            used.add(entry)
    return dict(step=step, model_version=version, by_verdict=records,
                offered=sorted(offered), sampled=sorted(sampled), used=sorted(used))


def comparisons(publisher, identity):
    """All paired decisions in the public proposal, recipient and key order."""
    if not publisher.db.execute("SELECT 1 FROM sqlite_schema WHERE name='comparison_links'").fetchone():
        return []
    return list(publisher._decisions("""FROM recipient_verdicts v
        JOIN fitted_proposals p ON p.evaluation=v.evaluation
        JOIN comparison_links i ON i.proposal=p.id LEFT JOIN comparison_log l ON l.key=i.key
        WHERE v.id=? ORDER BY i.proposal,i.entry,i.key""", identity))
