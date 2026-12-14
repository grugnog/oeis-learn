"""Replay frozen admission opportunities without writing training state."""

from collections import Counter, deque
import json

from oeis_learn import DISCOVERY_ALLOCATIONS, _native
from oeis_learn.rewrite import review

from . import study

CAP, FANOUT = 8, 4
RESERVED = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]


def select(row):
    """Reconstruct the two lanes independently of the captured dispositions."""
    outstanding = row.get("outstanding", 0)
    room = row["reserved_slots"]
    general = outstanding - (RESERVED - room)
    if (not 0 <= room <= RESERVED or not 0 <= general <= CAP - RESERVED
            or row.get("fanout", FANOUT) != FANOUT or row.get("cap", CAP) != CAP):
        raise ValueError("invalid admission capacity")
    pending = {key[0] for key in row["pending"] if key[1:] == [row["structure"], row["assignment"]]}
    eligible = set(row["eligible"])
    priority, ordinary, reserved = [], [], set()
    for terms, entries in row["hits"]:
        for entry in entries:
            if (len(terms) == 20 and len(priority) < room and entry in eligible
                    and entry not in reserved and entry not in pending):
                priority.append((entry, True))
                reserved.add(entry)
            else:
                ordinary.append((entry, False))
    selected, decisions, skipped = [], [], Counter()
    for entry, special in priority + ordinary:
        if entry in pending:
            action = "pending_skips"
        elif len(selected) >= FANOUT:
            action = "fanout_skips"
        elif outstanding + len(selected) >= CAP or (not special and general >= CAP - RESERVED):
            action = "capacity_skips"
        else:
            action = "checks_submitted"
            selected.append((entry, "reserved" if special else "general"))
            general += int(not special)
            pending.add(entry)
        if action != "checks_submitted":
            skipped[action] += 1
        decisions.append([entry, action, special])
    if row.get("decisions", decisions) != decisions or row.get("skipped", skipped) != skipped:
        raise ValueError("recipient selection or skips differ")
    return selected, skipped


def prepare(reader, rows):
    jobs = []
    for pos, row in enumerate(rows):
        source = row["entry"]
        structure, assignment = row["structure"], row["assignment"]
        package = json.loads(_native.frozen_package(structure, assignment))
        if package != row["executable"]:
            raise ValueError("unverified recipient package")
        if row["direct"] not in ([], [source]):
            raise ValueError("invalid direct work")
        prompts = {source: row["prompt"]}
        for terms, entries in row["hits"]:
            for entry in entries:
                prompts[entry] = dict(entry=entry, terms=terms, revision=reader.revision)
        for entry, prompt in prompts.items():
            if json.loads(reader.prompt(entry)) != prompt:
                raise ValueError(f"prompt mismatch for {entry}")
        selected, _ = select(row)
        queues = dict(admit=deque((e, "direct") for e in row["direct"]),
                      cross_admit=deque(selected))
        stages = row["opportunities"]
        dispatch = row.get("dispatch")
        if (Counter(stages) != Counter({k: len(v) for k, v in queues.items()})
                or dispatch is not None and len(dispatch) != len(stages)):
            raise ValueError("missing or extra dispatch opportunities")
        arrival = row.get("arrival", len(jobs))
        for i, stage in enumerate(stages):
            entry, lane = queues[stage].popleft()
            slot = dispatch[i] if dispatch is not None else dict(order=len(jobs), worker="single")
            if not 0 <= arrival <= slot["order"]:
                raise ValueError("dispatch preceding arrival")
            jobs.append(dict(order=slot["order"], worker=slot["worker"], arrival=arrival, row=pos,
                             cursor=row["cursor"], lane=lane, entry=entry, prompt=prompts[entry],
                             structure=structure, assignment=assignment, executable=package,
                             archived=entry in row.get("archived", []), producer=row.get("producer")))
    jobs.sort(key=lambda j: j["order"])
    if not jobs or len({j["order"] for j in jobs}) != len(jobs):
        raise ValueError("empty or repeated dispatch opportunities")
    return jobs


def admit(reader, job, guest):
    evidence = review(reader, job["prompt"], job["structure"], job["assignment"], job["executable"], guest)
    if evidence["rewrite"]["retry"] or evidence["qualification"]["stop_reason"] == "worker_failure":
        raise ValueError("interrupted admission")
    return evidence


def reconcile(jobs, answers):
    seen = set()
    outcomes = []
    for job, evidence in zip(jobs, answers, strict=True):
        entry, q = job["entry"], evidence["qualification"]
        if entry != q["entry"]:
            raise ValueError("recipient identity changed")
        credit = q["eligible"] and not job["archived"] and entry not in seen
        if q["eligible"]:
            seen.add(entry)
        outcomes.append(dict(cursor=job["cursor"], entry=entry, lane=job["lane"], producer=job["producer"],
                             structure=evidence["structure"], assignment=evidence["assignment"],
                             qualification=q, rewrite=evidence["rewrite"], credit=credit))
    return outcomes


def control(reader, jobs, guest):
    answers = []
    for job in jobs:
        _native.clear_indexed()
        answers.append(admit(reader, job, guest))
    _native.clear_indexed()
    return reconcile(jobs, answers)


def recipients(reader, revision, path, guest, out):
    if reader.revision != revision:
        raise ValueError("recipient catalog revision mismatch")
    rows = study.panel(path)
    jobs = prepare(reader, rows)
    reference = control(reader, jobs, guest)
    (out / "control.jsonl").write_text("".join(json.dumps(r) + "\n" for r in reference))
    return dict(question=7, panel=rows, inputs=study.digest(path), guest_sha256=study.GUEST,
                baseline="uncached", required=len(jobs), decision="open", reason="Reference replay only.")
