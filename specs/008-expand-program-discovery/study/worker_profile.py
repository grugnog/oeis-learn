"""Check HIP worker overlap from a stopped compact model on a fresh private catalog projection."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory


def seed(state, catalog, output):
    """Run with the installed learner. The original state and catalog are read-only."""
    import torch
    from oeis_learn.archive_reader import latest, open_reader
    from oeis_learn.run import Run
    from oeis_learn.state import validate_model_publication

    torch.set_num_threads(1)
    with closing(open_reader(state, immutable=True)) as db:
        head = latest(db)
        if not head:
            raise ValueError("No completed model publication")
        generation, raw = head
        path = state / f"model-{generation:08d}.pt"
        if path.is_symlink() or not path.is_file():
            raise ValueError("Expected the compact model from the latest completed publication")
        model = torch.load(path, weights_only=True, map_location="cpu")
        published = validate_model_publication(db, model)
        if published["generation"] != generation:
            raise ValueError("Wrong model generation")
    info = json.loads(raw)
    receipt = dict(publication=published, weights=info["compact_weights_sha256"],
                   writer=info.get("model_writer", {}).get("used"),
                   variant=info.get("model_writer", {}).get("variant"))
    frozen = output / "frozen"
    if frozen.exists():
        if json.loads((frozen / "model.json").read_bytes()) != receipt:
            raise ValueError("Source model changed. Use a new output directory.")
        return
    print(f"Preparing private seed from generation {generation}, model {published['model_version']}", flush=True)
    with TemporaryDirectory(dir=output) as temp:
        build = Path(temp) / "seed"
        build.mkdir(mode=0o700)
        with closing(Run(catalog, build / "state", "cpu", current=True, maintenance="off", seed=8,
                         fast_workers=1, solver_workers=1, check_workers=1)) as session:
            if session.reader.revision != published["catalog_revision"]:
                raise ValueError("Source model and catalog have different revisions")
            session.learner.load_compact(model)
            session.save()
        (build / "model.json").write_text(json.dumps(receipt))
        build.rename(frozen)


def preparation(image, state, catalog, root):
    script = Path(__file__).resolve()
    if not image:
        return [sys.executable, str(script), "seed", str(state), str(catalog), str(root)]
    cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--userns=keep-id", "--network=none"]
    for path, target in ((state, "/source"), (catalog, "/catalog"), (script, "/prepare.py"), (root, "/private")):
        if any(c in str(path) for c in ",\r\n"):
            raise ValueError("Unsupported mount path")
        cmd += ["--mount", f"type=bind,src={path},dst={target}" + ("" if target == "/private" else ",readonly")]
    return [*cmd, "--entrypoint", "python3", image, "/prepare.py", "seed", "/source", "/catalog", "/private"]


def main():
    repo = Path(__file__).resolve().parents[3]
    profiler = repo / "scripts/profile-hip.py"
    harness = runpy.run_path(str(profiler))
    import profile_capture as capture

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(os.getenv("OEIS_RUN", Path.home() / "oeis-state")))
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--output", type=Path, default=Path.home() / "oeis-worker-profile")
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    parser.add_argument("--warmup-seconds", type=int, default=75)
    parser.add_argument("--system-seconds", type=int, default=90)
    args = parser.parse_args()
    if args.system_seconds <= 0 or args.warmup_seconds < 0:
        parser.error("expected positive measurement and nonnegative warmup")
    state, root = args.state.expanduser().absolute(), args.output.expanduser().absolute()
    default, _ = harness["source_files"](state)
    catalog = (args.catalog or default).expanduser().absolute()
    if (state / "launch.json").exists() and catalog.resolve() != default.resolve():
        raise ValueError("Managed catalog differs from requested catalog")
    revision = harness["output"]("git", "-C", repo, "rev-parse", "HEAD")
    identity = dict(kind="worker-overlap", revision=revision, device=args.device,
                    harness=capture.file_digest(Path(__file__)), source=str(state), catalog=str(catalog))
    with capture.locked(state, catalog, root):
        marker = root / "manifest.json"
        saved = json.loads(marker.read_bytes()) if marker.is_file() else None
        if saved is not None and saved.get("identity") != identity:
            raise ValueError("Different source or build. Use a new output directory.")
        if saved is None:
            capture.write(marker, dict(identity=identity))
        image = None
        if args.device == "hip":
            if saved and saved.get("image"):
                os.environ["OEIS_HIP_IMAGE"] = saved["image"]
            image = harness["image_id"](revision)
            os.environ["OEIS_HIP_IMAGE"] = image
            capture.write(marker, dict(identity=identity, image=image))
        harness["note"]("Verifying the stopped compact model and private seed")
        subprocess.run(preparation(image, state, catalog, root), check=True)
    receipt = json.loads((root / "frozen/model.json").read_bytes())
    if args.device == "hip" and receipt["writer"] == "device" and not os.getenv("OEIS_WRITER_BACKEND"):
        os.environ["OEIS_WRITER_BACKEND"] = "device"
        if receipt["variant"]:
            os.environ.setdefault("OEIS_WRITER_VARIANT", receipt["variant"])
    for lane in harness["FIXED_WORKERS"]:
        os.environ.pop(f"OEIS_{lane.upper()}_WORKERS", None)
    os.environ["OEIS_AUTO_WORKERS"] = "1"
    os.environ["OEIS_MAINTENANCE"] = "off"
    os.environ["OEIS_COMPARE_REWRITES"] = "0"
    harness["note"]("Checking automatic worker sizing with a fresh history and optimizer")
    command = [sys.executable, str(profiler), "--device", args.device, "--mode", "system",
               "--state", str(root / "frozen/state"), "--catalog", str(catalog), "--output", str(root / "profile"),
               "--warmup-seconds", str(args.warmup_seconds), "--system-seconds", str(args.system_seconds)]
    os.execv(sys.executable, command)


if __name__ == "__main__":
    if sys.argv[1:2] == ["seed"]:
        seed(*map(Path, sys.argv[2:]))
    else:
        main()
