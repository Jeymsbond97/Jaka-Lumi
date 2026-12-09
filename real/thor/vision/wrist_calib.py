"""Wrist camera calibration with a printed board lying still on a table (eye-in-hand).

The board (BOARD, a ChArUco board on one A4 sheet) does not move; the arm carries the camera around it. Each sample
stores where the arm controller says the flange is and where the board's corners are in the picture. solve() finds
from them the camera's lens values (K, distortion) and two fixed transforms: the camera on the flange and the board
in the arm base frame.

    python vision/wrist_calib.py board      # the board to print -> logs/wrist_board.pdf (A4, 100 %, no scaling)
    python vision/wrist_calib.py focus      # camera over the board at working distance: the focus to put into
                                            # wrist_cam.FOCUS["table"]
    python vision/wrist_calib.py collect    # move the arm by hand; every still pose with the board in view is saved
                                            # and Lumi says "Saved, N". Live picture: http://<robot>:8102
    python vision/wrist_calib.py solve      # compute data/wrist_cam_calib.json, print the error of every sample
    python vision/wrist_calib.py check      # live: where the camera puts the board now vs where solve() put it, in mm
    python vision/wrist_calib.py clear      # forget the samples

The lens values belong to one focus: samples are taken at FOCUS["table"] and the result names it. Keep the lift, the
waist and the robot's base where they are during a session: the arm base moves with them and the board would no
longer be still in its frame.
"""
import json
import shutil
import sys
import time
import zlib
from pathlib import Path

import cv2
import numpy as np

from robot import arm, head
from vision import calib, wrist_cam

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "data" / "calib_samples_wrist"
RESULT = ROOT / "data" / "wrist_cam_calib.json"
BOARD_PDF = ROOT / "logs" / "wrist_board.pdf"
SQUARES = (5, 7)                  # squares across and down the sheet
DRAWN_SQUARE_MM, DRAWN_MARKER_MM = 35.0, 26.0   # as drawn in the PDF: a square and the marker inside a white one
PRINT_SCALE = 167.0 / 175.0       # the sheet in use against the drawing: its 5 squares measure 167 mm (owner's ruler);
                                  # 1.0 for a print that came out at 100 %
SQUARE_MM, MARKER_MM = DRAWN_SQUARE_MM * PRINT_SCALE, DRAWN_MARKER_MM * PRINT_SCALE
DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_5X5_50)   # not the 4X4 family of the gripper marker (calib.py)
BOARD = cv2.aruco.CharucoBoard(SQUARES, SQUARE_MM, MARKER_MM, DICT)
DETECTOR = cv2.aruco.CharucoDetector(BOARD)
PRINT_PX_PER_MM = 12              # resolution of the printed picture (about 305 dpi)
MIN_CORNERS = 12                  # of the board's 24 inner corners a sample must show
MIN_SAMPLES = 12                  # fewer do not pin the lens values down
MAX_SAMPLES = 30
MIN_TURN_PAIR_DEG = 5.0           # pairs of samples turned less than this carry no axis information
BOARD_W, BOARD_H = SQUARES[0] * SQUARE_MM, SQUARES[1] * SQUARE_MM
BOARD_CORNERS = np.array([[0, 0, 0, 1], [BOARD_W, 0, 0, 1], [BOARD_W, BOARD_H, 0, 1], [0, BOARD_H, 0, 1]], float).T
BOARD_CENTRE = np.array([BOARD_W / 2, BOARD_H / 2, 0, 1.0])


# ---------- the board ----------
def write_pdf(path, grey, width_mm, height_mm, note):
    """One A4 page with the picture at exactly width_mm x height_mm in the middle and a line of text under it."""
    pt = 72 / 25.4
    page_w, page_h, w, h = 210 * pt, 297 * pt, width_mm * pt, height_mm * pt
    x, y = (page_w - w) / 2, (page_h - h) / 2
    picture = zlib.compress(grey.tobytes(), 9)
    content = (f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {y:.3f} cm /Im0 Do Q\n"
               f"BT /F1 10 Tf {x:.2f} {y - 18:.2f} Td ({note}) Tj ET").encode()

    def stream(header, data):
        return header.encode() + b"\nstream\n" + data + b"\nendstream"

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w:.2f} {page_h:.2f}] /Contents 5 0 R "
                f"/Resources << /XObject << /Im0 4 0 R >> /Font << /F1 6 0 R >> >> >>").encode(),
               stream(f"<< /Type /XObject /Subtype /Image /Width {grey.shape[1]} /Height {grey.shape[0]} "
                      f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(picture)} >>", picture),
               stream(f"<< /Length {len(content)} >>", content),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(bytes(out))


