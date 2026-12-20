"""Bounded, non-extracting reader. The local schedule is the only authority."""

import json
import re
import stat
from hashlib import sha256
from math import isfinite
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .sampler_files import atomic_output, file_digest, write_json
from .sampler_validation import fixed_layout
from .trial_builds import check_archive_builds
from .trial_metrics import (
    FRAMES,
    PANELS,
    PARITY,
    choose,
    combined_cost,
    contention,
    paired,
    tail_gaps,
    tails,
)
from .trial_records import digest, guard_reasons, outcome
from .trial_overlap import overlap_guard
from .trial_workstation import ROUTES, failed_pair, groups, schedule

MEMBERS = ("manifest.json", "attempts.jsonl", "windows.jsonl", "checks.jsonl", "comparisons.jsonl")
PACKED = 30 << 20
EXPANDED = 128 << 20
HEX = re.compile("[0-9a-f]{64}")
CLOCKS = {
    "cpu_min_khz",
    "cpu_mean_khz",
    "cpu_max_khz",
    "cpu_policies",
    "power_package0_limit0_uw",
    "power_package0_limit1_uw",
    "power1_average",
    "power1_input",
    "power1_cap",
    "power1_cap_default",
    "temp1_input",
    "temp2_input",
    "freq1_input",
    "freq2_input",
    "fan1_input",
    "temp1_crit",
    "temp2_crit",
}


def require(condition):
    if not condition:
        raise ValueError("inconsistent trial evidence")


def number(x):
    return type(x) in (int, float) and isfinite(x) and 0 <= x < 1e30


def parse(data):
    def unique(items):
        d = dict(items)
        require(len(items) == len(d))
        return d

    def floating(v):
        f = float(v)
        require(isfinite(f))
        return f

    return json.loads(data, object_pairs_hook=unique, parse_constant=floating, parse_float=floating)


def count(n):
    return type(n) is int and 0 <= n < 2**63


def route_counts(values):
    require(set(values) == set(ROUTES) and all(map(count, values.values())))
    return sum(values.values())


