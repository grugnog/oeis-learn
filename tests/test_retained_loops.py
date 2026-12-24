"""Ordered loop state and verified receipts in format-6 checkpoints."""

from contextlib import closing
from random import Random

import pytest

from oeis_learn import _native, qualification
from oeis_learn.state import Archive
from oeis_learn.timing import CoordinatorTiming


def winner(entry, tag, matched=32):
    indices = list(map(str, range(matched)))
    q = dict(policy=qualification.POLICY, entry=entry, revision="rev", matched=matched,
             executed=matched, checked_indices=indices, held_out=matched - 1,
             band=qualification.band_for(matched), eligible=True, source_id="sha256:abc",
             source_end=True, stop_reason="source_end", first_failure=None)
    return dict(entry=entry, revision="rev", structure=f"(loop {tag})", prompt=[["0", "0"]],
                assignment=[], qualification=q, target=[tag], guest=b"guest",
                executable=dict(rules={}, wasm=b"code", literals=[]))


def test_ordered_slots_and_replacement(tmp_path):
    first, second = "A000003", "A000001"

    with closing(Archive(tmp_path, "rev")) as archive:
        assert archive.capture_loops(set()) is None
        # A non-loop entry can precede an entry that already has live loops.
        archive.accept(dict(winner(first, 0), structure="other"))
        archive.accept(winner(second, 0))
        for n in range(5):
            archive.accept(winner(first, n))
        seen = []

        def request(entry, src):
            seen.append((entry, src))
            if len(seen) == 1:
                return False
            if len(seen) in (2, 3):
                archive.record_stateful(entry, src, archive.representatives[entry, src][-1])
            return True

        archive.request_stateful = request
        rng = Random(9)
        draws = [list(archive.sample_examples(rng, 2)) for _ in range(5)]
        old = archive.representatives[first, "(loop 0)"][-1]
        probe = archive.representatives[first, "(loop 3)"][-1]
        before = archive.capture_loops({probe})
        assert archive.restore_loops(before) == [(first, "(loop 3)")]
        archive.accept(winner(first, 0, 33))
        archive.record_stateful(first, "(loop 0)", old)
        with pytest.raises(ValueError, match="winner"):
            archive.restore_loops(before)
        after = archive.capture_loops({probe})
        assert before["records"][0][2] != after["records"][0][2]
        assert after["records"][0][4:6] == [None, 1]
        pool = archive.loop_pools[first]
        assert isinstance(pool, _native.LoopPool)
        assert [archive.training_rows[first][i] for i in pool] == [archive.examples[first]["(loop 1)"]]
        assert pool.next_probe == "(loop 4)"
        draws.extend(list(archive.sample_examples(rng, 2)) for _ in range(30))
        # Fixed draws from the format-6 writer, including replacement of
        # (loop 0) and its change in reserved evidence.
        sampled = [row for draw in draws for entry, row in draw if entry == first]
        assert [row[1][0] for row in sampled] == [
            0, 3, 3, 4, 0, 3, 1, 0, 0, 2, 1, 1, 1, 2, 1, 3, 4, 4,
            3, 4, 0, 3, 1, 1, 0, 3, 4, 0, 1, 1, 0, 1, 1, 1, 3,
        ]
        assert [i for i, row in enumerate(sampled) if row[2] == 32] == [7, 20, 27, 30]
        assert seen == [(first, f"(loop {tag})") for tag in (0, 0, 1, 2, 3, 4, 0)]
        assert rng.getrandbits(64) == 2175442999027976191
        rows = archive.capture_loops({probe})["records"]
        assert [row[:2] for row in rows] == [[first, f"(loop {n})"] for n in range(5)] + [[second, "(loop 0)"]]
        assert [row[4:] for row in rows] == [
            [None, None, False], [0, None, False], [None, None, False],
            [None, None, True], [None, None, False], [None, 0, False],
        ]


def test_warm_receipts_recheck_exact_audits_and_interrupt(tmp_path, monkeypatch):
    with closing(Archive(tmp_path, "rev")) as archive:
        for tag in range(2):
            archive.accept(winner("A000001", tag))
        saved = archive.capture_loops(set())
        identity = saved["records"][1][2]
        archive.staging.execute("UPDATE audits SET wasm=x'00' WHERE id=?", (identity,))
        with pytest.raises(ValueError, match="digest"):
            archive.capture_loops(set())
        archive.staging.execute("UPDATE audits SET wasm=? WHERE id=?", (b"code", identity))
        archive.db.execute("INSERT INTO generations(id,format,counts) VALUES(1,1,'{}')")
        archive.db.execute("CREATE TABLE proposal_templates(period,digest,generation)")
        archive.insert_pending(1)
        archive.clear_pending()
        archive.generation = 1
        assert archive.capture_loops(set()) == saved
        read = qualification.read_record

        def interrupt(audit, *args, **kwargs):
            if audit.id == identity:
                raise KeyboardInterrupt
            return read(audit, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(qualification, "read_record", interrupt)
            assert archive.capture_loops(set()) == saved
            interrupted = dict(saved, records=[row.copy() for row in saved["records"]])
            interrupted["records"][0][4:6] = [0, None]
            with pytest.raises(KeyboardInterrupt):
                archive.restore_loops(interrupted)
        assert archive.capture_loops(set()) == saved
        archive.db.execute("UPDATE clean_events SET extra=json_set(extra, '$.attempt', 7) WHERE id=?", (identity,))
        with pytest.raises(ValueError, match="digest"):
            archive.capture_loops(set())
        archive.db.execute("DELETE FROM clean_events WHERE id=?", (identity,))
        with pytest.raises(ValueError, match="missing stateful"):
            archive.capture_loops(set())


def test_loop_payload_is_per_publication_and_does_not_change_saved_bytes(tmp_path):
    with closing(Archive(tmp_path, "rev")) as archive:
        archive.accept(winner("A000001", 1))
        original = archive.capture_loops(set())
        _, digest = archive.write_bundle(1, {"loop_pool": original})
        archive.restore_loops(original)
        assert not archive.timing.counters

        archive.timing = timing = CoordinatorTiming("summary")
        for generation in (2, 3):
            with timing.checkpoint(generation):
                loops = archive.capture_loops(set())
                _, measured = archive.write_bundle(generation, {"loop_pool": loops})
            assert measured == digest
        archive.restore_loops(loops)
        entry, source, identity, signature, *_ = original["records"][0]
        text_bytes = len((entry + source + identity + signature).encode())
        for receipt in timing.snapshot()["publications"]:
            assert receipt["loop_records"] == 1
            assert receipt["loop_text_bytes"] == text_bytes
        assert timing.counters["loop_records"] == 2
        assert timing.counters["loop_text_bytes"] == 2 * text_bytes
        assert timing.counters["recovery_loop_records"] == 1
        assert timing.counters["recovery_loop_text_bytes"] == text_bytes
