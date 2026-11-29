"""The fold-out steps BD-16: Torklift's GlowStep Revolution Uprising, the 24 in five-step A9105, one in each doorway.

Torklift's table and measurement guide give the treads, 8 in deep and 18.5 in wide, the 7.5 in rise, the doorway
height it reaches, 34 7/8 to 42 3/8 in from the ground to the threshold, and the step stowed upright inside the
doorway, 12 1/2 in deep from the door frame and 24 1/2 in tall, its folded treads from 11 3/16 in up, on a mount
5 in deep that bolts to the door frame. The links, the landing gear's tubes and the mount's plates are est.
"""
from __future__ import annotations

from . import BLACK, DARK, STEEL, product

ALU_STEP = "#d0d3d4"    # bare aluminium treads and links
GLOW = "#c8e6c9"        # the glow strip along each tread's nose
IN = 25.4

TREAD_D, TREAD_W, TREAD_T = 8 * IN, 18.5 * IN, 30.0     # tread 8 in deep, 18.5 in wide (Torklift), 30 mm deep (est.)
RISE = 7.5 * IN                                         # between treads (Torklift)
TREADS = 5
REACH = (34.875 * IN, 42.375 * IN)                      # ground to the threshold, the five-step models (Torklift)
STOW_D, STOW_H, STOW_Z0 = 12.5 * IN, 24.5 * IN, 11.1875 * IN   # stowed: depth from the frame, height, folded treads' bottom
MOUNT_D = 5 * IN                                        # the mount along the floor (Torklift)
LINK_T, LINK_W = 6.0, 38.0                              # side links, flat bar (est.)
LEG = 38.0                                              # landing gear tube, square (est.)
HALF = TREAD_W / 2 + LINK_T + LEG                       # 279 mm: half the step's width over its legs (est.)
TOP_DROP = 40.0                                         # threshold to the top tread's top (est.)
GOING = 190.0                                           # each tread out from the one above (est.)
OUT_GAP = 40.0                                          # the wall's outer face to the top tread (est.)
PIVOT = (100.0, 60.0)                                   # the mount's pivot from the frame and above the floor (est.)


def _bar(fr, p, q, u0, u1, w=LINK_W):
    """A flat link bar from side-view point p to q, (v, w) pairs, between u0 and u1."""
    (v0, w0), (v1, w1) = p, q
    dv, dw = v1 - v0, w1 - w0
    n = (dv * dv + dw * dw) ** 0.5 or 1.0
    ov, ow = -dw / n * w / 2, dv / n * w / 2
    pts = [(v0 + ov, w0 + ow), (v1 + ov, w1 + ow), (v1 - ov, w1 - ow), (v0 - ov, w0 - ow)]
    return fr.prism_vw(pts, u0, u1)


def _tread(fr, c, v_in, w_top, k):
    """One SureGrip tread, its inner edge at v_in and its nose toward smaller v, with the grip and glow strips."""
    v0 = v_in - TREAD_D
    return [(f"tread {k}", fr.box(c - TREAD_W / 2, v0, w_top - TREAD_T, TREAD_W, TREAD_D, TREAD_T), ALU_STEP, 1.0),
            (f"tread {k} grip strip", fr.box(c - TREAD_W / 2 + 15, v0 + 60, w_top, TREAD_W - 30, 70, 1.5), BLACK, 1.0),
            (f"tread {k} glow strip", fr.box(c - TREAD_W / 2 + 15, v0 + 8, w_top, TREAD_W - 30, 20, 1.5), GLOW, 1.0)]


def _mount(fr, c, r, f):
    """The mount on the floor inside the doorway, its face flange bolted to the door frame (Torklift), with the side
    plates that carry the keyway pivot."""
    out = [("mount base", fr.box(c - HALF + 20, r, f, 2 * HALF - 40, MOUNT_D, 3), DARK, 1.0),
           ("mount face, bolted to the door frame", fr.box(c - HALF + 20, r, f, 2 * HALF - 40, 3, 60), DARK, 1.0),
           ("keyway pivot", fr.cyl_u(r + PIVOT[0], f + PIVOT[1], 10, c - TREAD_W / 2 - LINK_T, c + TREAD_W / 2 + LINK_T), STEEL, 1.0)]
    plate = [(r + 3, f + 3), (r + MOUNT_D, f + 3), (r + MOUNT_D, f + 120), (r + 60, f + 240), (r + 3, f + 240)]
    for s in (-1, 1):
        u0 = c + s * (TREAD_W / 2 + LINK_T)
        out.append(("mount side plate", fr.prism_vw(plate, min(u0, u0 + s * 6), max(u0, u0 + s * 6)), DARK, 1.0))
    return out


def _sides(c):
    """The u spans of the side links and of the landing gear's legs on each side."""
    a = TREAD_W / 2
    return [((c - a - LINK_T, c - a), (c - a - LINK_T - LEG, c - a - LINK_T)),
            ((c + a, c + a + LINK_T), (c + a + LINK_T, c + a + LINK_T + LEG))]


