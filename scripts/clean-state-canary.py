"""Train, save and reopen one disposable HIP copy of the generation-105 conversion."""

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
    expected = {"original_rows": 3154898, "eligible_representatives": 617985, "comparison_retries": 11687}
    if any(receipt[k] != v for k, v in expected.items()) or receipt["original_publication"]["generation"] != 105:
        raise ValueError("conversion totals or original publication disagree with the generation-105 handoff")
    if receipt["dispositions"] != {"representative": 617983, "alias": 698392, "partial": 1826722, "original_fallback": 11801}:
        raise ValueError("source dispositions differ from the validated handoff")
    entries = {"A055642": 406, "A004925": 19}
    for entry, count in entries.items():
        audited = receipt["by_entry"][entry]
        if (audited["original_rows"], audited["eligible_representatives"], audited["stop_reasons"]) != (count, 0, {"mismatch": count}):
            raise ValueError(f"inconsistent original inventory for {entry}")

    with tempfile.TemporaryDirectory(prefix="canary-", dir=directory) as work:
        state = Path(work) / "oeis-state"
        os.environ["OEIS_HISTORY_DIR"] = str(Path(work) / "new-history")
        os.environ["OEIS_CONVERSION_HISTORY"] = str(directory / "history")
        with lock(active / "writer.lock", shared=True):
            before = saved_status(active)
            if before["save_generation"] != 1 or before["checkpoint_digest"] != receipt["checkpoint_digest"]:
                raise ValueError("the clean baseline already advanced")
            subprocess.run(["cp", "-a", "--reflink=auto", str(active), str(state)], check=True)
        with closing(Run(catalog, state, "hip", fast_workers=2, solver_workers=8, check_workers=4)) as run:
            run.update_learner(8)
            run.save()
        with closing(Run(catalog, state, "hip", fast_workers=2, solver_workers=8, check_workers=4)) as resumed:
            if resumed.archive.generation != 2 or resumed.writer.version != before["model_version"] + 1:
                raise ValueError("checkpoint did not resume the trained writer")
        rows = {}
        for entry in entries:
            actual = replay(catalog, state, entry)
            if not actual or any(r["outcome"] != "mismatch" or r.get("replay_changed") for r in actual):
                raise ValueError(f"clean replay disagrees for {entry}")
            original = replay(catalog, directory / "history" / "original", entry, generation=105)
            if len(original) != entries[entry] or any(r["outcome"] != "pass" for r in original):
                raise ValueError(f"archived replay disagrees for {entry}")
            rows[entry] = dict(clean_mismatches=len(actual), historical_passes=len(original))
        after = saved_status(state)
        result = dict(status="passed", baseline=receipt["checkpoint_digest"], trained=after["checkpoint_digest"],
                      model_version=after["model_version"], replay=rows, image=os.environ["OEIS_IMAGE_DIGEST"],
                      revision=os.environ["OEIS_CODE_REVISION"])
        write_json(directory / "canary.receipt.json", result)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
