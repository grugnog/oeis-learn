"""Audit syntax before freezing the rule trials. Comparison reads are verifier-only.

The survey requires only exploration outcomes. The reserve command requires a
separate immutable registration with the exact candidate list, static guards,
guest, limits and cohort receipt. Never use the survey as equivalence evidence.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import time
import zipfile

from inputs import Export, check, rows
from panels import INSPECTED, SEEDS
from sources import PANEL
from verification import RECEIPT

OLD = "bbdefdabddedc60cdf7dca97f234fafd45618a457ca61b3d015642db7bf56ca5"


def parse(source):
    stack = [[]]
    for token in re.findall(r"\(|\)|[^ ()]+", source):
        if token == "(":
            stack.append([])
        elif token == ")":
            node = tuple(stack.pop())
            stack[-1].append(node)
        else:
            stack[-1].append(token)
    if len(stack) != 1 or len(stack[0]) != 1 or stack[0][0][0] != "program":
        raise ValueError("invalid writer")
    return stack[0][0]


def walk(node):
    if isinstance(node, tuple):
        yield node
        for child in node[1:]:
            yield from walk(child)


def reads(node):
    return {n[1] for n in walk(node) if n[0] == "get"}


def absolute(node):
    if isinstance(node, tuple) and node[0] == "select":
        x, zero = node[3], ("int", "0")
        return node == ("select", ("lt", x, zero), ("sub", zero, x), x)
    return False


def syntax(source):
    program = parse(source)
    flags = {"rows"}
    nodes = list(walk(program))
    loops = [n for n in nodes if n[0] == "loop"]
    if loops:
        flags.add("loop")
    if any(len(loop) == 4 and loop[3][0] == "set" and not reads(loop[3][2]) for loop in loops):
        flags.add("single_invariant")
    if any(n[0] == "select" and n[2] == n[3] for n in nodes):
        flags.add("equal_arms")
    if any(map(absolute, nodes)):
        flags.add("absolute")
    mentioned = {n[1] for n in nodes if n[0] in ("get", "set", "loop")}
    if any(n[0] == "local" and n[1] not in mentioned for n in nodes):
        flags.add("unused")
    if len(program) > 2:
        tail, result = program[-2:]
        if tail[0] == "set" and tail[1].startswith("$c") and tail[1] not in reads(result):
            flags.add("trailing")
            expr = tail[2]
            if expr[0] == "to_control" and absolute(expr[1]):
                flags.add("trailing_abs")
            if not reads(expr) and any(n[0] in ("loop", "set") and n[2] == expr for n in program[1:-2]):
                flags.add("dominated")
    return flags


def exploration(programs):
    """Reproduce measurements.md. Consult only structural links on held-out rows."""
    parent, selected = {}, []

    def root(s):
        parent.setdefault(s, s)
        while parent[s] != s:
            parent[s] = parent[parent[s]]
            s = parent[s]
        return s

    for row in programs:
        source = row["structure"]
        for side in ("original", "proposed"):
            if bound := row["rewrite"].get(side):
                parent[root(source)] = root(bound["structure"])
        if row["partition"] == "explore":
            selected.append(row)
    outside = {root(s) for s in parent if sha256(s.encode()).digest()[0] < 51}
    return (r for r in selected if root(r["structure"]) not in outside)


def normalize(binding, rules):
    from oeis_learn import _native

    n = json.loads(_native.normalize(binding["structure"], rules, binding["assignment"]))
    if n["assignment"] != [binding["assignment"][i] for i in n["slot_map"]]:
        raise ValueError("changed slot assignment")
    return n


def extra_strata(records):
    """Examine syntax on archived rejections independently of trial outcomes."""
    groups = defaultdict(Counter)
    for row in records:
        history = row["rewrite"]
        if history["disposition"] in ("rejected", "inconclusive"):
            stop = (history.get("comparison") or {}).get("stop_reason") or "unavailable"
            groups[stop].update(syntax(row["structure"]))
        if row["entry"] in ("A195390", "A047383", "A001477"):
            groups[row["entry"]].update(syntax(row["structure"]))
    return groups


def survey(data, older, sources):
    """Count overlaps, plus real writer bits for the narrow dominated-store subset."""
    from oeis_learn import _native

    rules = list(_native.REWRITE_RULES)
    without = {r: [n for n in rules if n != r] for r in ("literal-neutral", "control-literal")}
    stats = defaultdict(Counter)
    unique = set()
    bits = Counter()
    with zipfile.ZipFile(sources) as archive:
        report = json.loads(archive.read("sources.json"))
    require_freeze(RECEIPT, digest(report))
    available = {e for e, value in report["entries"].items() if re.fullmatch("[0-9a-f]{64}", value)}
    named = sorted(INSPECTED | {"A005843"})
    for row in exploration(data.programs()):
        program = row["structure"]
        original = row["rewrite"]["original"]
        uniform = "uniform" in row["sampled"]
        stats["prior"][row["rewrite"]["disposition"]] += 1
        labels = ["all", "parameters" if row["assignment"] else "slot_free",
                  "source_in_panel" if row["entry"] in available else "no_panel_source"]
        if uniform:
            labels.append("uniform")
        if row["entry"] in named:
            labels.append(row["entry"])
        unique.add((program, tuple(row["assignment"])))
        flags = syntax(program)
        full = normalize(original, rules)
        reference = (full["structure"], full["assignment"], full["slot_map"])
        if reference[:2] != (program, row["assignment"]):
            flags.add("changed_selection")
        for name, subset in without.items():
            variant = normalize(original, subset)
            if reference != (variant["structure"], variant["assignment"], variant["slot_map"]):
                flags.add("without_" + name)
            if full["trace"] != variant["trace"]:
                flags.add("trace_without_" + name)
        if uniform and "dominated" in flags:
            shortened = program[:program.rindex(" (set ")] + program[program.rindex(" (return "):]
            bits["before"] += _native.program_bits(program, row["assignment"])
            bits["after"] += _native.program_bits(shortened, row["assignment"])
        for label in labels:
            stats[label].update(flags)

    prior = {}
    for sample in rows(check(older, OLD)):
        binding = sample["data"]
        prior[binding["structure"], tuple(binding["assignment"])] = binding
        stats["older"]["records"] += 1
    for binding in prior.values():
        selected = normalize(binding, rules)
        stats["older"].update(syntax(selected["structure"]))
        stats["older"]["renormalized"] += selected["structure"] != binding["structure"]
    return dict(groups=stats, named_without_exploration=sorted(set(named) - stats.keys()),
                distinct_bindings=len(unique), dominated_bits=bits,
                prior_and_named=extra_strata(exploration(data.programs())))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def require_freeze(expected, actual):
    if expected != actual:
        raise ValueError("different frozen identity")


def discovery_trials():
    from oeis_learn import _native

    rules = list(_native.DISCOVERY_REWRITE_RULES)
    return [[rule] for rule in sorted(set(rules) - set(_native.REWRITE_RULES))] + [rules]


def registration(*, original=False):
    from oeis_learn import _native

    here = Path(__file__).resolve()
    crate = here.parents[3] / "crates/oeis-core/src"
    code = [*sorted((crate / "simplify").glob("*.rs")), crate / "comparison.rs",
            crate / "lowering.rs", crate / "runtime.rs", here, here.with_name("rewrite_receipt.py"),
            crate / "runtime/budget.rs", here.parents[3] / "src/oeis_learn/rewrite.py"]
    trials = list(_native.TRIAL_REWRITE_RULES)
    isolated = [[rule] for rule in trials]
    interactions = [
        ["dominated-store", "invariant-store"],
        ["bound-conversion", "same-arm", "repeated-term"],
        ["control-literal", "literal-neutral", "disjoint-literals"],
    ]
    result = dict(panel=PANEL, sources=RECEIPT, seeds=list(SEEDS),
                projection="fe875be2043819502f38a61b2c5853d9f9133ac31a28ca6d8554858315b5a09a",
                policy="study-comparison/v1", version=_native.TRIAL_REWRITE_VERSION,
                trials=isolated + interactions + [trials],
                start="archived selected program and recorded assignment",
                recipients="origin plus union of visible hits on both sides",
                representative="first 128 entries by seed 8 and first bound row per entry",
                reserved="entire connected reserve", pairing="all published input indices",
                fallback=["inconclusive", "rejected", "missing", "unresolved"],
                criteria=dict(safety="zero changes of value, invalid operation or lost return",
                              resource="equal limits and complete windows, record actual recoveries",
                              adoption="each cohort must exercise the change with complete evidence "
                                       "and independently established donor benefit",
                              failure="retain original and recheck any implicated rule with pairing restored",
                              probes="no supplemental credit"),
                guest=sha256(_native.guest_bytes()).hexdigest(),
                limits=json.loads(_native.frozen_package("(program (return $index))", []))["rules"],
                code={str(p.relative_to(here.parents[3])): sha256(p.read_bytes()).hexdigest() for p in code})
    if original:
        selection = "first 12 by original 8 hash plus first trace witnesses"
        result.update(version=_native.DISCOVERY_REWRITE_VERSION, trials=discovery_trials(),
                      start="pre-rewrite original", representative=selection, reserved=selection,
                      seeds=[8], criteria=dict(scope="diagnostic only, no adoption decision"))
    return result


def cohort(data, split, name):
    require_freeze(PANEL, digest(split))
    wanted = set(split["panels"][name])
    if name == "representative":
        first = {}
        for i, row in enumerate(data.programs()):
            if i in wanted:
                first.setdefault(row["entry"], (i, row))
        for entry in sorted(first, key=lambda e: sha256(("8 " + e).encode()).digest())[:128]:
            yield first[entry]
    elif name == "reserved":
        yield from ((i, r) for i, r in enumerate(data.programs()) if i in wanted)
    else:
        raise ValueError("unknown confirmation cohort")


def open_sources(directory, index, parts):
    """Materialize study-only metadata around each independently pinned raw file."""
    from contextlib import closing
    import sqlite3

    from inputs import REVISION
    from verification import coverage, originals
    from oeis_learn import _native

    with zipfile.ZipFile(min(parts)) as archive:
        report = json.loads(archive.read("sources.json"))
    require_freeze(RECEIPT, digest(report))
    (directory / "snapshot.json").write_text(json.dumps({"commit": REVISION}))
    files = set()
    with closing(sqlite3.connect(directory / "inventory.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
            CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
        """)
        for entry, raw in originals(parts, report["entries"], receipt=RECEIPT):
            prompt = index.prompt(entry)
            count = coverage(raw, prompt)
            oid = sha256(raw).hexdigest()
            (directory / oid).write_bytes(raw)
            indices, values = zip(*prompt, strict=True)
            metadata = json.dumps(dict(offset=int(indices[0])))
            row = dict(aid=entry, status="PROCESSED", indices=indices, values=values,
                       available_terms=count, reasons=["table"], bfile=dict(oid=oid), raw_path=oid)
            db.execute("INSERT INTO entries VALUES(?, 'study', ?, '[]', NULL)", (entry, metadata))
            db.execute("INSERT INTO processed VALUES(?,?)", (entry, json.dumps(row)))
            files.add(entry)
    return _native.CatalogReader(str(directory)), files


