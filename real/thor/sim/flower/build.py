"""Build the flower scene (flower.xml) for MuJoCo: Lumi exactly as in the sorting scene (arm from the fitted
kinematics, torso, head, the app's look; sim/sorting/build.py) EXCEPT the gripper, which is the new Zimmer GEP2006IO
with the owner's straight printed fingers (sim/flower/rose.py), the 695 mm table and the owner's artificial rose.

The sorting scene is read from sim/sorting/sorting.xml (run sim/sorting/build.py first) and changed: its gripper
body, table, tray, boxes and balls are taken out, the new ones put in. Frame: the arm controller's base frame (m,
z up, y forward), as everywhere.

    .venv-sim/bin/python sim/flower/build.py        # writes sim/flower/flower.xml
"""
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rose as R  # noqa: E402

SORT = HERE.parent / "sorting" / "sorting.xml"
OUT = HERE / "flower.xml"
OUT_REAL = HERE / "flower_real.xml"   # `--real-jaws`: the jaws turned as on the robot (generated, not committed)
# the robot's jaws, from the flower skill (manipulation/flower.py STALK_AXIS_DEG, TIP_FLANGE_MM): a held stalk runs
# 45 deg from the flange's x (the jaws close square to it), the open gap's centre at (-0.8, 2.8, 122) mm. The RL
# work's model (flower.xml) keeps the jaws along the flange's y: its runner turns J6 for the difference.
REAL_JAW_YAW_DEG = 45.0
REAL_TIP = (-0.0008, 0.0028)
ROUND_C, ROUND_R = (0.0, 0.56), 0.48   # `--real-jaws`: a round table (owner's video) over the taught table area

TABLE_HEIGHT = 0.695            # floor to table top (owner's tape, 2026-12-09)
TABLE_Z = -0.323                # table top in the arm base frame (touches 2026-12-09: -323 ... -326; torso depth -320)
FLOOR_Z = TABLE_Z - TABLE_HEIGHT  # arm base ~1018 mm above the floor (lift 0)
TABLE_C = (0.03, 0.52)          # the sorting table's place and size (the same table)
TABLE_HALF = (0.60, 0.35, 0.015)
HARD = {"solref": "0.002 1", "solimp": "0.95 0.99 0.001"}


def f(v):
    return " ".join(f"{x:.6f}".rstrip("0").rstrip(".") if abs(x) > 1e-12 else "0" for x in v)


def box(x0, x1, y0, y1, z0, z1):
    return {"pos": f(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)),
            "size": f((abs(x1 - x0) / 2, abs(y1 - y0) / 2, abs(z1 - z0) / 2))}


def geom(parent, **kw):
    return ET.SubElement(parent, "geom", {k: str(v) for k, v in kw.items()})


# the wrist camera's pose in the flange frame (data/wrist_cam_calib.json T_flange_cam, 2026-12-11, 1.4 mm median):
# columns are the camera's x (image right, the C920's long side), y (image down) and z (the lens axis)
CAM_R = ((0.7017, 0.5971, 0.3887), (-0.7124, 0.5948, 0.3724), (-0.0088, -0.5382, 0.8427))
CAM_P = (-0.0428, -0.0433, 0.0605)


def mat_quat(Rm):
    """(w, x, y, z) of a 3x3 rotation (rows), re-orthonormalised first."""
    import numpy as np
    u, _, vt = np.linalg.svd(np.array(Rm, float))
    m = u @ vt
    w = math.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + m[0, 0] - m[1, 1] - m[2, 2])) / 2, m[2, 1] - m[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - m[0, 0] + m[1, 1] - m[2, 2])) / 2, m[0, 2] - m[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - m[0, 0] - m[1, 1] + m[2, 2])) / 2, m[1, 0] - m[0, 1])
    return w, x, y, z


