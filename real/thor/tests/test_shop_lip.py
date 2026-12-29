"""The shelf's front edge seen askew is taken whole (no camera): .venv/bin/python tests/test_shop_lip.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vision import products

rng = np.random.default_rng(3)
for deg in (-9.0, -4.0, 0.0, 2.5, 6.0):
    a = np.radians(deg)
    d, side = np.array([np.sin(a), np.cos(a)]), np.array([np.cos(a), -np.sin(a)])
    def wall(x0, x1, depth, z0, z1, n):
        x, z = rng.uniform(x0, x1, n), rng.uniform(z0, z1, n)
        return np.column_stack([x[:, None] * side + (depth + rng.normal(0, 1.0, n))[:, None] * d, z])
    p = np.vstack([wall(-180, 220, 778, -62, -14, 4000), wall(-215, -185, 830, -400, 300, 400),   # the front, a post,
                   wall(-400, 400, 1080, -300, 400, 3000)])                                      # the wall behind
    lip = {"kind": "lip", "z_mm": -14.0, "near_mm": 778.0, "dir": [float(v) for v in d], "side_mm": [-59.0, 221.0]}
    got = products._whole(lip, p)
    assert abs(got["side_mm"][0] + 176) < 8 and abs(got["side_mm"][1] - 216) < 8, (deg, got["side_mm"])
    assert abs(got["near_mm"] - 778) < 2 and np.dot(got["dir"], d) > 0.9999 and got["z_mm"] == -14.0, (deg, got)
print("shop lip ok")
