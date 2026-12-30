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


_TABLES = """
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
"""

SCHEMA = _TABLES + "CREATE TABLE proposal_templates(period,digest,generation);"

# Match the format-6 search keys and WITHOUT ROWID template membership on
# sizing inputs. Other controls deliberately allow damaged or duplicate rows.
_SAMPLE_SCHEMA = _TABLES + """
CREATE INDEX clean_object_lookup ON clean_objects(fingerprint);
CREATE UNIQUE INDEX program_key ON clean_programs(structure,rule,wasm,assignment,literals,target);
CREATE UNIQUE INDEX result_key ON clean_results(entry,program,prompt,verdict);
CREATE INDEX clean_event_generation ON clean_events(generation,id,representative);
CREATE INDEX clean_event_entry ON clean_events(entry,generation);
CREATE INDEX clean_event_result ON clean_events(result);
CREATE UNIQUE INDEX seal_key ON evidence_seals(revision,entry,structure);
CREATE UNIQUE INDEX tag_key ON solution_tags(revision,entry,structure);
CREATE UNIQUE INDEX member_key ON discovery_members(generation,entry,structure);
CREATE UNIQUE INDEX member_structure ON discovery_members(entry,structure);
CREATE UNIQUE INDEX current_member_audit ON discovery_members(audit_id);
CREATE INDEX discovery_member_order ON discovery_members(generation);
CREATE TABLE proposal_templates(period TEXT,digest TEXT,generation INTEGER,
                                PRIMARY KEY(period,digest)) WITHOUT ROWID;
"""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def audit_digest(previous, generation, identities):
    digest = hashlib.sha256(f"{previous}/{generation}\n".encode())
    for identity, representative in identities:
        digest.update(f"{identity}/{int(representative)}\n".encode())
    return digest.hexdigest()


def template_sample_size(events):
    """Global templates have no per-event key. Use the stopped inventory's observed ratio."""
    return round(events * 34_837_741 / 29_970_545)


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


def _events(db, history, prompt, length=32, additional=0, *, occurrence=None, simplified=False,
            generation=1, pool=None, optional=False, loop=False, repeat_binding=False):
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
    if loop:
        from .admission import _LOOP
        rows[3] = (2, _LOOP, [], passed, 1)
    rows.extend((2, BRANCH, [cutoff, str(i+3)], passed, 0) for i in range(additional))
    if occurrence is not None:
        passed.pop("possible_extension", None)
        first = pool is not None or occurrence.cursor <= 64
        rows = [(generation, BRANCH, occurrence.offered()["assignment"], passed, int(first))]
    entry, revision = prompt["entry"], prompt["revision"]
    terms = encode(prompt["terms"])

    def store_rules(package):
        rules = json.dumps(package["rules"], sort_keys=True)
        rule = digest(digest(guest) + rules)
        db.execute("INSERT OR IGNORE INTO rules VALUES(?,?,?)", (rule, digest(guest), rules))
        return rule

    default_rule = store_rules(binding["executable"])

    def store(raw):
        if pool is not None and raw in pool:
            return pool[raw]
        fp = hashlib.blake2b(raw if isinstance(raw, bytes) else raw.encode(), digest_size=16).digest()
        ref = db.execute("INSERT INTO clean_objects VALUES(NULL,?,?)", (fp, raw)).lastrowid
        if pool is not None:
            pool[raw] = ref
        return ref

    for generation, structure, args, check, first in rows:
        # Two distinct frozen evaluations can support one assignment.
        repeated = repeat_binding and structure == BRANCH and args == [cutoff, "1"]
        if repeated:
            args = [cutoff, "2"]
        package = json.loads(_native.frozen_package(structure, args))
        rule = default_rule
        if repeated:
            package["rules"]["fuel"] -= 1
            rule = store_rules(package)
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
        if optional and first:
            extra.update(attempt=dict(cursor=generation, model_version=generation-1),
                         threshold_observations=[dict(position=-3, matched=2)], rebuild_input=dict(version=1),
                         loop_witness={"start": "-2", "sample": "é"}, loop_witness_policy=None)
        target = json.loads(_native.tokens(structure))
        if occurrence is not None:
            extra.update(attempt=occurrence.cursor)
            if occurrence.outcome == "pending":
                extra["rewrite"] = dict(history_ref=digest(str(occurrence.cursor)))
        payload = dict(extra, assignment=args, literals=package["literals"], target=target,
                       prompt=prompt["terms"], qualification=check)
        key = digest(encode([entry, structure, rule, digest(wasm), encode(payload)]))
        literals = encode(package["literals"])
        fields = store(structure), rule, store(wasm), store(encode(args)), store(literals), store(encode(target))
        program = pool.get(fields) if pool is not None else None
        if program is None:
            program = db.execute("INSERT INTO clean_programs VALUES(NULL,?,?,?,?,?,?)", fields).lastrowid
            if pool is not None:
                pool[fields] = program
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


