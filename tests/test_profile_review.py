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
