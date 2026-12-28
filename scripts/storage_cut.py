"""Inspect private direct-import receipts. No live state or deployment authority."""

from collections import Counter
import hashlib
import json
import math
import re

from scripts.profile_workload import is_digest

INVALID = (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError, OverflowError, AttributeError, OSError)
REFERENCE = "14ddde5e363f8194d209e4d03cd57ccc47c42614"
PRODUCER = "f722d1cff84a35fea53fdba78beb99e1e11f473d"


def _natural(value):
    if type(value) is not int or value < 0:
        raise ValueError("missing or invalid count")
    return value


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("ambiguous evidence")
    return fields


def _document(directory, digest):
    """Private reports and receipts are adjacent, content-addressed JSON documents."""

    if not is_digest(digest):
        raise ValueError("invalid evidence")
    path = directory / (digest + ".json")
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing evidence")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("changed evidence")
    return json.loads(raw, object_pairs_hook=_unique_fields)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _receipts(directory, report, increase, allocated):
    """Bind accounting inputs. A reviewer verifies the measurements and attribution."""
    from oeis_learn.evidence_records import MAX_GROUPS, MAX_ROWS

    src, dst, refs = report["source"], report["target"], report["evidence"]
    review = report["review"]
    if (review["proofs"] != "verified" or review["findings"] != [] or not _text(review["uncertainty"])
            or increase and not _text(review["raw_increase"])):
        return False

    geometry = dst["geometry"]
    rows, groups = _natural(geometry["rows"]), _natural(geometry["shard_groups"])
    replicas = dst["replicas"]
    if (not 0 < rows <= MAX_ROWS or not 0 < groups <= MAX_GROUPS or not _text(dst["engine"])
            or not isinstance(replicas, list) or len(replicas) != 2 or not all(map(is_digest, replicas))):
        return False

    def receipt(kind, key=None):
        obj = _document(directory, refs[kind] if key is None else key)
        if (obj["kind"] != kind or obj["source_inventory"] != src["inventory"]
                or obj["target_root"] != dst["target_root"] or obj["build"] != dst["build"]
                or obj["catalog"] != src["catalog"] or obj["geometry"] != geometry
                or obj["policy"] != dst["policy"] or obj["engine"] != dst["engine"]):
            raise ValueError("unmatched receipt")
        return obj

    for side, layout, build in (("source", "format6", src["producer"]), ("target", dst["layout"], dst["build"])):
        empty = receipt(side)
        if side == "source":
            required = {"archive", "lineage"} if src["graph"]["history"] else {"archive"}
            optional = ()
        else:
            required, optional = {"active", "manifest"}, ("dictionary", "journal", "index")
        if (empty["revision"] != build or empty["layout"] != layout or _natural(empty["events"]) != 0
                or allocated(empty, required, optional) != report["fixed"][side]):
            return False

    order = receipt("exports")
    if (order["source"] != src["graph"]["order"] or order["target"] != dst["order"]
            or _natural(order["events"]) != dst["events"] or not is_digest(order["decisions"])):
        return False

    manifest = receipt("manifest")
    if manifest["files"] != dst["files"] or manifest["layout"] != dst["layout"] or manifest["replicas"] != replicas:
        return False
    total = 0
    segments = [row for row in dst["files"] if row["role"] == "segment"]
    for row, shard in zip(segments, manifest["shards"], strict=True):
        # A Parquet file has leading and trailing magic plus a footer length.
        if (row["length"] <= 12 or row["sha256"] != shard["sha256"] or _natural(shard["first"]) != total+1
                or not 0 < len(shard["groups"]) <= groups
                or not all(0 < _natural(n) <= rows for n in shard["groups"])
                or _natural(shard["records"]) != sum(shard["groups"])):
            return False
        total += shard["records"]
    if segments and total != dst["events"]:
        return False

    for slot, key in enumerate(replicas):
        replica = receipt("replica", key)
        if (replica["verified"] != "verified" or _natural(replica["slot"]) != slot
                or replica["files"] != report["copies"][slot]):
            return False
    peaks = receipt("peaks")
    if (peaks["devices"] != report["devices"] or peaks["replicas"] != replicas
            or not {"installation", "cold_restore", "next_save"}.issubset(peaks["included"])):
        return False
    if not report["facts"]:
        return "facts" not in refs
    facts = receipt("facts")
    return (facts["facts"] == report["facts"] and facts["decisions"] == order["decisions"]
            and facts["method"] in ("objects", "paired_sizing") and review["attribution"] == "verified"
            and is_digest(facts["encoding"]) and is_digest(facts["attribution"]))


