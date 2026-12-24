"""The single workstation check never trains on the operator's save."""

import json
from pathlib import Path

import pytest

import worker_profile as driver


def test_pinned_preparation_and_private_profile(monkeypatch, tmp_path):
    state, catalog, root = (tmp_path / name for name in ("state", "catalog", "review"))
    state.mkdir()
    catalog.mkdir()
    (state / "writer.lock").touch()
    (state / "archive.sqlite").touch()
    (state / "generation-00000001.pt").touch()
    monkeypatch.setattr(driver.sys, "argv", ["driver", "--state", str(state), "--catalog", str(catalog),
                                             "--output", str(root)])
    for key in ("OEIS_WRITER_BACKEND", "OEIS_WRITER_VARIANT", "OEIS_HIP_IMAGE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OEIS_CHECK_WORKERS", "6")
    monkeypatch.setenv("OEIS_COMPARE_REWRITES", "1")
    monkeypatch.setenv("OEIS_MAINTENANCE", "follow")
    monkeypatch.setenv("OEIS_AUTO_WORKERS", "0")
    monkeypatch.setattr(driver.os, "environ", driver.os.environ.copy())
    image, revision = "f" * 64, "a" * 40
    builds = []

    def output(cmd, **kw):
        if cmd[0] == "git":
            return revision
        assert cmd[:3] == ("podman", "image", "inspect")
        return json.dumps([dict(Id="sha256:" + image,
                                Config=dict(Labels={"org.opencontainers.image.revision": revision}))])

    def invoke(cmd, **kw):
        assert kw["check"]
        if cmd[:2] == ["podman", "build"]:
            builds.append(cmd)
            return
        assert cmd[-6:] == [image, "/prepare.py", "seed", "/source", "/catalog", "/private"]
        assert "--network=none" in cmd
        for origin, name in [(state, "source"), (catalog, "catalog")]:
            assert f"type=bind,src={origin},dst=/{name},readonly" in cmd
        assert f"type=bind,src={root},dst=/private" in cmd
        (root / "frozen").mkdir(exist_ok=True)
        (root / "frozen/model.json").write_text(json.dumps(dict(writer="device", variant="triton-fused-graph")))

    profiles = []
    monkeypatch.setattr(driver.subprocess, "check_output", output)
    monkeypatch.setattr(driver.subprocess, "run", invoke)
    monkeypatch.setattr(driver.os, "execv", lambda _, cmd: profiles.append(cmd))
    driver.main()
    driver.main()
    assert len(builds) == 1
    assert len(profiles) == 2 and profiles[0] == profiles[1]
    cmd = profiles[0]
    assert Path(cmd[1]).name == "profile-hip.py" and cmd[cmd.index("--mode") + 1] == "system"
    assert cmd[cmd.index("--state") + 1] == str(root / "frozen/state")
    assert cmd[cmd.index("--output") + 1] == str(root / "profile")
    assert str(state) not in cmd
    env = driver.os.environ
    assert env["OEIS_HIP_IMAGE"] == image and env["OEIS_WRITER_VARIANT"] == "triton-fused-graph"
    assert env["OEIS_AUTO_WORKERS"] == "1" and "OEIS_CHECK_WORKERS" not in env
    assert env["OEIS_MAINTENANCE"] == "off" and env["OEIS_COMPARE_REWRITES"] == "0"
    revision = "b" * 40
    with pytest.raises(ValueError, match="Different source or build"):
        driver.main()
