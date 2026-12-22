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
task. `GET /shop/state` gives `{"product", "step", "state", "reason", "since"}`; state is running, stopped, failed,
done or idle, and reason is the spoken reason of a failure.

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
looked for, and where it was seen is logged.

## Coming close and room for the fingers

From the store marker the products are out of the arm's reach (about 30 cm too far). After the product is found the
arm goes to its drive pose and the base steps closer with fetch's approach (`fetch._go_to`: a turn and a short
straight drive checked against the map, navigation round when the way is blocked) until the product is within 60 mm
of the pick zone. After every step the product is found again: the torso camera's thing where it was on the map, else
a new look with both cameras. Before the pick, the free room on both sides of it along the shelf is measured; with
picking on, a neighbour nearer than 20 mm to either side stops the order (the fingers would touch it). The taught lip
is found again by its height only, since the base stands elsewhere at every look.

## Picking

Picking is off (`data/shop.json` `"pick": false`): the order goes on to the counter with an empty hand. The shop
fingers' sizes are in `vision/products.py` `FINGERS` (inner gap 59 mm open, 46 mm closed, 20 mm thick, 20 mm tall,
about 155 mm long); the can and the soymilk are both 50 mm wide (`TRUE_WIDTH_MM`). `FINGER_ROOM_MM` (30 mm) must be
free on each side of the product, else the order stops; `LIFT_CLEAR_MM` (60 mm) is how far a grasped product goes up
before it comes back out over the 50 mm lip; the fingers' lower edge passes 10 mm over the lip (`GRASP_ABOVE_LIP_MM`
is the fingers' middle).

## Hand camera tilt

The hand camera was raised on its mount for the shop (about 20 deg): `python vision/products.py handfix` measures the
tilt with the arm at `shop_look`, from the torso camera's products (their true places) and their blobs in the hand
picture, and keeps it in `data/shop_hand_fix.json`; every hand picture of the shop is read with it.
`data/wrist_cam_calib.json` is not changed. The gripper's fingers are taken out of each hand picture
(`finger_mask`), and a thing counts only when it comes down to the lip's line (a frame post beside a product does not).
Once the base has stepped closer (lip nearer than `HAND_LOOK_MIN_FRONT_MM`, 700 mm) the arm does not go to
`shop_look` again: the torso camera finds the product.

## Arm poses on the way

Empty, the arm drives in fetch's `look` (high, over the base): from home to the store marker, while the base steps
closer to the shelf, to the counter, and after the product is put down (home or the next order). At the store marker
it goes to `shop_look` only for the hand camera's look and back to `look` before the base moves: held forward, the
fingers would reach the lip while the base steps about 30 cm closer. With picking on, the held product drives to the
counter in `shop_look` (`CARRY_POSE`).
