"""The camera on the arm: a Logitech C920 fixed above the gripper, looking along the fingers.

The mount holds it the right way up (the picture is upright when the gripper is level with the camera on top), so
frames are passed on as they come; ROTATE turns them here if the mount ever changes. Autofocus is off: it hunts while the arm moves and locks on the background behind a thin object. The focus is set
by name instead (FOCUS). The camera has no depth; distances come from the torso / head cameras or from the table plane.

    python vision/wrist_cam.py                  # one frame -> logs/wrist_cam.jpg, with the settings in use
    python vision/wrist_cam.py grip             # the same at another focus (a name from FOCUS or a number 0-250)
    python vision/wrist_cam.py sweep            # sharpness at every focus step: the value to put into FOCUS
    python vision/wrist_cam.py sweep 150 250 5  # a finer sweep
    python vision/wrist_cam.py view [focus]     # live picture in a browser: http://<robot>:8102 (Ctrl+C ends it)

Only one program can have the camera open: end `view` before starting anything else that uses it.
"""
import json
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEVICE = "/dev/v4l/by-id/usb-046d_HD_Pro_Webcam_C920-video-index0"   # by name: /dev/videoN changes when it is re-plugged
SIZE = (1280, 720)           # 30 frames a second as MJPG; 1920x1080 gives 26
ROTATE = None                # cv2.ROTATE_180 for a camera mounted upside down; None = as the camera gives it
FOCUS = {"far": 10,          # 0-250 in steps of 5, 0 = far. Measured by `sweep`: the room is sharp at 0-20,
         "table": 30,        # the table from about 20 cm, where the camera looks down before a pick (30-35),
         "grip": 205}        # a stem held between the fingers at 200-210
FOCUS_SETTLE_S = 0.7         # the lens needs this long to reach a new focus
DROP_FRAMES = 4              # frames buffered before a change, read and thrown away
SNAPSHOT = ROOT / "logs" / "wrist_cam.jpg"
VIEW_PORT = 8102             # the live picture: http://<robot>:8102
VIEW_QUALITY = 80            # JPEG quality of the live picture
CALIB = ROOT / "data" / "wrist_cam_calib.json"   # lens + camera on the flange, written by vision/wrist_calib.py (local)
VIEW_PAGE = (b"<!doctype html><title>Wrist camera</title><body style='margin:0;background:#111'>"
             b"<img src='/live.mjpg' style='width:100%;height:100vh;object-fit:contain'>")


def focus_value(focus):
    """A FOCUS name or a number -> the camera's focus value."""
    if isinstance(focus, str) and not focus.lstrip("-").isdigit():
        if focus not in FOCUS:
            raise ValueError(f"unknown focus {focus!r}: one of {sorted(FOCUS)} or 0-250")
        return FOCUS[focus]
    value = int(focus)
    if not 0 <= value <= 250:
        raise ValueError(f"focus {value} is outside 0-250")
    return value - value % 5


def sharpness(frame):
    """How sharp a picture (or a part of one) is: higher is sharper. Only comparable on the same scene."""
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


class WristCam:
    """The open camera. read() gives the newest frame; it opens the camera again after a USB drop."""

    def __init__(self, focus="far", device=DEVICE, opener=cv2.VideoCapture):
        self.device, self.opener = device, opener
        self.focus_now = focus_value(focus)
        self.cap = None
        self.open()

    def open(self):
        self.close()
        cap = self.opener(self.device, cv2.CAP_V4L2)
        if not cap.isOpened():
            raise ConnectionError(f"the wrist camera does not open ({self.device}): is the USB cable in, or has another "
                                  "program (wrist_cam.py view, wrist_calib.py) got it open?")
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, SIZE[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, SIZE[1])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)          # the newest frame, not one from a second ago
        cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
        cap.set(cv2.CAP_PROP_FOCUS, self.focus_now)
        self.cap = cap
        time.sleep(FOCUS_SETTLE_S)
        self._drop()

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _drop(self):
        for _ in range(DROP_FRAMES):
            self.cap.read()

    def focus(self, focus):
        """Set the focus (a FOCUS name or 0-250) and wait until the lens is there."""
        value = focus_value(focus)
        if value != self.focus_now:
            self.cap.set(cv2.CAP_PROP_FOCUS, value)
            self.focus_now = value
            time.sleep(FOCUS_SETTLE_S)
            self._drop()
        return value

    def read(self):
        """The newest frame (BGR), turned by ROTATE. Opens the camera once more when it stopped answering."""
        ok, frame = self.cap.read() if self.cap is not None else (False, None)
        if not ok:
            self.open()
            ok, frame = self.cap.read()
            if not ok:
                raise ConnectionError("the wrist camera gives no picture")
        return frame if ROTATE is None else cv2.rotate(frame, ROTATE)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@dataclass
class Calib:
    """The wrist camera's calibration: lens (K, dist), where it sits on the flange (T_flange_cam, mm) and the focus it
    holds for. Pictures taken at another focus are slightly off (the lens moves)."""
    K: np.ndarray
    dist: np.ndarray
    T_flange_cam: np.ndarray
    size: tuple
    focus: int
    euler: str = "Rz Ry Rx"


_calib_cache = {}


