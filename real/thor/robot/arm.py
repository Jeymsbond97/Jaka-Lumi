"""The arm controller's TCP command port 10001 (JSON, no SDK): commands, Cobo π programs.
Programs are started through manipulation/arm_route.py (only from `look`).

    python robot/arm.py                    # state
    python robot/arm.py stop
"""
import codecs
import json
import random
import socket
import sys
import time

CONTROLLER = ("192.168.10.90", 10001)
# The controller now and then closes the connection without a reply (seen on get_data, get_program_state,
# kine_inverse, stop_program, moveL, set_digital_output). Commands that only read are asked again, and so are those
# that set an absolute value: moves to an absolute target (relFlag 0) and setting an output; sent twice they do the
# same. Relative moves are never repeated here.
READ_ONLY = {"get_data", "get_joint_pos", "get_tcp_pos", "get_robot_state", "get_program_state", "get_loaded_program",
             "kine_inverse", "kine_forward"}
ABSOLUTE_MOVES = {"moveL", "joint_move"}
SET_VALUE = {"set_digital_output", "stop_program"}
ANSWERS = {"get_program_state": "programState", "get_robot_state": "power"}   # what a true reply to these always has
RETRIES, RETRY_S = 5, 0.2    # tries; s before the 2nd, doubled each time (0.2 ... 1.6, 3 s in all): the controller
                             # closes every connection for ~0.5 s every few seconds, whatever the request rate


READ_AGAIN_S = 0.03, 0.12    # a question is asked again after a random time in this range: asked every 0.1 s it kept step
                             # with another program's questions and got only their answers for 8 s (12-30)
READ_FOR_S, READ_WAIT_S = 5.0, 2.0       # ... for this long in all; the answer to one is waited for this long


def cmd(name, **args):
    if name in READ_ONLY:
        return _read(name, args)
    again = name in SET_VALUE or (name in ABSOLUTE_MOVES and args.get("relFlag") == 0)
    tries = RETRIES if again else 1
    for i in range(tries):
        try:
            return _send(name, args)
        except (ConnectionError, OSError):
            if i == tries - 1:
                raise
            time.sleep(RETRY_S * 2 ** i)


def _read(name, args):
    """A command that only reads, asked again until its own answer comes (READ_FOR_S at most)."""
    end = time.time() + READ_FOR_S
    while True:
        last = time.time() >= end
        try:
            r = _send(name, args)
            if last or not (r.get("cmdName", name) != name or ANSWERS.get(name, "errorCode") not in r and name in ANSWERS):
                return r                 # (another command's reply, get_data to get_joint_pos, seen: ask again)
        except (ConnectionError, OSError):
            if last:
                raise
        time.sleep(random.uniform(*READ_AGAIN_S))


def _send(name, args):
    """One command, its own answer. The controller sends the answers to other programs' commands to every connection too:
    those are passed over, ours follows on the same connection (measured 12-30: within 0.02 s)."""
    with socket.create_connection(CONTROLLER, timeout=READ_WAIT_S if name in READ_ONLY else 10) as s:
        s.sendall(json.dumps({"cmdName": name, **args}).encode())
        buf, text, end = "", codecs.getincrementaldecoder("utf-8")(), time.time() + (READ_WAIT_S if name in READ_ONLY else 10)
        while time.time() < end:
            chunk = s.recv(65536)
            if not chunk:                            # the controller closed the connection: never loop forever
                raise ConnectionError(f"arm controller closed the connection ({name})")
            buf += text.decode(chunk)
            while buf := buf.lstrip():
                try:
                    r, n = json.JSONDecoder().raw_decode(buf)
                except json.JSONDecodeError:
                    break                            # the rest of it is still to come
                if r.get("cmdName", name) == name:
                    return r
                buf = buf[n:]
        raise ConnectionError(f"arm controller did not answer ({name})")


def ready():
    """True when the arm is powered, enabled and no program is running."""
    r = cmd("get_robot_state")
    return bool(r.get("power")) and bool(r.get("enable")) and cmd("get_program_state").get("programState") == "idle"


def program_state():
    return cmd("get_program_state").get("programState")


def start(program):
    """Load (if needed) and start a program; returns at once."""
    if (cmd("get_loaded_program").get("programName") or "").lower() != program.lower():
        if cmd("load_program", programName=program).get("errorCode") != "0":
            raise RuntimeError(f"cannot load {program}")
    if cmd("play_program").get("errorCode") != "0":
        raise RuntimeError("play_program failed")


def stop():
    return cmd("stop_program")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "state"
    if what == "stop":
        print(stop())
    else:
        print(cmd("get_robot_state"), program_state(), cmd("get_loaded_program").get("programName"))
