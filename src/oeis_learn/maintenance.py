"""Stopped winner-only conversion into an unpublished compact archive.

Workers only own their catalog and WASM runtime. The coordinator is the sole
writer. The ordinary clean-state sealer supplies the publication boundary.
"""
import hashlib
import json
import multiprocessing
import os
import shutil
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path

from . import _native, compact, qualification
from .attribution import historical, reference
from .rebuild_inventory import maintenance_inputs
from .rewrite import review

LIMITS = dict(abi="oeis.big.v1", fuel=16_000_000, memory_bytes=64 << 20)


def identity(archive):
    from .state import latest, publication
    db = archive.db
    head, _ = latest(db)
    pin, summary, _ = publication(db, head)
    if head != archive.generation or not archive.compact or not archive.verified_structures:
        raise ValueError("expected a nonempty, latest compact publication")
    if summary["verified_structures"] != len(archive.representatives):
        raise ValueError("inconsistent source membership")
    order = hashlib.sha256()
    for rank in archive.representatives.values():
        order.update(bytes.fromhex(rank[-1]))
    return dict(pin, membership=order.hexdigest(), inputs=len(archive.representatives),
                rules=list(_native.REWRITE_RULES), version=_native.STRUCTURAL_REWRITE_VERSION,
                limits=LIMITS, guest=hashlib.sha256(_native.guest_bytes()).hexdigest(),
                policy=qualification.POLICY, converter=1)


def evaluate(reader, jobs):
    guest = bytes(_native.guest_bytes())
    # Stable order on return, group entries within a batch for catalog reuse.
    start = time.monotonic()
    bound = json.loads(_native.freeze_batch([(j["structure"], j["assignment"]) for j in jobs]))
    clocks = Counter(lower=time.monotonic() - start)
    outputs = [None] * len(jobs)
    _native.start_indexed(guest, True)
    try:
        prompts = {}
        for i in sorted(range(len(jobs)), key=lambda k: jobs[k]["entry"]):
            job, (ground, package) = jobs[i], bound[i]
            entry = job["entry"]
            if entry not in prompts:
                prompts[entry] = json.loads(reader.prompt(entry))
            prompt = prompts[entry]
            if prompt["terms"] != job["prompt"] or package["rules"] != LIMITS:
                raise ValueError(f"changed prompt or execution policy for {job['audit']}")
            phases = Counter()
            result = review(reader, prompt, job["structure"], job["assignment"], package,
                            guest, validated_ground=ground, timings=phases)
            phases["qualification"] = time.monotonic() - phases.pop("qualification_start")
            clocks.update(phases)
            q, audit = result["qualification"], result["rewrite"]
            if (qualification.unresolved(q) or q["source_id"] != job["source"]
                    or audit["coverage"]["rate"] != 100 or audit["disposition"] == "unchecked"
                    or "proposed" not in audit or audit["rules"] != list(_native.REWRITE_RULES)):
                raise ValueError(f"unresolved maintenance input {job['audit']}: {q['stop_reason']}")
            result["origin"] = dict(job["origin"] or historical(),
                                    reference=reference(entry, result["structure"], result["assignment"]))
            if q["eligible"] and "(loop " in result["structure"]:
                from .workers import WITNESS_POLICY
                result["loop_witness"] = _native.stateful_witness(
                    result["structure"], result["assignment"], [x for x, _ in prompt["terms"]],
                    False, guest, json.dumps(LIMITS))
                result["loop_witness_policy"] = WITNESS_POLICY
            outputs[i] = result
        return outputs, clocks
    finally:
        _native.clear_indexed()


def _start(catalog):
    global _reader
    _reader = _native.CatalogReader(str(catalog))


def _worker(jobs):
    return evaluate(_reader, jobs)


def batches(catalog, source, workers, clocks):
    """Cap queued work at two batches per process, including completed results."""
    if workers == 1:
        reader = _native.CatalogReader(str(catalog))
        for jobs in source:
            yield jobs, evaluate(reader, jobs)
        return
    pending = deque()
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"),
                             initializer=_start, initargs=(catalog,)) as pool:
        for jobs in source:
            pending.append((jobs, pool.submit(_worker, jobs)))
            if len(pending) >= 2 * workers:
                chunk, future = pending.popleft()
                waiting = time.monotonic()
                answer = future.result()
                clocks["writer_wait"] += time.monotonic() - waiting
                yield chunk, answer
        for jobs, future in pending:
            yield jobs, future.result()


