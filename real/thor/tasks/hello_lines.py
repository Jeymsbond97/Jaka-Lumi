"""What Lumi says as it waves hello from the app's WAVE button (api/server.py POST /arm/wave): one line, said while the
hand swings, never one of the last RECENT said. Each line is an (English, Korean) pair; only Korean for now (owner,
2026-12-11: Korean by default, 2-3 polite formal sentences to the guest, 합쇼체), the English is filled in later, so an empty
English means "say the Korean"."""
import collections
import random

from tasks import door_lines

# a guest arriving: "어서 오십시오, 손님", then what Lumi is and an offer that follows from it, ONE connected greeting
# built like the door's (door_lines.greeting; owner, 2026-12-11 evening: never "...루미입니다." dropped after a hello)
OPEN = [
    ("Welcome, dear guest.", "어서 오십시오, 손님."),
    ("Welcome, dear guest. Welcome to Cutshion.", "어서 오십시오, 손님. 쿳션에 오신 것을 환영합니다."),
    ("Welcome, dear guest. Thank you for coming to Cutshion.", "어서 오십시오, 손님. 쿳션을 찾아 주셔서 감사합니다."),
]
HELLO = [("", ko) for (_, ko), _ in door_lines.greeting(OPEN, door_lines.HELP, 60, alone=True)
         if 2 <= sum(ko.count(c) for c in ".?!") <= 3]                   # 2-3 sentences (owner, 2026-12-11)

RECENT = 10                                       # lines said lately that are not said again yet
_recent = collections.deque(maxlen=RECENT)


def line(rng=random):
    """One (English, Korean) hello, never one of the last RECENT said (remembered here)."""
    pick = rng.choice([l for l in HELLO if l not in _recent] or HELLO)
    _recent.append(pick)
    return pick
