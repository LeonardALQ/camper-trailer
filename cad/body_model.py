"""Body solids for the 3D model (BODY.md): floor, walls with their openings cut, the fixed roof, the roof-to-wall joiner,
the entry door, windows, vents and the mud flaps. Every solid is an envelope at planning level, placed in the project
datum DIM-01. Revision C: the home trailer's fixed roof 2,000 mm inside, the wet room door in the rear wall and four windows."""
from __future__ import annotations

import math

from build123d import Compound, Pos, Rot, Vector, fillet

from .body import Body
from .model.prims import box, rgba
from .model.products import Frame

GLASS, PANEL, RING = ("#5dade2", 0.45), ("#d6dbdf", 0.35), ("#7f8c8d", 1.0)


def _cut(shape, holes):
    for h in holes:
        shape = shape - h
    return shape


def _iid(lay, item, pick) -> str:
    """The instance id of the layout item `item` that `pick` chooses, so each body solid is named by its own mass line."""
    blocks = [b for b in lay.blocks if b.id == item]
    chosen = [b for b in blocks if pick(b)] if len(blocks) > 1 else blocks
    return chosen[0].iid if chosen else item


def _at(b, axis: int) -> float:
    return b.cog[axis] if b.cog else 0.0


def body_solids(lay) -> list[tuple[str, object, tuple[str, float]]]:
    """(label, shape, (colour, alpha)) for every body solid. A label starts with the solid's line in the mass schedule."""
    V = lay.V
    b = Body(lay, None)
    x0, x1, hw, wt, fz, H = V["body_x0"], V["body_x1"], V["half_bw"], V["wall_t"], V["floor_z"], V["interior_h"]
    L = V["body_length"]
    ops = b.openings()
    out = []

    def side_hole(o, y0, depth):
        return box(x0 + o["u0"], y0 - 1, fz + o["z0"], o["w"], depth + 2, o["h"])

    def end_hole(o, x, depth):
        return box(x - 1, o["u0"], fz + o["z0"], depth + 2, o["w"], o["h"])

    def filler(o):
        glass = "Window" in o["name"]
        door = o.get("from") in ("BD-07", "BD-15")
        col = GLASS if glass else ("#b2bec3", 0.5 if door else 0.6)
        name = o["name"].split(",")[0]
        state = "open" if V.get("step_state", 0) else "closed"
        label = f"{o['from']} {name}, {state}" if door else f"{o.get('line') or o['id']} {name}"
        return glass, col, label

    def fitted(o, hole, front, plain):
        """A window or a door as its product in its cut-out (`hole`, through the wall, `front` its outward normal),
        anything else as the plain filler. At camp (step_state 1) the doors stand open over their steps."""
        glass, col, label = filler(o)
        if glass:
            return label, _window(Frame(hole, front), label), col
        if o.get("from") in ("BD-07", "BD-15"):
            fr = Frame(hole, front)
            deg = V.get("step_state", 0) * (V["entry_door_open_deg"] if o["from"] == "BD-07" else _rear_stay())
            return label, _door(fr, label, _hinge_u(fr, hole, DOOR_HINGES[o["from"]]), deg, _tray_w0(lay, hole)), col
        if "service door" in o["name"]:
            return label, _service_door(Frame(hole, front), label), col
        return label, plain, col

    out.append(("BD-01 Floor, 30 mm woven roving and H80", box(x0, -hw, V["floor_underside_z"], L, 2 * hw, V["floor_t"]), ("#8c8c8c", 0.7)))
    for wall, y0 in (("kerb", -hw), ("road", hw - wt)):
        holes = [side_hole(o, y0, wt) for o in ops if o["wall"] == wall]
        iid = _iid(lay, "BD-03", lambda b, w=wall: (_at(b, 1) < 0) == (w == "kerb"))
        out.append((f"{iid} {wall.capitalize()}-side wall, 35 mm GRP and XPS", _cut(box(x0, y0, fz, L, wt, H), holes), PANEL))
        for o in ops:
            if o["wall"] != wall:
                continue
            hole = (x0 + o["u0"], y0, fz + o["z0"], x0 + o["u0"] + o["w"], y0 + wt, fz + o["z0"] + o["h"])
            out.append(fitted(o, hole, "-y" if wall == "kerb" else "+y", box(x0 + o["u0"], y0, fz + o["z0"], o["w"], wt, o["h"])))
    for wall, x in (("front", x0), ("rear", x1 - wt)):
        holes = [end_hole(o, x, wt) for o in ops if o["wall"] == wall]
        iid = _iid(lay, "BD-04", lambda b, w=wall: (_at(b, 0) < x0 + L / 2) == (w == "front"))
        out.append((f"{iid} {wall.capitalize()} wall, 35 mm GRP and XPS", _cut(box(x, -hw + wt, fz, wt, 2 * (hw - wt), H), holes), PANEL))
        for o in ops:
            if o["wall"] != wall:
                continue
            hole = (x, o["u0"], fz + o["z0"], x + wt, o["u0"] + o["w"], fz + o["z0"] + o["h"])
            out.append(fitted(o, hole, "-x" if wall == "front" else "+x", box(x, o["u0"], fz + o["z0"], wt, o["w"], o["h"])))
    # the roof-to-wall joiner round the top of the walls, and the fixed roof on it
    zc = V["ceiling_z"]
    rw, rh = 50, 30
    ring = box(x0, -hw, zc - rh, L, 2 * hw, rh) - box(x0 + rw, -hw + rw, zc - rh - 1, L - 2 * rw, 2 * hw - 2 * rw, rh + 2)
    out.append(("BD-08 Roof-to-wall joiner, bonded", ring, RING))
    out.append(("BD-02 Fixed roof, 40 mm GRP and XPS", box(x0, -hw, zc, L, 2 * hw, V["roof_t"]), ("#f0f3f4", 0.6)))
    # mud flaps behind the rear tyres (BD-10), each on its galvanised hanger from the XT rear shock outrigger
    xf = V["axle_x"] + V["rear_hub_dx"] + V["tyre_d"] / 2 + 60
    for s in (1, -1):
        iid = _iid(lay, "BD-10", lambda b, s=s: (_at(b, 1) > 0) == (s > 0))
        side = "road" if s > 0 else "kerb"
        out.append((f"{iid} Mud flap, {side} side, 610 x 455 rubber", _mud_flap(lay, xf, s), ("#1c2833", 1.0)))
    return out