def gripper(a6, yaw_deg=None, tip=None):
    """The Zimmer GEP2006IO and the printed fingers in the flange frame (rose.py numbers), shaped after the owner's
    photos (docs/private/flower/photos_owner): white printed adapter, black Zimmer body, the two silver jaws at the
    body's ends, black printed fingers with a wide root, a narrower lower part and a small hook at the tip, and the
    Logitech C920 on its white bracket at its calibrated pose. `yaw_deg` turns the jaws about the flange axis (default
    rose.JAW_YAW_DEG), `tip` (x, y m) puts the gap's centre there; the camera stays on the flange where it is."""
    yaw = math.radians(R.JAW_YAW_DEG if yaw_deg is None else yaw_deg)
    attrs = {"name": "gripper", "quat": f((math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)))}
    if tip is not None:
        c = (math.cos(yaw) * R.TIP[0] - math.sin(yaw) * R.TIP[1], math.sin(yaw) * R.TIP[0] + math.cos(yaw) * R.TIP[1])
        attrs["pos"] = f((tip[0] - c[0], tip[1] - c[1], 0.0))
    g = ET.SubElement(a6, "body", attrs)
    ET.SubElement(g, "inertial", {"pos": "0 0 0.04", "mass": "0.30", "diaginertia": "4e-4 4e-4 2e-4"})
    bx, by = R.BODY_HALF
    # the white printed adapter plate (it also carries the camera bracket)
    geom(g, **{"class": "grip", "type": "box", "material": "white"}, **box(-0.025, 0.025, -0.025, 0.025, *R.ADAPTER))
    geom(g, **{"class": "grip", "type": "box", "material": "zimmer"}, **box(-bx, bx, -by, by, *R.BODY_Z))
    # looks: the label side, the jaw guide slot, the camera bracket and the C920
    geom(g, **{"class": "gvis", "type": "box", "material": "label"}, **box(bx, bx + 0.0006, -0.012, 0.012, 0.03, 0.055))
    geom(g, **{"class": "gvis", "type": "box", "material": "slot"}, **box(-0.008, 0.008, -by, by, R.BODY_Z[1], R.BODY_Z[1] + 0.002))
    # the camera bracket and the C920 are fixed to the flange (their calibrated pose), not to the turned jaws
    geom(a6, **{"class": "gvis", "type": "box", "material": "white"}, **box(-0.030, -0.017, -0.034, 0.010, 0.0, 0.050))
    geom(a6, **{"class": "gvis", "type": "box", "material": "white"}, **box(-0.040, -0.017, -0.052, -0.020, 0.030, 0.056))
    q = mat_quat(CAM_R)
    zc = [CAM_R[k][2] for k in range(3)]
    body_c = [CAM_P[k] - 0.012 * zc[k] for k in range(3)]           # the C920's body sits behind its lens
    # the C920: 94 x 29 x 24 mm, rounded (a capsule along its long side over a flat box), the lens on the front
    xq = mat_quat([[CAM_R[k][1], CAM_R[k][2], CAM_R[k][0]] for k in range(3)])   # capsule z along the camera's x
    geom(a6, **{"class": "gvis", "type": "capsule", "material": "cam", "size": "0.0125 0.034",
               "pos": f(body_c), "quat": f(xq)})
    geom(a6, **{"class": "gvis", "type": "box", "material": "cam", "size": "0.040 0.0145 0.011",
               "pos": f(body_c), "quat": f(q)})
    lens = [CAM_P[k] + 0.0005 * zc[k] for k in range(3)]
    geom(a6, **{"class": "gvis", "type": "cylinder", "material": "lens", "size": "0.0075 0.0015",
               "pos": f(lens), "quat": f(q)})
    ET.SubElement(g, "site", {"name": "tcp", "pos": f(R.TCP), "size": "0.003", "rgba": "0 1 0 1", "group": "4"})
    tx, ty = R.TIP[0], R.TIP[1]
    for side, s in (("l", 1), ("r", -1)):
        j = ET.SubElement(g, "body", {"name": f"jaw_{side}"})
        ET.SubElement(j, "inertial", {"pos": f((tx, ty + s * 0.005, 0.095)), "mass": "0.015", "diaginertia": "4e-6 4e-6 1e-6"})
        ET.SubElement(j, "joint", {"name": f"jaw_{side}", "type": "slide", "axis": f((0, s, 0)),
                                   "range": f((0, R.JAW_STROKE)), "damping": "5", "armature": "0.01"})
        y_in = ty + s * 0.0002                         # closed: the inner faces (almost) touch
        ys = sorted((y_in, y_in + s * R.FINGER_T))
        # the silver jaw at the body's end (GEP2006: the jaws run out past the body), and the finger's printed root
        # plate under the body from the jaw in to the finger
        geom(j, **{"class": "grip", "type": "box", "material": "steel"},
             **box(-0.0095, 0.0095, *sorted((ty + s * 0.016, ty + s * 0.030)), R.BODY_Z[1] - 0.008, R.BODY_Z[1] + 0.002))
        geom(j, **{"class": "grip", "type": "box", "material": "finger"},
             **box(-R.FINGER_ROOT_HALF_X, R.FINGER_ROOT_HALF_X, *sorted((y_in, ty + s * 0.022)), R.BODY_Z[1], R.FINGER_Z[0] + 0.006))
        # the finger's wide upper part: thicker away from the stalk; the inner face runs straight down to the tip
        geom(j, **{"class": "grip", "type": "box", "material": "finger"},
             **box(tx - R.FINGER_ROOT_HALF_X, tx + R.FINGER_ROOT_HALF_X, *sorted((y_in, y_in + s * R.FINGER_ROOT_T)),
                   R.FINGER_Z[0], R.FINGER_STEP_Z))
        # the lower part: the pad that grips the stalk (as before)
        geom(j, name=f"pad_{side}", **{"class": "pad", "type": "box", "material": "finger"},
             **box(tx - R.FINGER_HALF_X, tx + R.FINGER_HALF_X, *ys, R.FINGER_Z[0], R.FINGER_Z[1]))
        # the small hook at the tip (looks only: the closed fingers touch, so it adds nothing to a 4 mm grasp)
        geom(j, **{"class": "gvis", "type": "box", "material": "finger"},
             **box(tx - R.FINGER_HALF_X, tx + R.FINGER_HALF_X, *sorted((y_in, y_in - s * 0.0012)), R.TIP[2] - 0.002, R.TIP[2]))
    return g


