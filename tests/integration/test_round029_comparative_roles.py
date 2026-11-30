import pytest

from oeis_learn.generalization.progressive.contracts import digest, seal


def test_comparative_dispatch_checks_the_same_device_with_the_accepted_image_adapter(tmp_path, monkeypatch):
    from functools import partial
    from pathlib import Path
    import shutil
    import subprocess

    from oeis_learn.container_runtime import Engine
    from oeis_learn.pipeline_validation import progressive_round028_rehearsal as hardware
    from oeis_learn.pipeline_validation import progressive_round029 as command
    from oeis_learn.pipeline_validation import progressive_velocity_timing_host as timing
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as wave_host
    from oeis_learn.pipeline_validation.identity import file_hash
    from tests.unit.test_foundation_local import IMAGE, local

    reader = Path(__file__).resolve().parents[2]
    worker = tmp_path
    adapter = "src/oeis_learn/container_runtime.py"
    (worker / "scripts").mkdir(parents=True)
    shutil.copyfile(reader / "scripts/foundation_host.py", worker / "scripts/foundation_host.py")
    old = worker / adapter
    old.parent.mkdir(parents=True)
    old.write_text("from oeis_learn.container_runtime import Engine as Base\nclass Engine(Base):\n    pass\n")
    original = file_hash(old)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(worker), "-c", "user.name=Fixture",
                                        "-c", "user.email=fixture@example.invalid", *args], text=True).strip()

    git("init", "-q")
    git("add", adapter)
    git("commit", "-qm", "measured adapter")
    measured = git("rev-parse", "HEAD")
    monkeypatch.setitem(timing.INITIALIZATION_HOST_UPDATES, adapter, (original, file_hash(reader / adapter)))

    drm = tmp_path / "drm"
    node = tmp_path / "renderD128"
    node.touch()
    card = drm / node.name / "device"
    card.mkdir(parents=True)
    serial = card / "unique_id"
    serial.write_text("first-card")
    machine = tmp_path / "machine-id"
    machine.write_text("donor")
    paths = {Path("/sys/class/drm"): drm, Path("/etc/machine-id"): machine}
    monkeypatch.setattr(hardware, "Path", lambda p: paths.get(Path(p), Path(p)))
    monkeypatch.setattr(shutil, "which", lambda name: "/fixture/" + name)
    engine_info = {"host": {"memTotal": 32 << 30, "cpus": 8}, "version": {"Version": "fixture"}}
    monkeypatch.setattr(Engine, "info", lambda self: engine_info)
    monkeypatch.setattr(Engine, "image", lambda self, image: image)
    args = local.parser().parse_args(["--engine", "podman", "--render-node", str(node),
                                      "--free-disk-gib", "0", "image", "ensure"])
    revision = "b" * 40
    previous = local.Host(args, source_root=worker, workspace=tmp_path, revision="a" * 40)
    scope = hardware.physical_scope(previous, "hip", machine=True)
    accepted = seal(dict(candidate=measured, physical=scope, image=IMAGE,
                         capacity=[dict(device=tmp_path.stat().st_dev, required_bytes=0, required_inodes=0,
                                        reserved_bytes=0, reserved_inodes=0)]))
    wheel = tmp_path / "test.whl"
    wheel.touch()
    basis = seal(dict(accepted=accepted["identity"], wheel=dict(path=wheel.name), witnesses={}, capacity_owners={},
                      incumbent=None, startup_us=0, training_tail_us={}))
    request = seal(dict(role="train", method="00", target=1, gpu=True, data=digest({})))

    def supervise(factory):
        donor = wave_host.Donor(tmp_path, reader, tmp_path, accepted, basis, revision, args, factory)
        _, _, guard = donor.supervise(request, {}, [], None)
        return donor.host, guard

    current, guard = supervise(local.Host)
    with pytest.raises(ValueError, match="accepted hardware"):
        guard()
    # The workspace is the donor Git checkout. Its working adapter can change independently.
    old.write_text("raise AssertionError('read mutable adapter')\n")
    host, guard = supervise(partial(command.comparative_host, local.Host, accepted))
    assert type(host.engine) is not type(current.engine)
    assert host.policy["runtime"]["adapter_sha256"] == original
    guard()
    for path, changed in ((serial, "another-card"), (machine, "another-machine")):
        saved = path.read_text()
        path.write_text(changed)
        with pytest.raises(ValueError, match="accepted hardware"):
            guard()
        path.write_text(saved)
    for key, changed in (("engine_version", "another-version"), ("cpus", 1)):
        with monkeypatch.context() as drift:
            drift.setitem(host.policy["runtime"], key, changed)
            with pytest.raises(ValueError, match="accepted hardware"):
                guard()
    monkeypatch.setitem(timing.INITIALIZATION_HOST_UPDATES, adapter,
                        (digest("unqualified adapter"), file_hash(reader / adapter)))
    with pytest.raises(ValueError, match="accepted container adapter"):
        supervise(partial(command.comparative_host, local.Host, accepted))


