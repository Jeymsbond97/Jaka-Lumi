"""Self-check of vision/wrist_cam.py with a stand-in camera: python tests/test_wrist_cam.py. Never opens the real one."""
import cv2
import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from vision import wrist_cam

wrist_cam.FOCUS_SETTLE_S = 0.0


class FakeCapture:
    """Answers like cv2.VideoCapture: a frame with one white corner, and it fails `fail` reads in a row on request."""
    opened = 0

    def __init__(self, device, api):
        FakeCapture.opened += 1
        self.props, self.fail = {}, 0

    def isOpened(self):
        return True

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def read(self):
        if self.fail:
            self.fail -= 1
            return False, None
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[:10, :10] = 255                       # top left in the camera's own picture
        return True, frame

    def release(self):
        pass


assert wrist_cam.focus_value("grip") == wrist_cam.FOCUS["grip"]
assert wrist_cam.focus_value("205") == 205 and wrist_cam.focus_value(203) == 200       # steps of 5
for bad in ("near", 300, -5):
    try:
        wrist_cam.focus_value(bad)
        raise AssertionError(f"{bad!r} accepted")
    except ValueError:
        pass

cam = wrist_cam.WristCam("far", opener=FakeCapture)
assert cam.cap.props[cv2.CAP_PROP_AUTOFOCUS] == 0, "autofocus stays off"
assert cam.cap.props[cv2.CAP_PROP_FOCUS] == wrist_cam.FOCUS["far"]
frame = cam.read()
assert frame.shape == (720, 1280, 3)
assert frame[0, 0, 0] == 255 and frame[-1, -1, 0] == 0, "the picture comes as the camera gives it"
wrist_cam.ROTATE = cv2.ROTATE_180                    # a camera mounted upside down
frame = cam.read()
assert frame[-1, -1, 0] == 255 and frame[0, 0, 0] == 0, "the picture is turned 180°"
wrist_cam.ROTATE = None

assert cam.focus("grip") == wrist_cam.FOCUS["grip"] and cam.cap.props[cv2.CAP_PROP_FOCUS] == wrist_cam.FOCUS["grip"]

before = FakeCapture.opened                          # a USB drop: the read fails, the camera is opened again,
cam.cap.fail = 1                                     # and the focus in use is set again
assert cam.read().shape == (720, 1280, 3) and FakeCapture.opened == before + 1
assert cam.cap.props[cv2.CAP_PROP_FOCUS] == wrist_cam.FOCUS["grip"] and cam.cap.props[cv2.CAP_PROP_AUTOFOCUS] == 0

flat = np.full((100, 100, 3), 128, np.uint8)
edges = flat.copy(); edges[:, ::2] = 0
assert wrist_cam.sharpness(edges) > wrist_cam.sharpness(flat) == 0.0
cam.close()
print("wrist_cam: ok")
