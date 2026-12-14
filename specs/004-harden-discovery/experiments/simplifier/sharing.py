"""Exploration-only cost of one explicit local for repeated pure integer arithmetic."""

import json
import re
from collections import Counter

from freeze import load, n, save
from run import length


def repeated(expr):
    stack = []
    terms = Counter()
    for i, c in enumerate(expr):
        if c == "(":
            stack.append(i)
        elif c == ")":
            term = expr[stack.pop() : i + 1]
            if term.startswith(("(mul ", "(add ", "(sub ")) and all(
                k in ("add", "mul", "sub", "int") for k in re.findall(r"\((\w+)", term)
            ):
                terms[term] += 1
    return [t for t, v in terms.items() if v > 1]


def audit():
    pool = Counter()
    rows = []
    for a in load("manifest.jsonl"):
        src = a["base"]
        if (
            a["split"] != "explore"
            or not src.startswith("(program (return ")
            or "(param.get" in src
        ):
            continue
        pool[a["source"]] += 1
        for t in repeated(src):
            uses = src.count(t)
            result = src.replace(t, "(get $b0)").replace(
                "(program ", f"(program (local $b0 bigint) (set $b0 {t}) "
            )
            assert n.program_bits(result, []) > 0
            out = json.loads(n.normalize(result, assignment=[]))
            assert n.program_bits(out["structure"], []) > 0
            rows.append(
                {
                    "id": a["id"],
                    "source": a["source"],
                    "entry": a["entry"],
                    "term": t,
                    "uses": uses,
                    "base": length(src),
                    "shared": length(result),
                    "after": length(out["structure"]),
                }
            )
    save(rows, "sharing.jsonl")
    print(
        pool,
        len(rows),
        len({r["id"] for r in rows}),
        Counter((r["source"], r["base"] - r["after"]) for r in rows),
    )
    for r in rows:
        if r["after"] < r["base"]:
            print(r)


if __name__ == "__main__":
    audit()
