"""Self-check of the staff's photos (tasks/faces.py): who is new, who is known, the best photos kept, old days deleted.
No robot, no camera: python tests/test_faces.py"""
import datetime
import tempfile
from pathlib import Path

import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from tasks import faces

faces.DIR = Path(tempfile.mkdtemp())
day = faces.DIR / "2026-12-29"
P = faces.People(day)
img = np.zeros((60, 50, 3), np.uint8)
A, B, C = np.eye(3)
assert [P.add(A, 50, img, t) for t in (0.0, 0.2)] == [None, None]    # not a person of one or two looks
assert P.add(A, 50, img, 0.4) == 1
assert [P.add(B, 50, img, t) for t in (1.0, 1.2, 1.4)] == [None, None, 2]
assert P.add(A, 90, img, 5.0) == 1 and len(P.people) == 2            # the same one again
mid = 0.3 * A + np.sqrt(1 - 0.09) * C
assert [P.add(mid, 50, img, 6.0 + i) for i in range(4)] == [None] * 4 and len(P.people) == 2   # unsure: nobody
assert [P.add(C, 50, img, t) for t in (10.0, 40.0, 70.0)] == [None] * 3   # looks too far apart
for i in range(20):
    P.add(A, i, img, 100.0 + i)
shots = P.people[0]["photos"]
assert len(shots) == len(list((day / "01").glob("*.jpg"))) == faces.PHOTOS and shots[0]["q"] == 90
assert len(faces.People(day).people) == 2                            # a restart goes on with them
assert faces.sheet("2026-12-29").exists() and faces.sheet("2026-12-28") is None

front = np.array([0, 0, 60, 80, 20, 30, 40, 30, 30, 45, 22, 60, 38, 60, 0.95])
side = front.copy()
side[8] = 42
assert faces.turn(front) == 0 and faces.GOOD[2] < faces.turn(side) < faces.TURN_MAX

# seen from the side first: a person with photos; from the first good face on only good ones say who they are
Q = faces.People(faces.DIR / "2026-12-29b")
assert [Q.add(A, 5, img, t, False) for t in (0.0, 0.2, 0.4)] == [None, None, 1]
near = 0.8 * A + 0.6 * B
assert Q.add(near, 60, img, 1.0) == 1 and np.allclose(Q.people[0]["sum"], near, atol=1e-3)
assert Q.add(A, 5, img, 2.0, False) == 1 and np.allclose(Q.people[0]["sum"], near, atol=1e-3)
assert Q.people[0]["photos"][0]["q"] == 60
faces.shutil.rmtree(Q.folder)

for d in ("2026-12-27", "2026-12-28"):
    (faces.DIR / d).mkdir()
faces.forget_old(datetime.date(2026, 12, 29))
assert sorted(d.name for d in faces.DIR.iterdir()) == ["2026-12-28", "2026-12-29"]
print("faces: ok")
