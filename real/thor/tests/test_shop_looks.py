"""Self-check of the products' kept looks (vision/products.py learn, find_by_looks, room; tasks/shop.py _torso_find).
No robot: python tests/test_shop_looks.py"""
import tempfile
from pathlib import Path

import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from tasks import fetch, shop
from vision import products

shop.shop_pick.camera_ahead = lambda: None          # never the real hand camera

products.TAUGHT_FILE = Path(tempfile.mkdtemp()) / "p.json"
LIP = {"kind": "lip", "z_mm": 0.0, "near_mm": 680.0, "dir": [0.0, 1.0], "far_mm": 970.0}


def hist(**bins):
    h = np.zeros(products.HUE_BINS * products.SAT_BINS * products.VAL_BINS)
    for k, v in bins.items():
        h[int(k[1:])] = v
    return list(h / h.sum())


def thing(x, y, h, w=46.0, tall=60.0, rnd=False):
    return {"centre_mm": [x, y], "front_mm": [x, y], "width_mm": w, "height_mm": tall, "top_mm": tall, "round": rnd,
            "colour": "x", "hist": h, "grasp_mm": [x, y, 25.0], "box": [0, 0, 9, 9]}


CAN, MILK, GLASS = hist(b1=6, b2=4), hist(b40=7, b41=3), hist(b80=8, b2=2)
seen = [thing(-260, 700, CAN), thing(-150, 700, MILK, 51, 66), thing(-40, 700, GLASS, 31, 87)]
assert products.learn({1: "vitaCan", 2: "soymilk", 3: "vitaBottle"}, seen, LIP) == dict(vitaCan=1, soymilk=1, vitaBottle=1)
assert products.learn({1: "vitaCan"}, seen, LIP) == {"vitaCan": 1}                       # the same look is kept once
low = thing(-40, 700, GLASS, 31, 26)
assert products.find("vitaBottle", [low]) is None                                       # half of it, not known so yet
products.learn({1: "vitaBottle"}, [low], LIP)
assert products.find("vitaBottle", [thing(90, 760, GLASS, 31, 55)]) is not None         # now its height does not count

# moved, a tea box of another colour behind it, evening light learned as one more look
dim = hist(b200=6, b201=4)
box = thing(-200, 800, hist(b300=1), 60, 90)
assert products.find("vitaCan", [thing(0, 750, dim), box]) is None
products.learn({1: "vitaCan"}, [thing(0, 750, dim)], LIP)
hit = products.find("vitaCan", [box, thing(-180, 740, dim), seen[1]])
assert hit["front_mm"] == [-180, 740] and hit["centre_mm"] == [-180.0, 763.0] and hit["grasp_mm"][:2] == hit["centre_mm"]
assert products.find("vitaCan", [seen[1], seen[2], box]) is None                        # sold out: never another one
between = np.array(CAN) + np.array(MILK)
assert products.find("vitaCan", [thing(0, 700, list(between / 2), 48, 62)]) is None     # as much the one as the other

# what stands well behind takes no room beside it, what stands next to it does
assert products.room(hit, [thing(-230, 850, dim)], LIP) == (None, None)
assert products.room(hit, [thing(-240, 760, dim)], LIP)[0] is not None

fetch.log = lambda *a: None
fetch._go_on = lambda: None
shots = [[seen[1]], [seen[0]]]                      # missed in the first look, seen in the second
products.capture = lambda after=0.0, prior=None: (shots.pop(0), dict(LIP, near_mm=650.0), None)
hit, others, sup = shop._torso_find("vitaCan", [seen[2]], LIP, moved=True)
assert hit["product"] == "vitaCan" and sup["near_mm"] == 650.0 and len(others) == 2 and not shots
print("shop looks ok")