@product("glowstep_uprising")
def glowstep(fr, V, sp, b):
    """Torklift GlowStep Revolution Uprising, five steps: stowed upright inside the doorway (state 0) or folded out to
    the ground (state 1). The front face looks out of the doorway. Options: `ref`, the door frame's inner face from the
    front face (v), `wall`, from there to the wall's outer face, `floor`, the floor inside the doorway above the
    envelope's base, and `sill`, the threshold above the ground."""
    W = fr.W
    c = W / 2
    r, f = float(sp["ref"]), float(sp["floor"])
    out = _mount(fr, c, r, f)
    pv = (r + PIVOT[0], f + PIVOT[1])
    if not float(sp.get("state", 0)):
        return out + _stowed(fr, c, r, f, pv)
    return out + _deployed(fr, c, r, f, pv, r - float(sp["wall"]), float(sp["sill"]))


def _stowed(fr, c, r, f, pv):
    """Folded and swung up inside the doorway: the treads stacked flat on the folded links, the landing gear's legs
    upright at the far end with their feet up, all within Torklift's 12 1/2 in by 24 1/2 in."""
    out = []
    v_in = r + STOW_D - LEG - 2                     # the treads' far edge, inside the legs
    for k in range(TREADS):
        out += _tread(fr, c, v_in, f + STOW_Z0 + TREAD_T + k * (TREAD_T + 1.5), k + 1)
    top = f + STOW_Z0 + TREADS * (TREAD_T + 1.5)
    for (l0, l1), (g0, g1) in _sides(c):
        out.append(("side link, folded", fr.box(l0, v_in - TREAD_D, f + STOW_Z0, l1 - l0, r + STOW_D - v_in + TREAD_D, top - f - STOW_Z0),
                    ALU_STEP, 1.0))
        out.append(("upper link", _bar(fr, pv, (v_in - TREAD_D + 30, top - 20), l0, l1), ALU_STEP, 1.0))
        out.append(("landing gear leg", fr.box(g0, r + STOW_D - LEG, f + STOW_Z0, g1 - g0, LEG, STOW_H - 22 - STOW_Z0), BLACK, 1.0))
        out.append(("landing gear foot", fr.box(g0, r + STOW_D - 70, f + STOW_H - 22, g1 - g0, 70, 22), BLACK, 1.0))
    return out


def _deployed(fr, c, r, f, pv, o, sill):
    """Folded out of the doorway: the top link from the pivot over the threshold, the treads 7 1/2 in apart going out
    and down, and the landing gear's legs from the bottom tread to their feet on the ground."""
    out = []
    tops = [sill - TOP_DROP - k * RISE for k in range(TREADS)]
    v_ins = [o - OUT_GAP - k * GOING for k in range(TREADS)]
    for k in range(TREADS):
        out += _tread(fr, c, v_ins[k], tops[k], k + 1)
    joints = [(v - TREAD_D / 2, w - TREAD_T / 2) for v, w in zip(v_ins, tops)]
    over = (o - 20.0, pv[1])                        # the top link clears the door frame's sill and the tray's lip
    for (l0, l1), (g0, g1) in _sides(c):
        out.append(("top link", _bar(fr, pv, over, l0, l1), ALU_STEP, 1.0))
        out.append(("top link", _bar(fr, over, joints[0], l0, l1), ALU_STEP, 1.0))
        for p, q in zip(joints, joints[1:]):
            out.append(("side link", _bar(fr, p, q, l0, l1), ALU_STEP, 1.0))
        vl = v_ins[-1] - TREAD_D
        out.append(("landing gear bracket", fr.box(l0, vl, tops[-1] - TREAD_T - 40, l1 - l0, LEG, TREAD_T + 40), DARK, 1.0))
        out.append(("landing gear leg", fr.box(g0, vl, 12, g1 - g0, LEG, tops[-1] - 12), BLACK, 1.0))
        out.append(("landing gear foot", fr.box(g0, vl - 16, 0, g1 - g0, LEG + 32, 12), BLACK, 1.0))
    return out


def reach(floor_z: float, ground: float = 0.0) -> dict:
    """The threshold's height above the ground against the reach of Torklift's five-step and four-step models, and
    where the model's bottom tread and the landing gear's feet stand when the steps are out (BDY-27)."""
    b = floor_z - ground
    four = (27.375 * IN, 34.875 * IN)
    tops = [b - TOP_DROP - k * RISE for k in range(TREADS)]
    return dict(threshold_mm=b, five=REACH, four=four, five_reach=REACH[0] <= b <= REACH[1], four_reach=four[0] <= b <= four[1],
                margin_mm=min(b - REACH[0], REACH[1] - b), bottom_tread_mm=tops[-1], treads=TREADS, rise_mm=RISE,
                out_mm=OUT_GAP + (TREADS - 1) * GOING + TREAD_D, stow_mm=STOW_D, stow_h_mm=STOW_H)
