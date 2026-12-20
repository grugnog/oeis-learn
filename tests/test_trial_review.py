import json
from copy import deepcopy
from zipfile import ZipFile

import pytest

from assessment.trial_review import MEMBERS, parse, read, write_archive
from assessment.trial_workstation import execute, schedule


def test_untrusted_schedule_and_payloads(tmp_path):
    plan = schedule("cpu")

    def arm(a, path):
        return dict(ns=100, work=8, signature="a" * 64, private="/private/catalog")

    rows = execute(tmp_path, plan, "b" * 64, arm)
    path = tmp_path / "review.zip"
    write_archive(tmp_path, plan, rows, True, "b" * 64)
    assert read(path)["complete"]
    with ZipFile(path) as z:
        assert set(z.namelist()) == set(MEMBERS)
        data = {k: z.read(k) for k in z.namelist()}
    assert b"/private" not in b"".join(data.values())
    for name in ("extra", "schedule", "unit", "counts", "hash", "duplicate", "mismatch"):
        parts = deepcopy(data)
        manifest = json.loads(parts["manifest.json"])
        if name == "extra":
            parts["../zip"] = b""
        if name == "schedule":
            del manifest["plan"]["contrasts"]["extra"]
        if name == "unit":
            manifest["plan"]["unit"] = "cycles"
        if name == "counts":
            manifest["members"]["windows.jsonl"]["rows"] += 1
        if name == "hash":
            parts["windows.jsonl"] += b"\n"
        if name == "mismatch":
            manifest["plan"]["gain"] = 0
        parts["manifest.json"] = json.dumps(manifest)
        with ZipFile(path, "w") as z:
            for k, v in parts.items():
                z.writestr(k, v)
            if name == "duplicate":
                with pytest.warns(UserWarning):
                    z.writestr("checks.jsonl", b"")
        with pytest.raises(ValueError):
            read(path)


