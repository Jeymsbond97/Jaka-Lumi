"""Voice commands for the flower hand-over (manipulation/flower.py, run by the API): guests speak instead of pressing
the app's buttons (owner, 2026-12-11). Korean first, every register; English only the plain words.

    read(text, running=False, phase="", context=False) -> Reading(intent, how, confidence)
        intent: start | release | put_back | repick | continue | stop | None
        how:    "stop" / "bank" (the fast words) / "match" (keywords on the normalised words) / "llm" / "none"

Three layers, in this order:
  1. STOP (멈춰, 그만, 스톱, 정지, 잠깐, stop ...) and the fast word bank: regular expressions, no model.
  2. A tolerant matcher for phrasings not in the bank: the words without the call, fillers, spaces and speech-level
     endings (줘 / 주세요 / 주십시오 / 주실래요 / 주이소 ...), read as a noun (꽃, 장미, 그거) and a verb stem
     (주-, 건네-, 놓-, 내려놓-, 집-, 계속-).
  3. llm_read(): the local LLM with few-shot examples picks one closed label and a confidence. Only for words that
     are about the flower (a flower word, or the skill runs); below CONFIDENT Lumi asks a short question
     (ASK) and acts only on a yes: never an arm motion from a guess.
STOP never waits for a model: it is layer 1 and lumi.py acts on it before anything else.
"""
import collections
import json
import re
import time
import urllib.request

Reading = collections.namedtuple("Reading", "intent how confidence")
INTENTS = ("start", "release", "put_back", "repick", "continue", "stop")
CONFIDENT = 0.8                   # the LLM's confidence from which its label is acted on (else: ASK, then a yes)
LLM_TIMEOUT_S = 8.0

# a short formal question per intent when the LLM is not sure (asked, then done on a yes)
ASK = {"start": ("Shall I give you a rose?", "장미를 드릴까요?"),
       "release": ("Shall I let go of the rose?", "장미를 놓아 드릴까요?"),
       "put_back": ("Shall I put the rose back on the table?", "장미를 테이블에 다시 내려놓을까요?"),
       "repick": ("Shall I pick the rose up again?", "장미를 다시 집어 드릴까요?"),
       "continue": ("Shall I go on handing out roses?", "장미 전달을 계속할까요?"),
       "resume": ("I've paused. Shall I go on?", "잠시 멈췄습니다. 계속할까요?")}
# what Lumi says when it does it (formal Korean, 하십시오체 like the flower skill's own lines)
SAY = {"start": ("Sure, I'll get the rose for you.", "네, 장미를 가져다 드리겠습니다."),
       "release": ("Okay, I'm letting go.", "네, 장미를 놓아 드리겠습니다."),
       "put_back": ("Okay, I'll put the rose back on the table.", "네, 장미를 테이블에 다시 내려놓겠습니다."),
       "repick": ("Okay, I'll pick the rose up again.", "네, 장미를 다시 집어 드리겠습니다."),
       "continue": ("Okay, I'll go on.", "네, 계속하겠습니다."),
       "already": ("I'm already on it.", "이미 장미를 전달하고 있습니다."),
       "cannot": ("I can't do that right now.", "죄송합니다, 지금은 그렇게 할 수 없습니다."),
       "not_offering": ("I'm not holding the rose out right now.", "지금은 장미를 건네고 있지 않습니다."),
       "no": ("Okay, I won't.", "네, 하지 않겠습니다.")}

# ---- layer 1: STOP and the fast bank ----
_CALLED = r"^\W*(?:(?:루미야?|헤이 ?루미|lumi|hey lumi|야|어|아|저|저기요?)\W*)*"
STOP_WORDS = (r"멈춰|멈춰요|멈춰라|멈추세요|멈추십시오|멈춰 ?(?:주세요|쥬세요|줘)|멈춰 ?봐(?:요)?|머+엄*춰|멈처|멈쳐|그만(?:\s?그만)*|"
              r"그만해|그만해요|그만하세요|그마+안|스톱|스탑|스땁|정지|정지해|sto+p|stop it|stop now|halt|freeze")
