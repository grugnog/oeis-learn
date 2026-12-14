"""Small read-only CPU studies over the repacked Spec 004 evidence."""
import csv
import hashlib
import io
import json
import math
import tempfile
import zipfile
from pathlib import Path
from statistics import median

from .collector import load_weights

SUMMARY = "ca8d9621824fa9c70c6ba668b4a104158ebc5e9aab89d5519369b72acfd9736c"
REVIEW = "1156714fa063370e2a9b8e5a9c71ac6b02c2c6ec6f4cf6e006510fd57e61463e"
GUEST = "dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_file(path, expected):
    if digest(path) != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}")


def panel(path):
    with path.open() as stream:
        rows = [json.loads(line) for line in stream]
    if not rows or any(not (r.get("entry") or r.get("origin")) for r in rows):
        raise ValueError("expected panel entries or origins")
    return rows


def output_root(path, inputs):
    path = path.resolve()
    for source in inputs:
        source = source.resolve()
        if source.is_relative_to(path) or path.is_relative_to(source):
            raise ValueError("output overlaps an input")
    path.mkdir(parents=True, exist_ok=False)
    return path


def paired(base, candidate, *, lower=False, guards_ok=True):
    """Same work in alternating order. Preserve each pair, including disrupted trials."""
    if len(base) != len(candidate) or not base:
        raise ValueError("unpaired trial")
    if any(not math.isfinite(x) or x < 0 for x in [*base, *candidate]):
        raise ValueError("invalid trial observation")
    gain = [((b - a) if not lower else (a - b)) / a if a else None
            for a, b in zip(base, candidate)]
    effect = median(gain) if None not in gain else None
    spread = (max(base) - min(base)) / median(base) if median(base) else None
    return dict(baseline=base, candidate=candidate, paired_gain=gain,
                baseline_median=median(base), candidate_median=median(candidate),
                baseline_limits=[min(base), max(base)], candidate_limits=[min(candidate), max(candidate)],
                median_gain=effect, baseline_range=spread, margin=.03,
                guards_ok=guards_ok, material=bool(guards_ok and len(base) >= 3 and
                    effect is not None and effect > max(.03, spread)))


def records(path):
    with zipfile.ZipFile(path) as archive, archive.open(path.stem + ".jsonl") as stream:
        for line in stream:
            yield json.loads(line)


