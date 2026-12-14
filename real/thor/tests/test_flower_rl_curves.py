"""Offline check of the flower learning-curve export (rl/flower/curves.py): evaluation logs read by name and text."""
from rl.flower import curves


def test_parse_eval_reads_the_success_and_its_interval():
    line = "evaluated ...: 223 of 256 episodes with a hand-over = 87.1 % (95 % interval 82.4-90.7 %); hand-overs"
    assert curves.parse_eval(line) == (87.1, 82.4, 90.7)
    assert curves.parse_eval("no result") is None


def test_eval_points_keeps_only_the_given_runs_and_known_splits(tmp_path):
    ok = "x episodes with a hand-over = 90.0 % (95 % interval 86.0-93.0 %)"
    (tmp_path / "ev3_runA_model_7150_s1_random.log").write_text(ok)
    (tmp_path / "ev3_runA_model_7150_s2_reach.log").write_text(ok)
    (tmp_path / "ev3_runA_model_7150_s2_slip.log").write_text(ok)
    (tmp_path / "ev3_runB_model_100_s1_random.log").write_text(ok)
    pts = curves.eval_points({"runA"}, tmp_path)
    assert pts == [(7150, "far zone", 90.0, 86.0, 93.0), (7150, "stage 1", 90.0, 86.0, 93.0)]


def test_eval_points_keep_each_run_inside_its_span(tmp_path):
    ok = "x episodes with a hand-over = 90.0 % (95 % interval 86.0-93.0 %)"
    (tmp_path / "ev3_parent_model_7550_s1_random.log").write_text(ok)
    (tmp_path / "ev3_child_model_7550_s1_random.log").write_text(ok.replace("90.0", "92.0"))
    pts = curves.eval_points({"parent", "child"}, tmp_path, {"parent": (6900, 7451), "child": (7451, 10 ** 9)})
    assert pts == [(7550, "stage 1", 92.0, 86.0, 93.0)]