def test_cpu_training_role_copies_only_verified_parent_and_resumes_full_optimizer(tmp_path, monkeypatch):
    from oeis_learn.fresh.bigint_diagnostics import model_snapshot
    from oeis_learn.generalization.progressive.models import construct
    from oeis_learn.pipeline_validation import progressive_velocity_checkpoint as cp
    from oeis_learn.pipeline_validation import progressive_velocity_wave as wave
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as host
    from oeis_learn.pipeline_validation import progressive_velocity_wave_role as role
    from oeis_learn.pipeline_validation.progressive_velocity_worker import disposable_batch
    from tests.integration.test_round029_resume import profile
    import shutil

    recipe = profile()
    batch = disposable_batch(recipe, 16)
    enc, dec, _ = construct(recipe, device="cpu")
    ordinary = dict(
        profile=recipe,
        initial_weights=model_snapshot(enc, dec),
        rows=batch["rows"],
        order=batch["order"],
    )
    learner = cp.package(ordinary, "04", 8, digest("training-origin"))
    targets = wave.targets(learner, [0, 1, 1000])
    cap = 2 * targets[1000]["useful_tokens"]
    base = dict(
        learner=learner["identity"],
        method="04",
        seed=recipe["model"]["seed"],
        registration=digest("scientific registration"),
        cap=cap,
        role="train",
    )
    previous = None
    for n in (0, 1, 1000):
        work = tmp_path / str(n)
        files = []
        if previous:
            old, saved = previous
            files = saved["files"]
            for f in files:
                dst = work / "inputs/parent" / f["path"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(old / f["path"], dst)
        request = dict(base, target=n, parent_files=files)
        if n == 1:
            request["qualify_restore"] = True
        producer = role.perform(work, request, dict(package=learner), device="cpu")
        if n == 1:
            assert producer["restore"]["written"] == producer["restore"]["reopened"]
            assert producer["cut"]["weights"] != learner["initial_weights"]
        checked = host.check_cut(work / "output", request, learner, producer, targets[n])
        # Allocating already verified files needs only their stable filesystem identity.
        from types import SimpleNamespace
        owner = SimpleNamespace(capacity_owners={"learner_04": {}}, retained={})
        with monkeypatch.context() as guard:
            guard.setattr(host, "next_files", lambda *_: pytest.fail("unfunded checkpoint content read"))
            host.Donor.credit_cut(owner, "04", work / "output", checked)
        assert owner.retained["learner_04"]
        cut = checked["cut"]
        assert cut["model"]["registration"] == base["registration"]
        assert cut["charged_tokens"] == targets[n]["useful_tokens"]
        assert cut["weights"] == producer["cut"]["weights"]
        previous = work / "output/learner", checked
        if n == 1:
            interrupted = tmp_path / "recovery/attempt-0000"
            shutil.copytree(previous[0], interrupted / "learner")
            first = cut
    # The next update was issued, but its tensors never became a saved cut.
    from oeis_learn.generalization.progressive.budgets import BudgetJournal, KEYS
    from oeis_learn.generalization.progressive.contracts import atomic_write

    recovery_target = first["useful_tokens"] + 1
    crossing = wave.targets(learner, [recovery_target])[recovery_target]
    charge = crossing["last_update_tokens"]
    journal = BudgetJournal(
        interrupted / "learner/accounting",
        digest([learner["identity"], cap]),
        dict(dict.fromkeys(KEYS, 0), tokens=cap),
    )
    journal.reserve(
        "learner",
        "update",
        first["updates"],
        dict(dict.fromkeys(KEYS, 0), tokens=charge),
        boot="fixture",
        monotonic_us=1,
    )
    atomic_write(interrupted / "cleanup.json", dict(acknowledged=True, within_bound=True))
    retry = interrupted.parent / "attempt-0001"
    retry.mkdir()
    req = seal(dict(base, target=recovery_target, parent_files=[]))
    mounts = host.restart_mounts(retry, req, [], readonly=False)
    assert mounts == host.restart_mounts(retry, req, [], readonly=True)
    staged = tmp_path / "staged-recovery"
    for src, mount in mounts:
        path = staged / mount.removeprefix("/work/")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, path)
    produced = role.perform(staged, req, dict(package=learner), device="cpu")
    recovered = host.check_cut(staged / "output", req, learner, produced, crossing)["cut"]
    assert recovered["discarded_tokens"] == charge
    assert recovered["charged_tokens"] == recovered["useful_tokens"] + charge
    ref = previous[0] / "checkpoint" / checked["weight"]["path"]
    with ref.open("ab") as f:
        f.write(b"bad")
    with pytest.raises(ValueError):
        host.check_cut(work / "output", request, learner, producer, targets[1000])


