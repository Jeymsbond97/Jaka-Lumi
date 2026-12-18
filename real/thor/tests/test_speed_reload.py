import json
import os

from robot import motion


def test_speed_follows_the_file_written_by_another_process(tmp_path, monkeypatch):
    f = tmp_path / "arm_speed.json"
    f.write_text(json.dumps({"percent": 30.0}))
    monkeypatch.setattr(motion, "SPEED_FILE", f)
    monkeypatch.setattr(motion, "_speed", None)
    monkeypatch.setattr(motion, "_speed_mtime", None)
    assert motion.speed_percent() == 30.0
    f.write_text(json.dumps({"percent": 99.0}))           # the API process sets the slider
    st = f.stat()
    os.utime(f, (st.st_atime, st.st_mtime + 5))
    assert motion.speed_percent() == 99.0
