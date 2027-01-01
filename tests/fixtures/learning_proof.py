"""Read a private learner and prove its next deterministic update."""

import hashlib


def torch_state(device):
    import torch
    return torch.get_rng_state(), (torch.cuda.get_rng_state(device) if torch.device(device).type == "cuda" else None)


def learner_proof(learner, rng, view, first, last):
    """On a private, disposable writer only. Never publish the look-ahead step."""
    from fixtures.storage_oracle import digest
    from oeis_learn.training_snapshot import learning_step

    chain = hashlib.sha256()
    for n in range(first, last+1):
        step = learning_step(view._db, n)
        if not step or step["step"] != n:
            raise ValueError("missing ordered support receipt")
        chain.update(bytes.fromhex(digest(step)))
    saved = learner.capture()
    result = dict(learning=digest(saved), optimizer=digest(saved["optimizer"]),
                  rng=digest(rng.getstate()), version=saved["version"], draws=chain.hexdigest(),
                  torch_rng=digest(torch_state(learner.device)))
    if not learner.update(view, rng, (8, 8)):
        raise ValueError("missing next deterministic update")
    result["next_step"] = digest([learning_step(view._db, last+1), learner.capture(),
                                  rng.getstate(), torch_state(learner.device)])
    return result
