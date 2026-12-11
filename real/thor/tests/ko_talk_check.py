"""Score the held-out Korean set (tests/ko_talk_held.py) the way Lumi answers it: lumi.route (commands), then the
quick answers (assistant/quick_answers.py), else the LLM (brain.Brain().respond_stream, only with --llm).

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python tests/ko_talk_check.py [--set2] [--llm] [--json out.json]

Per case: the way it went (action:<name> / quick:<kind> / talk), right when it is one of the case's expect; the
answer right when it matches the case's must (quick answers always, LLM answers with --llm); a Korean answer ends
politely (요 / 니다 / 까 ...) and spells the company 쿳션. Prints the totals and the misses; the latency per layer."""
import json
import re
import sys
import time

from assistant import brain, lumi, quick_answers
from tests.conversation_check import markers
from tests.company_check import ask
from tests.ko_talk_held import CASES, CASES2

POLITE_END = re.compile(r"(?:요|니다|니까|까요|죠|세요|십시오|습니다|네요|래요|어요|에요|예요)[.!?~]*\s*$")
BAD_NAME = re.compile(r"컷션|커션|컷시온|커치션")


def _flat(t):
    return re.sub(r"[\s?!.,~]+", "", t or "").lower()


def bank_texts():
    """Every wording the fast lanes hold (quick answers and the intent bank), flattened: a case found here is not
    unseen, it is scored apart ("unseen")."""
    from assistant import intent_bank
    out = {_flat(t) for texts, _ in quick_answers.KINDS.values() for t in texts}
    return out | {_flat(t) for texts in intent_bank.KINDS.values() for t in texts}


def way(text, marks, b):
    """(way, data) without the LLM: ("action:<x>", data) / ("quick:<kind>", answer) / ("talk", None)."""
    kind, data = lumi.route(text, marks, b)
    if kind == "quick":
        return f"action:{data[0] if isinstance(data, (tuple, list)) else data}", data
    if kind:
        return f"action:{kind}", data
    q = quick_answers.kind_of(text)
    if q:
        return f"quick:{q}", quick_answers.answer(text, "ko")
    return "talk", None


def matches(got, expect):
    return any(got == e or (e.startswith("action:") and got.split(":")[0] == "action" and
                            got.split(":", 1)[1].startswith(e.split(":", 1)[1])) for e in expect.split("|"))


def main():
    use_llm = "--llm" in sys.argv
    marks = markers()
    b = brain.Brain()
    rows, t_fast, t_llm = [], [], []
    known = bank_texts()
    for words, expect, must in (CASES2 if "--set2" in sys.argv else CASES):
        t0 = time.perf_counter()
        got, data = way(words, marks, b)
        t_fast.append(time.perf_counter() - t0)
        reply = data if got.startswith("quick:") else ""
        if got == "talk" and use_llm:
            t0 = time.perf_counter()
            act, reply = ask(brain.Brain(), words, "ko", marks)
            t_llm.append(time.perf_counter() - t0)
            if act.split()[0] not in ("none", "unclear", ""):
                got = f"talk(action {act})"
        way_ok = matches(got.split("(")[0], expect)
        checked = bool(reply)
        ans_ok = (not must or bool(re.search(must, reply or "", re.I))) if checked else None
        polite = bool(POLITE_END.search(reply)) if checked and re.search(r"[가-힣]", reply) else None
        name_ok = not BAD_NAME.search(reply or "")
        rows.append(dict(words=words, expect=expect, got=got, reply=reply, way_ok=way_ok, answer_ok=ans_ok,
                         unseen=_flat(words) not in known,
                         polite=polite, name_ok=name_ok))
    n = len(rows)
    out = {"cases": n, "way_right": sum(r["way_ok"] for r in rows),
           "answers_checked": sum(r["answer_ok"] is not None for r in rows),
           "answers_right": sum(bool(r["answer_ok"]) for r in rows),
           "unseen_cases": sum(r["unseen"] for r in rows),
           "unseen_way_right": sum(r["way_ok"] for r in rows if r["unseen"]),
           "right_overall": sum(r["way_ok"] and r["answer_ok"] is not False for r in rows),
           "unseen_right_overall": sum(r["way_ok"] and r["answer_ok"] is not False for r in rows if r["unseen"]),
           "polite_of_korean": f"{sum(bool(r['polite']) for r in rows)}/{sum(r['polite'] is not None for r in rows)}",
           "wrong_company_spelling": sum(not r["name_ok"] for r in rows),
           "fast_ms_median": round(sorted(t_fast)[n // 2] * 1000, 1),
           "llm_s_median": round(sorted(t_llm)[len(t_llm) // 2], 2) if t_llm else None,
           "llm_calls": len(t_llm)}
    for r in rows:
        if not r["way_ok"] or r["answer_ok"] is False or r["polite"] is False or not r["name_ok"]:
            print(f"MISS {r['words']!r} want {r['expect']} got {r['got']} -> {(r['reply'] or '')[:90]!r}")
    print(json.dumps(out, ensure_ascii=False))
    if "--json" in sys.argv:
        json.dump({"summary": out, "rows": rows}, open(sys.argv[sys.argv.index("--json") + 1], "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
