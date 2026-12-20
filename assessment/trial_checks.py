"""Untimed private oracles. Export only field digests and bounded counters."""

import hashlib
import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from random import Random
from time import monotonic_ns
from unittest.mock import patch

import torch

from oeis_learn import _native, learning, qualification, rewrite
from oeis_learn.learning import Learner, compact_weights_digest
from oeis_learn.writer import PAD

from .replay_sampler import observed_case, optimizer_digest, tensor_digest
from .sampler_files import write_json
from .sampler_validation import fixed_layout
from .trial_metrics import PARITY
from .trial_records import digest
from .trial_replay import attempt_id, compare


def writer_draw(model, prompts, panel, rng):
    """Keep exact, ordered choices private. Continue the current generator stream."""
    budgets = next(b for kind, _, b in fixed_layout() if kind == panel)
    batch = prompts[: len(budgets)]
    memory, padding = model.encode(batch)
    case = dict(budgets=budgets, memory=memory, padding=padding)
    sample, steps = observed_case(model.writer, case, "reference", reset=False)
    if (
        sample["error"]
        or sample["fallback"]
        or sample["backend"] != "reference"
        or sample["pending_pre_rng"] is not None
        or len(sample["programs"]) != len(budgets)
        or not steps
        or len(steps) != sample["steps"]
        or sum(len(s["draws"]) for s in steps) != sample["tokens"]
        or any(s["version"] != model.writer.version for s in steps)
    ):
        raise ValueError("incomplete writer observation or unexpected fallback")

    def states(value):
        return {k: bytes(v).hex() if v is not None else None for k, v in value.items()}

    def matrix(x):
        return [str(x.dtype), list(x.shape), [bytes(row).hex() for row in x.view(torch.uint8).tolist()]]

    return [
        dict(
            panel=panel,
            prompts=batch,
            budgets=budgets,
            version=model.writer.version,
            memory=tensor_digest(memory),
            padding=tensor_digest(padding),
            learning_rng=digest(rng.getstate()),
            start_rng=states(sample["start_rng"]),
        ),
        [
            dict(
                rows=s["rows"],
                position=s["position"],
                version=s["version"],
                scores=matrix(s["scores"]),
                mask=matrix(s["mask"]),
                probabilities=matrix(s["probabilities"]),
                draws=s["draws"],
                pre_rng=states(s["pre_rng"]),
                post_rng=states(s["rng"]),
            )
            for s in steps
        ],
        dict(programs=sample["programs"], rng=states(sample["rng"]), next_draw=sample["next_draw"]),
    ]


def update_evidence(initial, device, *, prompts=None, private=None):
    from types import SimpleNamespace

    from torch.utils._pytree import tree_map

    fields = defaultdict(list)

    class Examples:
        revision = "signed-widths"
        examples = True

        def sample_examples(self, rng, size):
            for _ in range(size):
                i = rng.randrange(19) + 1
                terms = [(str(x - 4), str((-123456789) ** x)) for x in range(i)]
                program = (
                    "(program (return $index))" if i % 2 else "(program (return (add (int 1) $index)))"
                )
                row = (str(i), (terms, json.loads(_native.tokens(program)), i * 10))
                fields["order"].append(digest(row))
                yield row

    def tensor(x):
        return str(x.dtype), list(x.shape), tensor_digest(x)

    rng = Random(731)
    state = deepcopy(initial)
    devices = [device] if device.type == "cuda" else []
    with torch.random.fork_rng(devices=devices):
        model = Learner(device)
        model.restore(state)
        # Reuse and recycle the source before consuming the first view.
        rows = [
            dict(entry=e, revision=Examples.revision, terms=p)
            for e, (p, _, _) in Examples().sample_examples(rng, 7)
        ]
        batch = model.inputs(rows)
        portable = tree_map(lambda x: x.detach().to("cpu", copy=True).to(device, copy=True), batch)
        model.inputs(rows[::-1])
        with torch.no_grad():
            torch.testing.assert_close(batch, portable, rtol=0, atol=0)
            expected = model.encoder(portable)
            torch.testing.assert_close(model.encoder(batch), expected, rtol=0, atol=0)
            fields["portable"].append(tree_map(tensor, expected))
        loss = learning.token_loss

        def observe(logits, labels, weights):
            valid = labels.ne(PAD)
            value = loss(logits, labels, weights)
            for k, x in (
                ("logits", logits[valid]),
                ("masks", valid),
                ("targets", labels),
                ("weights", weights),
                ("loss", value),
            ):
                fields[k].append(tensor(x))
            return value

        def features(module, args):
            groups, padding, scalars = args[0]
            fields["features"].append(tree_map(tensor, (groups, scalars)))
            fields["padding"].append(tensor(padding))

        # The mixed panels use captured full and singleton batches. Seed once,
        # then follow the same writer through joint updates and a warm restart.
        if prompts is None:
            prompts = [rows[i % len(rows)] for i in range(64)]
        # The private trace must retain its digest after JSON round-trip.
        prompts = [dict(p, terms=[list(pair) for pair in p["terms"]]) for p in prompts]
        torch.random.default_generator.manual_seed(95000)
        if devices:
            with torch.cuda.device(device):
                torch.cuda.manual_seed(95000)
        fields["draws"].append(writer_draw(model, prompts, "ordinary", rng))
        updates = [((8, 8, 8, 8), "singleton"), ((7,), "ordinary"), ((8, 8), "partial")]
        for i, (sizes, panel) in enumerate(updates):
            if i == 1:
                state = deepcopy(model.capture())
                # Reopen at the exact same generator state as the uninterrupted
                # continuation, excluding the fresh model's initialization.
                with torch.random.fork_rng(devices=devices):
                    expected = writer_draw(model, prompts, "tail", rng)
                    model = Learner(device)
                model.restore(state, trained=True)
                fields["restore"].append(
                    (
                        compact_weights_digest(model.capture()),
                        optimizer_digest(SimpleNamespace(learner=model)),
                    )
                )
                if fields["restore"][-1] != (fields["parameters"][-1][1], fields["moments"][-1]):
                    raise ValueError("optimizer or model drift on restore")
                restored = writer_draw(model, prompts, "tail", rng)
                if expected != restored:
                    fault = compare(expected, restored, private)
                    raise ValueError(f"writer drift on restore, case {fault['case']}")
                fields["draws"].append(restored)
            with (
                patch.object(learning, "token_loss", observe),
                model.encoder.register_forward_pre_hook(features),
            ):
                model.update(Examples(), rng, sizes)
            fields["parameters"].append((model.writer.version, compact_weights_digest(model.capture())))
            fields["moments"].append(optimizer_digest(SimpleNamespace(learner=model)))
            fields["gradients"].append([tensor(p.grad) for p in model.parameters])
            fields["draws"].append(writer_draw(model, prompts, panel, rng))
    if set(fields) != set(PARITY):
        raise ValueError("missing parity observation")
    evidence = {k: digest(v) for k, v in fields.items()}
    if private is not None:
        write_json(private / f"{evidence['draws']}.json", fields["draws"])
    return evidence


