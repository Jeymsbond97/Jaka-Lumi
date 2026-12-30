"""Down to shop_look at the store marker, then the step to the shelf with the hand down. No robot."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import motion                            # noqa: E402
from tasks import fetch, shop                       # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"      # never the live task state
S, did, x = motion.saved_poses(), [], [0.0]
CAN = {"centre_mm": [60.0, 960.0], "front_mm": [60.0, 940.0], "width_mm": 50.0, "height_mm": 55.0, "cost": 0.1}
LIP = {"kind": "lip", "z_mm": -21.0, "near_mm": 912.0, "dir": [0.0, 1.0]}
fetch.arm_yaw, fetch.arm_xy, fetch._go_on = (lambda: -90.0), (lambda: [0.0, 0.0]), (lambda: None)     # the arm's y ahead
shop.agv.pose = lambda: (x[0], 0.0, 0.0)
shop.skills._joints = lambda: list(S["shop_carry"])
shop.shop_pick.at_carry = lambda: True
shop.arm_route.plan_saved = lambda name, holding=False, now=None: [(name, S[name])]
shop.arm_route.goto_saved = lambda name, **k: did.append(name)
short = [0.04]


def straight(d, speed=None, **k):
    did.append(round(d, 2))
    x[0] += d - (short.pop() if short else 0.0)
    return d


fetch._straight, fetch._waist_front, fetch.arm_points = straight, (lambda: None), (lambda: [(0.55, 0.0)])
shop.agv.clearance = lambda px, py: 0.5
near = dict(CAN, centre_mm=[62.0, 721.0])
shop.products.capture = lambda **k: ([near], dict(LIP, near_mm=673.0), None)
shop.products.find = lambda pid, seen=None, after=0.0: seen[0] if seen else None


def plan(m, deg=0.0):
    shop._planned[:], shop._seen_here[:], did[:], x[0] = [(m, deg)], [[CAN], LIP], [], 0.0


plan(0.24)
hit, others, lip = shop._look_then_step("vitaCan", "Vita Power")
assert did == ["shop_look", 0.24, 0.04] and hit is near and lip["near_mm"] == 673.0, did    # short: the rest once more


def blind(**k):
    raise shop.products.ProductError("I can't see the shelf.")


shop.products.capture = blind
plan(0.24)
hit, others, lip = shop._look_then_step("vitaCan", "Vita Power")
assert abs(hit["centre_mm"][1] - 720.0) < 1 and abs(lip["near_mm"] - 672.0) < 1, (hit, lip)  # moved with the base
plan(0.0)
assert shop._look_then_step("vitaCan", "Vita Power") is None and did == []                   # no step: as before
real, shop.shop_pick.look_problem = shop.shop_pick.look_problem, lambda seq, now, sup: "too near"
plan(0.24)
assert shop._look_then_step("vitaCan", "Vita Power") is None and "shop_look" not in did      # not down there
shop.shop_pick.look_problem = real
shop.shop_pick.at_carry = lambda: False
plan(0.24)
assert shop._look_then_step("vitaCan", "Vita Power") is None and did == []

shop.shop_pick.at_carry = lambda: True
real, shop.shop_pick.look_clearance = shop.shop_pick.look_clearance, lambda sup, t=None: 5.0
plan(0.24)
assert shop._look_then_step("vitaCan", "Vita Power") is None and did == []                   # the hand would touch the lip
shop.shop_pick.look_clearance = real
shop.agv.clearance = lambda px, py: 0.55 - px                                                # the base sees the hand itself
plan(0.36)
assert abs(shop._step_low(0.36) - 0.36) < 1e-9 and did == [0.36], did
shop.agv.clearance = lambda px, py: 0.42 - px                                                # nearer than the hand: a thing
plan(0.36)
assert 0.0 < shop._step_low(0.36) < 0.2, did

joint, together, near_shelf = [], [], []
shop.shop_pick.joint_move = lambda a, b, holding=False: list(b)
shop.shop_pick.shelf_problem = lambda js, sup, t=None: "too near" if near_shelf else None
fetch._waist_turn, shop._forward = (lambda: 15.0), (lambda: shop.np.array([0.0, 1.0]))
shop._waist_carried = lambda things, sup, a: (things, sup)
fetch.waist_with_arm = lambda rel, js, speed, vel=None: together.append((rel, list(js))) or True
assert shop._front_and_carry(LIP, 0.15) and together == [(0.0, S["shop_carry"])]
near_shelf.append(1)
assert not shop._front_and_carry(LIP, 0.15) and len(together) == 1                           # one after the other then
print("shop step ok")