def direct_storage(report, directory=None):
    """Recompute SC-002 from matched inventories. Physical space has no evidence allowance."""

    from scripts.profile_storage import fingerprint

    hold = dict(decision="inconclusive", reason="incomplete or unmatched direct import")
    try:
        src, dst = report["source"], report["target"]
        graph = src["graph"]
        n = _natural(graph["events"])
        if (not n or graph["unreferenced"] != {} or not src["producer"] or not src["catalog"]
                or src["inventory"] != fingerprint({k: v for k, v in src.items() if k != "inventory"})
                or dst["source_inventory"] != src["inventory"]
                or dst["route"] != ["format6", "direct", "installed"]
                or src["format"] != 6 or src["publication"]["archive_format"] != 6
                or src["publication"]["source_revision"] != src["producer"]
                or src["publication"]["catalog_revision"] != src["catalog"] or dst["catalog"] != src["catalog"]
                or dst["format"] != 10 or dst["layout"] not in ("sqlite", "parquet")
                or dst["direct"] is not True or dst["indexes"] is not True
                or not dst["policy"] or _natural(dst["events"]) != n or dst["order"] != graph["order"]
                or not all(map(is_digest, (src["source"], src["template_digest"], dst["order"], dst["target_root"])))
                or any(src[key] != dst[key] for key in ("source", "period", "templates", "template_digest"))):
            return hold

        devices = set()
        inodes = set()

        def allocated(image, required, optional=()):
            counts = {}
            total = 0
            for row in image["files"]:
                key = _natural(row["device"]), _natural(row["inode"])
                if key in inodes or not is_digest(row["sha256"]) or not _natural(row["length"]):
                    raise ValueError("duplicated or invalid asset")
                devices.add(key[0])
                inodes.add(key)
                if not _natural(row["allocated"]) or not key[1]:
                    raise ValueError("missing allocation or inode")
                total += row["allocated"]
                name = row["role"]
                counts[name] = counts.get(name, 0) + 1
                if counts[name] > 1 and name not in ("segment", "dictionary", "journal", "index"):
                    raise ValueError("duplicate asset")
            if not required.issubset(counts) or set(counts) - required - set(optional):
                raise ValueError("unmatched inventory")
            return total

        original = allocated(src, {"archive", "lineage"} if _natural(graph["history"]) else {"archive"})
        required = {"active", "manifest"}
        if dst["layout"] == "parquet":
            required.add("segment")
        # Slot zero is the installed discovery cut. Charge its files once.
        optional = ("dictionary", "journal", "index")
        installed = allocated(dst, required, optional)
        first, second = report["copies"]
        if [f for f in first if f["role"] != "learner"] != dst["files"]:
            return hold
        allocated({"files": [f for f in first if f["role"] == "learner"]}, {"learner"})
        allocated({"files": second}, required | {"learner"}, optional)
        # The next save can change mutable data, markers and learner state.
        # Every sealed segment must still have its own identical second copy.
        def segments(files):
            return [(f["length"], f["sha256"]) for f in files if f["role"] == "segment"]
        if segments(first) != segments(second):
            return hold
        overlap = Counter()
        for f in first:
            overlap[f["device"]] += f["allocated"]
        after = overlap.copy()
        for f in second:
            after[f["device"]] += f["allocated"]
        d6 = original - _natural(report["fixed"]["source"])
        d10 = installed - _natural(report["fixed"]["target"])
        if d6 <= 0 or d10 <= 0 or not _receipts(directory, report, d10 > d6, allocated):
            return hold
        facts = set()
        extra = attributed = 0
        for row in report["facts"]:
            if (row["kind"] not in ("coverage", "mismatch", "obligation") or row["root"] != dst["target_root"]
                    or not is_digest(row["digest"]) or row["digest"] in facts):
                return hold
            facts.add(row["digest"])
            attributed += _natural(row["allocated"])
            extra += min(row["allocated"], _natural(row["encoded"]))
        if attributed > d10:
            return hold

        margins, seen = [], set()
        for dev in report["devices"]:
            ident = _natural(dev["device"])
            if ident in seen:
                return hold
            seen.add(ident)
            peak, save = _natural(dev["peak"]), _natural(dev["next_save"])
            scratch, next_scratch = _natural(dev["scratch"]), _natural(dev["save_scratch"])
            free, reserve = _natural(dev["free"]), _natural(dev["reserve"])
            single = _natural(dev["indivisible"])
            if peak < overlap[ident] + scratch or save < after[ident] + next_scratch:
                return hold
            need = max(peak, save)
            if not need and not single and any(f["device"] == ident for f in src["files"]):
                continue  # Stopped inputs on a separate, read-only volume.
            if not 0 < single <= need or reserve < max((free+9)//10, 2*single):
                return hold
            margins.append(free - reserve - need)
        if devices - seen:
            return hold
        fits = d10 - extra <= d6 and min(margins) >= 0
        return dict(decision="within margin" if fits else "regression",
                    original_bytes=original, installed_bytes=installed, d6=d6, d10=d10, extra=extra, events=n,
                    source_per_event=d6/n, target_per_event=d10/n, extra_per_event=extra/n,
                    raw=d10/d6, adjusted=(d10-extra)/d6, margins=margins)
    except INVALID:
        return hold


def engine_review(scope, directory):
    """Bind the choice of engine family independently of layout, codec and worker count."""
    pins = scope["migration"]
    review = _document(directory, pins["engine_review"])
    control = review["control"]
    family = pins["engine"]
    replacing = family != "python"
    if (family not in ("python", "native") or scope["native_import"] is not replacing
            or scope["reference"] != REFERENCE or review["reference"] != dict(engine="python", build=REFERENCE)
            or review["candidate"] != dict(engine=family, build=scope["builds"]["importer"])
            or review["layout"] != pins["layout"] or control["layout"] != pins["layout"]
            or control["engine"] != "python" or not re.fullmatch("[a-f0-9]{40}", control["build"])
            or review["disposition"] != ("replace" if replacing else "retain")
            or not all(_text(review[k]) for k in ("by", "rationale"))):
        raise ValueError("unmatched importer disposition")
    return review


def _provenance(directory, cut, name, parent):
    """Samples have their own envelopes. Compare exclusions in the parent's key space."""
    src = cut["source"]
    graph = src["graph"]
    p = _document(directory, cut["evidence"]["provenance"])
    if (p["kind"] != name or p["inventory"] != src["inventory"] or p["publication"] != src["publication"]
            or p["catalog"] != src["catalog"] or not re.fullmatch("[0-9a-f]{40}", p["revision"])
            or not is_digest(src["publication"]["checkpoint_digest"])):
        raise ValueError("wrong publication")
    if name == "fixture":
        if (p["generator"] != "scripts.storage_peak.sample" or src["producer"] != "02dd7c95"
                or src["catalog"] != "pinned-fixture" or graph["events"] != 401000 or graph["missing"] != 4820
                or any(graph[k] != 64 for k in ("programs", "representatives", "results"))):
            raise ValueError("wrong long-position fixture")
    elif name == "full":
        if (p["generator"] != "scripts.profile_storage.format6_inventory"
                or src["producer"] not in (PRODUCER, PRODUCER[:8]) or src["publication"]["generation"] != 48
                or src["catalog"] == "pinned-fixture" or graph["events"] != 29970545
                or graph["results"] != 3540593 or src["templates"] != 34837741):
            raise ValueError("changed stopped population needs a new review")
    else:
        if (p["generator"] != "fixtures.format6_cut.capture" or src["producer"] != "diagnostic"
                or p["parent"] != parent["inventory"] or p["parent_publication"] != parent["publication"]
                or src["publication"]["generation"] != parent["publication"]["generation"]
                or src["catalog"] != parent["catalog"] or graph["events"] >= parent["graph"]["events"]):
            raise ValueError("unmatched extraction")
        for key, n in (("rows", graph["events"]), ("results", graph["results"]), ("templates", src["templates"])):
            selected, excluded = p["selection"][key], p["calibration"][key]
            if (not n or not excluded or not isinstance(selected, list) or not isinstance(excluded, list)
                    or not all(map(is_digest, selected)) or not all(map(is_digest, excluded))
                    or len(selected) != n or len(set(selected)) != n or set(selected).intersection(excluded)):
                raise ValueError("missing or overlapping selection")
        return p["calibration"]


def direct_review(scope, record, directory=None):
    """One host-side review for the actual conversion, shared by both accelerator reviews."""

    try:
        from scripts.profile_storage import fingerprint
        from oeis_learn.migration_capacity import IMPORT_PHASES

        pins = scope["migration"]
        if (record["version"] != 2 or record["build"] != scope["builds"]["importer"]
                or record["combined"] != scope["builds"]["combined"] or not record["held_out"]):
            return False
        review = record["layout_review"]
        if (pins["layout"] not in ("sqlite", "parquet") or review[pins["layout"]] != "selected"
                or review["sqlite" if pins["layout"] == "parquet" else "parquet"] != "excluded"
                or review["duckdb"] not in ("selected", "excluded", "unavailable")):
            return False
        if record["engine_review"] != pins["engine_review"]:
            return False
        engine_review(scope, directory)
        unique = set()
        full = record["full"]["source"]
        exclusions = None
        cuts = [("fixture", record["fixture"]), ("full", record["full"])]
        cuts.extend(("held_out", cut) for cut in record["held_out"])
        for name, cut in cuts:
            src, dst = cut["source"], cut["target"]
            current = _provenance(directory, cut, name, full)
            if name == "held_out":
                if exclusions is not None and current != exclusions:
                    return False
                exclusions = current
            if (src["source"] in unique or dst["layout"] != pins["layout"] or dst["policy"] != pins["policy"]
                    or dst["engine"] != pins["engine"] or dst["geometry"] != pins["geometry"]
                    or dst["build"] != record["build"] or direct_storage(cut, directory)["decision"] != "within margin"):
                return False
            unique.add(src["source"])
        if any(full[k] != pins[k] for k in ("producer", "catalog", "source", "inventory")):
            return False
        clocks = record["duration"]
        phases = set(IMPORT_PHASES)
        seconds = clocks["seconds"]
        if (len(clocks["included"]) != len(phases) or set(clocks["included"]) != phases
                or set(seconds) != phases or not all(
                    type(t) in (float, int) and 0 < t < math.inf for t in seconds.values())
                or not all(type(clocks[k]) in (float, int) and 0 <= clocks[k] < math.inf
                           for k in ("machine_seconds", "first_cold_restore_seconds", "approval_wait"))
                or seconds["cold_restore"] != clocks["first_cold_restore_seconds"]
                or not math.isclose(sum(seconds.values()), clocks["machine_seconds"])):
            return False
        installed = record["full"]["target"]
        exports = _document(directory, record["full"]["evidence"]["exports"])
        expected = dict(source_inventory=full["inventory"], build=record["build"], combined=record["combined"],
                        catalog=full["catalog"], decisions=exports["decisions"], timing=fingerprint(clocks),
                        cut=fingerprint(record["full"]), outcome="verified")
        expected.update({k: installed[k] for k in
                         ("engine", "layout", "geometry", "target_root", "policy", "order", "replicas")})
        for name in ("direct", "recovery", "order", "rollback"):
            proof = _document(directory, record["proofs"][name])
            if proof["kind"] != name or any(proof[k] != value for k, value in expected.items()):
                return False
        return True
    except INVALID:
        return False
