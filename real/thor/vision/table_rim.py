"""A table found by the front of its top: a thin level slab with nothing right above or below it. A shiny white top gives
the depth camera hardly any points, only its rim does; the level top search then took the wall behind for it (12-29)."""
import numpy as np

COL_MM = 20.0                # the view is cut into columns this wide across the arm's y
NEAR_MM = (350.0, 1250.0)    # the rim is looked for this far in front of the arm base ...
SIDE_MM = 700.0              # ... and at most this far to a side
DEEP_MM = 25.0               # a column's front: its points within this of the nearest one
SLAB_MM = (12.0, 60.0)       # the rim is this tall (30 measured)
OVER_MM = (25.0, 150.0)      # nothing stands this far above the rim's top at its front (a person, a box) ...
UNDER_MM = (30.0, 150.0)     # ... nor this far under its foot (a cupboard, a seat)
COL_POINTS = 5               # a column's front has at least this many points
STRAY = 0.05                 # ... but for this share of its points (stray ones)
LEVEL_MM = 20.0              # neighbouring columns' tops differ less than this
GAP_COLS = 6                 # ... at most this many columns apart (a cup at the edge hides some)
STEP_MM = 45.0               # ... and their fronts less than this (a round table curves away)
WIDE_MM = 160.0              # the rim is at least this wide
IN_MM = 80.0                 # a spot lies this far in from the front there (owner, 12-30: near the edge; it was 150)
THING_MM = 15.0              # what is this far above the top stands on it
FREE_SIDE_MM = 70.0          # a spot keeps this from it sideways, as far as the hand comes in (open it is 50 to each side) ...
FAR_SIDE_MM = 100.0          # ... and of the free spots the one this far from everything, or as far as there is, comes first
SPOT_STEP_MM = 10.0
APART_MM = 150.0             # as far as this from each other the products still to come are spread, when the table has it
HALF_MM = 25.0               # half a product: the next one's middle is this much further from a spot than from the thing on it
MORE = 2                     # a spot leaves room for this many more products, as far as the table has it: three are ordered one
                             # after another (12-31: the first in the middle, the second beside it, no room for the third)
END_MM = 45.0                # ... and this from the rim's ends
EDGE_MM = (50.0, 50.0)       # ... but this near the rim only what is this tall (12-29: the bare edge read 27 mm high)
THING_POINTS = 20            # ... seen with at least this many points (glare at the edge gave 8, a small tray 240, 12-30)
NEAR_BEHIND_MM = 90.0        # ... and this behind the spot; further behind a small thing (a tray of sweets, a plant) is fine
FREE_BEHIND_MM = 270.0       # ... but a wide one keeps this: a laptop's keyboard is too flat to tell, its screen is not
WIDE_THING_MM = 180.0        # a thing this wide may be a laptop's screen (12-30: a tray 10 cm wide made the table "full")
THING_GAP_MM = 30.0          # points nearer than this side by side are one thing


def find(p, band):
    """The nearest rim in the points `p` (N, 3; mm, arm frame) with its top within `band`: {"table" (its top, mm),
    "front" [(x, y) of each column], "things" (N, 2) of what stands on it}; None when there is none."""
    p = p[~np.isnan(p[:, 2])]
    p = p[(np.abs(p[:, 0]) < SIDE_MM) & (p[:, 1] > NEAR_MM[0]) & (p[:, 1] < NEAR_MM[1])]
    low, high = band[0] - SLAB_MM[1], band[1]
    col = np.floor(p[:, 0] / COL_MM).astype(int)
    cols = {}
    for c in np.unique(col):
        q = p[col == c]
        r = q[(q[:, 2] > low) & (q[:, 2] < high)]
        if len(r) < COL_POINTS:
            continue
        y = np.sort(r[:, 1])
        y0s = [y[0]]                                      # each depth where something begins, the nearest first (the
        for v in y:                                       # arm's own cable or a stray point may hang before the rim)
            if v - y0s[-1] > DEEP_MM:
                y0s.append(v)
        for y0 in y0s[:6]:
            f = q[(q[:, 1] >= y0) & (q[:, 1] < y0 + 2 * DEEP_MM)]
            s = f[(f[:, 2] > low) & (f[:, 2] < high)]
            if len(s) < COL_POINTS:
                continue
            top, foot = np.percentile(s[:, 2], (95, 5))
            over = (f[:, 2] > top + OVER_MM[0]) & (f[:, 2] < top + OVER_MM[1])
            under = (f[:, 2] < foot - UNDER_MM[0]) & (f[:, 2] > foot - UNDER_MM[1])
            if SLAB_MM[0] <= top - foot <= SLAB_MM[1] and band[0] <= top <= band[1] and max(over.sum(), under.sum()) < max(2, STRAY * len(s)):
                cols[int(c)] = (float(top), float(np.median(s[:, 1])))
                break
    best = []
    for ref, _ in cols.values():                          # a column at another height (a stray one) is passed over
        run = []
        for c in [c for c in sorted(cols) if abs(cols[c][0] - ref) <= LEVEL_MM / 2] + [None]:
            if c is None or run and (c - run[-1] > GAP_COLS or abs(cols[c][1] - cols[run[-1]][1]) > STEP_MM * (c - run[-1])):
                best = max(best, run, key=len)
                run = []
            run.append(c)
    if not best or (best[-1] - best[0] + 1) * COL_MM < WIDE_MM or len(best) < WIDE_MM / COL_MM / 2:
        return None
    top = float(np.median([cols[c][0] for c in best]))
    front = [((c + 0.5) * COL_MM, cols[c][1]) for c in best]
    on = (p[:, 2] > top + THING_MM) & (p[:, 2] < top + 300.0) & (p[:, 0] > front[0][0] - FREE_SIDE_MM) & \
        (p[:, 0] < front[-1][0] + FREE_SIDE_MM) & (p[:, 1] < min(y for _, y in front) + IN_MM + FREE_BEHIND_MM + 200.0)
    in_by = p[:, 1] - np.interp(p[:, 0], *zip(*front))    # before the rim: the arm's own parts; right at it the glare
    on &= (in_by > -DEEP_MM) & ((in_by > EDGE_MM[0]) | (p[:, 2] > top + EDGE_MM[1]))   # of the edge reads higher
    return {"table": top, "front": front, "things": p[on][:, :2]}


