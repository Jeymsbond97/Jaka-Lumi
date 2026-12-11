"""Is speech said to Lumi? Lumi stands in a lobby where guests talk among themselves (mostly Korean): it answers only
speech that calls it by name, or the reply to its own question within a short window (owner, 2026-12-11).

    decide(text, followup=False) -> Decision(kind, rest, why)
        kind "wake":     called by name ("루미야, 화장실 어디예요?", "Hey Lumi", "루미 씨", "What time is it, Lumi?");
                         rest = the words without the call ("" when only the name was said)
        kind "followup": no name, but Lumi has just asked this person something (followup=True)
        kind "ignore":   no call: Lumi stays silent; why says what was heard ("no wake word" / "Lumi mentioned")

Calls: "Lumi", "hey / hi / hello / okay Lumi", "wake up Lumi", "Lumi, wake up", "루미", "루미야", "헤이 루미", "하이 루미",
"루미 씨", "루미님", "안녕 루미야", "루미야 일어나", and whisper's spellings of the name (Loomi, Rumi, Lummy, 누미, 류미,
르미; 루비 only as a call: 루비야, 헤이 루비, 루비 씨). A greeting alone ("안녕하세요", "Hi", "How are you?") is no call:
guests greet each other (logs/lumi.log 2026-12-11: "안녕하세요." between guests woke Lumi seven times in an hour).

Lumi named in the third person is no call: "루미 귀엽다", "저 로봇 루미래", "Lumi가 인사드립니다", "루미입니다", "루미는
뭐 하는 로봇이야?" (asked of a friend as often as of Lumi), "I like Lumi", "a big wave from Lumi", "Lumi's arm". The
name is a call when it stands as an address: in the vocative (루미야, 루미 씨, 헤이 루미), alone, set off by a comma or a
full stop, at the start before a question or a request ("루미 몇 시야?", "Lumi what time is it"), or at the end after
a comma or a greeting ("몇 시야, 루미?", "thanks Lumi"). A vocative anywhere wins over a mention in the same words.
"""
import collections
import re

Decision = collections.namedtuple("Decision", "kind rest why")

# ---- the name ----
EN_NAME = r"(?:lumi|lumia|loomi|loomy|lumie|lumee|lumy|lummy|lummi|lu-mi|rumi|rumy|roomie)"
KO_NAME = r"(?:루미|누미|류미|르미)"        # the name and whisper's near spellings of it (also bare)
KO_CALL_ONLY = r"(?:루비)"                 # a real word too (the jewel): only in a vocative
KO_ANY = rf"(?:{KO_NAME}|{KO_CALL_ONLY})"
VOC = r"(?:야|아|씨|님|양|군)"              # 루미야, 루미 씨, 루미님
KO_HELLO = r"(?:헤이|하이|안녕|안녕하세요|안녕하십니까|여보세요|일어나|일어나요|일어나세요|깨어나|깨어나요|고마워|고마워요|" \
           r"감사합니다|잘 ?가|잘 ?있어|어이|이봐|이봐요|오케이)"
EN_HELLO = r"(?:hey|hi|hello|hiya|hai|ok|okay|yo|wake up|wakey wakey|excuse me|thanks|thank you|bye|goodbye|" \
           r"good morning|good afternoon|good evening|good night|sorry|come on|hey there|hi there)"
EN_WEAK = r"(?:oh|so|well|now|please|dear)"     # a call only at the start: "Oh Lumi, ..." (not "me and Lumi")
# English words after a sentence-initial name that make it the subject ("Lumi is cute", "Lumi can wave"): no call,
# unless "you" / "I" follows ("Lumi can you wave", "Lumi could I ask")
EN_SUBJECT = re.compile(r"(?:is|isn't|was|wasn't|has|hasn't|had|does|doesn't|did|didn't|will|won't|would|can|can't|"
                        r"cannot|could|should|seems|seemed|looks|looked|said|says|just|really|and|or|the|too|also|"
                        r"here|there|talks|talked|moves|moved|waves|waved|knows|likes|loves|works|worked|went|goes|"
                        r"got|gets|made|makes|sings|sang)", re.I)
