#!/usr/bin/env python3
"""Replay one captured visible fit in a bounded child of the installed build."""

import argparse
import hashlib
import json
import math
import resource
import subprocess
import sys
import time
from pathlib import Path


def committed_query(path, request, payload):
    digest = hashlib.sha256(payload).hexdigest()
    for receipt in (path.parent.parent.parent / "status.json", path.with_name("status.json")):
        try:
            status = json.loads(receipt.read_bytes())
            case = status["cases"][request["case_id"]]
            if (all(status[key] == request[key] for key in ("run_id", "capture_id"))
                    and case["request"] == "complete" and case["query"] == "original"
                    and case["query_file_sha256"] == digest):
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def request_bytes(args):
    if args.sample is None:
        return args.request.read_bytes()
    with args.request.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            if i == args.sample:
                return line
    raise ValueError("missing costly sample")


def child(args):
    memory = args.memory_mib * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))

    def report(stage, payload=None):
        print(json.dumps(dict(stage=stage, **({"query_origin": "reconstructed"} if payload else {}))), flush=True)

    report("load_build")
    from oeis_learn import _native
    from oeis_learn.assessment import build_identity, encoded

    original = request_bytes(args)
    request = json.loads(original)
    pairs = request["visible_pairs"]
    if request["subset_digest"] != hashlib.sha256(encoded(pairs)).hexdigest():
        raise ValueError("visible request digest mismatch")
    build = build_identity()
    if any(request["build"].get(key) != value for key, value in build.items()):
        return dict(outcome="inconclusive", cause="build_mismatch", actual_build=build)
    source = request["structure"]
    rlimit = request["fit_settings"]["rlimit"]
    stage = request.get("source_stage")
    if stage == "stateful":
        report("stateful_witness")
        witness = _native.archived_stateful_witness(source, bytes.fromhex(request["wasm_hex"]),
                                                   request["literals"], request["indices"], fit_replay=True)
        return dict(outcome="completed", witness=witness, visible_indices=len(request["indices"]))
    if stage == "visible":
        report("visible_execution")
        ground = _native.validate_assignment(source, request["assignment"])
        rows = json.loads(_native.execute(ground, [i for i, _ in pairs], fit_replay=True))
        from collections import Counter
        return dict(outcome="completed", execution_outcomes=dict(Counter(r["outcome"] for r in rows)),
                    visible_exact=sum(row["value"] == y for row, (_, y) in zip(rows, pairs, strict=True)))
    if stage == "fast":
        report("fast_fit")
        answer, = json.loads(_native.fit_batch([(source, pairs)], False))
        return dict(outcome=answer["outcome"], assignment=answer["assignment"])
    if args.query:
        report("load_original_query")
        path = args.request.with_name("query.smt2")
        if not path.is_file():
            return dict(outcome="inconclusive", cause="missing_original_query")
        payload = path.read_bytes()
        header, separator, query = payload.partition(b"\n")
        if not separator or not header.startswith(b"; oeis-replay "):
            raise ValueError("invalid original query header")
        metadata = json.loads(header.removeprefix(b"; oeis-replay "))
        variables = metadata["variables"]
        if (metadata["origin"] != "original" or metadata["case_id"] != request["case_id"]
                or metadata["request_sha256"] != hashlib.sha256(original).hexdigest()
                or metadata["rlimit"] != rlimit or variables != [f"p{i}" for i in range(len(variables))]):
            raise ValueError("query and request disagree")
        if metadata.get("query_sha256") != hashlib.sha256(query).hexdigest():
            return dict(outcome="inconclusive", cause="query_integrity")
        if request.get("capture_format", 1) >= 2 and not committed_query(path, request, payload):
            return dict(outcome="inconclusive", cause="query_commit_unconfirmed")
        report("solver_check")
        binding, cause = json.loads(_native.replay_query(query.decode(), variables, rlimit))
        if cause:
            return dict(outcome="inconclusive", cause=cause, query_origin="original")
        if binding is None:
            return dict(outcome="inconsistent", cause="solver_unsat", query_origin="original")
    else:
        answer, cause = json.loads(_native.observed_fit(source, pairs, report, rlimit))
        if answer["outcome"] != "fitted":
            status = "inconsistent" if answer["outcome"] == "inconsistent" else "inconclusive"
            return dict(outcome=status, cause=cause)
        binding = answer["assignment"]

    report("visible_validation")
    ground = _native.validate_assignment(source, binding)
    answers = json.loads(_native.execute(ground, [x for x, _ in pairs], fit_replay=True))
    if failures := sorted({row["outcome"] for row in answers if row["outcome"] != "value"}):
        return dict(outcome="inconclusive", cause="visible_execution_failure", execution_outcomes=failures)
    if [row["value"] for row in answers] != [y for _, y in pairs]:
        return dict(outcome="inconclusive", cause="binding_failed_visible_check")
    return dict(outcome="fitted", assignment=binding, visible_checked=len(pairs),
                **({"query_origin": "original"} if args.query else {}))


def replay(args):
    started = time.monotonic()
    result = dict(case_id=None, build=None, stage="load_request", mode="query" if args.query else "request")
    try:
        request = json.loads(request_bytes(args))
        result.update(case_id=request["case_id"], attempt=request["attempt"], build=request["build"])
        child_command = [sys.executable, __file__, str(args.request), "--memory-mib", str(args.memory_mib), "--child"]
        if args.sample is not None:
            result.update(source_stage=request["source_stage"], observed_cause=request["observed_cause"])
            child_command.extend(["--sample", str(args.sample)])
        if args.query:
            child_command.append("--query")
        with subprocess.Popen(child_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            try:
                output, errors = process.communicate(timeout=max(0, args.wall_seconds - (time.monotonic() - started)))
                failure = "child_exit" if process.returncode else "missing_result"
            except subprocess.TimeoutExpired:
                process.kill()
                output, errors = process.communicate()
                failure = "wall_timeout"
        result.update(outcome="inconclusive", cause=failure)
        if process.returncode:
            result.update(child_exit=process.returncode)
        for line in output.splitlines():
            row = json.loads(line)
            if failure != "wall_timeout" or "outcome" not in row:
                if "outcome" in row:
                    result.pop("cause", None)
                result.update(row)
        if errors:
            result["child_stderr"] = errors[-2048:]
    except (KeyError, OSError, ValueError) as exc:
        result.update(outcome="inconclusive", cause="invalid_request", detail=str(exc))
    return dict(result, elapsed_seconds=time.monotonic() - started)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("--wall-seconds", type=float, default=30.0)
    parser.add_argument("--memory-mib", type=int, default=4096)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--query", action="store_true")
    selection.add_argument("--sample", type=int, help="one-based row in a bounded costly.jsonl capture")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.sample is not None and options.sample < 1:
        parser.error("sample must be positive")
    if options.memory_mib <= 0 or not math.isfinite(options.wall_seconds) or options.wall_seconds <= 0:
        parser.error("time and memory limits must be positive and finite")
    if options.child:
        try:
            outcome = child(options)
        except MemoryError:
            outcome = dict(outcome="inconclusive", cause="address_space_limit", evidence="MemoryError under RLIMIT_AS")
        except (OSError, ValueError, KeyError, TypeError) as error:
            outcome = dict(outcome="inconclusive", cause="invalid_input", detail=str(error))
    else:
        outcome = replay(options)
    print(json.dumps(outcome), flush=True)