def _hinge_u(fr, hole, axis: str) -> float:
    """The door's hinge edge in its frame, 0 or W: the cut-out's edge at the least X or the least Y."""
    mid = ((hole[0] + hole[3]) / 2, (hole[1] + hole[4]) / 2)
    edge = (hole[0], mid[1]) if axis == "x" else (mid[0], hole[1])
    return 0.0 if fr.uv(*edge)[0] < fr.W / 2 else fr.W


def _rear_stay() -> float:
    """The rear door's stay angle (data/services.yaml), where it stands open at camp."""
    import yaml
    from .partsdb import DATA
    return float(yaml.safe_load((DATA / "services.yaml").read_text())["lamps"]["rear_door_stay_deg"])


def _tray_w0(lay, hole) -> float:
    """Where the inner trim ring's sides start above the floor: over the wet room tray's upstands where the tray meets
    the door's wall, else at the floor."""
    t = next((b.box for b in lay.blocks if b.id == "WR-01" and b.box), None)
    if t is None:
        return 0.0
    near = t[0] - 1 <= hole[3] and hole[0] <= t[3] + 1 and t[1] - 1 <= hole[4] and hole[1] <= t[4] + 1
    return t[5] - lay.V["floor_z"] + 10 if near else 0.0


def _mud_flap(lay, xf, s):
    """The 610 x 455 x 6 mm flap behind a rear tyre, its inboard top corner cut clear of the rail, the raiser and the
    grey tank's guard under the rails, hung from a flat bar off the XT rear shock outrigger's back face (BD-10, CT-003)."""
    V = lay.V
    yc = s * V["hub_y"]
    flap = box(xf - 3, yc - 305, 300, 6, 610, 455)
    clear = V["rail_outer_w"] / 2 + 3                      # 3 mm outboard of the rail's and the raiser's outer face
    inboard = clear - 600 if s > 0 else -clear
    guard = next((g.box for g in lay.blocks if g.id == "UF-09" and g.box), None)
    cut_z = min(V["rail_underside_z"], guard[2] if guard and guard[0] <= xf <= guard[3] else V["rail_underside_z"]) - 5
    flap = flap - box(xf - 4, inboard, cut_z, 8, 600, 300 + 455 - cut_z + 5)
    tips = [b.extra["member"].box() for b in lay.blocks if b.extra.get("role") == "outrigger" and "member" in b.extra]
    ox1, oz0 = next((t[3], t[2]) for t in tips if 0 < xf - t[3] < 100 and (t[1] + t[4] > 0) == (s > 0))
    y0, y1 = (clear + 5, yc + 275) if s > 0 else (yc - 275, -clear - 5)
    return _pieces("mud flap", [("rubber flap", flap, "#1c2833", 1.0),
                                ("hanger bar", box(ox1, y0, 755, xf + 3 - ox1, y1 - y0, 6), "#a6acaf", 1.0),
                                ("hanger plate on the outrigger", box(ox1, y0, 755, 6, y1 - y0, oz0 + 60 - 755), "#a6acaf", 1.0)])


