"""The door watch on the real door: recorded clips (tools/door_record.py, local only: people in the frames) replayed
through the greeter's own seeing (tools/door_replay.py), scored against what really happened (labels.json, watched
by eye). Skipped when the clips or the labels are not here ($LUMI_DOOR_CLIPS, this checkout's tests/data/door_clips
or the main checkout's: tools/door_replay.CLIPS).

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python -m pytest -q -s tests/test_door_replay.py
    DOOR_REPLAY_POSE=1 ...     # also the pose net on every frame again (slow), not the stored spots

What it holds (owner, 2026-12-11: never miss anyone at the door): the recall of the labelled arrivals and leaves and
the false ones stay at least as good as measured when the clips were labelled (MIN_RECALL, MAX_FALSE)."""
import json
import os

import pytest

from tools import door_replay as dr

# measured 2026-12-14 on the whole of 20261211_145731 (0-1048 s) and 20261211_151504 (0-600 s), and on
# 20261211_152504 (0-190, 200-270 s, labelled later as a hold-out), all labelled by eye, an arrival found up to
# MATCH_LATE_S after its label: in 19 of 20 people found, 2 false events; out 19 of 20, 6 false (2026-12-11, the
# first two clips, an arrival within 4 s: in 11 of 15, 10 false; out 15 of 16, 9 false). A floor that catches it
# getting worse, not a goal
MIN_RECALL = {"in": 0.95, "out": 0.95}       # of the labelled people, counted
MAX_FALSE = {"in": 2, "out": 6}              # events where nobody came in / left, over all labelled clips


def _clips():
    if not dr.LABELS.exists():
        return {}
    labels = json.loads(dr.LABELS.read_text())
    return {name: lab for name, lab in labels.items() if (dr.CLIPS / name / "frames.jsonl").exists() and
            ((dr.CLIPS / name / "spots.json").exists() or os.environ.get("DOOR_REPLAY_POSE"))}


def test_score():
    """An arrival is found up to MATCH_LATE_S after its label (Lumi knows only once they are inside), a leave and an
    early arrival within MATCH_S; each labelled person is found once."""
    truth = [{"t": 10.0, "kind": "in", "n": 2}, {"t": 50.0, "kind": "out"}]
    found = [{"t": 15.0, "kind": "in"}, {"t": 7.0, "kind": "in"}, {"t": 16.5, "kind": "in"}, {"t": 55.0, "kind": "out"}]
    assert dr.score(found, truth) == {"in": (2, 2, 1), "out": (1, 0, 1)}


def test_clip_door():
    """The clips recorded before the charger moved (2026-12-17) are replayed with the door measured there then; later
    ones with wave_greet.DOOR."""
    from tasks import wave_greet as g
    assert dr.clip_door(dr.CLIPS / "20261211_145731") == dr.DOOR_1209 == ((0.84, 3.63), (1.94, 1.61))
    assert dr.clip_door(dr.CLIPS / "20261217_120000") == g.DOOR != dr.DOOR_1209


@pytest.mark.skipif(not _clips(), reason="no labelled door clips here (tests/data/door_clips, local only)")
def test_door_replay():
    total = {"in": [0, 0, 0], "out": [0, 0, 0]}
    for name, lab in sorted(_clips().items()):
        clip = dr.CLIPS / name
        spots = dr.run_spots(clip) if os.environ.get("DOOR_REPLAY_POSE") else None
        got = dr.score(dr.events(clip, spots), lab["events"], lab.get("checked"))
        print(name, got)
        for kind, (want, hit, false) in got.items():
            total[kind] = [a + b for a, b in zip(total[kind], (want, hit, false))]
    print("door replay (labelled, found, false):", total)
    for kind, (want, hit, false) in total.items():
        assert want == 0 or hit / want >= MIN_RECALL[kind], (kind, hit, want)
        assert false <= MAX_FALSE[kind], (kind, false)
