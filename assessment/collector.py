#!/usr/bin/env python3
"""Summarize Spec 002 captures and compare published models on a stopped run."""

import argparse
import hashlib
import json
import math
import os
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


def check_model(model, pin):
    expected = {k: v for k, v in pin.items() if k not in ("bundle", "compact_weights_sha256")}
    if model["publication"] != expected:
        raise ValueError("model publication mismatch")
    from oeis_learn.learning import compact_weights_digest
    if pin["compact_weights_sha256"] is None:
        raise ValueError("no published tensor digest")
    if compact_weights_digest(model) != pin["compact_weights_sha256"]:
        raise ValueError("tensor digest mismatch")


def load_publication(path, pin):
    """Require an independent publication receipt and tensor digest."""
    learner, model, digest = load_weights(path)
    check_model(model, pin)
    learner.encoder.requires_grad_(False)
    learner.writer.requires_grad_(False)
    return learner, digest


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


def preserved_score(path, receipt):
    from oeis_learn import _native

    learner, model, digest = load_weights(path)
    check_model(model, receipt)
    score = fixed_score(learner, receipt["catalog_revision"], dict(
        entry="A001477", visible=[[str(i), str(i)] for i in range(20)],
        tokens=json.loads(_native.tokens("(program (return $index))"))))
    return dict(receipt, file=path.name, sha256=digest, score=score)


def verify_preserved(directory, copies):
    """Score using only the independent files and their publication receipts."""
    results = []
    for row in copies:
        pin = {k: v for k, v in row.items() if k not in ("file", "score", "sha256")}
        path = directory / row["file"]
        if (path.parent != directory or path.is_symlink() or not path.is_file()
                or file_digest(path) != row["sha256"]):
            raise ValueError(f"damaged preserved model {path.name}")
        results.append(preserved_score(path, pin))
    return results


def preserve_models(state, directory, *, gaps=None):
    """One verified scoring file per publication, even across generation resets."""
    import torch
    from oeis_learn.learning import compact_model, compact_weights_digest
    from oeis_learn.state import fsync_directory, latest, load_checkpoint, open_reader, publication

    directory.mkdir(parents=True, exist_ok=True)
    copies = []
    wal = state / "archive.sqlite-wal"
    with closing(open_reader(state, immutable=not wal.exists() or not wal.stat().st_size)) as db:
        db.execute("BEGIN")
        head, _ = latest(db)
        for generation in range(1, head + 1):
            compact_problem = None
            try:
                receipt, status, name = publication(db, generation)
                if name != f"generation-{generation:08d}.pt":
                    raise ValueError("unexpected bundle name")
                pin = dict(receipt, compact_weights_sha256=status.get("compact_weights_sha256"))
                path = directory / (receipt["checkpoint_digest"] + ".pt")
                if path.exists():
                    if pin["compact_weights_sha256"] is None:
                        pin["compact_weights_sha256"] = compact_weights_digest(
                            compact_model(load_checkpoint(state / name, receipt["checkpoint_digest"])["learner"], receipt))
                else:
                    companion = state / f"model-{generation:08d}.pt"
                    try:
                        _, model, _ = load_weights(companion)
                        check_model(model, pin)
                    except Exception as exc:
                        # A rotated checkpoint alone says nothing about the compact file.
                        compact_problem = f"{companion.name} ({exc})"
                        saved = load_checkpoint(state / name, receipt["checkpoint_digest"])
                        model = compact_model(saved["learner"], receipt)
                        del saved
                        if pin["compact_weights_sha256"] is None:
                            pin["compact_weights_sha256"] = compact_weights_digest(model)
                        check_model(model, pin)
                        compact_problem = None
                    with atomic_output(path) as stream:
                        torch.save(model, stream)
                    fsync_directory(directory)
                copies.append(preserved_score(path, pin))
            except Exception as exc:
                cause = f"{compact_problem}, fallback {name} ({exc})" if compact_problem else str(exc)
                message = f"cannot preserve generation {generation}: {cause}"
                if gaps is None:
                    raise ValueError(message) from exc
                gaps.append(message)
    return copies


def fixed_score(learner, revision, row, *, encoded=None):
    import torch
    from torch.nn import functional as F
    from oeis_learn.learning import targets

    tokens = row["tokens"]
    if not tokens:
        raise ValueError("fixed target is empty")
    prompt = dict(entry=row["entry"], revision=revision, terms=row["visible"])
    with torch.no_grad():
        memory, padding = learner.encode([prompt]) if encoded is None else encoded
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--summarize-capture", type=Path)
    mode.add_argument("--compare-status", nargs=2, type=Path, metavar=("OPENING", "ENDING"))
    mode.add_argument("--validate-model", type=Path)
    mode.add_argument("--score-compact", nargs=2, type=Path, metavar=("MODEL", "PROMPTS"))
    mode.add_argument("--score-conditioning", nargs=2, type=Path, metavar=("MODEL", "PANEL"))
    mode.add_argument("--extract-legacy", nargs=2, type=Path, metavar=("CHECKPOINT", "MODEL"))
    parser.add_argument("--state", type=Path)
    parser.add_argument("--baseline-status", type=Path)
    args = parser.parse_args()
    if (args.validate_model or args.extract_legacy) and args.state is None:
        parser.error("this mode needs --state")
    if args.extract_legacy and args.baseline_status is None:
        parser.error("legacy extraction needs --baseline-status")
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
        print(json.dumps(result, allow_nan=False), flush=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
