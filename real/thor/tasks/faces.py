"""Photos of the staff's faces for Lumi to know them by name (owner, 2026-12-29: the staff agreed). For one day it watches
both cameras and keeps the best few photos of each person it sees from the front.

    .venv/bin/python -m tasks.faces run      # until midnight, on the day it is started
    .venv/bin/python -m tasks.faces sheet    # one picture with everyone of today, numbered

Kept on this robot only, never in git: data/faces/<day>/<number>/ (photos and the face's numbers, people.json). Days
older than KEEP_DAYS are deleted at the start of a run: whoever was not named by then is not kept."""
import datetime
import json
import os
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np

DIR = Path(__file__).resolve().parents[1] / "data" / "faces"
KEEP_DAYS = 2
MIN_W = 34                   # px of a face at least (about 2.8 m away)
SCORE = 0.72                 # YuNet's score at least
TURN_MAX = 0.9               # nose off the middle of the eyes, in eye distances: more is a full profile
SHARP_MIN = 5.0              # variance of the Laplacian of the face at 112 px: below, blurred (5 at 39 px, 159-507 near)
GOOD = (42, 0.85, 0.42, 10.0)   # the same four of a good face: only these say who someone is once there is one of them;
                             # the others (from the side, someone passing by) are photos until a better one comes
EDGE = 0.1                   # of the face at most outside the picture
EVERY_S = 0.2                # s between two looks: about one processor core with THREADS
THREADS = 4
SAME = 0.38                  # cosine with a person's mean face from which it is them (reid: 0.51-0.74 the same, others
NEW = 0.25                   # up to 0.08); below NEW someone else; between them nobody is counted
LOOKS = 3                    # good faces of someone new before they are a person (no one is made of one bad look)
PENDING_S = 20.0             # ... within this
PHOTOS = 6                   # kept per person, the best


def turn(f):
    """How far the face `f` (a YuNet row) is turned away, 0 = to the camera."""
    (rx, _), (lx, _), (nx, _) = f[4:6], f[6:8], f[8:10]
    return abs(nx - (rx + lx) / 2) / max(1.0, abs(lx - rx))


class People:
    """The people of one day, each with the sum of their faces' embeddings and their best photos."""

    def __init__(self, folder):
        self.folder, self.pending = folder, []
        try:
            self.people = json.loads((folder / "people.json").read_text())
        except (OSError, ValueError):
            self.people = []

    @staticmethod
    def _cos(e, total):
        t = np.asarray(total)
        return float(np.dot(e, t) / np.linalg.norm(t))

    def add(self, e, quality, photo, now, good=True):
        """A face: embedding `e` (unit), its `quality` and `photo` (image), `good` as GOOD. The person's number, None while unsure."""
        best = max(self.people, key=lambda p: self._cos(e, p["sum"]), default=None)
        c = self._cos(e, best["sum"]) if best else -1.0
        if c >= SAME:
            self._keep(best, e, quality, photo, good, now)
            self.save()
            return best["id"]
        if c >= NEW:
            return None
        self.pending = [p for p in self.pending if now - p["t"] < PENDING_S]
        mine = max(self.pending, key=lambda p: self._cos(e, p["sum"]), default=None)
        if mine is None or self._cos(e, mine["sum"]) < SAME:
            mine = {"sum": np.zeros(len(e)), "faces": [], "t": now}
            self.pending.append(mine)
        mine["sum"], mine["t"] = mine["sum"] + e, now
        mine["faces"].append((e, quality, photo, good))
        if len(mine["faces"]) < LOOKS:
            return None
        self.pending = [p for p in self.pending if p is not mine]
        person = {"id": len(self.people) + 1, "sum": [0.0] * len(e), "n": 0, "good": 0, "first": now, "photos": []}
        self.people.append(person)
        for face in mine["faces"]:
            self._keep(person, *face, now)
        self.save()
        return person["id"]

    def _keep(self, p, e, quality, photo, good, now):
        if good and not p["good"]:
            p["sum"] = [0.0] * len(e)            # the first good face: the poor ones before it no longer count
        if good or not p["good"]:
            p["sum"] = [round(float(x), 4) for x in np.asarray(p["sum"]) + e]
        p["good"] += good
        p["n"], p["last"] = p["n"] + 1, now
        shots = p["photos"]
        if len(shots) >= PHOTOS and quality <= shots[-1]["q"]:
            return
        d = self.folder / f"{p['id']:02d}"
        d.mkdir(parents=True, exist_ok=True)
        name = f"{int(now * 1000)}_{p['n']}.jpg"
        cv2.imwrite(str(d / name), photo, [cv2.IMWRITE_JPEG_QUALITY, 95])
        shots.append({"file": name, "q": round(float(quality), 2)})
        shots.sort(key=lambda s: -s["q"])
        for s in shots[PHOTOS:]:
            (d / s["file"]).unlink(missing_ok=True)
        del shots[PHOTOS:]

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / "people.tmp"
        tmp.write_text(json.dumps(self.people))
        os.replace(tmp, self.folder / "people.json")


