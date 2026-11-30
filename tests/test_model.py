import torch

from oeis_learn.encoder import Encoder, features
from oeis_learn.writer import BOS, Writer


def test_index_and_padding_reach_writer():
    torch.manual_seed(3)
    encoder, writer = Encoder().eval(), Writer().eval()
    a = {"terms": [("-2", "8"), ("1", "-5")]}
    b = {"terms": [("4", "8"), ("7", "-5")]}
    long = {"terms": [(str(i), str(i)) for i in range(5)]}
    with torch.no_grad():
        memory, pad = encoder(features([a, b], "cpu"))
        assert not torch.allclose(memory[0], memory[1])
        padded, mask = encoder(features([a, long], "cpu"))
        ids = torch.tensor([[BOS, 3, 7], [BOS, 3, 7]])
        full = writer(ids, memory, pad)
        together = writer(ids, padded, mask)
        torch.testing.assert_close(full[0], together[0], atol=3e-5, rtol=3e-5)
        initial, cache = writer.prefill(ids[:, :1], memory, pad)
        steps = [initial[:, 0]] + [writer.decode_step(ids[:, i], cache) for i in (1, 2)]
        torch.testing.assert_close(full, torch.stack(steps, 1), atol=3e-5, rtol=3e-5)


def test_residues_and_prime_valuation_buckets_match_the_donor():
    from oeis_learn import _native

    raw, length, s = features([{"terms": [("-1", "-45"), ("2", "0")]}], "cpu")
    primes = _native.primes()
    assert s[0, 0, 10:26].int().tolist() == [-45 % p for p in primes]
    assert s[0, 0, 26:28].int().tolist() == [2, 1]
    assert s[0, 1, 26:].int().tolist() == [32] * 16
    encoder = Encoder()
    phases = s[0, 0, 10:26] * encoder.phase_scale
    torch.testing.assert_close(
        phases.sin(),
        torch.sin(2 * torch.pi * torch.tensor([-45 % p / p for p in primes])),
    )
    assert "phase_scale" not in dict(encoder.named_parameters())

def test_mixed_width_chunk_work_and_gradients():
    large = "-" + "9" * 4200
    rows = [{"terms": [(str(i), large if b == 7 and i == 19 else "0")
                       for i in range(20)]} for b in range(8)]
    groups, mask, scalar = features(rows, "cpu")
    allocated = sum(lengths.numel() for _, _, lengths in groups)
    occupied = sum(int(lengths.count_nonzero()) for _, _, lengths in groups)
    assert allocated < 2 * occupied < 2500
    assert scalar[-1, -1, 3] == -1 and not mask.any()
    encoder = Encoder()
    memory, _ = encoder((groups, mask, scalar))
    single, _ = encoder(features(rows[-1:], "cpu"))
    torch.testing.assert_close(memory[-1], single[0], atol=3e-5, rtol=3e-5)
    memory[-1, -1, 0].backward()
    assert encoder.chunks.bytes.weight.grad.abs().sum() > 0