def _shared_events(db, history, reader, seeds, count, generations):
    """Reuse exactly one program/result per signed run. Only attempts change."""
    from .storage_oracle import legacy
    # Keep the original two-generation stress control unchanged. The sample
    # shares clean objects and programs as well as results and history.
    pool = {} if generations > 2 else None

    def generation(i):
        if pool is None:
            return 1 if i < len(seeds) else 2
        return 1+i*generations//count

    for event in seeds:
        _events(db, history, json.loads(reader.prompt(event.name)), occurrence=event,
                generation=generation(event.cursor-1), pool=pool)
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
            yield identity.hexdigest(), generation(i), entry, result, encode(dict(extra, rewrite=rewrite)), 0

    db.executemany("INSERT INTO clean_events VALUES (?,?,?,?,?,?)", repeat())


def waiting_probe(db, bundle):
    """Restore the original winner snapshot, with one waiting record per loop winner."""
    import base64
    import zlib

    from oeis_learn import format6
    policy = "visible-loop/v2"
    winners = {}
    for entry, structure, audit, rule, assignment, prompt, target, verdict, extra in db.execute("""
        SELECT e.entry,s.value,e.id,p.rule,a.value,q.value,t.value,v.value,e.extra
        FROM clean_events e JOIN clean_results r ON r.id=e.result
        JOIN clean_programs p ON p.id=r.program JOIN clean_objects s ON s.id=p.structure
        JOIN clean_objects a ON a.id=p.assignment JOIN clean_objects q ON q.id=r.prompt
        JOIN clean_objects t ON t.id=p.target JOIN clean_objects v ON v.id=r.verdict
        ORDER BY e.generation,e.rowid"""):
        q, terms, tokens = json.loads(verdict), json.loads(prompt), json.loads(target)
        if not q["eligible"]:
            continue
        key = entry, structure
        rank = [-q["matched"], len(tokens), assignment, audit]
        if key not in winners or rank[:3] < winners[key][0][2][:3]:
            signature = digest(encode([entry, structure, rule, json.loads(assignment), terms, q["policy"]]))
            tags = json.loads(extra)["origin"]
            tags.setdefault("reference", attribution.reference(entry, structure, json.loads(assignment)))
            row = [entry, structure, rank, terms, tokens, q["held_out"], q["band"], json.dumps(tags, sort_keys=True)]
            winners[key] = row, signature
    block = [row for row, _ in winners.values()]
    for row in block[1:]:
        if row[0] == block[0][0] and row[3] == block[0][3]:
            row[3] = None
    records = [[row[0], row[1], row[2][-1], signature, None, 0, False]
               for row, signature in winners.values() if "(loop " in row[1]]
    bundle["training_snapshot"] = dict(policy=format6.training_policy(),
                                       generation=bundle["generation"], revision=bundle["revision"],
                                       rows=[base64.b64encode(zlib.compress(encode(block).encode())).decode()])
    bundle["loop_pool"] = dict(policy=policy, records=records)


def _train(learner, prompt, inputs, labels):
    # Exercise a nonempty optimizer and real teacher-forced identity targets.
    learner.optimizer.zero_grad(set_to_none=True)
    memory, padding = learner.encoder(learner.inputs([prompt]))
    logits = learner.writer(inputs, memory, padding)
    learning.token_loss(logits, labels, torch.tensor([16 / 96])).backward()
    learner.optimizer.step()
    learner.invalidate()
    return learner.capture()


def _write_bundle(path, bundle):
    filename = path / f"generation-{bundle['generation']:08d}.pt"
    with filename.open("xb") as stream:
        stream.write(b"OEISLEARN\0\0\0\0\1")
        torch.save(bundle, stream)
    with filename.open("rb") as stream:
        return filename.name, hashlib.file_digest(stream, "sha256").hexdigest()