def store_batch(db, lineage, jobs, results, rule, counts):
    """Cold history is immutable and durable before its referring transaction."""
    for job, result in zip(jobs, results, strict=True):
        q = result["qualification"]
        rewrite = result["rewrite"]
        counts["retries_needed"] += int(rewrite["retry"])
        counts["loop_inputs"] += int("(loop " in job["structure"])
        counts["comparison_indices"] += rewrite.get("comparison", {}).get("executed", 0)
        counts["qualification_indices"] += len(q["checked_indices"])
        incoming = dict(id=job["audit"], rule=job["rule"], generation=job["generation"],
                        rewrite=job["rewrite"])
        if (result["entry"] != job["entry"] or result["rewrite"]["original"]["structure"] != job["structure"]
                or result["rewrite"]["original"]["assignment"] != job["assignment"]):
            raise ValueError(f"worker returned wrong input for {job['audit']}")
        record = dict(rule=rule, dependency=result.pop("dependency"), source_ordinal=job["ordinal"],
                      incoming_audit=incoming, evidence=result)
        key = compact.put_selected(db, lineage, record, job["audit"], job["generation"], [])
        if qualification.active_eligible(q):
            db.execute("""INSERT INTO conversion_winners VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(entry,structure) DO UPDATE SET matched=excluded.matched,
                length=excluded.length,binding=excluded.binding,id=excluded.id
                WHERE (-excluded.matched,excluded.length,excluded.binding)<(-matched,length,binding)""",
                (job["entry"], result["structure"], q["matched"], len(result["target"]),
                 qualification.encode(result["assignment"]), key, job["ordinal"]))
    lineage.flush()
    db.execute("INSERT OR REPLACE INTO info VALUES('maintenance_counts',?)", (json.dumps(counts),))
    db.execute("UPDATE conversion_cursor SET cursor=?,processed=?", (jobs[-1]["ordinal"],) * 2)


def resume_prefix(archive, source, pin, history):
    from .clean_state import initialize_import, check_lineage
    db = archive.db
    initialize_import(db)
    stored = db.execute("SELECT value FROM info WHERE key='maintenance_pin'").fetchone()
    if stored and json.loads(stored[0]) != pin:
        raise ValueError("different source or policy pin")
    with db:
        db.execute("INSERT OR IGNORE INTO info VALUES('maintenance_pin',?)", (json.dumps(pin),))
    cursor, count = db.execute("SELECT * FROM conversion_cursor").fetchone()
    if cursor != count or not 0 <= count <= pin["inputs"]:
        raise ValueError("invalid maintenance cursor")
    if db.execute("SELECT count(*) FROM clean_events").fetchone()[0] != count:
        raise ValueError("inconsistent prefix length")
    if count:
        check_lineage(db, history, count)
        expected = iter(source.representatives.values())
        seen = 0
        index_check = qualification.index_validator()
        for seen, row in enumerate(qualification.rows(db, 1), 1):
            data = qualification.read_record(row, archive.revision, index_check=index_check)
            if (data["source_ordinal"] != seen or data["rebuild_input"] != next(expected)[-1]
                    or row.representative):
                raise ValueError("inconsistent committed prefix")
        if seen != count:
            raise ValueError("incomplete maintenance prefix")
    return count


