"""Score ground programs with the independent serial reference."""

import json

from oeis_learn import _native

from .evaluation import _integer, _score


def visible_batch(jobs, perfect_only=False):
    rows = []
    guest = _native.guest_bytes()
    for ground, terms in jobs:
        package = _native.frozen_package(ground, [])
        answers = json.loads(_native.execute_frozen(package, guest, [i for i, _ in terms]))
        score = _score([(_integer(i), _integer(v)) for i, v in terms], answers)
        del score["outcomes"]
        rows.append((json.loads(package) if not perfect_only or score["exact"] == len(terms) else None, score))
    return json.dumps(rows)