PAUSE_WORDS = (r"잠깐|잠깐만|잠깐만요|잠시만|잠시만요|잠시|(?:잠깐|잠시)(?:만)? ?기다려(?:요| ?주세요| ?주십시오)?|기다려(?:요| ?주세요)?|"
               r"wait|wait a (?:sec|second|moment)|hold on")
STOP = re.compile(rf"{_CALLED}(?:{STOP_WORDS}|{PAUSE_WORDS})(?:\W+(?:멈춰|그만|스톱|stop|정지|{PAUSE_WORDS}))*\W*$", re.I)
PAUSE = re.compile(rf"{_CALLED}(?:{PAUSE_WORDS})(?:\W+(?:{PAUSE_WORDS}))*\W*$", re.I)
PAUSE_READY = True    # the skill's POST /skills/flower/pause and /resume; False: a pause word is a full STOP
FLOWER = r"(?:꽃|꽂|꼿|꽃송이|꽃 ?한 ?송이|장미|장미꽃|장미 ?한 ?송이|장미 ?송이|짱미|쟝미|로즈|플라워|flower|rose)"
THAT = r"(?:그거|그것|저거|저것|이거|이것|그 ?꽃|저 ?꽃|이 ?꽃|그 ?장미|저 ?장미|이 ?장미|하나)"
_OBJ = rf"(?:{FLOWER}|{THAT})"
_PART = r"(?:을|를|이|가|은|는|도|좀|만|하나|한 ?개|한 ?송이|이라도|라도|\s)*"
GIVE_END = (r"(?:줘|줘요|줘라|줘봐|줘 ?봐|줘 ?봐요|주세요|주시오|주십시오|주실래요|주실래|주시겠어요|주시겠습니까|주실 ?수 ?있(?:나요|어요|을까요|습니까)|"
            r"줄래|줄래요|줄 ?수 ?있(?:어|어요|나요|니|을까)|주라|주이소|주소|주쇼|주삼|주라고|도|다오|달라고|주면 ?안 ?(?:돼|될까|되나|돼요)|"
            r"줄 ?래|주 ?세요|쥬세요|주시죠|주세여|줘바|주십쇼|줘잉|부탁(?:해|드려|드립니다|합니다)\w*|조|좀)")
GIVE_VERB = rf"(?:(?:건네|건너|건내|드려|드리|가져다|갖다|집어|내밀어|꺼내|전해|선물해|나눠|나눠서|쏴)\s?{GIVE_END}|{GIVE_END}|건네줘|건네주세요|드려요|드리세요|내놔|내놓아)"
GIVE_EN = re.compile(r"\b(?:give|hand|pass|bring|get)\s+(?:me|us)\s+(?:(?:the|a|that|this|your|one)\s+)?(?:flower|rose)s?\b|"
                     r"\b(?:can|could|may)\s+i\s+(?:have|get)\s+(?:(?:the|a|that|this|your|one)\s+)?(?:flower|rose)\b|"
                     r"^\W*(?:(?:lumi|please)\W+)*(?:the\s+|a\s+)?(?:flower|rose)s?(?:,?\s+please)?\W*$|\btake the (?:flower|rose)\b(?!\s+back)", re.I)
RELEASE_KO = (r"(?:손\s*)?(?:놔|놔요|놔라|놔 ?줘|놔 ?주세요|놔 ?주십시오|놔 ?줄래|놔도 ?(?:돼|돼요|됩니다|된다)|놓아 ?(?:줘|주세요|주십시오|도 ?돼)|"
              r"놓으세요|놓으십시오|놓아요|놓으셔도 ?(?:돼|됩|되)\w*|놓아도 ?(?:돼|됩|되)\w*|펴|펴 ?줘|펴 ?주세요|펴도 ?돼|풀어|풀어 ?줘|풀어 ?주세요|열어 ?(?:줘|주세요)|떼|떼 ?줘)")