def report(db, total):
    winners, entries = db.execute("SELECT count(*),count(DISTINCT entry) FROM conversion_winners").fetchone()
    outcomes = Counter()
    bands, stops = Counter(), Counter()
    eligible = 0
    lost = Counter()
    for band, stop, disposition, active, n in db.execute("""
        SELECT r.band,r.stop_reason,json_extract(e.extra,'$.rewrite.disposition'),
               json_extract(v.value,'$.eligible'),count(*)
        FROM clean_events e JOIN clean_results r ON e.result=r.id
        JOIN clean_objects v ON v.id=r.verdict GROUP BY 1,2,3,4"""):
        bands[band or "below-20"] += n
        stops[stop] += n
        outcomes[disposition] += n
        if active:
            eligible += n
        else:
            lost[stop] += n
    if sum(stops.values()) != total or not 0 < winners <= eligible:
        raise ValueError("inconsistent or empty final membership")
    if db.execute("""SELECT 1 FROM clean_events e JOIN clean_results r ON r.id=e.result
                     JOIN clean_programs p ON p.id=r.program
                     JOIN clean_objects s ON s.id=p.structure JOIN clean_objects a ON a.id=p.assignment
                     JOIN clean_objects t ON t.id=p.target JOIN clean_objects v ON v.id=r.verdict
                     LEFT JOIN conversion_winners w ON w.entry=e.entry AND w.structure=s.value
                     WHERE json_extract(v.value,'$.eligible') AND (w.id IS NULL OR
                     (-json_extract(v.value,'$.matched'), json_array_length(t.value),a.value) <
                     (-w.matched,w.length,w.binding)) LIMIT 1""").fetchone():
        raise ValueError("missing or stale converted winner")
    return dict(winner_only=True, inputs=total, original_rows=total, winners=winners, sequences_solved=entries,
                losses_by_reason=dict(lost), unresolved=0,
                merged=eligible - winners, ineligible=total - eligible, dispositions=dict(outcomes),
                comparisons=total - outcomes["identical"], bands=dict(bands), stop_reasons=dict(stops))


def convert(catalog, state, work, *, workers=1, batch=32, progress=lambda *a, **kw: None,
            after_batch=None, reserve=0):
    from . import clean_state
    from .run import Run
    from .state import Archive, publication

    catalog, state, work = map(lambda p: Path(p).resolve(), (catalog, state, work))
    clean_state.disjoint(catalog, state, work, compact.history_directory(state))
    if not 1 <= batch <= 128 or not 1 <= workers <= 32:
        raise ValueError("invalid batch or process count")
    if os.environ.get("OEIS_HISTORY_DIR"):
        raise ValueError("mount source history next to the source and unset OEIS_HISTORY_DIR")
    target, history = work / "active", work / "active.history"
    work.mkdir(exist_ok=True)
    for path in (target, history):
        if path.is_symlink():
            raise ValueError("unsafe destination")
    started = time.monotonic()
    progress("validating source")
    with clean_state.lock(work / "writer.lock"), closing(Run(catalog, state, "cpu", inspect_only=True)) as run:
        if run.withdrawal:
            raise ValueError("source has withdrawn rules")
        source = run.archive
        pin = identity(source)
        if (work / "pin.json").exists():
            if pin != clean_state.read_json(work / "pin.json"):
                raise ValueError("source pin or rule policy changed")
        else:
            if target.exists() or history.exists():
                raise ValueError("unowned destination")
            clean_state.write_json(work / "pin.json", pin)
        total = pin["inputs"]
        _, summary, _ = publication(source.db, pin["generation"])
        with closing(Archive(target, pin["catalog_revision"])) as out:
            db = out.db
            if db.execute("SELECT value FROM info WHERE key='head'").fetchone()[0] != "0":
                stored = json.loads(db.execute("SELECT value FROM info WHERE key='maintenance_pin'").fetchone()[0])
                if stored != pin:
                    raise ValueError("published pin mismatch")
                info = json.loads(db.execute("SELECT value FROM info WHERE key='maintenance_report'").fetchone()[0])
                clean_state.write_json(work / "conversion.json", info)
                return info
            count = resume_prefix(out, source, pin, history)
            stored = db.execute("SELECT value FROM info WHERE key='maintenance_counts'").fetchone()
            counts = Counter(json.loads(stored[0]) if stored else {})
            clocks = Counter()
            rules = json.dumps(LIMITS, sort_keys=True)
            rule = hashlib.sha256((pin["guest"] + rules).encode()).hexdigest()
            with db:
                db.execute("INSERT OR IGNORE INTO guests VALUES(?,?)", (pin["guest"], bytes(_native.guest_bytes())))
                db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?)", (rule, pin["guest"], rules))
            progress("converting", completed=count, total=total, retries=counts["retries_needed"])
            began = time.monotonic()
            with ExitStack() as stack:
                roots = list(compact.locate_history(source.db, state))
                roots.extend(Path(p) for p in os.environ.get("OEIS_HISTORY_ROOTS", "").split(os.pathsep) if p)
                readers = compact.history_readers(stack, roots, stopped=True)
                stream = maintenance_inputs(source, batch, start=count, history=(roots, readers))
                pending = stack.enter_context(closing(batches(catalog, stream, workers, clocks)))
                for jobs, (results, phases) in pending:
                    clocks.update(phases)
                    if shutil.disk_usage(work).free < reserve:
                        raise OSError(28, "free space reserve reached")
                    tick = time.monotonic()
                    with db:
                        store_batch(db, out.lineage, jobs, results, rule, counts)
                    clocks["commit_and_write"] += time.monotonic() - tick
                    n = jobs[-1]["ordinal"]
                    if after_batch:
                        after_batch(n)
                    progress("converting", completed=n, total=total, retries=counts["retries_needed"],
                             rate=(n-count) / (time.monotonic()-began))
            progress("checking lineage")
            clean_state.check_lineage(db, history, total)
            info = report(db, total)
            info.update(counts, workers=workers, batch=batch, resumed=count, seconds=time.monotonic()-started,
                        costs=dict(clocks))
            summary.update(verified_structures=info["winners"], sequences_solved=info["sequences_solved"])
            bundle = run.inspected_bundle
            clean_state.transfer_continuation(source.db, db, bundle, summary)
            with db:
                db.execute("INSERT OR REPLACE INTO info VALUES('maintenance_report',?)", (json.dumps(info),))
            clean_state.seal(out, bundle, pin, summary,
                             dict(history=str(history), destination=str(target)), progress, rebuild=info)
        clean_state.write_json(work / "conversion.json", info)
        return info


