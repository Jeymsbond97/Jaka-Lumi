# 19. Shop orders

The app's kiosk (Lumi app, Kiosk tab) sells the products on one shelf. A customer taps a product; Lumi drives to the
shelf, finds the product with the torso camera and brings it to the counter. The kiosk shows each step from the
robot's own state.

## Parts

| File | Job |
|---|---|
| `vision/products.py` | Finds the things standing on the shelf by depth, measures them and tells the taught products apart |
| `tasks/shop.py` | Runs an order in the fetch runner and reports it as the kiosk shows it |
| `api/server.py` | `POST /shop/order`, `GET /shop/state`, `GET /shop/products` |
| `assistant/lumi.py` | Runs an order (dashboard command `shop`) while Greeter or Patrol is on |
| `data/shop_products.json` | The taught products and the shelf they were taught at |
| `data/shop.json` | Marker names and whether the order picks the product (optional; defaults below) |

## How a product is found

The products are not detector classes, so depth finds them. The shelf board is the biggest level surface in view
(points whose surface leans less than 12°). Every point 12–320 mm above it and in front of its far edge belongs to a
thing on the shelf; the points are grouped on a top-down grid of 6 mm cells. Each group 15–160 mm wide is a thing:

- **width**: across the line of sight, on the middle band of its height;
- **height**: its top above the board;
- **shape**: round when its front bends back at the edges (a parabola fitted across it), flat otherwise;
- **place**: the centre of a round thing (its front pushed back by the radius), the front of a flat one;
- **colours**: a hue × saturation × brightness histogram of its pixels (dark ones left out).

A thing must be seen in 4 of 6 depth frames at the same place. A product is the thing most like it: colour distance
(Bhattacharyya) + 2 × size difference + 0.3 × (distance from its taught place / 300 mm) + 0.15 when the shape
differs. A thing more than 0.45 apart in colour or 25 % in size is never that product, and each thing counts only for
the product it is most like, so a missing product is "not on the shelf", never another one in its place.

## Teaching

With Lumi at the shelf marker, at the lift the orders will use:

1. `python vision/products.py look` numbers the things left to right and writes `logs/shop_look.jpg`.
2. `python vision/products.py teach 1=vitaCan 2=soymilk 3=vitaBottle` keeps them by name with the shelf and lift.
3. `python vision/products.py find vitaCan` checks one (picture `logs/shop_find.jpg`).

Only the camera is read; nothing moves. Products not named keep what they had.

## An order

| Kiosk step | Fetch state step | What Lumi does |
|---|---|---|
| 0 Received | `shop: order received` | Takes the order |
| 1 To the shelf | `shop: driving to the shelf`, `shop: finding the product` | Arm to its drive pose, drives to the `shelf` marker, lift to the taught lift, finds the product |
| 2 Picked | `shop: picking it up` | Picks it (only with `"pick": true`) |
| 3 Bringing | `shop: driving to the counter` | Lift down, drives to the `counter` marker |
| 4 Delivered | status `done` | |

An order needs Patrol on (it drives), the product taught and both markers on the map; it does not start while
another task runs or the hand holds something. It runs in the fetch runner: STOP and pause end or hold it like any
task. `GET /shop/state` gives `{"product", "step", "state", "reason", "since"}`; state is running, paused, stopped,
failed, done or idle, and reason is the spoken reason of a failure. The kiosk pauses (`POST /tasks/pause`), goes on
(`POST /tasks/resume`) and stops (`POST /tasks/stop`) a running order: a pause holds the order where it is (an arm
move already started finishes first, a turn or drive goes on from where it stopped).

## Settings (`data/shop.json`)

| Key | Default | Meaning |
|---|---|---|
| `shelf` | `shelf` | Marker in front of the shelf |
| `counter` | `counter` | Marker where the product is handed over |
| `pick` | `false` | Pick the product. Off, the order finds it and drives on to the counter with an empty hand |

## The shelf's lip and the hand camera

The shop shelf has a board about 5 cm tall along its front that hides the products' lower part, and the torso
camera, about level with it, never sees the shelf board. `vision/products.py` then stands the products on the lip:
the wide, unbroken, 25 to 120 mm tall front within the arm's reach with the most product sized things behind it.
Above it only what is at most 200 mm tall counts (the mirror and the shelf posts go on higher), and points on a depth
edge are left out (they fill the 2 to 3 cm between two products). Heights are the visible part above the lip; the hand
grasps 10 mm above the lip's top.