def stopped(catalog, tmp_path, *, length=32, additional=0, shared=0, simplified=False, sample=None,
            optional=False, customize=None, loop=False, strategy_metrics=None, repeat_binding=False):
    generations = 2
    if sample is not None:
        from .storage import sample_seeds
        if sample not in ("balanced", "skewed") or shared < 1069 or additional or simplified:
            raise ValueError("invalid signed sample")
        seeds = list(sample_seeds(skew=sample == "skewed"))
        generations = 45
    elif shared:
        from itertools import islice
        from .storage import occurrences
        if shared < 64 or additional:
            raise ValueError("expected at least 64 shared occurrences")
        seeds = list(islice(occurrences("legacy"), 64))
    if shared:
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
        db.executescript(_SAMPLE_SCHEMA if sample else SCHEMA)
        db.executemany("INSERT INTO info VALUES(?,?)", [("revision", revision), ("head", str(generations))])
        history.execute("CREATE TABLE rewrites(id TEXT PRIMARY KEY, data BLOB)")
        if shared:
            _shared_events(db, history, _native.CatalogReader(str(root)), seeds, shared, generations)
        else:
            _events(db, history, prompt, length, additional, simplified=simplified, optional=optional,
                    loop=loop, repeat_binding=repeat_binding)
        torch.manual_seed(321)
        learner = learning.Learner("cpu")
        search = random.Random(321)
        sampling = random.Random(search.getrandbits(64))
        inputs, labels = learning.targets([json.loads(_native.tokens(IDENTITY))], "cpu")
        membership = audits = order = ""
        period = digest(sample)[:32] if sample else "fixture"
        observer = novelty.Novelty(dict(policy="observe", version="random-novelty/v3", template_period=period))
        template_count = template_sample_size(shared) if sample else 6 if optional else 0
        for n in range(1, generations+1):
            for i in range(observer.template_count, template_count*n//generations):
                key = digest(f"{period}/{i}")
                db.execute("INSERT INTO proposal_templates VALUES(?,?,?)", (period, key, n))
                observer.template_sum += novelty.template_term(period, key)
                observer.template_count += 1
            members = db.execute("SELECT entry,structure FROM discovery_members WHERE generation=? ORDER BY 1,2", (n,))
            membership = digest(f"{membership}/{n}\n" + "".join(encode(row) + "\n" for row in members))
            events = db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY id", (n,))
            audits = audit_digest(audits, n, events)
            for key, first in db.execute("SELECT id,representative FROM clean_events WHERE generation=? ORDER BY rowid", (n,)):
                order = digest(f"{order}/{n}/{key}/{first}")
            db.execute("INSERT INTO qualification_manifests VALUES(?,?)", (n, audits))
            model = _train(learner, prompt, inputs, labels)
            job = dict(cursor=1, prompt=prompt, structure=IDENTITY, subset=list(range(16)),
                       origin=attribution.origin("unknown"))
            pending = dict(learn_due=True, submitted=n - 1, worker_failures=0, parent_blocks=[],
                           parent_format="visible-parents/v1", jobs=[("fast", job)] if n == generations else [],
                           pending_training_examples=n - 1)
            rng = dict(search=search.getstate(), learning=sampling.getstate(), torch=torch.get_rng_state(), hip=None)
            bundle = dict(format=1, archive_format=6, generation=n, revision=revision, membership_digest=membership,
                          qualification_membership=audits, admission_order=order, learner=model, rng=rng,
                          catalog_order_cursor=(entry, 0, n - 1), pending_search=pending, best_visible={},
                          random_proposals=observer.snapshot())
            if n == generations and customize:
                customize(db, bundle)
            filename, checkpoint = _write_bundle(path, bundle)
            weights = learning.compact_weights_digest(model)
            counts = dict(save_generation=n, model_version=n, training_metrics=dict(optimizer_steps=n),
                          qualification_policy="oeis-indexed-prefix/v2", verified_structures=n + 1,
                          sequences_solved=1, solved_full=int(length >= 100), solved_short=int(length < 100),
                          visible_terms_matched=sum(bundle["best_visible"].values()),
                          compact_weights_sha256=weights, run_id="fixture", source_revision="02dd7c95",
                          catalog_revision=revision, rewrite_metrics={}, cross_target_mode="disabled",
                          trial_allocations=dict(stateful_edit_share=0.125, stateful_training_share=0.25,
                                                 reserved_recipient_slots=2),
                          qualified_entries_by_band={"20-99": int(length < 100), "100-999": int(100 <= length < 1000),
                                                     "1000-10001": int(length >= 1000)})
            if strategy_metrics is not None:
                counts["strategy_metrics"] = strategy_metrics
            if shared:
                solved, = db.execute("SELECT count(*) FROM discovery_members WHERE generation<=?", (n,)).fetchone()
                counts.update(verified_structures=solved, sequences_solved=solved, solved_full=solved)
                band = "100-999" if sample else "1000-10001"
                counts["qualified_entries_by_band"][band] = solved
            if n == generations:
                seal = format6_rows(db)
                counts["training_seal"] = digest(f"ordered-training/v1/{checkpoint}/{seal}")
            summary = dict(counts, elapsed_seconds=float(n), new_full_solves_per_hour=counts["solved_full"] * 3600 / n)
            db.execute("INSERT INTO generations VALUES(?,1,?,?,?,?,?)",
                       (n, filename, checkpoint, encode(counts), encode(summary), membership))
        with torch.no_grad():
            score = dict(score=evidence._probe(learner, revision), model_version=generations, compact_weights_sha256=weights)
        return SimpleNamespace(catalog=root, state=path, score=score)