RELEASE = re.compile(rf"(?:^|\s|{_OBJ}{_PART}|손을?\s*|이제\s*)(?<!내려\s)(?<!내려)(?<!올려\s)(?<!올려)(?<!도로\s)(?<!도로)(?<!다시\s)(?<!다시)(?<!제자리에\s)(?<!갖다\s)(?<!갖다)(?<!돌려)(?<!테이블에\s)(?<!위에\s){RELEASE_KO}(?![가-힣])|"
                     r"(?:제가|내가|저|나)\s*(?:잡았|들었|받았|잡고 ?있|들고 ?있|가질게|가져갈게)\w{0,4}\W*$|(?:받았|잡았)(?:어요|습니다|어|다)\W*$|"
                     r"이제 ?(?:됐|되었|놔)|\b(?:let (?:it )?go|release(?: it)?|i(?:'ve| have)? got it|i'?m holding it|i have it|you can let go)\b",
                     re.I)
PUT_BACK = re.compile(rf"(?:내려\s?놔|올려\s?(?:놔|놓|둬|두)|내려\s?놓|내려\s?둬|내려\s?두|도로\s?(?:놔|놓|갖다)|다시\s?(?:놔|놓아|놓으|놓고|내려)|(?:제자리|원래\s?자리|있던\s?(?:데|곳|자리))(?:에|로)?\s?(?:다시\s?)?(?:놔|놓|둬|두|갖다|올려|돌려)|"
                      rf"돌려\s?(?:놔|놓)|갖다\s?(?:놔|놓)|(?:테이블|탁자|책상|상)\s?(?:에|위에|위로)?\s?(?:다시\s?)?(?:놔|놓|올려|둬|두)|"
                      r"\bput (?:it|the (?:flower|rose)|that) (?:back|down)\b|\bput (?:back|down) the (?:flower|rose)\b|\bput it back\b)", re.I)
REPICK = re.compile(rf"(?:다시\s?(?:집|잡|들어|주|줘|줄|가져|갖다\s?줘|건네|해\s?줘)|또\s?(?:줘|주세요|주실|줄래|집어)|"
                    rf"떨어졌|떨어뜨|떨어트|떨궜|떨궈|놓쳤|흘렸|(?:다시\s?한\s?번|한\s?번만?\s?더)\s?(?:집|잡|줘|주|드려|가져|건네|\W*$)|"
                    r"^\W*(?:(?:ok|okay|please|lumi)\W+)*(?:again|one more time|pick it up again|re-?pick)(?:,?\s*please)?\W*$|"
                    r"\b(?:pick (?:it|the (?:flower|rose)) up again|(?:flower|rose) again|again,? the (?:flower|rose))\b)", re.I)
CONT_END = r"(?:해|해요|해라|하세요|하십시오|하시죠|하자|해\s?줘|해\s?줘요|해\s?줄래요?|해\s?주세요|해\s?주십시오|해\s?주실래요|하셔도\s?(?:돼요|됩니다|돼)|해도\s?(?:돼|돼요|됩니다))"
CONTINUE = re.compile(rf"(?:(?:계속|이어서|마저|진행)\s?(?:진행\s?)?{CONT_END}|계속\s?(?:가|가요|나눠\s?(?:줘|주세요)|드려|줘)|이어\s?가\w*|"
                      rf"다시\s?시작\w*|재개\w*|^\W*(?:계속|재개|이어서)\s?(?:요|이요)?)\W*$|"
                      r"^\W*(?:(?:ok|okay|please|lumi)\W+)*(?:continue|resume|go on|carry on|keep going)(?:,?\s*please)?\W*$|"
                      r"\b(?:continue|resume) (?:with )?(?:the )?(?:flower|rose)", re.I)
NOT = re.compile(r"(?:주지|하지|놓지|집지|잡지|내려놓지|건네지)\s?(?:마|말아|마세요|마십시오|말고)|안\s?(?:줘도|해도)|"
                 r"\b(?:don'?t|do not|never|no need)\b", re.I)
PAST_OR_ABOUT = re.compile(r"(?:줬|주었|줬어|줬다|줬네|받았네|받았대|받았어\?|예쁘|이쁘|예뻐|이뻐|좋아해|좋아하|향기|냄새|진짜야|"
                           r"가짜|조화|생화|어디서|누가|얼마|몇\s?송이|무슨\s?색|색깔|피었|시들|꽃말|꽃집|꽃다발|선물\s?받|"
                           r"싫어|별로|준대|준다고|준다네|(?:받|가지|가져)\w{0,3}\s?좋겠|ㅋ|ㅎ)", re.I)
