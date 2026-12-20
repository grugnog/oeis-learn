import json
from zipfile import ZipFile

import pytest


def test_handoff_does_not_leak(profile_cli, tmp_path, monkeypatch):
    import profile_review as review

    secret = "PRIVATE-canary"
    info = dict(modes=["system"], revision="a"*40, device="cpu", results={},
                errors={"system": secret}, source_verified=False, private=secret,
                passes={"system": dict(status="failed", reason=secret, number=1)})
    review.export(tmp_path, info)
    with ZipFile(tmp_path / "review.zip") as z:
        assert set(z.namelist()) == set(review.MEMBERS)
        for name in z.namelist():
            assert secret.encode() not in z.read(name)
        assert json.loads(z.read("manifest.json"))["passes"]["system"]["status"] == "failed"
    monkeypatch.setattr(review, "LIMIT", 100)
    with pytest.raises(ValueError, match="budget"):
        review.export(tmp_path, info)

def synthetic(review, count=3900):
    events = dict(first_ids=0, first_by_source={}, first_by_route={}, first_by_band={})
    a = dict(active_seconds=5, save_stalls=0, generation=1, decoded_tokens=2, optimizer_steps=7,
             submitted={"model":10}, events=events)
    b = dict(a, active_seconds=105, save_stalls=10, decoded_tokens=202, optimizer_steps=57,
             generation=2, submitted={"model":1010})
    data = dict(modes=["system"], revision="a"*40, device="cpu", source_verified=True,
                passes={"system":dict(status="completed", number=1)}, profile_id="b"*64,
                results={"system":dict(start_ns=0, end_ns=100*10**9, representative=False,
                training=dict(active_seconds=100, save_stalls=10, proposals=1000, optimizer_steps=50,
                              decoded_tokens=200, first_ids=0, endpoints=[a,b],
                              phase_ns={"backward":[20*10**9,5], "optimizer":[20*10**9,5]},
                              occupancy={}, timeline=[], balance={"flow":{}, "stages":{}}))})
    m, t = review.portable(data)
    for n in range(count):
        t["timeline"].append({"pass":"system", "kind":"sample", "stage":"measure", "start_ns":n*10**9,
                              "values":dict(cores=n % 4, gpu_busy_percent=n%100, rss_sum_bytes=10**9+n)})
    return m,t


def test_scenarios_and_stable_ranking(profile_cli):
    import profile_review as review
    case = dict(duration=100, cost=20, exposed=20, competing=0, floor=0)
    assert round(review.scenarios(**case)["50"]["factor"], 2) == 1.11
    assert review.scenarios(**dict(case, competing=20))["25"]["saved"] == 0
    assert review.scenarios(**dict(case, competing=17))["50"]["saved"] == 3
    assert review.scenarios(**dict(case, floor=19))["50"]["saved"] == 1
    assert review.scenarios(**dict(case, exposed=None)) is None
    m,t = synthetic(review)
    s = review.summarize(m,t)
    assert not s["ranking"] and len(s["coverage"]) == 10
    m["passes"]["system"]["representative"] = True
    s = review.summarize(m,t)
    assert s["ranking"] == ["system.backward", "system.optimizer"]
    revised = review.summarize(m,t, overrides={"system.backward": {"floor":20}})
    assert revised["ranking"][0] == "system.optimizer"
    assert s == review.summarize(m,t)


def test_archive_offline_recalculation(profile_cli, tmp_path, monkeypatch):
    import profile_review as review
    m,t = synthetic(review)
    review.pack(tmp_path, m, t)
    archive = tmp_path / "review.zip"
    dest = tmp_path / "elsewhere"
    review.rebuild(archive, dest)
    assert (dest / "system.svg").read_text().startswith("<svg")
    summary = json.loads((dest / "summary.json").read_text())
    assert summary["windows"]["system"]["proposals_per_second"] == 10
    assert "10.00 proposals/s" in (dest / "review.md").read_text()
    assert archive.stat().st_size < review.LIMIT
    with pytest.raises(FileExistsError):
        review.rebuild(archive, dest)
    monkeypatch.setattr(review, "EXPANDED", 100)
    with pytest.raises(ValueError):
        review.read(archive)


