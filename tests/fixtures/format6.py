"""Small stopped input for the one-way importer.

The schema and five outcomes come from the two-save fixture at 02dd7c95.
Rebuild the tiny models and frozen artifacts locally. No historical runner,
worker, comparison algorithm or downloaded checkpoint is required.
"""

import hashlib
import json
import random
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import torch

from oeis_learn import _native, attribution, evidence, learning, novelty
from .catalog import projection_digest
from .publication import BRANCH, IDENTITY
from .seals import format6_rows


SCHEMA = """
PRAGMA user_version=6;
CREATE TABLE info(key TEXT PRIMARY KEY,value);
CREATE TABLE generations(id INTEGER PRIMARY KEY,format,bundle,digest,counts,summary,membership);
CREATE TABLE guests(id TEXT PRIMARY KEY,bytes);
CREATE TABLE rules(id TEXT PRIMARY KEY,guest,payload);
CREATE TABLE clean_objects(id INTEGER PRIMARY KEY,fingerprint,value);
CREATE TABLE clean_programs(id INTEGER PRIMARY KEY,structure,rule,wasm,assignment,literals,target);
CREATE TABLE clean_results(id INTEGER PRIMARY KEY,entry,program,prompt,verdict,held_out,band,stop_reason);
CREATE TABLE clean_events(id TEXT PRIMARY KEY,generation,entry,result,extra,representative);
CREATE INDEX clean_event_order ON clean_events(generation);
CREATE TABLE evidence_seals(revision,entry,structure,digest);
CREATE TABLE solution_tags(revision,entry,structure,first_solution,record);
CREATE TABLE qualification_manifests(generation INTEGER PRIMARY KEY,digest);
CREATE TABLE discovery_members(generation,entry,structure,audit_id);
CREATE TABLE proposal_templates(period,digest,generation);
"""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def identity_check(prompt, pairs):
    """Recorded identity answers on a known all-matching fixture."""
    if type(pairs) is int:
        pairs = [(i, i) for i in range(pairs)]
    n = min(len(pairs), 10_001)
    assert n >= 20 and all(i == v for i, v in pairs)
    package = json.loads(_native.frozen_package(IDENTITY, []))
    binding = dict(structure=IDENTITY, assignment=[], executable=package)
    history = dict(original=binding, guest_sha256=digest(bytes(_native.guest_bytes())),
                   version="typed-rewrite/v4", disposition="identical", trace=[], rules=[])
    ended = n == len(pairs)
    check = dict(policy="oeis-indexed-prefix/v2", entry=prompt["entry"], revision=prompt["revision"],
                 checked_indices=[str(i) for i, _ in pairs[:n]], source_id=projection_digest(pairs),
                 matched=n, executed=n, held_out=n - len(prompt["terms"]), source_end=ended,
                 projection_receipt=projection_digest(pairs[:120]), eligible=True, first_failure=None,
                 band="20-99" if n < 100 else "100-999" if n < 1000 else "1000-10001",
                 stop_reason="source_end" if ended else "cap")
    return binding, history, check