def load_calib(path=CALIB):
    """Calib from data/wrist_cam_calib.json (read again when the file changes)."""
    path = Path(path)
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        raise FileNotFoundError(f"{path} is missing: calibrate the wrist camera first (vision/wrist_calib.py)") from None
    hit = _calib_cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    d = json.loads(path.read_text())
    c = Calib(np.array(d["K"], float), np.array(d["dist"], float).ravel(), np.array(d["T_flange_cam"], float),
              tuple(d.get("size", SIZE)), int(d.get("focus", FOCUS["table"])), d.get("euler", "Rz Ry Rx"))
    _calib_cache[str(path)] = (mtime, c)
    return c


def camera_pose(flange_position, calib=None):
    """4x4 camera pose in the arm base frame (mm) at the flange pose `flange_position` (get_data's actual_position:
    x, y, z mm, rx, ry, rz deg, R = Rz Ry Rx)."""
    from vision.calib import flange_pose
    calib = calib or load_calib()
    return flange_pose(flange_position, calib.euler) @ calib.T_flange_cam


def as_plane(plane):
    """(point, unit normal) of a plane given as a height z (mm, horizontal) or as (point, normal)."""
    if np.isscalar(plane):
        return np.array([0.0, 0.0, float(plane)]), np.array([0.0, 0.0, 1.0])
    point, normal = (np.asarray(v, float) for v in plane)
    return point, normal / np.linalg.norm(normal)


def pixel_rays(pixels, flange_position, calib=None):
    """(camera centre, unit ray directions Nx3) in the arm base frame for picture pixels Nx2 (lens distortion undone)."""
    calib = calib or load_calib()
    uv = np.asarray(pixels, np.float64).reshape(-1, 1, 2)
    xy = cv2.undistortPoints(uv, calib.K, calib.dist).reshape(-1, 2)
    T = camera_pose(flange_position, calib)
    d = np.column_stack([xy, np.ones(len(xy))]) @ T[:3, :3].T
    return T[:3, 3], d / np.linalg.norm(d, axis=1, keepdims=True)


def pixel_to_table(pixels, flange_position, plane, calib=None):
    """Points (Nx3, arm base frame, mm) where the lines of sight of picture pixels Nx2 meet the plane (a height z or
    (point, normal)). NaN for a pixel looking away from the plane."""
    origin, rays = pixel_rays(pixels, flange_position, calib)
    p0, n = as_plane(plane)
    along = rays @ n
    with np.errstate(divide="ignore", invalid="ignore"):
        t = ((p0 - origin) @ n) / along
    t = np.where((t > 0) & np.isfinite(t), t, np.nan)
    return origin + rays * t[:, None]


def table_to_pixel(points, flange_position, calib=None):
    """Picture pixels Nx2 of arm base points Nx3 (with the lens distortion); NaN for points behind the camera."""
    calib = calib or load_calib()
    T = np.linalg.inv(camera_pose(flange_position, calib))
    P = np.asarray(points, float).reshape(-1, 3) @ T[:3, :3].T + T[:3, 3]
    uv, _ = cv2.projectPoints(P.reshape(-1, 1, 3), np.zeros(3), np.zeros(3), calib.K, calib.dist)
    uv = uv.reshape(-1, 2)
    uv[P[:, 2] <= 0] = np.nan
    return uv


class View:
    """The live picture for a browser. Whoever reads the camera calls show(frame); nothing is encoded while nobody
    is watching."""

    def __init__(self, port=VIEW_PORT):
        view = self
        self.jpeg, self.watchers, self.fresh = None, 0, threading.Condition()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path != "/live.mjpg":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(VIEW_PAGE)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                view.watchers += 1
                try:
                    while True:
                        with view.fresh:
                            view.fresh.wait(timeout=2.0)
                            jpeg = view.jpeg
                        if jpeg:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n")
                except OSError:                     # the browser closed the page
                    pass
                finally:
                    view.watchers -= 1

        self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def show(self, frame):
        if self.watchers:
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, VIEW_QUALITY])
            if ok:
                with self.fresh:
                    self.jpeg = buf.tobytes()
                    self.fresh.notify_all()


def sweep(cam, lo=0, hi=250, step=25):
    """Sharpness of the whole picture and of its middle at every focus step -> [(focus, whole, middle)]."""
    rows = []
    for value in range(lo, hi + 1, step):
        cam.focus(value)
        frame = cam.read()
        h, w = frame.shape[:2]
        rows.append((value, sharpness(frame), sharpness(frame[h // 4:3 * h // 4, w // 3:2 * w // 3])))
    return rows


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["sweep"]:
        lo, hi, step = (int(a) for a in args[1:4]) if len(args) >= 4 else (0, 250, 25)
        with WristCam() as cam:
            rows = sweep(cam, lo, hi, step)
        for value, whole, middle in rows:
            print(f"focus {value:3d}   whole {whole:7.1f}   middle {middle:7.1f}")
        print("sharpest: whole", max(rows, key=lambda r: r[1])[0], " middle", max(rows, key=lambda r: r[2])[0])
    elif args[:1] == ["view"]:
        view = View()
        with WristCam(args[1] if len(args) > 1 else "far") as cam:
            print(f"live picture on port {VIEW_PORT}, focus {cam.focus_now}", flush=True)
            try:
                while True:
                    view.show(cam.read())
            except KeyboardInterrupt:
                pass
    else:
        with WristCam(args[0] if args else "far") as cam:
            frame = cam.read()
            SNAPSHOT.parent.mkdir(exist_ok=True)
            cv2.imwrite(str(SNAPSHOT), frame)
            print(f"{frame.shape[1]}x{frame.shape[0]}, focus {cam.focus_now}, sharpness {sharpness(frame):.1f} -> {SNAPSHOT}")