@pytest.mark.parametrize("damage", ["path", "hash", "units", "reference", "schema", "finite", "duplicate", "counts"])
def test_archive_rejects_damage(profile_cli, tmp_path, damage):
    import profile_review as r
    m,t = synthetic(r, 1)
    r.pack(tmp_path, m,t)
    with ZipFile(tmp_path / "review.zip") as z:
        members = {k:z.read(k) for k in z.namelist()}
    manifest = json.loads(members.pop("manifest.json"))
    if damage == "path":
        members["../outside"] = b""
    if damage == "hash":
        members["review.md"] += b"x"
    if damage == "units":
        manifest["clock"] = "ticks"
    if damage == "schema":
        manifest["schema"] = 2
    if damage in ("reference", "finite", "counts"):
        key = "windows.jsonl"
        row = json.loads(members[key])
        if damage == "reference":
            row["id"] = "unseen"
        if damage == "finite":
            row["proposals"] = float("nan")
        if damage == "counts":
            row["proposals"] += 1
        members[key] = (json.dumps(row)+"\n").encode()
        manifest["members"][key] = dict(sha256=r.sha(members[key]), size=len(members[key]))
    dest = tmp_path/"bad.zip"
    with ZipFile(dest, "w") as z:
        z.writestr("manifest.json", r.encode(manifest))
        for name, data in members.items():
            z.writestr(name,data)
        if damage == "duplicate":
            with pytest.warns(UserWarning):
                z.writestr("review.md", b"extra")
    with pytest.raises(ValueError):
        r.read(dest)


def test_profile_details_roundtrip(profile_cli, tmp_path):
    import profile_review as review
    m, t = synthetic(review, count=0)
    secret = "private"
    window = dict(timeline=[dict(start_ns=0, end_ns=20, pending={}, queued={}, occupancy={}, phase_ns={},
                                 position=dict(usable=20, catalog_pass=1, entry=secret),
                                 flow={"admit.simplification.wall_ns": 10, "secret": 123})],
                  full_gc=dict(collections=1, wall_ns=10, cpu_ns=9, collected=8),
                  gc=[dict(start_ns=1, end_ns=11, generation=2, owner=False, native_tid=500,
                           phase="sample", collected=8, private=secret)],
                  timeouts=[dict(start_ns=7, end_ns=15, worker_peak_bytes=4096, queue_ns=5, subset=1, terms=2,
                                 structure=secret, cause="solver_wall_timeout", replacement_ns=4)])
    window.update(t["windows"].pop())
    window["balance"] = {"stages":{}, "flow":{}}
    review.add_pass(None, "system", m["passes"]["system"], dict(training=window), t)
    review.pack(tmp_path, m, t)
    _, saved = review.read(tmp_path/"review.zip")
    assert secret not in str(saved)
    assert saved["windows"][0]["full_gc"]["collected"] == 8
    work, gc = saved["timeline"]
    assert work["position"] == {"catalog_pass":1,"usable":20}
    assert work["flow"] == {"admit.simplification.wall_ns":10}
    assert gc["owner"] is False and gc["phase"] == "sample" and gc["collected"] == 8
    timeout, = saved["diagnostics"]
    assert timeout["kind"] == "timeout" and timeout["worker_peak_bytes"] == 4096


def test_between_pauses_requires_complete_accounting(profile_cli):
    import profile_review as review
    m,t = synthetic(review, count=0)
    window, = t["windows"]
    window["counters"] = {"gc_generation_2_collections":1}
    for i,n in enumerate((400, 100, 500)):
        t["timeline"].append({"pass":"system", "kind":"work", "pending":{}, "start_ns":i*10**9,
                              "end_ns":(i+1)*10**9, "submissions":n, "saves_s":int(i==2)})
    assert "between_pauses" not in review.summarize(m,t)["windows"]["system"]
    t["timeline"].append({"pass":"system","kind":"gc","start_ns":10**9,"end_ns":2*10**9,"generation":2})
    w = review.summarize(m,t)["windows"]["system"]
    assert w["proposals_per_second"] == 10
    assert w["between_pauses"] == dict(intervals=1, wall_s=1, submissions=400, proposals_per_second=400)


def test_trial_priorities_without_device_or_native(profile_cli):
    import profile_review as review
    from assessment.trial_replay import historical
    m, t = synthetic(review, count=0)
    w = t["windows"][0]
    w["stages"]["admit"] = dict(entered=20, completed=20, service_ns=500, residual=0)
    w["counters"] = {"gc_generation_2_collections": 1}
    result = historical(review.summarize(m,t))
    assert result["service_ns"]["admit"] == 500
    assert {"traffic","native","between_pauses"} <= set(result["missing"])
