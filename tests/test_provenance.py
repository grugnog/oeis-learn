"""Incremental build behavior using the package's real revision lookup."""

import json
import os
from pathlib import Path
import subprocess


def test_incremental_build_after_packed_branch_advances(tmp_path):
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text('[package]\nname="revision-fixture"\nversion="0.1.0"\nedition="2021"\n')
    source = Path(__file__).resolve().parents[1] / "crates/oeis-core/build.rs"
    (root / "build.rs").write_text(
        '#[allow(dead_code)] mod package { include!(' + json.dumps(str(source)) + ');'
        'pub fn record() { build_revision(std::path::Path::new(env!("CARGO_MANIFEST_DIR"))); } }'
        'fn main() { package::record(); }'
    )
    (root / "src/main.rs").write_text('fn main() { println!("{}",env!("OEIS_BUILD_REVISION")); }')
    env = dict(os.environ, CARGO_TARGET_DIR=str(tmp_path / "target"))
    env.pop("OEIS_CODE_REVISION", None)

    def call(*args):
        return subprocess.check_output(args, cwd=root, env=env, text=True).strip()

    call("git", "init", "-q", "-b", "feature")
    call("git", "add", "Cargo.toml", "build.rs", "src/main.rs")
    commit = ("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm")
    call(*commit, "first")
    call("git", "pack-refs", "--all")
    build = ("cargo", "run", "--quiet", "--offline")
    assert call(*build) == call("git", "rev-parse", "HEAD")
    call(*commit, "next", "--allow-empty")
    assert call(*build) == call("git", "rev-parse", "HEAD")


def test_snapshot_is_visible_only_and_published_as_a_unit(catalog, tmp_path):
    import hashlib
    import torch
    from oeis_learn import _native
    from oeis_learn.learning import Learner
    import pytest
    from oeis_learn.matching import project_catalog, read_projection

    def build(name, sentinel, tail):
        return catalog({
            "A000001": [(i, i * 3) for i in range(20)] + [(i, sentinel) for i in range(20, tail)],
            "A000002": [(0, 2)],
        }, name=name)

    path = tmp_path / "snapshots"
    old = build("old", 8754321, 40)
    new = build("new", 9876543, 46)
    a = project_catalog(old, path)
    assert a["coverage"] == {"available": 1, "unavailable": {"A000002": "insufficient terms"}}
    assert a["split"] and a["parser"]
    visible = path / a["visible"]
    raw = visible.read_bytes()
    assert b"8754321" not in raw and b"available_terms" not in raw
    assert hashlib.sha256(raw).hexdigest() == a["visible"]
    assert read_projection(path) == a
    with pytest.raises(InterruptedError):
        project_catalog(new, path, stopped=lambda: True)
    assert read_projection(path) == a
    b = project_catalog(new, path)
    assert read_projection(path, expected=b["snapshot"]) == b and a["inventory"] != b["inventory"]
    with pytest.raises(ValueError, match="snapshot"):
        read_projection(path, expected=a["snapshot"])
    assert a["visible"] == b["visible"] and raw == visible.read_bytes()

    # Same model, donor order and RNG. An earlier verifier completion or cache
    # hit cannot expose a hidden value to the input used by the next proposal.
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(83)
        learner = Learner(torch.device("cpu"))
        donors = _native.DonorIndex()
        donors.add("A000003", [("0", "0"), ("1", "1")])
        state = torch.get_rng_state()

        def proposals(snapshot):
            [(entry, layout, values)] = [json.loads(line)
                                         for line in (path / snapshot["visible"]).read_bytes().splitlines()]
            terms = list(zip(layout, values, strict=True))
            prompt = dict(entry=entry, revision=snapshot["revision"], terms=terms)
            torch.set_rng_state(state)
            memory, padding = learner.encode([prompt])
            programs = learner.writer.sample(memory, padding, [18])
            return programs, donors.choose(entry, terms, 17), torch.get_rng_state().tolist()

        cold = proposals(a)
        assert cold == proposals(b)
        learner.prepared.clear()
        learner.memories.clear()
        assert cold == proposals(b)
    visible.write_bytes(raw[:-1])
    with pytest.raises(ValueError, match="digest"):
        read_projection(path)
    with pytest.raises(ValueError, match="conflict"):
        project_catalog(new, path)


def test_snapshot_rejects_unverified_inventory(catalog, tmp_path):
    import pytest
    from oeis_learn.matching import project_catalog
    root = catalog({"A000001": [(0, 1), (1, 2)]})
    (root / "result.json").write_text(json.dumps({
        "snapshot": {"commit": "pinned-fixture"}, "status": "COMPLETE",
        "objects_verified": True, "inventory": {"sha256": "sha256:" + "e" * 64},
    }))
    with pytest.raises(ValueError, match="inventory"):
        project_catalog(root, tmp_path / "snapshots")


def test_changing_catalog_aborts_before_projection_commit(catalog, tmp_path):
    import pytest
    from oeis_learn.matching import project_catalog, read_projection
    root = catalog({"A000001": [(0, 1), (1, 2)]})
    target = tmp_path / "output"
    first = project_catalog(root, target)

    def change_revision():
        (root / "snapshot.json").write_text('{"commit": "other-revision"}')
        return False

    with pytest.raises(ValueError, match="changed catalog"):
        project_catalog(root, target, stopped=change_revision)
    assert read_projection(target) == first
    manifest = target / "projection.json"
    forged = json.loads(manifest.read_bytes())
    forged["coverage"]["available"] += 1
    manifest.write_text(json.dumps(forged))
    with pytest.raises(ValueError, match="snapshot"):
        read_projection(target)