def footprint(pool, device):
    def rss(pid):
        status = Path(f"/proc/{pid}/status").read_text().splitlines()
        return int(next(line for line in status if line.startswith("VmRSS:")).split()[1]) * 1024

    return [
        rss("self"),
        sum(rss(slot.process.pid) for slot in pool.slots),
        torch.cuda.memory_allocated(device) if device.type == "cuda" else None,
    ]


def audit_check(reader, stage, key, job, evidence):
    """Recompute comparison and qualification outside the timed owner loop."""
    e = evidence
    prompt = job["prompt"]
    if (e["entry"], e["revision"], e["prompt"]) != (
        prompt["entry"],
        prompt["revision"],
        prompt["terms"],
    ):
        raise ValueError("wrong audit assignment")
    line = deepcopy(e["rewrite"])
    disposition = line["disposition"]
    original = line["original"]
    if (
        original["executable"] != job["executable"]
        or original["structure"] != job["fit"]["structure"]
        or original["assignment"] != job["fit"]["assignment"]
    ):
        raise ValueError("wrong original binding")
    proposed = line.get("proposed", original)
    changed = original["executable"] != proposed["executable"]
    mode = line["coverage"]["mode"]
    window = checked = 0
    costs = [0, 0, 0]
    guest = _native.guest_bytes()
    if changed:
        t = monotonic_ns()
        _, indices = rewrite.comparison_key(reader, e["entry"], e["revision"], line)
        prior = e["rewrite"]
        result = prior.get("comparison")
        if (
            mode not in ("fresh", "reused")
            or prior["inputs"] != line["inputs"]
            or not result
            or not rewrite.valid_comparison(result, indices)
            or result["disposition"] != disposition
            or (mode == "reused" and result["stop_reason"] == "worker_failure")
            or prior["guest_sha256"] != hashlib.sha256(guest).hexdigest()
        ):
            raise ValueError("missing or stale comparison")
        window = len(indices)
        checked = result["executed"]
        published = min(checked, line["inputs"]["published"])
        if (line["coverage"]["published"], line["coverage"]["supplemental"]) != (
            published,
            checked - published,
        ):
            raise ValueError("comparison window mismatch")
        costs[0] = monotonic_ns() - t
        t = monotonic_ns()
        actual = json.loads(
            _native.compare_frozen(
                json.dumps(original["executable"]), json.dumps(proposed["executable"]), guest, indices
            )
        )
        costs[1] = monotonic_ns() - t
        if actual != result:
            raise ValueError("stale comparison result")
    elif disposition != "identical" or mode != "identical":
        raise ValueError("missing bound pair")
    choice = proposed if disposition in ("identical", "agreement", "improvement") else original
    if any(e[k] != choice[k] for k in ("executable", "structure", "assignment")):
        raise ValueError("incorrect original fallback")
    t = monotonic_ns()
    q = dict(e["qualification"])
    q.pop("possible_extension", None)
    qualification.validate(q, e["entry"], e["revision"], e["prompt"])
    fresh = json.loads(
        reader.qualify(
            e["entry"],
            e["revision"],
            json.dumps(e["executable"]),
            guest,
            policy=q["policy"],
            prompt=e["prompt"],
        )
    )
    if q != fresh:
        raise ValueError("independent qualification mismatch")
    costs[2] = monotonic_ns() - t
    line["coverage"]["mode"] = "checked" if changed else "identical"
    identity = attempt_id(key, stage, job)
    return [
        key,
        stage,
        mode,
        disposition,
        window,
        checked,
        choice == original,
        digest([identity, line, q]),
        identity,
    ], costs
