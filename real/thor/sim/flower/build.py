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


def gripper(a6):
    """The Zimmer GEP2006IO and the printed fingers in the flange frame (rose.py numbers), shaped after the owner's
    photos (docs/private/flower/photos_owner): white printed adapter, black Zimmer body, the two silver jaws at the
    body's ends, black printed fingers with a wide root, a narrower lower part and a small hook at the tip, and the
    Logitech C920 on its white bracket at its calibrated pose."""
    yaw = math.radians(R.JAW_YAW_DEG)
    g = ET.SubElement(a6, "body", {"name": "gripper", "quat": f((math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)))})
    ET.SubElement(g, "inertial", {"pos": "0 0 0.04", "mass": "0.30", "diaginertia": "4e-4 4e-4 2e-4"})
    bx, by = R.BODY_HALF
    # the white printed adapter plate (it also carries the camera bracket)
    geom(g, **{"class": "grip", "type": "box", "material": "white"}, **box(-0.025, 0.025, -0.025, 0.025, *R.ADAPTER))
    geom(g, **{"class": "grip", "type": "box", "material": "zimmer"}, **box(-bx, bx, -by, by, *R.BODY_Z))
    # looks: the label side, the jaw guide slot, the camera bracket and the C920
    geom(g, **{"class": "gvis", "type": "box", "material": "label"}, **box(bx, bx + 0.0006, -0.012, 0.012, 0.03, 0.055))
    geom(g, **{"class": "gvis", "type": "box", "material": "slot"}, **box(-0.008, 0.008, -by, by, R.BODY_Z[1], R.BODY_Z[1] + 0.002))
    geom(g, **{"class": "gvis", "type": "box", "material": "white"}, **box(-0.030, -0.017, -0.034, 0.010, 0.0, 0.050))
    geom(g, **{"class": "gvis", "type": "box", "material": "white"}, **box(-0.040, -0.017, -0.052, -0.020, 0.030, 0.056))
    q = mat_quat(CAM_R)
    zc = [CAM_R[k][2] for k in range(3)]
    body_c = [CAM_P[k] - 0.012 * zc[k] for k in range(3)]           # the C920's body sits behind its lens
    # the C920: 94 x 29 x 24 mm, rounded (a capsule along its long side over a flat box), the lens on the front
    xq = mat_quat([[CAM_R[k][1], CAM_R[k][2], CAM_R[k][0]] for k in range(3)])   # capsule z along the camera's x
    geom(g, **{"class": "gvis", "type": "capsule", "material": "cam", "size": "0.0125 0.034",
               "pos": f(body_c), "quat": f(xq)})
    geom(g, **{"class": "gvis", "type": "box", "material": "cam", "size": "0.040 0.0145 0.011",
               "pos": f(body_c), "quat": f(q)})
    lens = [CAM_P[k] + 0.0005 * zc[k] for k in range(3)]
    geom(g, **{"class": "gvis", "type": "cylinder", "material": "lens", "size": "0.0075 0.0015",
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


def build():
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
    gripper(a6)
    rose_body(wb)
    act = root.find("actuator")
    for a in act.findall("position"):
        if a.get("name") == "gripper":
            a.attrib.update({"kp": "800", "forcerange": f((-R.GRIP_FORCE, R.GRIP_FORCE)), "ctrlrange": f((0, R.JAW_STROKE))})
    ET.indent(tree, "  ")
    OUT.write_text("<!-- generated by sim/flower/build.py from sim/sorting/sorting.xml: edit those, not this -->\n"
                   + ET.tostring(root, encoding="unicode") + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