def rose_look_parts():
    """The rose's looks in its own frame (x along the stalk from the free end): [(kind, centre, size, R, rgba)] with
    R's columns the shape's axes. A cup of dark red petals in two rings round a tight centre, green sepals under it,
    leaf-shaped leaves. Used by `--real-jaws` (MuJoCo geoms) and drawn by the Isaac film the same way."""
    import numpy as np
    X = np.array([1.0, 0.0, 0.0])
    hx = R.HEAD_X
    red, deep, green = (0.50, 0.03, 0.07, 1.0), (0.34, 0.01, 0.04, 1.0), (0.18, 0.38, 0.14, 1.0)
    out = [("ellipsoid", (hx - 0.030, 0, 0), (0.010, 0.008, 0.008), np.eye(3), green)]       # the receptacle
    for ring, (n, rad, xc, size, tilt, col, phase) in enumerate((
            (5, 0.012, hx - 0.033, (0.016, 0.006, 0.0012), 1.05, green, 0.3),           # sepals, bent back
            (6, 0.020, hx - 0.004, (0.026, 0.021, 0.0035), 0.40, red, 0.0),             # outer petals, opening
            (5, 0.013, hx + 0.003, (0.022, 0.016, 0.0035), 0.18, red, 0.6),             # middle petals
            (4, 0.007, hx + 0.008, (0.017, 0.010, 0.0030), 0.05, deep, 1.1))):          # inner petals
        for k in range(n):
            a = phase + 2 * math.pi * k / n
            rad_v = np.array([0.0, math.cos(a), math.sin(a)])
            tan_v = np.array([0.0, -math.sin(a), math.cos(a)])
            sx = -1.0 if ring == 0 else 1.0                 # the sepals lie back along the stalk
            x = sx * math.cos(tilt) * X + math.sin(tilt) * rad_v
            z = -sx * math.sin(tilt) * X + math.cos(tilt) * rad_v
            y = np.cross(z, x)                              # a proper rotation (the sepals' flip kept det +1)
            out.append(("ellipsoid", tuple(xc * X + rad * rad_v), size, np.column_stack([x, y, z]), col))
    out.append(("ellipsoid", (hx + 0.010, 0, 0), (0.013, 0.008, 0.008), np.eye(3), deep))     # the tight centre
    for x0, y0, a in R.LEAVES:                                   # leaves: a pointed oval each
        c, s_ = math.cos(a), math.sin(a)
        out.append(("ellipsoid", (x0, y0, 0.0), (0.032, 0.015, 0.0012),
                    np.column_stack([(c, s_, 0.0), (-s_, c, 0.0), (0.0, 0.0, 1.0)]), green))
    return out


