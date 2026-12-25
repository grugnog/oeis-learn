"""Rank visible relatives from one publication, independently of qualification."""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from itertools import batched
import json
import math

from . import _native


def _prompt(prompt):
    """Keep exactly the prompt consumed by the learner, without archive metadata."""
    terms = tuple((str(i), str(value)) for i, value in prompt["terms"])
    if not 1 <= len(terms) <= 20:
        raise ValueError("expected a nonempty visible prompt")
    return dict(entry=prompt["entry"], revision=prompt["revision"], terms=terms)


def _identity(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class Donor:
    entry: str
    structure: str
    binding: str
    assignment: tuple[str, ...] = ()
    ground: str | None = None

    @property
    def key(self):
        return self.entry, self.structure, self.binding

    @property
    def id(self):
        return f"{self.entry}/{self.binding}"


class LearnedScores:
    """Pin both module parameters and writer version across every batch."""

    def __init__(self, learner):
        if learner.signature != learner.parameter_versions():
            learner.invalidate()
        self.learner = learner
        self.version = learner.writer.version
        self.signature = learner.parameter_versions()
        self.require(learner)

    def require(self, learner):
        if (learner is not self.learner or learner.writer.version != self.version
                or self.signature != learner.parameter_versions()
                or learner.encoder.training or learner.writer.training):
            raise ValueError("stale related model or training mode")

    def cosine(self, prompt, candidates):
        import torch
        from torch.nn.functional import normalize

        def pooled(batch):
            self.require(self.learner)
            memory, padding = self.learner.encode(batch)
            visible = (~padding).unsqueeze(-1)
            mean = memory.masked_fill(~visible, 0).sum(1) / visible.sum(1)
            return normalize(mean, dim=1)

        result = []
        with torch.no_grad():
            query = pooled([prompt])
            for batch in batched(candidates, 64):
                result.extend((pooled(batch) @ query.T).flatten().cpu().tolist())
        self.require(self.learner)
        return result

    def writer(self, prompt, structures):
        from .learning import related_log_probabilities

        result = []
        for batch in batched(structures, 32):
            self.require(self.learner)
            rows = [json.loads(_native.tokens(s)) for s in batch]
            result.extend(related_log_probabilities(self.learner, prompt, rows))
        self.require(self.learner)
        return result


def _ranks(scores):
    """Equal channel scores share their first rank. Repeated bindings cost no rank."""
    positions, ranks = {}, {}
    for i, (key, score) in enumerate(sorted(scores.items(), key=lambda p: (-p[1], p[0])), 1):
        if not math.isfinite(score):
            raise ValueError("non-finite related score")
        ranks[key] = positions.setdefault(score, i)
    return ranks


class RelatedSearch:
    def __init__(self, generation, membership, donors, prompts, learner=None):
        self.generation, self.membership = generation, membership
        self.learner = learner
        self.prompts = {entry: _prompt(p) for entry, p in prompts.items()}
        if any(entry != p["entry"] for entry, p in self.prompts.items()):
            raise ValueError("mismatched donor prompt")
        self.donors, self.by_entry, self.structures = {}, {}, {}
        self._insert(donors)
        self.index = _native.RelatedIndex(generation, membership, list(self.donors))
        self.prepared = False

    def _insert(self, donors):
        added = set()
        for donor in donors:
            if self.donors.setdefault(donor.key, donor) != donor:
                raise ValueError("conflicting related donor")
            self.by_entry.setdefault(donor.entry, set()).add(donor.key)
            added.add(donor.entry)
        for entry in added:
            self.structures[entry] = sorted({s for _, s, _ in self.by_entry[entry]})

    def refresh(self, generation, membership, changed, donors, prompts):
        """Replace precisely the entries touched since the pinned live generation."""
        delta = {e: _prompt(p) for e, p in prompts.items()}
        rows = {d.key: d for d in donors}
        if (not delta.keys() <= set(changed) or any(e != p["entry"] for e, p in delta.items())
                or any(d.entry not in delta or rows[d.key] != d for d in donors)):
            raise ValueError("incompatible related update")
        visible = [(e, p["terms"]) for e, p in delta.items()] if self.prepared else []
        self.index.refresh(generation, membership, list(changed), list(rows), visible)
        for entry in changed:
            self.prompts.pop(entry, None)
            self.structures.pop(entry, None)
            for key in self.by_entry.pop(entry, ()):
                del self.donors[key]
        self._insert(donors)
        self.prompts.update(delta)
        self.generation, self.membership = generation, membership

    def query(self, *, entry=None, program=None, assignment=None, target=None,
              mode="combined", group="entry", limit=20):
        """Exhaustive over distinct structures, retaining every binding as a witness."""
        if (entry is None) == (program is None) or (entry and target) or (entry and assignment is not None):
            raise ValueError("choose one entry or program, with --target only for a program")
        if limit < 1 or group not in ("entry", "program"):
            raise ValueError("invalid retrieval limit or group")
        target = entry or target
        prompt = self.prompts.get(target)
        if target and not prompt:
            raise ValueError(f"no pinned visible prompt for {target}")
        ground, omissions = None, []
        if program is not None:
            program = self.index.canonical(program)
            structures = [program]
            if assignment is not None:
                ground = _native.validate_assignment(program, list(assignment))
        else:
            structures = self.structures.get(entry, []).copy()
        if target and target not in self.by_entry:
            omissions.append(f"unsolved target {target}")
        query = dict(entry=entry, target=target, program=program, structures=structures,
                     constants=assignment, ground=ground, mode=mode, group=group)
        pool = {key: [] for key, d in self.donors.items() if d.entry != target
                and not (d.structure == program and
                         (assignment is None or tuple(assignment) == tuple(d.assignment)))}
        return self._rank(query, prompt, pool, limit, omissions, live=False)

    def live(self, prompt, proposals, *, limit=20, structures=()):
        """Select proposal witnesses only. A child always enters universal evaluation."""
        prompt = _prompt(prompt)
        if limit < 1:
            raise ValueError("invalid shortlist limit")
        entry = prompt["entry"]
        if entry in self.prompts and prompt != self.prompts[entry]:
            raise ValueError("stale visible prompt")
        if not self.prepared:
            self.index.prepare([(e, self.prompts[e]["terms"]) for e in self.by_entry])
            self.prepared = True
        own = sorted(set(structures).union(self.structures.get(entry, ())[:limit]))[:limit]
        proposals = sorted(set(proposals))[:limit]
        pool = dict(self.index.shortlist(entry, prompt["terms"], own, proposals, limit))
        query = dict(entry=entry, target=entry, structures=own or proposals,
                     mode="combined", group="entry", writer_proposals=proposals)
        report = self._rank(query, prompt, pool, limit, [], live=True)
        report["scope"].update(candidate_policy="bounded-postings/v1", per_channel=limit)
        for row in report["results"]:
            row["selection"] = self._selection(row, prompt)
        return report

    def _selection(self, row, prompt):
        signature = self.learner.parameter_versions() if self.learner is not None else None
        return _identity([self.membership, self.generation, prompt, row, signature])

    def dispatch(self, result, prompt, membership, learner, *, model_version=None):
        """Revalidate a live choice, including its prompt and exact selected binding."""
        row = result.copy()
        seal = row.pop("selection", None)
        key = row["entry"], row["structure"], row["binding"]
        if (membership != self.membership or key not in self.donors
                or model_version is not None and model_version != row["model_version"]
                or seal != self._selection(row, _prompt(prompt))
                or learner is not self.learner
                or learner is not None and
                (learner.writer.version != row["model_version"]
                 or learner.parameter_versions() != learner.signature
                 or learner.writer.training or learner.encoder.training)):
            raise ValueError("stale related selection")
        return self.donors[key]

    def _rank(self, query, prompt, pool, limit, omissions, *, live):
        locations = sorted(pool)
        structures = sorted({s for _, s, _ in locations})
        entries = sorted({e for e, _, _ in locations})
        queries = query["structures"]
        mode = query["mode"]
        channels = ("structure", "encoder", "writer") if mode == "combined" else (mode,)
        scores, structural = {}, {}
        if not queries:
            omissions.append("no structure for query")
        elif "structure" in channels:
            # One comparison per distinct donor structure, regardless of aliases.
            data = json.loads(self.index.scores(queries, structures))
            structural = dict(zip(structures, data, strict=True))
            scores["structure"] = {s: v["weighted"] for s, (_, v) in structural.items()}
        learned = None
        if "encoder" in channels or "writer" in channels:
            if prompt is None:
                omissions.append("no visible target prompt")
            elif self.learner is None:
                omissions.append("no saved model")
            if prompt is not None and self.learner is not None:
                learned = LearnedScores(self.learner)
                if "encoder" in channels:
                    neighbors = [self.prompts[e] for e in entries]
                    values = learned.cosine(prompt, neighbors)
                    scores["encoder"] = dict(zip(entries, values, strict=True))
                if "writer" in channels:
                    values = learned.writer(prompt, structures)
                    scores["writer"] = dict(zip(structures, values, strict=True))
                learned.require(self.learner)
        rankings = {k: _ranks(v) for k, v in scores.items()}
        ranked = []
        if scores:
            for key in locations:
                entry, source, binding = key
                values, ranks = {}, {}
                for channel in scores:
                    identity = entry if channel == "encoder" else source
                    values[channel] = scores[channel][identity]
                    ranks[channel] = rankings[channel][identity]
                total = self.index.fuse(list(ranks.values())) if mode == "combined" else values[mode]
                ranked.append((total, key, values, ranks))
        ranked.sort(key=lambda x: (-x[0], x[1]))
        if query["group"] == "entry":
            best = {}
            for item in ranked:
                best.setdefault(item[1][0], item)
            ranked = list(best.values())
        ties = Counter(s for s, *_ in ranked)
        version = learned.version if learned else None
        if queries and ranked and not structural:
            # Explain only the final learned rows. This comparison has no vote.
            selected = sorted({key[1] for _, key, *_ in ranked[:limit]})
            data = json.loads(self.index.scores(queries, selected))
            structural = dict(zip(selected, data, strict=True))
        rows = []
        for i, (score, key, values, ranks) in enumerate(ranked[:limit], 1):
            donor = self.donors[key]
            source = donor.structure
            witness = dict(shared=[], differences=[])
            if source in structural:
                index, parts = structural[source]
                witness = json.loads(self.index.witness(queries[index], source))
                witness["query_structure"] = queries[index]
                if "structure" in scores:
                    values.update({k: parts[k] for k in ("body", "updates", "idf")})
            ground = _native.validate_assignment(source, list(donor.assignment), donor.ground)
            rows.append(dict(rank=i, entry=donor.entry, id=donor.id, binding=donor.binding,
                             structure=source, constants=list(donor.assignment), ground=ground,
                             score=score, scores=values, ranks=ranks, tied=ties[score] > 1,
                             contributions={k: 1 / (1 + v) for k, v in ranks.items()}
                             if mode == "combined" else {mode: score},
                             signals=pool[key] if live else list(scores), witness=witness,
                             model_version=version))
        feature, ranking = self.index.policies()
        scope = dict(exhaustive=not live, shortlist=len(locations) if live else None,
                     bindings=len(locations), distinct_structures=len(structures),
                     entries=len(entries), membership=self.membership, limit=limit,
                     fewer_than_requested=len(rows) < limit)
        return dict(format="oeis-related/v1", query=query, generation=self.generation,
                    model=dict(version=version, digest=None, encoder="cosine of visible mean",
                               writer="mean raw log probability including EOS, excluding BOS and padding"),
                    feature_policy=feature, rank_policy=dict(version=ranking,
                        fusion="sum of 1/(1+rank), first rank 1, ties share rank",
                        ties=["entry", "structure", "binding"]),
                    available_signals=list(scores), omissions=omissions, scope=scope,
                    results=rows, evidence={})


def _program_file(path):
    from pathlib import Path

    raw = Path(path).read_text(encoding="utf-8").strip()
    if raw.startswith("("):
        return raw, None
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) - {"structure", "assignment"}
            or not isinstance(data.get("structure"), str)):
        raise ValueError("expected a structure and optional assignment")
    assignment = data.get("assignment")
    if "assignment" in data and (not isinstance(assignment, list)
                                  or any(not isinstance(x, str) for x in assignment)):
        raise ValueError("expected canonical decimal strings in assignment")
    return data["structure"], assignment


