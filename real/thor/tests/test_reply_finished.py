"""brain.finished and respond_stream: half a sentence at the end of a reply (the token limit, a broken stream) is
not said; the full sentences before it are. Fake model; nothing reaches the robot: python tests/test_reply_finished.py"""
import no_robot                                     # noqa: F401
from assistant import brain

for words in ("네, 쿳션은 2022년에 설립됐어요.", "안녕하세요", "감사합니다", "그건 잘 모르겠어요", "직원분께 여쭤봐 주세요!",
              "반가워", "Hello there.", "Sure", "It is 3 pm"):
    assert brain.finished(words), words
for words in ("쿳션은 2022년에 설립된", "본사는 서울 영등포구", "제가 안내해 드릴 수 있는 것은", "The office is in", "I can help with the"):
    assert not brain.finished(words), words


def fake(pieces):
    return lambda messages: iter(pieces)


real = brain._stream
try:
    brain._stream = fake(["ACTION: none -\n", "쿳션은 로봇 회사예요. ", "본사는 서울 영등포구 문래동에 있고, 공장은"])
    out = [x for x in brain.Brain().respond_stream("쿳션 어디 있어요?") if isinstance(x, str)]
    assert out == ["쿳션은 로봇 회사예요."], out
    brain._stream = fake(["ACTION: none -\n", "네, 반가워요"])
    out = [x for x in brain.Brain().respond_stream("반가워") if isinstance(x, str)]
    assert out == ["네, 반가워요"], out
finally:
    brain._stream = real
print("reply finished ok")