def test_selected_control_role_cannot_read_truth_until_choices_are_sealed(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from pathlib import Path
    import shutil
    from oeis_learn.experiments import source_snapshot as provenance
    from oeis_learn.fresh.bigint_config import resolve
    from oeis_learn.generalization.progressive.contracts import atomic_write, load, reference, read_bound_record
    from oeis_learn.generalization.progressive.graph import velocity_look
    from oeis_learn.generalization.progressive.velocity_metrics import measured_look
    from oeis_learn.pipeline_validation.progressive_velocity_wave_role import perform
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as host
    from oeis_learn.pipeline_validation import progressive_evaluation as evaluation
    from oeis_learn.pipeline_validation import progressive_velocity_wave_role as role
    from oeis_learn.pipeline_validation.identity import file_hash
    from oeis_learn.synthesis import client as synthesis
    from oeis_learn.pipeline_validation.progressive_evaluation import velocity_probe
    from tests.integration.test_round029_isolated_control_prices import SelectedClient, panel

    members, prompts, truth = panel()
    look = velocity_look(
        registration=digest("fixture"),
        method="polynomial",
        seed=29,
        look=4_000_000,
        profile="full",
        development=members,
        retention=[],
    )
    search = tmp_path / "visible"
    (search / "output").mkdir(parents=True)
    view, visible, handles = host.visible_inputs(look, prompts, b"case-secret", "true")
    req = dict(role="search", model=None, weight=None, look=view, seed=29, seconds=120)
    data = dict(prompts=visible, recipe=resolve({"version": "bigint-bootstrap/v1"}))
    client = SelectedClient()
    with pytest.raises(ValueError, match="projection"):
        perform(search, req, dict(data, truth=truth), device="cpu", client=client)
    with pytest.raises(ValueError, match="projection"):
        perform(search, dict(req, look=look), data, device="cpu", client=client)
    code = Path(role.__file__).resolve()
    source = digest(provenance.source_snapshot())
    image, wheel = digest("fixture image"), digest("fixture wheel")
    monkeypatch.setenv("OEIS_QUALIFICATION_IMAGE", image)
    monkeypatch.setenv("OEIS_QUALIFICATION_ENGINE", "podman")
    monkeypatch.setattr(synthesis, "SynthesisClient", lambda _: nullcontext(client))

    def installed(work, request, data):
        inputs = work / "inputs"
        inputs.mkdir(exist_ok=True)
        adapter = Path(shutil.copyfile(evaluation.__file__, inputs / "evaluation.py"))
        controls = Path(shutil.copyfile(code.with_name("progressive_velocity_controls.py"), inputs / "controls.py"))
        request = seal(dict(request, version="round029-comparative-wave/v1", gpu=False,
                            data=digest(data), source=source, image=image, wheel=wheel,
                            driver=digest([file_hash(code), file_hash(adapter), file_hash(controls)])))
        atomic_write(inputs / "data.json", data)
        atomic_write(inputs / "request.json", request)
        role.installed(work, inputs / "worker.whl", wheel, source, code.parents[2])
        result = load(work / "output/producer.json")
        assert result == seal(result) and result["request"] == request["identity"]
        return result

    generated = installed(search, req, data)
    score = tmp_path / "scorer"
    dest = score / "inputs/candidates.json"
    dest.parent.mkdir(parents=True)
    shutil.copyfile(search / "output" / generated["artifact"]["path"], dest)
    score_req = dict(
        role="score", probe=generated["probe"], candidates=reference(score, dest), seconds=120
    )
    opaque_truth = [dict(row, id=handles[row["id"]]) for row in truth]
    scored = installed(score, score_req, dict(truth=opaque_truth))
    result = read_bound_record(score / "output", scored["artifact"], version="discovery-scoring/v1")
    private = velocity_probe(look, prompts, mode="true", inference_seed=29)
    measured = measured_look(private, host.joined_scores(result, generated["probe"], private, handles))
    assert result["candidates"] == generated["artifact"]["sha256"]
    assert len(measured["scores"]["outcomes"]) == len(members)


def test_comparative_capacity_credits_only_registered_checkpoint_files(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as host
    f = tmp_path / "stale.log"
    f.write_bytes(b"x" * 8192)
    device = tmp_path.stat().st_dev
    row = dict(device=device, required_bytes=12288, required_inodes=3,
               reserved_bytes=4096, reserved_inodes=1)
    accepted = dict(capacity=[row])
    fs = SimpleNamespace(f_frsize=4096, f_bavail=1, f_favail=1)
    monkeypatch.setattr(host.os, "statvfs", lambda p: fs)
    with pytest.raises(host.InsufficientAuthority, match=r"deficit.*12288"):
        host.capacity(tmp_path, accepted, 4096)
    stable = tmp_path / "verified-weights"
    stable.write_bytes(b"w" * 8192)
    limits = {"learner_00": dict(bytes=8192, inodes=1)}
    retained = {"learner_00": {stable: stable.stat()}}
    fs.f_bavail = 2
    with pytest.raises(host.InsufficientAuthority, match="inodes"):
        host.capacity(tmp_path, accepted, 4096, limits, retained)
    fs.f_favail = 3
    host.capacity(tmp_path, accepted, 4096, limits, retained)
    prefix = {str(device): dict(bytes=4096, inodes=2)}
    host.capacity(tmp_path, accepted, 4096, owner="next ordinary cut", pending=prefix)
    fs.f_favail = 2
    with pytest.raises(host.InsufficientAuthority, match="next ordinary cut.*deficit 1 inodes"):
        host.capacity(tmp_path, accepted, 4096, owner="next ordinary cut", pending=prefix)
    fs.f_bavail = 1
    with pytest.raises(host.InsufficientAuthority, match="next ordinary cut.*deficit 4096 bytes"):
        host.capacity(tmp_path, accepted, 4096, owner="next ordinary cut", pending=prefix)
    host.capacity(tmp_path, accepted, 4096, owner="independent scorer",
                  pending={str(device): dict(bytes=0, inodes=1)})
    fs.f_bavail, fs.f_favail = 2, 3
    stable.unlink()
    with pytest.raises(host.InsufficientAuthority, match="bytes"):
        host.capacity(tmp_path, accepted, 4096, limits, retained)


@pytest.mark.parametrize("method,target", [("00", 0), ("D", 4_000_000), ("polynomial", 4_000_000)])
def test_search_mounts_before_inference(tmp_path, monkeypatch, method, target):
    from pathlib import Path
    from oeis_learn.generalization.progressive.contracts import load
    from oeis_learn.generalization.progressive.graph import velocity_look
    from oeis_learn.pipeline_validation import progressive_velocity_wave as wave
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as host

    family = "scoring-family-canary"
    case = "private-case-with-oeis-metadata"
    look = velocity_look(
        registration=digest("study"), method=method, seed=29, look=target,
        profile="full" if target else "common",
        development=[dict(task=case, group=family, stratum="oeis")],
        retention=[dict(task="retention-canary", group=family + "-2", stratum="retention")],
    )
    prompts = [dict(id=r["task"], indices=list(map(str, range(20))), values=["3"] * 20)
               for r in look["members"]]
    view, visible, _ = host.visible_inputs(look, prompts, b"secret", "true")
    source = Path(__file__).resolve().parents[2]
    donor = object.__new__(host.Donor)
    donor.area, donor.source, donor.readonly, donor.host = tmp_path, source, False, None
    donor.role, donor.evaluator = source / wave.DRIVER, source / wave.EVALUATOR
    donor.wheel = tmp_path / "worker.whl"
    donor.wheel.write_bytes(b"frozen wheel")
    donor.accepted = dict(image=digest("image"))
    data = dict(prompts=visible, recipe={})
    request = seal(dict(role="search", look=view, method=method, gpu=method != "polynomial",
                        data=digest(data), wheel=digest("wheel"), source=digest("source")))
    extra = []
    if method == "D":
        weight = tmp_path / "weights.pt"
        weight.write_bytes(b"registered tensors")
        extra.append((weight, "/work/inputs/model.pt"))

    def inspect(*args, readonly_inputs, **kwargs):
        mounts = {dst: src for src, dst in readonly_inputs}
        assert set(mounts) == {"/work/inputs/" + name for name in
                               ("role.py", "evaluation.py", "controls.py", "worker.whl", "data.json", "request.json")} | {
                                   dst for _, dst in extra}
        for path in mounts.values():
            raw = path.read_bytes()
            assert all(token.encode() not in raw for token in (family, case, "retention-canary"))
        live = load(mounts["/work/inputs/request.json"])["look"]
        assert set(live["members"]) == {p["id"] for p in visible}
        assert not any(k in str(live) for k in ("stratum", "retention", "group"))
        raise RuntimeError("mount inspection complete")

    monkeypatch.setattr(host, "stage", inspect)
    execute, _, _ = donor.supervise(request, data, extra, None)
    with pytest.raises(RuntimeError, match="mount inspection complete"):
        execute(tmp_path / "attempt-0000", 122_000_000)



def test_search_retry_reuses_sealed_choice_and_preserves_interrupted_opportunity(tmp_path):
    import shutil
    from oeis_learn.generalization.progressive.contracts import atomic_write, load
    from oeis_learn.generalization.progressive.graph import velocity_look
    from oeis_learn.fresh.bigint_config import resolve
    from oeis_learn.pipeline_validation import progressive_velocity_wave_host as host
    from oeis_learn.pipeline_validation import progressive_velocity_wave_role as role
    from tests.integration.test_round029_isolated_control_prices import panel, SelectedClient

    members, prompts, _ = panel()
    members, prompts = members[:3], prompts[:3]
    for n, prompt in enumerate(prompts):
        prompt["values"] = [str(i+n+1) for i in range(20)]
    look = velocity_look(registration=digest("resume"), method="polynomial", seed=29, look=4_000_000,
                         profile="full", development=members, retention=[])
    view, visible, _ = host.visible_inputs(look, prompts, b"secret", "true")
    request = seal(dict(role="search", look=view, model=None, weight=None, seed=29, seconds=120))
    data = dict(prompts=visible, recipe=resolve({"version":"bigint-bootstrap/v1"}))
    calls = []
    class Client(SelectedClient):
        def fit(self, source, visible, **options):
            calls.append((visible.sha256, options["seed"]))
            if len(calls) == 2:
                raise RuntimeError("lost during the second fit")
            return super().fit(source, visible, **options)
    client = Client()
    first = tmp_path / "first"
    (first / "output").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="second fit"):
        role.perform(first, request, data, device="cpu", client=client)
    prior = tmp_path / "attempt-0000"
    shutil.copytree(first / "output", prior)
    atomic_write(prior / "cleanup.json", dict(acknowledged=True, within_bound=True))
    retry = tmp_path / "attempt-0001"
    inputs = host.restart_mounts(retry, request, [], readonly=False)
    assert inputs == host.restart_mounts(retry, request, [], readonly=True)
    (retry / "inputs").mkdir(parents=True)
    shutil.copyfile(inputs[0][0], retry / "inputs/search-restart.json")
    (retry / "output").mkdir()
    output = role.perform(retry, request, data, device="cpu", client=client)
    records = load(retry / "output" / output["artifact"]["path"])["records"]
    assert len(calls) == len(set(calls)) == 3
    assert sum(v["selections"]["equal_budget"] is not None for v in records.values()) == 2
    missing, = [v for v in records.values() if v["selections"]["equal_budget"] is None]
    assert missing["arm_evidence"]["equal_budget"]["reason"] == "interrupted_remaining_time_unknown"
    assert len(missing["costs"]["issued"]) == 1
