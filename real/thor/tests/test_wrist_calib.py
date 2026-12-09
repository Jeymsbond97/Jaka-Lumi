"""Self-check of vision/wrist_calib.py on made-up samples with a known answer: python tests/test_wrist_calib.py.
Never opens the camera or talks to the arm."""
import math
import tempfile
from pathlib import Path

import cv2
import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from vision import calib, wrist_calib

SIZE = (1280, 720)
K_TRUE = np.array([[915.0, 0, 652.0], [0, 912.0, 349.0], [0, 0, 1]])
X_TRUE = calib.matrix(calib.rpy_matrix(4, -3, 178), [8.0, -62.0, 47.0])          # camera on the flange
Y_TRUE = calib.matrix(calib.rpy_matrix(1, 2, 35), [-120.0, 480.0, -310.0])       # board in the arm base frame
CHESS = wrist_calib.BOARD.getChessboardCorners()                                  # the 24 inner corners, mm


def position_of(T):
    """The controller's (x, y, z, rx, ry, rz) of a pose, R = Rz Ry Rx."""
    R = T[:3, :3]
    return [*T[:3, 3], math.degrees(math.atan2(R[2, 1], R[2, 2])), math.degrees(-math.asin(R[2, 0])),
            math.degrees(math.atan2(R[1, 0], R[0, 0]))]


def camera_over_board(rng):
    """A camera pose in the board frame: 200-360 mm from the board centre, tilted up to 40°, any roll, looking at it."""
    tilt, around, roll = math.radians(rng.uniform(0, 40)), rng.uniform(0, 2 * math.pi), rng.uniform(0, 2 * math.pi)
    away = np.array([math.sin(tilt) * math.cos(around), math.sin(tilt) * math.sin(around), -math.cos(tilt)])
    z = -away                                           # the board's z points into the table: the camera sits at -z
    x = np.cross([0, 1.0, 0], z)                        # z stays within 40° of the board's normal: never along y
    x /= np.linalg.norm(x)
    R = np.column_stack([x, np.cross(z, x), z]) @ calib.rpy_matrix(0, 0, math.degrees(roll))
    return calib.matrix(R, wrist_calib.BOARD_CENTRE[:3] + away * rng.uniform(200, 360))


rng = np.random.default_rng(3)
samples = []
while len(samples) < 20:
    T_board_cam = camera_over_board(rng)
    T_cam_board = np.linalg.inv(T_board_cam)
    px = cv2.projectPoints(CHESS, cv2.Rodrigues(T_cam_board[:3, :3])[0], T_cam_board[:3, 3], K_TRUE, None)[0].reshape(-1, 2)
    seen = (px[:, 0] > 5) & (px[:, 0] < SIZE[0] - 5) & (px[:, 1] > 5) & (px[:, 1] < SIZE[1] - 5)
    if seen.sum() < wrist_calib.MIN_CORNERS:
        continue
    F = Y_TRUE @ T_board_cam @ np.linalg.inv(X_TRUE)
    assert np.allclose(calib.flange_pose(position_of(F)), F, atol=1e-6)
    samples.append({"position": position_of(F), "corners": (px[seen] + rng.normal(0, 0.1, (seen.sum(), 2))).tolist(),
                    "ids": np.nonzero(seen)[0].tolist(), "size": list(SIZE), "focus": 60})

r = wrist_calib.solve(samples)
assert r["order"] == "Rz Ry Rx", r["order"]
assert r["rms_px"] < 0.3, r["rms_px"]
assert abs(r["K"][0, 0] - 915) < 6 and abs(r["K"][1, 1] - 912) < 6, r["K"]
assert np.linalg.norm(r["X"][:3, 3] - X_TRUE[:3, 3]) < 1.5, r["X"][:3, 3]
assert calib.angle_between(r["X"][:3, :3], X_TRUE[:3, :3]) < 0.3
assert np.linalg.norm(r["Y"][:3, 3] - Y_TRUE[:3, 3]) < 1.5, r["Y"][:3, 3]
assert max(r["errors"]) < 1.0 and not r["left_out"], r["errors"]

moved = [dict(s) for s in samples]                   # one sample taken while the arm was 40 mm elsewhere
moved[4] = dict(moved[4], position=[moved[4]["position"][0] + 40, *moved[4]["position"][1:]])
r = wrist_calib.solve(moved)
assert r["left_out"] == [5] and max(r["errors"]) < 1.0, (r["left_out"], r["errors"])

picture = wrist_calib.BOARD.generateImage((525, 735), marginSize=0, borderBits=1)      # the printed board is found
corners, ids = wrist_calib.find_board(cv2.cvtColor(cv2.copyMakeBorder(picture, 80, 80, 80, 80, cv2.BORDER_CONSTANT, value=255),
                                                   cv2.COLOR_GRAY2BGR))
assert len(ids) == 24, len(ids)
assert len(wrist_calib.find_board(np.full((720, 1280, 3), 200, np.uint8))[1]) == 0

with tempfile.TemporaryDirectory() as tmp:           # the print file: one A4 page holding the picture
    wrist_calib.write_pdf(Path(tmp) / "b.pdf", picture, 175, 245, "note")
    pdf = (Path(tmp) / "b.pdf").read_bytes()
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF") and b"/Width 525 /Height 735" in pdf
print("wrist_calib: ok")
