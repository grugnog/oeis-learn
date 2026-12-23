"""Private Phase 22 clocks, equal work, and a single confirmation pair."""

import json
import runpy
from copy import deepcopy
from pathlib import Path

import pytest

from assessment.short import application, guest, host, report, stalls
from oeis_learn import _native
from oeis_learn.timing import CoordinatorTiming


def test_frozen_latency_and_confirmation():
    parse = runpy.run_path("scripts/benchmark-007.py")["parse"]
    short = report.schedule(parse(["latency"]).mode)["arms"]
    assert [a["variant"] for a in short] == list("RSDCP")
    assert all(a["pages"] == 20480 and a["warmup"] == 4096 for a in short)
    assert all(a["split"] == [2, 12, 14] and a["solver"] == "z3" for a in short)
    for a, b, key in zip(short[1:], short[2:], ("early_checks", "reuse", "shared")):
        assert {k for k in a if a[k] != b[k]} == {"name", "variant", key}
    pair = report.schedule(parse(["confirm"]).mode)["arms"]
    assert [a["variant"] for a in pair] == ["R", "C"]
    assert all(a["warmup"] == 24000 and a["seconds"] == 3900 and a["matched"] for a in pair)
    assert pair[1]["shared"] and pair[1]["reuse"] and pair[1]["early_checks"]
    assert len(report.schedule("matched")["arms"]) == 6
    assert parse(["confirm", "--reference", "matched"]).reference == Path("matched").absolute()
    with pytest.raises(ValueError):
        report.schedule("latency", reuse_reference=True)


def test_long_collection_window_is_private():
    timer = CoordinatorTiming("summary")
    original = timer.full_events
    assert original.maxlen == 16
    with stalls.watch(timer, extended=True):
        for i in range(40):
            timer.full_events.append(i)
        assert list(timer.full_events) == list(range(40))
    assert timer.full_events is original and not original


def test_aligned_samples_and_unknown_sensors():
    from assessment.short import latency

    samples = [
        (100, {"cpu_mean_khz": 2400, "cgroup_usage_usec": 10}),
        (150, {"cpu_mean_khz": 2000, "cgroup_usage_usec": 11}),
        (201, {"cpu_mean_khz": 1100, "cgroup_usage_usec": 15}),
    ]
    m = dict(
        start_ns=100,
        ns=200,
        pages=512,
        decoded_tokens=15,
        decoder_steps=5,
        phase_ns={"sample": [50, 12]},
        coordinates=[
            [0, 12, 90, 0, 0, 0, 0, 0],
            [100, 12, 100, 256, 10, 40, 8, 3],
            [200, 13, 0, 512, 15, 50, 12, 5],
        ],
    )
    m["pressure"] = latency.pressure(m, samples)
    assert m["pressure"][0]["cpu_mean_khz"] == 2200
    assert "gpu_busy_percent" not in m["pressure"][0]
    assert "cores" not in m["pressure"][1]
    latency.validate_pressure(m)
    for name, bad in (("decoded_tokens", 16), ("decoder_steps", 6), ("pages", 999), ("ns", 201)):
        with pytest.raises(ValueError):
            latency.validate_pressure(dict(m, **{name: bad}))
    m["coordinates"][1][5] = 51
    with pytest.raises(ValueError):
        latency.validate_pressure(m)


