"""Fail-closed structural screen and original -> proposed execution on the authenticated panel."""

import json
import os
import subprocess
import sys
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

from oeis_learn import qualification as q
from oeis_learn import rewrite

from freeze import load, n, ranked, rewrite_study, sha, study

DEFAULT = list(n.DEFAULT_REWRITE_RULES)
OPT = [r for r in n.REWRITE_RULES if r in rewrite_study.LEGACY_TRIALS]
GUEST = rewrite_study.guest_bytes(Path(os.environ["GUEST"]))
REV = json.loads(Path("inventory/result.json").read_text())["evidence"]["publication"][
    "catalog_revision"
]

READ = n.CatalogReader(str(Path("cat").resolve()))
IDS = set(json.loads(Path("ids.json").read_text()))


@lru_cache(None)
def inputs(entry):
    i = json.loads(READ.comparison_inputs(entry, REV))
    assert i["published"] + i["supplemental"] == len(i["indices"]) > 0
    return i


@lru_cache(None)
def pack(s, b):
    z = n.frozen_package(s, list(b))
    d = json.loads(z)
    assert n.recover_assignment(s, bytes(d["wasm"]), d["literals"]) == list(b)
    return z


@lru_cache(None)
def length(s):
    tokens = json.loads(n.tokens(s))
    assert tokens[-1] == n.vocabulary().index("eos")
    return len(tokens)


def panel(rows):
    # Pick on origin, input size and seeded ID, never on gains.
    auth = []
    c = Counter()
    for a in sorted(rows, key=lambda a: ranked(a["id"])):
        e = a["entry"]
        if e not in IDS:
            continue
        if "(loop " in a["raw"] and inputs(e)["published"] > 1001:
            continue
        if a["source"] == "full":
            if c[e] >= 6:
                continue
            c[e] += 1
        auth.append(a)
    return auth