YES = re.compile(r"^\W*(?:네|예|응|어|그래|그래요|좋아|좋아요|좋습니다|부탁해|부탁해요|부탁합니다|부탁드려요|해 ?줘|해 ?주세요|그렇게 ?해|"
                 r"yes|yeah|yep|sure|ok|okay|please)\W*(?:\W+\w+)?\W*$", re.I)
NO_ANSWER = re.compile(r"^\W*(?:아니|아니요|아뇨|아니에요|됐어|됐어요|괜찮아요|괜찮습니다|싫어|no|nope|no thanks)\b", re.I)
_CALL = re.compile(r"^\W*(?:(?:헤이|하이|안녕|저기요?|저|야|어이)\s*)?(?:루미|누미|lumi)(?:\s?(?:야|아|씨|님))?[\s,.!?~]*", re.I)
_FILL = re.compile(r"(?<![가-힣])(?:좀|그냥|제발|빨리|어서|얼른|저기요|저기|있잖아|음+|어+|아+|자|please|plz|now)(?![가-힣])", re.I)


OFFERING = ("offering", "waiting_thanks", "no_person")    # the skill's phases with the rose held out
DECLINE = re.compile(r"(?:(?:아니요?|아뇨|아니에요|네|음|저는|전)\s*,?\s*)*(?:괜찮아요|괜찮습니다|괜찮아|됐어요|됐습니다|됐어|"
                     r"나중에\s?(?:받을게요|받을게|받겠습니다|받을래요|주세요)|다음에\s?(?:받을게요|받을게)|안\s?받을게요?|"
                     r"안\s?받겠습니다|안\s?받을래요?|사양할게요|사양하겠습니다|no thanks|no,? thank you|i'?m (?:ok|okay|good|fine))"
                     r"(?:\s*,?\s*(?:감사합니다|고맙습니다))?", re.I)


