"""Reproduce the fixed CPython draw probe. No performance observations."""
from hashlib import sha256
import platform
from random import Random

cases = 0
dig = sha256()
for n in (1, 2, 5, 8, 9, 20, 21, 22, 64, 84, 85, 86, 1000, 10001, 100000):
    positions = list(range(n))
    for seed in range(32):
        baseline = Random(seed)
        trial = Random(seed)
        for step in range(4):
            reference = [(p, baseline.choice(list(range(1 + p % 7)))) for p in
                         baseline.sample(positions, min(8,n))]
            candidate = [(p, trial.choice(range(1 + p % 7))) for p in trial.sample(range(n), min(8,n))]
            assert reference == candidate and trial.getstate() == baseline.getstate(), (n,seed,step)
            dig.update(str((n,seed,step,reference,trial.getstate())).encode("ascii"))
            cases += 1
print(platform.python_version(), cases, dig.hexdigest())