def select(a, arm):
    if "|" in arm:
        # Preserve the preceding candidate if an extra pass costs more or runs out.
        prev, addon = arm.rsplit("|", 1)
        s, b, m, t, work = select(a, prev)
        if "budget" in t:
            return s, b, m, t, work
        nextarm = prev.replace("|", "+") + "+" + addon
        ns, nb, nm, nt, nw = select({"raw": s, "assignment": b}, nextarm)
        if "budget" in nt or length(ns) >= length(s):
            return s, b, m, t + (["budget"] if "budget" in nt else []), work + nw
        return ns, nb, [m[i] for i in nm], t + nt, work + nw
    optional, _, modes = arm.partition(":")
    o = OPT if optional == "five" else [] if optional == "base" else optional.split("+")
    rules = DEFAULT + o
    raw = a["raw"]
    b = a["assignment"]
    out = json.loads(n.normalize(raw, rules, b))
    s, bind, mapping = out["structure"], out["assignment"], out["slot_map"]
    trace = out["trace"]
    resources = []
    if modes:
        global proc
        if not proc:
            proc = subprocess.Popen(
                [os.environ.get("SIMPLIFY_PROBE", "target/release/oeis-simplifier-probe")],
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        for j in range(12):
            proc.stdin.write(json.dumps([modes, s]) + "\n")
            proc.stdin.flush()
            proposed = json.loads(proc.stdout.readline())
            resources.append(proposed["work"])
            if proposed["work"]["limited"]:
                return (*select(a, "base")[:3], ["budget"], resources)
            if proposed["source"] == s:
                break
            use = proposed["slots"]
            nxt = json.loads(n.normalize(proposed["source"], rules, [bind[i] for i in use]))
            if length(nxt["structure"]) >= length(s):
                resources[-1]["declined"] = proposed["trace"]
                break
            trace.extend(proposed["trace"] + nxt["trace"])
            mapping = [mapping[use[i]] for i in nxt["slot_map"]]
            s, bind = nxt["structure"], nxt["assignment"]
        else:
            return (*select(a, "base")[:3], ["budget"], resources)
    return (s, bind, mapping, trace, resources)


proc = None


def checked(a, arm):
    start = time.perf_counter()
    s, b, m, t, work = select(a, arm)
    micros = round((time.perf_counter() - start) * 1e6, 1)
    assert b == [a["assignment"][i] for i in m] and len(set(m)) == len(m)
    assert len(t) == 0 or all(isinstance(x, str) for x in t)
    assert n.program_bits(s, b) > 0
    again = select(a, arm)
    assert again[:4] == (s, b, m, t), a["id"]
    second = select({"raw": s, "assignment": b}, arm)
    if "budget" not in t and (second[0] != s or b != second[1] or second[2] != list(range(len(b)))):
        return {
            "s": a["raw"],
            "b": a["assignment"],
            "trace": ["unstable"],
            "mapping": list(range(len(a["assignment"]))),
            "us": micros,
            "work": work,
        }
    return {"s": s, "b": b, "trace": t, "mapping": m, "us": micros, "work": work}


def verify(a, c):
    entry = a["entry"]
    left = pack(a["raw"], tuple(a["assignment"]))
    right = pack(c["s"], tuple(c["b"]))
    assert a["rule"] == sha(study.GUEST + json.dumps(json.loads(left)["rules"], sort_keys=True))
    assert json.loads(left)["rules"] == json.loads(right)["rules"]
    start = time.monotonic()
    indices = inputs(entry)["indices"]
    cmp = {"disposition": "identical", "executed": 0, "stop_reason": "unchanged"}
    if json.loads(left) != json.loads(right):
        cmp = json.loads(n.compare_frozen(left, right, GUEST, indices))
        assert rewrite.valid_comparison(cmp, indices) and cmp["stop_reason"] != "worker_failure"
    sec = time.monotonic() - start
    fallback = cmp["disposition"] in ("rejected", "inconclusive")
    exe = left if fallback else right
    prompt = json.loads(READ.prompt(entry))
    src = READ.reuse_identity(entry, REV)
    qual = q.check_selected(
        READ, prompt, json.loads(exe), GUEST, study.GUEST, q.POLICY, None, None, src
    )[0]
    assert src == READ.reuse_identity(entry, REV) and not q.unresolved(qual)
    assert qual["source_id"] == inputs(entry)["source_id"]
    assert qual["checked_indices"] == indices[: qual["executed"]]
    return {
        "compared": cmp["executed"],
        "window": len(indices),
        "cmp": cmp["disposition"],
        "stop": cmp["stop_reason"],
        "diff": cmp.get("first_difference"),
        "fallback": fallback,
        "qual": {k: qual[k] for k in ["eligible", "band", "matched", "stop_reason", "executed"]},
        "source": qual["source_id"],
        "comp_s": sec,
        "qual_s": time.monotonic() - start - sec,
    }


def run(split, arms, scope):
    if split not in ("explore", "hold") or scope not in ("screen", "verified"):
        raise ValueError("keep the reserve sealed")
    allrows = [r for r in load("manifest.jsonl") if r["split"] == split]
    rows = panel(allrows) if scope == "verified" else allrows
    print("rows", len(rows), len({r["entry"] for r in rows}), flush=True)
    dest = Path(scope + "-" + split + ".jsonl")
    if not arms or len(set(arms)) != len(arms):
        raise ValueError("supply distinct arms")
    memo = {}
    n.start_indexed(GUEST, True)
    with dest.open("x") as out:
        for num, a in enumerate(rows):
            if num % 20 == 0:
                print(num, a["entry"], a["id"][:10], flush=True)
            for arm in arms:
                c = checked(a, arm)
                if scope == "verified":
                    key = a["id"], c["s"], tuple(c["b"])
                    c["reused"] = key in memo
                    if key not in memo:
                        memo[key] = verify(a, c)
                    c["exec"] = memo[key]
                print(
                    json.dumps(dict(id=a["id"], arm=arm, **c), separators=(",", ":")),
                    file=out,
                    flush=True,
                )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[3:], sys.argv[2])