def binding(source, values):
    from oeis_learn import _native

    return dict(structure=source, assignment=values,
                executable=json.loads(_native.frozen_package(source, values)))


def visible(index, origin, bound):
    work = index.start(bound["structure"], bound["assignment"], json.dumps(bound["executable"]), [origin])
    while True:
        delta = json.loads(work.advance(256))
        if delta["complete"] or not delta["new_calls"]:
            break
    if len(delta["survivors"]) + delta["unresolved"] + delta["excluded"] != 400794:
        raise ValueError("incomplete comparison recipient search")
    return set(delta["survivors"]), delta["unresolved"], json.loads(work.stats())


def compared(reader, index, original, candidate, recipient, rules):
    from inputs import REVISION

    context = json.dumps(["study-comparison/v1", rules, index.projection])
    work = reader.comparison_window(recipient, REVISION, index.prompt(recipient),
                                    json.dumps(original), json.dumps(candidate), context, [])
    while True:
        evidence = json.loads(work.advance(4096))
        if evidence["complete"]:
            return evidence


def run_pairs(index, reader, files, records, registration, output):
    """Keep an independent per-pair log outside Git and emit aggregate data only."""
    from oeis_learn import _native

    metrics = defaultdict(Counter)
    for number, row in records:
        entry = row["entry"]
        if index.prompt(entry) != list(map(tuple, row["prompt"])):
            raise ValueError("wrong visible split")
        original = None
        for rules in registration["trials"]:
            name = "+".join(rules)
            stats = metrics[name]
            stats["rows"] += 1
            result = normalize(row, rules)
            if (result["structure"], result["assignment"]) == (row["structure"], row["assignment"]):
                continue
            if original is None:
                original = binding(row["structure"], row["assignment"])
                before, unresolved, left = visible(index, entry, original)
            changed = binding(result["structure"], result["assignment"])
            after, pending, right = visible(index, entry, changed)
            stats.update(changed=1, unresolved=unresolved + pending, visible_gained=len(after - before),
                         visible_lost=len(before - after), visible_fuel_before=left["fuel_used"],
                         visible_fuel_after=right["fuel_used"], before_bytes=len(original["executable"]["wasm"]),
                         after_bytes=len(changed["executable"]["wasm"]),
                         before_bits=_native.program_bits(row["structure"], row["assignment"]),
                         after_bits=_native.program_bits(result["structure"], result["assignment"]))
            accepted = not (unresolved or pending)
            recipients = before | after | {entry}
            stats["recipient_pairs"] += len(recipients)
            missing = sorted(recipients - files)
            stats["missing"] += len(missing)
            accepted &= not missing
            identity = dict(row=number, origin=entry, rules=rules, original=original,
                            proposed=changed, trace=result["trace"], missing=missing,
                            before=sorted(before), after=sorted(after), unresolved=[unresolved, pending])
            output.write(json.dumps(identity, separators=(",", ":")) + "\n")
            for recipient in sorted(recipients & files):
                start = time.thread_time_ns()
                evidence = compared(reader, index, original, changed, recipient, rules)
                stats["guard_cpu_ns"] += time.thread_time_ns() - start
                stats[evidence["disposition"]] += 1
                stats["published"] += evidence["published"]
                stats["observed_recoveries"] += int(bool(evidence["first_recovery"]))
                stats["dual_exhaustions"] += int(bool(evidence["first_inconclusive"]))
                if evidence["first_difference"]:
                    a, b = (evidence["first_difference"][s]["outcome"] for s in ("original", "replacement"))
                    stats["difference_" + a + "_to_" + b] += 1
                accepted &= evidence["disposition"] in ("agreement", "improvement")
                payload = dict(row=number, recipient=recipient, rules=rules, evidence=evidence)
                output.write(json.dumps(payload, separators=(",", ":")) + "\n")
            stats["kept_original" if not accepted else "complete_agreement_or_recovery"] += 1
        output.flush()
    return dict(metrics)