def _pieces(label, parts):
    kids = []
    for name, shp, col, a in parts:
        shp.label, shp.color = name, rgba(col, a)
        kids.append(shp)
    return Compound(label=label, children=kids)


def _window(fr, label):
    """A Dometic S4 top-hinged window in its cut-out: the black outer frame 21 mm proud of the skin, the frame through
    the cut-out, the double acrylic pane, and the white inner frame with the blind and fly screen cassette at its top."""
    W, D, H = fr.W, fr.D, fr.H
    e = 22.0
    return _pieces(label, [
        ("outer frame", fr.box(-25, -21, -25, W + 50, 21, H + 50) - fr.box(e, -22, e, W - 2 * e, 23, H - 2 * e), "#1c2833", 1.0),
        ("frame in the cut-out", fr.box(0, 0, 0, W, D, H) - fr.box(e, -1, e, W - 2 * e, D + 2, H - 2 * e), "#2c3e50", 1.0),
        ("double acrylic pane", fr.box(e, D / 2 - 5, e, W - 2 * e, 10, H - 2 * e), "#5d6d7e", 0.55),
        ("inner frame", fr.box(-15, D, -15, W + 30, 10, H + 30) - fr.box(e, D - 1, e, W - 2 * e, 12, H - 2 * e), "#f4f6f6", 1.0),
        ("blind and fly screen cassette", fr.box(e, D, H - e - 40, W - 2 * e, 10, 40), "#f4f6f6", 1.0)])


def _service_door(fr, label):
    """The Thetford 2680584 service door for the cassette: its white frame 8 mm proud of the skin, the door in it, and
    the lock (Thetford)."""
    W, D, H = fr.W, fr.D, fr.H
    return _pieces(label, [
        ("frame", fr.box(-15, -8, -15, W + 30, 8, H + 30) - fr.box(15, -9, 15, W - 30, 10, H - 30), "#f4f6f6", 1.0),
        ("frame in the cut-out", fr.box(0, 0, 0, W, D, H) - fr.box(15, -1, 15, W - 30, D + 2, H - 30), "#e5e8e8", 1.0),
        ("door", fr.box(16, -6, 16, W - 32, 10, H - 32), "#fdfefe", 1.0),
        ("lock", fr.cyl_v(W - 50, H / 2, 14, -8, -6), "#566573", 1.0)])


# An Aussie Traveller DC door through a 35 mm wall, v from the outer skin inward (the listing gives the 1,750 x 622
# door, the 90 mm top corners and walls of 25 to 40 mm, the rest is est.): the frame's outer flange 5 mm proud and
# 30 mm wide, its jamb 22 mm through the wall, the composite leaf 20 mm, the leaf's inner window frame with the
# blind, and the security screen door flush with the inner skin.
JAMB, FLANGE, RADIUS = 22.0, 30.0, 90.0
LEAF_V, BLIND_V, SCREEN_V = (-3.0, 17.0), (17.0, 23.0), (23.0, 35.0)
WINDOW = (0.50, 175.0, 100.0, 60.0)    # the window's sill as a share of the door's height, its head below the top, its
#                                        side margins and its corner radius, in mm (est.)
DOOR_HINGES = {"BD-07": "x", "BD-15": "y"}   # the hinge edge: the front edge (least X), the kerb edge (least Y)
KNUCKLE_V = -5.0       # the hinges' knuckles, on the outer flange's face
WHITE, BLACK, FRAME_C, BLIND_C, TINT = "#f4f6f6", "#1c2833", "#d5d8dc", "#7f8c8d", "#34495e"
MOVING = ("door leaf", "tinted window", "pleated blind", "handle, outside", "handle, inside", "hinge leaf",
          "security door, frame", "security door, mesh", "security door, hinge leaf", "door catch")