def rose_looks(b):
    """`--real-jaws`: the rose looks like the real one (rose_look_parts, looks only); the collision ball, the knots
    and the leaf boxes are hidden (they still collide as before)."""
    for g in b.findall("geom"):
        if g.get("type") in ("sphere", "box"):
            g.set("rgba", "0 0 0 0")
    for kind, c, size, Rm, rgba in rose_look_parts():
        geom(b, **{"class": "gvis"}, type=kind, pos=f(c), size=f(size), quat=f(mat_quat(Rm.tolist())), rgba=f(rgba))


def rose_body(wb, pos=(0.05, 0.33, TABLE_Z + 0.04)):
    b = ET.SubElement(wb, "body", {"name": "rose", "pos": f(pos)})
    ET.SubElement(b, "freejoint", {"name": "rose"})
    for k, (kind, c, size, mass, yaw) in enumerate(R.rose_parts()):
        kw = {"name": f"rose_{k}", "class": "rose", "pos": f(c)}
        if kind == "capsule":
            kw.update(type="capsule", size=f(size), quat=f((math.sqrt(0.5), 0, math.sqrt(0.5), 0)), material="stalk")
        elif kind == "sphere":
            kw.update(type="sphere", size=f(size), material="bloom" if size[0] > 0.01 else "stalk")
        else:
            kw.update(type="box", size=f(size), quat=f((math.cos(yaw / 2), 0, 0, math.sin(yaw / 2))), material="leaf")
        kw["mass"] = f((max(mass, 1e-4),))
        geom(b, **kw)
    return b


