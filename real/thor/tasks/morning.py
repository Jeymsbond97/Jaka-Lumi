"""The morning greeting to the staff (owner, 2026-12-29): every day at a set time Lumi wishes everyone a good day on its
speaker, another line each day. Nothing moves. It runs in the API, with the assistant on or off.

data/morning.json, read at every look: {"on": true, "time": "09:40", "days": [0, 1, 2, 3, 4], "volume": 80} (0 = Monday); no
file: DEFAULT. The speaker is at `volume` % for it only, then back at Lumi's own. Said once a day; an API that starts up to LATE_S after the time still says it.
On the same days, from "arrive_from" to "arrive_to" (08:30 to 09:30), each person who comes in through the door hears one
greeting of ARRIVE, once (tasks/wave_greet.py _arrival_voice), whatever the switches; "arrive_on": false turns it off.
The lines never name Lumi: the assistant's microphone would take its name for a call."""
import datetime
import json
import os
import time
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "data" / "morning.json"
SAID_FILE = Path("/dev/shm/lumi_morning.txt")    # the day it was last said, so a restart does not say it again
DEFAULT = {"on": True, "time": "09:40", "days": [0, 1, 2, 3, 4], "volume": 80,
           "arrive_on": True, "arrive_from": "08:30", "arrive_to": "09:30"}
LATE_S = 300.0
CHECK_S = 5.0

LINES = [
    "안녕하십니까, 여러분. 좋은 아침입니다. 오늘도 이렇게 함께할 수 있어 기쁩니다. 하시는 일마다 좋은 결실이 있으시길 바라며, 즐겁고 활기찬 하루 보내시기 바랍니다.",
    "여러분, 안녕하십니까. 새로운 하루가 시작되었습니다. 늘 애써 주시는 여러분께 진심으로 감사드립니다. 오늘 하루도 좋은 일만 가득하시길 바랍니다.",
    "좋은 아침입니다, 여러분. 편안한 밤 보내셨기를 바랍니다. 오늘도 웃을 일이 많은 하루가 되시길 바라며, 저도 곁에서 응원하겠습니다.",
    "안녕하십니까, 여러분. 오늘도 건강한 모습으로 뵙게 되어 반갑습니다. 바쁘시더라도 잠시 쉬어 가는 여유를 잊지 마시고, 행복한 하루 보내시기 바랍니다.",
    "여러분, 좋은 아침입니다. 오늘 준비하신 일들이 모두 순조롭게 이루어지기를 바랍니다. 서로에게 힘이 되는 따뜻한 하루 보내시기 바랍니다.",
    "안녕하십니까. 오늘도 여러분과 함께 하루를 시작하게 되어 든든합니다. 작은 일에도 보람을 느끼는 하루가 되시길 바랍니다. 오늘도 잘 부탁드립니다.",
    "좋은 아침입니다, 여러분. 여러분의 노력이 모여 더 좋은 내일이 만들어진다고 생각합니다. 오늘도 자신감 넘치고 기분 좋은 하루 보내시기 바랍니다.",
    "여러분, 안녕하십니까. 따뜻한 차 한 잔과 함께 여유롭게 아침을 시작해 보시면 어떨까요? 몸도 마음도 편안한 하루가 되시길 바랍니다.",
    "안녕하십니까, 여러분. 좋은 아침입니다. 옆에 계신 동료분께 밝은 미소로 인사를 건네 보시기 바랍니다. 그 미소로 모두가 행복한 하루가 되시길 바랍니다.",
    "좋은 아침입니다. 오늘도 맡은 자리에서 최선을 다하시는 여러분을 응원합니다. 건강 잘 챙기시고, 보람차고 뿌듯한 하루 보내시기 바랍니다.",
]

# (English, Korean), as the door's lines: for one person, for several at once
ARRIVE = {
    "day": [("Hello. Welcome. Have a good day today.", "안녕하세요. 어서 오세요. 오늘도 좋은 하루 보내세요."),
            ("Good morning. Welcome. Have a pleasant day today.", "좋은 아침입니다. 어서 오세요. 오늘도 즐거운 하루 보내세요."),
            ("Hello. Good to see you. Have a happy day.", "안녕하세요. 반갑습니다. 오늘도 행복한 하루 보내세요."),
            ("Welcome. I hope today is full of good things.", "어서 오세요. 오늘도 좋은 일만 가득하시길 바랍니다."),
            ("Good morning. I hope today goes well for you.", "좋은 아침입니다. 오늘 하루도 잘 풀리시길 바랍니다."),
            ("Hello. Welcome. Have a cheerful day.", "안녕하세요. 어서 오세요. 오늘도 활기찬 하루 보내세요.")],
    "monday": [("Good morning. Did you have a restful weekend? I wish you a week full of good things.",
                "좋은 아침입니다. 주말은 편안히 보내셨습니까? 이번 한 주도 좋은 일만 가득하시길 바랍니다."),
               ("Hello. Welcome. I hope the new week starts well for you.",
                "안녕하세요. 어서 오세요. 새로운 한 주도 기분 좋게 시작하시길 바랍니다.")],
    "friday": [("Hello. You worked hard this week. I hope you finish it well today.",
                "안녕하세요. 한 주 동안 수고 많으셨습니다. 오늘도 기분 좋게 마무리하시길 바랍니다."),
               ("Good morning. It is Friday already. Have a pleasant day today.",
                "좋은 아침입니다. 벌써 금요일입니다. 오늘도 즐거운 하루 보내세요.")],
    "group": [("Good morning, everyone. Welcome. Have a pleasant day today.",
               "여러분, 좋은 아침입니다. 어서 오세요. 오늘도 즐거운 하루 보내세요."),
              ("Hello, everyone. Good to see you. Have a good day today.",
               "여러분, 안녕하세요. 반갑습니다. 오늘도 좋은 하루 보내세요.")],
}


def settings():
    try:
        return {**DEFAULT, **json.loads(FILE.read_text())}
    except (OSError, ValueError):
        return dict(DEFAULT)


def save(**changes):
    s = {**settings(), **changes}
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    os.replace(tmp, FILE)
    return s


def line(day):
    return LINES[day.toordinal() % len(LINES)]


def due(now, s, said):
    """True when the greeting is to be said at `now` (a datetime); `said`: the day (ISO) it was last said."""
    if not s["on"] or now.weekday() not in s["days"] or said == now.date().isoformat():
        return False
    h, m = map(int, s["time"].split(":"))
    late = (now - now.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds()
    return 0 <= late < LATE_S


def arriving(now, s):
    """The staff come in now: a day of `s` between its arrive_from and arrive_to."""
    return s["arrive_on"] and now.weekday() in s["days"] and s["arrive_from"] <= f"{now:%H:%M}" < s["arrive_to"]


def arrive_lines(now, n):
    """What `n` people who came in together may hear."""
    return ARRIVE["group" if n > 1 else {0: "monday", 4: "friday"}.get(now.weekday(), "day")]


def _said():
    try:
        return SAID_FILE.read_text().strip()
    except OSError:
        return ""


def run(say):
    """For ever, in a thread of the API: say(text) once a day at the set time."""
    while True:
        time.sleep(CHECK_S)
        try:
            now = datetime.datetime.now()
            if due(now, settings(), _said()):
                SAID_FILE.write_text(now.date().isoformat())     # first: an error must not repeat it every 5 s
                text = line(now.date())
                print(f"{now:%H:%M:%S} morning greeting: {text}", flush=True)
                say(text)
        except Exception as e:
            print(f"{time.strftime('%H:%M:%S')} morning greeting failed: {e!r}", flush=True)
