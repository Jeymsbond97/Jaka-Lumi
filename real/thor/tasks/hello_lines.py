"""What Lumi says as it waves hello from the app's WAVE button (api/server.py POST /arm/wave): one line, said while the
hand swings, never one of the last said. Composed in tasks/greetings.py (owner, 2026-12-15): to one guest "wave" (a
hello, a welcome or thanks, what Lumi is, an offer of help), to two or more in view one shared line by their number
("group_room_n": 두 분 / 세 분 / 여러분). Each line is an (English, Korean) pair; Korean by default (owner, 2026-12-11)."""
import random

from tasks import greetings

HELLO = greetings.lines("wave")                   # the bank, whole (tests)


def kind(people=1):
    """The greetings kind for `people` in view (0 or unknown: one guest). While the 입주식 is on the button greets a
    guest from outside with the event's lines (owner, 2026-12-17: the button is for guests; the room's own hellos are
    everyday)."""
    if greetings.event_on():
        return "event_room" if people <= 1 else f"event_group_room_{min(people, 4)}"
    return "wave" if people <= 1 else f"group_room_{min(people, 4)}"


def line(rng=random, people=1):
    """One (English, Korean) hello for `people` in view, never one of the last said."""
    return greetings.pick(kind(people), True, None, rng)
