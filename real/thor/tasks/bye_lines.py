"""What Lumi says as it waves goodbye (api/server.py POST /arm/wave_bye): one line, said while the hand swings, never
one of the last said. Composed in tasks/greetings.py (owner, 2026-12-15): a warm farewell, thanks for the visit and a
wish, no offer of a chat; to two or more in view one shared line by their number (두 분 / 세 분 / 여러분). Each line
is an (English, Korean) pair; Korean by default."""
import random

from tasks import door_lines, greetings

BYE = greetings.lines("bye")                      # the bank, whole (tests)


def kind(people=1):
    return "bye" if people <= 1 else f"group_bye_{min(people, 4)}"


def line(rng=random, people=1):
    """One (English, Korean) goodbye for `people` in view, never one of the last said."""
    return greetings.pick(kind(people), True, door_lines.period(), rng)
