"""The gripper on the arm's tool connector (TIO): the DH-Robotics AG-95 through its control box (I/O mode).

Wiring found 2026-12-28 (Cobo π → I/O → Tool(S), outputs set to NPN; the box has its own 24 V supply):
    DO_1 (In1)  on -> the gripper opens (75 %), off -> it closes all the way (0 %)
    DO_2 (In2)  a second pair of positions (80 % / 20 %, never fully closed): not used, always off
One output does both strokes, so DO_1 off, also when the arm loses power, means closed: keep hands away.
No finger position comes back (AI_1 floats, ~489): `closed` is what DO_1 says. The box tells on two outputs how a stroke
ended (maker's manual 4.7: Out1 = the set position reached, Out2 = stopped on something, both off = moving), wired to
DI_1 and DI_2: `grip` "empty" / "held" from them, None when neither is on (moving, or the wires carry nothing).

The Zimmer before it (FITTED True): PNP, DO_1 closed and DO_2 opened, AI_1 the finger position (~160 open, ~4100-4200
closed on nothing, ~3500 closed on a cup), DI_1 an optical sensor under the gripper.

    python robot/gripper.py            # state
    python robot/gripper.py open
    python robot/gripper.py close
"""
import sys
import time

from robot import arm

FITTED = False               # a gripper that reports its finger position on AI_1 (the Zimmer) is on the flange. False with
                             # the DH: AI_1 floats (~489) and must not read as "closed on something" (that refuses
                             # every wave)
TOOL = 1                     # set_digital_output type: 0 cabinet, 1 tool (TIO), 2 extended
OPEN_DO, SPARE_DO = 0, 1     # DO_1 (on = open, off = closed) and DO_2 (always off), 0-based (owner, 2026-12-28)
CLOSED_AI = 400              # AI_1 above this = closed on something (open reads 130-165; an 82 mm metal cup
                             # held in the cup fingers reads ~2200-2300, 2026-10-13)
EMPTY_AI = 4040              # closed above this = nothing between the fingers (these fingers empty: 4084-4158; an 84 mm
                             # rim cup held 3681-3969, 2026-10-29: the belly closes to 77 mm, that cup is ~78-81 there)
AI_OPEN, AI_SHUT = 140.0, 4160.0   # AI_1 fully open / closed on nothing (2026-10-19)
# inner gap (mm) between the fingers, (open, closed), measured by the owner (docs/gripper/README.md; the neck and the
# straight part "shank" not measured again, the earlier ones kept); the gap is taken as linear in AI_1
GAP_MM = {"tips": (100.0, 73.0), "belly": (102.0, 77.0), "neck": (57.0, 30.0), "shank": (66.0, 39.0)}
MOVE_S = 1.5                 # s a full stroke takes (measured ~1 s)
SENSOR_DI = 0                # DI_1
REACHED_DI, HELD_DI = 0, 1   # the DH box's Out1 and Out2 on DI_1 and DI_2
READ_TRIES, READ_GAP_S = 5, 0.1   # get_data now and then answers without the tool I/O: ask again


def is_closed(d):
    """Closed, from a get_data reply: AI_1 when the gripper reports its fingers (FITTED), else the last command (DO_1)."""
    return d["tio_ain"][0] > CLOSED_AI if FITTED else not d["tio_dout"][OPEN_DO]


def grip(d):
    """"held" or "empty" after a closing stroke of the DH, from its box's outputs in a get_data reply; None when they
    don't say (open, moving, not wired)."""
    if FITTED or not is_closed(d):
        return None
    return {(1, 0): "empty", (0, 1): "held"}.get((int(bool(d["tio_din"][REACHED_DI])), int(bool(d["tio_din"][HELD_DI]))))


def state():
    for _ in range(READ_TRIES):
        d = arm.cmd("get_data")
        if all(k in d for k in ("tio_ain", "tio_din", "tio_dout")):
            break
        time.sleep(READ_GAP_S)
    else:
        raise ConnectionError("the arm controller sends no tool I/O")
    ai = d["tio_ain"][0] if FITTED else AI_OPEN
    return {"closed": is_closed(d), "holding": CLOSED_AI < ai < EMPTY_AI or grip(d) == "held", "grip": grip(d),
            "object_in_front": FITTED and bool(d["tio_din"][SENSOR_DI]),
            "ai": d["tio_ain"], "do": d["tio_dout"], "di": d["tio_din"], "gap_mm": round(gap_mm(ai))}


def gap_mm(ai, where="belly"):
    """Inner gap (mm) between the fingers at `where` (GAP_MM) for an AI_1 reading: the held object's width there."""
    opened, closed = GAP_MM[where]
    f = min(1.0, max(0.0, (ai - AI_OPEN) / (AI_SHUT - AI_OPEN)))
    return opened + f * (closed - opened)


def _out(index, value):
    r = arm.cmd("set_digital_output", type=TOOL, index=index, value=int(value))
    if r.get("errorCode") != "0":
        raise RuntimeError(f"set_digital_output failed: {r}")


def close(wait=True):
    _out(SPARE_DO, 0)
    _out(OPEN_DO, 0)
    if wait:
        time.sleep(MOVE_S)
    return state()


def open_(wait=True):
    _out(SPARE_DO, 0)
    _out(OPEN_DO, 1)
    if wait:
        time.sleep(MOVE_S)
    return state()


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "state"
    print({"open": open_, "close": close}.get(what, state)())