def build(out=OUT, real_jaws=False):
    tree = ET.parse(SORT)
    root = tree.getroot()
    root.set("model", "lumi_flower")
    for el in root.find("asset"):
        if el.get("file"):
            el.set("file", str(Path("..") / "sorting" / el.get("file")))
    asset = root.find("asset")
    for name, rgba in (("stalk", "0.42 0.62 0.30 1"), ("leaf", "0.20 0.42 0.16 1"), ("bloom", "0.78 0.06 0.10 1"),
                       ("tabletop", "0.95 0.95 0.94 1"), ("cam", "0.06 0.06 0.07 1"), ("lens", "0.02 0.02 0.03 1")):
        ET.SubElement(asset, "material", {"name": name, "rgba": rgba})
    for mat in asset.findall("material"):
        if mat.get("name") == "finger":
            mat.attrib.update({"specular": "0.5", "shininess": "0.6"})     # the printed fingers are glossy black
    default = root.find("default")
    d = ET.SubElement(default, "default", {"class": "rose"})
    ET.SubElement(d, "geom", {"friction": "0.9 0.01 0.001", "condim": "4", "solref": "0.004 1", "solimp": "0.95 0.99 0.001"})
    for c in default.findall("default"):
        if c.get("class") == "pad":
            c.find("geom").attrib.update({"friction": "1.0 0.02 0.002", "condim": "4", "solref": "0.003 1",
                                         "solimp": "0.95 0.99 0.001"})
    opt = root.find("option")
    opt.set("timestep", "0.002")
    wb = root.find("worldbody")
    # out: the sorting things (table, legs, tray, boxes, labels, balls) and the old floor
    for el in list(wb):
        name = el.get("name") or ""
        if el.tag == "body" and name.startswith("ball_"):
            wb.remove(el)
        elif el.tag == "geom" and (el.get("type") == "box" or name == "floor"):
            wb.remove(el)
    geom(wb, name="floor", type="plane", pos=f((0, 0, FLOOR_Z)), size="3 3 0.05", material="floor")
    if real_jaws:
        # a soft back wall and side wall (looks only), the room's light tone
        ET.SubElement(root.find("asset"), "material", {"name": "wall", "rgba": "0.90 0.88 0.85 1", "specular": "0.1"})
        for pos, size in (((0.6, -0.95, FLOOR_Z + 1.5), (3.0, 0.02, 1.5)), ((2.2, 0.8, FLOOR_Z + 1.5), (0.02, 3.0, 1.5))):
            geom(wb, type="box", material="wall", contype="0", conaffinity="0", group="2", pos=f(pos), size=f(size))
        # the round white table on one pedestal of the owner's flower video (the top at the taught height)
        geom(wb, name="table", type="cylinder", material="tabletop", pos=f((*ROUND_C, TABLE_Z - TABLE_HALF[2])),
             size=f((ROUND_R, TABLE_HALF[2])), **HARD)
        h = (TABLE_Z - 0.03 - FLOOR_Z) / 2
        geom(wb, type="cylinder", material="tabletop", contype="0", conaffinity="0",
             pos=f((*ROUND_C, FLOOR_Z + h)), size=f((0.045, h)))
        geom(wb, type="cylinder", material="tabletop", contype="0", conaffinity="0",
             pos=f((*ROUND_C, FLOOR_Z + 0.012)), size=f((0.24, 0.012)))
    else:
        geom(wb, name="table", type="box", material="tabletop", pos=f((*TABLE_C, TABLE_Z - TABLE_HALF[2])),
             size=f(TABLE_HALF), **HARD)
        for sx in (-0.55, 0.55):
            for sy in (-0.30, 0.30):
                h = (TABLE_Z - 0.03 - FLOOR_Z) / 2
                geom(wb, type="box", material="tabletop", contype="0", conaffinity="0",
                     pos=f((TABLE_C[0] + sx, TABLE_C[1] + sy, FLOOR_Z + h)), size=f((0.02, 0.02, h)))
    for cam in wb.findall("camera"):
        if cam.get("name") == "overview":
            cam.attrib.update({"pos": "0.62 1.05 0.10", "xyaxes": "-0.86 0.51 0 -0.22 -0.37 0.90"})
    # the person (looks only; moved by the scripts): a column 1.7 m tall
    p = ET.SubElement(wb, "body", {"name": "person", "mocap": "true", "pos": f((0.0, 1.0, FLOOR_Z))})
    geom(p, type="cylinder", size="0.18 0.85", pos="0 0 0.85", rgba="0.35 0.45 0.65 0.35", contype="0", conaffinity="0")
    geom(p, type="sphere", size="0.11", pos="0 0 1.62", rgba="0.85 0.70 0.60 0.5", contype="0", conaffinity="0")
    # the new gripper in place of the sorting one
    a6 = next(b for b in root.iter("body") if b.get("name") == "a6")
    a6.remove(next(b for b in a6.findall("body") if b.get("name") == "gripper"))
    if real_jaws:
        gripper(a6, REAL_JAW_YAW_DEG, REAL_TIP)
    else:
        gripper(a6)
    rb = rose_body(wb)
    if real_jaws:
        rose_looks(rb)
    act = root.find("actuator")
    for a in act.findall("position"):
        if a.get("name") == "gripper":
            a.attrib.update({"kp": "800", "forcerange": f((-R.GRIP_FORCE, R.GRIP_FORCE)), "ctrlrange": f((0, R.JAW_STROKE))})
    ET.indent(tree, "  ")
    out.write_text("<!-- generated by sim/flower/build.py from sim/sorting/sorting.xml: edit those, not this -->\n"
                   + ET.tostring(root, encoding="unicode") + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    if "--real-jaws" in sys.argv[1:]:
        build(OUT_REAL, real_jaws=True)
    else:
        build()
