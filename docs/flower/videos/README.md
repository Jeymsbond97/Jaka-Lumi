# Flower hand-over: simulation videos

Lumi picks up an artificial rose that lies on a round table, turns it head up and holds it out to a person. Each
video is one continuous, uncut run in one simulator, shown in real time (no speed-up, no cuts).

| File | Simulator | Length |
|---|---|---|
| `lumi_flower_mujoco.mp4` | MuJoCo 4.0, MuJoCo's own renderer | 2 min 55 s |
| `lumi_flower_isaac.mp4` | Isaac Lab with Newton (MuJoCo-Warp solver), Newton GL viewer | 2 min 54 s |
| `lumi_flower_isaac_vs_mujoco.mp4` | both, side by side | 2 min 55 s |

1080p, 30 frames per second, H.264. The captions name the beats; they are placed from the run's own event log.

## The story

1. Look: the arm goes to its high look pose and pauses while the wrist camera finds the rose.
2. Pick: the arm swings to the align pose with the wrist turned to the stalk, approaches it and descends slowly
   onto the stalk on the table, closes the gripper and lifts slowly.
3. While it lifts slowly, the grip loosens and the rose drops back onto the table (injected). Lumi opens the
   gripper, looks again from where the arm is, plans again and picks the rose up again.
4. The grip loosens a second time during the raise (injected). Lumi picks it up a third time.
5. Lumi swings the rose head up and holds it out toward the person, steady.
6. The person takes it, says thanks (the gripper opens), and lays the rose back on the table.
7. Lumi goes back to its look pose, looks, picks the rose up again and offers it again; the person keeps it.

## Where the motion comes from

The arm is moved by Lumi's own flower skill: the same planner the real robot runs (`manipulation/flower.py`),
called offline, with the robot's own kinematics for every pose and inverse kinematics answer
(`sim/flower/skill_story.py`). Nothing in the arm's path is keyframed and no learned policy is used.

| Part | Source |
|---|---|
| The look pose, the grasp plan (align, hover, grasp, lift, raise), the wrist turn, the jaw orientation on the stalk | The skill's planner (`choose_grasp`), from where the rose lies in the simulator |
| Speeds | The real controller's: joint moves at 60 deg/s (85 % while holding the rose) with trapezoidal acceleration; straight-line moves at 120 mm/s in the air, 60 mm/s with the rose, 25 mm/s for the approach, 8 mm/s for the descent and the first lift |
| Pauses | The real run's: the camera's look (5 s), the align and gap checks, the gripper settle (0.5 s), the hold checks |
| What happens after a drop | The skill's own reaction: open, look again from where the arm is, plan again, pick again |
| The offer | The skill's offer toward a person (`person_offer_tips`, checked by `_offer`), computed from the person's chest position as the torso camera would give it |
| The two slips | Injected. During the slow first lift (first pick) and during the raise (second pick), the gripper is opened half way; the rose then falls under physics. No push is added |
| The person | Scripted and drawn only; the figure collides with nothing. While the person holds the rose, the rose follows the hand by velocity; when it is laid down it is released a few centimetres over the table and falls under physics |
| Where the rose lies at the start | Where the rose lay in a real run (from the robot's log) |

The rose itself is a free rigid body in both simulators: it is picked, carried and dropped by the physics of the
gripper's fingers on the stalk. Each video is the first run of its setup; the story is deterministic.

## The model

- The arm, its mount on the torso and the joint signs match the robot's kinematics: the simulated flange matches the
  controller's forward kinematics to 0.0 mm for the look pose and random joint sets.
- The jaws close across the stalk at the real gripper's angle on the flange (45 deg), with the real finger tip
  offset, so the wrist turns as on the robot.
- The joints follow their path with stiff position servos (they track within 0.05 deg), so the arm holds still at
  the offer.
- The gripper is the Zimmer GEP2006IO with the printed fingers, 40 N per jaw.
- The rose's looks (petals, sepals, leaves) are visual only; it collides with a simple stalk and bloom.

## Differences from the real robot

- The table is a round pedestal table; the real one is a different table. Its height matches the real one.
- Lumi does not turn its waist toward the person; the real robot does before offering. The offer is computed for a
  person standing at Lumi's front right.
- The person and the rose's looks are simple shapes; the slips are injected, not caused by a real loss of grip.
- Isaac's viewer draws the scene with simpler light and shadows than MuJoCo's renderer; the drawn person, petals,
  table pedestal and walls are overlaid shapes in both.
- In Isaac, the arm's path is planned again from where Isaac puts the rose, so after the drops the two videos can
  differ slightly in timing and in where the rose lands.
