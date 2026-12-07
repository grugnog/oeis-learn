import json
import shutil

import pytest


def test_live_masks_match_typed_prefixes_and_validate_destination():
    from assessment.replay_sampler import grammar_check
    from oeis_learn import _native

    grammar_check()
    batch = _native.GrammarBatch([4])
    width = len(_native.vocabulary())
    for bad in (bytearray(width - 1), bytearray(width + 1), memoryview(bytearray(2 * width))[::2]):
        with pytest.raises(ValueError, match="live row"):
            batch.fill_live_masks(bad)
    with pytest.raises(BufferError):
        batch.fill_live_masks(bytes(width))
    for token in json.loads(_native.tokens("(program (return $index))")):
        batch.step([token])
    batch.fill_live_masks(bytearray())
    assert batch.masks()[0][0]


def test_fixed_cpu_inputs_from_a_bundle_and_real_resume(catalog, tmp_path):
    from assessment.replay_sampler import prepare, replay
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({f"A{i:06d}": [(n, i + n) for n in range(6)] for i in range(1, 257)})
    source, work = tmp_path / "source", tmp_path / "inputs"
    with Run(root, source, "cpu", seed=42, fast_workers=1, solver_workers=1, check_workers=1):
        pass
    status = saved_status(source)
    db = work / "db"
    db.mkdir(parents=True)
    shutil.copyfile(source / "archive.sqlite", db / "archive.sqlite")
    bundles = tmp_path / "bundles"
    bundles.mkdir()
    generation, = source.glob("generation-*.pt")
    (bundles / generation.name).hardlink_to(generation)
    receipt = prepare(work, bundles, root, status["checkpoint_digest"], ["cpu"])
    assert receipt["publication"]["model_version"] == status["model_version"]
    checked = replay(work, root, "cpu", verify=True, candidate=True)
    assert len(checked["resume"]["buffered"]) == 56 and len(checked["resume"]["fresh"]) == 64
    assert any(case["kind"] == "tail" and 1 in case["live_rows_by_step"] for case in checked["cases"])
    assert checked == replay(work, root, "cpu", verify=True)
    timed = replay(work, root, "cpu", verify=False)
    for observed, expected in zip(timed["cases"], checked["cases"], strict=True):
        assert observed["wall_ns"] > 0 and observed["thread_cpu_ns"] > 0
        assert (observed["tokens"], observed["steps"]) == (expected["tokens"], expected["steps"])

    # A valid older compact file can still be placed under the new generation's name.
    shutil.copyfile(work / "model.pt", bundles / "model-00000002.pt")
    with Run(root, source, "cpu", seed=42, fast_workers=1, solver_workers=1, check_workers=1):
        pass
    shutil.copyfile(source / "archive.sqlite", db / "archive.sqlite")
    with pytest.raises(ValueError, match="different starting publication"):
        prepare(work, bundles, root, saved_status(source)["checkpoint_digest"], ["cpu"])
