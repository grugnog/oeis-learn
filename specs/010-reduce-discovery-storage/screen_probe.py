"""Compare a bounded persistent visible-result cache to shared execution on private CPU copies."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import process_time_ns

from fixtures.catalog import fixture_catalog
from oeis_learn import _native, matching
from oeis_learn.tested import TestedStore, encode


def replay(root, mapping, snapshot, receipt, persistent, assignment):
    # The full visible proof is required on a hit. A bare list would lose
    # the answers needed to compare a different original program.
    executable = _native.frozen_package(SOURCE, [assignment])
    origins = ["A000001"]
    key = [snapshot, receipt, len(origins), origins, "ordinary/v1", 1, matching.SPLIT,
           sha256(bytes(_native.binding_identity(SOURCE, [assignment], executable,
                                                _native.guest_bytes()))).hexdigest()]
    with matching.open_ranges(mapping, receipt) as path:
        index = _native.CatalogIndex(path, receipt["digest"])
    pages = _native.ExecutionPages(str(root / "answers.sqlite"))
    with closing(TestedStore(root / "cache.sqlite", durable_bytes=8 << 20)) as cache:
        timings, results, calls = [], [], []
        for _ in range(9):
            start = process_time_ns()
            saved = cache.get("screen", key) if persistent else None
            count = 0
            if saved is None:
                work = index.start(SOURCE, [assignment], executable, origins)
                work.share(pages, "probe")
                report = json.loads(work.advance(100))
                count = report.pop("new_calls")
                report.pop("calls")
                report.pop("reused_set")
                assert report["complete"] and report["unresolved"] == 0
                hits = report.pop("survivors")
                report["pages"] = [hits[i:i + 64] for i in range(0, len(hits), 64)]
                saved = cache.put("screen", key, report) if persistent else report
            timings.append(process_time_ns() - start)
            results.append(sha256(encode(saved)).hexdigest())
            calls.append(count)
        assert len(set(results)) == 1
        used, = cache.db.execute("SELECT bytes FROM cache_size").fetchone()
        return dict(first=timings[0], warm=timings[1:], guests=calls, bytes=used, work=results[0])


SOURCE = "(program (return (add $index (param.get p0))))"


def main(directory):
    directory.mkdir(mode=0o700)
    with TemporaryDirectory(dir=directory) as scratch, (directory / "observations.jsonl").open("x") as out:
        folder = Path(scratch)
        root = fixture_catalog(folder)({f"A{n+1:06d}": [(i, i + int(n == 0)) for i in range(30)]
                                        for n in range(257)})
        mapping = folder / "index"
        snapshot = matching.project_catalog(root, mapping)
        receipt = matching.build_ranges(mapping, snapshot)
        for pair in range(12):
            for assignment in ("0", "1", "2"):
                work = set()
                for add_cache in (bool(pair % 2), not pair % 2):
                    with TemporaryDirectory(dir=scratch) as copy:
                        for attempt in range(2):
                            result = replay(Path(copy), mapping, snapshot, receipt, add_cache, assignment)
                            work.add(result["work"])
                            print(json.dumps(dict(pair=pair, persistent=add_cache, restart=attempt,
                                                  assignment=assignment, **result)), file=out)
                if len(work) != 1:
                    raise ValueError("different visible answers, order or origin scores")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
