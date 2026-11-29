"""The lift bed and the desk (research report 28 section 3): the Lippert HappiJac 42 in kit's rails, carriages,
support rails and drive, the honeycomb platform, the Pure Sleep mattress, the desk on its wall cleat and two legs,
and the two Helinox Cafe chairs at it."""
from __future__ import annotations

from . import ALU, BLACK, DARK, GREY, STEEL, product

FABRIC = "#34495e"
POWDER = "#2b2f33"     # Lippert's black powder coat on the rails, the support rails and the tab brackets
GOLD = "#c9a227"       # the gold-coloured spacer block under each tab bracket (Lippert's OEM manual, fig. 11)


@product("happijac_rail")
def rail(fr, V, sp, b):
    """One HappiJac rail as Lippert builds it (OEM manual ccd-0002668, fig. 1 and 11): a black C-channel 2 5/8 in wide,
    62 in long under the drive, its lips leaving a slot to the cabin. Eight 1/4 in screws through its web into the
    wall's hardpoint, above and below the carriage's travel. The upper trolley rides inside at the platform's height,
    its face in the slot."""
    W, D, H = fr.W, fr.D, fr.H
    t, lip = 2.5, 21.0
    wc = sp["deck"] - fr.bx[2]                     # the platform's underside, from the rail's foot
    out = [("rail web", fr.box(0, D - t, 0, W, t, H), POWDER, 1.0),
           ("rail flange", fr.box(0, 0, 0, t, D, H), POWDER, 1.0),
           ("rail flange", fr.box(W - t, 0, 0, t, D, H), POWDER, 1.0),
           ("rail lip", fr.box(0, 0, 0, lip, t, H), POWDER, 1.0),
           ("rail lip", fr.box(W - lip, 0, 0, lip, t, H), POWDER, 1.0),
           ("upper trolley", fr.box(4, t, wc - 130, W - 8, D - 2 * t, 170), DARK, 1.0),
           ("upper trolley face", fr.box(lip + 1, 0, wc - 130, W - 2 * lip - 2, t, 170), DARK, 1.0)]
    for w in (15, 45, 120, 200, H - 200, H - 120, H - 45, H - 15):
        out.append(("rail screw", fr.cyl_v(W / 2, w, 6, D - t - 3, D - t), STEEL, 1.0))
    return out


@product("happijac_support_rail")
def support_rail(fr, V, sp, b):
    """Lippert's 60 in bed support rail along one wall (94-360B): a black 2 x 2 in steel angle under the platform's
    edge for all but 13 mm at each end of it, its top leg carrying the platform and its face hanging on the cabin side.
    At each upper trolley Lippert's tab bracket joins it to the carriage (OEM manual, fig. 11 and 12): the bracket's
    leg screwed through the gold spacer block to the trolley, its tab under the rail's top leg and a clevis pin
    through both, held below by its washer and hairpin."""
    W, D, H = fr.W, fr.D, fr.H
    a, t = 51.0, 3.2                               # the angle's legs and thickness
    out = [("support rail, top leg", fr.box(0, 0, H - t, W, a, t), POWDER, 1.0),
           ("support rail, face", fr.box(0, 0, H - a, W, t, a - t), POWDER, 1.0)]
    for xc in sp["trolley_x"]:
        uc = fr.uv(xc, fr.bx[1])[0]
        out += [("spacer block", fr.box(uc - 11, D - 6, H - t - 3 - 50, 22, 6, 50), GOLD, 1.0),
                ("tab bracket, leg", fr.box(uc - 19, D - 9, H - t - 3 - 50, 38, 3, 50), POWDER, 1.0),
                ("tab bracket, tab", fr.box(uc - 19, 6, H - t - 3, 38, D - 12, 3), POWDER, 1.0),
                ("clevis pin", fr.cyl_w(uc, 30, 4.8, H - t - 3, H), STEEL, 1.0),
                ("clevis pin washer", fr.cyl_w(uc, 30, 9, H - t - 6, H - t - 3), STEEL, 1.0)]
    return out


@product("happijac_drive")
def drive(fr, V, sp, b):
    """The HappiJac drive under the ceiling: the 12 V gearmotor with its brake in the middle, the cross shaft to a corner
    gearbox at each wall, and along each wall the drive tube over the rails' tops that carries the chains to the
    carriages. The tubes are screwed to the ceiling."""
    W, D, H = fr.W, fr.D, fr.H
    ut = 40.0                                      # the drive tubes' depth off the rails
    m = sp["shaft_u"]
    out = []
    for v0 in (0.0, D - ut):
        out.append(("drive tube", fr.box(0, v0, H - 40, W, ut, 40), GREY, 1.0))
        out.append(("corner gearbox", fr.box(m - 40, v0, H - 70, 80, ut, 70), DARK, 1.0))
    out.append(("cross shaft", fr.cyl_v(m, H - 35, 13, ut, D - ut), STEEL, 1.0))
    out.append(("gearmotor", fr.box(m - 60, D / 2 - 90, H - 70, 120, 180, 70), BLACK, 1.0))
    out.append(("motor", fr.cyl_v(m, H - 36, 32, D / 2 - 230, D / 2 - 90), BLACK, 1.0))
    return out