def spots(rim):
    """Free (x, y) on the table IN_MM in from its front, nothing stands where the hand comes in. First the one that leaves
    room for the most products after it (at most MORE), as far apart as the table has it (APART_MM at most); then towards an end, the middle last (a gap
    between two forgives more than one at the rim's end); the last product furthest from everything, near the middle."""
    f, t = rim["front"], rim["things"]
    mid = (f[0][0] + f[-1][0]) / 2
    out = []
    # all along the rim, not only where it was made out: a shiny one has gaps, and a free spot in one was passed over (12-30)
    for x in np.arange(f[0][0] + END_MM, f[-1][0] - END_MM + 0.1, SPOT_STEP_MM):
        y = float(np.interp(x, *zip(*f))) + IN_MM
        aside = np.abs(t[:, 0] - x)
        before = t[:, 1] < y + NEAR_BEHIND_MM
        if (before & (aside < FREE_SIDE_MM)).sum() >= THING_POINTS:
            continue
        behind = (t[:, 1] >= y + NEAR_BEHIND_MM) & (t[:, 1] < y + FREE_BEHIND_MM)
        if (behind & (aside < FAR_SIDE_MM)).sum() >= THING_POINTS and _wide(t[behind][:, 0], x):
            continue
        near = np.sort(aside[before])[THING_POINTS - 1] if before.sum() >= THING_POINTS else np.inf
        out.append((float(near), float(x), float(y)))
    xs, nears = np.array([x for _, x, _ in out]), np.array([n for n, _, _ in out])
    order = []
    for near, x, y in out:
        more, room = _room_after(x, near, xs, nears)
        # all but the last one: away from what stands there, on an empty table the end's side nearest the middle
        side = -near if more and near < np.inf else 0.0
        order.append((-more, -(room if more else min(room, FAR_SIDE_MM)), 0 if not more or _outer(x, room, xs, more) else 1, side, abs(x - mid), x, y))
    return [(x, y) for *_, x, y in sorted(order)]


def _room_after(x, near, xs, nears):
    """(n, mm): how many more products find a free spot of `xs` once one stands at `x` (at most MORE), and the room (mm, at
    most APART_MM) that then is beside every one of them, `near` and `nears` being the room to what stands there already."""
    for n in range(MORE, 0, -1):
        for room in np.arange(APART_MM, FREE_SIDE_MM - 1e-6, -SPOT_STEP_MM):
            if near >= room and _fit(x, room, xs[nears >= room], n) >= n:
                return n, float(room)
    return 0, min(float(near), APART_MM)


def _fit(x, room, xs, n):
    """How many of `n` more products stand at `xs` with `room` between them and the one at `x`."""
    last, got = -np.inf, 0
    for v in xs:                                          # from the left, each as near the one before as may be
        if abs(v - x) >= room + HALF_MM - 1e-6 and v - last >= room + HALF_MM - 1e-6:
            last, got = v, got + 1
            if got == n:
                break
    return got


def _outer(x, room, xs, n):
    """All `n` further products fit on one side of `x`: it is an outer one of them."""
    return max(_fit(x, room, xs[xs > x], n), _fit(x, room, xs[xs < x], n)) >= n


def widest(rims):
    """The last of `rims` (looks from one place) with the longest front any of them made out: the shiny rim's ends come and go."""
    return dict(rims[-1], front=max((r["front"] for r in rims), key=lambda f: f[-1][0] - f[0][0]))


def told(rim):
    """The rim and what stands on it in words, for the log."""
    f, t = rim["front"], rim["things"]
    xs = np.sort(t[:, 0]) if len(t) else np.array([])
    runs = [r for r in np.split(xs, np.flatnonzero(np.diff(xs) > THING_GAP_MM) + 1) if len(r) >= THING_POINTS]
    return (f"the rim from {f[0][0]:.0f} to {f[-1][0]:.0f} mm, on it: "
            + (", ".join(f"{r[0]:.0f} to {r[-1]:.0f}" for r in runs) or "nothing"))


def _wide(xs, x):
    """Something WIDE_THING_MM wide or more among the points `xs` stands within FAR_SIDE_MM of `x`."""
    xs = np.sort(xs)
    for run in np.split(xs, np.flatnonzero(np.diff(xs) > THING_GAP_MM) + 1):
        if len(run) >= THING_POINTS and run[-1] - run[0] >= WIDE_THING_MM and run[0] < x + FAR_SIDE_MM and run[-1] > x - FAR_SIDE_MM:
            return True
    return False