def check_coverage(m, work, plan):
    require(
        set(m)
        == {
            "device",
            "opening",
            "split",
            "regions",
            "coverage",
            "identities",
            "routes",
            "pages",
            "skips",
            "retries",
            "assignments",
            "requests",
            "probes",
        }
    )
    require(
        m["split"] == plan["split"] and m["device"] in ("hip", "cpu") and HEX.fullmatch(m["opening"])
    )
    require(
        route_counts(m["routes"]) == work
        and all(count(m[k]) for k in ("pages", "skips", "retries", "assignments", "requests", "probes"))
    )
    require(
        m["pages"] == plan["capture_pages"]
        and m["routes"]["solver"] == m["assignments"]
        and m["probes"] == m["routes"]["stateful"]
        and m["retries"] <= m["requests"] // 2
        and m["requests"] - m["retries"] <= m["routes"]["fast"] <= m["requests"]
        and m["assignments"] + m["skips"] <= m["requests"]
    )
    c = m["coverage"]
    require(set(c) == {"mixed", "warm", "suffix"})
    n = sum(plan["waves"])
    require(
        route_counts(c["mixed"]) == min(n, work)
        and route_counts(c["warm"]) == min(plan["warm_jobs"], max(0, work - n))
    )
    route_counts(c["suffix"])
    require(all(sum(g[k] for g in c.values()) == m["routes"][k] for k in ROUTES))
    check_expected(m, work, plan)
    require(len(m["regions"]) == 2 and sum(r[2] for r in m["regions"]) == work)
    for (start, end, total), target in zip(m["regions"], plan["positions"]):
        require(all(map(count, (start, end, total))))
        if m["device"] == "hip":
            require(target <= start <= target + 128 and start < end < target + 7000 and total >= n // 2)
    if m["device"] == "hip":
        require(work >= n + plan["warm_jobs"])


def check_expected(m, work, plan):
    """Validate the two admission populations frozen by the capture."""
    identities = m["identities"]
    require(set(identities) == {"mixed", "suffix"})
    n = sum(plan["waves"])
    seen = set()
    for part, start, stop, limit in (
        ("mixed", 0, min(n, work), n),
        ("suffix", n + plan["warm_jobs"], work, plan["audit_count"]),
    ):
        require(type(identities[part]) is list)
        totals = dict(admit=0, cross_admit=0)
        for key, stage, token in identities[part]:
            require(count(key) and start <= key < stop and stage in totals)
            require(isinstance(token, str) and HEX.fullmatch(token) and token not in seen)
            seen.add(token)
            start = key + 1
            totals[stage] += 1
        require(totals == {s: min(limit, m["coverage"][part][s]) for s in totals})


def verify_checks(rows, expected, *, missing=0):
    """Each observation consumes its own captured position, route and opaque job ID."""
    require(type(rows) is list and type(expected) is list)
    pending = {key: (stage, token) for key, stage, token in expected}
    require(len(pending) == len(expected))
    for key, stage, mode, decision, window, checked, fallback, proof, token in rows:
        require(count(key) and pending.pop(key, None) == (stage, token))
        require(isinstance(proof, str) and HEX.fullmatch(proof))
        require(count(window) and count(checked) and checked <= window and type(fallback) is bool)
        if mode == "identical":
            require(window == 0 and decision == "identical")
        else:
            require(mode in ("fresh", "reused") and checked > 0)
            if decision in ("agreement", "improvement"):
                require(checked == window and not fallback)
            else:
                require(decision in ("inconclusive", "rejected") and fallback)
    require(len(pending) <= missing)


def comparable(rows):
    return sorted(r[:2] + r[3:] for r in rows)


def check_attempts(m, source, plan):
    expected = source["identities"]
    detail = m["passes"]["diagnostic"]
    verify_checks(m["checks"], expected["mixed"], missing=detail["errors"] + detail["pending"])
    baseline = None
    for load in plan["audit_loads"]:
        audit = m["audits"][load]
        verify_checks(audit["checks"], expected["suffix"], missing=audit["errors"])
        if not audit["errors"]:
            checks = comparable(audit["checks"])
            require(baseline is None or baseline == checks)
            baseline = checks


def check_identity(row, source, plan):
    info = row["identity"]
    build = {"allocation": "R", "allocationKB": "KB"}.get(row["build"], row["build"])
    require(
        set(info) == {"opening", "history", "runtime", "device", "index", "build"}
        and info["device"] == "hip"
        and HEX.fullmatch(info["build"])
        and info["index"] == 0
        and count(info["index"])
        and info["runtime"] == plan["builds"][build]
    )
    for key in ("opening", "history"):
        require(HEX.fullmatch(info[key]) and info[key] == source["identity"][key])
    m = source["metrics"]
    require(m["opening"] == info["opening"] and m["device"] == "hip")
    if row["role"] != "panel":
        r = row["metrics"]
        require({k: v[0] for k, v in r["routes"].items()} == m["coverage"]["mixed"])
        for audit in r["audits"].values():
            for stage in ("admit", "cross_admit"):
                require(
                    audit["samples"].get(stage + ".arrival_ns", [0])[0]
                    == min(plan["audit_count"], m["coverage"]["suffix"][stage])
                )
        require(all(count(v[2]) for v in r["resources"]["samples"]))
        check_attempts(r, m, plan)


def service_bounds(sample):
    """Bounds on the integer sum from median and nearest-rank p95/p99/max."""
    n, med, p95, p99, peak = sample
    require(count(n) and 0 < n and number(med) and all(map(count, (p95, p99, peak))))
    require(med <= p95 <= p99 <= peak and (2 * med) % 1 == 0)
    if n % 2:
        require(med % 1 == 0)
    lo, hi = (n - 1) // 2, n // 2
    anchors = {}
    for i, v in ((n - 1, peak), (n - 1 - n // 100, p99), (n - 1 - n // 20, p95)):
        require(anchors.setdefault(i, v) == v)
    # Of the middle pairs with this exact sum, the closest pair minimizes
    # the following lower bounds and maximizes the preceding upper bounds.
    right = anchors.get(hi, int(med + 0.5))
    left = int(2 * med) - right
    require(0 <= left <= right and (lo != hi or left == right))
    anchors.update({lo: left, hi: right})
    lower = upper = prev = 0
    last = -1
    for i, value in sorted(anchors.items()):
        require(value >= prev)
        lower += (i - last - 1) * prev + value
        upper += (i - last) * value
        prev, last = value, i
    return lower, upper


def valid_draw(tokens, panel, repeat=1):
    budgets = fixed_layout()[0 if panel == "full" else 5][2]
    # Work.step repeats the same seeded draw at one version in a pressure block.
    return (
        count(tokens) and tokens % repeat == 0 and 4 * len(budgets) <= tokens // repeat <= sum(budgets)
    )


def coordination_ns(metrics):
    cpu = metrics["coordination"]
    require(set(cpu) == {"owner_ns", "relay_ns"} and count(cpu["owner_ns"]))
    if cpu["relay_ns"] is None:
        return None
    require(count(cpu["relay_ns"]))
    return cpu["owner_ns"] + cpu["relay_ns"]


def check_evidence(row, plan):
    m = row["metrics"]
    require(set(m["parity"]) == set(PARITY) and all(HEX.fullmatch(v) for v in m["parity"].values()))
    require(set(m["frames"]) == set(FRAMES) and all(map(count, m["frames"].values())))
    if m["hooks"]:
        require(all(m["frames"][k] > 0 for k in FRAMES[:-1]))
    resource = m["resources"]
    require(
        set(resource) == {"samples", "input_bytes", "synchronization_ns", "traffic", "tpu"}
        and resource["traffic"] is resource["tpu"] is None
        and count(resource["input_bytes"])
        and resource["input_bytes"] > 0
    )
    require(len(resource["samples"]) == len(plan["waves"]) + 1)
    for host, child, device in resource["samples"]:
        require(
            count(host) and count(child) and host > 0 and child > 0 and (device is None or count(device))
        )
    require(resource["synchronization_ns"] == {k: v[0] - v[1] for k, v in m["components"].items()})
    route_counts(m["deferrals"])
    require(sum(w[1] for w in m["waves"]) <= row["ns"])
    prior = 0
    for i, ((n, elapsed, depth, tokens, peak, depths), expected) in enumerate(
        zip(m["waves"], plan["waves"], strict=True)
    ):
        require(
            all(map(count, (n, elapsed, depth, tokens, peak, *depths)))
            and n == expected
            and valid_draw(tokens, "sparse" if i % 2 else "full")
            and elapsed > 0
            and depth <= peak <= prior + n
            and len(depths) == len(ROUTES)
            and sum(depths) == depth
        )
        prior = depth
    require(prior == m["pending"])
    for stage, stats in m["routes"].items():
        require(count(stats[0]) and (stats[0] or not any(stats)))
        for key in ("wait_ns", "native_ns", "queue_ns", "ready_refill_ns"):
            n = m["handoffs"].get(stage + "." + key, [0])[0]
            require(
                count(n)
                and n <= stats[0]
                and (n == stats[0] or key == "ready_refill_ns" or not m["hooks"])
            )
    for audit in m["audits"].values():
        require(len(audit["oracle_ns"]) == 3 and all(map(count, audit["oracle_ns"])))
        require(
            all(
                re.fullmatch(r"(cache|admit|cross_admit)\.[a-z_.]{1,75}", k) and count(v)
                for k, v in audit["costs"].items()
            )
        )


def check_brackets(rows):
    require(len(rows) == 24)
    seen = set()
    units = {}
    for r in rows:
        require(
            set(r)
            == {"panel", "i", "order", "idle", "compute", "copy", "pressure", "issue", "clocks", "units"}
        )
        require(r["panel"] in PANELS and r["i"] in range(3) and r["order"] in range(2))
        require(len(r["idle"]) == len(r["pressure"]) == 2 and len(r["issue"]) == len(r["clocks"]) == 4)
        for clocks in r["clocks"]:
            require(set(clocks) <= CLOCKS and all(number(x) for x in clocks.values()))
        require(
            all(
                number(x)
                for x in [*r["idle"], r["compute"], r["copy"], *r["pressure"], *r["issue"], r["units"]]
            )
        )
        require(
            count(r["i"])
            and count(r["order"])
            and count(r["units"])
            and r["units"] > 0
            and units.setdefault(r["panel"], r["units"]) == r["units"]
        )
        if r["panel"] in ("full", "sparse"):
            require(valid_draw(r["units"], r["panel"], 4 if r["panel"] == "full" else 8))
        loads = [r["compute"], r["copy"]]
        elapsed = [r["idle"][0], *(loads[::-1] if r["order"] else loads), r["idle"][1]]
        require(
            all(count(a) and count(b) and 0 < a <= b for a, b in zip(r["issue"], elapsed))
            and min(r["pressure"]) > 0
        )
        seen.add((r["panel"], r["i"], r["order"]))
    require(len(seen) == 24 and units["inputs"] == 4096 and units["update"] == 128)


def check_metrics(row, plan):
    m = row["metrics"]
    if row["name"] == "capture":
        check_coverage(m, row["work"], plan)
        return
    require(
        set(m)
        == {
            "split",
            "components",
            "audits",
            "replacements",
            "cpu_ns",
            "coordination",
            "passes",
            "errors",
            "pending",
            "routes",
            "waves",
            "off_ns",
            "off_work",
            "tokens",
            "updates",
            "off_match",
            "hooks",
            "handoffs",
            "checks",
            "frames",
            "resources",
            "deferrals",
            "parity",
        }
    )
    require(m["split"] == plan["alternate" if row["build"].startswith("allocation") else "split"])
    require(
        all(
            count(m[k])
            for k in (
                "replacements",
                "cpu_ns",
                "errors",
                "pending",
                "off_ns",
                "off_work",
                "tokens",
                "updates",
            )
        )
    )
    coordination_ns(m)
    require(set(m["passes"]) == {"off", "diagnostic"})
    for p in m["passes"].values():
        require(set(p) == {"errors", "pending", "replacements", "work"} and all(map(count, p.values())))
        require(p["work"] == row["work"] and p["errors"] + p["pending"] <= p["work"])
    require(set(m["components"]) == {"update", "inputs"})
    for key, values in m["components"].items():
        require(len(values) == 3 and all(count(t) for t in values))
        elapsed, issue, work = values
        require(elapsed >= issue > 0 and work == (1024 if key == "inputs" else 128))
    require(set(m["audits"]) == set(plan["audit_loads"]))
    for load, audit in m["audits"].items():
        require(
            set(audit)
            == {
                "signature",
                "errors",
                "samples",
                "service_ns",
                "checks",
                "oracle_ns",
                "costs",
                "overlap",
            }
        )
        require(
            HEX.fullmatch(audit["signature"]) and type(audit["errors"]) is int and audit["errors"] >= 0
        )
        counts = audit["samples"]
        allowed = {
            s + "." + k
            for s in ("admit", "cross_admit")
            for k in ("arrival_ns", "wait_ns", "native_ns", "ready_refill_ns")
        }
        require(set(counts) <= allowed and set(audit["service_ns"]) == {"admit", "cross_admit"})
        for v in counts.values():
            require(
                len(v) == 5
                and all(number(t) for t in v)
                and type(v[0]) is int
                and 0 < v[0] <= plan["audit_count"]
                and v[1] <= v[2] <= v[3] <= v[4]
            )
        overlap_guard(audit, plan["audit_loads"][load], m["split"][2])
        for stage, total in audit["service_ns"].items():
            n = counts.get(stage + ".arrival_ns", [0])[0]
            service = counts.get(stage + ".native_ns", [0] * 5)
            bounds = service_bounds(service) if service[0] else (0, 0)
            require(count(total) and bounds[0] <= total <= bounds[1])
            require(
                all(
                    (
                        counts.get(stage + "." + k, [0])[0] <= n
                        if k == "ready_refill_ns"
                        else counts.get(stage + "." + k, [0])[0] == n
                    )
                    for k in ("native_ns", "wait_ns", "ready_refill_ns")
                )
            )
    require(type(m["off_match"]) is bool and type(m["hooks"]) is bool)
    require(m["off_work"] == row["work"] and m["off_ns"] > 0)
    require(m["updates"] == len(plan["waves"]) and m["tokens"] == sum(v[3] for v in m["waves"]))
    require(len(m["waves"]) == len(plan["waves"]) and set(m["routes"]) == set(ROUTES))
    check_evidence(row, plan)
    require(sum(w[0] for w in m["waves"]) == row["work"])
    require(
        all(
            len(v) == 5 and all(number(x) for x in v) and v[1] <= v[2] <= v[3] <= v[4]
            for v in m["routes"].values()
        )
    )
    allowed = {
        s + "." + k for s in ROUTES for k in ("wait_ns", "ready_refill_ns", "native_ns", "queue_ns")
    }
    require(
        set(m["handoffs"]) <= allowed
        and all(
            len(v) == 5 and all(number(x) for x in v) and v[1] <= v[2] <= v[3] <= v[4]
            for v in m["handoffs"].values()
        )
    )
    require(sum(v[0] for v in m["routes"].values()) + m["pending"] == row["work"])


def withhold(result):
    if isinstance(result, dict):
        if result.get("status") == "supported":
            result["status"] = "inconclusive"
        for child in result.values():
            withhold(child)


def semantic_drift(rows):
    """Compare equal work across repeats, then across uses of the same runtime.

    Exclude counters, timing and fresh versus exact reuse. A locally inconsistent
    repetition cannot invalidate an unrelated stable set of reference arms.
    """
    by_contrast = {}
    problems = {}
    for row in rows:
        if row["role"] == "panel":
            continue
        name, build = row["contrast"], row["build"]
        failures = guard_reasons(row) if row["status"] == "ok" else ["crash"]
        if failures:
            problems.setdefault(name, set()).update(f"{row['name']} {f}" for f in failures)
            continue
        m = row["metrics"]
        evidence = [
            row["dependencies"][0],
            row["signature"],
            row["work"],
            m["parity"],
            m["updates"],
            m["off_work"],
            [w[3] for w in m["waves"]],
            comparable(m["checks"]),
            {k: [a["signature"], comparable(a["checks"])] for k, a in m["audits"].items()},
        ]
        by_contrast.setdefault((name, build), set()).add(sha256(encode(evidence)).digest())
    for (name, build), values in by_contrast.items():
        if len(values) > 1:
            problems.setdefault(name, set()).add(f"{build} changed across repetitions")
    controls = {}
    for (name, build), values in by_contrast.items():
        if name not in problems and build in ("R", "KB"):
            controls.setdefault(build, {})[name] = next(iter(values))
    for build, uses in controls.items():
        # The measured KB candidate is the source of its later control.
        # R has no earlier candidate. Reject conflicting stable controls.
        baseline = uses.get("KB") if build == "KB" else None
        if len(set(uses.values())) > 1:
            for name, value in uses.items():
                if value != baseline:
                    problems.setdefault(name, set()).add(f"{build} disagrees with the common control")
    return {k: sorted(v) for k, v in problems.items()}


def decisions(results, observed, coverage, plan, verified, drift):
    gaps = tail_gaps(coverage, plan) if coverage else {}
    safe = {}
    for name, result in results.items():
        contrast = plan["contrasts"][name]
        result["builds"] = [contrast["left"], contrast["right"]]
        result["reasons"] = list(drift.get(name, []))
        if result["status"] == "skipped":
            result["reasons"].append(result["reason"])
        elif name not in observed:
            result["reasons"].append("no complete pair")
    for name, data in observed.items():
        result = results[name]
        required = {"K": ["K"], "B": ["B"], "KB": ["K", "B"], "allocationKB": ["K", "B"]}.get(name, [])
        result["preflight"] = {k: gaps[k] for k in required if gaps.get(k)}
        result["mixed"] = paired(result["pairs"])
        result["splits"] = [m["split"] for m in data[0]]
        result["coverage"] = coverage
        reasons = result["reasons"]
        raw = result["mixed"]
        if len(result["pairs"]) != len(plan["orders"]):
            reasons.append("missing pair or crashed arm")
        if any(not p["guard"] for p in result["pairs"]):
            reasons.append("failed parity or execution guard")
        if result["preflight"]:
            reasons.append("insufficient captured route counts")
        for key, status in result["tails"].items():
            if status != "pass":
                reasons.append(f"{key} {status}")
        off = result["off"]
        if (raw["status"] == "supported") != (off["status"] == "supported"):
            reasons.append("timing-off and summary disagree")
        if not verified:
            reasons.append("unverified round")
        if name == "B" and "reason" in result["cpu_per_job"]:
            reasons.append(result["cpu_per_job"]["reason"])
        # A cost loss alone does not make a measured prerequisite unsafe.
        safe[name] = not reasons
        result["targets"] = dict(
            cpu_10_percent=result["cpu_per_job"].get("gain", 0) >= 0.10,
            update_10_percent=result["components"]["update"].get("gain", 0) >= 0.10,
        )
        result["footprint"] = []
        for pair in data:
            profiles = []
            for m in pair:
                resource = m["resources"]
                profile = {}
                for key, values in zip(("host", "children", "device"), zip(*resource["samples"])):
                    profile[key] = (
                        dict(peak=max(values), growth=values[-1] - values[0])
                        if None not in values
                        else None
                    )
                profiles.append(
                    dict(
                        profile,
                        feature_payload_bytes=resource["input_bytes"],
                        framing_bytes=m["frames"]["request_bytes"] + m["frames"]["reply_bytes"],
                        measured_bus_traffic=None,
                        tpu=None,
                    )
                )
            result["footprint"].append(profiles)
        # A target is descriptive. Each opportunity must still earn a net
        # benefit at its own boundary. A dependency may be slower by itself.
        boundary = {
            "K": result["diagnostic_service"],
            "B": {"worker CPU per completion": result["cpu_per_job"]},
            "inputs": {"input through update": result["components"]["update"]},
        }.get(name, {})
        reasons.extend(f"{k} {v['status']}" for k, v in boundary.items() if v["status"] != "supported")
        if raw["status"] != "supported":
            reasons.append("mixed gain below threshold or control variation")
        if name in drift:
            result["status"] = "rejected"
        elif reasons and result["status"] == "supported":
            result["status"] = "inconclusive"

    for name, simpler in plan["simpler"].items():
        target = results[name]
        if name not in observed:
            continue
        reasons = target["reasons"]
        missing = [k for k in simpler if not safe.get(k)]
        if missing:
            reasons.append("missing or unsafe simpler comparison " + ", ".join(missing))
            continue
        alternatives = {k: results[k] for k in simpler}
        best = max(alternatives, key=lambda k: alternatives[k]["gain"])
        target["best_simpler"] = best if alternatives[best]["gain"] > 0 else "R"
        if name == "KB":
            combo, off = target["mixed"], target["off"]
        else:
            combo = target["combined"] = combined_cost(results["KB"]["mixed"], target["mixed"])
            off = target["combined_off"] = combined_cost(results["KB"]["off"], target["off"])
        for k, control in alternatives.items():
            if not choose(combo, control) or not choose(off, control["off"]):
                reasons.append(f"no combined advantage beyond {k} and control variation")

    # Retain the raw numbers for diagnosis. No sub-verdict can advertise a
    # supported effect after a mandatory guard or prerequisite failed.
    for result in results.values():
        if result["reasons"]:
            withhold(result)
    if not verified:
        withhold(results)


def reduce_rows(plan, rows, verified):
    require(type(verified) is bool)
    index = {r["name"]: r for r in rows}
    require(len(index) == len(rows))
    pressure = index.get("pressure", {})
    check = contention(pressure.get("brackets", []))
    expected = []
    complete = verified
    pairs = {k: [] for k in plan["contrasts"]}
    rejected = set()
    observed = {}
    for name, arms in groups(plan):
        if name.startswith("allocation") and not check["allocate"]:
            continue
        expected.extend(a["name"] for a in arms)
        batch = []
        for a in arms:
            r = index.get(a["name"])
            if r is None:
                complete = False
                continue
            fields = set(a) | {"status", "attempt", "group", "receipt", "dependencies"}
            parents = []
            if name != "capture" and plan["panels"]:
                parents.append(index["capture"]["signature"])
                if name.startswith("allocation"):
                    parents.append(index["pressure"]["signature"])
            require(r["dependencies"] == parents)
            require(all(r[k] == v for k, v in a.items()) and r["status"] in ("ok", "crash"))
            require(all(HEX.fullmatch(r[k]) for k in ("group", "receipt")))
            require(count(r["attempt"]) and r["attempt"] > 0)
            if r["status"] == "ok":
                fields.update(("ns", "work", "signature"))
                require(
                    all(type(r[k]) is int and 0 < r[k] < 2**63 for k in ("ns", "work"))
                    and HEX.fullmatch(r["signature"])
                )
                if plan["mode"] == "screen":
                    fields.add("identity")
                    check_identity(r, index["capture"], plan)
                if a["name"] == "pressure":
                    fields.add("brackets")
                    require(r["work"] == 24)
                    check_brackets(r["brackets"])
                    require(
                        r["signature"] == digest(r["brackets"])
                        and sum(sum(v["idle"]) + v["copy"] + v["compute"] for v in r["brackets"])
                        <= r["ns"]
                    )
                elif plan["mode"] == "screen":
                    fields.add("metrics")
                    check_metrics(r, plan)
            else:
                rejected.add(name)
                if a["role"] == "panel" or a["role"] == "r":
                    complete = False
            require(set(r) == fields)
            batch.append(r)
        if len(batch) != 2 or name in rejected:
            continue
        require(batch[0]["group"] == batch[1]["group"])
        left, right = sorted(batch, key=lambda r: r["role"], reverse=True)
        guard = not failed_pair(batch)
        if plan["mode"] == "screen":
            l, r = left["metrics"], right["metrics"]
            observed.setdefault(name, []).append((l, r))
        pairs[name].append(
            dict(
                reference=left["ns"] / left["work"],
                candidate=right["ns"] / right["work"],
                work=[left["work"], right["work"]],
                unit="cost",
                order="".join(r["role"] for r in batch),
                guard=guard,
            )
        )
    require([r["name"] for r in rows] == expected[: len(rows)])
    results = {}
    for name, values in pairs.items():
        result = paired(values)
        if name in rejected:
            result["status"] = "rejected"
        if name.startswith("allocation") and not check["allocate"]:
            result.update(status="skipped", reason="no supported pressure trigger")
        if name in observed:
            data = observed[name]
            sensitivity = paired(
                [
                    dict(v, reference=l["off_ns"] / l["off_work"], candidate=r["off_ns"] / r["off_work"])
                    for v, (l, r) in zip(values, data)
                ]
            )
            result["off"] = sensitivity
            result["components"] = {}
            for key in ("inputs", "update"):
                controls = []
                for pair, (l, r) in zip(values, data):
                    base, alt = l["components"][key], r["components"][key]
                    controls.append(
                        dict(
                            pair,
                            reference=base[0] / base[2],
                            candidate=alt[0] / alt[2],
                            work=[base[2], alt[2]],
                        )
                    )
                result["components"][key] = paired(controls)
            for metric, cost in (
                ("mixed_cpu_per_job", lambda m: m["cpu_ns"]),
                ("cpu_per_job", coordination_ns),
            ):
                controls = []
                for v, (l, r) in zip(values, data):
                    x, y = cost(l), cost(r)
                    if x is None or y is None:
                        break
                    controls.append(dict(v, reference=x / v["work"][0], candidate=y / v["work"][1]))
                result[metric] = paired(controls)
                if len(controls) != len(values):
                    result[metric]["reason"] = "relay or supervisor CPU unavailable"
            route_checks = {}
            requirements = [("handoffs", "admit.wait_ns", 2, 0.05)]
            if name in ("K", "KB", "allocationKB"):
                requirements.extend(("routes", k, 3, 0) for k in ("admit", "cross_admit"))
            if name in ("B", "KB", "allocationKB"):
                requirements.extend(("handoffs", k + ".ready_refill_ns", 3, 0) for k in ROUTES)
            for field, key, i, tolerance in requirements:
                samples = [[m[field].get(key, [0] * 5) for m in pair] for pair in data]
                route_checks[key + ("_p95" if i == 2 else "_p99")] = tails(
                    [l[i] for l, r in samples],
                    [r[i] for l, r in samples],
                    [v[0] for pair in samples for v in pair],
                    tolerance=tolerance,
                )
            result["diagnostic_service"] = {}
            for load in plan["audit_loads"]:
                controls = [(l["audits"][load], r["audits"][load]) for l, r in data]
                route_checks[load + ".overlap"] = max(
                    (
                        overlap_guard(m["audits"][load], plan["audit_loads"][load], m["split"][2])
                        for pair in data
                        for m in pair
                    ),
                    key=("pass", "uncertain", "failed").index,
                )
                for stage in ("admit", "cross_admit"):
                    key = load + "." + stage
                    service = []
                    for pair, (l, r) in zip(values, controls):
                        n = [m["samples"].get(stage + ".native_ns", [0])[0] for m in (l, r)]
                        valid = all(
                            count >= plan["minimum_tail"]
                            and count == m["samples"].get(stage + ".arrival_ns", [0])[0]
                            for count, m in zip(n, (l, r))
                        )
                        service.append(
                            dict(
                                pair,
                                reference=l["service_ns"][stage],
                                candidate=r["service_ns"][stage],
                                work=n,
                                guard=pair["guard"] and valid,
                            )
                        )
                    result["diagnostic_service"][key] = paired(service)
                    for metric, quantile, tolerance in (
                        ("wait_ns", 2, 0.05),
                        ("arrival_ns", 3, 0),
                        ("ready_refill_ns", 3, 0),
                    ):
                        if metric == "wait_ns" and stage != "admit":
                            continue
                        if metric == "ready_refill_ns" and name not in ("B", "KB", "allocationKB"):
                            continue
                        samples = [
                            [a["samples"].get(stage + "." + metric, [0] * 5) for a in pair]
                            for pair in controls
                        ]
                        route_checks[key + "." + metric + ("_p95" if quantile == 2 else "_p99")] = tails(
                            [l[quantile] for l, _ in samples],
                            [r[quantile] for _, r in samples],
                            [v[0] for pair in samples for v in pair],
                            tolerance=tolerance,
                            minimum=plan["minimum_tail"],
                        )
            result["tails"] = route_checks
            if result["status"] == "supported" and (
                sensitivity["status"] != "supported" or any(x != "pass" for x in route_checks.values())
            ):
                result["status"] = "inconclusive"
        if not verified and result["status"] == "supported":
            result["status"] = "inconclusive"
        results[name] = result
    if plan["mode"] == "screen":
        decisions(
            results,
            observed,
            index.get("capture", {}).get("metrics", {}).get("coverage"),
            plan,
            verified,
            semantic_drift(rows),
        )
    else:
        for name, controls in plan["simpler"].items():
            result = results[name]
            for k in controls:
                simpler = results[k]
                if not all(p["guard"] for p in simpler["pairs"]) or not choose(result, simpler):
                    result["dependency"] = f"missing or no clear advantage over {k}"
                    withhold(result)
        if not verified:
            withhold(results)
    return dict(complete=complete, adopt=False, comparisons=results, pressure=check)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def history(root, plan, rows):
    """Keep disruptions and superseded copies visible without exporting private logs."""
    from scripts.profile_capture import history as local_history

    selected = {(r["name"], r["attempt"]) for r in rows}
    records = []
    for _, group in groups(plan):
        for a in group:
            for entry in local_history(root, a["name"]):
                key = a["name"], int(entry["attempt"])
                if key not in selected:
                    path = root / "attempts" / key[0] / entry["attempt"]
                    status = outcome(path)
                    if status == "ok":
                        status = (
                            "guard"
                            if (path.parent / ("rejected-" + str(key[1]))).exists()
                            else "superseded"
                        )
                    records.append(dict(name=key[0], attempt=key[1], status=status))
    return records


def writer_case(rows, root=None):
    """Report only the opaque ID offline. Locate the first changed step on the host."""
    samples = [(r, r["metrics"]["parity"]["draws"]) for r in rows if "parity" in r.get("metrics", {})]
    if not samples:
        return None
    left = samples[0]
    right = next((s for s in samples if s[1] != left[1]), None)
    if right is None:
        return None
    case = digest([left[1], right[1]])
    if root is not None:
        from .trial_replay import compare
        from .trial_workstation import attempt_path

        observations, arms = [], []
        for row, key in (left, right):
            path = attempt_path(root, row) / "result" / f"{key}.json"
            if not path.is_file():
                return case
            require(not path.is_symlink() and path.stat().st_size <= EXPANDED)
            trace = parse(path.read_bytes())
            require(digest(trace) == key)
            observations.append(trace)
            arms.append(dict(name=row["name"], attempt=row["attempt"], draws=key))
        field = compare(*observations)["field"]
        write_json(root / "writer" / f"{case}.json", dict(field=field, arms=arms))
    return case


def tables(plan, rows, verified, prior):
    summary = reduce_rows(plan, rows, verified)
    names = {a["name"] for _, group in groups(plan) for a in group}
    attempts = [{k: r[k] for k in ("name", "attempt", "group", "status", "receipt")} for r in rows]
    seen = {(r["name"], r["attempt"]) for r in rows}
    for item in prior:
        require(set(item) == {"name", "attempt", "status"} and item["name"] in names)
        require(
            item["status"] in ("interrupted", "superseded", "crash", "guard", "ambiguous")
            and count(item["attempt"])
            and item["attempt"] > 0
        )
        if item["status"] in ("crash", "guard", "ambiguous"):
            require(not any(r["name"] == item["name"] and r["attempt"] > item["attempt"] for r in rows))
            require(not verified or not summary["complete"])
        key = item["name"], item["attempt"]
        require(key not in seen)
        seen.add(key)
    require(all(i == 1 or (name, i - 1) in seen for name, i in seen))
    attempts.extend(prior)
    return {
        "windows.jsonl": rows,
        "attempts.jsonl": attempts,
        "checks.jsonl": [
            dict(
                verified=verified,
                complete=summary["complete"],
                pressure=summary["pressure"],
                writer_case=writer_case(rows),
            )
        ],
        "comparisons.jsonl": [dict(name=k, **v) for k, v in summary["comparisons"].items()],
    }


def write_archive(root, plan, rows, verified, seal, *, builds=None, reason=None):
    require(plan == schedule(plan["mode"]) and HEX.fullmatch(seal))
    check_archive_builds(plan, builds or {}, rows, verified)
    manifest = dict(
        schema=1,
        source=seal,
        verified=verified,
        plan=plan,
        members={},
        builds=builds or {},
        reason=reason,
    )
    parts = {}
    for k, items in tables(plan, rows, verified, history(root, plan, rows)).items():
        raw = b"".join(encode(item) + b"\n" for item in items)
        parts[k] = raw
        manifest["members"][k] = dict(rows=len(items), size=len(raw), sha256=sha256(raw).hexdigest())
    writer_case(rows, root)
    parts["manifest.json"] = encode(manifest)
    with atomic_output(root / "review.zip") as stream:
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
            for k, v in parts.items():
                z.writestr(k, v)
    if (root / "review.zip").stat().st_size > PACKED or sum(map(len, parts.values())) > EXPANDED:
        if not rows:
            raise ValueError("oversize trial receipt")
        write_archive(root, plan, [], False, seal, reason="oversize")


def read(path):
    require(not path.is_symlink() and path.stat().st_size <= PACKED)
    with ZipFile(path) as z:
        require(len(z.infolist()) == len(MEMBERS) and set(z.namelist()) == set(MEMBERS))
        remaining = EXPANDED
        data = {}
        for info in z.infolist():
            require(
                info.file_size <= remaining
                and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
            )
            require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not info.flag_bits & 1)
            with z.open(info) as fp:
                raw = fp.read(remaining + 1)
            require(len(raw) == info.file_size)
            remaining -= len(raw)
            data[info.filename] = raw
    m = parse(data.pop("manifest.json"))
    require(
        set(m) == {"schema", "source", "verified", "plan", "members", "builds", "reason"}
        and m["schema"] == 1
    )
    require(
        m["reason"]
        in (
            None,
            "oversize",
            "interrupted",
            "collection",
            "drift",
            "host",
            "recovery",
            "source",
            "images",
            "device",
            "copy",
            "guest",
            "recheck",
        )
    )
    require(not m["verified"] or m["reason"] is None)
    require(HEX.fullmatch(m["source"]) and set(m["members"]) == set(data))
    plan = schedule(m["plan"]["mode"])
    require(encode(m["plan"]) == encode(plan))
    parsed = {}
    for k, raw in data.items():
        lines = raw.splitlines()
        require(m["members"][k] == dict(size=len(raw), rows=len(lines), sha256=sha256(raw).hexdigest()))
        parsed[k] = [parse(line) for line in lines]
    rows = parsed["windows.jsonl"]
    check_archive_builds(plan, m["builds"], rows, m["verified"])
    prior = parsed["attempts.jsonl"][len(rows) :]
    require(encode(tables(plan, rows, m["verified"], prior)) == encode(parsed))
    return dict(
        reduce_rows(plan, rows, m["verified"]),
        writer_case=writer_case(rows),
        archive=file_digest(path),
        earlier_attempts=prior,
        mode=plan["mode"],
        reason=m["reason"],
        builds=m["builds"],
        factors=plan["factors"],
        coverage=rows[0].get("metrics", {}).get("coverage") if rows else None,
        failed_arms=[r["name"] for r in rows if r["status"] == "crash" or guard_reasons(r)],
    )


def percent(row, key="gain"):
    return f"{row[key]:.2%}" if key in row else "unknown"


def review(path, out):
    result = read(path)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_json(out / "summary.json", result)
    lines = [
        "# Discovery trial",
        "",
        "Collection complete" if result["complete"] else "Collection incomplete",
        "Keep the reference. No behavioral change is authorized.",
    ]
    reason = result["reason"]
    if reason:
        lines.append(f"Stopped during collection | {reason}")
    if reason == "drift":
        lines.append("The source or checkout changed. Use a fresh output directory.")
    elif not result["complete"]:
        lines.append("Inspect the local stop message before resuming. Preserve rejected attempts.")
    if result["failed_arms"]:
        lines.append("Failed arms | " + ", ".join(result["failed_arms"]))
    if result["writer_case"]:
        lines.append(f"Private writer discrepancy | {result['writer_case']}")
    lines.extend(
        [
            "",
            "## Measured comparisons",
            "",
            "Gains describe measured costs. Only the verdict accounts for all required checks.",
            "A positive gain means less time per unit of work. R comparisons cover the full listed bundle.",
            "",
            "| Contrast | Verdict | Median gain | Control spread | Timing off | Split by arm | Pair orders |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for k, v in result["comparisons"].items():
        splits = " vs ".join("/".join(map(str, a)) for a in v.get("splits", [])) or "—"
        orders = ", ".join(p["order"] for p in v["pairs"]) or "—"
        lines.append(
            f"| {k} | {v['status']} | {percent(v)} | {percent(v, 'spread')} | "
            f"{percent(v.get('off', {}))} | {splits} | {orders} |"
        )
    for k, v in result["comparisons"].items():
        lines.extend(["", f"### {k}", ""])
        if "builds" in v:
            lines.append(" vs ".join(v["builds"]))
        if "best_simpler" in v:
            lines.append(f"- Best simpler control by median summary cost | {v['best_simpler']}")
        if "combined" in v:
            c = v["combined"]
            lines.append(
                f"- Estimated whole gain relative to R through KB | {percent(c)} "
                f"with {percent(c, 'spread')} control spread and {percent(v['combined_off'])} timing off. "
                "This estimate combines matched ratios across two comparisons."
            )
        if "components" in v:
            lines.extend(
                [
                    f"- Worker coordination CPU gain | {percent(v['cpu_per_job'])}",
                    f"- Total mixed CPU gain | {percent(v['mixed_cpu_per_job'])}",
                    f"- Input through update gain | {percent(v['components']['update'])}",
                ]
            )
        for group, gaps in v.get("preflight", {}).items():
            lines.append(f"- Insufficient {group} coverage | " + ", ".join(gaps))
        for failure in v.get("reasons", []):
            lines.append(f"- {failure}")
        if v.get("dependency"):
            lines.append("- " + v["dependency"])
        if v["status"] == "supported":
            lines.append("- Paired gain exceeded 3% and control spread. Required checks passed.")
        elif not v.get("reasons") and not v.get("dependency"):
            lines.append(
                "- Check pair completeness, equal work, parity and the gain above control spread."
            )
    if result["coverage"]:
        lines.extend(
            [
                "",
                "## Captured jobs",
                "",
                "| Portion | " + " | ".join(ROUTES) + " |",
                "|---|" + "---|" * len(ROUTES),
            ]
        )
        for part, counts in result["coverage"].items():
            lines.append(f"| {part} | " + " | ".join(str(counts[k]) for k in ROUTES) + " |")
    if result["factors"]:
        lines.extend(["", "## Builds and factors", ""])
        for name, factors in result["factors"].items():
            record = result["builds"].get("records", {}).get(name, {})
            lines.append(
                f"- {name} | {record.get('commit', 'unverified')} | {', '.join(factors) or 'reference'}"
            )
    (out / "review.md").write_text("\n".join(lines) + "\n")
    return result