@product("bed_platform")
def platform(fr, V, sp, b):
    """The platform: 40 mm aluminium honeycomb with 0.8 and 0.5 mm skins and a bonded aluminium edge channel, lying on
    the two support rails, with the rubber safety edge on its underside round the front and the ends."""
    W, D, H = fr.W, fr.D, fr.H
    core = fr.box(3, 3, 0, W - 6, D - 6, H)
    edge = fr.box(0, 0, 0, W, D, H) - fr.box(3, 3, -1, W - 6, D - 6, H + 2)
    return [("honeycomb panel", core, "#d6eaf8", 1.0), ("edge channel", edge, ALU, 1.0)]


@product("mattress")
def mattress(fr, V, sp, b):
    """Pure Sleep Orion Caravan Deluxe queen, 1,530 x 2,030 x 180 mm: a flat underside on the underlay, rounded top
    edges and the border's piping."""
    W, D, H = fr.W, fr.D, fr.H
    return [("mattress", fr.rbox(0, 0, 0, W, D, H - 30, 40, "w"), "#f8f9f9", 1.0),
            ("quilted top", fr.rbox(15, 15, H - 30, W - 30, D - 30, 30, 30, "w"), "#fdfefe", 1.0)]


@product("desk")
def desk(fr, V, sp, b):
    """The desk: a 25 mm aluminium honeycomb top with HPL facing, its back edge on an aluminium angle cleat screwed to
    the front wall, its front corners on two 40 mm square aluminium legs standing on the floor."""
    W, D, H = fr.W, fr.D, fr.H
    t = 25.0
    out = [("desk top", fr.box(0, 0, H - t, W, D, t), "#f2f3f4", 1.0),
           ("wall cleat", fr.box(0, D - 40, H - t - 40, W, 40, 40) - fr.box(-1, -1, H - t - 44, W + 2, D - 3, 40), ALU, 1.0)]
    for u0 in (20.0, W - 60):
        out.append(("leg", fr.box(u0, 20, 0, 40, 40, H - t), ALU, 1.0))
        out.append(("leg foot", fr.box(u0 - 5, 15, 0, 50, 50, 5), BLACK, 1.0))
    return out


# The Cafe Chair's sling seen from the side, (v, w) from the seat's front edge to the back's top: it hangs from the
# front poles' tips, sags where it is sat on and runs up to the back poles' tips (Helinox's photos, est.). The seat is
# 400 mm up at its lowest (Helinox lists a 40 cm seat height).
SLING = [(40, 440), (100, 421), (170, 407), (240, 400), (300, 402), (350, 414), (392, 446), (425, 510), (450, 595),
         (466, 685), (476, 770), (480, 832)]
HUB = (252.0, 290.0)    # each side's moulded hub, v and w (est.)


def _sling(fr, pts, t, u0, u1):
    """A sheet of fabric t thick along the side-view polyline pts, (v, w), spread across from u0 to u1."""
    up, down = [], []
    for i, (v, w) in enumerate(pts):
        a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
        dv, dw = b[0] - a[0], b[1] - a[1]
        n = (dv * dv + dw * dw) ** 0.5
        nv, nw = -dw / n * t / 2, dv / n * t / 2
        up.append((v + nv, w + nw))
        down.append((v - nv, w - nw))
    return fr.prism_vw(up + down[::-1], u0, u1)


@product("helinox_cafe")
def chairs(fr, V, sp, b):
    """Helinox Cafe Chair, 560 wide, 505 deep and 850 high assembled (Helinox): on each side a moulded hub from which
    two aluminium leg poles run down to rubber feet and two poles run up, the front pair to the seat's front corners
    and the rear pair to the back's top corners, with the polyester sling hung between their tips in reinforced
    corner pockets, sagging into the seat and running up into the back. `count` chairs stand side by side."""
    n = int(sp.get("count", 1))
    W, D = fr.W, fr.D
    cw = 560.0
    gap = (W - n * cw) / max(n - 1, 1)
    out = []
    for k in range(n):
        u0 = k * (cw + gap)
        for side in (1, -1):
            uh = u0 + (70 if side > 0 else cw - 70)          # the hub, inboard of the wider base
            uf = u0 + (30 if side > 0 else cw - 30)          # the feet, at the base's corners
            us = u0 + (45 if side > 0 else cw - 45)          # the seat's front corners
            ub = u0 + (60 if side > 0 else cw - 60)          # the back's top corners
            hub = (uh, HUB[0], HUB[1])
            out.append(("hub", fr.cyl_u(HUB[0], HUB[1], 22, uh - 22, uh + 22), DARK, 1.0))
            for v in (30.0, D - 30):
                out.append(("foot", fr.cyl_w(uf, v, 15, 0, 10), BLACK, 1.0))
                out.append(("frame pole", fr.cyl(hub, (uf, v, 8), 9.5), GREY, 1.0))
            for tip in ((us, *SLING[0]), (ub, *SLING[-1])):
                out.append(("frame pole", fr.cyl(hub, tip, 8.5), GREY, 1.0))
                out.append(("corner pocket", fr.box(tip[0] - 13, tip[1] - 13, tip[2] - 13, 26, 26, 26), FABRIC, 1.0))
        out.append(("seat", _sling(fr, SLING[:6], 4.0, u0 + 50, u0 + cw - 50), FABRIC, 1.0))
        out.append(("back", _sling(fr, SLING[5:], 4.0, u0 + 50, u0 + cw - 50), FABRIC, 1.0))
    return out
