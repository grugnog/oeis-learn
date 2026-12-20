"""Bounded, non-extracting reader. The local schedule is the only authority."""

import json
import re
import stat
from hashlib import sha256
from math import isfinite
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .sampler_files import atomic_output, file_digest, write_json
from .trial_metrics import PANELS, contention, paired, tails
from .trial_workstation import ROUTES, groups, schedule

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


def check_brackets(rows):
    require(len(rows) == 24)
    seen = set()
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
        seen.add((r["panel"], r["i"], r["order"]))
    require(len(seen) == 24)


def check_metrics(row, plan):
    m = row["metrics"]
    if row["name"] == "capture":
        require(set(m) == {"routes", "pages", "skips", "retries", "assignments", "requests", "probes"})
        require(set(m["routes"]) == set(ROUTES) and sum(m["routes"].values()) == row["work"])
        require(
            all(number(v) for v in [*m["routes"].values(), *(v for k, v in m.items() if k != "routes")])
        )
        require(
            m["routes"]["solver"] == m["assignments"]
            and m["routes"]["fast"] <= m["requests"] <= m["routes"]["fast"] + m["retries"]
        )
        require(m["assignments"] + m["skips"] <= m["requests"] and m["pages"] == plan["capture_pages"])
        return
    require(
        set(m)
        == {
            "split",
            "components",
            "audits",
            "replacements",
            "cpu_ns",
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
        }
    )
    require(m["split"] == plan["alternate" if row["build"].startswith("allocation") else "split"])
    require(
        all(
            number(m[k])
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
    require(set(m["components"]) == {"update", "inputs"})
    for key, values in m["components"].items():
        require(len(values) == 3 and all(number(t) for t in values))
        elapsed, issue, work = values
        require(elapsed >= issue > 0 and work == (1024 if key == "inputs" else 128))
    require(set(m["audits"]) == set(plan["audit_loads"]))
    for audit in m["audits"].values():
        require(set(audit) == {"signature", "errors", "samples", "service_ns"})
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
        for stage, total in audit["service_ns"].items():
            n = counts.get(stage + ".arrival_ns", [0])[0]
            service = counts.get(stage + ".native_ns", [0] * 5)
            require(number(total) and service[4] <= total <= n * service[4])
            require(
                all(
                    counts.get(stage + "." + k, [0])[0] <= n
                    for k in ("native_ns", "wait_ns", "ready_refill_ns")
                )
            )
    require(type(m["off_match"]) is bool and type(m["hooks"]) is bool)
    require(m["off_work"] == row["work"] and m["off_ns"] > 0)
    require(m["updates"] == len(plan["waves"]) and m["tokens"] == sum(v[3] for v in m["waves"]))
    require(len(m["waves"]) == len(plan["waves"]) and set(m["routes"]) == set(ROUTES))
    for wave, n in zip(m["waves"], plan["waves"]):
        require(len(wave) == 4 and wave[0] == n and all(number(v) for v in wave))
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
    retries = set()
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
                    parents.append(index["pressure"]["receipt"])
            require(r["dependencies"] == parents)
            require(all(r[k] == v for k, v in a.items()) and r["status"] in ("ok", "crash"))
            require(all(HEX.fullmatch(r[k]) for k in ("group", "receipt")))
            require(r["attempt"] in (1, 2))
            if r["status"] == "ok":
                fields.update(("ns", "work", "signature"))
                require(
                    all(type(r[k]) is int and 0 < r[k] < 2**63 for k in ("ns", "work"))
                    and HEX.fullmatch(r["signature"])
                )
                if a["name"] == "pressure":
                    fields.add("brackets")
                    check_brackets(r["brackets"])
                elif plan["mode"] == "screen":
                    fields.add("metrics")
                    check_metrics(r, plan)
            else:
                rejected.add(name)
                if a["role"] == "panel" or a["role"] == "r":
                    complete = False
            require(set(r) == fields)
            batch.append(r)
        if any(r["attempt"] > 1 for r in batch):
            require(name not in retries)
            retries.add(name)
        if len(batch) != 2 or name in rejected:
            continue
        require(batch[0]["group"] == batch[1]["group"])
        left, right = sorted(batch, key=lambda r: r["role"], reverse=True)
        guard = left["signature"] == right["signature"]
        if plan["mode"] == "screen":
            l, r = left["metrics"], right["metrics"]
            guard &= all(
                not m["errors"]
                and not m["pending"]
                and not m["replacements"]
                and m["off_match"]
                and m["hooks"]
                for m in (l, r)
            )
            guard &= all(l[k] == r[k] for k in ("tokens", "updates", "off_work"))
            for load in plan["audit_loads"]:
                u, v = l["audits"][load], r["audits"][load]
                guard &= u["signature"] == v["signature"] and not u["errors"] and not v["errors"]
                for stage in ("admit", "cross_admit"):
                    key = stage + ".arrival_ns"
                    guard &= u["samples"].get(key, [0])[0] == v["samples"].get(key, [0])[0]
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
            result["cpu_per_job"] = paired(
                [
                    dict(v, reference=l["cpu_ns"] / v["work"][0], candidate=r["cpu_ns"] / v["work"][1])
                    for v, (l, r) in zip(values, data)
                ]
            )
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
                    for metric, index, tolerance in (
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
                        route_checks[key + "." + metric + ("_p95" if index == 2 else "_p99")] = tails(
                            [l[index] for l, _ in samples],
                            [r[index] for _, r in samples],
                            [v[0] for pair in samples for v in pair],
                            tolerance=tolerance,
                            minimum=plan["minimum_tail"],
                        )
            result["tails"] = route_checks
            if result["status"] == "supported" and (
                sensitivity["status"] != "supported" or any(x != "pass" for x in route_checks.values())
            ):
                result["status"] = "inconclusive"
        if not complete and result["status"] == "supported":
            result["status"] = "inconclusive"
        results[name] = result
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
                    status = "superseded" if entry["status"] == "completed" else "interrupted"
                    if (root / "attempts" / key[0] / entry["attempt"] / "failure.log").exists():
                        status = "crash"
                    records.append(dict(name=key[0], attempt=key[1], status=status))
    return records


def tables(plan, rows, verified, prior):
    summary = reduce_rows(plan, rows, verified)
    names = {a["name"] for _, group in groups(plan) for a in group}
    attempts = [{k: r[k] for k in ("name", "attempt", "group", "status", "receipt")} for r in rows]
    seen = {(r["name"], r["attempt"]) for r in rows}
    for item in prior:
        require(set(item) == {"name", "attempt", "status"} and item["name"] in names)
        require(item["status"] in ("interrupted", "superseded", "crash") and item["attempt"] in (1, 2))
        key = item["name"], item["attempt"]
        require(key not in seen)
        seen.add(key)
    require(all(i == 1 or (name, 1) in seen for name, i in seen))
    attempts.extend(prior)
    return {
        "windows.jsonl": rows,
        "attempts.jsonl": attempts,
        "checks.jsonl": [
            dict(verified=verified, complete=summary["complete"], pressure=summary["pressure"])
        ],
        "comparisons.jsonl": [dict(name=k, **v) for k, v in summary["comparisons"].items()],
    }


def write_archive(root, plan, rows, verified, seal, *, builds=None, reason=None):
    require(plan == schedule(plan["mode"]) and HEX.fullmatch(seal))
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
    require(m["reason"] in (None, "oversize", "interrupted", "collection", "drift"))
    require(not m["verified"] or m["reason"] is None)
    require(HEX.fullmatch(m["source"]) and set(m["members"]) == set(data))
    plan = schedule(m["plan"]["mode"])
    require(encode(m["plan"]) == encode(plan))
    require(set(m["builds"]) <= set(plan["builds"]) | {"controller", "host", "probe"})
    require(all(HEX.fullmatch(v) for v in m["builds"].values()))
    if m["verified"] and plan["mode"] == "screen":
        require(set(m["builds"]) == set(plan["builds"]) | {"controller", "host", "probe"})
        require(len({m["builds"][k] for k in plan["builds"]}) == len(plan["builds"]))
    parsed = {}
    for k, raw in data.items():
        lines = raw.splitlines()
        require(m["members"][k] == dict(size=len(raw), rows=len(lines), sha256=sha256(raw).hexdigest()))
        parsed[k] = [parse(line) for line in lines]
    rows = parsed["windows.jsonl"]
    prior = parsed["attempts.jsonl"][len(rows) :]
    require(encode(tables(plan, rows, m["verified"], prior)) == encode(parsed))
    return dict(
        reduce_rows(plan, rows, m["verified"]),
        archive=file_digest(path),
        earlier_attempts=prior,
        mode=plan["mode"],
        reason=m["reason"],
        builds=m["builds"],
    )


def review(path, out):
    result = read(path)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_json(out / "summary.json", result)
    lines = [
        "# Discovery trial",
        "",
        "Collection complete" if result["complete"] else "Collection incomplete",
        "",
        "Keep the reference. No behavioral change is authorized.",
        "",
        "| Contrast | Result | Median gain |",
        "|---|---|---|",
    ]
    for k, v in result["comparisons"].items():
        gain = f"{v['gain']:.2%}" if "gain" in v else "unknown"
        lines.append(f"| {k} | {v['status']} | {gain} |")
    (out / "review.md").write_text("\n".join(lines) + "\n")
    return result
