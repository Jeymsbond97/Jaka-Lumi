"""Self-check of the morning greeting (tasks/morning.py): once a day at its time, on its days, a little late after a
restart, never twice; the settings over the API. No robot, no sound: python tests/test_morning.py"""
import datetime
import tempfile
from pathlib import Path

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from fastapi import HTTPException

from api import server
from tasks import morning

morning.FILE = Path(tempfile.mkdtemp()) / "morning.json"
T = datetime.datetime
s = morning.settings()
assert s == {"on": True, "time": "09:40", "days": [0, 1, 2, 3, 4], "volume": 80,
             "arrive_on": True, "arrive_from": "08:30", "arrive_to": "09:30"}
assert not morning.due(T(2026, 12, 29, 9, 39, 59), s, "")
assert morning.due(T(2026, 12, 29, 9, 40, 3), s, "2026-12-28")
assert not morning.due(T(2026, 12, 29, 9, 40, 8), s, "2026-12-29")       # said already
assert morning.due(T(2026, 12, 29, 9, 43), s, "") and not morning.due(T(2026, 12, 29, 9, 46), s, "")
assert not morning.due(T(2027, 1, 2, 9, 40, 3), s, "")   # a Saturday
assert not morning.due(T(2026, 12, 29, 9, 40, 3), {**s, "on": False}, "")

days = [datetime.date(2026, 12, 29) + datetime.timedelta(n) for n in range(len(morning.LINES))]
assert len({morning.line(d) for d in days}) == len(morning.LINES)        # another one each day
assert not any("루미" in x for x in morning.LINES)                        # its name would wake the assistant

assert server.morning_set(server.MorningBody(time="09:05", days=[4, 0]))["time"] == "09:05"
assert server.morning_get()["days"] == [0, 4] and server.morning_get()["on"]
assert server.morning_set(server.MorningBody(on=False))["time"] == "09:05"   # the rest stays
for bad in ({"time": "25:00"}, {"time": "9.40"}, {"days": [7]}):
    try:
        server.MorningBody(**bad)
    except ValueError:
        continue
    raise AssertionError(bad)

# 80 % for the greeting only, back at the usual volume also when the speech fails
from audio import mouth                             # noqa: E402
mixer = []
mouth._load = lambda: None
mouth.volume = lambda: 40
mouth.subprocess = type("S", (), {"run": staticmethod(lambda cmd, **kw: mixer.append(cmd[6]))})
mouth.say = lambda text, lang, abort=None: mixer.append("said")
server._say_morning("x")
assert mixer == ["80%", "said", "40%"], mixer


def broken(*a, **kw):
    raise OSError


mouth.say = broken
mixer.clear()
try:
    server._say_morning("x")
except OSError:
    pass
assert mixer == ["80%", "40%"], mixer
print("morning greeting: ok")