def check_selection(row, rules):
    """Regenerate the candidate with the live, verifier-blind selection API."""
    from inputs import REVISION
    from oeis_learn import _native
    from oeis_learn.rewrite import select_bound
    original = binding(row["structure"], row["assignment"])
    chosen, lineage, _, _ = select_bound(dict(entry=row["entry"], revision=REVISION),
                                         **original, guest=_native.guest_bytes(), rules=rules)
    result = normalize(row, rules)
    require_freeze(chosen, binding(result["structure"], result["assignment"]))
    require_freeze(lineage["trace"], result["trace"])


def original_panel(data, split, name):
    """Fixed hash sample plus one witness per active switch, before verifier access."""
    trials = discovery_trials()
    rules = trials[-1]
    switches = [rule for rule, in trials[:-1]]
    records = [(i, dict(row, **row["rewrite"]["original"])) for i, row in cohort(data, split, name)]
    records.sort(key=lambda pair: sha256(f"original 8 {pair[0]}".encode()).digest())
    seen = set()
    for rank, (i, row) in enumerate(records):
        trace = set(normalize(row, rules)["trace"]) & set(switches)
        for rule in switches:
            if rule not in seen and rule in normalize(row, [rule])["trace"]:
                trace.add(rule)
        if rank < 12 or trace - seen:
            for trial in trials:
                check_selection(row, trial)
            yield (i, row), trials
            seen.update(trace)