def board():
    w, h = SQUARES[0] * DRAWN_SQUARE_MM, SQUARES[1] * DRAWN_SQUARE_MM
    size = (int(w * PRINT_PX_PER_MM), int(h * PRINT_PX_PER_MM))
    BOARD_PDF.parent.mkdir(exist_ok=True)
    write_pdf(BOARD_PDF, BOARD.generateImage(size, marginSize=0, borderBits=1), w, h,
              f"Lumi wrist camera board. Print at 100 %, no scaling: the {SQUARES[0]} squares are {w:.0f} mm wide.")
    print(f"{BOARD_PDF}: print on A4 at 100 %, measure the width of the {SQUARES[0]} squares ({w:.0f} mm as drawn) "
          "and put it into PRINT_SCALE")


def find_board(frame):
    """(corners Nx2, ids N) of the board's inner corners seen in the picture; empty arrays when it is not in view."""
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    corners, ids, _, _ = DETECTOR.detectBoard(grey)
    if ids is None or len(ids) == 0:
        return np.empty((0, 2)), np.empty(0, int)
    return corners.reshape(-1, 2).astype(float), ids.ravel().astype(int)


def match(corners, ids):
    """Board points (mm) and picture points of the seen corners, as OpenCV's calibration wants them."""
    return BOARD.matchImagePoints(np.asarray(corners, np.float32).reshape(-1, 1, 2), np.asarray(ids, np.int32).reshape(-1, 1))