def frame(domain, *fields):
    # Spell the wire format independently of Rust, including UTF-8 byte lengths.
    tag = domain.encode()
    return (b"oeis-id\x01" + len(tag).to_bytes(8) + tag + len(fields).to_bytes(8)
            + b"".join(len(field).to_bytes(8) + field for field in fields))


def test_visible_and_evaluation_identity_bytes():
    import hashlib

    import pytest

    from oeis_learn import _native, evidence

    wide = str(-(1 << 800) + 7)
    terms = [("-4", wide), ("17", "0")]
    expected = frame("prompt/v1", b"A000001", b"fixed", b"-4", wide.encode(), b"17", b"0")
    assert _native.prompt_identity("A000001", "fixed", terms) == expected
    assert _native.identity_bytes("test/π", [b"\x00\xff", b""]) == frame("test/π", b"\x00\xff", b"")
    for fields in ([], [b""], [b"ab", b"c"], [b"a", b"bc"], [b"\x00\xff", b"", expected * 300]):
        receipt = hashlib.sha256(frame("test/π", *fields)).hexdigest()
        assert evidence.receipt_key("test/π", *fields) == receipt
        assert _native.receipt_key("test/π", fields) == receipt
    with pytest.raises(ValueError, match="empty identity domain"):
        evidence.receipt_key("", b"input")
    assert evidence.identity_digest(expected, stored=expected) == hashlib.sha256(expected).hexdigest()
    with pytest.raises(ValueError, match="conflict"):
        evidence.identity_digest(expected, stored=_native.prompt_identity("A000002", "fixed", terms))
    with pytest.raises(ValueError):
        _native.prompt_identity("A000001", "fixed", [("-0", "1")])

    source = "(program (return (param.get p0)))"
    package = _native.frozen_package(source, [wide])
    guest = _native.guest_bytes()
    selected = evidence.binding_identity(source, [wide], json.loads(package), guest)
    assert selected == _native.binding_identity(source, [wide], package, guest)
    assert selected == evidence.binding_identity(source, [wide], package, guest)
    assert evidence.evaluation_identity(selected, "snapshot", "policy") == frame(
        "evaluation/v1", selected, b"snapshot", b"policy")
    with pytest.raises(ValueError):
        evidence.binding_identity(source, ["+1"], _native.frozen_package(source, ["1"]), guest)
    with pytest.raises(ValueError):
        evidence.binding_identity(source, ["2"], package, guest)


def test_verified_source_and_verdict_bytes_across_native_and_reopened_evidence(catalog, tmp_path):
    import hashlib
    import math
    from contextlib import closing

    import pytest

    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import _native, evidence, publication

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

    def digest(domain, *fields):
        return hashlib.sha256(frame(domain, *fields)).hexdigest()

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(assignment=["100", "-1"], escalating=True)
    split = "visible-first-half-up-to-20/v1"
    policy = canonical([snapshot["snapshot"], "prefix-fuel/v1", [], split])
    assert group.policy.encode() == policy
    evaluation = digest("evaluation/v1", bytes(group.work.identity), snapshot["snapshot"].encode(), policy)
    rules = ["typed-rewrite/v4", []]
    fuel = group.binding["executable"]["rules"]["fuel"]
    original = b"oeis-original-pairs/v4"

    def visible(entry):
        terms = group.index.prompt(entry)
        return frame("prompt/v1", entry.encode(), split.encode(), *(v.encode() for pair in terms for v in pair))

    def seal(entry, result):
        ordered = {key: value for key, value in result.items() if key != "coverage_seal"}
        return digest("verified-source/v1", evaluation.encode(), policy, original,
                      visible(entry), canonical(fuel), canonical(ordered))

    def reopen(entry, result):
        return evidence.verdict_receipt(evaluation, rules, entry, group.index.prompt(entry), result,
                                        policy=group.policy, revision=snapshot["revision"], fuel=fuel)

    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(group, checks))
        assert set(ids) == {SHORT, LONG, "A000004", "A000005"}
        for entry, actual in ids.items():
            result = checks[entry]
            assert result["coverage_seal"] == seal(entry, result)
            claim = digest("verdict/v1", evaluation.encode(), canonical(rules), visible(entry),
                           result["source_id"].encode(), original)
            ordered = digest("ordered-coverage/v1", claim.encode(), canonical(result))
            assert actual == claim and publisher.verdict(actual)["digest"] == ordered
            assert reopen(entry, result) == (claim, ordered)
            held_out = result["held_out"]
            assert result["weight"] == (held_out / (held_out + 80) if entry in (SHORT, LONG) else 0)

    # Recompute each transport seal. The evidence itself must still fail both
    # the native pre-publication check and the independent archived-data reader.
    good = checks[LONG]
    contradiction = dict(ordinal=32, index="32", expected="32", actual="33", error=None, matched=False)
    for bad in [
        dict(good, first_unresolved=21),
        dict(good, sparse=[contradiction]),
        dict(good, coverage=dict(good["coverage"], prompt_start=1)),
        dict(good, weight=math.nextafter(good["weight"], 1.0)),
        dict(good, retries=[dict(start=19, end=20, attempts=[[fuel, "fuel_exhausted"], [fuel * 4, "value"]])]),
    ]:
        bad["coverage_seal"] = seal(LONG, bad)
        with pytest.raises(ValueError):
            reopen(LONG, bad)
        row = (LONG, canonical(group.index.prompt(LONG)).decode(), canonical(bad).decode(), None)
        with pytest.raises(ValueError):
            _native.verify_page(evaluation, canonical(rules), group.policy, snapshot["revision"], fuel, [row])