def confirm(args):
    import tempfile

    from oeis_learn import _native, matching

    expected = registration(original=args.original)
    require_freeze(expected, json.loads(args.freeze.read_bytes()))
    split = json.loads(args.panel.read_bytes())
    receipt = json.loads((args.index / "receipt.json").read_bytes())
    require_freeze(expected["projection"], receipt["projection"])
    with matching.open_ranges(args.index, receipt) as path, tempfile.TemporaryDirectory() as temporary:
        index = _native.CatalogIndex(path, receipt["digest"])
        reader, files = open_sources(Path(temporary), index, args.parts)
        if args.original:
            panel = list(original_panel(Export(args.export), split, args.cohort))
            selected = [row for row, _ in panel]
            require_freeze(expected["trials"], panel[0][1])
        else:
            selected = cohort(Export(args.export), split, args.cohort)
        with args.log.open("x") as log:
            return run_pairs(index, reader, files, selected, expected, log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    ops = parser.add_subparsers(dest="command", required=True)
    describe = ops.add_parser("survey")
    for arg in ("export", "older", "sources"):
        describe.add_argument(arg, type=Path)
    lock = ops.add_parser("freeze")
    lock.add_argument("output", type=Path)
    lock.add_argument("--original", action="store_true", help="register the original-input v6 diagnostic")
    paired = ops.add_parser("compare")
    for arg in ("freeze", "panel", "index", "export", "log"):
        paired.add_argument(arg, type=Path)
    paired.add_argument("cohort", choices=("representative", "reserved"))
    paired.add_argument("parts", nargs="+", type=Path)
    paired.add_argument("--original", action="store_true", help="start at the pre-rewrite input for v6")
    args = parser.parse_args()
    if args.command == "survey":
        result = survey(Export(args.export), args.older, args.sources)
    elif args.command == "freeze":
        frozen = registration(original=args.original)
        with args.output.open("x") as f:
            json.dump(frozen, f, indent=2, sort_keys=True)
        result = dict(registration=digest(frozen))
    else:
        result = confirm(args)
    print(json.dumps(result, sort_keys=True))