STEEL_C = "#909497"


def _top_round(fr, u0, v0, w0, du, dv, dw, r):
    """A box with its two top edges along v rounded to r, the shape of the door's round top corners."""
    s = fr.box(u0, v0, w0, du, dv, dw)
    r = min(r, du / 2 - 0.5, dw - 0.5)
    if r <= 0.5:
        return s
    zc = fr.bx[2] + w0 + dw / 2
    return fillet([e for e in s.edges().filter_by(fr.axis("v")) if e.center().Z > zc], r)


def _ring(fr, band, v0, dv, w0=0.0, r=RADIUS):
    """A band round the door's opening from w0 up, `band` wide outward (negative: inward) of the cut-out's edge."""
    W, H = fr.W, fr.H
    if band > 0:
        outer, inner = (-band, w0, W + 2 * band, H + band - w0, r + band), (0, w0 - 1, W, H - w0 + 1, r)
    else:
        b = -band
        outer, inner = (0, w0, W, H - w0, r), (b, w0 + b, W - 2 * b, H - w0 - 2 * b, max(r - b, 1.0))
    o = _top_round(fr, outer[0], v0, outer[1], outer[2], dv, outer[3], outer[4])
    return o - _top_round(fr, inner[0], v0 - 1, inner[1], inner[2], dv + 2, inner[3], inner[4])


def _open(shape, fr, hinge_u, deg):
    """Swing a piece of the leaves outward by deg about the hinges' knuckles."""
    if not deg:
        return shape
    a = Vector(*fr.pt(hinge_u, KNUCKLE_V, 0))
    along = Vector(*fr.pt(fr.W - hinge_u, KNUCKLE_V, 0)) - a
    out = Vector(*fr.pt(hinge_u, KNUCKLE_V - 1, 0)) - a
    turn = along.cross(out).Z
    return Pos(a.X, a.Y, 0) * Rot(0, 0, math.copysign(deg, turn)) * Pos(-a.X, -a.Y, 0) * shape


