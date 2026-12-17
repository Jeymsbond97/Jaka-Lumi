"""Replay door clips (tools/door_record.py) through the door greeter's own seeing (tasks/wave_greet.look_frame) and
door watch (_door_look, _door_note): who came in and who left, to compare with what really happened (labels.json).

    python tools/door_replay.py spots [clip ...]    # pose on every frame -> <clip>/spots.json (slow: the GPU's pose net)
    python tools/door_replay.py events [clip ...]   # the door's events from spots.json, and the score against the labels
    python tools/door_replay.py sheet CLIP T0 T1    # a contact sheet of the torso frames T0..T1 s into the clip
                                                    # (-> /tmp/door_sheet.jpg), to label by eye

labels.json in tests/data/door_clips/ (local, people's moves): {clip: {"events": [{"t": s into the clip, "kind": "in" /
"out", "n": people}], "checked": [[t0, t1], ...] (the parts watched by eye: an event elsewhere is not counted either
way)}}. Frames hold people: tests/data/door_clips/ stays local (.gitignore). The clips are found in $LUMI_DOOR_CLIPS,
else this checkout's tests/data/door_clips, else the main checkout's (~/Dev/lumi-wave), so a worktree finds them too.
"""
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def _clips_dir():
    """Where the clips are: $LUMI_DOOR_CLIPS, else the first of this checkout's and the main checkout's
    tests/data/door_clips that exists (this checkout's when none does)."""
    if os.environ.get("LUMI_DOOR_CLIPS"):
        return Path(os.environ["LUMI_DOOR_CLIPS"]).expanduser()
    here = ROOT / "tests" / "data" / "door_clips"
    main = Path.home() / "Dev" / "lumi-wave" / "tests" / "data" / "door_clips"
    return next((d for d in (here, main) if d.is_dir()), here)


CLIPS = _clips_dir()
LABELS = CLIPS / "labels.json"
DOOR_1209 = ((0.84, 3.63), (1.94, 1.61))   # wave_greet.DOOR at the charger's old place (measured 2026-12-09): the
                             # clips recorded before it moved, 2026-12-17, are replayed with it (their spots are in
                             # that base frame)
MOVED = "20261217"           # the first clip name (its start, YYYYMMDD_HHMMSS) at the charger's new place
MATCH_S = 4.0                # s between an event and the labelled one it is
MATCH_LATE_S = 6.0           # s an arrival may come after its label: a label marks them at the door (behind the glass
                             # or in the doorway), Lumi knows only DOOR_IN_M inside, 2-5 s later (replays 2026-12-14)


def frames(clip):
    """The clip's frames, in time order: [{t, cam, n, pose, yaw, depth, people}]."""
    out = [json.loads(line) for line in (clip / "frames.jsonl").read_text().splitlines() if line.strip()]
    return sorted(out, key=lambda f: f["t"])


def _image(clip, f):
    img = cv2.imread(str(clip / f"{f['cam']}_{f['n']}.jpg"))
    if img is None:
        return None, None
    img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_LINEAR)
    depth = None
    if f.get("depth") and (clip / f"{f['cam']}_{f['n']}.npz").exists():
        depth = cv2.resize(np.load(clip / f"{f['cam']}_{f['n']}.npz")["d"], (1280, 720), interpolation=cv2.INTER_NEAREST)
    return img, depth


def clip_door(clip):
    """The door the clip was recorded at: DOOR_1209 before the charger moved, else wave_greet.DOOR."""
    from tasks import wave_greet as g
    return DOOR_1209 if Path(clip).name < MOVED else g.DOOR


def reset(g):
    """The door watch as at a start."""
    for c in g.CAMERAS:
        g._door_tracks[c], g._door_lost[c], g._room_tracks[c] = [], [], []
    g._door_events.clear()


def run_spots(clip, every=1):
    """Pose on every `every`-th frame of each camera, through wave_greet.look_frame: <clip>/spots.json [[t, cam,
    [[bearing, d, [right, ahead], cut by the frame's edge], ...]], ...]."""
    from tasks import wave_greet as g
    from vision import waving
    reset(g)
    intr = json.loads((clip / "intrinsics.json").read_text())
    watchers, out, count = {}, [], {}
    door, g.DOOR = g.DOOR, clip_door(clip)
    try:
        _run_spots(g, waving, clip, intr, watchers, out, count, every)
    finally:
        g.DOOR = door
    (clip / "spots.json").write_text(json.dumps(out))
    return out


