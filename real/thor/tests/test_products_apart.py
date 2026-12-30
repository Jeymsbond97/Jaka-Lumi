"""The soymilk close before a box is told apart from it. Made-up points, no robot."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from vision import products                         # noqa: E402

rng = np.random.default_rng(1)


def face(x0, x1, y0, y1, n, top=62.0):
    """A front from (x0, y0) to (x1, y1), its visible part above the lip."""
    s = rng.random(n)
    return np.c_[x0 + s * (x1 - x0), y0 + s * (y1 - y0) + rng.normal(0, 2, n), rng.uniform(0, top, n)]


soy, box = face(-10, 42, 948, 950, 900), face(-50, 10, 1010, 1040, 500)
side = face(-12, -10, 950, 1012, 200)               # the soymilk's side joins the two
cam, along = np.array([0.0, 0.0, 300.0]), lambda p: p[:, 1]
p = np.vstack([soy, side, box])
whole = products.measure(p, cam, 0.0)
assert whole["width_mm"] >= products.TWO_WIDE_MM, whole
parts = products._apart(p, np.ones(len(p), bool), along(p), cam, 0.0, 60)
assert len(parts) == 2
front = products.measure(p[parts[0]], cam, 0.0)
assert 45 < front["width_mm"] < 65 and abs(front["front_mm"][0] - 16) < 6 and abs(front["front_mm"][1] - 948) < 8, front
one = np.ones(len(soy), bool)
assert products._apart(soy, one, along(soy), cam, 0.0, 60)[0] is one               # one product: as it was
wide = face(-60, 50, 948, 950, 900)
assert len(products._apart(wide, np.ones(900, bool), along(wide), cam, 0.0, 60)) == 1   # one wide box stays one
print("products apart ok")