def _archive_donors(db, snapshot, entries=None):
    """Load current witnesses, optionally just a membership delta.

    A rule policy is part of evaluation identity, not binding identity.
    Tie-break equivalent support exactly as compact.refresh_example does.
    """
    donors, prompts, receipts = {}, {}, {}
    bindings = {}
    where = "" if entries is None else "WHERE c.entry IN (SELECT value FROM json_each(?))"
    args = () if entries is None else (json.dumps(list(entries)),)
    for entry, evaluation, verdict, raw in db.execute(f"""
            SELECT c.entry, v.evaluation, c.verdict, s.prompt
            FROM current_support c JOIN recipient_verdicts v ON v.id=c.verdict
            JOIN fitted_evaluations e ON e.id=v.evaluation
            JOIN recipient_sources s ON s.entry=c.entry {where}
            ORDER BY c.entry,c.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding""", args):
        if evaluation not in bindings:
            revision, encoded, policy = db.execute(
                "SELECT revision,binding,policy FROM fitted_evaluations WHERE id=?", (evaluation,)).fetchone()
            if revision != snapshot["revision"]:
                raise ValueError("incompatible related revision")
            binding = json.loads(encoded)
            name = binding["structure"]
            assignment = binding["assignment"]
            key = bytes(_native.binding_identity(name, assignment,
                        json.dumps(binding["executable"]), _native.guest_bytes()))
            expected = bytes(_native.evaluation_identity(key, snapshot["snapshot"], policy))
            if evaluation != _native.identity_digest(expected):
                raise ValueError("wrong related binding identity")
            bindings[evaluation] = name, _native.identity_digest(key), tuple(assignment)
        structure, key, constants = bindings[evaluation]
        donor = Donor(entry, structure, key, constants)
        if donors.setdefault(donor.id, donor) != donor:
            raise ValueError("conflicting related binding")
        receipts.setdefault(donor.id, verdict)
        if entry not in prompts:
            prompts[entry] = dict(entry=entry, revision=snapshot["revision"], terms=json.loads(raw))
    return list(donors.values()), prompts, receipts