def _run_spots(g, waving, clip, intr, watchers, out, count, every):
    for f in frames(clip):
        cam = f["cam"]
        count[cam] = count.get(cam, 0) + 1
        if (count[cam] - 1) % every:
            continue
        img, depth = _image(clip, f)
        if img is None:
            continue
        watcher = watchers.setdefault(cam, waving.Watcher())
        waist = (f.get("pose") or [0.0, 0.0])[1]
        spots = g.look_frame(cam, watcher, f["t"], img, depth, intr[cam], f.get("yaw") or 0.0, waist, f["t"])
        out.append([f["t"], cam, [[b, d, list(s), cut] for b, d, s, cut, *_ in spots]])   # no looks: numbers of
        # people, kept local, are not needed for the door's events


def events(clip, spots=None):
    """The door's events from the clip's spots (spots.json unless given): [{"t": s into the clip, kind, bearing, d,
    cam}] after the two cameras' twins are merged."""
    from tasks import wave_greet as g
    spots = spots if spots is not None else json.loads((clip / "spots.json").read_text())
    reset(g)
    t0 = frames(clip)[0]["t"]
    log, keep, g.log, g.DOOR_KEEP_S = g.log, g.DOOR_KEEP_S, (lambda *a: None), 1e9   # every event of the clip
    door, g.DOOR = g.DOOR, clip_door(clip)
    try:
        for t, cam, ss in spots:
            g._door_look(cam, g.door_spots([(x[0], x[1], tuple(x[2]), *x[3:]) for x in ss]), t)
        for c in g.CAMERAS:                       # the end: tracks still open end as they would
            g._door_look(c, [], spots[-1][0] + 2 * g.DOOR_TRACK_S if spots else 0.0)
    finally:
        g.log, g.DOOR_KEEP_S, g.DOOR = log, keep, door
    return [{"t": round(e["t"] - t0, 1), "kind": e["kind"], "bearing": round(e["bearing"]), "d": round(e["d"], 1),
             "cam": e["cam"]} for e in sorted(g._door_events, key=lambda e: e["t"])]


def score(found, truth, checked=None):
    """(people labelled, found of them, false events) per kind: each labelled crossing of n people wants n events
    within MATCH_S (an arrival up to MATCH_LATE_S after it); events outside the `checked` spans are left out."""
    inside = (lambda t: any(a <= t <= b for a, b in checked)) if checked else (lambda t: True)
    out = {}
    for kind in ("in", "out"):
        want = [dict(e) for e in truth if e["kind"] == kind and inside(e["t"])]
        got = [e for e in found if e["kind"] == kind and inside(e["t"])]
        hit, false = 0, 0
        left = {i: w.get("n", 1) for i, w in enumerate(want)}
        for e in got:
            late = MATCH_LATE_S if kind == "in" else MATCH_S
            i = min((i for i in left if left[i] > 0 and -MATCH_S <= e["t"] - want[i]["t"] <= late),
                    key=lambda i: abs(want[i]["t"] - e["t"]), default=None)
            if i is None:
                false += 1
            else:
                left[i] -= 1
                hit += 1
        out[kind] = (sum(w.get("n", 1) for w in want), hit, false)
    return out


def sheet(clip, t0, t1, cam="torso", path="/tmp/door_sheet.jpg", cols=8, every_s=0.33):
    """A contact sheet of `cam`'s frames t0..t1 s into the clip, one per `every_s`, each stamped with its time."""
    fs = frames(clip)
    start = fs[0]["t"]
    pics, last = [], -1e9
    for f in fs:
        if f["cam"] == cam and t0 <= f["t"] - start <= t1 and f["t"] - last >= every_s:
            last = f["t"]
            img = cv2.imread(str(clip / f"{cam}_{f['n']}.jpg"))
            if img is None:
                continue
            img = cv2.resize(img, (240, 135))
            cv2.putText(img, f"{f['t'] - start:.1f}", (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            pics.append(img)
    if not pics:
        return None
    rows = [np.hstack(pics[i:i + cols] + [np.zeros_like(pics[0])] * (cols - len(pics[i:i + cols])))
            for i in range(0, len(pics), cols)]
    cv2.imwrite(path, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return path


def main(argv):
    what, names = argv[0], argv[1:]
    clips = [CLIPS / n for n in names] if names and what != "sheet" else sorted(p for p in CLIPS.iterdir() if p.is_dir())
    if what == "sheet":
        print(sheet(CLIPS / names[0], float(names[1]), float(names[2]), *(names[3:4] or ["torso"]),
                    path=names[4] if len(names) > 4 else "/tmp/door_sheet.jpg"))
        return
    labels = json.loads(LABELS.read_text()) if LABELS.exists() else {}
    for clip in clips:
        if what == "spots":
            run_spots(clip)
        found = events(clip)
        print(clip.name, json.dumps(found))
        if clip.name in labels:
            print("  score (labelled, found, false):", score(found, labels[clip.name]["events"],
                                                            labels[clip.name].get("checked")))


if __name__ == "__main__":
    main(sys.argv[1:])