def good_faces(img, det, rec):
    """[(embedding, quality, photo, good)] of the faces in `img`, also from the side; `good`: near, from the front, sharp."""
    det.setInputSize((img.shape[1], img.shape[0]))
    _, found = det.detect(img)
    out = []
    for f in found if found is not None else []:
        x, y, w, h = f[:4]
        if w < MIN_W or f[-1] < SCORE or turn(f) > TURN_MAX or \
                x < -EDGE * w or y < -EDGE * h or x + w * (1 - EDGE) > img.shape[1] or \
                y + h * (1 - EDGE) > img.shape[0]:
            continue
        face = rec.alignCrop(img, f)
        sharp = cv2.Laplacian(cv2.cvtColor(face, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
        if sharp < SHARP_MIN:
            continue
        e = rec.feature(face).ravel()
        x1, y1 = max(0, int(x - 0.8 * w)), max(0, int(y - 0.6 * h))
        photo = img[y1:int(y + 1.9 * h), x1:int(x + 1.8 * w)].copy()
        out.append((e / np.linalg.norm(e), w * f[-1] * max(0.1, 1 - turn(f)) * min(1.0, sharp / 200),
                    photo, bool(w >= GOOD[0] and f[-1] >= GOOD[1] and turn(f) <= GOOD[2] and sharp >= GOOD[3])))
    return out


def forget_old(today):
    """Delete the days before the last KEEP_DAYS."""
    for d in DIR.glob("20??-??-??"):
        if (today - datetime.date.fromisoformat(d.name)).days >= KEEP_DAYS:
            shutil.rmtree(d)


def run():
    from vision import camview, reid
    os.umask(0o077)                              # readable by this user only
    cv2.setNumThreads(THREADS)
    today = datetime.date.today()
    forget_old(today)
    det = cv2.FaceDetectorYN.create(str(reid.FACE_DET), "", (320, 320), SCORE)
    rec = cv2.FaceRecognizerSF.create(str(reid.FACE_REC), "")
    people, last = People(DIR / today.isoformat()), {}
    print(f"{time.strftime('%H:%M:%S')} faces: watching, {len(people.people)} people so far", flush=True)
    while datetime.date.today() == today:
        time.sleep(EVERY_S)
        for cam in camview.CAMERAS:
            camview.want(cam)
            try:
                m = camview.raw_path(cam).stat().st_mtime
            except FileNotFoundError:
                continue
            if m == last.get(cam):
                continue
            last[cam] = m
            img = cv2.imread(str(camview.raw_path(cam)))
            for e, quality, photo, good in good_faces(img, det, rec) if img is not None else []:
                n = len(people.people)
                who = people.add(e, quality, photo, time.time(), good)
                if len(people.people) > n:
                    print(f"{time.strftime('%H:%M:%S')} faces: someone new, number {who}", flush=True)


def sheet(day=None, size=300):
    """The best three photos of everyone of `day` in rows of two people, numbered: data/faces/<day>/sheet.jpg."""
    folder = DIR / (day or datetime.date.today().isoformat())
    cells = []
    for p in People(folder).people:
        row = np.full((size + 40, 3 * size, 3), 255, np.uint8)
        for i, s in enumerate(p["photos"][:3]):
            img = cv2.imread(str(folder / f"{p['id']:02d}" / s["file"]))
            k = size / max(img.shape[:2])
            img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)[:size, :size]
            row[40:40 + img.shape[0], i * size:i * size + img.shape[1]] = img
        cv2.putText(row, f"{p['id']}   {time.strftime('%H:%M', time.localtime(p['first']))}", (8, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
        cells.append(row)
    if not cells:
        return None
    if len(cells) % 2:
        cells.append(np.full_like(cells[0], 255))
    out = folder / "sheet.jpg"
    cv2.imwrite(str(out), np.vstack([np.hstack(cells[i:i + 2]) for i in range(0, len(cells), 2)]))
    return out


if __name__ == "__main__":
    print(sheet() or "nobody yet") if sys.argv[1:] == ["sheet"] else run()
