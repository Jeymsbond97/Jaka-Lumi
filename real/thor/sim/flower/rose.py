"""The owner's artificial rose and the new gripper as numbers, shared by the MuJoCo scene (sim/flower/build.py), the
Isaac Lab task (rl/flower) and the runner (rl/flower/runner.py). No imports beyond the standard library.

Rose frame: origin at the free end of the stalk, x along the stalk towards the head, z "up" when it lies (the leaves
lie in its x-y plane). Measured by the owner 2026-12-09 (docs/private/flower/PLAN.md): 510 mm long, stalk 4 mm with
thicker knots every few cm, grippable from the free end up to 300 mm, leaves after that, the head the last ~70 mm.
Masses are not weighed yet: a guess for a light artificial rose (randomised in training).

Gripper frame G = the arm's flange frame (z out of the flange). Zimmer GEP2006IO-00-B on a short adapter, the owner's
3D printed fingers running out along the flange axis. Measured: closed tips at (1, 1, 122) mm in the flange frame,
13 mm between the fingers open, they touch when closed, small hooks at the tips (manipulation/flower_teach.py,
data/flower_tips.json). The direction the jaws close in, around the flange axis, is NOT measured: taken as the
flange's y (a guess, see JAW_YAW_DEG).
"""

# ---------- rose ----------
ROSE_LEN = 0.510
STALK_R = 0.002            # real: 4 mm stalk. Sim collision radius (see STALK_R_SIM)
STALK_R_SIM = 0.0022       # +0.2 mm in the simulation so the thin capsule never tunnels between the pads (sim-to-real gap)
STALK_END = 0.445          # the stalk runs from the free end into the head
GRIP_MAX = 0.300           # grippable from the free end up to here (leaves begin)
KNOT_R = 0.0028            # the thicker knots on the plastic stalk (5.6 mm)
KNOTS = tuple(round(0.035 + 0.045 * k, 3) for k in range(9))    # every ~45 mm, 0.035 ... 0.395
HEAD_R = 0.033             # the bloom, ~70 mm across: a sphere on the stalk's end
HEAD_X = ROSE_LEN - HEAD_R
LEAVES = ((0.325, 0.016, 0.35), (0.375, -0.016, -0.35))   # (x, y offset, yaw rad) of two leaf clusters
LEAF_HALF = (0.028, 0.014, 0.0006)
MASS_STALK = 0.008         # kg (guess; the whole rose ~28 g, randomised x0.7-1.4 in training)
MASS_LEAVES = 0.004
MASS_HEAD = 0.016
MASS = MASS_STALK + MASS_LEAVES + MASS_HEAD


def rose_parts(stalk_r=STALK_R_SIM):
    """[(kind, centre xyz in the rose frame, size, mass, euler-z)] kind: capsule (size: radius, half length along x),
    sphere (radius), box (half sizes)."""
    parts = [("capsule", (STALK_END / 2, 0.0, 0.0), (stalk_r, STALK_END / 2), MASS_STALK, 0.0)]
    parts += [("sphere", (x, 0.0, 0.0), (KNOT_R,), 0.0, 0.0) for x in KNOTS]
    parts += [("box", (x, y, 0.0), LEAF_HALF, MASS_LEAVES / len(LEAVES), a) for x, y, a in LEAVES]
    parts.append(("sphere", (HEAD_X, 0.0, 0.0), (HEAD_R,), MASS_HEAD, 0.0))
    return parts


def com_x():
    """The rose's centre of mass along the stalk (m from the free end)."""
    return sum(m * c[0] for _, c, _, m, _ in rose_parts()) / MASS


# ---------- gripper (flange frame, m) ----------
JAW_YAW_DEG = 0.0          # the jaws close along the flange's y (GUESS: to read on the robot)
TIP = (0.001, 0.001, 0.122)          # closed finger tips (measured)
GRASP_UP = 0.003           # the grasp point: 3 mm up the fingers from the tips (the stalk's middle when the tips are
                           # 1 mm over the table: 4 mm stalk)
TCP = (TIP[0], TIP[1], TIP[2] - GRASP_UP)
JAW_STROKE = 0.0065        # per jaw: 13 mm between the fingers open, 0 closed
ADAPTER = (0.000, 0.010)   # adapter plate along the axis
BODY_Z = (0.010, 0.070)    # Zimmer GEP2006 body along the axis (from the photos, +-5 mm)
BODY_HALF = (0.0165, 0.023)  # across: x, y (along the jaws)
FINGER_Z = (0.072, TIP[2])   # the printed fingers from the jaw to the tip (~50 mm)
FINGER_HALF_X = 0.005      # 10 mm wide
FINGER_T = 0.006           # thickness along the jaws (the lower part, which grips)
FINGER_ROOT_HALF_X = 0.008  # the fingers' upper part is wider (16 mm) and thicker (11 mm, away from the stalk) down to
FINGER_ROOT_T = 0.011      # a step about half way (owner's photos, +-2 mm); the inner face runs straight to the tip
FINGER_STEP_Z = 0.096
GRIP_FORCE = 10.0          # N per jaw in the simulation (GEP2006IO: ~30 N at switch level 1; capped: a 4 mm
                           # stalk squeezed harder by soft contacts at a 5 ms step squirts out of the fingers)
STROKE_S = 0.15            # a full stroke (s): the GEP2006 is quick; NOT measured
