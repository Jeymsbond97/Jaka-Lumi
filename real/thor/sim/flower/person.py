"""A simple person for the flower showcase videos (looks only, no collisions), shared by the MuJoCo and the Isaac Lab
story scripts so both show the same figure: legs, body, head and two arms; the right hand is placed by a two-link
arm IK. Pure numpy.

Frame: the arm controller's base frame (m, z up), as everywhere in sim/flower. The person stands on the floor and
faces the point it reaches for.

    parts(stand_xy, facing, hand, floor_z) -> [(kind, size, pos, R 3x3, rgba)]
      kind: "capsule" (size: radius, half length along the local z), "sphere" (radius), "box" (half sizes)
"""
import math

import numpy as np

HEIGHT = 1.68
SHOULDER_Z = 1.40              # above the floor
SHOULDER_HALF = 0.19
UPPER, FORE = 0.29, 0.27       # upper arm and forearm (to the palm centre)
SKIN = (0.86, 0.69, 0.57, 1.0)
SHIRT = (0.24, 0.42, 0.64, 1.0)
TROUSERS = (0.17, 0.19, 0.24, 1.0)
SHOES = (0.10, 0.10, 0.11, 1.0)
HAIR = (0.12, 0.09, 0.07, 1.0)


def _frame(facing):
    """Person axes: x to the person's right, y forward (towards facing), z up."""
    f = np.array([math.cos(facing), math.sin(facing), 0.0])
    up = np.array([0.0, 0.0, 1.0])
    right = np.cross(f, up)
    return np.stack([right, f, up], 1)


def _seg(a, b, r, rgba):
    """A capsule from a to b."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    L = float(np.linalg.norm(d))
    z = d / max(L, 1e-9)
    x = np.cross([0.0, 0.0, 1.0], z) if abs(z[2]) < 0.99 else np.array([1.0, 0.0, 0.0])
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    return ("capsule", (r, L / 2), (a + b) / 2, np.stack([x, y, z], 1), rgba)


def arm_ik(shoulder, hand, bend_dir):
    """Elbow for a two-link arm from the shoulder to the hand; the elbow bends towards bend_dir. The hand is pulled
    in to the reach if it is too far."""
    d = hand - shoulder
    L = float(np.linalg.norm(d))
    reach = UPPER + FORE - 1e-3
    if L > reach:
        hand = shoulder + d * (reach / L)
        d, L = hand - shoulder, reach
    u = d / max(L, 1e-9)
    a = (UPPER ** 2 - FORE ** 2 + L ** 2) / (2 * L)
    h = math.sqrt(max(UPPER ** 2 - a ** 2, 0.0))
    n = bend_dir - np.dot(bend_dir, u) * u
    n = n / max(np.linalg.norm(n), 1e-9)
    return shoulder + a * u + h * n, hand


def shoulder_r(stand_xy, facing, floor_z):
    Rp = _frame(facing)
    base = np.array([stand_xy[0], stand_xy[1], floor_z])
    return base + Rp @ np.array([SHOULDER_HALF, 0.0, SHOULDER_Z])


def stand_for(point, facing_from, floor_z, dist=0.47):
    """Where to stand so the right shoulder is dist from point, coming from the direction facing_from (rad, the
    direction from the point towards the person)."""
    out = np.array([math.cos(facing_from), math.sin(facing_from), 0.0])
    facing = facing_from + math.pi
    Rp = _frame(facing)
    dz = point[2] - (floor_z + SHOULDER_Z)
    horiz = math.sqrt(max(dist ** 2 - dz ** 2, 0.04))
    sh = np.array([point[0], point[1], 0.0]) + horiz * out
    off = Rp @ np.array([SHOULDER_HALF, 0.0, 0.0])
    return (sh[0] - off[0], sh[1] - off[1]), facing


def parts(stand_xy, facing, hand, floor_z, hand_R=None):
    Rp = _frame(facing)
    base = np.array([stand_xy[0], stand_xy[1], floor_z])
    P = lambda x, y, z: base + Rp @ np.array([x, y, z])          # noqa: E731
    out = []
    for s in (-1, 1):
        out.append(("box", (0.05, 0.12, 0.035), P(s * 0.10, 0.03, 0.035), Rp, SHOES))
        out.append(_seg(P(s * 0.10, 0.0, 0.10), P(s * 0.10, 0.0, 0.50), 0.062, TROUSERS))
        out.append(_seg(P(s * 0.10, 0.0, 0.50), P(s * 0.095, 0.0, 0.92), 0.07, TROUSERS))
    out.append(("box", (0.17, 0.10, 0.08), P(0.0, 0.0, 0.95), Rp, TROUSERS))
    out.append(_seg(P(-0.08, 0.0, 1.06), P(-0.09, 0.0, 1.34), 0.12, SHIRT))
    out.append(_seg(P(0.08, 0.0, 1.06), P(0.09, 0.0, 1.34), 0.12, SHIRT))
    out.append(_seg(P(-SHOULDER_HALF, 0.0, SHOULDER_Z), P(SHOULDER_HALF, 0.0, SHOULDER_Z), 0.06, SHIRT))
    out.append(_seg(P(0.0, 0.0, 1.42), P(0.0, 0.0, 1.50), 0.045, SKIN))
    out.append(("sphere", (0.10,), P(0.0, 0.01, 1.58), Rp, SKIN))
    out.append(("sphere", (0.102,), P(0.0, -0.012, 1.605), Rp, HAIR))
    # the left arm hangs, slightly bent
    ls = P(-SHOULDER_HALF, 0.0, SHOULDER_Z)
    le = P(-SHOULDER_HALF - 0.03, 0.02, SHOULDER_Z - UPPER)
    lh = P(-SHOULDER_HALF - 0.02, 0.10, SHOULDER_Z - UPPER - 0.24)
    out += [_seg(ls, le, 0.045, SHIRT), _seg(le, lh, 0.038, SKIN), ("sphere", (0.045,), lh, Rp, SKIN)]
    # the right arm reaches for the hand target; the elbow bends out and down
    # the palm's centre is the hand target (what the hand holds): the wrist sits 6 cm behind it
    rs = P(SHOULDER_HALF, 0.0, SHOULDER_Z)
    target = np.asarray(hand, float)
    d = target - rs
    wrist_t = target - 0.06 * d / max(np.linalg.norm(d), 1e-9)
    elbow, wrist = arm_ik(rs, wrist_t, Rp @ np.array([0.7, -0.2, -0.7]))
    out += [_seg(rs, elbow, 0.045, SHIRT), _seg(elbow, wrist, 0.036, SKIN)]
    fore = (wrist - elbow) / max(np.linalg.norm(wrist - elbow), 1e-9)
    Rh = hand_R if hand_R is not None else _seg(elbow, wrist, 0.01, SKIN)[3]
    palm = wrist + 0.055 * fore
    # the fingers wrap the stalk: the palm a little to the side of it, the thumb on the other side
    side = Rh[:, 0]
    out.append(("box", (0.016, 0.040, 0.045), palm + 0.022 * side, Rh, SKIN))
    out.append(_seg(palm - 0.02 * side + 0.02 * fore, palm - 0.022 * side - 0.02 * fore, 0.011, SKIN))   # thumb
    out.append(_seg(palm + 0.005 * side + 0.03 * fore, palm - 0.012 * side + 0.035 * fore, 0.011, SKIN))  # fingertips
    return out
