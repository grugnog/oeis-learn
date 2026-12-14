"""Offline writer evaluation on CPU. No Run, optimizer steps or live archive."""
import torch

from oeis_learn import encoder


CHUNKS = {"index", "value", "delta"}
MASKS = {
    "intact": set(),
    **{name: {name} for name in ("index", "value", "delta", "signs", "sizes",
                                 "magnitude", "differences", "residues", "valuations", "position")},
    "chunks": CHUNKS,
    "signs_sizes": {"signs", "sizes"},
    "exact": CHUNKS | {"signs", "sizes"},
    "scale": {"magnitude", "signs", "sizes"},
    "changes": {"delta", "differences"},
    "modular": {"residues", "valuations"},
    "order": {"index", "position"},
}


def masked_forward(model, batch, disabled):
    """Mirror Encoder.forward on the frozen layers, before each feature's fusion.

    Never substitute raw zero integers. Zero has its own learned byte and
    valuation representations and a nonzero cosine phase.
    """
    groups, padding, s = batch
    magnitude = model.magnitude(s[..., 6:7])
    if "magnitude" in disabled:
        magnitude = torch.zeros_like(magnitude)
    angles = s[..., 9:25] * model.phase_scale
    phases = torch.stack((angles.sin(), angles.cos()), -1).flatten(-2)
    if "residues" in disabled:
        phases.zero_()
    modulo = model.modulo(phases)
    buckets = model.valuations(s[..., 25:].long() + model.valuation_offsets).flatten(-2)
    if "valuations" in disabled:
        buckets.zero_()
    differences = s[..., 7:9]
    if "differences" in disabled:
        differences = torch.zeros_like(differences)
    change = model.difference(torch.cat((differences, buckets), -1))
    gamma, beta = model.film_modulo(modulo).chunk(2, -1)
    fused = (1 + gamma) * magnitude + beta
    gamma, beta = model.film_difference(change).chunk(2, -1)
    fused = model.fusion_norm((1 + gamma) * fused + beta)

    pooled = model.chunks.pool(groups, s.shape[:2])
    for i, name in enumerate(("index", "value", "delta")):
        if name in disabled:
            pooled[..., i, :].zero_()
    signs_sizes = s[..., :6].clone()
    if "signs" in disabled:
        signs_sizes[..., ::2] = 0
    if "sizes" in disabled:
        signs_sizes[..., 1::2] = 0
    inputs = torch.cat((pooled.flatten(-2), signs_sizes), -1)
    x = fused + model.chunk_gate.sigmoid() * model.chunk_projection(inputs)
    if "position" not in disabled:
        x = x + encoder.positions(x.size(1), x.size(2), x.device)
    x = model.sequence(x, src_key_padding_mask=padding)
    return model.final_norm(x).masked_fill(padding[..., None], 0), padding


@torch.no_grad()
def memory(learner, prompts, mask):
    if mask not in MASKS:
        raise ValueError(f"unknown encoder mask {mask}")
    # Live prepared rows and memories are keyed only by revision and ID.
    learner.prepared.clear()
    learner.memories.clear()
    batch = encoder.features(prompts, "cpu")
    if mask == "intact":
        return learner.encoder(batch)
    return masked_forward(learner.encoder, batch, MASKS[mask])
