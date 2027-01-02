"""Deterministic signed, colliding prompts with distinct verification ends."""
from .admission import proposal


def entries():
    result = {f"A{j:06}": [(i, i + (i == 60 and j % 2)) for i in range(-8, 80 + j)]
              for j in range(1, 6)}
    result["A000006"] = [(i, i + (i == 7)) for i in range(3, 61, 2)]
    result["A000007"] = [(i, -1) for i in range(-2, 50)]
    return result