def _events(db, history, prompt, length=32, additional=0, *, occurrence=None, simplified=False):
    guest = bytes(_native.guest_bytes())
    db.execute("INSERT OR IGNORE INTO guests VALUES(?,?)", (digest(guest), guest))
    binding, lineage, passed = identity_check(prompt, length if occurrence is None else list(occurrence.pairs()))
    if passed["source_end"] and passed["matched"] < 10_001:
        passed.update(possible_extension={"index": str(length), "value": str(length)})
    failed = dict(passed, eligible=False, matched=1, executed=2, held_out=0, band=None,
                  stop_reason="mismatch", source_end=False, checked_indices=["0", "1"],
                  first_failure=dict(index="1", expected="1", actual="0", error=None))
    failed.pop("possible_extension", None)
    cutoff = str(max(40, length + 1))
    rows = [(1, BRANCH, [cutoff, "2"], passed, 1), (1, IDENTITY, [], passed, 1),
            (1, "(program (return (int 0)))", [], failed, 0),
            (2, "(program (return (add $index (int 0))))", [], passed, 1),
            (2, BRANCH, [cutoff, "1"], passed, 0)]
    rows.extend((2, BRANCH, [cutoff, str(i+3)], passed, 0) for i in range(additional))
    if occurrence is not None:
        passed.pop("possible_extension", None)
        rows = [(1, BRANCH, occurrence.offered()["assignment"], passed, int(occurrence.cursor <= 64))]
    entry, revision = prompt["entry"], prompt["revision"]
    terms = encode(prompt["terms"])
    rules = json.dumps(binding["executable"]["rules"], sort_keys=True)
    rule = digest(digest(guest) + rules)
    db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?)", (rule, digest(guest), rules))

    def store(raw):
        fp = hashlib.blake2b(raw if isinstance(raw, bytes) else raw.encode(), digest_size=16).digest()
        return db.execute("INSERT INTO clean_objects VALUES(NULL,?,?)", (fp, raw)).lastrowid

    for generation, structure, args, check, first in rows:
        package = json.loads(_native.frozen_package(structure, args))
        wasm = bytes(package["wasm"])
        original = dict(structure=structure, assignment=args, executable=package)
        if simplified and structure == IDENTITY:
            from oeis_learn import rewrite

            padded = "(program (return (add $index (int 0))))"
            selected, selection = rewrite.select_bound(padded, [], json.loads(_native.frozen_package(padded, [])),
                                                        guest, rules=_native.DISCOVERY_REWRITE_RULES)
            assert selected == original and "add-zero" in selection["trace"]
        else:
            selection = dict(lineage, original=original)
        data = encode(selection).encode()
        if occurrence is None or occurrence.outcome != "pending":
            history.execute("INSERT OR IGNORE INTO rewrites VALUES(?,?)", (digest(data), data))
        origin = dict(attribution.historical(), reference=attribution.reference(entry, structure, args))
        extra = dict(storage_format=6, origin=origin, rewrite=dict(history_ref=digest(data)))
        target = json.loads(_native.tokens(structure))
        if occurrence is not None:
            extra.update(attempt=occurrence.cursor)
            if occurrence.outcome == "pending":
                extra["rewrite"] = dict(history_ref=digest(str(occurrence.cursor)))
        payload = dict(extra, assignment=args, literals=package["literals"], target=target,
                       prompt=prompt["terms"], qualification=check)
        key = digest(encode([entry, structure, rule, digest(wasm), encode(payload)]))
        literals = encode(package["literals"])
        program = db.execute("INSERT INTO clean_programs VALUES(NULL,?,?,?,?,?,?)",
                             (store(structure), rule, store(wasm), store(encode(args)), store(literals),
                              store(encode(target)))).lastrowid
        held, band = check["held_out"], check["band"]
        result = db.execute("INSERT INTO clean_results VALUES(NULL,?,?,?,?,?,?,?)",
                            (entry, program, store(terms), store(encode(check)), held, band,
                             check["stop_reason"])).lastrowid
        db.execute("INSERT INTO clean_events VALUES(?,?,?,?,?,?)", (key, generation, entry, result, encode(extra), first))
        if first:
            db.execute("INSERT INTO discovery_members VALUES(?,?,?,?)", (generation, entry, structure, key))
            seal = digest(encode([revision, entry, structure, generation, digest(wasm), literals, rule,
                                  encode(check["checked_indices"]), band, held, terms, encode(target)]))
            db.execute("INSERT INTO evidence_seals VALUES(?,?,?,?)", (revision, entry, structure, seal))
            db.execute("INSERT INTO solution_tags VALUES(?,?,?,?,?)",
                       (revision, entry, structure, int(structure == BRANCH), encode(origin)))


def _shared_events(db, history, reader, seeds, count):
    """Reuse exactly one program/result per signed run. Only attempts change."""
    from .storage_oracle import legacy
    for event in seeds:
        _events(db, history, json.loads(reader.prompt(event.name)), occurrence=event)
    # Read the templates once. Cache the exact escaped tail for the long qualification
    # array so the 401,000-event fixture has bounded memory and construction work.
    rows = db.execute("SELECT result,extra FROM clean_events ORDER BY rowid").fetchall()
    templates = []
    for (result, extra), item in zip(rows, legacy(SimpleNamespace(db=db, history=history)), strict=True):
        entry = item["key"][2]
        binding = item["binding"]
        wasm = bytes(binding["executable"]["wasm"])
        fields = [entry, binding["structure"], item["rule"], digest(wasm), encode(item["payload"])]
        # The first keys in canonical order are assignment and attempt.
        prefix, rest = encode(fields).split(r'\"attempt\":', 1)
        tail = rest[rest.index(","):].split(r'\"rewrite\":', 1)
        templates.append((entry, result, json.loads(extra), (prefix + r'\"attempt\":').encode(),
                          (tail[0] + r'\"rewrite\":').encode(), tail[1][tail[1].index(","):].encode()))

    def repeat():
        for i in range(len(seeds), count):
            entry, result, extra, start, middle, end = templates[i % len(seeds)]
            extra["attempt"] = i+1
            rewrite = extra["rewrite"]
            if i % 40100 >= 39618:
                rewrite = dict(history_ref=digest(str(i+1)))
            identity = hashlib.sha256(start)
            identity.update(str(i+1).encode())
            identity.update(middle)
            identity.update(encode(encode(rewrite))[1:-1].encode())
            identity.update(end)
            yield identity.hexdigest(), 2, entry, result, encode(dict(extra, rewrite=rewrite)), 0

    db.executemany("INSERT INTO clean_events VALUES (?,?,?,?,?,?)", repeat())