@pytest.mark.skipif(not hasattr(_native, "shared_work"), reason="trial wheel")
def test_latency_end_to_end(trial_source):
    arms = [
        dict(a, warmup=4, pages=12, split=[2, 1, 2]) for a in report.schedule("latency")["arms"]
    ]
    data = {}
    for arm in arms:
        state = trial_source.clone(arm["variant"])
        data[arm["name"]] = guest.observe(
            None,
            lambda state=state, arm=arm: application.run(
                state, trial_source.catalog, arm, device="cpu"
            ),
        )
    comparisons = report.compare(arms, data)
    assert set(comparisons) == {"S/R", "D/S", "C/D", "C/P", "C/R"}
    assert all(len(v["submissions_per_s_gain"]) == 1 for v in comparisons.values())
    assert "sample_ns_per_token_change" in comparisons["C/P"]
    rows = [
        dict(
            name=a["name"],
            metrics=dict(
                data[a["name"]],
                build=host.CONTROL if a["variant"] == "R" else "d" * 40,
                platform={"hip": "pinned", "torch": "fixed", "gpu": "example", "cores": 4},
            ),
        )
        for a in arms
    ]
    plan = dict(mode="latency", arms=arms)
    assert report.validate_rows(plan, rows, "d" * 40) == comparisons
    for key, bad in (("build", host.CONTROL), ("platform", {})):
        modified = deepcopy(rows)
        modified[1]["metrics"][key] = bad
        with pytest.raises(ValueError):
            report.validate_rows(plan, modified, "d" * 40)
    for field, bad in (
        ("variant", "D"),
        ("controls", {}),
        ("sensor_samples", -1),
        ("coordinates", []),
        ("pressure", []),
        ("opening", "0" * 64),
        ("pages", 13),
        ("split", [2, 1, 1]),
        ("causes", {"unknown": 1}),
        ("value", {}),
    ):
        changed = deepcopy(data)
        changed["app-1-C"][field] = bad
        with pytest.raises(ValueError):
            report.compare(arms, changed)
    changed = deepcopy(data)
    changed["app-1-C"]["coverage"]["delay"]["admit"]["unknown"] += 1
    with pytest.raises(ValueError):
        report.compare(arms, changed)


def test_historical_reference_requires_the_same_sealed_inputs(tmp_path, monkeypatch):
    from scripts.profile_capture import manifest

    prior = report.schedule("matched")
    inputs = dict(
        plan=prior,
        revision="a" * 40,
        seal=host.digest({"source": 1}),
        image={"R": "x", "C": "y"},
        render="/dev/dri/renderD128",
    )
    path = tmp_path / "manifest.json"
    old = manifest(inputs)
    path.write_text(json.dumps(old))
    review = dict(
        complete=True,
        plan=prior,
        revision=inputs["revision"],
        key=old["id"],
        digest="b" * 64,
        rows=[dict(name="app-1-R", metrics=dict(opening="c" * 64))],
    )
    monkeypatch.setattr(report, "read", lambda _: review)
    render = Path(inputs["render"])
    selected = host.reference_row(tmp_path, {"source": 1}, render)
    assert selected["name"] == "app-1-R" and selected["historical"]["key"] == old["id"]
    assert "historical" not in review["rows"][0]
    for state, device in (({"source": 2}, render), ({"source": 1}, Path("/dev/dri/renderD129"))):
        with pytest.raises(ValueError):
            host.reference_row(tmp_path, state, device)
    for key, invalid in (("complete", False), ("revision", "f" * 40), ("key", "e" * 64)):
        with monkeypatch.context() as patch:
            patch.setitem(review, key, invalid)
            with pytest.raises(ValueError):
                host.reference_row(tmp_path, {"source": 1}, render)
    inputs["image"]["C"] = "changed"
    path.write_text(json.dumps(old))
    with pytest.raises(ValueError):
        host.reference_row(tmp_path, {"source": 1}, render)


@pytest.mark.parametrize("reuse,details", [(False, True), (True, True), (True, False)])
def test_only_short_workers_collect_statement_clocks(tmp_path, monkeypatch, reuse, details):
    from assessment.short import latency
    from oeis_learn import tested

    original = tested.TestedStore
    monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")

    def execute(*args):
        store = tested.TestedStore(tmp_path / "store")
        try:
            assert isinstance(store, tested.RecipientStore) == reuse
            assert store.details == details
            store.put("qualification", {"key": 3}, {"validated": True})
            assert store.observed.get("qualification.write_calls", 0) == int(details)
            assert ("qualification.write_cpu_ns" in store.observed) == details
        finally:
            store.close()

    latency.cache_worker(None, None, None, target=execute, reuse=reuse, detailed=details)
    assert tested.TestedStore is original


def test_refuse_different_runtime_before_restoring_the_candidate():
    from types import SimpleNamespace

    torch = SimpleNamespace(
        __version__="fixed",
        version=SimpleNamespace(hip="pinned"),
        cuda=SimpleNamespace(get_device_properties=lambda _: SimpleNamespace(gcnArchName="test")),
    )
    platform = guest.platform(torch)
    assert platform == guest.platform(torch, platform)
    for key in platform:
        with pytest.raises(ValueError, match="platform"):
            guest.platform(torch, {**platform, key: "changed"})
