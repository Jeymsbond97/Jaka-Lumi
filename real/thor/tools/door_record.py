"""Record the door for the door greeter's replay tests (tests/test_door_replay.py): both cameras' frames (half size),
their depth (quarter size), the head's pose (waist, yaw) and the lidar, while someone is about. Moves nothing.

    python tools/door_record.py [minutes]      # default 60; writes tests/data/door_clips/<start>/

A clip starts when either camera's service sees a person, or the lidar sees something new (closer than the room's
own background) within 7 m ahead, and ends POST_S after the last such look; PRE_S before it is kept too. People are
in the pictures: tests/data/door_clips/ stays local (.gitignore).

One clip folder: frames.jsonl ({t, cam, n, pose: head_pose [lift, waist, yaw, pitch], yaw, people: the service's}),
<cam>_<n>.jpg (640 x 360), <cam>_<n>.npz (depth mm, 320 x 180) and lidar.jsonl ({t, r: ranges cm}, the first line
the scan's angles). The lidar comes at about 1 Hz through the base's rosbridge (the sensor runs at 15 Hz).
"""
import collections
import json
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from robot import rosbridge
from vision import camview

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "data" / "door_clips"
CAMS = ("torso", "head")
PRE_S, POST_S = 4.0, 4.0     # s kept before the first and after the last sign of someone
BG_EVERY_S = 2.0             # s between scans taken into the lidar's background
BG_N = 60                    # scans in it (two minutes)
NEW_M = 0.3                  # m closer than the background: something new on that ray
NEW_RAYS = 4                 # rays of it (a leg at 3 m spans ~3 rays)
AHEAD_M = 7.0                # m; only that near counts (the room and the door)
CLIP_MAX_S = 600.0           # s a clip lasts at most (people all the time: one clip after the other)

_scan = {"msg": None, "t": 0.0}


def _lidar():
    """The lidar's scans, kept in _scan, on one rosbridge connection (opened again when it drops)."""
    while True:
        try:
            s, buf = rosbridge._connect(3.0)
            with s:
                s.sendall(rosbridge.client_frame(json.dumps({"op": "subscribe", "topic": "/scan",
                                                             "queue_length": 1}).encode()))
                while True:
                    msg, buf = rosbridge.read_message(s, buf)
                    if msg.get("op") == "publish":
                        _scan.update(msg=msg["msg"], t=time.time())
        except Exception as e:
            print("lidar:", repr(e), flush=True)
            time.sleep(2.0)


def _ranges(msg):
    return np.array([r if r is not None and msg["range_min"] <= r <= msg["range_max"] else 0.0
                     for r in msg["ranges"]], np.float32)


def main(minutes):
    threading.Thread(target=_lidar, daemon=True).start()
    end = time.time() + minutes * 60
    bg, bg_at = collections.deque(maxlen=BG_N), 0.0
    pre = collections.deque()                     # (t, kind, payload) not yet written
    clip, clip_t, last_seen, last_m, scan_t, n = None, 0.0, 0.0, {c: 0.0 for c in CAMS}, 0.0, 0
    while time.time() < end:
        now = time.time()
        seen = False
        for cam in CAMS:
            camview.want(cam)
            try:
                m = camview.raw_path(cam).stat().st_mtime
            except FileNotFoundError:
                continue
            if m == last_m[cam]:
                continue
            last_m[cam] = m
            img = cv2.imread(str(camview.raw_path(cam)))
            if img is None:
                continue
            try:
                det = json.loads(camview.det_path(cam).read_text())
                head = json.loads(camview.det_path("head").read_text())
            except (FileNotFoundError, ValueError):
                continue
            depth = camview.depth(cam)
            people = det.get("people") or []
            seen |= bool(people) and now - det.get("time", 0) < 2.0
            n += 1
            pre.append((m, "frame", dict(cam=cam, n=n, img=cv2.resize(img, (640, 360), interpolation=cv2.INTER_AREA),
                                         depth=None if depth is None else depth[::4, ::4].copy(),
                                         pose=head.get("head_pose"), yaw=det.get("head_yaw"),
                                         people=[{k: p.get(k) for k in ("box", "distance_m", "angle_deg")}
                                                 for p in people])))
        if _scan["msg"] is not None and _scan["t"] != scan_t:
            scan_t = _scan["t"]
            r = _ranges(_scan["msg"])
            if now - bg_at > BG_EVERY_S:
                bg.append(r)
                bg_at = now
            if len(bg) >= 5:
                b = np.median(np.stack(bg), axis=0)
                a = _scan["msg"]["angle_min"] + np.arange(len(r)) * _scan["msg"]["angle_increment"]
                new = (r > 0) & ((b == 0) | (r < b - NEW_M)) & (r * np.cos(a) < AHEAD_M) & (r * np.cos(a) > -0.5)
                seen |= int(new.sum()) >= NEW_RAYS
            pre.append((scan_t, "scan", (np.round(r * 100).astype(int).tolist(), _scan["msg"])))
        if seen:
            last_seen = now
        if clip is None and seen:
            clip, clip_t = OUT / time.strftime("%Y%m%d_%H%M%S"), now
            clip.mkdir(parents=True, exist_ok=True)
            (clip / "intrinsics.json").write_text(json.dumps({c: camview.intrinsics(c) for c in CAMS}))
            print(time.strftime("%H:%M:%S"), "clip", clip.name, flush=True)
        if clip is not None:
            while pre:
                _write(clip, *pre.popleft())
            if now - last_seen > POST_S or now - clip_t > CLIP_MAX_S:
                print(time.strftime("%H:%M:%S"), "clip end", clip.name, flush=True)
                clip = None
        else:
            while pre and pre[0][0] < now - PRE_S:
                pre.popleft()
        time.sleep(0.02)


def _write(clip, t, kind, data):
    if kind == "scan":
        r, msg = data
        path = clip / "lidar.jsonl"
        with path.open("a") as f:
            if f.tell() == 0:
                f.write(json.dumps({"angle_min": msg["angle_min"], "angle_increment": msg["angle_increment"]}) + "\n")
            f.write(json.dumps({"t": round(t, 3), "r": r}) + "\n")
        return
    cam, n = data["cam"], data["n"]
    cv2.imwrite(str(clip / f"{cam}_{n}.jpg"), data["img"], [cv2.IMWRITE_JPEG_QUALITY, 90])
    if data["depth"] is not None:
        np.savez_compressed(clip / f"{cam}_{n}.npz", d=data["depth"])
    with (clip / "frames.jsonl").open("a") as f:
        f.write(json.dumps({"t": round(t, 3), "cam": cam, "n": n, "pose": data["pose"], "yaw": data["yaw"],
                            "depth": data["depth"] is not None, "people": data["people"]}) + "\n")


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 60.0)