def stopped(catalog, tmp_path, *, length=32, additional=0, shared=0, simplified=False):
    if shared:
        from itertools import islice
        from .storage import occurrences
        if shared < 64 or additional:
            raise ValueError("expected at least 64 shared occurrences")
        seeds = list(islice(occurrences("legacy"), 64))
        length = seeds[0].length
        targets = {item.name: list(item.pairs()) for item in seeds}
    else:
        targets = {"A000001": [(i, i) for i in range(length)]}
    root = catalog(targets)
    path = tmp_path / "source"
    (path / "history").mkdir(parents=True)
    (path / "writer.lock").touch()
    prompt = json.loads(_native.CatalogReader(str(root)).prompt("A000001"))
    entry, revision = prompt["entry"], prompt["revision"]
    with (closing(sqlite3.connect(path / "archive.sqlite")) as db, db,
          closing(sqlite3.connect(path / "history/lineage.sqlite")) as history, history,
          torch.random.fork_rng(devices=[])):
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO info VALUES(?,?)", [("revision", revision), ("head", "2")])
        history.execute("CREATE TABLE rewrites(id TEXT PRIMARY KEY, data BLOB)")
        if shared:
            _shared_events(db, history, _native.CatalogReader(str(root)), seeds, shared)
        else:
            _events(db, history, prompt, length, additional, simplified=simplified)
        torch.manual_seed(321)
        learner = learning.Learner("cpu")
        search = random.Random(321)
        sampling = random.Random(search.getrandbits(64))
        inputs, labels = learning.targets([json.loads(_native.tokens(IDENTITY))], "cpu")
        membership = audits = order = ""
        for n in (1, 2):
            members = db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY 1,2", (n,))
            membership = digest(f"{membership}/{n}\n" + "".join(encode(row) + "\n" for row in members))
            events = db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id", (n,))
            audits = digest(f"{audits}/{n}\n" + "".join(f"{key}/{first}\n" for key, first in events))
            for key, first in db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY rowid", (n,)):
                order = digest(f"{order}/{n}/{key}/{first}")
            db.execute("INSERT INTO qualification_manifests VALUES(?,?)", (n, audits))
            # Exercise a nonempty optimizer and real teacher-forced identity targets.
            learner.optimizer.zero_grad(set_to_none=True)
            memory, padding = learner.encoder(learner.inputs([prompt]))
            logits = learner.writer(inputs, memory, padding)
            learning.token_loss(logits, labels, torch.tensor([16 / 96])).backward()
            learner.optimizer.step()
            learner.invalidate()
            model = learner.capture()
            job = dict(cursor=1, prompt=prompt, structure=IDENTITY, subset=list(range(16)),
                       origin=attribution.origin("unknown"))
            pending = dict(learn_due=True, submitted=n - 1, worker_failures=0, parent_blocks=[],
                           parent_format="visible-parents/v1", jobs=[("fast", job)] if n == 2 else [],
                           pending_training_examples=n - 1)
            rng = dict(search=search.getstate(), learning=sampling.getstate(), torch=torch.get_rng_state(), hip=None)
            bundle = dict(format=1, archive_format=6, generation=n, revision=revision, membership_digest=membership,
                          qualification_membership=audits, admission_order=order, learner=model, rng=rng,
                          catalog_order_cursor=(entry, 0, n - 1), pending_search=pending, best_visible={},
                          random_proposals=novelty.Novelty(dict(policy="observe", version="random-novelty/v3",
                                                               template_period="fixture")).snapshot())
            filename = path / f"generation-{n:08d}.pt"
            with filename.open("wb") as stream:
                stream.write(b"OEISLEARN\0\0\0\0\1")
                torch.save(bundle, stream)
            with filename.open("rb") as stream:
                checkpoint = hashlib.file_digest(stream, "sha256").hexdigest()
            weights = learning.compact_weights_digest(model)
            counts = dict(save_generation=n, model_version=n, training_metrics=dict(optimizer_steps=n),
                          qualification_policy="oeis-indexed-prefix/v2", verified_structures=n + 1,
                          sequences_solved=1, solved_full=int(length >= 100), solved_short=int(length < 100),
                          visible_terms_matched=0,
                          compact_weights_sha256=weights, run_id="fixture", source_revision="02dd7c95",
                          catalog_revision=revision, rewrite_metrics={}, cross_target_mode="disabled",
                          trial_allocations=dict(stateful_edit_share=0.125, stateful_training_share=0.25,
                                                 reserved_recipient_slots=2),
                          qualified_entries_by_band={"20-99": int(length < 100), "100-999": int(100 <= length < 1000),
                                                     "1000-10001": int(length >= 1000)})
            if shared:
                counts.update(verified_structures=len(seeds), sequences_solved=len(seeds), solved_full=len(seeds))
                counts["qualified_entries_by_band"]["1000-10001"] = len(seeds)
            if n == 2:
                seal = format6_rows(db)
                counts["training_seal"] = digest(f"ordered-training/v1/{checkpoint}/{seal}")
            summary = dict(counts, elapsed_seconds=float(n), new_full_solves_per_hour=counts["solved_full"] * 3600 / n)
            db.execute("INSERT INTO generations VALUES(?,1,?,?,?,?,?)",
                       (n, filename.name, checkpoint, encode(counts), encode(summary), membership))
        with torch.no_grad():
            score = dict(score=evidence._probe(learner, revision), model_version=2, compact_weights_sha256=weights)
        return SimpleNamespace(catalog=root, state=path, score=score)
