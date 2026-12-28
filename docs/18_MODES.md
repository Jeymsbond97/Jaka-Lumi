# Lumi's four modes

Four switches (dashboard, the Lumi app, `POST /assistant/modes`): **Greeter**, **Patrol**, **Wave** (`wave_greet`),
**Welcome** (`welcome`). Each works on its own, any mix may be on; `lumi.py` runs while any of them is on and stops
when all four are off (the hand comes down first). Owner's rules of 2026-11-16.

| Mode | What Lumi does |
|---|---|
| **Greeter** | Stays where it is and does everything except going somewhere: greets people who come close, talks, answers, sings, arm moves, "look at me". An order to go somewhere is refused ("switch on Patrol"). |
| **Patrol** | Everything Greeter does, plus drives and whole tasks (go to a point, routes and loops, fetch, missions). |
| **Wave** | Alone: the hand is always up in `wave_start` (also on drives, e.g. a dashboard loop of markers); a new person 0.8 to 6 m on the way: stop, 3 waves, drive on (each person once, until they leave the cameras' view); someone waving 1 to 5 m: turn to them and wave back while they wave; keep alive. Near home on the way to the charger it ignores people. With Greeter or Patrol on too: it only answers people who wave (on a drive it stops, raises the hand, waves, lowers it slowly to look, drives on); no waves at everyone, no keep alive. |
| **Welcome** | Only on the charger (it can't be switched on elsewhere): says hello aloud and waves every time someone comes in through the door it faces (`DOOR`), says goodbye aloud and waves every time someone leaves through it, answers a spoken goodbye aloud, waves without a word at each new person 0.8 to 6 m in the room (each once), waves back at people who wave 1 to 5 m and greets them aloud, keep alive. |

**The hand:** on the charger it rests up in `wave_start`, with or without Welcome, and the next moves start from
there. Wave alone: always up. Greeter or Patrol on (also with Wave): a drive starts by lowering it slowly to `look`,
and the drive and its orders go on from `look`.

**The door** (owner, 2026-12-09): on its charger Lumi faces the glass door. Someone first seen in the doorway or behind
the glass who then stands 0.9 m inside came in: the visit greeting aloud and 3 waves, every time, also for someone
who was in before; a group coming in together gets one shared line ("두 분, ...", "세 분, ...", "여러분, ..."). The
visit greeting is a hello, thanks for the visit, who Lumi is and a wish, for example "안녕하세요. 쿳션에 방문해 주셔서
감사합니다. 저는 스마트 어시스턴트 로봇, 루미입니다. 편안하고 좋은 시간 보내세요.", one of hundreds
(`tasks/greetings.py`). The app's WAVE and HELLO buttons say the same greeting. Staff Lumi recognises get a short line
instead. People walking past inside or seen outside through the glass get none, and people behind
the glass are not waved at as new people. The door's place is measured from the charger: measure it again when the
charger or the way Lumi stands on it changes. On the charger the waist rests 29 deg to the right, toward the door, with the
head straight on the body (`DOOR_REST_DEG`, owner 2026-12-28), with the assistant on or off; every drive turns it back to
the front first. To people there it turns between 45 deg right (`WAIST_RIGHT_DEG`) and 30 deg left
(`WAIST_LEFT_DEG`) of the front, the head covers the rest, and about 2 s after the last wave (`HOME_HOLD_S`) it goes back
to the 29 deg.

**Leaving** (owner, 2026-12-09): someone who was 0.9 m inside and reaches the door line (0.1 m, `DOOR_LEAVE_M`) within
the door is leaving, whether they look back or not: a short goodbye aloud at once ("Goodbye, see you again!" /
"안녕히 가세요, 또 오세요!", one of ten, English or Korean at random) and 3 waves, every time. Someone the cameras lose
in the doorway within 4 s of being that far inside left too (the door hides them). Someone who walks to the door and
stands there inside, or turns back, gets none; someone who comes in and turns round to leave gets the hello and the
goodbye. A goodbye said aloud near Lumi ("Bye!", "See you tomorrow", "안녕히 계세요", "수고하세요", "먼저 가보겠습니다";
a short sentence, no wake word) is answered with a goodbye in the language it was said in, when Lumi sees someone.
One goodbye per 6 s: a group leaving together, and someone who says goodbye and then walks out, get one.

**Talk:** with only Wave and/or Welcome on, Lumi does not talk, take wake words or orders; it only waves. But
Welcome on the charger says its hello and goodbye at the door, answers a spoken goodbye and greets someone who waves
aloud (its long-wave jokes only with Greeter or Patrol on). With Greeter
or Patrol on too, it greets, talks and does orders; a conversation comes first and the waving waits. Called while
driving (Greeter or Patrol), it stops, talks, and drives on to the same place after the conversation.

**Blocked way:** Lumi says so aloud (also with only Wave on) and tries the same place again until the way is free (a
loop, or a Wave trip; a single trip by voice waits for "try again" / "go around it").

**Keep alive** (part of Wave alone and Welcome; off since 2026-12-09, `KEEP_ALIVE` in `tasks/wave_greet.py`, so Lumi
waves only at people it sees). When on: any wave starts a 30 s count. 30 s without a wave: on the
way, Lumi stops, turns toward the nearest person it sees at any distance (else straight ahead), waves 3 times and
drives on; at home it does that every 15 s until someone comes into range or waves.

**Safety:** the arm waves only with the base stopped (it waits for the base to stand), with nobody within 0.8 m
(`IDLE_CLEAR_M`), not while holding something, not in a conversation or task; a new drive waits for the swings to end.
STOP stops everything and switches Wave and Welcome off. Any other stop of the greeting's arm clears by itself: a
person too close, the controller's own safety stop (someone touched the arm and its servos went off) or a move that
stopped short. Once nobody has been within 0.8 m for 10 s the arm waves again; servos the controller switched off are
switched back on (never the power), at most 3 times in 10 minutes, after that Wave and Welcome must be switched off
and on. Collision limits in Cobo π are still the defaults: test with
someone at STOP.

Values: `tasks/wave_greet.py` and `assistant/lumi.py`, listed in [TUNING.md](TUNING.md). The same text is in the Lumi
app repository, `docs/LUMI_MODES.md`.