# the word before a name said last that makes it an object or a complement: "I like Lumi", "a wave from Lumi",
# "my name is Lumi", "talk to Lumi" (no call); after any other word it is an afterthought call ("Come here Lumi")
EN_OBJECT_BEFORE = re.compile(r"\b(?:the|a|an|my|your|his|her|our|their|its|this|that|these|those|from|to|with|about|for|"
                              r"of|by|at|in|on|is|was|are|am|be|been|called|named|call|name|like|likes|love|loves|see|saw|"
                              r"meet|met|and|or|than|as|ask|asked|tell|told|thank|hug|watch|film|photo|picture|robot|"
                              r"[가-힣]+)\W*$", re.I)
# Korean words after a sentence-initial bare name that talk about Lumi ("루미 귀엽다", "루미 진짜 똑똑하네")
KO_REMARK = re.compile(r"귀엽|귀여|예쁘|예뻐|이쁘|이뻐|멋있|멋지|멋져|신기|똑똑|웃기|웃겨|무섭|무서|잘생|못생|대단|대박|짱|최고|"
                       r"별로|불쌍|착하|착해|친절하네|크다|작다|크네|작네|좋다|싫다|느리|빠르네|빠르다|말 ?잘하|말도 ?잘|"
                       r"났나|났네|났어|저래|이래|(?:이거|저거|얘|쟤) ?(?:봐(?! ?(?:줘|주|줄|봐))|뭐)|뭐 ?하는 ?(?:로봇|애|거)|"   # 고장났나, 저거 봐
                       r"[가-힣](?:다|네|네요|구나|군|군요|더라|잖아|래|대|던데|거든)\s*[.!~]*$")
# a Korean sentence end before a name said last ("뭐 해 루미?", "화장실 어디예요 루미"): an afterthought call
KO_END = re.compile(r"(?:요|야|니|까|냐|줘|래|해|어|아|지|죠|세요|나요|가요|봐|와)\s*[?？!.]*\s*$")
# a copula before a final 루미야: "쟤 이름이 루미야", "저건 루미야" (said about it)
KO_COPULA_BEFORE = re.compile(r"(?:[가-힣](?:이|가|은|는)|이거|저거|그거|이건|저건|그건|얘|쟤|걔|여기|저기|거기|이름|이게|저게|그게)\s*$")

_NORM = [(re.compile(rf"\b{EN_NAME}(?=[가-힣])", re.I), "루미"),   # whisper writes "Lumi가", "Lumi야" in Korean
         (re.compile(r"(?<![가-힣])(헤이|하이)(?=루미|누미|루비)"), r"\1 "),
         (re.compile(rf"(?<=[가-힣])([\s,.!?~]+){EN_NAME}(?=[\s,.!?~]*$)", re.I), r"\1루미")]   # "이리 와 Lumi": Korean
