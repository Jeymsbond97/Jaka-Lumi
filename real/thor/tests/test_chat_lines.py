import random

from tasks import chat_lines as c


def test_every_line_is_a_formal_hello_ending_with_help():
    lines = c.all_lines()
    assert len(lines) >= 1000
    for s in lines:
        assert s.startswith("안녕하")
        assert any(s.endswith(h) for h in c.HELP)
        assert "손님" not in s
        assert not any("a" <= ch.lower() <= "z" for ch in s)       # Korean only


def test_no_repeat_of_recent():
    rng = random.Random(9)
    said = [c.line(rng) for _ in range(c.RECENT)]
    assert len(set(said)) == len(said)