def _door(fr, label, hinge_u=0.0, open_deg=0.0, ring_w0=0.0):
    """An Aussie Traveller DC door in its cut-out, as the maker builds it: the aluminium frame with its outer flange,
    jamb and inner trim ring, the composite leaf with its tinted acrylic window cut through and glazed, the pleated
    block-out blind pushed up under its cassette at the window's head, the outside handle with its key, three hinges on
    the hinge edge, and inside the security screen door, a black frame with its stainless mesh, the triple
    compression lock's handle and its three keeps in the jamb. `hinge_u` is the hinge edge (0 or W), `open_deg` swings
    the leaves outward and `ring_w0` starts the inner trim ring's sides above a floor tray."""
    W, D, H = fr.W, fr.D, fr.H
    j = JAMB
    hs = 1 if hinge_u < W / 2 else -1                     # from the hinge edge toward the handle edge
    hu = hinge_u + hs * j                                  # the leaf's hinge edge
    lu = W - hinge_u - hs * (j + 50)                       # the handle's centre, 50 mm in from the leaf's edge
    wz0, wz1 = H * WINDOW[0], H - WINDOW[1]
    win = fr.rbox(WINDOW[2], -10, wz0, W - 2 * WINDOW[2], 60, wz1 - wz0, WINDOW[3], "v")
    leaf = _top_round(fr, j, LEAF_V[0], j, W - 2 * j, LEAF_V[1] - LEAF_V[0], H - 2 * j, RADIUS - j)
    parts = [("door frame", _ring(fr, FLANGE, -5, 5) + _ring(fr, -j, 0, D), FRAME_C, 1.0),
             ("inner trim ring", _ring(fr, FLANGE, D, 6, ring_w0), FRAME_C, 1.0),
             ("door leaf", leaf - win, WHITE, 1.0),
             ("tinted window", fr.rbox(WINDOW[2] - 10, 4, wz0 - 10, W - 2 * WINDOW[2] + 20, 6, wz1 - wz0 + 20, WINDOW[3] + 10, "v"),
              TINT, 0.6)]
    cas = fr.box(WINDOW[2] - 12, BLIND_V[0], wz1 - 8, W - 2 * WINDOW[2] + 24, BLIND_V[1] - BLIND_V[0], 52)
    pack = fr.box(WINDOW[2], BLIND_V[0], wz1 - 30, W - 2 * WINDOW[2], BLIND_V[1] - BLIND_V[0] - 1, 22)
    rails = [fr.box(u, BLIND_V[0], wz0, 12, BLIND_V[1] - BLIND_V[0] - 1, wz1 - wz0) for u in (WINDOW[2] - 12, W - WINDOW[2])]
    parts.append(("pleated blind", cas + pack + rails[0] + rails[1], BLIND_C, 1.0))
    parts.append(("handle, outside", fr.box(lu - 20, LEAF_V[0] - 6, H * 0.53 - 90, 40, 6, 180)
                  + fr.box(lu - 13, LEAF_V[0] - 36, H * 0.53 - 60, 26, 30, 110)
                  + fr.cyl_v(lu, H * 0.53 - 75, 9, LEAF_V[0] - 12, LEAF_V[0] - 6), BLACK, 1.0))
    for w in (j + 180, H / 2, H - j - 280):                # three hinges on the outside (est.)
        parts.append(("hinge", fr.box(hinge_u if hs < 0 else hinge_u - FLANGE, -9, w, FLANGE, 4, 100)
                      + fr.cyl_w(hinge_u, KNUCKLE_V, 7, w, w + 100), BLACK, 1.0))
        parts.append(("hinge leaf", fr.box(min(hinge_u, hu + hs * 40), -7, w, 40 + j, 4, 100), BLACK, 1.0))
    # the security screen door, flush with the inner skin, latched to the leaf so the two open together
    sf = 32.0
    sv0, sdv = SCREEN_V[0], SCREEN_V[1] - SCREEN_V[0]
    scr = _top_round(fr, j, sv0, j, W - 2 * j, sdv, H - 2 * j, RADIUS - j)
    inner = _top_round(fr, j + sf, sv0 - 1, j + sf, W - 2 * (j + sf), sdv + 2, H - 2 * (j + sf), RADIUS - j - sf)
    rail = fr.box(j, sv0, H * 0.47, W - 2 * j, sdv, 40)
    mesh = _top_round(fr, j + sf - 2, 28, j + sf - 2, W - 2 * (j + sf) + 4, 2, H - 2 * (j + sf) + 4, RADIUS - j - sf + 2)
    parts.append(("security door, frame", scr - inner + rail, BLACK, 1.0))
    parts.append(("security door, mesh", mesh - rail, "#4d5656", 0.45))
    su = W - hinge_u - hs * (j + sf / 2)                   # the handle edge's stile
    parts.append(("door catch", fr.box(su - 12, BLIND_V[0], H * 0.3, 24, BLIND_V[1] - BLIND_V[0], 40), BLACK, 1.0))
    parts.append(("handle, inside", fr.box(su - 14, D, H * 0.53 - 80, 28, 8, 170)
                  + fr.box(su - 10, D + 8, H * 0.53 - 20, 20, 30, 16) + fr.box(su - 10, D + 30, H * 0.53 - 20, 20, 8, 100),
                  BLACK, 1.0))
    ku = W - j if hs > 0 else j - 18                       # the triple compression lock's keeps on the jamb's inner edge
    for w in (j + 300, H / 2, H - j - 300):
        parts.append(("lock keep", fr.box(ku, D, w - 30, 18, 3, 60), STEEL_C, 1.0))
        parts.append(("security door, hinge leaf", fr.box(min(hinge_u + hs * 2, hu + hs * 30), SCREEN_V[1] - 3, w, j + 28, 3, 90),
                      BLACK, 1.0))
    return _pieces(label, [(n, _open(s, fr, hinge_u, open_deg) if n in MOVING else s, c, a) for n, s, c, a in parts])


BODY_IDS = ("BD-01", "BD-02", "BD-03", "BD-04", "BD-07", "BD-15", "BD-17", "WN-01", "WN-02", "WN-03", "WN-04")   # blocks the body solids replace
