"""The flower scene for Isaac Lab, from the MuJoCo scene (sim/flower/flower.xml, made by sim/flower/build.py), so both
simulators hold the same robot, gripper, table and rose.

- robot_usd(): Lumi (torso, column and head fixed, the arm, the GEP2006IO and the printed fingers) as USD, converted
  from the robot-only MJCF by Isaac Lab's MJCF importer (as rl/sorting/scene_from_mjcf.py does).
- rose_usd(): the rose as one rigid body of capsule, knot spheres, leaf boxes and the head sphere (sim/flower/rose.py),
  written with pxr.

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/scene.py
"""
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                 # lumi-wave
sys.path.insert(0, str(ROOT / "sim" / "flower"))
import rose as R  # noqa: E402

SCENE = ROOT / "sim" / "flower" / "flower.xml"
OUT = Path(__file__).resolve().parent / "assets"
ROBOT_BODIES = ("torso", "arm_base")
GRIPPER_BODIES = ("gripper", "jaw_l", "jaw_r")
USD = OUT / "usd" / "lumi_robot" / "lumi_robot.usda"
ROSE_USD = OUT / "rose.usda"


def robot_mjcf():
    tree = ET.parse(SCENE)
    root = tree.getroot()
    root.set("model", "lumi_robot")
    for el in root.find("asset"):
        if el.get("file"):
            el.set("file", str((SCENE.parent / el.get("file")).resolve()))
    for tex in root.find("asset").findall("texture"):
        if tex.get("type") == "skybox" or tex.get("builtin"):
            root.find("asset").remove(tex)
    for mat in root.find("asset").findall("material"):
        if mat.get("texture") in ("sky", "grid"):
            del mat.attrib["texture"]
    wb = root.find("worldbody")
    lumi = ET.Element("body", {"name": "lumi", "pos": "0 0 0"})
    for el in list(wb):
        wb.remove(el)
        if el.tag == "body" and el.get("name") in ROBOT_BODIES:
            lumi.append(el)
    wb.append(lumi)
    for body in lumi.iter("body"):
        if body.get("name") not in GRIPPER_BODIES:
            continue
        for g in list(body.findall("geom")):
            if g.get("class") in ("grip", "pad"):
                twin = ET.Element("geom", {k: v for k, v in g.attrib.items() if k not in ("name", "class")})
                twin.attrib.update({"contype": "0", "conaffinity": "0", "group": "2", "density": "0"})
                body.insert(list(body).index(g) + 1, twin)
    vis = root.find("visual")
    if vis is not None:
        root.remove(vis)
    # the default class "rose" stays harmless; the equality and actuators stay (the jaws are coupled)
    OUT.mkdir(exist_ok=True)
    path = OUT / "lumi_robot.xml"
    text = ET.tostring(root, encoding="unicode")
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
    return path


def robot_usd(convert=False):
    if convert:
        import shutil
        from isaaclab.sim.converters import MjcfConverter, MjcfConverterCfg
        shutil.rmtree(OUT / "usd", ignore_errors=True)
        MjcfConverter(MjcfConverterCfg(asset_path=str(robot_mjcf()), usd_dir=str(OUT / "usd"), fix_base=True,
                                       self_collision=False, force_usd_conversion=True))
    if not USD.exists():
        raise FileNotFoundError(f"{USD} is missing: run python rl/flower/scene.py in the Isaac Lab environment first")
    return USD


TORSION = 0.005                  # torsional friction [m] (MuJoCo's default); see rose_usd