_KO_BEFORE = r"(?:(?<![가-힣])|(?<=헤이 )|(?<=하이 ))"   # not inside a word ("일루미네이션")
_KO_NOT_AFTER = r"(?!나|네이|노|녀|니스|넌스)"             # 루미나리에, 루미네이션, 루미노
KO_VOC = re.compile(rf"(?<![가-힣]){KO_ANY}\s?{VOC}(?![가-힣])")                           # 루미야, 루미 씨, 루비야
KO_HELLO_NAME = re.compile(rf"(?<![가-힣]){KO_HELLO}[\s,.!~]*{KO_ANY}(?:\s?{VOC})?(?![가-힣])")   # 헤이 루미, 안녕 루미야
KO_NAME_HELLO = re.compile(rf"(?<![가-힣]){KO_NAME}(?:\s?{VOC})?[\s,.!~]+{KO_HELLO}(?![가-힣])")  # 루미 안녕, 루미야 일어나
KO_BARE = re.compile(rf"{_KO_BEFORE}{KO_NAME}{_KO_NOT_AFTER}(?![가-힣])")
EN_RX = re.compile(rf"\b{EN_NAME}\b(?!['’]s\b)", re.I)
EN_POSSESSIVE = re.compile(rf"\b{EN_NAME}['’]s\b", re.I)
EN_HELLO_NAME = re.compile(rf"\b{EN_HELLO}[\s,.!]*{EN_NAME}\b(?!['’]s\b)", re.I)
EN_WEAK_NAME = re.compile(rf"^\W*{EN_WEAK}[\s,.!]*({EN_NAME})\b(?!['’]s\b)", re.I)
EN_NAME_WAKE = re.compile(rf"\b{EN_NAME}[\s,.!]+(?:wake up|wakey wakey|time to wake up)\b", re.I)
PUNCT = " \t,.!?~:;-—–…\"'“”‘’"
_P = r"[,.!?~…]"


def _norm(text):
    t = (text or "").strip()
    for rx, to in _NORM:
        t = rx.sub(to, t)
    return t


def _set_off(t, s, e):
    """The name stands as an address by its place and punctuation: alone; first with a mark after it ("Lumi, ...",
    "루미. 몇 시야"); last after a mark ("..., Lumi?"); between two marks ("Okay, Lumi, go")."""
    before, after = t[:s], t[e:]
    b, a = before.strip(PUNCT), after.strip(PUNCT)
    if not b and not a:
        return True
    marked_after = re.match(rf"\s*{_P}", after)
    marked_before = re.search(rf"{_P}\s*$", before)
    return bool(not b and marked_after or not a and marked_before or marked_before and marked_after)


def _rest(t, s, e):
    """The words without the call: what is asked."""
    before, after = t[:s].strip(PUNCT), t[e:].strip(PUNCT)
    after = re.sub(rf"^{VOC}(?![가-힣])", "", after).strip(PUNCT)
    after = re.sub(rf"^(?:{KO_HELLO}|wake up|wakey wakey|time to wake up)(?![\w가-힣])", "", after, flags=re.I).strip(PUNCT)
    before = re.sub(rf"(?:^|(?<=\s)|(?<={_P})){EN_HELLO}$|(?:^|(?<=\s)|(?<={_P})){EN_WEAK}$|(?:^|(?<=\s)|(?<={_P})){KO_HELLO}$",
                    "", before, flags=re.I).strip(PUNCT)
    out = f"{before}, {after}" if before and after else before or after
    names = rf"(?:{EN_NAME}|{KO_ANY}\s?{VOC}?)"
    out = re.sub(rf"(?:^|(?<=\s)|(?<={_P})){names}(?=\s*{_P}|\s*$)", "", out, flags=re.I).strip(PUNCT)   # "Lumi. Lumi."
    end = re.search(r"[?!]+(?=\W*$)", t)                   # "Lumi, where is it?": still a question
    return f"{out}{end.group(0)[0]}" if out and end else out