def live_membership(archive, generation):
    # One publisher exclusively owns this in-process projection. Its monotonic
    # generation invalidates live rows. Saved queries still check all sealed roots.
    return _identity(["related-live/v1", archive.snapshot["snapshot"], archive.publisher.epoch, generation])


def live_search(archive, learner, generation, search=None):
    membership = live_membership(archive, generation)
    changed = archive.publisher.changed_entries(search.generation) if search is not None else None
    donors, prompts, receipts = _archive_donors(archive.db, archive.snapshot, changed)
    if archive.publisher.generation != generation:
        raise ValueError("membership changed during refresh")
    if search is None:
        search = RelatedSearch(generation, membership, donors, prompts, learner)
        search.receipts = receipts
    else:
        replaced = [search.donors[key].id for entry in changed for key in search.by_entry.get(entry, ())]
        search.refresh(generation, membership, changed, donors, prompts)
        for identity in replaced:
            del search.receipts[identity]
        search.receipts.update(receipts)
    return search


def saved_search(args):
    from contextlib import closing
    from pathlib import Path
    import re

    from . import archive_reader, matching
    from .publication import Publisher
    from .state import RecoveryPoints

    target = args.entry or args.target
    if target is not None and not re.fullmatch("A[0-9]{6}", target):
        raise ValueError("invalid OEIS ID")
    program, assignment = _program_file(args.program) if args.program else (None, None)
    points = RecoveryPoints(args.state)
    record, _ = points.record(args.generation, require_learner=False)
    configuration = record["inputs"]["configuration"]
    directory = Path(args.state) / "prompts"
    manifest = matching.read_projection(directory, expected=configuration["snapshot"])
    catalog = Path(args.catalog)
    reader = _native.CatalogReader(str(catalog))
    before = matching._inputs(catalog)
    if (reader.revision != manifest["revision"]
            or matching._digest(catalog / "inventory.sqlite") != manifest["inventory"]
            or manifest["objects"] != (matching._digest(catalog / "result.json")
                                       if "result.json" in before else None)
            or matching._inputs(catalog) != before):
        raise ValueError("catalog differs from the pinned publication")
    roots = record["inputs"]["roots"]
    from .checkpoint_pages import readable
    with readable(points.root / record["work"]) as path, closing(archive_reader.immutable_image(path)) as db:
        snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
        publisher = Publisher(db, snapshot, epoch)
        if snapshot != manifest["snapshot"] or publisher.verify() != roots:
            raise ValueError("wrong related publication roots")
        donors, prompts, receipts = _archive_donors(db, manifest)
        if target is not None:
            ranges = configuration["visible"]
            if ranges["projection"] != manifest["visible"]:
                raise ValueError("wrong query projection")
            with matching.open_ranges(directory, ranges) as path:
                terms = _native.CatalogIndex(path, ranges["digest"]).prompt(target)
            if not terms:
                raise ValueError(f"unavailable target {target}")
            prompt = dict(entry=target, revision=manifest["revision"], terms=terms)
            if target in prompts and _prompt(prompts[target]) != _prompt(prompt):
                raise ValueError("stale archived visible prompt")
            prompts[target] = prompt
        learner, digest = (None, None)
        if target and args.mode != "structure":
            learner, digest, _ = points.scoring_model(record)
        index = RelatedSearch(args.generation, roots["membership"], donors, prompts, learner)
        report = index.query(entry=args.entry, target=args.target, program=program,
                             assignment=assignment, mode=args.mode, group=args.group, limit=args.limit)
        report["catalog"] = {k: manifest[k] for k in ("revision", "snapshot", "split", "visible")}
        report["scope"].update(archive=record["work"], epoch=epoch, membership_generation=roots["generation"])
        report["model"].update(digest=digest,
                               segment=points.scoring_path(record).name if digest else record["learner"])
        # The only qualification reads in the ranking path come after final top-k.
        for result in report["results"]:
            receipt = publisher.verdict(receipts[result["id"]], supporting_only=True)
            check = receipt["check"]
            report["evidence"][result["id"]] = dict(
                verdict=receipt["id"], source=receipt["source"], policy=receipt["qualification"],
                matched=check["matched"], held_out=check["held_out"], stop_reason=check["stop_reason"])
        return report