@pytest.mark.parametrize("data", [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e500}'])
def test_refuse_ambiguous_records(data):
    with pytest.raises(ValueError):
        parse(data)


@pytest.mark.parametrize(
    "bad", ["fraction", "suffix", "units", "issue", "waves", "samples", "pin", "route", "history"]
)
def test_rehashed_screen_cannot_create_work(tmp_path, bad):
    from test_trial_screen import simulated

    from assessment.trial_review import reduce_rows

    plan = schedule("screen")
    rows = execute(tmp_path, plan, "a" * 64, lambda arm, path: simulated(arm, plan, 105))
    capture, pressure, row = rows[:3]
    assert reduce_rows(plan, rows, True)["complete"]
    if bad == "fraction":
        capture["metrics"]["retries"] = 0.5
    elif bad == "suffix":
        capture["metrics"]["coverage"]["suffix"]["admit"] = 1
    elif bad == "units":
        pressure["brackets"][0]["units"] = 0
    elif bad == "issue":
        pressure["brackets"][0]["issue"][0] = 101
    elif bad == "waves":
        row["metrics"]["waves"][0][1] = 10000
    elif bad == "samples":
        row["metrics"]["handoffs"]["fast.wait_ns"][0] += 1
    elif bad == "route":
        capture["work"] = capture["metrics"]["routes"]["fast"] = 1
    elif bad == "pin":
        row["identity"]["runtime"] = "c" * 40
    elif bad == "history":
        row["identity"]["history"] = "f" * 64
    with pytest.raises(ValueError):
        reduce_rows(plan, rows, True)


def test_prior_measured_failure_cannot_be_replaced(tmp_path):
    from assessment.trial_review import tables

    plan = schedule("cpu")
    rows = execute(tmp_path, plan, "a" * 64, lambda a, p: dict(ns=100, work=1, signature="d" * 64))
    rows[1]["attempt"] = 2
    for status in ("guard", "crash", "ambiguous"):
        with pytest.raises(ValueError):
            tables(plan, rows, True, [dict(name=rows[1]["name"], attempt=1, status=status)])


def test_rehashed_pressure_and_controller_cannot_override_offline_reader(tmp_path):
    from hashlib import sha256

    from test_trial_screen import simulated, simulated_builds

    from assessment.trial_records import digest
    from assessment.trial_review import encode

    plan = schedule("screen")
    rows = execute(tmp_path, plan, "b" * 64, lambda a, p: simulated(a, plan, 105))
    builds = simulated_builds(plan)
    write_archive(tmp_path, plan, rows, True, "b" * 64, builds=builds)
    with ZipFile(tmp_path / "review.zip") as archive:
        valid = {k: archive.read(k) for k in archive.namelist()}
    for change in ("controller", "work", "signature", "issue", "dependencies", "solver", "binary"):
        parts = valid.copy()
        m = json.loads(valid["manifest.json"])
        bad = deepcopy(rows)
        pressure = bad[1]
        if change == "controller":
            m["builds"]["controller"] = "f" * 64
        elif change in ("dependencies", "solver", "binary"):
            record = m["builds"]["records"]["K"]
            if change == "solver":
                record["solver"]["seconds"] += 1
            elif change == "dependencies":
                record["dependencies"]["libraries"] = "7" * 64
            else:
                record["binary"] = "7" * 64
            m["builds"]["probe"] = digest(m["builds"]["records"])
            # Even a rewritten digest on every arm cannot authorize another solver or library.
            if change != "binary":
                for row in bad:
                    if row["build"] == "K":
                        row["identity"]["build"] = digest(record)
        elif change == "work":
            pressure["work"] = 1
        elif change == "signature":
            pressure["signature"] = "d" * 64
        else:
            pressure["brackets"][0]["issue"][0] = 100001
            pressure["signature"] = digest(pressure["brackets"])
        raw = b"".join(encode(row) + b"\n" for row in bad)
        parts["windows.jsonl"] = raw
        m["members"]["windows.jsonl"].update(size=len(raw), sha256=sha256(raw).hexdigest())
        parts["manifest.json"] = encode(m)
        path = tmp_path / (change + ".zip")
        with ZipFile(path, "w") as archive:
            for k, v in parts.items():
                archive.writestr(k, v)
        with pytest.raises(ValueError):
            read(path)


@pytest.mark.parametrize("invalid", [0, True, 1.5, 4, 2**63])
def test_attempt_history_must_be_integral_and_contiguous(tmp_path, invalid):
    from assessment.trial_review import tables

    plan = schedule("cpu")
    rows = execute(tmp_path, plan, "a" * 64, lambda a, p: dict(ns=100, work=1, signature="d" * 64))
    rows[0]["attempt"] = invalid
    with pytest.raises(ValueError):
        tables(plan, rows, True, [dict(name=rows[0]["name"], attempt=1, status="interrupted")])


@pytest.mark.parametrize("first", ["K-0-r", "K-1-c"])
def test_interrupted_pair_exports_guard_before_pair_classification(tmp_path, first):
    from test_trial_screen import simulated

    from assessment.trial_records import Attempt
    from assessment.trial_workstation import groups

    plan = schedule("screen")
    arms = next(arms for _, arms in groups(plan) if arms[0]["name"] == first)
    key = "a" * 64
    data = simulated(arms[0], plan, 105)
    data["metrics"]["audits"]["burst"]["errors"] = 1
    attempt = Attempt(tmp_path, first, key)
    attempt.finish("completed", dict(arms[0], **data, status="ok"))
    for interrupted in (False, True):
        if interrupted:
            Attempt(tmp_path, arms[1]["name"], key).finish("interrupted", {})
        write_archive(tmp_path, plan, [], False, key, reason="interrupted")
        records = read(tmp_path / "review.zip")["earlier_attempts"]
        assert records[0] == dict(name=first, attempt=1, status="guard")
        assert len(records) == 1 + interrupted


def test_service_totals_must_be_possible_given_recorded_quantiles():
    from assessment.trial_review import service_bounds
    from scripts.profile_report import distribution

    for size in (1, 2, 3, 4, 5, 20, 100, 159, 160):
        for values in ([0] * size, list(range(size)), [1] * (size - 1) + [8]):
            d = distribution(values)
            lower, upper = service_bounds([size, d["p50"], d["p95"], d["p99"], d["max"]])
            assert lower <= sum(values) <= upper
    assert service_bounds([160, 1, 2, 3, 5])[0] > 5
    assert service_bounds([160, 1, 2, 3, 5])[1] < 160 * 5
    with pytest.raises(ValueError):
        service_bounds([3, 1.5, 2, 2, 2])


@pytest.mark.parametrize("panel", ["full", "sparse", "wave"])
def test_unreachable_token_counts_block_the_measurement(panel):
    from test_trial_screen import simulated

    from assessment.trial_hip import validate_measurement
    from assessment.trial_records import digest
    from assessment.trial_workstation import groups

    plan = schedule("screen")
    for name, arms in groups(plan):
        if name == ("K" if panel == "wave" else "pressure"):
            arm = arms[0]
            break
    row = simulated(arm, plan, 106)
    validate_measurement(row, arm, plan)
    if panel == "wave":
        metrics = row["metrics"]
        metrics["tokens"] -= metrics["waves"][0][3] - 1
        metrics["waves"][0][3] = 1
    else:
        for bracket in row["brackets"]:
            if bracket["panel"] == panel:
                bracket["units"] = 1
        row["signature"] = digest(row["brackets"])
    with pytest.raises(ValueError):
        validate_measurement(row, arm, plan)


@pytest.fixture(scope="module")
def covered_pairs(tmp_path_factory):
    from test_trial_screen import measured_screen

    return measured_screen(tmp_path_factory.mktemp("covered"))


@pytest.mark.parametrize(
    "change", ["repetition", "control", "draws", "off", "wait", "diagnostic", "overlap", "cost"]
)
def test_fixed_work_and_guard_failures_reach_every_verdict(covered_pairs, change):
    from copy import deepcopy

    from assessment.trial_review import reduce_rows

    plan, rows = deepcopy(covered_pairs)
    good = reduce_rows(plan, rows, True)["comparisons"]
    assert all(good[n]["status"] == "supported" for n in ("K", "B", "KB", "inputs"))
    affected = "inputs" if change == "control" else "K"
    for r in rows:
        if change == "control" and r["contrast"] == "inputs":
            r["signature"] = "b" * 64
        if r["contrast"] != "K":
            continue
        m = r["metrics"]
        if change == "repetition" and r["pair"] == 1:
            r["signature"] = "c" * 64
        if r["role"] == "c":
            if change == "draws":
                m["parity"]["draws"] = "b" * 64
            if change == "off":
                m["off_ns"] = 120_000_000
            if change == "wait":
                m["handoffs"]["admit.wait_ns"] = [120, 1, 3, 4, 5]
            if change == "diagnostic":
                m["passes"]["diagnostic"]["replacements"] = 1
            if change == "overlap":
                for row in m["audits"]["burst"]["overlap"]:
                    row["overlap"] = 0
            if change == "cost":
                audit = m["audits"]["burst"]
                audit["samples"]["admit.native_ns"] = [160, 1, 2, 3, 5]
                audit["service_ns"]["admit"] = 5
    if change == "cost":
        with pytest.raises(ValueError):
            reduce_rows(plan, rows, True)
        return
    report = reduce_rows(plan, rows, True)["comparisons"]
    assert report[affected]["status"] != "supported" and report[affected]["reasons"]
    assert report[affected]["mixed"]["status"] != "supported"
    assert report["B"]["status"] == "supported"
    if change == "control":
        assert report["KB"]["status"] == "supported"
    else:
        assert report["KB"]["status"] != "supported"
        assert report["inputs"]["status"] != "supported"
