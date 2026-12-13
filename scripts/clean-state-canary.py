"""Train, save and reopen one disposable HIP copy of a completed conversion."""

import json
import os
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from oeis_learn.clean_state import lock, write_json
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status


def main():
    catalog = Path("/catalog")
    directory = Path("/clean")
    active = directory / "oeis-state"
    receipt = json.loads((active / "conversion.receipt.json").read_text())
    manifest = Path("/canary.json")
    checks = json.loads(manifest.read_text()) if manifest.is_file() else {}
    for key, value in checks.get("receipt", {}).items():
        if receipt.get(key) != value:
            raise ValueError(f"conversion receipt differs for {key}")
    original = receipt.get("original_publication")
    if "original_generation" in checks and (original or {}).get("generation") != checks["original_generation"]:
        raise ValueError("unexpected original generation")
    entries = checks.get("entries", {})
    for entry, expected in entries.items():
        audited = receipt["by_entry"][entry]
        if any(audited[key] != value for key, value in expected["inventory"].items()):
            raise ValueError(f"inconsistent original inventory for {entry}")
    workers = checks.get("workers", {"fast_workers": 2, "solver_workers": 16, "check_workers": 12})

    with tempfile.TemporaryDirectory(prefix="canary-", dir=directory) as work:
        state = Path(work) / "oeis-state"
        os.environ["OEIS_HISTORY_DIR"] = str(Path(work) / "new-history")
        os.environ["OEIS_CONVERSION_HISTORY"] = str(directory / "history")
        with lock(active / "writer.lock", shared=True):
            before = saved_status(active)
            if before["save_generation"] != 1 or before["checkpoint_digest"] != receipt["checkpoint_digest"]:
                raise ValueError("the clean baseline already advanced")
            subprocess.run(["cp", "-a", "--reflink=auto", str(active), str(state)], check=True)
        with closing(Run(catalog, state, "hip", **workers)) as run:
            probe = next(iter(run.archive.entry_ids), None)
            run.update_learner(8)
            run.save()
        with closing(Run(catalog, state, "hip", **workers)) as resumed:
            if resumed.archive.generation != before["save_generation"] + 1 or resumed.writer.version != before["model_version"] + 1:
                raise ValueError("checkpoint did not resume the trained writer")
        rows = {}
        if probe is not None:
            for snapshot in (state, directory / "history" / "qualified"):
                evidence = replay(catalog, snapshot, probe)
                if not any(row["outcome"] == "pass" and not row.get("replay_changed") for row in evidence):
                    raise ValueError(f"eligible program failed to replay for {probe} in {snapshot}")
        for entry, expected in entries.items():
            actual = replay(catalog, state, entry)
            if not actual or any(r["outcome"] != expected["clean_outcome"] or r.get("replay_changed") for r in actual):
                raise ValueError(f"clean replay disagrees for {entry}")
            original_rows = replay(catalog, directory / "history" / "original", entry, generation=original["generation"])
            if len(original_rows) != expected["inventory"]["original_rows"] or any(r["outcome"] != expected["original_outcome"] for r in original_rows):
                raise ValueError(f"archived replay disagrees for {entry}")
            rows[entry] = dict(clean_rows=len(actual), original_rows=len(original_rows))
        after = saved_status(state)
        result = dict(status="passed", baseline=receipt["checkpoint_digest"], trained=after["checkpoint_digest"],
                      model_version=after["model_version"], replay=rows, image=os.environ["OEIS_IMAGE_DIGEST"],
                      revision=os.environ["OEIS_CODE_REVISION"])
        write_json(directory / "canary.receipt.json", result)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
