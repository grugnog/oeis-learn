"""T234 evidence checks inside the selected image. No retired roots are mounted."""
import hashlib
import json
import tempfile
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, nullcontext
from operator import itemgetter
from pathlib import Path

from assessment import collector
from oeis_learn import clean_state, compact, listing, maintenance, qualification, rewrite_failures
from oeis_learn.archive_reader import open_reader, publication
from oeis_learn.learning import compact_weights_digest
from oeis_learn.state import load_checkpoint


RESTORE = ("source/archive.sqlite", "source.history/lineage.sqlite")


def cold_files(cold, manifest, scratch):
    """Verify every chunk but write only the databases needed for the replay."""
    total = sum(map(len, manifest.values()))
    checked = 0
    started = last = time.monotonic()
    sizes = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, keys in manifest.items():
            target = scratch / name
            if name in RESTORE:
                target.parent.mkdir(exist_ok=True)
            with (target.open("xb") if name in RESTORE else nullcontext(None)) as output:
                pending = deque()
                source = iter(keys)
                size = 0
                for i in range(len(keys)):
                    while len(pending) < min(6, len(keys) - i):
                        pending.append(pool.submit(maintenance.cold_chunk, cold, next(source)))
                    data = pending.popleft().result()
                    if output:
                        output.write(data)
                    size += len(data)
                    checked += 1
                    now = time.monotonic()
                    if now-last >= 25 or checked == total:
                        remaining = (now-started) * (total-checked) / checked
                        print(f"History {checked:,}/{total:,} blocks, ETA {remaining/60:.1f} min", flush=True)
                        last = now
                sizes[name] = size
    return dict(blocks=checked, verified_bytes=sum(sizes.values()), files=sizes,
                restored_bytes=sum(sizes[name] for name in RESTORE))


def historical_replay(scratch, source, audit_id):
    """Replay a measured rejection with the archived guest, fuel and first differing index."""
    roots = [scratch / "source.history"]
    with ExitStack() as stack:
        db = stack.enter_context(closing(open_reader(scratch / "source", immutable=True)))
        if publication(db, source["generation"])[0] != source:
            raise ValueError("restored history belongs to another publication")
        readers = compact.history_readers(stack, roots, stopped=True)
        row = db.execute("SELECT * FROM qualification_audits WHERE id=?", (audit_id,)).fetchone()
        if not row:
            raise ValueError(f"missing historical audit {audit_id}")
        audit = qualification.AuditRow(*row)
        guests = {}
        case = rewrite_failures.read_failure(db, audit, source["catalog_revision"], roots, readers, guests)
        event, rewrite, replayable = case
        if not replayable or rewrite["disposition"] != "rejected":
            raise ValueError("expected a replayable historical rejection")
        target = scratch / "case.zip"
        with zipfile.ZipFile(target, "w") as archive:
            manifest = rewrite_failures.write_cases(archive, [case], guests)
            archive.writestr("manifest.json", rewrite_failures.encoded(manifest))
        result = rewrite_failures.replay_failures(target)
        if result["reproduced"] != 1 or result["mismatches"]:
            raise ValueError(f"historical first difference changed for {audit.id}")
        return dict(result, audit=audit.id, entry=audit.entry, generation=audit.generation,
                    index=rewrite["comparison"]["first_difference"][0]["index"],
                    case=event["case_id"], guest=rewrite["guest_sha256"])


def active_files(paths, report):
    state = paths["candidate"]
    live = report["training"]["publication"]
    n = live["generation"]
    scores = []
    with closing(open_reader(state, immutable=True)) as db:
        original = report["activated"]
        if publication(db, original["generation"])[0] != original or publication(db, n)[0] != live:
            raise ValueError("active chain differs from the verified installation")
        for i in range(1, n+1):
            pin, status, name = publication(db, i)
            weights = status.get("compact_weights_sha256")
            if i >= n-1:
                if name != f"generation-{i:08d}.pt":
                    raise ValueError("invalid recovery filename")
                bundle = load_checkpoint(state / name, pin["checkpoint_digest"])
                if compact_weights_digest(bundle["learner"]) != weights or bundle["rebuild_source"] != report["pin"]:
                    raise ValueError(f"wrong model or source in recovery checkpoint G{i}")
                del bundle
            path = state / f"model-{i:08d}.pt"
            scores.append(collector.preserved_score(path, dict(pin, compact_weights_sha256=weights)))
        entry = report["entry"]
        groups = listing.matching_groups(db, n, "qualified", [entry], [], itemgetter(0, 1))
        found = next(listing.program_rows(db, groups, n), None)
        if not found or found["entry"] != entry or not found["full_match"]:
            raise ValueError(f"missing qualified listing for {entry}")
        print(f"Checking {report['pin']['inputs']:,} retained lineage references", flush=True)
        clean_state.check_lineage(db, paths["history"], report["pin"]["inputs"])
    return dict(models=len(scores), active=scores, recovery_points=[n-1, n],
                lineage=report["pin"]["inputs"],
                listing={k: found[k] for k in ("generation", "entry", "audit_id", "matched")})


def verify(paths, report):
    print(f"Scoring {len(report['copies'])} independent model files and current saves", flush=True)
    scores = collector.verify_preserved(paths["models"], report["copies"])
    result = active_files(paths, report)
    print("Checking cold evidence and restoring the historical audit", flush=True)
    raw = (paths["cold"] / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["manifest"]:
        raise ValueError("changed cold evidence manifest")
    with tempfile.TemporaryDirectory(dir=paths["out"]) as directory:
        scratch = Path(directory)
        cold = cold_files(paths["cold"], json.loads(raw), scratch)
        evidence = historical_replay(scratch, report["source"], report["audit"])
    return dict(result, historical=evidence, cold=cold, preserved=len(scores), scores=scores)
