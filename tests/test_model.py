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