def find_call(text):
    """((start, end) of the name said as a call, or None, the words as read)."""
    t = _norm(text)
    for rx in (KO_HELLO_NAME, KO_NAME_HELLO, EN_HELLO_NAME, EN_NAME_WAKE, EN_WEAK_NAME):
        for m in rx.finditer(t):
            if rx is EN_WEAK_NAME:
                after = t[m.end():]
                w = after.split()
                if w and EN_SUBJECT.fullmatch(w[0].strip(PUNCT)) and not re.match(rf"\s*{_P}", after) and \
                        not (len(w) > 1 and w[1].lower().strip(PUNCT) in ("you", "u", "i", "we")):
                    continue                                              # "so Lumi is cute"
            return m.span(), t
    for m in KO_VOC.finditer(t):
        s, e = m.span()
        before, after = t[:s], t[e:].strip(PUNCT)
        if t[s:e].endswith("야") and not after and before.strip(PUNCT) and \
                not re.search(rf"{_P}\s*$", before) and KO_COPULA_BEFORE.search(before):
            continue                                                      # "쟤 이름이 루미야": a copula, no call
        return (s, e), t
    for m in KO_BARE.finditer(t):
        s, e = m.span()
        b, a = t[:s].strip(PUNCT), t[e:].strip(PUNCT)
        if re.match(rf"\s?{VOC}[가-힣]", t[e:]):
            continue                                                      # "루미 씨가 왔어요": about it
        if _set_off(t, s, e):
            return (s, e), t
        if not b and a and not KO_REMARK.search(a):                       # "루미 몇 시야?" (not "루미 귀엽다")
            return (s, e), t
        if b and not a and KO_END.search(b) and not KO_REMARK.search(b):  # "뭐 해 루미?"
            return (s, e), t
    for m in EN_RX.finditer(t):
        s, e = m.span()
        if _set_off(t, s, e):
            return (s, e), t
        b, a = t[:s].strip(PUNCT), t[e:].strip(PUNCT)
        if not b and a:                                                   # "Lumi what time is it" (not "Lumi is cute")
            w = a.split()
            if not EN_SUBJECT.fullmatch(w[0].strip(PUNCT)) or len(w) > 1 and w[1].lower().strip(PUNCT) in ("you", "u", "i", "we"):
                return (s, e), t
        if b and not a and re.search(r"[a-z]", b, re.I) and not EN_OBJECT_BEFORE.search(b):
            return (s, e), t                                              # "Come here Lumi" (not "I like Lumi")
    return None, t


def named(text):
    """The name is said at all (a call or a mention)."""
    t = _norm(text)
    return bool(re.search(rf"{_KO_BEFORE}{KO_NAME}{_KO_NOT_AFTER}", t) or KO_VOC.search(t) or EN_RX.search(t) or
                EN_POSSESSIVE.search(t))


def decide(text, followup=False):
    """Decision for words heard (see the module docstring)."""
    span, t = find_call(text)
    if span:
        return Decision("wake", _rest(t, *span), "called by name")
    if followup:
        return Decision("followup", (text or "").strip(), "answers my question")
    if named(text):
        return Decision("ignore", "", "Lumi mentioned, not called")
    return Decision("ignore", "", "no wake word")


def called(text):
    """Said to Lumi by name."""
    return decide(text).kind == "wake"


# ---- Lumi's own words: did it ask the person something (the follow-up window opens only then)? ----
INVITE = re.compile(r"[?？]\s*[\"')\]]*\s*$|말씀하세요|말씀해 주세요|듣고 있어요|듣고 있습니다|말씀해 주시겠어요|"
                    r"말씀해 ?주십시오|불러 ?주십시오|주십시오\W*$|"
                    r"\b(?:i'?m listening|go ahead|how can i help|what can i do for you)\b", re.I)
ASK_AGAIN = re.compile(r"다시 (?:한 ?번 ?)?말씀해|다시 말해|잘 못 (?:들었|알아들었)|이해하지 못했|무슨 말씀인지|"
                       r"\b(?:say (?:it|that) again|didn'?t (?:catch|understand)|could you repeat|pardon)\b", re.I)


def last_sentence(said):
    parts = [p for p in re.split(r"(?<=[.!?。！？])\s+", (said or "").strip()) if p.strip()]
    return parts[-1] if parts else ""


def asks(said):
    """Lumi's last words ask the person something (a question, "말씀하세요"), so their next words may come without
    the name."""
    return bool(INVITE.search(last_sentence(said)))


def asks_again(said):
    """Lumi asked them to say it again (it did not understand)."""
    return bool(ASK_AGAIN.search(said or ""))
