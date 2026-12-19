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