def panel_score(run):
    """Mean token loss on a fixed, bounded sample of training targets."""
    import math
    import random
    import torch
    from torch.nn import functional as F
    from .learning import targets

    rng = random.Random(40)
    pool = run.archive
    loss = 0.
    total = 0
    panel = hashlib.sha256()
    with torch.no_grad():
        for entry in rng.sample(pool.entry_ids, min(len(pool.entry_ids), 32)):
            prompt, row, _ = rng.choice(pool.training_rows[entry])
            panel.update(qualification.encode([entry, prompt, row]).encode())
            memory, padding = run.learner.encode([dict(entry=entry, revision=pool.revision, terms=prompt)])
            inputs, labels = targets([row], run.device)
            logits = run.writer(inputs, memory, padding)
            loss += F.cross_entropy(logits.flatten(0, 1), labels.flatten(), reduction="sum").item()
            total += labels.numel()
    if not total or not math.isfinite(loss):
        raise ValueError("invalid training panel")
    return dict(digest=panel.hexdigest(), tokens=total, mean_loss=loss / total)


def train(catalog, work, *, device="cpu", draws=None, batch=32, save_steps=None,
          progress=lambda *a, **kw: None, after_step=None):
    """Run only weighted learner updates. Durable progress lives with the optimizer."""
    from . import TRAINING_DRAW_SIZE, clean_state
    from .run import Run
    from .state import publication

    pin = clean_state.read_json(work / "pin.json")
    initial = clean_state.read_json(work / "conversion.json")
    budget = initial["winners"] if draws is None else draws
    if budget <= 0 or save_steps is not None and save_steps <= 0:
        raise ValueError("invalid training budget")
    progress("loading training pool", total=budget)
    with clean_state.lock(work / "writer.lock"), closing(Run(
            catalog, work / "active", device, training_only=True, training_batch_size=batch,
            fast_workers=1, solver_workers=1, check_workers=1)) as run:
        pool = run.archive
        if (run.rebuild_source != pin or not pool.entry_ids or
                pool.verified_structures != initial["winners"]):
            raise ValueError("changed training pool")
        first, _, _ = publication(pool.db, 1)
        draw_sizes = [min(TRAINING_DRAW_SIZE, len(pool.entry_ids))] * (batch // TRAINING_DRAW_SIZE)
        per_step = sum(draw_sizes)
        steps = (budget + per_step - 1) // per_step
        plan = dict(budget=budget, batch=batch, per_step=per_step, steps=steps,
                    generation_one=first["checkpoint_digest"], device=device)
        if run.training_block is None:
            if pool.generation != 1:
                raise ValueError("unrelated progress in training destination")
            run.training_block = dict(plan=plan, steps=0, before=panel_score(run), seconds=0.,
                                      seen=bytes((initial["winners"] + 7) // 8))
        block = run.training_block
        resumed = block["steps"]
        if (block["plan"] != plan or not 0 <= resumed <= steps
                or pin["model_version"] + resumed != run.writer.version):
            raise ValueError("training budget or progress changed")
        slots = {id(row[1]): i for i, row in enumerate(pool.examples[e][s] for e, s in pool.representatives)}
        seen = bytearray(block["seen"])

        def mark(target):
            i = slots[id(target)]
            seen[i // 8] |= 1 << (i % 8)

        started = saved = time.monotonic()
        prior = block["seconds"]
        for i in range(resumed + 1, steps + 1):
            used = run.learner.update(pool, run.learning_rng, draw_sizes, observe=mark)
            if used != per_step or run.writer.version != pin["model_version"] + i:
                raise ValueError("inconsistent learner update")
            run.training_metrics["optimizer_steps"] += 1
            run.training_metrics["examples"] += used
            elapsed = time.monotonic() - started
            progress("retraining", completed=i, total=steps, rate=(i-resumed)/elapsed)
            if i == steps or time.monotonic() - saved >= 3600 or (save_steps and i % save_steps == 0):
                if i == steps:
                    block["after"] = panel_score(run)
                    if block["before"]["digest"] != block["after"]["digest"]:
                        raise ValueError("changed scoring panel")
                block.update(steps=i, seconds=prior + elapsed, seen=bytes(seen))
                progress("saving trained checkpoint", completed=i, total=steps)
                run.save()
                saved = time.monotonic()
            if after_step:
                after_step(i)
        info = dict(plan=plan, resumed=resumed, steps=steps, draws=steps * per_step,
                    unique_targets=sum(x.bit_count() for x in seen), seconds=block["seconds"],
                    before=block["before"], after=block["after"],
                    publication=publication(pool.db, pool.generation)[0])
        clean_state.write_json(work / "training.json", info)
        return info


def cold_chunk(directory, key):
    import re
    import zlib
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid cold evidence key")
    try:
        data = zlib.decompress((directory / (key + ".z")).read_bytes())
    except (OSError, zlib.error) as exc:
        raise ValueError(f"unreadable cold evidence {key}") from exc
    if hashlib.sha256(data).hexdigest() != key:
        raise ValueError(f"corrupt cold evidence {key}")
    return data


def pack_evidence(roots, directory, *, progress=lambda *a, **kw: None, reserve=0):
    """Keep historical audits offline. Caller holds the stopped source lock."""
    from concurrent.futures import ThreadPoolExecutor
    import zlib
    from . import clean_state

    files = {}
    for label, root in roots.items():
        if label not in {"source", "source.history", "origin"} and not label.startswith("earlier-"):
            raise ValueError("unexpected cold evidence root")
        clean_state.disjoint(root, directory)
        for sub in ("", "qualified", "original"):
            for name in ("archive.sqlite", "lineage.sqlite", "snapshot.json"):
                path = root / sub / name
                if path.is_file():
                    if path.resolve() != path.absolute():
                        raise ValueError("unsafe cold evidence path")
                    compact.require_checkpointed(path)
                    files[str(Path(label) / sub / name)] = path
    if "source/archive.sqlite" not in files:
        raise ValueError("missing cold source")
    directory.mkdir(exist_ok=True)
    total = sum(p.stat().st_size for p in files.values())
    block = 16 << 20

    def save(data):
        key = hashlib.sha256(data).hexdigest()
        path = directory / (key + ".z")
        if not path.exists():
            if shutil.disk_usage(directory).free < reserve + 4 * block:
                raise OSError(28, "cold evidence space reserve reached")
            clean_state.write_bytes(path, zlib.compress(data, 1))
        cold_chunk(directory, key)
        return key

    records = {}
    began = time.monotonic()
    count = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, path in files.items():
            chunks = []
            queue = deque()
            with path.open("rb") as src:
                while data := src.read(block):
                    queue.append(pool.submit(save, data))
                    if len(queue) >= 4:
                        chunks.append(queue.popleft().result())
                    count += len(data)
                    progress("packing history", completed=count, total=total, rate=count / (time.monotonic()-began))
            chunks.extend(f.result() for f in queue)
            records[name] = chunks
    clean_state.write_json(directory / "manifest.json", records)
    return records


def restore_evidence(directory, destination):
    """Reassemble into a fresh tree for the historical reader."""
    from .clean_state import read_json
    destination.mkdir()
    for name, keys in read_json(directory / "manifest.json").items():
        path = destination / name
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("unsafe cold evidence path")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            for key in keys:
                out.write(cold_chunk(directory, key))


def canary(catalog, work, *, device, progress, reserve=0):
    """Replay, propose, update, publish and recover without touching the candidate."""
    import sqlite3
    import tempfile
    from . import clean_state
    from .run import Run
    from .state import ArchivedEvidence, source_snapshot

    candidate = work / "active"
    expected = clean_state.read_json(work / "training.json")["publication"]
    if clean_state.selected(candidate, None)[0] != expected:
        raise ValueError("trained head changed")
    name = f"generation-{expected['generation']:08d}.pt"
    needed = (candidate / "archive.sqlite").stat().st_size + 3 * (candidate / name).stat().st_size
    if shutil.disk_usage(work).free < reserve + needed:
        raise OSError(28, "insufficient space for disposable check and reserve")
    progress("copying candidate for isolated check", estimated_bytes=needed)
    with tempfile.TemporaryDirectory(dir=work, prefix="canary-") as scratch:
        clone = Path(scratch) / "state"
        clone.mkdir()
        with source_snapshot(candidate) as db, closing(sqlite3.connect(clone / "archive.sqlite")) as out:
            db.backup(out)
        shutil.copyfile(candidate / name, clone / name)
        # An ordinary save may check the oldest companion before rotation.
        oldest = candidate / f"model-{expected['generation'] - 1:08d}.pt"
        if oldest.is_file():
            shutil.copyfile(oldest, clone / oldest.name)
        with clean_state.private_history(Path(scratch) / "history", work / "active.history"):
            progress("starting ordinary discovery")
            with closing(Run(catalog, clone, device, auto_workers=True, training_batch_size=32,
                             archive_transfer=True, cross_target_matching=True)) as run:
                if run.archive.generation != expected["generation"] or run.writer.version != expected["model_version"]:
                    raise ValueError("did not restore the trained publication")
                db = run.archive.db
                key = next(iter(run.archive.representatives.values()))[-1]
                sample = db.execute("SELECT * FROM qualification_audits WHERE id=?", (key,)).fetchone()
                audit = qualification.AuditRow(*sample)
                verdict = ArchivedEvidence(db, run.reader).replay_audit(audit, run.archive.revision)
                if verdict["outcome"] != "pass" or verdict.get("replay_changed"):
                    raise ValueError(f"independent replay failed for {audit.entry}")
                progress("testing proposals and learning")
                pages = run.training_metrics["released_pages"]
                deadline = time.monotonic() + 600
                while run.training_metrics["released_pages"] == pages or run.writer.version == expected["model_version"]:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("no ordinary discovery update within 600 s")
                    run.batch()
                pages = run.training_metrics["released_pages"] - pages
                version = run.writer.version
                progress("saving disposable update")
                run.save()
            del run
            import gc
            gc.collect()
            progress("reopening disposable update")
            with closing(Run(catalog, clone, device, inspect_only=True)) as reopened:
                if reopened.archive.generation != expected["generation"] + 1 or reopened.writer.version != version:
                    raise ValueError("discovery failed to save and reopen")
            progress("checking retained candidate")
            if clean_state.selected(candidate, None)[0] != expected:
                raise ValueError("candidate changed during disposable check")
            return dict(device=device, replay="pass", entry=audit.entry, pages=pages,
                        model_version=version, publication=clean_state.selected(clone, None)[0])
