"""The DH AG-95's stored I/O settings over USB: read them, or set the closing and opening force (a lower
force is also a slower stroke). Moves nothing.

The box in USB mode (switch ON, OFF, OFF, OFF, restarted), its USB port on the Thor. Afterwards back to I/O mode
(OFF, ON, ON, OFF, restarted without USB): the gripper closes and opens once by itself then.

    /usr/bin/python3 tools/dh_force.py          # read (the system Python has pyserial, .venv has not)
    /usr/bin/python3 tools/dh_force.py 30       # closing force of group 1 (DO_1) to 30 %, 20-100
    /usr/bin/python3 tools/dh_force.py 30 30    # ... and its opening force
"""
import glob
import os
import sys
import time

import serial

BY_ID = "/dev/serial/by-id/*STM*"                    # the box's USB port (0483:5740, STMicroelectronics)
FORCE1, FORCE2 = 0x03, 0x0A                          # group 1: force to position 1 (closed), to position 2 (open)
NAMES = {0x09: "I/O mode", 0x01: "DO_1 closed position", 0x02: "DO_1 open position", FORCE1: "DO_1 closing force",
         FORCE2: "DO_1 opening force", 0x05: "DO_2 position 1", 0x06: "DO_2 position 2", 0x07: "DO_2 force 1",
         0x0B: "DO_2 force 2"}


def ask(s, sub, write=False, value=0):
    head = bytes([0xFF, 0xFE, 0xFD, 0xFC, 0x01, 0x10, sub, int(write), 0x00])
    s.reset_input_buffer()
    s.write(head + value.to_bytes(4, "little") + b"\xFB")
    if write:                                        # the answer to a write is late or missing (2026-12-28): the
        time.sleep(1.0)                              # caller reads the value back instead
        return value
    time.sleep(0.15)
    r = s.read(14)
    if len(r) != 14 or r[:7] != head[:7]:
        raise SystemExit(f"no proper answer for {NAMES[sub]}: {r.hex(' ') or 'nothing'} (is the box in USB mode?)")
    return int.from_bytes(r[9:13], "little")


def main(args):
    forces = dict(zip((FORCE1, FORCE2), map(int, args)))
    if any(not 20 <= f <= 100 for f in forces.values()):
        raise SystemExit("a force is 20 to 100 %")
    port = os.environ.get("DH_PORT") or next(iter(glob.glob(BY_ID) or glob.glob("/dev/ttyACM*")), None)
    if port is None:
        raise SystemExit("the DH box is not on USB")
    with serial.Serial(port, 115200, timeout=0.5) as s:
        for sub, force in forces.items():
            print(f"{NAMES[sub]} was {ask(s, sub)} %")
            ask(s, sub, True, force)
            now = ask(s, sub)
            if now != force:
                raise SystemExit(f"NOT set: {NAMES[sub]} reads {now} %")
        for sub, name in NAMES.items():
            print(f"{name}: {ask(s, sub)}")


if __name__ == "__main__":
    main(sys.argv[1:])