def history(root):
    review = root / "OEIS-004-evidence-review-v4.zip"
    check_file(review, REVIEW)
    with zipfile.ZipFile(review) as z:
        raw = z.read("OEIS-004-sample-history.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        events = list(csv.DictReader(io.StringIO(z.read("audit-map.csv").decode())))
        payloads = {hashlib.sha256(line).hexdigest(): json.loads(line)
                    for line in z.read("records.jsonl").splitlines()}
    # Join by immutable audit identity, never by a later occurrence of the ID.
    audits = {r["data"]["audit_id"]: r["data"] for r in records(root / "02-rewrites-001.zip")}
    for event in events:
        audit = audits.pop(event["audit_id"], None)
        key = event["history_ref"]
        if not audit or not audit["audit_hash_matches"] or any(
            str(audit[k] or "") != event[k] for k in ("entry", "generation", "history_ref", "disposition")
        ):
            raise ValueError(f"inconsistent audit {event['audit_id']}")
        if key and (key not in payloads or payloads[key]["disposition"] != event["disposition"]):
            raise ValueError(f"missing or inconsistent history {key}")
    if audits:
        raise ValueError("incomplete audit map")
    return events, payloads


def check_model(model, pin):
    expected = {k: v for k, v in pin.items() if k not in ("bundle", "compact_weights_sha256")}
    if model["publication"] != expected:
        raise ValueError("model publication mismatch")
    from oeis_learn.learning import compact_weights_digest
    if compact_weights_digest(model) != pin["compact_weights_sha256"]:
        raise ValueError("tensor digest mismatch")


def inventory(root):
    summary = root / "00-summary.json"
    check_file(summary, SUMMARY)
    meta = json.loads(summary.read_bytes())
    if not meta["pin_rechecked"] or not meta["scan"]["complete"]:
        raise ValueError("incomplete publication")
    missing = []
    for row in meta["files"]:
        path = root / row["file"]
        if not path.exists() and path.name.startswith("05-model-"):
            missing.append("model")
            continue
        check_file(path, row["sha256"])
    result = dict(publication=meta["pinned"], summary_sha256=SUMMARY,
                  verified_parts=len(meta["files"]) - len(missing), missing=missing)
    if "model" in missing or not meta.get("model", {}).get("complete"):
        if "model" not in missing:
            missing.append("model")
    else:
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(root / "05-model-001.zip") as archive:
            model = Path(tmp) / meta["model"]["name"]
            model.write_bytes(archive.read(model.name + ".part0001"))
            check_file(model, meta["model"]["sha256"])
            _, weights, result["model_sha256"] = load_weights(model)
            check_model(weights, meta["pinned"])
    if (root / "OEIS-004-evidence-review-v4.zip").exists():
        events, payloads = history(root)
        result.update(review_sha256=REVIEW, events=len(events), history_keys=len(payloads),
                      without_reference=sum(not e["history_ref"] for e in events))
    else:
        missing.append("sample history")
    return result


def window(start, end):
    from oeis_learn.discovery_windows import window as measure
    return measure(start, end)


def windows(saved, live):
    for a, b in zip(saved, saved[1:]):
        if b["save_generation"] != a["save_generation"] + 1:
            raise ValueError("missing saved generation")
        window(a, b)
    head = saved[-1]
    # Logs overlap the saved interval. Use only sessions for this run beyond its pin.
    tail = [row for row in live if row["run_id"] == head["run_id"]
            and row["save_generation"] == head["save_generation"]
            and row["elapsed_seconds"] > head["elapsed_seconds"]]
    for a, b in zip([head, *tail], tail):
        window(a, b)
    return dict(saved=window(saved[0], head),
                live_tail=window(head, tail[-1]) if tail else None)


def historical_windows(root, pin, first, last):
    from oeis_learn.discovery_windows import SETTINGS
    saved, live = {}, []
    for row in records(root / "01-context-001.zip"):
        data = row["data"]
        if row["kind"] == "saved_generation" and data["location"] == "state":
            saved[data["generation"]] = data
        elif row["kind"] == "progress":
            live.append(data["metrics"])
    if saved[pin["generation"]]["digest"] != pin["checkpoint_digest"]:
        raise ValueError("checkpoint digest mismatch")
    if not 0 < first < last <= pin["generation"]:
        raise ValueError("invalid generation interval")
    endpoints = [saved[g]["metrics"] for g in range(first, last+1)]
    if any(r["run_id"] != pin["run_id"] for r in endpoints):
        raise ValueError("wrong run")
    return dict(question=9, decision="keep", reason="Historical baseline only",
                settings={k: endpoints[-1].get(k) for k in SETTINGS},
                **windows(endpoints, live if last == pin["generation"] else []))


def state_windows(state, first, last):
    """Read only completed endpoints from one consistent SQLite snapshot."""
    from contextlib import closing
    from oeis_learn.archive_reader import open_reader, publication
    from oeis_learn.discovery_windows import SETTINGS

    if not 0 < first < last:
        raise ValueError("invalid generation interval")
    with closing(open_reader(state)) as db:
        db.execute("BEGIN")
        pins = [publication(db, n) for n in range(first, last + 1)]
    return dict(question=9, decision="keep", reason="Saved counter differences only",
                evidence=dict(start=pins[0][0], end=pins[-1][0]),
                settings={k: pins[-1][1].get(k) for k in SETTINGS},
                **windows([p[1] for p in pins], []))
