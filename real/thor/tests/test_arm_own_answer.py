"""The controller sends other programs' answers too: only the own one is taken. A stand-in controller, no robot."""
import json
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from robot import arm                               # noqa: E402

srv = socket.create_server(("127.0.0.1", 0))
arm.CONTROLLER, asked, script = srv.getsockname(), [], []


def serve():
    while True:
        c, _ = srv.accept()
        with c:
            asked.append(json.loads(c.recv(65536))["cmdName"])
            for part in script.pop(0):
                c.sendall(part)


threading.Thread(target=serve, daemon=True).start()
OTHER = json.dumps({"cmdName": "get_data", "errorCode": "0", "note": "\ud314"}, ensure_ascii=False).encode()
TCP = json.dumps({"cmdName": "get_tcp_pos", "errorCode": "0", "tcp_pos": [1, 2, 3]}).encode()
MOVE = json.dumps({"cmdName": "joint_move", "errorCode": "0"}).encode()
script[:] = [[OTHER + TCP]]
assert arm.cmd("get_tcp_pos")["tcp_pos"] == [1, 2, 3] and len(asked) == 1       # after another's, on the same connection
cut = OTHER.index(b"note") + 9                                                   # inside a Korean letter
script[:], asked[:] = [[OTHER[:cut], OTHER[cut:], TCP[:9], TCP[9:]]], []
assert arm.cmd("get_tcp_pos")["tcp_pos"] == [1, 2, 3] and len(asked) == 1       # in pieces
script[:], asked[:] = [[], [OTHER], [TCP]], []
assert arm.cmd("get_tcp_pos")["tcp_pos"] == [1, 2, 3] and len(asked) == 3       # closed, only another's: asked again
script[:], asked[:] = [[OTHER + MOVE]], []
assert arm.cmd("joint_move", relFlag=0)["cmdName"] == "joint_move" and asked == ["joint_move"]   # a move: sent once
script[:], asked[:] = [[OTHER]], []
try:
    arm.cmd("moveL", relFlag=1)
    raise SystemExit("another program's answer taken for a relative move's")
except ConnectionError:
    assert asked == ["moveL"]                                                    # never sent twice
print("arm own answer ok")
