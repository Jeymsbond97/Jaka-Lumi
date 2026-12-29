"""Which command lines count as the assistant running (api/server.py ASSISTANT_CMD): python tests/test_assistant_pids.py"""
import re
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "api" / "server.py").read_text()
cmd = re.search(r'^ASSISTANT_CMD = r"(.*)"$', src, re.M).group(1)
for line in ("/home/x/lumi-wave/.venv/bin/python assistant/lumi.py", "/home/x/.venv/bin/python -u /home/x/lumi-wave/assistant/lumi.py --off",
             "python3 assistant/lumi.py", "python3.12 -u assistant/lumi.py"):
    assert re.search(cmd, line), line
for line in ("bash -c cd ~/Dev/lumi-wave; git diff assistant/lumi.py", "vim assistant/lumi.py", "grep -n x assistant/lumi.py",
             "bash -c .venv/bin/python -m py_compile assistant/lumi.py", "python -m py_compile assistant/lumi.py"):
    assert not re.search(cmd, line), line
print("assistant pids ok")