def norm(text):
    """The words as read: without the call in front, fillers and doubled spaces; whisper's 꽂 / 꼿 as 꽃."""
    t = _CALL.sub("", (text or "").strip())
    t = re.sub(r"꽂|꼿", "꽃", t)
    t = re.sub(r"쟝미|짱미", "장미", t)
    t = re.sub(r"쥬세요", "주세요", t)
    t = _FILL.sub(" ", t)
    t = re.sub(r"[\s,.!?~]*(?:부탁해요|부탁합니다|부탁해|부탁드립니다|빨리요?|제발요?)[\s,.!?~]*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" ,.!?~")


def is_stop(text):
    """A stop word (any said while the arm moves stops it); with PAUSE_READY the pause words are is_pause instead."""
    return bool(STOP.match(text or "")) and not is_pause(text)


def is_pause(text):
    """"잠깐", "잠시만요", "잠깐만 기다려": a pause of the hand-over (resumed by "계속" / "네"), once the skill has one."""
    return PAUSE_READY and bool(PAUSE.match(text or ""))


def _about_flower(t):
    return bool(re.search(FLOWER, t, re.I))


def bank(text, running=False, phase=""):
    """Layer 1 (after STOP): the clear wordings. The intent or None."""
    t = norm(text)
    if not t or NOT.search(t):
        return None
    if running and re.search(r"안\s?받을|안\s?받아도|필요\s?없|안\s?(?:가질|가져)", t):
        return "put_back"                                  # "안 받을게요": the rose held out is not wanted
    if running and phase in OFFERING and DECLINE.fullmatch(t):
        return "put_back"                                  # held out: "괜찮아요", "됐어요", "나중에 받을게요"
    near = _about_flower(t) or running and _short(t)                  # the skill runs, or the flower is named: else "계속해",
    if PUT_BACK.search(t) and near:                         # "받았어요", "다시 줘" are about something else
        return "put_back"
    if REPICK.search(t) and near:
        return "repick" if running or re.search(r"떨어|놓쳤|흘렸|집|잡|pick", t, re.I) else "start"
    if RELEASE.search(t) and near and _release_ok(t):
        return "release"
    if CONTINUE.search(t) and near:
        return "continue"
    if GIVE_EN.search(t):
        return "start"
    if re.search(rf"{FLOWER}{_PART}{GIVE_VERB}|{FLOWER}\s*(?:주실|주시|줄|주|드리|건네)|^(?:나|저)?도?\s?{FLOWER}\W*$|^{FLOWER}\s?(?:요|이요|하나|한 ?송이)(?:만)?(?:요)?\W*$|"
                 rf"{FLOWER}{_PART}(?:\w+\s)?(?:저한테|나한테|저에게|나에게|제게|저|나)\s?(?:주|줘|건네|가져다|갖다)|{FLOWER}{_PART}(?:받을게|받고 ?싶|가질게|가져갈게)|"
                 rf"^{FLOWER}\s?(?:나|저)?도?\s?(?:하나|한 ?송이|한 ?개)만?(?:요)?\W*$|{FLOWER}\s?(?:플리즈|please)\W*$|"
                 rf"{FLOWER}{_PART}(?:얻을 ?수|얻어 ?갈 ?수|얻어도|가져가도|가져 ?가도|받아도|받아 ?가도|가질 ?수|받을 ?수)|{FLOWER}{_PART}쏴",
                 t, re.I) and not PAST_OR_ABOUT.search(t):
        return "start"
    return None


# ---- layer 2: keywords on the normalised words ----
_STEM = [   # (intent, regex on the words without spaces): verb stems in any speech level, any order with the noun
    ("put_back", r"내려놓|내려놔|올려놓|올려놔|올려둬|내려두|내려둬|(?:제자리|원래자리|있던(?:데|곳|자리))(?:에|로)?(?:다시)?(?:놔|놓|둬|두|갖다|올려|돌려)|도로놓|도로놔|돌려놓|돌려놔|갖다놓|갖다놔|(?:테이블|탁자|책상)(?:에|위에|위로)?(?:다시)?(?:놓|놔|올려|둬|두)|putback|putdown|putitback"),
    ("repick", r"다시(?:집|잡|주|줘|줄|들|가져|건네|드려)|또(?:줘|주|집|드려)|떨어졌|떨어뜨|떨어트|떨궜|놓쳤|흘렸|한번만?더|하나더|^(?:ok|okay|please)?(?:again|repick|pickitupagain)(?:please)?$"),
    ("release", r"(?<!내려)(?<!올려)(?<!도로)(?<!다시)(?<!돌려)(?<!갖다)(?:놔|놓아|놓으|펴|풀어|떼)(?:줘|주|도돼|도됩|셔도|요|라|세요|십시오|$)|(?:잘)?(?:잡았|받았)(?:어요|습니다|어|다)?$|(?:제가|내가|저|나)(?:들었|잡고있|들고있|가질게|가져갈게)\w{0,4}$|이제됐|letgo|release|igotit|holdingit"),
    ("continue", r"(?:계속|이어서|마저|진행)(?:진행)?(?:해|해요|하세요|하십시오|하자|해줘|해줘요|해줄래요?|해주세요|해주십시오|해주실래요|하셔도돼요?|하셔도됩니다|해도돼요?|해도됩니다|가|가요|나눠줘|나눠주세요|줘|요|이요)?$|이어가\w*$|다시시작\w*$|재개\w*$|^(?:ok|okay|please)?(?:continue|resume|goon|carryon|keepgoing)(?:please)?$"),
    ("start", r"(?:꽃|장미|로즈|플라워|송이|flower|rose)(?:을|를|이|가|은|는|도|좀|만|하나|한개|한송이)*(?:주|줘|줄|쥬|조|도|다오|달라|선물|나눠|드릴수|부탁|받을게|가질게|얻을수|얻어|가져가도|받아도|받아가|쏴|플리즈|건네|건너|건내|드려|드리|드릴|가져다|갖다|집어|내밀|내놔|꺼내|전해|원해|원합|갖고싶|받고싶|가지고싶|받을수|가질수|있나|있어|있으면|please)|"
              r"(?:주|줘|줄|건네|드려|드리|가져다|갖다|집어|내밀)\w{0,6}(?:꽃|장미|flower|rose)|(?:give|hand|pass|bring|get|have|want)(?:me|us|i)?(?:the|a|that|this|one)?(?:flower|rose)"),
]
_STEM = [(k, re.compile(rx, re.I)) for k, rx in _STEM]
# with the flower in the talk (the skill runs, or Lumi just asked about it): "그거 줘", "저거 건네주실래요?"
_START_THAT = re.compile(r"(?:\w{1,5}(?:한테|께|에게))?(?:나|저|제가)?(?:그거|저거|이거|그것|저것)(?:을|를|좀|도|하나|만)*(?:나|저|저한테|나한테|제게)?"
                         r"(?:건네|가져다|갖다|집어|내밀어|나눠|선물해)?(?:주|줘|줄|쥬|드려|드리|드릴수|내놔)\w{0,10}", re.I)


_ASKED = re.compile(r"얼마|뭐|뭘|무엇|누가|누구|언제|어디|왜|몇|어떻게|\?")
_LET_GO = re.compile(r"놔|놓|펴|풀어|떼|let go|release", re.I)


def _release_ok(t):
    """"받았어요" / "잡았어요" lets go; "투자는 얼마나 받았어요?" asks something else."""
    return bool(_LET_GO.search(t)) or not (_ASKED.search(t) or re.search(r"안\s?(?:받았|잡았|들었)", t))


def _short(t):
    """Without the flower named, a command is a few words ("계속해 주세요", "다시 한 번 집어 줘"); a long sentence that
    happens to hold "계속" or "한 번 더" is talk."""
    return len(re.sub(r"[\s,.!?~'\"-]+", "", t)) <= (24 if re.search(r"떨어|놓쳤|흘렸|떨궜", t) else 14)


def match(text, running=False, phase=""):
    """Layer 2: the intent from stems, or None. Words about the flower that ask nothing ("꽃 예쁘다", "누가 줬어?") and
    negations are no command."""
    t = norm(text)
    if not t or NOT.search(t):
        return None
    flat = re.sub(r"[\s,.!?~'\"-]+", "", t).lower()
    about = _about_flower(t) or re.search(r"그거|저거|그것|저것|이거", t)
    for intent, rx in _STEM:
        if not rx.search(flat):
            continue
        if intent == "start" and PAST_OR_ABOUT.search(t):
            continue
        if intent in ("release", "continue", "put_back", "repick") and not (_about_flower(t) or running and _short(t)):
            continue                                       # "저거 세게 떼 주세요", "계속 해오셨으니까": not the flower
        if intent == "release" and not _release_ok(t):
            continue                                       # "계속 해 봐", "놔둬" with no flower in sight: not this
        if intent == "repick" and not running and not re.search(r"떨어|놓쳤|흘렸|집|잡|pick", flat):
            return "start"
        return intent
    if running and (_START_THAT.fullmatch(flat) and not PAST_OR_ABOUT.search(t) or
                    re.fullmatch(r"(?:좀)?(?:줘|주세요|주십시오|줄래|줄래요|주실래요|주라|주이소|다오)", flat)):
        return "start" if phase in ("", "looking", "no_rose") else None
    return None


# ---- layer 3: the LLM picks one label ----
OLLAMA = "http://127.0.0.1:11434/api/chat"
SHOTS = [   # (words, intent): the model sees these first
    ("장미 한 송이만 주실 수 있을까요?", "start"), ("저 꽃 저한테 주면 안 돼요?", "start"), ("그 빨간 거 나 줘", "start"),
    ("꽃 하나 얻을 수 있나요", "start"), ("로봇아 장미 좀 건네줘 봐", "start"), ("I'd like a rose", "start"),
    ("이제 손 놓으셔도 됩니다", "release"), ("제가 잘 잡았어요", "release"), ("받았어 놔도 돼", "release"), ("I'm holding it now", "release"),
    ("그냥 테이블에 다시 둬 주세요", "put_back"), ("안 받을게요 내려놓으세요", "put_back"), ("원래 있던 데 놔 줘", "put_back"),
    ("떨어졌는데 다시 좀", "repick"), ("놓쳤어요 한 번 더 집어 주세요", "repick"), ("다시 들어 줄래", "repick"),
    ("하던 거 계속하세요", "continue"), ("다시 이어서 해 줘", "continue"), ("계속 나눠 주세요", "continue"),
    ("멈춰", "stop"), ("그만해", "stop"),
    ("꽃 예쁘다", "none"), ("저 장미 진짜야?", "none"), ("꽃 누가 줬어?", "none"), ("나 꽃 좋아해", "none"),
    ("꽃 받으면 기분 좋겠다", "none"), ("장미 주지 마", "none"), ("이 꽃 무슨 색이야", "none"), ("엄마 꽃 사러 가자", "none"),
]
LLM_PROMPT = """Lumi is a robot that hands a rose to guests (the flower skill). Read what a guest said to it (mostly
Korean, any speech level, maybe misheard by speech recognition) and pick exactly one label:
start (give me a flower / rose), release (let go, I hold it now), put_back (put the rose back on the table),
repick (pick it up again, it fell), continue (go on, resume), stop (stop now), none (no command: a remark, a question
about flowers, talk to someone else, a negation). Answer JSON {"intent": label, "confidence": 0.0-1.0}; confidence
below 0.8 when the words could mean something else."""


def _ask_llm(text, running, phase):
    msgs = [{"role": "system", "content": LLM_PROMPT}]
    for said, label in SHOTS:
        msgs += [{"role": "user", "content": said}, {"role": "assistant", "content": json.dumps({"intent": label, "confidence": 0.95})}]
    msgs.append({"role": "user", "content": f"{text}\n(the flower skill {'runs, phase ' + phase if running else 'is not running'})"})
    body = {"model": _model(), "messages": msgs, "stream": False, "think": False, "options": {"temperature": 0},
            "format": {"type": "object", "properties": {"intent": {"type": "string", "enum": list(INTENTS) + ["none"]},
                                                        "confidence": {"type": "number"}}, "required": ["intent", "confidence"]},
            "keep_alive": -1}
    req = urllib.request.Request(OLLAMA, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_S) as r:
        out = json.loads(json.loads(r.read())["message"]["content"])
    return out.get("intent"), float(out.get("confidence") or 0.0)


def _model():
    from assistant import brain
    return brain.MODEL


def llm_read(text, running=False, phase="", ask=None):
    """Layer 3: (intent or None, confidence). Never raises: no answer from the model is no intent."""
    try:
        intent, conf = (ask or _ask_llm)(text, running, phase)
    except Exception:                                    # noqa: BLE001 - the model busy or down: no command
        return None, 0.0
    if intent not in INTENTS or intent == "stop":        # STOP only from layer 1 (lumi.stop_order acts on it)
        return None, conf
    return intent, max(0.0, min(1.0, conf))


def read(text, running=False, phase="", context=False, llm=True, ask=None):
    """The intent of words said to Lumi (see the module docstring). context: the talk is about the flower already
    (Lumi asked about it), so short words like "줘" count. llm=False: layers 1 and 2 only."""
    if is_stop(text):
        return Reading("stop", "stop", 1.0)
    if running and is_pause(text):                       # Lumi.flower_voice pauses before it reads
        return Reading("pause", "pause", 1.0)
    got = bank(text, running, phase)
    if got:
        return Reading(got, "bank", 1.0)
    got = match(text, running or context, phase)
    if got:
        return Reading(got, "match", 0.9)
    t = norm(text)
    if llm and t and (_about_flower(t) or running or context) and not NOT.search(t):
        intent, conf = llm_read(t, running, phase, ask)
        if intent:
            return Reading(intent, "llm", conf)
    return Reading(None, "none", 0.0)


AGAIN_YES = re.compile(r"^\W*(?:(?:네|예|응|어|그래요?|좋아요?)\W*)*(?:주세요|줘|줘요|주십시오|주실래요|다시 ?(?:주세요|줘|줘요)|"
                       r"부탁(?:해요|해|합니다|드려요|드립니다)|네|예|응|좋아요|좋아|그래요|그래|yes|yeah|sure|please|"
                       r"(?:yes,? )?(?:again|please))\W*$", re.I)


def again_yes(text):
    """A yes to the skill's "다시 드릴까요?" ("네", "주세요", "네 다시 주세요"), not a no."""
    return bool(AGAIN_YES.match(text or "")) and not NO_ANSWER.match(text or "")


def yes(text):
    return bool(YES.match(text or "")) and not NO_ANSWER.match(text or "")


def no(text):
    return bool(NO_ANSWER.match(text or ""))
