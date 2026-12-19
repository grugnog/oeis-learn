import json
from pathlib import Path

import pytest

from fixtures.profile import inventory


def test_profile_identity_and_attempt(tmp_path, profile_cli):
    import profile_capture as c

    run = c.manifest(dict(revision="a", options={"b": 1, "a": 0}))
    assert run["id"] == c.manifest(dict(options={"a": 0, "b": 1}, revision="a"))["id"]
    assert run["id"] != c.manifest(dict(revision="b"))["id"]
    attempt = c.Attempt(tmp_path, "system", run["id"])
    assert c.reusable(tmp_path, "system", run["id"]) is None
    attempt.stage("measure")
    with pytest.raises(ValueError):
        attempt.stage("restore")
    with pytest.raises(ValueError):
        attempt.finish("completed", {})
    attempt.finish("failed", {}, "test")
    assert c.reusable(tmp_path, "system", run["id"]) is None
    retry = c.Attempt(tmp_path, "system", run["id"])
    assert retry.number == 2
    retry.finish("limited", {}, "unavailable")
    assert c.reusable(tmp_path, "system", run["id"])["status"] == "limited"
    assert c.reusable(tmp_path, "system", "invalid") is None
