#!/usr/bin/env python3
"""Summarize Spec 002 captures and compare published models on a stopped run."""

import argparse
import hashlib
import json
import math
import os
import re
import signal
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def read(path):
    with path.open("rb") as stream:
        return json.load(stream)


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def atomic_output(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".pending", delete=False) as stream:
            temporary = Path(stream.name)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save(path, value):
    with atomic_output(path) as stream:
        stream.write((json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode())


def json_lines(path):
    if path.exists():
        with path.open("rb") as stream:
            for line in stream:
                try:
                    yield json.loads(line) if line.endswith(b"\n") else None
                except (UnicodeError, ValueError):
                    yield None


def refill_times(events):
    free = next((event for event in events if event["event"] == "free"), None)
    if free is None:
        return None, None, None
    eligible = free["eligible"]
    since = free["ns"]
    empty = 0
    interrupted = False
    for event in events:
        kind, when = event["event"], event["ns"]
        if when < free["ns"]:
            continue
        if kind == "replaced":
            break
        if kind == "ready" and not eligible:
            empty += when - since
            eligible, since = True, when
        elif kind == "empty" and eligible:
            eligible, since, interrupted = False, when, True
        elif kind == "next_dispatch":
            if not eligible:
                empty += when - since
            if eligible and not interrupted:
                return since, when, empty
            return None, None, empty
    return None, None, None


def fast_summary(trace, status=None):
    groups = defaultdict(list)
    spans = []
    for event in trace:
        if event["event"] == "coordinator":
            spans.append(event)
        else:
            groups[event["worker"], event["batch"]].append(event)
    boundary = status or {}
    recorded = len(spans)
    activity_complete = (boundary.get("coordinator_spans_enqueued") == recorded
                         and isinstance(boundary.get("started_ns"), int)
                         and isinstance(boundary.get("stopped_ns"), int))
    spans.extend(boundary.get("coordinator_spans_at_cutoff", ()))
    complete_batches = complete_members = 0
    intervals, batches = [], []
    joined = set()
    for (worker, batch), events in groups.items():
        events.sort(key=lambda event: event["ns"])
        shared = {e["event"]: e for e in events if "cursor" not in e}
        per_cursor = defaultdict(dict)
        for e in events:
            if "cursor" in e:
                per_cursor[e["cursor"]][e["event"]] = e
        dispatch, receipt = shared.get("dispatch"), shared.get("worker_received")
        members = [] if dispatch is None else dispatch["members"]
        ready, next_dispatch, empty_ns = refill_times(events)
        final_cursor = members[-1]["cursor"] if members else None
        all_collected = bool(members) and all("collected" in per_cursor[m["cursor"]] for m in members)
        group = dict(worker=worker, batch=batch, complete=False, empty_queue_ns=empty_ns, members=[])
        for m in members:
            cursor = m["cursor"]
            row = per_cursor[cursor]
            points = [m["enqueued_ns"], dispatch["ns"], receipt["ns"] if receipt else None]
            points.extend(row.get(k, {}).get("ns") for k in ("native_start", "native_finish", "collected"))
            complete = (all(t is not None for t in points) and points == sorted(points)
                        and row["collected"]["success"])
            stages = ("queue", "delivery", "before_native_start", "fitting", "return_and_collection")
            durations = {}
            for kind, start, end in zip(stages, points, points[1:]):
                if start is not None and end is not None and start <= end:
                    durations[kind] = end - start
                    intervals.append(dict(worker=worker, batch=batch, cursor=cursor, interval=kind,
                                          start_ns=start, ns=end, elapsed_ns=end - start))
            if cursor == final_cursor and all_collected and ready is not None and shared["free"]["ns"] >= points[-1]:
                durations["ready_refill"] = next_dispatch - ready
                intervals.append(dict(worker=worker, batch=batch, cursor=cursor, interval="ready_refill",
                                      start_ns=ready, ns=next_dispatch, elapsed_ns=next_dispatch - ready))
            group["members"].append(dict(cursor=cursor, measured_ns=durations, complete=complete))
            complete_members += int(complete)
            if cursor == final_cursor and complete and "ready_refill" in durations:
                group["complete"] = True
                joined.add((worker, batch, cursor))
        complete_batches += int(group["complete"])
        batches.append(group)

    def largest(samples):
        item = max(samples, key=lambda row: row["elapsed_ns"], default=None)
        if item is not None:
            overlap = Counter()
            majorities = {}
            for span in spans:
                n = min(span["ns"], item["ns"]) - max(span["start_ns"], item["start_ns"])
                if n > 0:
                    activity = span["activity"]
                    overlap[activity] += n
                    # One observed span can establish the dominant activity even if other records are missing.
                    if 2 * n > item["elapsed_ns"]:
                        majorities[activity] = max(n, majorities.get(activity, 0))
            majority = None
            if len(majorities) == 1:
                activity, duration = next(iter(majorities.items()))
                majority = dict(activity=activity, overlap_ns=duration)
            covered = (activity_complete
                       and boundary["started_ns"] <= item["start_ns"] <= item["ns"] <= boundary["stopped_ns"])
            item = dict(item, coordinator_overlap_ns=dict(overlap), coordinator_activity_complete=covered,
                        coordinator_majority_span=majority)
        return item

    return dict(complete_batches=complete_batches, incomplete_batches=len(batches) - complete_batches,
                coordinator_activity_complete=activity_complete, coordinator_spans_recorded=recorded,
                complete_members=complete_members, batches=batches, largest_interval=largest(intervals),
                largest_complete_interval=largest(row for row in intervals
                                                  if (row["worker"], row["batch"], row["cursor"]) in joined),
                largest_ready_refill=largest(row for row in intervals if row["interval"] == "ready_refill"))


def summarize_capture(directory):
    status_path = directory / "status.json"
    try:
        status = read(status_path)
    except (OSError, ValueError):
        status = None
    trace = list(json_lines(directory / "trace.jsonl"))
    probes = list(json_lines(directory / "hits.jsonl"))
    identity = status or next((r for r in trace + probes if r is not None), {})
    labels = ("run_id", "capture_id")

    def same_capture(row):
        return row is not None and all(row.get(k) == identity.get(k) for k in labels)

    usable = [p for p in probes if same_capture(p)]
    complete = [p for p in usable if p["complete"]]
    sampled = max(len(probes), (status or {}).get("recipient_probes_sampled", 0))
    dispositions = Counter(hit["disposition"] for p in complete for hit in p["matches"])
    skips = [hit for p in complete for hit in p["matches"] if hit["disposition"] == "capacity_skips"]
    return dict(status=status, status_available=status is not None,
                invalid_trace_records=sum(not same_capture(row) for row in trace),
                fast=fast_summary((e for e in trace if same_capture(e)), status),
                recipients=dict(sampled_probes=sampled, complete_probes=len(complete),
                                incomplete_probes=sampled - len(complete),
                                unexamined_members=sum(p.get("unexamined", 0) for p in usable),
                                alternate_layout_probes=sum(p.get("alternate_probes", 0) for p in usable),
                                dispositions=dict(dispositions), capacity_skip_events=len(skips),
                                distinct_capacity_skipped_ids=len({h["entry"] for h in skips}),
                                distinct_unarchived_20_of_20_ids=len({
                                    h["entry"] for h in skips if not h["archived"] and h["visible"] == h["exact"] == 20
                                })))


def publication_key(status):
    return dict(generation=status["save_generation"], checkpoint_digest=status.get("checkpoint_digest"),
                catalog_revision=status.get("catalog_revision"), run_id=status.get("run_id"),
                model_version=status.get("model_version"), source_revision=status.get("source_revision"))


def compare_status(opening, ending):
    local = Path(__file__).resolve().parents[1] / "scripts/compare-status.jq"
    script = local if local.is_file() else Path("scripts/compare-status.jq")
    result = json.loads(subprocess.check_output(["jq", "-csf", str(script), str(opening), str(ending)], text=True))
    rate = result["matching"]["first_full_per_completed_audit"]
    return dict(result, opening=publication_key(read(opening)), ending=publication_key(read(ending)),
                recipient_full_per_1000_audits=1000 * rate if rate is not None else None)


@contextmanager
def pinned_archive(path):
    from oeis_learn.state import open_reader

    with closing(open_reader(path)) as db:
        db.execute("BEGIN")
        yield db


def exact_publication(db, status_path, *, legacy_status=False):
    from oeis_learn.state import publication

    status = read(status_path)
    receipt, _, bundle = publication(db, status["save_generation"])
    observed = publication_key(status)
    if legacy_status and "checkpoint_digest" not in status:
        observed["checkpoint_digest"] = receipt["checkpoint_digest"]
    if receipt != observed:
        raise ValueError("status disagrees with the exact source publication")
    return receipt, bundle


def load_weights(path):
    import torch
    from oeis_learn.learning import Learner

    torch.set_num_threads(1)
    torch.set_default_dtype(torch.float32)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        model = torch.load(stream, weights_only=True, map_location="cpu")
    learner = Learner(torch.device("cpu"))
    learner.load_compact(model)
    return learner, model, digest


def validate_model(path, state):
    from oeis_learn.state import validate_model_publication

    _, model, digest = load_weights(path)
    with pinned_archive(state) as db:
        receipt = validate_model_publication(db, model)
    return dict(receipt, snapshot_sha256=digest, precision="float32")


def extract_legacy(bundle_path, output, state, status_path):
    import torch
    from oeis_learn.learning import compact_model, compact_weights_digest
    from oeis_learn.state import FORMAT, PayloadReader, header, publication

    with pinned_archive(state) as db:
        receipt, _ = exact_publication(db, status_path, legacy_status=True)
        _, status, _ = publication(db, receipt["generation"])
    with bundle_path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != receipt["checkpoint_digest"]:
            raise ValueError("legacy checkpoint digest differs from its publication")
        stream.seek(0)
        header(stream)
        saved = torch.load(PayloadReader(stream), weights_only=True, map_location="cpu")
    if (saved.get("format"), saved.get("generation"), saved.get("revision")) != (
            FORMAT, receipt["generation"], receipt["catalog_revision"]):
        raise ValueError("legacy checkpoint identity differs from its publication")
    model = compact_model(saved["learner"], receipt)
    del saved
    weights = compact_weights_digest(model)
    if status.get("compact_weights_sha256", weights) != weights:
        raise ValueError("extracted weights disagree with the published weights")
    with atomic_output(output) as stream:
        torch.save(model, stream)
    load_weights(output)
    return dict(receipt, snapshot_sha256=file_digest(output), weights_sha256=weights,
                precision="float32", extracted_from_checked_bundle=True)


def fixed_score(learner, revision, row):
    import torch
    from torch.nn import functional as F
    from oeis_learn.learning import targets

    tokens = row["tokens"]
    if not tokens:
        raise ValueError("fixed target is empty")
    prompt = dict(entry=row["entry"], revision=revision, terms=row["visible"])
    with torch.no_grad():
        memory, padding = learner.encode([prompt])
        inputs, labels = targets([tokens], "cpu")
        logits = learner.writer(inputs, memory, padding)
        count = labels.numel()
        loss = F.cross_entropy(logits.flatten(0, 1), labels.flatten(), reduction="mean").item()
        correct = logits.argmax(-1).eq(labels).sum().item()
    if not math.isfinite(loss):
        raise ValueError("fixed-prompt loss is not finite")
    return dict(entry=row["entry"], tokens=count, correct=correct, loss=loss)


def score_compact(path, prompts):
    if not prompts.is_file():
        raise ValueError("fixed prompts file is missing")
    learner, model, digest = load_weights(path)
    revision = model["publication"]["catalog_revision"]
    seen = {}
    for row in json_lines(prompts):
        if row is None:
            raise ValueError("invalid prompt row")
        if seen.setdefault(row["entry"], row["visible"]) != row["visible"]:
            raise ValueError("one ID has different visible prompts")
        score = fixed_score(learner, revision, row)
        print(json.dumps(dict(score, snapshot_sha256=digest), allow_nan=False), flush=True)


def conditioning_pairs(targets):
    if not targets or len({r["entry"] for r in targets}) != len(targets):
        raise ValueError("expected distinct frozen older targets")
    for i, target in enumerate(targets):
        yield target, target, "matched"
        if len(targets) > 1:
            yield target, targets[(i + 1) % len(targets)], "shuffled"


def score_conditioning(path, panel_path):
    """Pair each frozen older target with its own prompt and the next ID's prompt."""
    learner, model, digest = load_weights(path)
    panel = read(panel_path)
    source = model["publication"]
    if any(source[k] != panel["publication"][k] for k in ("run_id", "catalog_revision")):
        raise ValueError("conditioning model and panel identify different runs or catalogs")
    targets = panel["older"]
    rows = []
    for target, prompt, pairing in conditioning_pairs(targets):
        score = fixed_score(learner, source["catalog_revision"], dict(prompt, tokens=target["tokens"]))
        rows.append(dict(target_entry=target["entry"], prompt_entry=score.pop("entry"), pairing=pairing, **score))
    return dict(publication=source, snapshot_sha256=digest, panel_sha256=file_digest(panel_path),
                precision="float32", older_ids=len(targets), rows=rows)


def ranked(seed, label, entry):
    return hashlib.sha256(f"{seed}/{label}/{entry}".encode()).hexdigest()


def archived_ids(db, generation):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    table = "discovery_members" if version >= 3 else "discoveries"
    return dict(db.execute(f"SELECT entry,min(generation) FROM {table} WHERE generation<=? GROUP BY entry",
                           (generation,)))


def catalog_path():
    path = os.environ.get("OEIS_CATALOG")
    if not path:
        raise ValueError("OEIS_CATALOG must point to the read-only catalog")
    return Path(path).resolve(strict=True)


# The eleven G58 recurrence witnesses and its reserved-check control.
KNOWN_WITNESSES = frozenset((
    "A003462", "A015528", "A019482", "A036999", "A047345", "A072265",
    "A168648", "A176737", "A198850", "A257113", "A288176", "A347478",
))


def excluded_entries(path):
    if path is None:
        raise ValueError("provide the G58 panel-visible.jsonl with --g58-panel or OEIS_G58_PANEL")
    original = path.read_bytes()
    rows = [json.loads(line) for line in original.splitlines()]
    if not original.endswith(b"\n") or any(not re.fullmatch(r"A[0-9]{6}", r["entry"]) for r in rows):
        raise ValueError("invalid G58 visible panel")
    entries = {r["entry"] for r in rows}
    if not KNOWN_WITNESSES <= entries:
        raise ValueError("G58 visible panel is missing known witness IDs")
    return sorted(entries), hashlib.sha256(original).hexdigest()


def freeze_panel(args):
    from oeis_learn import _native

    if not args.seed or args.seed == "oeis-assessment-1":
        raise ValueError("provide a fresh seed for the decision panel")
    exclusions, exclusions_digest = excluded_entries(args.g58_panel)
    catalog = catalog_path()
    reader = _native.CatalogReader(str(catalog))
    with pinned_archive(args.state) as db:
        opening, _ = exact_publication(db, args.baseline_status)
        if reader.revision != opening["catalog_revision"]:
            raise ValueError("catalog revision differs from the baseline publication")
        archived = archived_ids(db, opening["generation"])
        older = []
        for entry in sorted(archived, key=lambda entry: ranked(args.seed, "older", entry))[:args.old_limit]:
            generation = archived[entry]
            prompt, target = db.execute("""SELECT prompt,target FROM discoveries
                WHERE revision=? AND entry=? AND generation=? ORDER BY rowid LIMIT 1""",
                (reader.revision, entry, generation)).fetchone()
            older.append(dict(entry=entry, visible=json.loads(prompt), tokens=json.loads(target),
                              first_verified_generation=generation))

    unavailable = set(archived).union(exclusions)
    inventory = (catalog / "inventory.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(inventory, uri=True)) as db:
        population = {entry for entry, in db.execute("SELECT aid FROM entries")
                      if isinstance(entry, str) and re.fullmatch(r"A[0-9]{6}", entry) and entry not in unavailable}
    fresh = []
    for entry in sorted(population, key=lambda entry: ranked(args.seed, "fresh", entry)):
        try:
            prompt = json.loads(reader.prompt(entry))
        except ValueError:
            continue
        fresh.append(dict(entry=entry, visible=prompt["terms"], token_budget=args.panel_token_budget,
                          draw_seeds=[ranked(args.seed, f"draw/{i}", entry)[:16] for i in range(args.panel_draws)]))
        if len(fresh) == args.panel_size:
            break
    if len(fresh) != args.panel_size or not older:
        raise ValueError("catalog and opening archive cannot supply the requested panel")
    panel = dict(format=1, publication=opening, seed=args.seed, exclusions=exclusions, precision="float32",
                 fit_seconds=args.panel_fit_seconds, older=older, fresh=fresh)
    save(args.freeze_panel, panel)
    return dict(opening, panel_sha256=file_digest(args.freeze_panel), older_ids=len(older), fresh_ids=len(fresh),
                exclusion_source_sha256=exclusions_digest)


def candidate_stage(reader, stage, jobs):
    from oeis_learn import _native

    job, = jobs
    phase, prompt = job["phase"], job["prompt"]
    pairs = prompt["terms"]
    if phase == "fit":
        return json.loads(_native.fit_batch([(job["structure"], pairs)], True))
    fitted = job["fit"]
    if phase == "witness":
        return [bool(_native.stateful_witness(fitted["structure"], fitted["assignment"], [x for x, _ in pairs]))]
    if phase == "rank":
        (_, score), = json.loads(_native.visible_batch([(fitted["ground"], pairs)], perfect_only=True))
        return [score]
    if phase != "audit":
        raise ValueError(f"unknown frozen candidate phase {phase}")
    (frozen, score), = json.loads(_native.visible_batch([(fitted["ground"], pairs)], perfect_only=True))
    if score["failures"].get("worker_failure"):
        raise RuntimeError("visible execution worker failure")
    coverage = dict(visible_exact=score["exact"], visible_total=len(pairs), reserved_audit_attempted=frozen is not None)
    if frozen is None:
        return [dict(coverage, verified=False, solution_kind=None)]
    (evidence, failures), = json.loads(reader.audit_batch(prompt["revision"], [
        (prompt["entry"], fitted["structure"], fitted["assignment"], json.dumps(frozen))]))
    if failures.get("worker_failure"):
        raise RuntimeError("independent audit worker failure")
    return [dict(coverage, verified=evidence is not None, audit_failures=failures,
                 solution_kind=evidence["kind"] if evidence is not None else None)]


@contextmanager
def candidate_worker(path, seconds):
    from queue import Empty
    from oeis_learn.workers import start_slot, stop_slot

    slot = None

    def check(phase, job):
        nonlocal slot
        if slot is None:
            slot = start_slot("solver", str(path), candidate_stage, lambda: None, seconds)
        slot.requests.put(("solver", [dict(job, phase=phase)], None, {}))
        while True:
            try:
                event, data, error = slot.replies.get(timeout=seconds + 5)
            except Empty:
                event = "closed"
            if event == "done":
                return data[0], error
            if event in ("closed", "timeout"):
                stop_slot(slot)
                slot = None
                return None, data["cause"] if event == "timeout" else "worker_failure"

    try:
        yield check
    finally:
        if slot is not None:
            stop_slot(slot)


def panel_cases(panel):
    for row in panel["older"]:
        yield "older", row, None
    for row in panel["fresh"]:
        for draw in range(len(row["draw_seeds"])):
            yield "fresh", row, draw


def case_path(cache, group, row, draw):
    suffix = "" if draw is None else f"-{draw}"
    entry = row["entry"]
    if not re.fullmatch(r"A[0-9]{6}", entry):
        raise ValueError("invalid panel entry")
    return cache / f"{group}-{entry}{suffix}.json"


def score_candidate(path, row, prompt, check):
    job = dict(cursor=row["draw"], prompt=prompt)
    if "fit" not in row:
        fitted, cause = check("fit", dict(job, structure=row["structure"]))
        if cause == "solver_wall_timeout":
            # The fit exhausted its declared budget without a runnable binding.
            fitted = dict(outcome=cause, ground=None)
        if fitted is None:
            save(path, dict(row, fit_cause=cause))
            return
        row.pop("fit_cause", None)
        row.update(fit=fitted, fit_outcome=fitted["outcome"])
        if fitted["ground"] is None:
            save(path, dict(row, complete=True, verified=False, live_state=False, solution_kind=None))
            return
        save(path, row)

    job["fit"] = row["fit"]
    if row.get("verified") is None:
        audit, cause = check("audit", job)
        row.pop("audit_cause", None)
        row.update(audit if audit is not None else dict(verified=None, audit_cause=cause))
        save(path, row)

    if row.get("live_state") is None:
        witness, cause = check("witness", job) if "(loop " in row["fit"]["structure"] else (False, None)
        row.pop("witness_cause", None)
        row["live_state"] = witness
        if cause is not None:
            row["witness_cause"] = cause
    row["complete"] = row.get("verified") is not None and row["live_state"] is not None
    save(path, row)


def score_arm(panel_path, model_path, cache, snapshot_digest, panel_digest):
    import torch
    from oeis_learn import _native

    raw_panel = panel_path.read_bytes()
    if hashlib.sha256(raw_panel).hexdigest() != panel_digest:
        raise ValueError("panel changed after source validation")
    panel = json.loads(raw_panel)
    catalog = catalog_path()
    revision = panel["publication"]["catalog_revision"]
    learner, model, digest = load_weights(model_path)
    if digest != snapshot_digest or model["publication"]["catalog_revision"] != revision:
        raise ValueError("endpoint changed after source validation")
    reader = _native.CatalogReader(str(catalog))
    if reader.revision != revision:
        raise ValueError("catalog revision differs from the fixed panel")
    with candidate_worker(catalog, panel["fit_seconds"]) as check:
        for group, row, draw in panel_cases(panel):
            path = case_path(cache, group, row, draw)
            attempt = read(path) if path.is_file() else dict(
                group=group, entry=row["entry"], draw=draw, attempted=True, complete=False)
            if attempt["complete"]:
                continue
            save(path, attempt)
            if group == "older":
                attempt.update(fixed_score(learner, revision, row), complete=True)
                save(path, attempt)
            else:
                prompt = dict(entry=row["entry"], revision=revision, terms=row["visible"])
                if json.loads(reader.prompt(row["entry"])) != prompt:
                    raise ValueError("catalog prompt differs from the fixed panel")
                if "structure" not in attempt:
                    torch.manual_seed(int(row["draw_seeds"][draw], 16))
                    memory, padding = learner.encode([prompt])
                    attempt["structure"], = learner.writer.sample(memory, padding, [row["token_budget"]])
                    save(path, attempt)
                score_candidate(path, attempt, prompt, check)


def memory_events():
    try:
        line = next(line for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
        group = Path("/sys/fs/cgroup") / line.removeprefix("0::").lstrip("/")
        return {name: int(count) for name, count in (line.split() for line in (group / "memory.events").read_text().splitlines())}
    except (OSError, ValueError, StopIteration):
        return None


def run_arm(panel, model, cache, snapshot_digest, panel_digest):
    before = memory_events()
    command = [sys.executable, str(Path(__file__).resolve()), "--score-frozen-arm",
               str(panel), str(model), str(cache), snapshot_digest, panel_digest]
    interrupted = False
    with subprocess.Popen(command, start_new_session=True, stdout=sys.stderr) as child:
        try:
            child.wait()
        except KeyboardInterrupt:
            interrupted = True
        finally:
            if child.returncode != 0:
                # A dead scorer can leave a candidate process without its relay.
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        code = child.wait()
    after = memory_events()
    return dict(exit_code=code, interrupted=interrupted, memory_events_before=before, memory_events_after=after,
                memory_event_deltas={key: after[key] - before[key] for key in before.keys() & after.keys()}
                if before is not None and after is not None else None)


def arm_rows(panel, cache, exposure, both_unarchived):
    rows = []
    for group, spec, draw in panel_cases(panel):
        path = case_path(cache, group, spec, draw)
        row = read(path) if path.is_file() else dict(group=group, entry=spec["entry"], draw=draw,
                                                    attempted=False, complete=False)
        row.pop("fit", None)
        rows.append(row)
    old = [r for r in rows if r["group"] == "older"]
    fresh = [r for r in rows if r["group"] == "fresh"]
    losses = [r["loss"] for r in old if r["complete"]]

    def cohort(group):
        verification = [r for r in group if r.get("verified") is not None]
        statefulness = [r for r in group if r.get("live_state") is not None]
        verified = sorted({r["entry"] for r in verification if r["verified"]})
        full = sorted({r["entry"] for r in verification if r.get("solution_kind") == "full"})
        live = sum(r["live_state"] for r in statefulness)
        return dict(ids=len({r["entry"] for r in group}), expected=len(group), attempted=sum(r["attempted"] for r in group),
                    completed=sum(r["complete"] for r in group),
                    verification_outcomes=len(verification), statefulness_outcomes=len(statefulness),
                    verified_ids=len(verified) if len(verification) == len(group) else None,
                    full_verified_ids=len(full) if len(verification) == len(group) else None,
                    live_state_draws=live if len(statefulness) == len(group) else None,
                    confirmed_verified_ids=verified, confirmed_full_verified_ids=full, observed_live_state_draws=live)

    older = dict(expected=len(old), attempted=sum(r["attempted"] for r in old), completed=len(losses),
                 mean_loss=sum(losses) / len(losses) if losses and len(losses) == len(old) else None, rows=old)
    return dict(older=older, fresh=dict(
        all=cohort(fresh), archived=cohort([r for r in fresh if r["entry"] in exposure]),
        unarchived=cohort([r for r in fresh if r["entry"] not in exposure]),
        unarchived_at_both=cohort([r for r in fresh if r["entry"] in both_unarchived]),
        archived_at_endpoint=sorted({r["entry"] for r in fresh}.intersection(exposure)), rows=fresh))


def compare_frozen(args):
    import torch
    from oeis_learn.assessment import build_identity
    from oeis_learn.state import publication, validate_model_publication

    panel_path, baseline, trial = args.compare_frozen
    raw_panel = panel_path.read_bytes()
    panel = json.loads(raw_panel)
    opening = panel["publication"]
    if panel["format"] != 1 or panel["precision"] != "float32":
        raise ValueError("unsupported panel format or score precision")
    panel_digest = hashlib.sha256(raw_panel).hexdigest()
    build = dict(build_identity(), torch=str(torch.__version__), collector_sha256=file_digest(Path(__file__)))
    cache_root = args.probe_cache or args.out / "probe-rows"
    arms = {}
    for name, path, state in (("baseline", baseline, args.baseline_state or args.state),
                              ("trial", trial, args.trial_state or args.state)):
        _, model, digest = load_weights(path)
        with pinned_archive(state) as db:
            receipt = validate_model_publication(db, model)
            if (any(receipt[key] != opening[key] for key in ("run_id", "catalog_revision"))
                    or receipt["generation"] < opening["generation"]
                    or publication(db, opening["generation"])[0] != opening):
                raise ValueError(f"{name} endpoint does not follow the panel publication")
            members = archived_ids(db, receipt["generation"])
        key = fingerprint(dict(publication=receipt, snapshot_sha256=digest, panel_sha256=panel_digest, build=build))
        arms[name] = (path, dict(publication=receipt, snapshot_sha256=digest, probe_cache_key=key),
                      cache_root / key, members)

    both = {row["entry"] for row in panel["fresh"]}.difference(arms["baseline"][3], arms["trial"][3])
    results = {}
    interrupted = False
    for name, (path, identity, cache, exposed) in arms.items():
        execution = None if interrupted else run_arm(panel_path, path, cache, identity["snapshot_sha256"], panel_digest)
        interrupted |= bool(execution and execution["interrupted"])
        results[name] = dict(identity, execution=execution, **arm_rows(panel, cache, exposed, both))
    result = dict(panel_sha256=panel_digest, panel_publication=opening, build=build, arms=results,
                  ids_unarchived_at_both=sorted(both))
    save(args.out / "frozen.json", result)
    return result


def compare_windows(directory, criteria):
    target, tolerance = criteria["active_seconds"], criteria["tolerance_seconds"]
    if (any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in (target, tolerance))
            or target == 0):
        raise ValueError("invalid window duration or tolerance")
    names = ("baseline", "trial")
    rates = {name: read(directory / f"{name}-rates.json") for name in names}
    timing = {name: read(directory / f"{name}-timing.json") for name in names}
    issues = {name: [] for name in names}
    settings = {}
    for name in names:
        window, clock = rates[name], timing[name]
        if window["seconds"] is None or abs(window["seconds"] - target) > tolerance:
            issues[name].append("active_duration")
        if window["ending"]["source_revision"] != criteria["source_revision"]:
            issues[name].append("source_revision")
        if not clock.get("unprofiled") or clock.get("interruptions") != 0 or not clock.get("image"):
            issues[name].append("timing_or_image")
        periods = window.get("settings", [])
        if window.get("mixed_settings") is not False or len(periods) != 1:
            issues[name].append("settings_history")
        else:
            policy = dict(periods[0]["settings"])
            if policy.pop("discovery_policy", None) != name:
                issues[name].append("search_policy")
            settings[name] = policy

    base, trial = (rates[name] for name in names)
    chained = base["ending"] == trial["opening"]
    matched = base["opening"] == trial["opening"]
    common = (chained or matched) and all(
        rate[endpoint].get("checkpoint_digest") and rate[endpoint].get("run_id") and rate[endpoint].get("catalog_revision")
        for rate in rates.values() for endpoint in ("opening", "ending")
    )
    comparable = (not any(issues.values()) and common and settings["baseline"] == settings["trial"]
                  and timing["baseline"]["image"] == timing["trial"]["image"]
                  and abs(base["seconds"] - trial["seconds"]) <= tolerance)

    def change(earlier, later):
        return later - earlier if earlier is not None and later is not None else None

    gain = change(base["full_per_hour"], trial["full_per_hour"])
    original_loss = change(trial.get("original_full_per_hour"), base.get("original_full_per_hour"))
    older_loss = None
    report = directory / "frozen.json"
    if report.is_file():
        probe = read(report)
        arms = probe["arms"]
        panel = probe["panel_publication"]
        expected = base["opening"]
        aligned = panel == expected if chained else (
            panel["run_id"] == expected["run_id"] and panel["catalog_revision"] == expected["catalog_revision"]
            and panel["generation"] <= expected["generation"])
        if aligned and all(arms[name]["publication"] == rates[name]["ending"] for name in names):
            older_loss = change(arms["baseline"]["older"]["mean_loss"], arms["trial"]["older"]["mean_loss"])

    return dict(comparable=comparable, arm_issues=issues, overall_gain_full_per_hour=gain,
                original_route_loss_full_per_hour=original_loss, old_target_loss=older_loss,
                rates=rates, timing=timing)


def decide(directory, criteria_path):
    criteria = read(criteria_path)
    margin = criteria["meaningful_full_per_hour"]
    original_limit, retention_limit = criteria["max_original_full_per_hour_loss"], criteria["max_old_target_loss"]
    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in (margin, original_limit, retention_limit)):
        raise ValueError("invalid decision criteria")
    comparison = compare_windows(directory, criteria)
    gain = comparison["overall_gain_full_per_hour"]
    original_loss, older_loss = comparison["original_route_loss_full_per_hour"], comparison["old_target_loss"]
    decision = "inconclusive"
    if comparison["comparable"]:
        if ((gain is not None and gain < -margin)
                or (original_loss is not None and original_loss > original_limit)
                or (older_loss is not None and older_loss > retention_limit)):
            decision = "revert"
        elif (gain is not None and gain > margin
              and original_loss is not None and original_loss <= original_limit
              and older_loss is not None and older_loss <= retention_limit):
            decision = "keep"
    return dict(decision=decision, resume_policy="trial" if decision == "keep" else "baseline", **comparison)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--summarize-capture", type=Path)
    mode.add_argument("--compare-status", nargs=2, type=Path, metavar=("OPENING", "ENDING"))
    mode.add_argument("--validate-model", type=Path)
    mode.add_argument("--score-compact", nargs=2, type=Path, metavar=("MODEL", "PROMPTS"))
    mode.add_argument("--score-conditioning", nargs=2, type=Path, metavar=("MODEL", "PANEL"))
    mode.add_argument("--extract-legacy", nargs=2, type=Path, metavar=("CHECKPOINT", "MODEL"))
    mode.add_argument("--freeze-panel", type=Path)
    mode.add_argument("--compare-frozen", nargs=3, type=Path, metavar=("PANEL", "BASELINE_MODEL", "TRIAL_MODEL"))
    mode.add_argument("--decide", nargs=2, type=Path, metavar=("REPORT", "CRITERIA"))
    mode.add_argument("--score-frozen-arm", nargs=5, help=argparse.SUPPRESS)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--baseline-state", type=Path)
    parser.add_argument("--trial-state", type=Path)
    parser.add_argument("--baseline-status", type=Path)
    parser.add_argument("--out", type=Path, default=Path.cwd())
    parser.add_argument("--probe-cache", type=Path)
    parser.add_argument("--g58-panel", type=Path, default=os.environ.get("OEIS_G58_PANEL"),
                        help="panel-visible.jsonl from the G58 handoff (defaults to OEIS_G58_PANEL)")
    parser.add_argument("--seed")
    parser.add_argument("--panel-size", type=int, default=64)
    parser.add_argument("--old-limit", type=int, default=128)
    parser.add_argument("--panel-draws", type=int, default=8)
    parser.add_argument("--panel-token-budget", type=int, default=64)
    parser.add_argument("--panel-fit-seconds", type=float, default=30)
    args = parser.parse_args()
    if (args.validate_model or args.extract_legacy or args.freeze_panel) and args.state is None:
        parser.error("this mode needs --state")
    if (args.extract_legacy or args.freeze_panel) and args.baseline_status is None:
        parser.error("this mode needs --baseline-status")
    if args.compare_frozen and args.state is None and (args.baseline_state is None or args.trial_state is None):
        parser.error("use --state or specify both arm states")
    try:
        if args.summarize_capture:
            result = summarize_capture(args.summarize_capture)
        elif args.compare_status:
            result = compare_status(*args.compare_status)
        elif args.validate_model:
            result = validate_model(args.validate_model, args.state)
        elif args.score_compact:
            score_compact(*args.score_compact)
            return 0
        elif args.score_conditioning:
            result = score_conditioning(*args.score_conditioning)
        elif args.extract_legacy:
            result = extract_legacy(*args.extract_legacy, args.state, args.baseline_status)
        elif args.freeze_panel:
            if (not math.isfinite(args.panel_fit_seconds) or args.panel_fit_seconds <= 0
                    or min(args.panel_size, args.old_limit, args.panel_draws) < 1 or args.panel_token_budget < 4):
                parser.error("invalid panel limits")
            result = freeze_panel(args)
        elif args.compare_frozen:
            result = compare_frozen(args)
        elif args.decide:
            result = decide(*args.decide)
        else:
            panel, model, cache, digest, panel_digest = args.score_frozen_arm
            score_arm(Path(panel), Path(model), Path(cache), digest, panel_digest)
            return 0
        print(json.dumps(result, allow_nan=False), flush=True)
        if args.compare_frozen and any(
                arm["execution"] is None or arm["execution"]["exit_code"] != 0
                or arm["older"]["completed"] != arm["older"]["expected"]
                or arm["fresh"]["all"]["completed"] != arm["fresh"]["all"]["expected"]
                for arm in result["arms"].values()):
            return 1
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
