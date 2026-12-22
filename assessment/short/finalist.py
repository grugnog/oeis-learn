"""Offline consistency checks for matched startup and a fresh-process restart."""

import re

from . import stalls

RESTART_PAGES = 32


def _growth(scaling):
    windows = scaling["windows"]
    budget = scaling["budget"]
    if (
        not windows
        or scaling["settled"] is not True
        or scaling["error"] is not None
        or scaling["reason"] not in ("budget", "stable", "headroom", "deadline")
        or type(budget) is not int
        or not 4 <= budget <= 30
    ):
        raise ValueError("unsettled sizing")
    initial = windows[0]["split"]
    split = list(initial)
    last = 0
    for row in windows:
        if (
            row["split"] != split
            or row["end_s"] <= last
            or set(row["pools"]) != {"solver", "check"}
        ):
            raise ValueError("inconsistent sizing history")
        last = row["end_s"]
        if row["add"] is not None:
            if row["warming"] or row["add"] not in ("solver", "check"):
                raise ValueError("invalid growth")
            split[1 if row["add"] == "solver" else 2] += 1
    if (
        split != scaling["split"]
        or sum(split) > budget
        or last != scaling["elapsed_s"]
        or (scaling["reason"] == "budget" and sum(split) != budget)
    ):
        raise ValueError("inconsistent final allocation")
    return initial, split


def validate(arm, m, matched):
    try:
        startup = m["startup"]
        stalls.validate(startup)
        stalls.validate(m)
        scaling = startup["scaling"]
        if arm["split"] is None:
            initial, split = _growth(scaling)
        else:
            initial = split = arm["split"]
            if scaling is not None or matched != m["warmup"]:
                raise ValueError("unmatched fixed startup")
        if (
            m["warmup"] != startup["pages"]
            or m["warmup"] < arm["warmup"]
            or startup["end_ns"] > m["start_ns"]
            or m["end_ns"] - m["start_ns"] != m["ns"]
            or split != m["split"]
            or any(
                len(s) != 3 or s[0] != 2 or any(type(n) is not int or not 1 <= n <= 16 for n in s)
                for s in (initial, split)
            )
        ):
            raise ValueError("wrong settled allocation or window")
        saved, restart = m["checkpoint"], m["restart"]
        if (
            not re.fullmatch("[0-9a-f]{64}", saved["identity"])
            or saved["identity"] == m["opening"]
            or any(saved[k] != restart[k] for k in ("identity", "generation", "version"))
            or any(
                type(v) is not int or v < 0
                for v in (
                    saved["prior"],
                    saved["generation"],
                    saved["version"],
                    saved["continued_version"],
                    saved["worker_failures"],
                    restart["final_version"],
                    restart["worker_failures"],
                    m["worker_failures"],
                    m["warmup_worker_failures"],
                    m["replacements"],
                )
            )
            or (not arm.get("matched") and saved["generation"] != saved["prior"] + 1)
            or saved["continued_pages"] != (0 if arm.get("matched") else RESTART_PAGES)
            or saved["continued_version"] < saved["version"]
            or restart["final_version"] < restart["version"]
            or restart["split"] != initial
            or restart["pages"] != RESTART_PAGES
            or any(
                type(v) is not int or v <= 0
                for v in (saved["ns"], restart["restore_ns"], restart["advance_ns"])
            )
        ):
            raise ValueError("inconsistent checkpoint or restart")
    except (TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("missing finalist evidence") from exc