def draw(frame, corners, ids, text):
    out = frame.copy()
    if len(ids):
        cv2.aruco.drawDetectedCornersCharuco(out, np.asarray(corners, np.float32).reshape(-1, 1, 2),
                                             np.asarray(ids, np.int32).reshape(-1, 1), (0, 255, 0))
    cv2.putText(out, text, (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)
    return out


# ---------- collect ----------
def table_focus():
    if "table" not in wrist_cam.FOCUS:
        sys.exit('wrist_cam.FOCUS has no "table" focus yet: hold the camera over the board at working distance, '
                 "run `wrist_calib.py focus` and put the value there")
    return wrist_cam.FOCUS["table"]


def focus():
    """The sharpest focus for the scene in view (the board at working distance): a coarse sweep, then steps of 5."""
    with wrist_cam.WristCam() as cam:
        coarse = max(wrist_cam.sweep(cam, 0, 250, 25), key=lambda r: r[1])[0]
        rows = wrist_cam.sweep(cam, max(0, coarse - 20), min(250, coarse + 20), 5)
        for value, whole, _ in rows:
            print(f"focus {value:3d}   sharpness {whole:7.1f}")
        best = max(rows, key=lambda r: r[1])[0]
        cam.focus(best)
        seen = len(find_board(cam.read())[1])
    print(f'sharpest at {best} ({seen} board corners seen there): wrist_cam.FOCUS["table"] = {best}')


def load_samples():
    return [json.loads(p.read_text()) for p in sorted(SAMPLES_DIR.glob("sample_*.json"))]


def collect():
    focus_value = table_focus()
    SAMPLES_DIR.mkdir(exist_ok=True)
    samples = load_samples()
    if any(s["focus"] != focus_value for s in samples):
        sys.exit(f"the saved samples were taken at another focus than {focus_value}: `wrist_calib.py clear` first")
    view = wrist_cam.View()
    print(f"focus {focus_value}, {len(samples)} samples so far; move the arm, hold it still. "
          f"Live picture on port {wrist_cam.VIEW_PORT}", flush=True)
    joints, still_since, warned, polled, d = None, time.time(), False, 0.0, None
    with wrist_cam.WristCam(focus_value) as cam:
        try:
            while len(samples) < MAX_SAMPLES:
                frame = cam.read()
                corners, ids = find_board(frame)
                view.show(draw(frame, corners, ids, f"saved {len(samples)}   corners {len(ids)}"))
                if time.time() - polled < calib.POLL_S:
                    continue
                polled = time.time()
                try:
                    d = arm.cmd("get_data")
                    q = np.array(d["joint_actual_position"])
                except (KeyError, OSError, ValueError) as e:   # now and then a reply without the arm state
                    print(f"  (arm state unavailable: {e})", flush=True)
                    continue
                if joints is None or np.max(np.abs(q - joints)) > calib.STILL_DEG:
                    joints, still_since, warned = q, time.time(), False
                    continue
                if time.time() - still_since < calib.STILL_S:
                    continue
                F = calib.flange_pose(d["actual_position"])
                if any(np.linalg.norm(np.array(s["flange"])[:3, 3] - F[:3, 3]) < calib.MIN_MOVE_MM and
                       calib.angle_between(np.array(s["flange"])[:3, :3], F[:3, :3]) < calib.MIN_TURN_DEG for s in samples):
                    continue                                   # same pose as a saved sample: wait for a new one
                if len(ids) < MIN_CORNERS:
                    if not warned:
                        calib.say("I can't see the board.")
                        warned = True
                    continue
                n = len(samples) + 1
                sample = {"position": d["actual_position"], "flange": F.tolist(), "corners": corners.tolist(), "ids": ids.tolist(),
                          "size": [frame.shape[1], frame.shape[0]], "focus": focus_value, "joints": q.tolist(),
                          "body": head.status(), "time": time.time()}
                (SAMPLES_DIR / f"sample_{n:02d}.json").write_text(json.dumps(sample))
                cv2.imwrite(str(SAMPLES_DIR / f"sample_{n:02d}.jpg"), frame)
                samples.append(sample)
                print(f"  #{n}: flange {F[:3, 3].round(0)} mm, {len(ids)} corners", flush=True)
                calib.say(f"Saved, {n}.")
        except KeyboardInterrupt:
            pass
    print(f"{len(samples)} samples in {SAMPLES_DIR}")


# ---------- solve ----------
def lens(samples):
    """(rms in pixels, K, distortion, board pose in the camera frame for every sample) from the corners alone."""
    points = [match(s["corners"], s["ids"]) for s in samples]
    rms, K, dist, rvecs, tvecs = cv2.calibrateCamera([p[0] for p in points], [p[1] for p in points], tuple(samples[0]["size"]),
                                                     None, None, flags=cv2.CALIB_FIX_K3)
    return rms, K, dist.ravel(), [calib.matrix(cv2.Rodrigues(r)[0], t) for r, t in zip(rvecs, tvecs)]


def least_squares(residuals, p, turns, iterations=60):
    """Levenberg-Marquardt with a numeric Jacobian; `turns` marks the parameters in radians (the rest are mm)."""
    lam, r = 1e-3, residuals(p)
    for _ in range(iterations):
        J = np.empty((r.size, p.size))
        for k in range(p.size):
            dp = np.zeros(p.size)
            dp[k] = 1e-6 if turns[k] else 1e-3
            J[:, k] = (residuals(p + dp) - r) / dp[k]
        step = np.linalg.solve(J.T @ J + lam * np.diag(np.diag(J.T @ J)), -J.T @ r)
        r_new = residuals(p + step)
        if r_new @ r_new < r @ r:
            p, r, lam = p + step, r_new, lam / 3
            if np.linalg.norm(step) < 1e-7:
                break
        else:
            lam *= 5
    return p


def hand_eye(flange, boards):
    """Camera on the flange (X), board in the arm base frame (Y) and each sample's error in mm at the board centre.

    Each sample i gives F_i X M_i = Y (F flange in base, M board in camera). For two samples:
    (F_j^-1 F_i) X = X (M_j M_i^-1), an AX = XB problem for X; Y follows, then both are refined on the board's
    four corners."""
    As, Bs = [], []
    for i in range(len(flange)):
        for j in range(i + 1, len(flange)):
            A = np.linalg.inv(flange[j]) @ flange[i]
            if np.degrees(np.linalg.norm(calib.rotation_log(A[:3, :3]))) > MIN_TURN_PAIR_DEG:
                As.append(A)
                Bs.append(boards[j] @ np.linalg.inv(boards[i]))
    if len(As) < 3:
        sys.exit("the samples hardly differ in orientation: tilt the camera differently between samples")
    X = calib.solve_ax_xb(As, Bs)
    Ys = [F @ X @ M for F, M in zip(flange, boards)]
    Y = calib.matrix(calib.mean_rotation([T[:3, :3] for T in Ys]), np.mean([T[:3, 3] for T in Ys], axis=0))

    def unpack(p):
        return calib.matrix(cv2.Rodrigues(p[:3])[0], p[3:6]), calib.matrix(cv2.Rodrigues(p[6:9])[0], p[9:12])

    def residuals(p):
        X, Y = unpack(p)
        return np.concatenate([((F @ X @ M - Y) @ BOARD_CORNERS)[:3].ravel() for F, M in zip(flange, boards)])

    p = np.concatenate([calib.rotation_log(X[:3, :3]), X[:3, 3], calib.rotation_log(Y[:3, :3]), Y[:3, 3]])
    X, Y = unpack(least_squares(residuals, p, turns=[True] * 3 + [False] * 3 + [True] * 3 + [False] * 3))
    errors = [float(np.linalg.norm(((F @ X @ M - Y) @ BOARD_CENTRE)[:3])) for F, M in zip(flange, boards)]
    return X, Y, errors


def solve(samples):
    """Everything from the samples: lens values, camera on the flange, board in the base frame, errors, the order of
    the controller's angles that fits (calib.EULER) and the samples left out as outliers."""
    rms, K, dist, boards = lens(samples)
    best = None
    for order in calib.EULER:
        flange = [calib.flange_pose(s["position"], order) for s in samples]
        X, Y, errors = hand_eye(flange, boards)
        if best is None or np.median(errors) < np.median(best["errors"]):
            best = {"order": order, "X": X, "Y": Y, "errors": errors, "left_out": []}
    limit = max(calib.OUTLIER_FACTOR * float(np.median(best["errors"])), calib.OUTLIER_MIN_MM)
    bad = [i for i, e in enumerate(best["errors"]) if e > limit]
    if bad and len(samples) - len(bad) >= MIN_SAMPLES:        # an arm still moving, a blurred or steep view
        keep = [i for i in range(len(samples)) if i not in bad]
        flange = [calib.flange_pose(samples[i]["position"], best["order"]) for i in keep]
        X, Y, errors = hand_eye(flange, [boards[i] for i in keep])
        best.update(X=X, Y=Y, errors=errors, left_out=[i + 1 for i in bad])
    return dict(best, rms_px=float(rms), K=K, dist=dist)


def run_solve():
    samples = load_samples()
    if len(samples) < MIN_SAMPLES:
        sys.exit(f"{len(samples)} samples: at least {MIN_SAMPLES} are needed")
    r = solve(samples)
    for n, e in zip([i + 1 for i in range(len(samples)) if i + 1 not in r["left_out"]], r["errors"]):
        print(f"  #{n}: {e:5.1f} mm")
    if r["left_out"]:
        print(f"  left out as outliers: {r['left_out']}")
    result = {"device": "Logitech C920 046d:08e5", "size": samples[0]["size"], "focus": samples[0]["focus"],
              "rms_px": r["rms_px"], "K": r["K"].tolist(), "dist": r["dist"].tolist(),
              "T_flange_cam": r["X"].tolist(), "T_base_board": r["Y"].tolist(), "euler": r["order"],
              "error_mm": {"median": float(np.median(r["errors"])), "max": float(max(r["errors"]))},
              "samples": len(r["errors"]), "square_mm": SQUARE_MM, "time": time.strftime("%Y-%m-%d %H:%M")}
    RESULT.write_text(json.dumps(result, indent=1))
    print(f"lens: {r['rms_px']:.2f} px rms, fx {r['K'][0, 0]:.0f} fy {r['K'][1, 1]:.0f} cx {r['K'][0, 2]:.0f} cy {r['K'][1, 2]:.0f}")
    print(f"camera on the flange: {r['X'][:3, 3].round(1)} mm")
    print(f"error: median {result['error_mm']['median']:.1f} mm, max {result['error_mm']['max']:.1f} mm -> {RESULT}")


def check():
    """Live: the board centre in the arm base frame as the camera sees it now, against where solve() put it."""
    c = json.loads(RESULT.read_text())
    K, dist, X, Y = (np.array(c[k]) for k in ("K", "dist", "T_flange_cam", "T_base_board"))
    view = wrist_cam.View()
    told = 0.0
    with wrist_cam.WristCam(c["focus"]) as cam:
        try:
            while True:
                frame = cam.read()
                corners, ids = find_board(frame)
                text = "no board"
                if len(ids) >= MIN_CORNERS:
                    obj, img = match(corners, ids)
                    ok, rvec, tvec = cv2.solvePnP(obj, img, K, dist)
                    F = calib.flange_pose(arm.cmd("get_data")["actual_position"], c["euler"])
                    off = ((F @ X @ calib.matrix(cv2.Rodrigues(rvec)[0], tvec) - Y) @ BOARD_CENTRE)[:3]
                    text = f"{np.linalg.norm(off):.1f} mm off  (x {off[0]:+.1f}  y {off[1]:+.1f}  z {off[2]:+.1f})"
                view.show(draw(frame, corners, ids, text))
                if time.time() - told > 1.0:
                    print(text, flush=True)
                    told = time.time()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "clear":
        shutil.rmtree(SAMPLES_DIR, ignore_errors=True)
        print("samples forgotten")
    elif command in ("board", "focus", "collect", "check"):
        globals()[command]()
    elif command == "solve":
        run_solve()
    else:
        sys.exit(__doc__)