def rose_usd(stalk_r=R.STALK_R_SIM, write=False, torsion=None, path=None):
    """The rose as a USD rigid body (origin at the free end, x along the stalk). Mass, centre of mass and inertia are
    set on the body; the shapes only collide."""
    out = Path(path) if path else ROSE_USD
    if not write and out.exists():
        return out
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
    OUT.mkdir(exist_ok=True)
    stage = Usd.Stage.CreateNew(str(out)) if not out.exists() else Usd.Stage.Open(str(out))
    stage.GetRootLayer().Clear()
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    body = UsdGeom.Xform.Define(stage, "/rose")
    stage.SetDefaultPrim(body.GetPrim())
    UsdPhysics.RigidBodyAPI.Apply(body.GetPrim())
    mass = UsdPhysics.MassAPI.Apply(body.GetPrim())
    mass.CreateMassAttr(R.MASS)
    cx = R.com_x()
    mass.CreateCenterOfMassAttr(Gf.Vec3f(cx, 0.0, 0.0))
    # inertia about the centre of mass: point masses of the parts (enough for a light, long body)
    ixx = iyy = izz = 0.0
    for kind, c, size, m, _ in R.rose_parts(stalk_r):
        if m <= 0:
            continue
        dx = c[0] - cx
        if kind == "capsule":
            L = 2 * size[1]
            iyy += m * (L * L / 12 + dx * dx)
            izz += m * (L * L / 12 + dx * dx)
            ixx += 0.5 * m * size[0] ** 2
        else:
            r2 = (0.4 * size[0] ** 2) if kind == "sphere" else (size[0] ** 2 + size[1] ** 2) / 3
            ixx += m * r2 + m * c[1] ** 2
            iyy += m * (r2 + dx * dx)
            izz += m * (r2 + dx * dx + c[1] ** 2)
    mass.CreateDiagonalInertiaAttr(Gf.Vec3f(max(ixx, 1e-7), iyy, izz))
    mat = UsdShade.Material.Define(stage, "/rose/physics_material")
    pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    pm.CreateStaticFrictionAttr(0.9)
    pm.CreateDynamicFrictionAttr(0.8)
    pm.CreateRestitutionAttr(0.05)
    # torsional friction (spin about the contact normal: the stalk turning in the pinch), a length [m]: the torque a
    # contact holds is this x its normal force (MuJoCo combines a pair by the larger value)
    tor = TORSION if torsion is None else torsion
    for name in ("newton:torsionalFriction", "mjc:torsionalfriction"):
        mat.GetPrim().CreateAttribute(name, Sdf.ValueTypeNames.Float).Set(float(tor))
    colours = {"stalk": (0.42, 0.62, 0.30), "leaf": (0.20, 0.42, 0.16), "bloom": (0.78, 0.06, 0.10)}
    for k, (kind, c, size, m, yaw) in enumerate(R.rose_parts(stalk_r)):
        path = f"/rose/part_{k}"
        if kind == "capsule":
            g = UsdGeom.Capsule.Define(stage, path)
            g.CreateRadiusAttr(size[0])
            g.CreateHeightAttr(2 * size[1])
            g.CreateAxisAttr("X")
            col = colours["stalk"]
        elif kind == "sphere":
            g = UsdGeom.Sphere.Define(stage, path)
            g.CreateRadiusAttr(size[0])
            col = colours["bloom" if size[0] > 0.01 else "stalk"]
        else:
            g = UsdGeom.Cube.Define(stage, path)
            g.CreateSizeAttr(1.0)
            col = colours["leaf"]
        x = UsdGeom.Xformable(g)
        x.AddTranslateOp().Set(Gf.Vec3d(*c))
        if kind == "box":
            x.AddRotateZOp().Set(math.degrees(yaw))
            x.AddScaleOp().Set(Gf.Vec3f(*(2 * s for s in size)))
        g.CreateDisplayColorAttr([Gf.Vec3f(*col)])
        UsdPhysics.CollisionAPI.Apply(g.GetPrim())
        # MuJoCo-Warp contact setting (read by Newton from the mjc: attribute): torsional friction on (condim 4), so
        # a pinched stalk does not spin freely in the fingers (the real pads grip it over their 10 mm width). Stiffer
        # solref / solimp / priority on the rose were tried and made the squeezed stalk squirt out (RL_LOG)
        g.GetPrim().CreateAttribute("mjc:condim", Sdf.ValueTypeNames.Int, False, Sdf.VariabilityUniform).Set(4)
        UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(mat, UsdShade.Tokens.weakerThanDescendants, "physics")
    stage.GetRootLayer().Save()
    return out


if __name__ == "__main__":
    print(robot_usd(convert=True))
    print(rose_usd(write=True))
