"""robot/kinematics.ik_many gives ik()'s own answers (no robot): .venv/bin/python tests/test_kinematics_many.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robot import kinematics as K

rng = np.random.default_rng(1)
found = 0
for n in range(12):
    j = [rng.uniform(-90, 90), rng.uniform(-120, -40), rng.uniform(-120, 0), *rng.uniform(-90, 90, 3)]
    target = K.pose(j)
    if n % 4 == 3:
        target[0] += 1500.0                                  # out of reach
    seeds = [[a + d for a, d in zip(j, rng.uniform(-60, 60, 6))] for _ in range(20)]
    many = K.ik_many(target, seeds)
    for seed, got in zip(seeds, many):
        one = K.ik(target, seed)
        assert (one is None) == (got is None), (n, one, got)
        if one is not None:
            found += 1
            assert np.abs((np.array(one) - got + 180.0) % 360.0 - 180.0).max() < 0.01, (one, got)
assert found > 50
inside = [K.pose([rng.uniform(-170, 170), rng.uniform(-200, 20), rng.uniform(-150, 150), *rng.uniform(-180, 180, 3)])
          for _ in range(3000)] + [K.pose([rng.uniform(-170, 170), rng.uniform(-200, 20), rng.uniform(-6, 6),
                                           *rng.uniform(-180, 180, 3)]) for _ in range(3000)]
assert not any(K.out_of_reach(p) for p in inside)             # nothing the arm can do is ever called out of reach
far = K.pose([0.0, -90.0, -30.0, 0.0, 60.0, 0.0])
assert K.out_of_reach([far[0] + 1500.0, *far[1:]])
print("ik_many ok", found)