The brown glass bottle gives the depth camera no depth. The hand camera (`vision/wrist_cam.py`) sees it: when the
arm stands at the app pose `shop_look` (the camera level with the products, about 30 cm in front, saved from the
app's Arm screen), `look` numbers the things the hand camera sees, placed on the products' front plane 25 mm behind
the lip, and `teach` keeps each product's hand look as well. At an order, with `shop_look` saved and the product's
hand look taught, the arm goes to `shop_look` after the torso camera found the lip, the hand camera finds the
product, and the arm goes back to its drive pose before the lift moves. The picture is `logs/shop_hand.jpg`.

The hand camera tells which product a thing is (its colours); the torso camera's depth tells where it stands and how
big it is. Each thing the hand camera sees is paired with the torso camera's thing whose front falls in its columns
of the hand picture, so a product pushed further in (which the hand camera sees smaller) still keeps its true size,
shape and place. A product the torso camera gets no depth from (the brown bottle) is placed by the hand camera alone,
20 to 35 mm less exactly. The whole tray (about 40 cm) is looked at; things beside the lip's ends are the shelf's
posts. The shelf marker is `store` (data/shop.json).

    # the robot at the shelf marker, the arm at shop_look (from the app)
    python vision/products.py look
    python vision/products.py teach 1=vitaCan 2=soymilk 3=vitaBottle
    python vision/products.py find vitaBottle

## At the counter

The counter marker (`table` in data/shop.json) only brings Lumi near the table: the table itself is found by the
cameras every time (`fetch.far_table`), so it may have been moved a little or its height changed. Holding the product,
fetch's put down takes over: the base steps closer or turns until a free spot of the table is in reach, and the
product goes down at the height just seen, away from what stands on the table. With picking off the table is only
looked for, and where it was seen is logged. The head faces ahead before the table is looked for, and up to
`TABLE_TRIES` (3) looks prefer the torso camera's table: a head turned aside once found another table.

## Coming close and room for the fingers

Standing for the product (`_stand_for`, with picking on and a grasp taught): at the store marker the torso camera
finds the product wherever it stands on the shelf, and the base drives to where the product comes to the arm's
sweet spot (`sweet_spot`: the taught grasp point `SWEET_SIDE_MM` 100 mm to the arm's right and `SWEET_DEPTH_MM`
50 mm further in, where every joint keeps room), `STAND_BACK_M` back from it: straight back first when the goal is
near and to a side (the turns stay small near the shelf), a turn, a straight drive and the last turn. Every step is
planned again from where the base really is, so a drive cut short by an obstacle does not push the rest at the
shelf. The torso camera then looks again, at most `STAND_TRIES` (3) times.

From the store marker the products are out of the arm's reach (about 30 cm too far). After the product is found the
arm goes to its drive pose and the base steps closer with fetch's approach (`fetch._go_to`: a turn and a short
straight drive checked against the map, navigation round when the way is blocked) until the product is within 60 mm
of the pick zone. The step chosen is the one that brings the product nearest the sweet spot, not just
into reach. When the hand camera finds nothing it looks once more before the earlier place is used. After every step the product is found again: the torso camera's thing where it was on the map, else
a new look with both cameras. Before the pick, the free room on both sides of it along the shelf is measured; with
picking on, a neighbour nearer than `FINGER_ROOM_MM` (27 mm) to either side stops the order (the fingers would touch it). The taught lip
is found again by its height only, since the base stands elsewhere at every look.

## Picking

With `"pick": true` in `data/shop.json` the hand takes the product (`tasks/shop_pick.py`); with `false` the order
goes on to the counter with an empty hand. The shop fingers' sizes are in `vision/products.py` `FINGERS` (inner gap
66 mm open, 0 closed, 17 mm thick, 30 mm tall, 74 mm long, tips 245 mm from the flange, measured 2026-12-28); the can and the soymilk are both 50 mm wide
(`TRUE_WIDTH_MM`), so the open fingers have 8 mm on each side. `FINGER_ROOM_MM` (27 mm) must be free on each
side of the product, else the order stops.

The grasp is taught once by the owner's hand:

    python tasks/shop_pick.py mark soymilk    # the torso camera finds it (the arm out of its view)
    # the owner puts the open hand around it, fingers level, their lower edge 10 mm over the lip
    python tasks/shop_pick.py teach           # the flange pose around its grasp point is kept
    python tasks/shop_pick.py bias            # the arm goes straight back; the hand camera's middle is kept

Every pick puts the hand the same way around the product where the cameras find it, turned about the vertical with
the shelf:

The base's own drive stops within its goal tolerance (24 cm short once), so the order then drives straight onto the
store marker (`_onto_marker`). At the store marker the hand is up. When the lip stands more than `ALIGN_DEG` from its direction at teaching
time, the base first turns on the spot to bring it there (`shop_look` looks where the shelf stood then). Then the hand comes down slowly to `shop_look` once, its whole way checked against the
lip (the fingertips and the grasp point `SHELF_FRONT_MM` in front of it or `SHELF_OVER_MM` over it, and at
`shop_look` the tips at most `TIPS_OVER_LIP_MM` past it); too near, the base backs 5 cm first with the hand still
up. When the product is out of reach from there, the base comes straight in with the arm down, just far enough
(`_close_in`), and the hand camera looks again. Only when no straight step brings it into reach does the hand go up,
the base bring the product to `_pick_goal` (the lip 600 mm out, the product a little to the arm's right: a level
hand reaches a narrow band) and the hand come down for a new look.

1. From `shop_look` one joint move to before the product, checked against the lip like the way down: the fingertips `OUT_CLEAR_MM` (50 mm) in front of the
   lip, at the grasp height (the fingers' middle `GRASP_ABOVE_LIP_MM` over the lip). The tips are taken
   `TIP_BEYOND_GRASP_MM` (60 mm, an estimate until measured) past the grasp point: the owner held the product in
   the fingers' middle.
2. The hand camera centres it: the product's column against where the grasp point is seen, up to 3 small moves
   sideways, until it is within 2 mm (at most `CENTRE_MAX_MM` 40 mm, `CENTRE_SEEN_MAX_MM` 100 mm when the column's
   colours were checked). The column is the part whose colours match the ordered product and not the others (the
   pale grey wall and the shelf posts are left out), so the hand never centres on a neighbour. A failed centring
   saves `logs/shop_centre.jpg`.
3. Straight in at 20 mm/s, close.
4. Straight up `LIFT_CLEAR_MM` (60 mm), over the 50 mm lip.
5. Straight back, without turning, rising or moving sideways, until the fingertips are 50 mm in front of the lip
   (`out_mm`). Products stand in rows 3-4 deep: every next one stands further in and the hand comes back further.
6. The base backs slowly (5 cm/s, straight, no turn) to where it stood at the store marker, the hand still low in
   front of the shelf (owner 12-23).
7. One slow joint move to `shop_carry`. The torso camera then checks that the product left the shelf: the new
   gripper tells nothing about its fingers (`robot/gripper.py` `FITTED` false). Only a thing at the grasp point
   counts as still there (`still_there`: within `SAME_MM` sideways and its front before the grasp point), so the next
   carton of the row is not taken for a missed pick; a miss never opens the hand.

Every move is checked before the first one starts (reach, joint jumps, the head, and with the product held its lean,
at most 25 degrees: the cup checks of `arm_route` use a cup's axis). A refusal before the hand goes in brings the arm
back to `shop_look`; once the hand is in, the arm stays where it stopped.

At the counter the base brings the table spot to `PLACE_GOAL_MM` (-100, 540): a level hand reaches a table this low
only near the arm, facing the taught way. The hand comes over the spot, goes straight down until the product's
bottom is 3 mm over the table, opens, backs off, goes up 50 mm and then by `look` to `wave_start`.

    python tasks/shop_pick.py reach -213      # where a level hand holds a product at that grasp height

## Hand camera tilt

The hand camera was raised on its mount for the shop (about 20 deg): `python vision/products.py handfix` measures the
tilt with the arm at `shop_look`, from the torso camera's products (their true places) and their blobs in the hand
picture, and keeps it in `data/shop_hand_fix.json`; every hand picture of the shop is read with it.
`data/wrist_cam_calib.json` is not changed. The gripper's fingers are taken out of each hand picture
(`finger_mask`), and a thing counts only when it comes down to the lip's line (a frame post beside a product does not).
Once the base has stepped closer (lip nearer than `HAND_LOOK_MIN_FRONT_MM`, 700 mm) the arm does not go to
`shop_look` again: the torso camera finds the product.

## Arm poses on the way

Empty, the arm drives with the hand up (`wave_start`): from home to the store marker, while the base steps closer
to the shelf, and after the product is put down (home or the next order). At the store marker it goes to
`shop_look` for the hand camera's look and back up before the base moves. Holding the product it drives in
`shop_carry`, the owner's pose: `look` with the wrist turned, where the product stands upright (in `look` it would
lie on its side). An order refuses to drive with the product held and the arm anywhere else. A drive from the app
with the arm in `shop_carry` keeps it there. By the shelf the arm never goes down to `rest` or `ready`:
up from `shop_look` it goes `shop_carry` -> `look` -> `wave` -> `wave_start` (`arm_route.SAVED_OUT`, `SAVED_VIA`), and
down the same way back, `look` -> `shop_carry` -> `shop_look` (`SAVED_IN`).
