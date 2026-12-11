"""The door watch on the real door: recorded clips (tools/door_record.py, local only: people in the frames) replayed
through the greeter's own seeing (tools/door_replay.py), scored against what really happened (labels.json, watched
by eye). Skipped when the clips or the labels are not here.

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python -m pytest -q -s tests/test_door_replay.py
    DOOR_REPLAY_POSE=1 ...     # also the pose net on every frame again (slow), not the stored spots

What it holds (owner, 2026-12-11: never miss anyone at the door): the recall of the labelled arrivals and leaves and
the false ones stay at least as good as measured when the clips were labelled (MIN_RECALL, MAX_FALSE)."""
import json
import os

import pytest

from tools import door_replay as dr

MIN_RECALL = {"in": 1.0, "out": 1.0}         # of the labelled people, counted (measured 2026-12-11, see the report)
MAX_FALSE = {"in": 4, "out": 2}              # events where nobody came in / left, over all labelled clips


def _clips():
    if not dr.LABELS.exists():
        return {}
    labels = json.loads(dr.LABELS.read_text())
    return {name: lab for name, lab in labels.items() if (dr.CLIPS / name / "frames.jsonl").exists() and
            ((dr.CLIPS / name / "spots.json").exists() or os.environ.get("DOOR_REPLAY_POSE"))}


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
