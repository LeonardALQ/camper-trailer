"""Whole-trailer block layout: placement, mass schedule, load cases, axle solve and checks (TRAILER.md).

Everything is in the project datum DIM-01 (research/02): X from the coupling ball centre, positive rearward,
Y from the centreline, positive to the road side, Z up from the ground at design ride height. Blocks are
axis-aligned boxes, wheels are cylinders and the drawbar members are bars between two points.

Revision J (21 Nov 2026) is the home trailer (TRAILER.md): the bikes ride in the ute's bike box (UTE-GARAGE.md),
so the trailer has no garage module. The axle solve moves the axle group and everything tied to it (the tanks, their
guards and the suspension) along X to the middle of the towball window of decision H17: from the position where the
lightest case keeps 8.0 % of its mass on the ball to the one where the heaviest towball with growth reaches 320 kg
(data/load_cases.yaml `axle_window`). The solve needs nothing from the ute model (cad/towball.py caches its result for
the ute's towing cases). It never changes a limit or a block size. The tow vehicle's limits come from data/ute/ute.yaml
and its masses and the bike box's sweep from the ute model (build/ute/ute.json), for the checks.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any

import json

import yaml

from .partsdb import DATA, ROOT, Mass, Params, Project

TRAILER_YAML = DATA / "assemblies" / "trailer.yaml"
GROWTH = {"estimate": 0.20, "calculated": 0.07, "spec": 0.0, "weighed": 0.0}
WEIGHINGS = ("TW-01", "TW-02", "TW-03")
SYSTEM_LABELS = {
    "drawbar": "Coupling and drawbar fittings", "chassis": "Chassis and drawbar", "running_gear": "Running gear", "body": "Body",
    "roof": "Roof", "underfloor": "Under the floor", "bed": "Bed", "living": "Living area",
    "stowage": "Drawbar box", "spare": "Spare wheel", "payload": "Payload",
    "electrical": "Electrical", "hvac": "HVAC and ventilation", "wet_room": "Wet room",
}
TOL = 0.5  # mm: boxes that only touch do not overlap
GUARD_STRIP_MIN = 25.0  # mm (est.): an opening in a guard plate closer than this to the plate's end runs out through it (I2-113)
# the build order (data/assemblies/trailer.yaml build_order): the stage that fits each line, by its id or else its system
BUILD_ORDER = yaml.safe_load(TRAILER_YAML.read_text())["build_order"]
FIT_BY_ID = {k: s["stage"] for s in BUILD_ORDER for k in s["fits"] if k not in SYSTEM_LABELS}
FIT_BY_SYSTEM = {k: s["stage"] for s in BUILD_ORDER for k in s["fits"] if k in SYSTEM_LABELS}
WEIGH_LABELS = {s["stage"]: f"{s['label']} ({s['stage']})" for s in BUILD_ORDER}


# ------------------------------------------------------------------ the tow vehicle
def tow_vehicle(prj: Project) -> dict:
    """The Ranger Super Duty (data/ute/ute.yaml) and what the ute model gives the trailer (build/ute/ute.json): the ute's
    mass with the bikes aboard for the GCM, and the bike box's sweep about the ball for the jack-knife checks."""
    tv = prj.load.tow_vehicle
    d = yaml.safe_load((ROOT / tv["data"]).read_text())
    lim = {k: v["v"] for k, v in d["limits"].items()}
    src = {k: v["src"] for k, v in d["limits"].items()}
    path = ROOT / tv["model"]
    if not path.exists():
        raise FileNotFoundError(f"{tv['model']} is missing: build the ute first (make ute)")
    rep = json.loads(path.read_text())
    case = next(c for c in rep["cases"] if c["id"] == tv["gcm_case"])
    # the ute's rear axle at a ball load (H14): its value with the bikes aboard and no ball (UC2), plus what each kilogram
    # on the ball adds, from the towing case (UC3) against UC2, both with growth. The lever is the ute model's own
    tow = next(c for c in rep["cases"] if c["growth"].get("towball_kg"))
    rear0 = case["growth"]["rear_kg"]
    per_ball = (tow["growth"]["rear_kg"] - rear0) / tow["growth"]["towball_kg"]
    return dict(name=tv["name"], limits=lim, limit_src=src, gcm_case=tv["gcm_case"], case_name=case["name"],
                ute_kg=case["nominal"]["mass_kg"], ute_kg_growth=case["growth"]["mass_kg"], sweep=rep["bike_box_sweep"],
                rear_kg_growth=rear0, rear_kg_nominal=case["nominal"]["rear_kg"], rear_per_ball=per_ball,
                ball_behind_axle=rep["params"]["ball_behind_axle"], coupling_z=rep["params"]["coupling_z"],
                coupling_tol=rep["params"]["coupling_tol"], wheelbase=rep["params"]["wheelbase"],
                design_ball_kg=tow["growth"]["towball_kg"], tow_case=tow["id"], box_kg=rep["garage"]["box_kg"],
                ute_checks=[dict(id=c["id"], title=c["title"], status=c["status"], detail=c["detail"], measured=c.get("measured"))
                            for c in rep["checks"]])


# ------------------------------------------------------------------ blocks
@dataclass
class Block:
    iid: str
    id: str
    name: str
    system: str
    zone: str | None = None
    box: tuple[float, ...] | None = None       # x0, y0, z0, x1, y1, z1
    cyl: dict | None = None                    # c, r, w (axis along Y)
    bar: dict | None = None                    # p0, p1, w, h
    cog: tuple[float, float, float] | None = None
    mass_kg: float = 0.0
    maturity: str = "estimate"
    source: str = ""
    mass_note: str | None = None
    basis: str = "declared"
    unit_mass: float | None = None
    qty: float | None = None
    load: str = "tare"                         # tare, fuel, gear, water, none
    keep_clear: bool = False
    hollow: bool = False
    note: str | None = None
    material: str | None = None                # what it is made of (the item's `material`, or the chassis section and grade)
    generated: bool = False
    extra: dict = field(default_factory=dict)
    growth_frac: float | None = None            # set when the line is made of parts with their own maturity

    @property
    def growth(self) -> float:
        if self.growth_frac is not None and self.maturity != "weighed":
            return self.growth_frac
        return GROWTH[self.maturity]

    @property
    def solid(self) -> bool:
        return self.box is not None and not self.keep_clear


def _box(x0, y0, z0, dx, dy, dz):
    return (min(x0, x0 + dx), min(y0, y0 + dy), min(z0, z0 + dz), max(x0, x0 + dx), max(y0, y0 + dy), max(z0, z0 + dz))


def _no_pts(x: dict) -> dict:
    """A lead's row from between_reach without its drawn points, for the checks' output."""
    out = {k: v for k, v in x.items() if k != "straight_pts"}
    if isinstance(out.get("low_ball"), dict):
        out["low_ball"] = {k: v for k, v in out["low_ball"].items() if k != "straight_pts"}
    return out


SPAN_WORDS = {"the plug's span": "span from its plug to its seat", "the clamp's span": "span from its seat to its clamp"}


def _under_plug(x: dict, z: float, tol: float) -> str:
    """DIM-08's words for one held-up lead's spans that hang more than AT_PLUG_MM under its plug (cad/routes.py lifted,
    under_plug), at the design ball and with the ball low: in how many positions, which span, how far under the plug
    at most and where, and how low the lead then hangs."""
    hi, lo = x["under_plug"], x["low_ball"]["under_plug"]
    if not hi["n"] and not lo["n"]:
        return ""
    spans = []
    for span, words in SPAN_WORDS.items():
        rows = [s["spans"][span] for s in (hi, lo) if span in s["spans"]]
        if rows:
            deep = max(rows, key=lambda s: s["deepest_mm"])
            spans.append(f"its {words} up to {deep['deepest_mm']:.1f} mm under the plug, turned {abs(deep['deepest_yaw'])} degrees with "
                         f"the truck {abs(deep['deepest_pitch'])} degrees nose {'down' if deep['deepest_pitch'] < 0 else 'up'} relative to the trailer")
    least = min(s["least_mm"] for s in (hi, lo) if s["n"])
    return (f"{x['run']} in {hi['n']} of {x['positions']} positions at the {z:.0f} mm ball and {lo['n']} at {z - tol:.0f} mm, "
            + " and ".join(spans) + f", the lead no lower than {least:.1f} mm in those positions")


def _short(name: str) -> str:
    """A part's or fixture's name up to its first comma and space, so a figure such as "X 1,790" stays whole (I2-56)."""
    return name.split(", ")[0]


def _bar_box(bar) -> tuple:
    """The box round a member that runs at an angle in plan: its plan rectangle's corners and its depth."""
    (x0, y0, z0), (x1, y1, z1) = bar["p0"], bar["p1"]
    L = math.hypot(x1 - x0, y1 - y0)
    nx, ny = -(y1 - y0) / L * bar["w"] / 2, (x1 - x0) / L * bar["w"] / 2
    xs, ys = [x0 + nx, x0 - nx, x1 + nx, x1 - nx], [y0 + ny, y0 - ny, y1 + ny, y1 - ny]
    return (min(xs), min(ys), min(z0, z1) - bar["h"] / 2, max(xs), max(ys), max(z0, z1) + bar["h"] / 2)


FLEXIBLE = ("DB-06",)   # the safety chains hang and swing, so the ground clearance checks leave them out


def _centre(b):
    return ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2)


def overlap(a, b) -> float:
    """Overlap volume of two boxes (mm3), 0 if they only touch."""
    d = [min(a[i + 3], b[i + 3]) - max(a[i], b[i]) for i in range(3)]
    return 0.0 if min(d) <= TOL else d[0] * d[1] * d[2]


def gap(a, b) -> float:
    """Clear distance between two boxes, negative (the smallest penetration) if they overlap."""
    d = [max(a[i], b[i]) - min(a[i + 3], b[i + 3]) for i in range(3)]
    if max(d) > 0:
        return math.sqrt(sum(max(0.0, v) ** 2 for v in d))
    return max(d)


def inside(a, z) -> bool:
    return all(a[i] >= z[i] - TOL and a[i + 3] <= z[i + 3] + TOL for i in range(3))


def _area(poly: list) -> float:
    """The area of a plan polygon by the shoelace rule."""
    return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, poly[1:] + poly[:1]))) / 2


def _clip(poly: list, nx: float, ny: float, c: float) -> list:
    """The convex plan polygon poly cut to the half-plane nx x + ny y >= c."""
    out = []
    for i, p in enumerate(poly):
        q = poly[i - 1]
        fp, fq = nx * p[0] + ny * p[1] - c, nx * q[0] + ny * q[1] - c
        if (fp >= 0) != (fq >= 0):
            k = fq / (fq - fp)
            out.append((q[0] + k * (p[0] - q[0]), q[1] + k * (p[1] - q[1])))
        if fp >= 0:
            out.append(p)
    return out


def _poly_gap(P: list, Q: list) -> float:
    """Clear distance in plan between two convex polygons, negative (the least overlap across any edge's normal) if
    they overlap."""
    least = math.inf
    for poly in (P, Q):
        for i, a in enumerate(poly):
            b = poly[i - 1]
            n = (b[1] - a[1], a[0] - b[0])
            ln = math.hypot(*n) or 1.0
            pa = [(p[0] * n[0] + p[1] * n[1]) / ln for p in P]
            pb = [(p[0] * n[0] + p[1] * n[1]) / ln for p in Q]
            least = min(least, min(max(pa), max(pb)) - max(min(pa), min(pb)))
    if least < 0:
        def seg(p, a, b):
            d = (b[0] - a[0], b[1] - a[1])
            k = max(0.0, min(1.0, ((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / ((d[0] ** 2 + d[1] ** 2) or 1.0)))
            return math.hypot(p[0] - a[0] - k * d[0], p[1] - a[1] - k * d[1])
        return min(seg(p, R[i - 1], R[i]) for S, R in ((P, Q), (Q, P)) for p in S for i in range(len(R)))
    return -least


def shape_gap(a: tuple, b: tuple) -> float:
    """Clear distance between two shapes, each (box, poly): a box, or a prism of the convex plan polygon poly over the
    box's height. Negative, the smallest penetration, if they overlap, as gap() gives it for two boxes."""
    (ba, pa), (bb, pb) = a, b
    if pa is None and pb is None:
        return gap(ba, bb)
    def rect(bx):
        return [(bx[0], bx[1]), (bx[3], bx[1]), (bx[3], bx[4]), (bx[0], bx[4])]

    dz = max(ba[2], bb[2]) - min(ba[5], bb[5])
    d2 = _poly_gap(pa or rect(ba), pb or rect(bb))
    if dz > 0 and d2 > 0:
        return math.hypot(dz, d2)
    return max(dz, d2)


# ------------------------------------------------------------------ layout
class Layout:
    """One evaluation of the block layout for a set of parameter values."""

    def __init__(self, td: dict, prj: Project, overrides: dict | None = None):
        self.td, self.prj = td, prj
        raw = dict(td["params"])
        for k, v in (overrides or {}).items():
            if k not in raw:
                raise KeyError(f"override of unknown trailer parameter {k}")
            raw[k] = v
        self.overrides = dict(overrides or {})
        self.P = Params(raw)
        self.V = self.P.values
        self.blocks: list[Block] = []
        from .chassis import Chassis
        self.stations = self._stations()
        self.chassis = Chassis(self.V, self.stations)   # first, so a part line can read the chassis data (UF-03's shear panel)
        for it in td["items"]:
            self.blocks.extend(self._expand(it))
        self.blocks.extend(self._crossmembers())
        self.zones = {k: dict(name=z["name"], box=_box(*self.P.eval(z["box"], {}))) for k, z in td["zones"].items()}
        for b in self.blocks:           # each tank notched round the fittings and stepped onto its bearers, for its model
            if b.box is not None and (b.extra.get("net") or {}).get("notch_clear") is not None:
                b.extra["notches"] = self.tank_notches(b)
        for b in self.blocks:           # each XT arm's line carries its wheel's parts between the rails, for its model
            if b.id == "RG-01" and b.box is not None:
                w = next(w for w in self.chassis.suspension if b.box[0] <= w["hub"][0] <= b.box[3]
                         and w["side"] * (b.box[1] + b.box[4]) > 0)
                b.extra["xt"] = [p for p in self.xt_parts() if p["wheel"] == w["id"]]
            elif b.id == "UF-03":       # the guards' line carries the rear bay's shear panel as the chassis cuts it, for its model
                pn = self.chassis.shear_panels()
                if pn:
                    spec = next(f for f in self.chassis.data["fittings"] if f["id"] == "CH-P17")
                    b.extra["panel"] = dict(sheet=pn[0]["sheet"], t=pn[0]["t"], z_top=self.V["rail_underside_z"] - spec["drop"])
                b.extra["openings"] = self.guard_openings(b)   # the front piece's openings round the kit, for its model
                b.extra["hangers"] = self.guard_hanger_parts()  # its hanger angles' legs, for its model
            elif b.id in self._bearer_lines():   # the tanks' bearers at their places on the crossmembers (I2-109, I2-122)
                b.extra["bearers"] = self.tank_bearers(b.id)
            elif b.id == "UF-09":       # the grey tank's guard's hanger angles' legs, for its model (I2-122)
                b.extra["hangers"] = self.grey_hanger_parts()
        ids = [b.iid for b in self.blocks]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            raise ValueError(f"duplicate trailer block ids {sorted(dup)}")

    # -- expansion -------------------------------------------------------
    def _expand(self, it: dict) -> list[Block]:
        known = {"id", "name", "system", "zone", "for", "box", "cyl", "bar", "point", "cog", "mass", "note",
                 "load", "keep_clear", "hollow", "tank", "water", "when", "parts", "material", "price", "model", "net", "bearers"}
        extra = set(it) - known
        if extra:
            raise ValueError(f"trailer item {it.get('id')}: unknown keys {sorted(extra)}")
        if "mass" in it and "parts" in it:
            raise ValueError(f"trailer item {it['id']}: give `mass` or `parts`, not both")
        mass = Mass.model_validate({k: v for k, v in it["mass"].items() if k != "measure"}) if "mass" in it else None
        loops = it.get("for") or {}
        names = list(loops)
        values = [self.P.eval(loops[n], {}) for n in names]
        combos = list(itertools.product(*values)) if names else [()]
        out = []
        for k, combo in enumerate(combos, 1):
            local = dict(zip(names, combo))
            if "when" in it and not self.P.eval(it["when"], local):
                continue   # an owner option that is off (TRAILER.md, open questions)
            iid = f"{it['id']}.{k}" if len(combos) > 1 else it["id"]
            b = Block(iid=iid, id=it["id"], name=it["name"], system=it["system"], zone=it.get("zone"),
                      load=it.get("load", "tare"), keep_clear=bool(it.get("keep_clear")), hollow=bool(it.get("hollow")),
                      note=it.get("note"), material=it.get("material"))
            dims = {}
            if "box" in it:
                x0, y0, z0, dx, dy, dz = self.P.eval(it["box"], local)
                b.box = _box(x0, y0, z0, dx, dy, dz)
                dims = dict(dx=abs(dx), dy=abs(dy), dz=abs(dz))
            if "cyl" in it:
                c = self.P.eval(it["cyl"], local)
                b.cyl = dict(c=tuple(c["c"]), r=c["r"], w=c["w"])
                cx, cy, cz = c["c"]
                b.box = (cx - c["r"], cy - c["w"] / 2, cz - c["r"], cx + c["r"], cy + c["w"] / 2, cz + c["r"])
            if "bar" in it:
                br = self.P.eval(it["bar"], local)
                b.bar = dict(p0=tuple(br["p0"]), p1=tuple(br["p1"]), w=br["w"], h=br["h"])
                dims = dict(length=math.dist(br["p0"], br["p1"]))
            if "point" in it:
                b.cog = tuple(self.P.eval(it["point"], local))
            if "cog" in it:
                b.cog = tuple(self.P.eval(it["cog"], local))
            if b.cog is None and b.box is not None:
                b.cog = _centre(b.box)
            if b.bar is not None and b.cog is None:
                b.cog = tuple((p + q) / 2 for p, q in zip(b.bar["p0"], b.bar["p1"]))
            if it.get("tank"):
                b.extra["tank"] = True
            if it.get("net"):
                b.extra["net"] = dict(it["net"])
            if it.get("water"):
                b.load = "water"
            if mass is not None:
                self._mass(b, mass, it, dims, local)
            if "parts" in it:
                self._parts(b, [self._part(p, local) for p in it["parts"]])
            out.append(b)
        return out

    def _part(self, p: dict, local: dict) -> dict:
        """A part of a line with its mass: its own `kg`, or for a shear panel's sheet (`panel`) the sheet as the chassis
        data cuts it (Chassis.panel_mass), its item naming the sheet's thickness and material from that data."""
        if "panel" not in p:
            return dict(p, kg=self.P.eval(p["kg"], local))
        m = self.chassis.panel_mass(p["panel"])
        return dict(p, item=p["item"].format(t=m["t"], material=m["material"]), kg=m["kg"],
                    source=(f"Calculated: {m['area_m2']:.3f} m2 as cut, its tongues and their roots' fillets in, its "
                            f"{m['holes']} bolt holes out, {m['t']:g} mm at {m['density']:g} kg/m3, {m['steel_kg']:.1f} kg, and "
                            f"{m['zinc_kg']:.1f} kg of zinc on both faces at AS/NZS 4680's {1000 * m['zinc_kg_m2']:g} g/m2 "
                            f"(Chassis.panel_mass)"))

    @staticmethod
    def _parts(b: Block, parts: list[dict]):
        """A line made of bought and made parts, each with its own mass basis (report 13): maker and retailer figures
        are spec (0 % growth), calculated 7 % and estimates 20 % (MASS-06)."""
        mat = {"maker": "spec", "retailer": "spec", "spec": "spec", "calculated": "calculated", "estimate": "estimate"}
        rows = [dict(item=p["item"], kg=float(p["kg"]), maturity=mat[p["basis"]], source=p.get("source", "")) for p in parts if float(p["kg"]) > 0]
        b.mass_kg = sum(r["kg"] for r in rows)
        b.basis, b.qty, b.unit_mass = "declared", 1, b.mass_kg
        b.growth_frac = sum(r["kg"] * GROWTH[r["maturity"]] for r in rows) / b.mass_kg if b.mass_kg else 0.0
        by = {}
        for r in rows:
            by[r["maturity"]] = by.get(r["maturity"], 0.0) + r["kg"]
        b.maturity = max(by, key=by.get)
        b.extra["parts"] = rows
        b.source = ". ".join(f"{r['item']} {r['kg']:g} kg ({'maker or retailer' if r['maturity'] == 'spec' else r['maturity']}"
                             f"{', ' + r['source'] if r['source'] else ''})" for r in rows)
        b.mass_note = ", ".join(f"{v:.1f} kg {'maker or retailer' if k == 'spec' else k}" for k, v in by.items())

    def _mass(self, b: Block, m: Mass, it: dict, dims: dict, local: dict):
        b.maturity, b.source, b.mass_note, b.basis = m.maturity, m.source, m.note, m.basis
        if m.basis == "declared":
            b.mass_kg = m.unit_kg if m.unit_kg is not None else m.total_kg
            b.unit_mass, b.qty = m.unit_kg, 1
        else:
            meas = it["mass"].get("measure")
            if meas is not None:
                v = self.P.eval(meas, {**local, **dims})
            elif "length" in dims:
                v = dims["length"]
            else:
                raise ValueError(f"{b.iid}: per-length or per-area mass needs `measure`")
            if m.basis == "per_length":
                b.qty, b.unit_mass = v / 1000, m.kg_per_m
            else:
                b.qty, b.unit_mass = v / 1e6, m.kg_per_m2
            b.mass_kg = b.qty * b.unit_mass

    def _stations(self) -> list[dict]:
        """Crossmember stations: the fixed ones (body ends, XT kit, battery bay) and intermediate ones at no more than
        xm_max_pitch, except in the tank and battery bays. Each gives the station's front face X."""
        cm = self.td["crossmembers"]
        V = self.V
        w = V["xm_w"]
        # a station whose crossmember is wider than xm_w along X gives its own width `w` (the XT hinge crossmembers)
        fixed = [dict(id=f["id"], x=self.P.eval(f["x"], {}), **({"w": self.P.eval(f["w"], {})} if "w" in f else {})) for f in cm["fixed"]]
        fixed.sort(key=lambda f: f["x"])
        keep_out = {tuple(k) for k in cm["keep_out"]}
        stations = []
        for a, b in zip(fixed, fixed[1:]):
            stations.append(a)
            if (a["id"], b["id"]) in keep_out:
                continue
            span = b["x"] - (a["x"] + a.get("w", w))
            n = math.ceil(span / V["xm_max_pitch"]) - 1 if span > V["xm_max_pitch"] else 0
            for k in range(1, n + 1):
                stations.append(dict(id=f"between {a['id']} and {b['id']} ({k})", x=a["x"] + a.get("w", w) + span * k / (n + 1) - w / 2,
                                     generated=True))
        stations.append(fixed[-1])
        return stations

    def _crossmembers(self) -> list[Block]:
        """The designed chassis and drawbar (cad/chassis.py, CHASSIS.md) as mass lines and envelopes: every member,
        fitting and the galvanising."""
        ch = self.chassis
        galv = "hot-dip galvanised after fabrication"
        plate = ch.data["material"]["plate"].split(" (")[0]
        out = []
        for m in ch.members:
            b = Block(iid=m.id, id=m.id, name=m.name, system="chassis", cog=m.cog, mass_kg=m.mass_kg, maturity="calculated",
                      source=f"Calculated: {m.length:.0f} mm of {m.sec.name} at {m.sec.kg_m} kg/m (report 11 section table, Austube Mills DCT)",
                      basis="per_length", unit_mass=m.sec.kg_m, qty=m.length / 1000, note=m.note or None,
                      material=f"{m.sec.name}, {m.sec.grade} steel (AS/NZS 1163), {galv}",
                      extra=dict(member=m, role=m.role, station=m.station))
            if m.role == "drawbar" and m.p0[1] != m.p1[1]:
                b.bar = dict(p0=m.p0, p1=m.p1, w=m.sec.b, h=m.sec.d)
            else:
                b.box = m.box()
            out.append(b)
        for f in ch.fittings:
            n = len(f.at)
            cog = tuple(sum(p[i] for p in f.at) / n for i in range(3))
            system = "drawbar" if f.id.startswith("DB-") else "chassis"
            spec = next(d for d in ch.data["fittings"] if d["id"] == f.id)
            if f.kind == "plate":
                material = f"{f.t:g} mm plate, {plate}, {galv}"
            elif f.kind == "tube":
                sec = ch.sections[spec["section"]]
                material = f"{sec.name}, {sec.grade} steel (AS/NZS 1163), {galv}"
            else:
                material = spec.get("material")
            b = Block(iid=f.id, id=f.id, name=f.name, system=system, cog=cog, mass_kg=f.mass_kg, maturity=f.maturity, source=f.source,
                      unit_mass=f.mass_each, qty=f.qty, material=material, extra=dict(fitting=f))
            if "box" in spec:
                b.box = _box(*ch.P.eval(spec["box"], {}))
            out.append(b)
        g = ch.galvanising()
        zinc = [(m.area_m2 * ch.galv_rate(m.sec.t), m.cog) for m in ch.members] + \
            [(f.area_m2_each * ch.galv_rate(f.t) / len(f.at) * f.qty, p) for f in ch.fittings if f.kind in ("plate", "tube", "angles") for p in f.at]
        tot = sum(m for m, _ in zinc)
        cog = tuple(sum(m * c[i] for m, c in zinc) / tot for i in range(3))
        out.append(Block(iid="CH-G01", id="CH-G01", name="Hot-dip galvanising to AS/NZS 4680 after fabrication, inside and out",
                         system="chassis", cog=cog, mass_kg=g["mass_kg"], maturity="calculated", material="Zinc",
                         source=(f"Calculated: {g['area_m2']:.1f} m2 inside and out at the AS/NZS 4680 minimum average coating masses "
                                 "(report 11 section 1.4)")))
        return out

    def apply_weighed(self, stages: list[dict]) -> list[dict]:
        """Scale the built parts of each weighed stage to its weighbridge figure (report 02 MASS-07)."""
        out = []
        for st in stages:
            lines = [b for b in self.blocks if b.load == "tare" and b.mass_kg > 0 and _stage_of(b) in st["stage"]]
            model = sum(b.mass_kg for b in lines)
            f = st["mass_kg"] / model if model else 1.0
            for b in lines:
                b.mass_kg *= f
                b.maturity = "weighed"
            out.append(dict(id=st["id"], model_kg=model, weighed_kg=st["mass_kg"], difference_pct=100 * (f - 1)))
        return out

    # -- views of the layout ---------------------------------------------
    def find(self, iid) -> Block:
        return next(b for b in self.blocks if b.iid == iid)

    def tanks(self) -> list[Block]:
        return [b for b in self.blocks if b.extra.get("tank")]

    def tank_capacity_l(self) -> float:
        return sum((t.box[3] - t.box[0]) * (t.box[4] - t.box[1]) * (t.box[5] - t.box[2]) for t in self.tanks()) / 1e6

    def tank_nets(self) -> dict:
        """Each water tank's net capacity (review I2-40), by the grey tank's rule: the inside of its walls less a 10 mm air
        gap under its top and its baffles, each a sheet of the wall's thickness across the tank (`cross`) or along it
        (`along`), for the inside's height less the air gap, and less the notches in its corners (tank_notches), each
        the inside's triangle there over the notch's height and its two walls. The fresh tanks' sum is what `water_full_l`
        may be."""
        out = {}
        for b in self.blocks:
            n = b.extra.get("net")
            if not n or b.box is None:
                continue
            t, gap = float(n["wall"]), float(n["air_gap"])
            lx, ly, lz = (b.box[3] - b.box[0] - 2 * t, b.box[4] - b.box[1] - 2 * t, b.box[5] - b.box[2] - 2 * t)
            h = lz - gap
            cross, along = int(n.get("cross", 0)), int(n.get("along", 0))
            baffles = (cross * ly + along * lx - cross * along * t) * t * h
            w0, w1 = b.box[2] + t, b.box[2] + t + h          # the water's column inside the walls
            notches = self.tank_notches(b)
            inside = self._inside_volume(b, notches, t, w0, w1)
            notched = lx * ly * h - inside
            out[b.id] = dict(inside_mm=[round(lx, 1), round(ly, 1), round(lz, 1)], inside_l=lx * ly * lz / 1e6,
                             water_h_mm=h, baffles_l=baffles / 1e6, notches_l=notched / 1e6, notches=len(notches),
                             pockets=sum(1 for nt in notches if nt.get("kind") == "box"),
                             net_l=(inside - baffles) / 1e6,
                             cross=cross, along=along, wall_mm=t, air_gap_mm=gap, fresh=bool(b.extra.get("tank")))
        return out

    def _inside_volume(self, b, notches: list, t: float, w0: float, w1: float) -> float:
        """The volume inside tank b's walls from w0 to w1 (mm3), less every notch grown by the walls round it, read in slabs
        at each notch's inner top and bottom: in each the inside's plan cut by the corner notches' inner faces, less the
        pockets' inner boxes (_minus_boxes), so a place two notches share is taken once."""
        x0, y0, _, x1, y1, _ = b.box
        zs = sorted({w0, w1} | {v for nt in notches for v in nt["inner_z"] if w0 < v < w1})
        vol = 0.0
        for za, zb in zip(zs, zs[1:]):
            zm = (za + zb) / 2
            poly = [(x0 + t, y0 + t), (x1 - t, y0 + t), (x1 - t, y1 - t), (x0 + t, y1 - t)]
            rects = []
            for nt in notches:
                if not nt["inner_z"][0] <= zm <= nt["inner_z"][1]:
                    continue
                if nt.get("kind") == "box":
                    r = nt["inner"]
                    rects.append((r[0], r[1], r[3], r[4]))
                    continue
                (nx, ny), (cx, cy) = nt["normal"], nt["corner"]
                poly = _clip(poly, nx, ny, nx * cx + ny * cy + nt["keep"] + t * math.hypot(nx, ny))
            vol += sum(_area(pc) for pc in self._minus_boxes(poly, rects)) * (zb - za)
        return vol

    def fresh_net_l(self) -> float:
        return sum(v["net_l"] for v in self.tank_nets().values() if v["fresh"])

    def tank_notches(self, b) -> list[dict]:
        """The notches in tank b's corners round the hinge gussets CH-P08 (xt_hinges `gusset`), where its `net` gives a
        `notch_clear`: where a gusset reaches into the tank's box, the tank's corner is cut away in plan along a line
        parallel to the gusset's long side and `notch_clear` mm outside it, over the gusset's depth and `notch_clear`
        above and under it, so the tank keeps that clearance to the steel. Each notch gives its corner's triangle in
        plan (`poly`), its z range, the half-plane the tank keeps (n . p >= c), and the inside's lost triangle's area
        and z range for the tank's walls `wall` thick."""
        n = b.extra.get("net") or {}
        clear = n.get("notch_clear")
        if clear is None or b.box is None:
            return []
        ch, t = self.chassis, float(n["wall"])
        sec = ch.sections[next(f for f in ch.data["fittings"] if f["id"] == "CH-P08")["section"]]
        x0, y0, z0, x1, y1, z1 = b.box
        out = []
        for g in ch.hinge_gussets():
            gz0, gz1 = g["z"] - sec.d / 2 - clear, g["z"] + sec.d / 2 + clear
            if gz1 <= z0 or gz0 >= z1:
                continue
            e, s = g["face"], g["side"]
            xf, yw = g["p0"][0], g["p1"][1]                 # the crossmember's face and the rail's inner web
            a_t = (x0 - xf) if e > 0 else (xf - x1)          # the tank's end from the crossmember's face
            c_t = s * (yw - (y1 if s > 0 else y0))           # the tank's side from the rail's web
            if a_t < 0 or c_t < 0:
                continue                                     # the tank lies on the crossmember's or the rail's other side
            reach = math.dist(g["p0"], (xf, yw, g["p0"][2])) + sec.b / 2 * math.sqrt(2) + clear * math.sqrt(2)
            leg = reach - a_t - c_t
            if leg <= 0:
                continue

            def world(a, c):
                return (xf + e * a, yw - s * c)

            inner = reach + t * math.sqrt(2) - (a_t + t) - (c_t + t)
            out.append(dict(fitting="CH-P08", gusset=g["id"], poly=[world(a_t, c_t), world(reach - c_t, c_t), world(a_t, reach - a_t)],
                            z0=max(gz0, z0), z1=min(gz1, z1), normal=(e, -s), corner=(xf, yw), keep=reach, clear=clear,
                            inner_area=max(0.0, inner) ** 2 / 2, inner_z=(gz0 - t, gz1 + t)))
        out += self._corner_chamfers(b, clear, t)
        out += self._part_notches(b, clear, t)
        out += self._arm_pockets(b, t)
        out += self._bearer_pockets(b, t)
        return out

    def _arm_pockets(self, b, t: float) -> list[dict]:
        """The steps cut up into tank b's bottom edges over the XT arms' pivot tubes and inner legs (Chassis.arm_cuts), so
        the tank keeps FIT-05's clearance from each arm over its travel. Inside, the tank's `t` walls go round each step."""
        from .chassis import arm_clear
        out = []
        for c in self.chassis.arm_cuts(b.box):
            inner = (c[0] - t, c[1] - t, c[2], c[3] + t, c[4] + t, c[5] + t)
            out.append(dict(fitting="XT arm", gusset=None, kind="box", box=c, z0=c[2], z1=c[5], clear=arm_clear(), inner=inner,
                            inner_z=(inner[2], inner[5])))
        return out

    def _bearers_spec(self) -> dict | None:
        """The fresh tanks' bearers' spec, UF-01B's `bearers`, which also carries the front guard's hangers' bolts."""
        return self._bearer_lines().get("UF-01B")

    def _bearer_lines(self) -> dict:
        """Every line that carries a tank's bearers, its id to its `bearers` spec: the fresh tanks' UF-01B and the grey
        tank's UF-08B (I2-109, I2-122)."""
        return {i["id"]: i["bearers"] for i in self.td["items"] if i.get("bearers")}

    def tank_bearers(self, line: str | None = None) -> list[dict]:
        """The tanks' bearers, UF-01B under the fresh tanks (I2-109) and UF-08B under the grey tank (I2-122), or one line's,
        each a hot-dip galvanised steel angle bolted through a crossmember's webs under a tank's end, a pair either side of
        the centreline at each place the line's `bearers` gives (from and to mm off the centreline), on the member it names
        or the crossmember at its `station`: its upright leg on the crossmember's face from `z`, high enough to keep FIT-05's
        clearance from the arms' pivot tubes and legs over their travel and SVC-01's from the runs, its foot reaching under
        the tank's end with the rubber strip on it, and its `bolts` `per` bolts through the upright and the crossmember's
        webs `z` over the foot's underside and `end` from the angle's ends. A place may set its own `z`, `up`, `foot` and
        `bolt_z`. Each with its line, tank, member, face, side, Y range, boxes (upright, foot, rubber), bolts, the rubber's
        top, where the tank's end sits, and the angle, bolts and clearances it was placed with."""
        out = []
        for lid, sp in self._bearer_lines().items():
            if line is not None and lid != line:
                continue
            out += self._line_bearers(lid, sp)
        return out

    def _line_bearers(self, lid: str, sp: dict) -> list[dict]:
        rub = float(sp["rubber"])
        members = {m.id: m for m in self.chassis.members}
        stations = {m.station: m for m in self.chassis.members if m.role.startswith("cm")}
        out = []
        for pl in sp["places"]:
            a = dict(sp["angle"], **{k: float(pl[k]) for k in ("up", "foot") if k in pl})
            bo = dict(sp["bolts"], **({"z": float(pl["bolt_z"])} if "bolt_z" in pl else {}))
            zf = float(self.P.eval(pl.get("z", sp["z"]), {}))
            cm = members[pl["member"]] if "member" in pl else stations[pl["station"]]
            e = 1 if pl["face"] == "rear" else -1          # the way the foot reaches from the crossmember's face
            face = cm.p0[0] + e * cm.sec.b / 2
            ux, fx, rx = (tuple(sorted((face + e * u0, face + e * u1))) for u0, u1 in ((0, a["t"]), (0, a["foot"]), (a["t"], a["foot"])))
            for s in (-1, 1):
                ya, yb = sorted((s * pl["y"][0], s * pl["y"][1]))
                n = int(bo["per"])
                ys = [ya + bo["end"] + (yb - ya - 2 * bo["end"]) * k / (n - 1) for k in range(n)] if n > 1 else [(ya + yb) / 2]
                boxes = dict(upright=(ux[0], ya, zf, ux[1], yb, zf + a["up"]), foot=(fx[0], ya, zf, fx[1], yb, zf + a["t"]),
                             rubber=(rx[0], ya, zf + a["t"], rx[1], yb, zf + a["t"] + rub))
                out.append(dict(id=f"{lid}-{cm.id}{'F' if e < 0 else 'B'}{'K' if s < 0 else 'R'}", line=lid, tank=pl["tank"], member=cm.id,
                                face=pl["face"], face_x=face, e=e, side=s, y=(ya, yb), length=yb - ya, boxes=boxes,
                                bolts=[(face, y, zf + bo["z"]) for y in ys], z_top=zf + a["t"] + rub,
                                angle=a, bolt=bo, member_fu=float(sp["member_fu"]), clear=float(sp["clear"])))
        return out

    def bearer_parts(self, line: str | None = None) -> list[tuple[str, tuple]]:
        """Every leg and rubber strip of the tanks' bearers (tank_bearers), or one line's, each (name, box), which the 3D
        model draws and FIT-03, FIT-05, FIT-08 and SVC-01 read."""
        return [(f"{br['id']}'s {k}", bx) for br in self.tank_bearers(line) for k, bx in br["boxes"].items()]

    def _bearer_pockets(self, b, t: float) -> list[dict]:
        """The steps cut up into tank b's ends over its bearers' feet (tank_bearers, I2-109, I2-122): from the tank's end to
        the foot's toe and over the foot's Y range, grown by the line's `clear` on those sides, and from the tank's bottom up
        to the rubber's top, where the tank's end sits on the rubber. Inside, the tank's `t` walls go round each step."""
        x0, y0, z0, x1, y1, z1 = b.box
        out = []
        for br in self.tank_bearers():
            if br["tank"] != b.id:
                continue
            c = br["clear"]
            fx0, ya, _, fx1, yb, _ = br["boxes"]["foot"]
            px0, px1 = (x0, fx1 + c) if br["e"] > 0 else (fx0 - c, x1)
            box = (max(px0, x0), max(ya - c, y0), z0, min(px1, x1), min(yb + c, y1), br["z_top"])
            if box[0] >= box[3] or box[1] >= box[4] or box[5] <= z0:
                continue
            inner = (box[0] - t, box[1] - t, box[2], box[3] + t, box[4] + t, box[5] + t)
            out.append(dict(fitting=br["id"], gusset=None, kind="box", box=box, z0=box[2], z1=box[5], clear=c, inner=inner,
                            inner_z=(inner[2], inner[5])))
        return out

    def guard_openings(self, b, clear: float = 10.0) -> list[tuple]:
        """The openings in the front tank's guard, UF-03's piece ahead of its first gap, round the XT kit's parts that pass
        through its sheet over the arms' travel (Chassis.xt_parts): the front airbags and the front shocks. Each opening is
        a part's boxes where they cross the sheet's height, grown by `clear`, FIT-03's 10 mm, in plan and cut to the piece,
        (x0, y0, x1, y1). A part box that reaches the piece's side opens it to that edge."""
        model = next(i for i in self.td["items"] if i["id"] == "UF-03").get("model") or {}   # none when the models are taken out
        gaps = sorted(self.P.eval(model.get("gaps", []), {}))
        half = self.P.eval(model.get("half", "rail_in"), {})
        x0, _, z0, x1, _, z1 = b.box
        px1 = x0 + gaps[0][0] if gaps else x1
        out = []
        for p in (p for p in self.xt_parts() if p["id"].startswith(("XT-BAG-", "XT-SHOCK-"))):   # the parts that move through it
            rects = [(bx[0] - clear, bx[1] - clear, bx[3] + clear, bx[4] + clear) for bx in p["boxes"] if bx[2] < z1 and bx[5] > z0]
            if not rects:
                continue
            r = [max(min(q[0] for q in rects), x0), max(min(q[1] for q in rects), -half), min(max(q[2] for q in rects), px1),
                 min(max(q[3] for q in rects), half)]
            if px1 - r[2] < GUARD_STRIP_MIN:     # out through the piece's rear edge, so no sliver carries the strips beside it (I2-113)
                r[2] = px1
            if r[0] - x0 < GUARD_STRIP_MIN:
                r[0] = x0
            if r[0] < r[2] and r[1] < r[3]:      # to 0.1 mm outward, so an opening cut to the piece's edge leaves no sliver
                out.append((math.floor(round(r[0] * 10, 6)) / 10, math.floor(round(r[1] * 10, 6)) / 10,
                            math.ceil(round(r[2] * 10, 6)) / 10, math.ceil(round(r[3] * 10, 6)) / 10))
        out += [(c[0], c[1], c[3], c[4]) for c in self.chassis.arm_cuts((x0, -half, z0, px1, half, z1))]   # its front corners over the arms
        return out

    def xt_parts(self) -> list[dict]:
        """The XT kit's parts between the rails at Cruisemaster's places (Chassis.xt_parts), once."""
        if getattr(self, "_xt_parts", None) is None:
            self._xt_parts = self.chassis.xt_parts()
        return self._xt_parts

    def _part_notches(self, b, clear: float, t: float) -> list[dict]:
        """The pockets in tank b round the XT kit's parts that reach into its box (Chassis.xt_parts): the airbags and their
        top brackets, the shock absorbers over the arm's whole travel and their brackets. Each pocket is the part's box
        grown by `clear`, cut from the side of the tank it reaches, and from the bottom or top where it would leave less
        than two walls, so the tank keeps that clearance to the part. Inside, the tank's `t` walls go round the pocket."""
        x0, y0, z0, x1, y1, z1 = b.box
        out = []
        for p in self.xt_parts():
            for bx in p["boxes"]:
                g = (bx[0] - clear, bx[1] - clear, bx[2] - clear, bx[3] + clear, bx[4] + clear, bx[5] + clear)
                if overlap(g, b.box) <= 0:
                    continue
                c = [max(g[0], x0), max(g[1], y0), max(g[2], z0), min(g[3], x1), min(g[4], y1), min(g[5], z1)]
                c[2] = z0 if c[2] - z0 < 2 * t else c[2]
                c[5] = z1 if z1 - c[5] < 2 * t else c[5]
                if not (c[0] <= x0 or c[3] >= x1 or c[1] <= y0 or c[4] >= y1 or c[2] <= z0 or c[5] >= z1):
                    near = c[1] - y0 < y1 - c[4]          # open to the nearer side, so the pocket can be made
                    c[1 if near else 4] = y0 if near else y1
                inner = (c[0] - t, c[1] - t, c[2] - (t if c[2] > z0 else 0.0), c[3] + t, c[4] + t, c[5] + (t if c[5] < z1 else 0.0))
                out.append(dict(fitting=p["id"], gusset=None, kind="box", box=tuple(c), z0=c[2], z1=c[5], clear=clear,
                                inner=inner, inner_z=(inner[2], inner[5])))
        return out

    @staticmethod
    def _minus_boxes(poly: list, rects: list) -> list[list]:
        """The convex plan polygon poly less the plan rectangles `rects` (x0, y0, x1, y1), as convex pieces: poly cut in
        strips along X at every rectangle's ends, and each strip across at the sides of the rectangles that cover it."""
        if len(poly) < 3:
            return []
        if not rects:
            return [poly]
        lo, hi = min(p[0] for p in poly), max(p[0] for p in poly)
        xs = sorted({lo, hi} | {v for r in rects for v in (r[0], r[2]) if lo < v < hi})
        out = []
        for xa, xb in zip(xs, xs[1:]):
            strip = _clip(_clip(poly, 1, 0, xa), -1, 0, -xb)
            if len(strip) < 3 or xb - xa < 1e-6:
                continue
            ylo, yhi = min(p[1] for p in strip), max(p[1] for p in strip)
            y, free = ylo, []
            for a, c in sorted((r[1], r[3]) for r in rects if r[0] <= xa + 1e-6 and r[2] >= xb - 1e-6):
                if a > y:
                    free.append((y, min(a, yhi)))
                y = max(y, c)
            if y < yhi:
                free.append((y, yhi))
            for a, c in free:
                piece = _clip(_clip(strip, 0, 1, a), 0, -1, -c)
                if len(piece) >= 3 and c - a > 1e-6:
                    out.append(piece)
        return out

    def _corner_chamfers(self, b, clear: float, t: float) -> list[dict]:
        """The chamfers in tank b's corners round the other chassis fittings that reach into its box at a corner (the
        jacking pads CH-P06 were one until they went for the arms' jacking points): the corner cut away in plan at 45 degrees through
        the far corner of the fitting's place grown by `clear`, from `clear` under it to `clear` over it, or to the tank's
        bottom or top where less than two walls would be left. A fitting the data gives only one mass point for, fewer
        places than its count, has no place to clear."""
        from .chassis import fitting_boxes
        ch = self.chassis
        x0, y0, z0, x1, y1, z1 = b.box
        out = []
        for f in ch.fittings:
            spec = next(d for d in ch.data["fittings"] if d["id"] == f.id)
            if spec.get("poses") == "hinge_gussets" or len(f.at) < f.qty:
                continue
            for P in fitting_boxes(ch, f):
                if overlap(P, b.box) <= 0:
                    continue
                corner = next(((xc, yc) for xc in (x0, x1) for yc in (y0, y1)
                               if P[0] - clear <= xc <= P[3] + clear and P[1] - clear <= yc <= P[4] + clear), None)
                if corner is None:
                    continue                                 # not at a corner: FIT-03 reads the clash
                xc, yc = corner
                dx, dy = (1 if xc == x0 else -1), (1 if yc == y0 else -1)
                keep = max(dx * (P[0] - clear - xc), dx * (P[3] + clear - xc)) + max(dy * (P[1] - clear - yc), dy * (P[4] + clear - yc))
                za, zb = P[2] - clear, P[5] + clear
                za, zb = (z0 if za - z0 < 2 * t else za), (z1 if z1 - zb < 2 * t else zb)
                out.append(dict(fitting=f.id, gusset=None, poly=[(xc, yc), (xc + dx * keep, yc), (xc, yc + dy * keep)],
                                z0=max(za, z0), z1=min(zb, z1), normal=(dx, dy), corner=(xc, yc), keep=keep, clear=clear,
                                inner_area=max(0.0, keep + t * math.sqrt(2) - 2 * t) ** 2 / 2,
                                inner_z=(za - (t if za > z0 else 0.0), zb + (t if zb < z1 else 0.0))))
        return out

    def tank_pieces(self, b) -> list[tuple]:
        """Tank b notched round the gussets, the fittings and the XT kit's parts as convex slabs, each (box, poly): its box
        cut at every notch's top and bottom, in each slab the plan's rectangle less the notches' corners there, and that
        less the pockets round the kit's parts in convex pieces (_minus_boxes)."""
        x0, y0, z0, x1, y1, z1 = b.box
        notches = b.extra.get("notches") or self.tank_notches(b)
        zs = sorted({z0, z1} | {v for nt in notches for v in (nt["z0"], nt["z1"])})
        out = []
        for za, zb in zip(zs, zs[1:]):
            poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            rects = []
            for nt in notches:
                if nt["z0"] <= za + 1e-9 and zb <= nt["z1"] + 1e-9:
                    if nt.get("kind") == "box":
                        r = nt["box"]
                        rects.append((r[0], r[1], r[3], r[4]))
                        continue
                    (nx, ny), (cx, cy) = nt["normal"], nt["corner"]
                    poly = _clip(poly, nx, ny, nx * cx + ny * cy + nt["keep"])
            if not rects:
                out.append(((x0, y0, za, x1, y1, zb), poly if len(poly) != 4 else None))
                continue
            for pc in self._minus_boxes(poly, rects):
                out.append(((min(p[0] for p in pc), min(p[1] for p in pc), za, max(p[0] for p in pc), max(p[1] for p in pc), zb), pc))
        return out

    def water_cog(self, litres: float):
        ts = self.tanks()
        area = sum((t.box[3] - t.box[0]) * (t.box[4] - t.box[1]) for t in ts)
        h = litres * 1e6 / area if area else 0
        x = sum((t.box[3] - t.box[0]) * (t.box[4] - t.box[1]) * _centre(t.box)[0] for t in ts) / area
        y = sum((t.box[3] - t.box[0]) * (t.box[4] - t.box[1]) * _centre(t.box)[1] for t in ts) / area
        return (x, y, ts[0].box[2] + h / 2)

    def zone_lengths(self) -> dict:
        V = self.V
        return dict(bed=V["bed_x1"] - V["in_x0"], living=V["rear_x0"] - V["bed_x1"], rear=V["in_x1"] - V["rear_x0"],
                    interior=V["in_x1"] - V["in_x0"])

    # -- mass and load cases ---------------------------------------------
    def case_lines(self, case) -> list[tuple[Block, float]]:
        """(block, mass) aboard in a load case."""
        water = self.P.eval(case.water_l, {})
        out = []
        for b in self.blocks:
            if b.load == "none" or b.keep_clear:
                continue
            if b.load == "tare":
                out.append((b, b.mass_kg))
            elif b.load == "water":
                if water > 0:
                    w = Block(**{**b.__dict__, "cog": self.water_cog(water), "mass_kg": water})
                    out.append((w, water))
            elif b.load in case.load:
                out.append((b, b.mass_kg))
        return out

    def evaluate_case(self, case) -> dict:
        xa = self.V["axle_x"]
        res = {}
        for basis in ("nominal", "growth"):
            items = [(m * (1 + b.growth) if basis == "growth" else m, b.cog) for b, m in self.case_lines(case)]
            M = sum(m for m, _ in items)
            cog = [sum(m * c[i] for m, c in items) / M for i in range(3)]
            ball = sum(m * (xa - c[0]) for m, c in items) / xa
            axle = M - ball
            # the ball sits on the centreline, so the axle group's two sides carry the whole lateral moment
            side = M * cog[1] / self.V["track"]
            road, kerb = axle / 2 + side, axle / 2 - side
            res[basis] = dict(mass_kg=M, cog=cog, towball_kg=ball, towball_pct=100 * ball / M, axle_kg=axle,
                              tyre_load_kg=1.2 * axle / 4, side_kg=dict(road=road, kerb=kerb),
                              tyre_load_side_kg=1.2 * max(road, kerb) / 2)
        water = self.P.eval(case.water_l, {})
        return dict(id=case.id, name=case.name, aboard=case.aboard, water_l=water, **res)

    # -- geometry checks ------------------------------------------------------
    def shapes(self, b) -> list[tuple]:
        """Every place block b stands in, each (box, poly) as shape_gap reads it: a chassis fitting at each of its places
        (fitting_boxes), a hinge gusset as the prism of its cut outline in plan, a tank notched round the gussets as its
        slabs (tank_pieces) and any other block as its own box. So a fitting placed in several places is read at each."""
        if "fitting" in b.extra:
            from .chassis import fitting_boxes
            f = b.extra["fitting"]
            if len(f.at) < f.qty:              # one mass point for many parts, the body mount nut plates CH-P14: no place
                return []
            boxes = fitting_boxes(self.chassis, f)
            spec = next(d for d in self.chassis.data["fittings"] if d["id"] == f.id)
            if spec.get("poses") == "hinge_gussets":
                return [(bx, [tuple(p) for p in g["outline"]]) for bx, g in zip(boxes, self.chassis.hinge_gussets())]
            return [(bx, None) for bx in boxes]
        if b.extra.get("notches"):
            return self.tank_pieces(b)
        if b.id in self._bearer_lines():
            return [(bx, None) for _, bx in self.bearer_parts(b.id)]
        return [(b.box, None)] if b.box is not None else []

    def xt_blocks(self) -> list[Block]:
        """The XT kit's parts between the rails (xt_parts) as blocks the fit checks and the services' clearance read, each
        with its boxes in `extra`. Their mass is the kit's line RG-01's, so they are no line of their own."""
        return [Block(iid=p["id"], id="RG-01", name=f"Cruisemaster XT, {p['what']} ({p['wheel']})", system="running_gear",
                      box=p["boxes"][0], load="none", extra=dict(boxes=p["boxes"], part=p)) for p in self.xt_parts()]

    def fitting_parts(self) -> list[tuple[str, tuple]]:
        """Every chassis fitting at every place it stands, each (name, shape) as shape_gap reads it (shapes): a hinge
        gusset as the prism of its cut outline under its own id, a hinge cheek's plate and its step under the cheek's id,
        the shear panel's angles under each piece's id and any other fitting under its id at each of its places."""
        ch, out = self.chassis, []
        for b in self.blocks:
            if "fitting" not in b.extra:
                continue
            f = b.extra["fitting"]
            spec = next(d for d in ch.data["fittings"] if d["id"] == f.id)
            shapes = self.shapes(b)
            if spec.get("poses") == "hinge_gussets":
                names = [g["id"] for g in ch.hinge_gussets()]
            elif spec.get("poses") == "hinge_cheeks":
                names = [c["id"] + ("'s step" if k else "") for c in ch.hinge_cheeks() for k, _ in enumerate(c["boxes"])]
            elif f.kind == "angles":
                names = [p["id"] for p in ch.panel_pieces() if p["galvanised"] for _ in p["boxes"]]
            else:
                names = [f.id if len(shapes) == 1 else f"{f.id} at X {s[0][0] / 2 + s[0][3] / 2:,.0f}, Y {s[0][1] / 2 + s[0][4] / 2:+,.0f}" for s in shapes]
            out += list(zip(names, shapes))
        return out

    def guard_pieces(self) -> list[tuple[str, tuple]]:
        """The tanks' guard UF-03 as the 3D model draws it, each (name, shape) as shape_gap reads it: the front tank's
        plate in the pieces its model's `gaps` leave between the rails, `half` either side of the centreline over the
        guard's depth (tank_guard), the first piece less the openings round the front airbags and shocks that the line
        carries for its model (Layout.guard_openings) in convex pieces, the piece behind the last gap being the rear bay's
        shear panel where the line carries it, and that panel's sheet as the chassis data cuts it, each of its parts and
        tongues at the sheet's thickness under its angles' flat legs (shear_panel)."""
        from .model import products as PR
        from .trailer_model import model_specs
        b = next(b for b in self.blocks if b.id == "UF-03")
        opts, bx = PR.placements(model_specs(self)["UF-03"], b, self)[0]
        W, yc = bx[3] - bx[0], (bx[1] + bx[4]) / 2
        half = opts.get("half", (bx[4] - bx[1]) / 2)
        cuts = [0.0] + [u for g in sorted(opts.get("gaps", [])) for u in g] + [W]
        pieces = list(zip(cuts[::2], cuts[1::2]))
        pn = b.extra.get("panel")
        fronts = [(bx[0] + u0, yc - half, bx[2], bx[0] + u1, yc + half, bx[5]) for u0, u1 in (pieces[:-1] if pn else pieces)]
        out = [("UF-03's front piece", (f, None)) for f in fronts[1:]]
        if fronts:
            f = fronts[0]
            plan = [(f[0], f[1]), (f[3], f[1]), (f[3], f[4]), (f[0], f[4])]
            out[:0] = [("UF-03's front piece", ((min(p[0] for p in pc), min(p[1] for p in pc), f[2], max(p[0] for p in pc), max(p[1] for p in pc), f[5]), pc))
                       for pc in self._minus_boxes(plan, b.extra.get("openings") or [])]
        if pn:
            zt, sh = pn["z_top"], pn["sheet"]
            out += [("UF-03's rear piece, the shear panel's sheet", ((x0, y0, zt - pn["t"], x1, y1, zt), None)) for x0, y0, x1, y1 in sh["parts"] + sh["tongues"]]
        return out

    def guard_hanger_parts(self) -> list[tuple[str, tuple]]:
        """The front tank's guard's hanger angles (I2-104), each leg (name, box), which the 3D model draws (guard_hangers)
        and FIT-05 and FIT-08 read: a pair on the rails' inner webs at the middle of the longest stretch between the two
        hinge crossmembers where no hinge cheek, cheek step or kit part stands on the web over the angle's height, and one on
        the XT front hinge crossmember's rear face on the centreline, between the hinge bars, each 50 mm long, its upright
        leg on the steel and its foot `foot` long under the guard plate's edge. The XT centre crossmember's front face takes
        none: the guard ends 25 mm ahead of it, and the Bosch TSC module hangs under its rear half between its bars."""
        from .model import products as PR
        from .trailer_model import model_specs
        b = next(b for b in self.blocks if b.id == "UF-03")
        spec = model_specs(self).get("UF-03")
        if spec is None:                 # the models taken out (cad/tests/test_products.py): no hangers to place
            return []
        opts, bx = next((o, x) for o, x in PR.placements(spec, b, self) if o["name"] == "guard_hangers")
        _, y0, z0, _, y1, z1 = bx
        f, L, t = opts["foot"], 50.0, 3.0
        ch = self.chassis
        st = {m.station: m for m in ch.members if m.role.startswith("cm")}
        front, centre = st["XT front hinge"], st["XT centre"]
        xa, xb = front.p0[0] + front.sec.b / 2, centre.p0[0] - centre.sec.b / 2
        def at_web(q):                   # a box that reaches the angle's place beside the web: from the web in by its foot
            a, c = sorted((abs(q[1]), abs(q[4]))) if q[1] * q[4] > 0 else (0.0, max(abs(q[1]), abs(q[4])))
            return q[2] < z1 and q[5] > z0 and c > -y0 - f and a < -y0

        taken = [(q[0], q[3]) for c in ch.hinge_cheeks() for q in c["boxes"] if at_web(q)]
        taken += [(q[0], q[3]) for p in self.xt_parts() for q in p["boxes"] if at_web(q)]
        edges, free, x = sorted((max(a, xa), min(c, xb)) for a, c in taken if c > xa and a < xb), [], xa
        for a, c in edges:
            if a > x:
                free.append((x, a))
            x = max(x, c)
        if x < xb:
            free.append((x, xb))
        lo, hi = max(free, key=lambda g: g[1] - g[0])
        if hi - lo < L:
            raise ValueError(f"UF-03's hangers: the rails' webs are free for {hi - lo:.1f} mm at most between the hinge crossmembers")
        xm = (lo + hi) / 2
        web = f"UF-03's hanger on the rails' webs at X {xm:,.0f}"
        out = [(web, (xm - L / 2, y0, z0, xm + L / 2, y0 + t, z1)), (web, (xm - L / 2, y0, z0, xm + L / 2, y0 + f, z0 + t)),
               (web, (xm - L / 2, y1 - t, z0, xm + L / 2, y1, z1)), (web, (xm - L / 2, y1 - f, z0, xm + L / 2, y1, z0 + t))]
        face = f"UF-03's hanger on {front.id}'s rear face"
        out += [(face, (xa, -L / 2, z0, xa + t, L / 2, z1)), (face, (xa, -L / 2, z0, xa + f, L / 2, z0 + t))]
        return out

    def kit_fit(self) -> dict:
        """FIT-08 (fx22-rear): every chassis fitting at every place it stands (fitting_parts), both pieces of the tanks'
        guard UF-03 (guard_pieces), the front guard's hanger angles (guard_hanger_parts), the tanks' bearers (bearer_parts)
        and the grey guard's hanger angles (grey_hanger_parts) against the XT kit's parts between the rails (xt_parts), the
        airbags over their travel and the shocks over the arms', and the hangers and bearers against the frame's fittings
        too (I2-104, I2-109, I2-122). Each fitting, guard and hanger is welded or bolted to the frame, so it
        may touch a part of the kit, as FIT-03 lets two rigid parts touch, and an overlap past TOL is a clash. Every pair
        that clashes, with how far it overlaps."""
        kit = [(p, bx) for p in self.xt_parts() for bx in p["boxes"]]
        fittings = self.fitting_parts()
        hangers = [(n, (bx, None)) for n, bx in self.guard_hanger_parts()]
        hangers += [(n, (bx, None)) for n, bx in self.bearer_parts()]      # the tanks' bearers too (I2-109, I2-122)
        hangers += [(n, (bx, None)) for n, bx in self.grey_hanger_parts()]  # and the grey guard's hangers (I2-122)
        ours = fittings + self.guard_pieces() + hangers
        found, worst, worst_pair = {}, math.inf, ""
        pairs_in = [(name, s, p["id"], p["what"], (bx, None)) for name, s in ours for p, bx in kit]
        pairs_in += [(name, s, fn, "a frame fitting", fs) for name, s in hangers for fn, fs in fittings]   # the hangers on the frame's fittings too
        for name, s, other, what, o in pairs_in:
            g = shape_gap(s, o)
            if g < worst:
                worst, worst_pair = g, f"{name} to {other}"
            if g < -TOL:
                found[(name, other, what)] = max(found.get((name, other, what), 0.0), -g)
        pairs = [dict(part=k[0], kit=k[1], what=k[2], mm=round(v, 1)) for k, v in sorted(found.items(), key=lambda kv: -kv[1])]
        return dict(ok=not pairs, pairs=pairs, smallest_gap_mm=round(worst, 1) + 0.0, governing=worst_pair, parts=len(ours), kit=len(kit))

    def tank_loads(self) -> dict:
        """Each tank's full mass (kg) as CHS-17 carries it: each fresh tank with its growth and its share of the full water,
        `water_full_l`, by its net (tank_nets), and the grey tank UF-08 with its growth and `grey_full_l` of grey water
        (I2-122), each with the tank's centre (x, z) and its ends."""
        nets = self.tank_nets()
        fresh = {k: v["net_l"] for k, v in nets.items() if v["fresh"]}
        tot = sum(fresh.values())
        full = [(b, self.V["water_full_l"] * fresh[b.id] / tot) for b in self.tanks()]
        full += [(b, float(self.V["grey_full_l"])) for b in self.blocks if b.id == "UF-08" and b.id in nets]
        out = {}
        for b, water in full:
            out[b.id] = dict(kg=b.mass_kg * (1 + b.growth) + water, tank_kg=b.mass_kg * (1 + b.growth), water_kg=water,
                             x=(b.box[0] + b.box[3]) / 2, z=b.box[2] + (nets[b.id]["water_h_mm"] + 2 * nets[b.id]["wall_mm"]) / 2,
                             x0=b.box[0], x1=b.box[3], name=b.name)
        return out

    def fixing_holes(self) -> list[dict]:
        """The holes the tanks' bearers and the guards' hangers make in the frame's members (I2-109, I2-122), as rows in
        data/services.yaml's form for the hole checks: each bolt through both webs of its crossmember, and each rivet nut
        in a rail's inner web, with its member, face, use, place and size. The fresh tanks' bearers and the front guard's
        hangers come first, so their rows keep their order, then the grey tank's bearers and its guard's hangers."""
        from .chassis import member_webs
        V, out = self.V, []
        ms = {m.id: m for m in self.chassis.members}
        rail = self.chassis.role_sec["rail"]

        def bearer_rows(brs):
            rows = []
            for br in brs:
                m, d = ms[br["member"]], float(br["bolt"]["hole"])
                for face, x in member_webs(m):
                    for _, y, z in br["bolts"]:
                        row = dict(member=m.id, face=f"{face} web", use=f"bolt for {br['id']}", x=x, y=y, z=z, d=d, length=d)
                        if not any(r["member"] == m.id and r["face"] == row["face"] and abs(r["y"] - y) < 1 for r in rows):
                            rows.append(row)
            return rows

        out += bearer_rows(self.tank_bearers("UF-01B"))
        h = self.guard_hanger_bolts()
        rail = self.chassis.role_sec["rail"]
        nut = ((self._bearers_spec() or {}).get("hanger_bolts") or {}).get("rail")
        for name, (x, y, z), dh in h:
            if name.startswith("rail"):
                s = 1 if y > 0 else -1
                webs = [("inner web", s * (V["rail_c"] - rail.b / 2))] + ([] if nut else [("outer web", s * (V["rail_c"] + rail.b / 2))])
                for web, yy in webs:
                    out.append(dict(member=f"RL-{'K' if s < 0 else 'R'}", face=web, use=f"{'rivet nut' if nut else 'bolt'} for UF-03's hanger",
                                    x=x, y=yy, z=z, d=dh, length=dh))
            else:
                m = next(m for m in self.chassis.members if m.station == "XT front hinge" and m.role.startswith("cm"))
                for face, xx in member_webs(m):
                    out.append(dict(member=m.id, face=f"{face} web", use="bolt for UF-03's hanger", x=xx, y=y, z=z, d=dh, length=dh))
        out += bearer_rows([br for lid in self._bearer_lines() if lid != "UF-01B" for br in self.tank_bearers(lid)])
        for (x, y, z), dh in self.grey_hanger_bolts():
            s = 1 if y > 0 else -1
            out.append(dict(member=f"RL-{'K' if s < 0 else 'R'}", face="inner web", use="rivet nut for UF-09's hanger",
                            x=x, y=s * (V["rail_c"] - rail.b / 2), z=z, d=dh, length=dh))
        return out

    def grey_hanger_parts(self) -> list[tuple[str, tuple]]:
        """The grey tank's guard's hanger angles (UF-09, I2-122), each leg (name, box), which the 3D model draws
        (guard_hangers) and FIT-08 reads: a pair at each station `at` of the line's guard_hangers, u mm behind the guard's
        front edge, each angle 50 mm long and 3 mm thick, its upright leg on a rail's inner web over the hangers' envelope's
        height and its foot `foot` long under the guard plate's edge, upright first."""
        from .model import products as PR
        from .trailer_model import model_specs
        spec = model_specs(self).get("UF-09")
        b = next((b for b in self.blocks if b.id == "UF-09"), None)
        if spec is None or b is None:    # the models taken out (cad/tests/test_products.py): no hangers to place
            return []
        opts, bx = next(((o, x) for o, x in PR.placements(spec, b, self) if o["name"] == "guard_hangers"), (None, None))
        if opts is None:
            return []
        x0, y0, z0, _, y1, z1 = bx
        f, L, t = float(opts["foot"]), 50.0, 3.0
        out = []
        for u in opts["at"]:
            xm = x0 + float(u)
            for side, yw, yf in (("kerb", (y0, y0 + t), (y0, y0 + f)), ("road", (y1 - t, y1), (y1 - f, y1))):
                name = f"UF-09's hanger on the {side} rail's web at X {xm:,.0f}"
                out += [(name, (xm - L / 2, yw[0], z0, xm + L / 2, yw[1], z1)), (name, (xm - L / 2, yf[0], z0, xm + L / 2, yf[1], z0 + t))]
        return out

    def grey_hanger_bolts(self) -> list[tuple]:
        """The grey guard's hanger angles' bolts (I2-122): one through each upright leg `hanger_bolts` `z` over the angle's
        foot (UF-08B's `bearers`) into a blind rivet nut in its rail's inner web, so nothing stands on the rail's outer
        face, each ((x, y, z), hole)."""
        hb = (self._bearer_lines().get("UF-08B") or {}).get("hanger_bolts")
        legs = self.grey_hanger_parts()
        if not hb or not legs:
            return []
        hole = float((hb.get("rail") or hb)["hole"])
        out = []
        for k in range(0, len(legs) - 1, 2):
            up = legs[k][1]
            y = up[1] if up[1] < 0 else up[4]
            out.append((((up[0] + up[3]) / 2, y, up[2] + float(self.P.eval(hb["z"], {}))), hole))
        return out

    def guard_hanger_bolts(self) -> list[tuple]:
        """The front guard's hanger angles' bolts (I2-104, I2-109): one through each upright leg `hanger_bolts` `z` over the
        angle's foot (UF-01B's `bearers`), on a rail into a blind rivet nut in its inner web, `rail`, so nothing stands on
        the rail's outer face beside the front tyre (I2-116), and on the XT front hinge crossmember through both its webs,
        each (where, (x, y, z), hole)."""
        hb = (self._bearers_spec() or {}).get("hanger_bolts")
        legs = self.guard_hanger_parts()
        if not hb or not legs:
            return []
        out = []
        for k in range(0, len(legs) - 1, 2):
            name, up = legs[k]
            zb = up[2] + float(self.P.eval(hb["z"], {}))
            on_rail = "rails' webs" in name
            y = up[1] if on_rail and up[1] < 0 else (up[4] if on_rail else (up[1] + up[4]) / 2)
            hole = (hb.get("rail") or hb)["hole"] if on_rail else hb["hole"]
            out.append(("rail" if on_rail else "crossmember", ((up[0] + up[3]) / 2, y, zb), float(hole)))
        return out

    def tank_support(self) -> dict:
        """CHS-17 (I2-109, I2-122): the path from each tank to the frame in LC1 to LC3, each case's accelerations on the
        tank's full mass (tank_loads) at its centre. The front fresh tank and the grey tank stand on their bearers at both
        ends (tank_bearers), each tank spanning between them as the welded box it is, and the rear fresh tank's front end on
        its own, its body on the rear bay's shear panel. A tank's two ends share its weight by its centre's place between their bearing lines, and in
        braking the forward pull at the centre's height over the feet loads the front pair the more. Each bearer is read
        in its foot's bending at the angle's root, its bolts in shear and tension together (AS 4100 9.3.2.3), the tension
        from the bearing's lever about the upright's heel, and the crossmember's web and the angle's upright at each bolt
        in bearing, tear-out and the web's pull-through (AS 4100 9.3.2.4, est.). The rear tank's panel is read as a strip
        the width of its bolts under the XT rear shock crossmember, simply supported on its bolt lines and carrying the
        whole tank behind its front bolts, and each of its bolts in tension and its angles' flat legs in bending under
        them. Each reading times the case's factor over its strength, fy for the steel and the AS 4100 capacity with its
        capacity factor for the bolts and the walls, the largest the row's."""
        loads = self.tank_loads()
        ch = self.chassis
        cases = [c for c in ch.data["load_cases"] if c["id"] in ("LC1", "LC2", "LC3")]
        g = 9.81e-3                                      # kN per kg
        rows = []
        brs = self.tank_bearers()
        if not brs:
            return dict(ok=False, rows=[], worst=None, detail="no bearers")
        members = {m.id: m for m in ch.members}
        phi = 0.8
        for tid, L in loads.items():
            mine = [b for b in brs if b["tank"] == tid]
            if not mine:
                continue
            ends = sorted({b["e"] for b in mine})
            # each end's bearing line: the middle of the rubber the tank's end sits on, from the tank's end to the foot's toe
            line = {}
            for b in mine:
                rx0, _, _, rx1, _, _ = b["boxes"]["rubber"]
                line[b["e"]] = ((max(rx0, L["x0"]) + rx1) / 2) if b["e"] > 0 else ((rx0 + min(rx1, L["x1"])) / 2)
            z_feet = min(b["z_top"] for b in mine)       # the lower end's rubber where the ends stand at two heights (UF-08B)
            for c in cases:
                ax, _, az = c["accel"][0]
                W = L["kg"] * g
                Wz, Fx = W * abs(az), W * ax
                h = L["z"] - z_feet
                if len(ends) == 2:
                    xf, xr = line[1], line[-1]               # the front pair on a crossmember's rear face, the rear pair on its front face
                    span = xr - xf
                    R = {1: Wz * (xr - L["x"]) / span + max(-Fx, 0.0) * h / span,
                         -1: Wz * (L["x"] - xf) / span + max(Fx, 0.0) * h / span}
                else:                                       # the rear tank's front pair, the tank spanning to its rear end on the panel
                    xf, xr = line[ends[0]], L["x1"] - 25.0
                    span = xr - xf
                    R = {ends[0]: Wz * (xr - L["x"]) / span + max(-Fx, 0.0) * h / span}
                for e, Re in R.items():
                    pair = [b for b in mine if b["e"] == e]
                    Ltot = sum(b["length"] for b in pair)
                    for b in pair:
                        a, bo = b["angle"], b["bolt"]
                        Ntf = bo["a_s"] * bo["fuf"] / 1000              # kN, AS 4100 9.3.2.2
                        Vf = 0.62 * bo["fuf"] * bo["a_c"] / 1000        # kN, threads in the shear plane, AS 4100 9.3.2.1
                        Rb = Re * b["length"] / Ltot
                        lever = abs(line[e] - (b["face_x"] + e * a["t"]))        # the bearing line from the upright's inner face
                        M = Rb * lever * 1000                                       # N mm at the angle's root
                        sig = M / (b["length"] * a["t"] ** 2 / 6)
                        n = len(b["bolts"])
                        V1, N1 = Rb / n, Rb * (lever + a["t"]) / bo["z"] / n
                        cm = members[b["member"]]
                        zb = cm.box()[2]
                        ae_web = b["bolts"][0][2] - zb
                        fu_cm = b["member_fu"]
                        web = min(0.9 * 3.2 * bo["d"] * cm.sec.t * fu_cm, 0.9 * ae_web * cm.sec.t * fu_cm) / 1000
                        pull = 0.9 * 0.6 * fu_cm * math.pi * bo["washer"] * cm.sec.t / 1000
                        ang = min(0.9 * 3.2 * bo["d"] * a["t"] * a["fu"], 0.9 * (a["up"] - bo["z"]) * a["t"] * a["fu"]) / 1000
                        f = c["factor"]
                        reads = [("foot's bending at the angle's root", f * sig / a["fy"], f"{sig:.1f} MPa"),
                                 ("bolts in shear and tension", math.hypot(f * V1 / (phi * Vf), f * N1 / (phi * Ntf)), f"{V1:.2f} and {N1:.2f} kN a bolt"),
                                 (f"{cm.id}'s web in bearing and tear-out", f * V1 / web, f"{V1:.2f} kN a bolt"),
                                 (f"{cm.id}'s web in pull-through", f * N1 / pull, f"{N1:.2f} kN a bolt"),
                                 ("the upright's bearing and tear-out", f * V1 / ang, f"{V1:.2f} kN a bolt")]
                        for what, u, val in reads:
                            rows.append(dict(tank=tid, case=c["id"], part=b["id"], what=what, util=u, value=val, on="bearers"))
            if len(ends) == 1:
                rows += [dict(r, on="panel") for r in self._panel_reads(tid, L, cases, g)]
        worst = max(rows, key=lambda r: r["util"]) if rows else None
        ok = bool(rows) and worst["util"] <= 1.0 + 1e-9
        # each tank's own bearers apart from the rear bay's panel, the split CHASSIS.md quotes (I2-131)
        by_tank = {tid: max((r for r in rows if r["tank"] == tid and r["on"] == "bearers"), key=lambda r: r["util"])
                   for tid in sorted({r["tank"] for r in rows if r["on"] == "bearers"})}
        split = ", ".join(f"{t}'s {100 * r['util']:.0f} % in {r['part']}'s {r['what']} in {r['case']}" for t, r in by_tank.items())
        return dict(ok=ok, rows=rows, worst=worst, bearers=len(brs), tanks=sorted({r["tank"] for r in rows}), by_tank=by_tank,
                    detail=(f"{worst['util']:.2f} of its strength, {worst['part']}'s {worst['what']} in {worst['case']} ({worst['value']}), "
                            f"each tank's own bearers at the most {split}" if worst else "nothing read"))

    def _panel_reads(self, tid: str, L: dict, cases: list, g: float) -> list[dict]:
        """CHS-17's readings of the rear bay's shear panel under the rear tank (tank_support): the sheet as a strip the
        width of its bolts under the XT rear shock crossmember, simply supported on its two bolt lines and carrying the
        whole tank behind its front bolts, its bolts in tension and the angles' flat legs CH-P17 in bending under them."""
        ch = self.chassis
        pns = ch.shear_panels()
        if not pns:
            return []
        pn, d = pns[0], next(p for p in ch.data["shear_panels"])
        spec = next(f for f in ch.data["fittings"] if f["id"] == "CH-P17")
        fx = d["fixing"]
        rail_b = [b for b in pn["bolts"] if b["group"] == "rail"]
        rear_b = [b for b in pn["bolts"] if b["group"] == "rear"]
        xa = sum(b["x"] for b in rail_b) / len(rail_b)
        xb = sum(b["x"] for b in rear_b) / len(rear_b)
        width = max(abs(b["y"]) for b in rear_b) * 2 + 2 * spec["gauge"]
        u0, u1 = max(L["x0"], xa), min(L["x1"], xb)
        from .chassis import load_angles
        pieces = {p["id"]: p for p in ch.panel_pieces()}
        ang = load_angles()
        out = []
        for c in cases:
            ax, _, az = c["accel"][0]
            Wz = L["kg"] * g * abs(az)
            w = Wz / (u1 - u0)                       # kN per mm over the tank's length behind the front bolts
            Rb_ = w * (u1 - u0) * ((u0 + u1) / 2 - xa) / (xb - xa)
            Ra_ = Wz - Rb_
            M = max(Ra_ * (x - xa) - w * max(0.0, x - u0) ** 2 / 2 for x in [u0 + (u1 - u0) * k / 50 for k in range(51)]) * 1000
            sig = M / (width * d["t"] ** 2 / 6)
            f = c["factor"]
            out.append(dict(tank=tid, case=c["id"], part="PNL-1", what="sheet's bending as a strip on its bolt lines", util=f * sig / d["fy"],
                            value=f"{sig:.1f} MPa"))
            Nt = 0.8 * fx["a_s"] * fx["fuf"] / 1000 if "a_s" in fx else 0.8 * 84.3 * fx["fuf"] / 1000
            for grp, R_, bolts in (("rail", Ra_, rail_b), ("rear", Rb_, rear_b)):
                N1 = R_ / len(bolts)
                out.append(dict(tank=tid, case=c["id"], part=f"PNL-1's {grp} bolts", what="bolts in tension", util=f * N1 / Nt, value=f"{N1:.2f} kN a bolt"))
                for p in pieces.values():
                    if (p["use"] == "rail") != (grp == "rail"):
                        continue
                    a = ang[p["section"]]
                    mine = [b for b in bolts if (p["use"] == "rail" and b["y"] * p["side"] > 0)
                            or (p["use"] != "rail" and p["y0"] <= b["y"] <= p["y1"])]
                    if not mine:
                        continue
                    e = spec["gauge"] - a["t"]
                    sig_f = N1 * len(mine) * e * 1000 / (p["length"] * a["t"] ** 2 / 6)
                    out.append(dict(tank=tid, case=c["id"], part=p["id"], what="flat leg's bending under the panel's bolts",
                                    util=f * sig_f / float(spec.get("fy", 300)), value=f"{sig_f:.1f} MPa"))
        return out

    def fit(self, zone: str, skip: tuple = ()) -> dict:
        z = self.zones[zone]["box"]
        items = [b for b in self.blocks if b.zone == zone and b.box is not None and b.id not in skip]
        solids = [b for b in items if not b.keep_clear]
        keep = [b for b in items if b.keep_clear]
        others = [(b, s) for b in self.blocks if b.zone != zone and not b.keep_clear and not b.hollow
                  for s in self.shapes(b) if overlap(s[0], z) > 0]
        others += [(b, (bx, None)) for b in self.xt_blocks() for bx in b.extra["boxes"] if overlap(bx, z) > 0]
        problems, worst = [], math.inf
        worst_pair = ""
        for b in solids:
            if not inside(b.box, z):
                problems.append(f"{b.name} ({b.iid}) is outside the zone")
        pool = [(b, s) for b in solids if not b.hollow for s in self.shapes(b)] + others
        seen = set()
        for i, (a, sa) in enumerate(pool):
            for b, sb in pool[i + 1:]:
                if (a.zone != zone and b.zone != zone) or a is b:
                    continue
                g = shape_gap(sa, sb)
                if g < worst:
                    worst, worst_pair = g, f"{a.name} to {b.name}"
                if g < -TOL and (a.iid, b.iid, sb[0]) not in seen:
                    seen.add((a.iid, b.iid, sb[0]))
                    problems.append(f"{a.name} ({a.iid}) overlaps {b.name} ({b.iid}) by {-g:.0f} mm")
        for k in keep:
            for b, sb in pool:
                if shape_gap((k.box, None), sb) < -TOL:
                    problems.append(f"{b.name} ({b.iid}) stands in the {k.name.lower()} ({k.iid}) by {-shape_gap((k.box, None), sb):.0f} mm")
        return dict(ok=not problems, problems=problems, smallest_gap_mm=None if worst == math.inf else round(worst, 1),
                    governing=worst_pair, items=len(solids), keep_clear=len(keep))

    def width(self) -> dict:
        """Overall width over the solid blocks and everything that stands proud of the side walls (cad/body.py
        side_projections). Lamps and reflectors are left out, as ADR 43/04's definition and VSB1 5.2 leave them out."""
        from .body import side_projections
        ys = [(b.box[1], b.box[4], b.name, None) for b in self.blocks if b.solid and not b.extra.get("lamp")]
        ys += [(p["y0"], p["y1"], p["name"], p["proj"]) for p in side_projections(self)]
        lo = min(ys, key=lambda t: t[0])
        hi = max(ys, key=lambda t: t[1])
        return dict(width_mm=hi[1] - lo[0], road=hi[2], kerb=lo[2], road_y=hi[1], kerb_y=lo[0], road_proj=hi[3], kerb_proj=lo[3])

    def sprung_boxes(self) -> list[tuple]:
        """Every rigid part the suspension carries, as (block, box): each solid block, each angled drawbar member, each
        chassis fitting at each of its positions and each product's envelope, the spare wheel's included. What rides on
        the arms (UNSPRUNG) and the parts that bend (FLEXIBLE) are left out."""
        from .chassis import fitting_boxes
        from .chassis_fea import UNSPRUNG
        from .model import products as PR
        from .trailer_model import model_specs
        specs = model_specs(self)
        out = []
        for b in self.blocks:
            if b.keep_clear or b.load == "none" or b.id in UNSPRUNG or b.id in FLEXIBLE:
                continue
            if b.id == "UF-03" and b.id in specs:  # the guards and the shear panel as cut, and the guard's hanger angles
                boxes = [s[0] for _, s in self.guard_pieces()] + [bx for _, bx in self.guard_hanger_parts()]
            elif b.id in self._bearer_lines():   # the tanks' bearers, each leg and rubber strip
                boxes = [bx for _, bx in self.bearer_parts(b.id)]
            elif b.extra.get("notches"):         # a tank as its notched and pocketed slabs (tank_pieces)
                boxes = [s[0] for s in self.tank_pieces(b)]
            elif "fitting" in b.extra:
                boxes = fitting_boxes(self.chassis, b.extra["fitting"])
            elif b.id in specs:
                boxes = [bx for _, bx in PR.placements(specs[b.id], b, self)]
            elif b.bar:
                boxes = [_bar_box(b.bar)]
            else:
                boxes = [b.box] if b.box is not None else []
            out += [(b, bx) for bx in boxes]
        return out

    def underside_items(self) -> list[tuple]:
        """The parts the running clearance and the breakover look at, as (name, line, box): each rigid part the
        suspension carries (sprung_boxes). The trailer adds the services' fixtures and runs (Trailer.underside_items)."""
        return [(f"{b.name} ({b.iid})", b.id, bx) for b, bx in self.sprung_boxes()]

    def ground_clearance(self, items: list[tuple] | None = None) -> dict:
        """The lowest rigid part the suspension carries, at design ride height."""
        name, line, bx = min(items or self.underside_items(), key=lambda p: p[2][2])
        return dict(z_mm=bx[2], governing=name, line=line)

    def breakover(self, x_front: float, items: list[tuple] | None = None) -> dict:
        """The crest angle at which the ground between two contact lines, the ute's rear tyres at X x_front and the
        trailer's axle group, first touches a rigid sprung part: the sum of the slopes from each line up to the part's
        underside. For each part the sum is least at the point of its underside nearest the middle of the span."""
        xa = self.V["axle_x"]
        mid = (x_front + xa) / 2
        best = None
        for name, _, (x0, _, z0, x1, _, _) in items or self.underside_items():
            if x1 <= x_front or x0 >= xa:
                continue
            x = min(max(mid, x0, x_front + 1), x1, xa - 1)
            deg = math.degrees(math.atan2(z0, x - x_front) + math.atan2(z0, xa - x))
            if best is None or deg < best["deg"]:
                best = dict(deg=deg, x_mm=x, z_mm=z0, governing=name)
        return best

    def overall(self) -> dict:
        sol = [b for b in self.blocks if b.solid]
        return dict(x0=min(b.box[0] for b in sol), x1=max(b.box[3] for b in sol), z1=max(b.box[5] for b in sol))

    # -- jack-knife with the ute's bike box (plan view about the ball) ----------------
    def footprints(self) -> list[dict]:
        """Every solid block's plan footprint as a convex polygon, its nearest distance to the ball in plan, and its top Z.
        As the trailer swings about the ball, the bike box's corners sweep a circle about it, so these two numbers decide
        whether a part can meet the box (JK-01 and JK-02)."""
        out = []
        for b in self.blocks:
            if b.keep_clear or b.load == "none":
                continue
            if b.bar:
                (x0, y0, z0), (x1, y1, z1) = b.bar["p0"], b.bar["p1"]
                L = math.hypot(x1 - x0, y1 - y0)
                nx, ny = -(y1 - y0) / L * b.bar["w"] / 2, (x1 - x0) / L * b.bar["w"] / 2
                poly = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
                top = max(z0, z1) + b.bar["h"] / 2
            elif b.box is not None:
                x0, y0, _, x1, y1, top = b.box
                poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            else:
                continue
            out.append(dict(iid=b.iid, name=b.name, system=b.system, dist=_origin_dist(poly), top=top))
        return out


def _lc(name: str) -> str:
    """Lower-case a name's first letter to run it into a sentence, unless it starts an acronym (ARK, XT)."""
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def _stage_of(b: Block) -> str:
    """The build stage that fits a line (TRAILER.md build order): the stage that names its id, or else its system's."""
    return FIT_BY_ID.get(b.id) or FIT_BY_SYSTEM.get(b.system, "")


def _rot(poly, deg):
    t = math.radians(deg)
    return [(x * math.cos(t) - y * math.sin(t), x * math.sin(t) + y * math.cos(t)) for x, y in poly]


def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _overlaps(P, Q):
    """Separating-axis test for two convex polygons."""
    for poly in (P, Q):
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % len(poly)]
            nx, ny = y1 - y2, x2 - x1
            a = [nx * x + ny * y for x, y in P]
            b = [nx * x + ny * y for x, y in Q]
            if max(a) <= min(b) or max(b) <= min(a):
                return False
    return True


def _poly_dist(P, Q) -> float:
    """Clear distance between convex polygons, 0 if they touch or overlap."""
    if _overlaps(P, Q):
        return 0.0
    d = math.inf
    for A, B in ((P, Q), (Q, P)):
        for p in A:
            for i in range(len(B)):
                d = min(d, _seg_dist(p, B[i], B[(i + 1) % len(B)]))
    return d


def _origin_dist(poly) -> float:
    """Distance from the ball (the origin) to a convex polygon in plan, 0 if the polygon covers it."""
    n = len(poly)
    sides = [(poly[(i + 1) % n][0] - poly[i][0]) * (0 - poly[i][1]) - (poly[(i + 1) % n][1] - poly[i][1]) * (0 - poly[i][0]) for i in range(n)]
    if all(v >= 0 for v in sides) or all(v <= 0 for v in sides):
        return 0.0
    return min(_seg_dist((0.0, 0.0), poly[i], poly[(i + 1) % n]) for i in range(n))


# ------------------------------------------------------------------ the trailer: solve, cases, checks
class Trailer:
    def __init__(self, prj: Project | None = None, overrides: dict | None = None, ute: bool = True):
        """`ute` reads the ute model (build/ute/ute.json) for the checks against the tow vehicle. The axle solve needs
        nothing from it, so the ute's own build can solve the trailer first (cad/towball.py)."""
        self.prj = prj = prj or Project()
        self.td = yaml.safe_load(TRAILER_YAML.read_text())
        self.base = dict(overrides or {})
        self.cases = prj.load.trailer_cases
        self.reg = prj.load.registration
        inp = self.inputs = prj.inputs
        self.tv = tow_vehicle(prj) if ute else None
        self.target = prj.load.towball_target_kg
        self.aw = prj.load.axle_window
        self.target_why = (f"the axle sits in the middle of the window between {self.aw['towball_pct_min']:.1f} % on the ball in the "
                           f"lightest case and {self.aw['towball_max_kg']:.0f} kg with growth in the heaviest (H17). The supplier's "
                           f"note on the axle group at the plate uses {self.target:.1f} kg, {100 * self.target / self.reg['plated_atm_kg']['v']:.1f} % of the "
                           f"{self.reg['plated_atm_kg']['v']:,.0f} kg plate")
        self.supplier = inp.supplier(self.reg["plated_atm_kg"]["v"], self.target, bool(self.td["params"].get("load_sharing", 0)))
        self.wheel = inp.wheel(self.td["wheel"])
        self.base.setdefault("coupling_z", inp.coupling_z())
        offset = self.base.get("wheel_offset", self.td["params"]["wheel_offset"])
        self.base.setdefault("cf", inp.cf(offset, self.td["params"]["tyre_w"]))
        self.weighed = inp.weighed()
        self.weighed_rows: list[dict] = []
        self.target_case = next(c for c in self.cases if c.towball_target)
        self.analyse_chassis = True
        self._chassis = None
        self._body = None
        self._routes = None

    def chassis_model(self, lay):
        return lay.chassis

    def chassis_results(self, lay) -> dict:
        """The frame analysis of the chassis for this layout (cad/chassis_fea.py), run once."""
        if self._chassis is None or self._chassis[0] is not lay:
            from .chassis_fea import Analysis
            ch = self.chassis_model(lay)
            self._chassis = (lay, ch, Analysis(lay, self, ch).run())
        return self._chassis[2]

    def body_results(self, lay) -> dict:
        """The body checks for this layout (cad/body.py, BODY.md), run once."""
        if self._body is None or self._body[0] is not lay:
            from .body import Body
            self._body = (lay, Body(lay, self).results())
        return self._body[1]

    def routes(self, lay) -> dict:
        """The services' runs and fixtures resolved on this layout (cad/routes.py), once."""
        if self._routes is None or self._routes[0] is not lay:
            from . import routes as R
            self._routes = (lay, R.resolve(lay))
        return self._routes[1]

    def tyre_arc(self, lay) -> dict:
        """FIT-05: each tyre and each XT arm swung about the arm's pivot through its travel (report 11 section 5), against
        every rigid part the suspension carries (Layout.sprung_boxes: each solid block, chassis member, fitting and
        product envelope at its true size, the tanks as stepped and the guards, the shear panel and the guard's hangers
        as cut), every fixture of the services (data/routes.yaml) and every run at its outside
        diameter. The tyres' least gap to the chassis members alone is kept too: it is the one a smaller C/F closes (SUP-04)."""
        from . import routes as R
        from .chassis import tyre_clearance, wheel_sweep
        ch = self.chassis_model(lay)
        w = lay.V["tyre_w"]
        members = tyre_clearance(ch, [(m.id + " " + m.name, m.box()) for m in ch.members], w)
        res = self.routes(lay)
        boxes = [(f"{_short(b.name)} ({b.iid})", bx) for b, bx in lay.sprung_boxes()]
        boxes += [(f"{_short(f['what'])} ({k})", tuple(f["box"])) for k, f in res["fixtures"].items() if f.get("box") and not f.get("rides")]
        points = [(f"run {r['id']}", p, r["od"] / 2) for r in res["runs"] if not r.get("rides") for p, _ in R._samples(r["dense"], 10.0)]
        s = wheel_sweep(ch, w, boxes, points)
        lead = self._lead_sweep(ch, w, res, boxes, points)
        who = lambda b: f"the {b['part']} {b['wheel']} at {b['travel_mm']:+.0f} mm travel to {b['what']}"  # noqa: E731
        t, a = s["tyre"], s["arm"]
        worst = s if lead is None or s["gap_mm"] <= lead["gap_mm"] else lead
        leads = "" if lead is None else f", and the drum leads' arm parts {lead['gap_mm']:.1f} mm ({who(lead)})"
        return dict(gap_mm=worst["gap_mm"], governing=who(worst), tyre_gap_mm=t["gap_mm"], arm_gap_mm=a["gap_mm"],
                    lead_gap_mm=None if lead is None else lead["gap_mm"],
                    members_gap_mm=members["gap_mm"], members_governing=f"tyre {members['tyre']} to {members['member']}",
                    near=s["near"][:8], parts=len(boxes), run_points=len(points),
                    detail=(f"{worst['gap_mm']:.1f} mm, {who(worst)}. The tyres' least is {t['gap_mm']:.1f} mm ({who(t)}), the arms' "
                            f"{a['gap_mm']:.1f} mm ({who(a)}){leads}, over {len(boxes)} rigid parts and fixtures and every run"))

    def _lead_sweep(self, ch, tyre_w: float, res: dict, boxes: list, points: list, steps: int = 25, reach: float = 150.0) -> dict | None:
        """FIT-05 for the drum leads' arm parts (`rides: arm`, I2-50): each point of the part turns with its wheel's arm
        about the pivot through the arm's travel, against the rigid parts and fixtures and every run, as the arm does,
        but its own clip and its own sprung part (`joins`), which it is one cable with."""
        from . import routes as R
        from .chassis import swept_parts
        riders = [r for r in res["runs"] if r.get("rides") == "arm"]
        if not riders:
            return None
        travel = ch.V["travel"]
        travels = [-travel + 2 * travel * k / steps for k in range(steps + 1)]

        def arm_at(s):
            return {p["wheel"]: p for p in swept_parts(ch, tyre_w, s) if p["part"] == "arm"}

        angle = lambda p: math.atan2(p["hub"][1] - p["pivot"][1], p["hub"][0] - p["pivot"][0])  # noqa: E731
        rest = arm_at(0.0)
        turns = {s: {wid: angle(p) - angle(rest[wid]) for wid, p in arm_at(s).items()} for s in travels}
        best = None
        for r in riders:
            (px, pz), rq = rest[r["wheel"]]["pivot"], r["od"] / 2
            own = {f"run {r['id']}", f"run {r.get('joins')}"}
            ends = {r["from"]["line"], r["to"]["line"]}
            pts = [p for p, _ in R._samples(r["dense"], 10.0)]
            lo = [min(p[i] for p in pts) - reach for i in range(3)]
            hi = [max(p[i] for p in pts) + reach for i in range(3)]
            nb = [(n, b) for n, b in boxes if not any(n.endswith(f"({e})") for e in ends)
                  and all(b[i] <= hi[i] and b[i + 3] >= lo[i] for i in range(3))]
            nq = [(n, q, rr) for n, q, rr in points if n not in own and all(lo[i] <= q[i] <= hi[i] for i in range(3))]
            for s in travels:
                da = turns[s][r["wheel"]]
                c, sn = math.cos(da), math.sin(da)
                for q in pts:
                    dx, dz = q[0] - px, q[2] - pz
                    p = (px + dx * c - dz * sn, q[1], pz + dx * sn + dz * c)
                    for n, b in nb:
                        g = R._pt_box(p, b) - rq
                        if best is None or g < best["gap_mm"]:
                            best = dict(gap_mm=g, part=f"lead {r['id']}", wheel=r["wheel"], travel_mm=s, what=n)
                    for n, q2, r2 in nq:
                        g = math.dist(p, q2) - rq - r2
                        if best is None or g < best["gap_mm"]:
                            best = dict(gap_mm=g, part=f"lead {r['id']}", wheel=r["wheel"], travel_mm=s, what=n)
        return best

    def underside_items(self, lay) -> list[tuple]:
        """I2-41: what the running clearance (DIM-04, DIM-06) and the breakover (DIM-07) look at, as (name, line, box):
        every rigid part the suspension carries, every fixture of the services (data/routes.yaml) and every run's points
        at its outside diameter, as FIT-05 has them. A run that rides on the arms is left out, as the arms and the chains
        are, and so is the truck's socket. The leads between the vehicles are read as drawn, over their saddle with their
        bight hanging at their cut length (I2-63)."""
        from . import routes as R
        res = self.routes(lay)
        out = lay.underside_items()
        out += [(f"{_short(f['what'])} ({k})", k, tuple(f["box"])) for k, f in res["fixtures"].items() if f.get("box") and not f.get("rides")]
        for r in res["runs"]:
            if r.get("rides") == "arm":
                continue
            h = r["od"] / 2
            out += [(f"run {r['id']}", r["id"], (p[0] - h, p[1] - h, p[2] - h, p[0] + h, p[1] + h, p[2] + h))
                    for p, _ in R._samples(r["dense"], 10.0)]
        return out

    def leads_turned(self, lay, low: float) -> dict:
        """DIM-08 (I2-70, I2-78, I2-91): the leads between the vehicles in every turn and pitch of rules.between, the
        lowest point of every part of each lead, from its plug over its arm's seat to its clamp and along the drawbar to
        the junction, where its sprung arm holds it, at the design's coupling height and with the truck's ball at
        UTE-13's low end, its tolerance under it, the trailer turned nose down about its axle group (cad/routes.py
        between_reach). The detail names the part that hangs lowest and the spans that hang under their plugs, and the
        result carries TR-13's reading of the model on its ramps (cad/routes.py on_ramps)."""
        from . import routes as R
        tol = self.tv["coupling_tol"]
        rows = self.leads_rows(lay)
        z = lay.V["coupling_z"]
        cases = [(x["turn_low_mm"], x["run"], z, x["turn_yaw"], x["turn_pitch"], x["turn_part"]) for x in rows]
        cases += [(x["low_ball"]["turn_low_mm"], x["run"], z - tol, x["low_ball"]["turn_yaw"], x["low_ball"]["turn_pitch"],
                   x["low_ball"]["turn_part"]) for x in rows]
        v, run, ball, yaw, pitch, part = min(cases)
        each = ". ".join(f"{x['run']} {x['turn_low_mm']:.1f} mm at the {z:.0f} mm ball, {x['turn_part']}, and {x['low_ball']['turn_low_mm']:.1f} mm "
                         f"at {z - tol:.0f} mm, {x['low_ball']['turn_part']}, {x['turn_model']}" for x in rows)
        under = ". ".join(u for u in (_under_plug(x, z, tol) for x in rows) if u) or "none"
        taut = sum(x.get("taut", 0) + x["low_ball"].get("taut", 0) for x in rows)
        ok = v >= low - 1e-6 and taut == 0
        ramps = R.on_ramps(self.routes(lay), self.tv["wheelbase"], self.tv["ball_behind_axle"])
        return dict(limit=f">= {low:g} mm", measured=v, unit="mm", margin=round(v - low, 1), ok=ok,
                    governing=f"{run} with the ball at {ball:.0f} mm", leads=[_no_pts(x) for x in rows], ramps=ramps,
                    detail=(f"lowest {v:.1f} mm, {run} at {part}, turned {abs(yaw)} degrees with the truck {abs(pitch)} degrees nose "
                            f"{'down' if pitch < 0 else 'up'} relative to the trailer, the ball at {ball:.0f} mm. Each lead's lowest in any turn, "
                            f"over every part from its plug to the junction: {each}. Spans that hang more than {R.AT_PLUG_MM:g} mm under "
                            f"their plugs: {under}. Positions whose cut, less its margin, would pull a span taut: {taut}."))

    def leads_rows(self, lay) -> list:
        """The leads between the vehicles over every turn and pitch at both ball heights (cad/routes.py between_reach),
        worked once for each layout and shared by DIM-07 and DIM-08."""
        from . import routes as R
        key = id(lay)
        if getattr(self, "_leads", (None,))[0] != key:
            self._leads = (key, R.between_reach(self.routes(lay), ball_drop=self.tv["coupling_tol"]))
        return self._leads[1]

    def leads_breakover(self, lay, ahead: float) -> list:
        """DIM-07's look at the leads between the vehicles (I2-78): each as its sprung arm holds it straight ahead, by
        the model, at the design ball and with the ball at UTE-13's low end, as breakover rows."""
        out = []
        for x in self.leads_rows(lay):
            for ball, pts in (("the design ball", x.get("straight_pts")), ("the ball low", (x.get("low_ball") or {}).get("straight_pts"))):
                if not pts:
                    continue
                h = x["od"] / 2
                items = [(f"lead {x['run']} held up by its arm straight ahead", x["run"], (p[0] - h, p[1] - h, p[2] - h, p[0] + h, p[1] + h, p[2] + h))
                         for p in pts]
                bo = lay.breakover(-ahead, items)
                if bo:
                    out.append(dict(bo, run=x["run"], ball=ball))
        return out

    def layout(self, **over) -> Layout:
        lay = Layout(self.td, self.prj, {**self.base, **over})
        self.weighed_rows = lay.apply_weighed(self.weighed)
        return lay

    def caps(self) -> dict:
        r = {k: v["v"] for k, v in self.reg["ratings"].items()}
        gtm = min(r["tyre_kg"] * 4, r["coupling_kg"], r["chains_kg"], r["brakes_kg"])
        atm = min(r["coupling_kg"], r["chains_kg"])
        return dict(gtm=gtm, atm=atm, plated=self.reg["plated_atm_kg"]["v"], ratings=r)

    def _towball(self, **over) -> float:
        lay = self.layout(**over)
        return lay.evaluate_case(self.target_case)["nominal"]["towball_kg"]

    def _bisect(self, f, lo, hi, it=60):
        flo, fhi = f(lo), f(hi)
        if flo * fhi > 0:
            return None
        for _ in range(it):
            mid = (lo + hi) / 2
            fm = f(mid)
            if flo * fm <= 0:
                hi, fhi = mid, fm
            else:
                lo, flo = mid, fm
        return (lo + hi) / 2

    def least_certain(self, ev: dict, n: int = 5) -> list[dict]:
        """The estimate lines with the largest growth allowance, and how far that allowance moves the fully loaded towball."""
        lay = ev["layout"]
        xa = lay.V["axle_x"]
        groups: dict[str, dict] = {}
        for b, m in lay.case_lines(self.target_case):
            if b.maturity != "estimate" or m <= 0:
                continue
            g = groups.setdefault(b.id, dict(id=b.id, name=b.name, mass_kg=0.0, moment=0.0, system=b.system, count=0))
            g["mass_kg"] += m
            g["moment"] += m * (xa - b.cog[0])
            g["count"] += 1
        rows = []
        for g in groups.values():
            allow = 0.2 * g["mass_kg"]
            rows.append(dict(id=g["id"], name=g["name"], system=g["system"], mass_kg=g["mass_kg"], count=g["count"],
                             growth_kg=allow, cog_x=xa - g["moment"] / g["mass_kg"],
                             towball_per_20pct_kg=0.2 * g["moment"] / xa))
        rows.sort(key=lambda r: -r["growth_kg"])
        return rows[:n]

    def ball_max(self) -> dict:
        """The heaviest towball the ute takes (H14): its rear axle at its rating with growth, from the ute model, or the
        towbar's 350 kg, whichever is lower."""
        tv, lim = self.tv, self.tv["limits"]
        axle = (lim["rear_axle_kg"] - tv["rear_kg_growth"]) / tv["rear_per_ball"]
        rating = lim["towball_rating_kg"]
        return dict(kg=min(axle, rating), axle_kg=axle, rating_kg=rating, governing="the ute's rear axle" if axle <= rating else "the towbar")

    def _window_values(self, x: float) -> tuple[float, float]:
        """At axle X: the lowest towball share over every case on both bases, and the heaviest towball with growth."""
        lay = self.layout(axle_x=x)
        ev = [lay.evaluate_case(c) for c in self.cases]
        pct = min(min(e["nominal"]["towball_pct"], e["growth"]["towball_pct"]) for e in ev)
        return pct, max(e["growth"]["towball_kg"] for e in ev)

    def window(self) -> dict:
        """The axle positions that meet decision H17's design targets together: the lightest case keeps the target share
        of its mass on the ball (both bases) and the heaviest towball with growth stays under the target ceiling. The
        hard limits, MAS-03 and MAS-04, sit outside it."""
        V = self.layout().V
        pct_min, kg_max = self.aw["towball_pct_min"], self.aw["towball_max_kg"]
        lo, hi = V["body_x0"] + 500, V["body_x1"] - 500
        x_lo = self._bisect(lambda x: self._window_values(x)[0] - pct_min, lo, hi, it=40)
        x_hi = self._bisect(lambda x: kg_max - self._window_values(x)[1], lo, hi, it=40)
        return dict(x_lo=x_lo, x_hi=x_hi, width_mm=None if x_lo is None or x_hi is None else x_hi - x_lo, pct_min=pct_min,
                    ball_max=dict(kg=kg_max, governing="H17's towball ceiling"))

    def solve(self) -> dict:
        """Axle position: the middle of the towball window (H14, H17). VSB1 5.1.1 keeps the axle at or behind the middle of the body."""
        V = self.layout().V
        w = self.window()
        if w["x_lo"] is None or w["x_hi"] is None:
            return dict(method="no solution", axle_x=None, overrides={}, notes=[], window=w)
        xa = (w["x_lo"] + w["x_hi"]) / 2
        mid = V["body_x0"] + V["body_length"] / 2
        notes = []
        if w["width_mm"] < 0:
            notes.append(f"the window is shut by {-w['width_mm']:.0f} mm: no axle position meets H17's two towball targets together")
        if xa < mid:
            notes.append(f"the window puts the axle {mid - xa:.0f} mm ahead of the middle of the body, so VSB1 5.1.1 holds it at the middle")
            xa = mid
        return dict(method="axle in the middle of the towball window", axle_x=xa, overrides=dict(axle_x=xa), notes=notes,
                    behind_body_middle_mm=xa - mid, window=w)

    def evaluate(self, solved: dict | None = None) -> dict:
        solved = solved or self.solve()
        self.last_solved = solved
        lay = self.layout(**solved["overrides"])
        cases = [lay.evaluate_case(c) for c in self.cases]
        self.last_layout = lay
        checks = self.checks(lay, cases)
        return dict(layout=lay, solved=solved, cases=cases, checks=checks)

    # -- checks ----------------------------------------------------------------
    def checks(self, lay: Layout, cases: list[dict]) -> list[dict]:
        out = []
        by_id = {c["id"]: c for c in cases}
        for c in self.prj.trailer_checks:
            if c.when is not None and not lay.P.eval(c.when, {}):
                continue   # an owner option that is off (FIT-02 without LPG, for example)
            row = dict(id=c.id, title=c.title, type=c.type, severity=c.severity, why=c.why, sub="")
            if c.type == "mass":
                ids = [x["id"] for x in cases] if c.cases == "all" else c.cases
                bases = ["nominal", "growth"] if c.basis == "both" else [c.basis]
                key = {"mass": "mass_kg", "axle": "axle_kg", "axle_vsb1": "axle_kg", "towball": "towball_kg",
                       "towball_pct": "towball_pct", "tyre_load": "tyre_load_kg", "tyre_load_side": "tyre_load_side_kg"}[c.quantity]
                factor = 1.2 if c.quantity == "axle_vsb1" and not (self.supplier["includes_120"] or self.supplier["load_sharing"]) else 1.0
                unit = "%" if c.quantity == "towball_pct" else "kg"
                cmin, cmax = c.min, c.max
                caps = self.caps()
                if c.limit == "kit_gtm":
                    cmax = self.supplier["kit_gtm"]
                elif c.limit == "nsw_gtm_cap":
                    cmax = caps["gtm"]
                elif c.limit == "nsw_atm_cap":
                    cmax = caps["atm"]
                elif c.limit == "plated_atm":
                    cmax = caps["plated"]
                elif c.limit == "tyre_rating":
                    cmax = caps["ratings"]["tyre_kg"]
                elif c.limit == "wheel_rating":
                    cmax = self.inputs.v("WHL-01")
                elif c.limit == "target":
                    cmin, cmax = self.target - c.tolerance, self.target + c.tolerance
                c = c.model_copy(update=dict(min=cmin, max=cmax))
                worst = None
                for cid in ids:
                    for bs in bases:
                        v = by_id[cid][bs][key] * factor
                        margins = []
                        if c.min is not None:
                            margins.append(v - c.min)
                        if c.max is not None:
                            margins.append(c.max - v)
                        m = min(margins)
                        if worst is None or m < worst[0]:
                            worst = (m, cid, bs, v)
                m, cid, bs, v = worst
                g = lambda x: f"{round(x):,}" if abs(x) >= 100 else f"{x:g}"  # noqa: E731
                lim = " to ".join(g(x) for x in (c.min, c.max) if x is not None) if c.min is not None and c.max is not None else \
                    (f"<= {g(c.max)}" if c.max is not None else f">= {g(c.min)}")
                if factor != 1.0:
                    lim += " (1.2 x the axle load)"
                row.update(limit=f"{lim} {unit}", measured=round(v, 1), unit=unit, margin=round(m, 1), ok=m >= -1e-6,
                           governing=f"{cid} {by_id[cid]['name']} ({'with growth' if bs == 'growth' else 'no growth'})",
                           detail=f"worst case {cid} {by_id[cid]['name']}, {'with growth' if bs == 'growth' else 'no growth'}: {v:.1f} {unit}, margin {m:.1f} {unit}")
            elif c.type == "gcm":
                # H20's one sum: the ute with growth, ball off, plus the trailer's plate (UTE-06), against Ford's GCM. There
                # is no revision to be refused, so no fallback plate and no water limit hang on it. `water_without` stays
                # the travel water for the drawings that still quote it
                tv, lim = self.tv, self.tv["limits"]
                plate = self.caps()["plated"]
                total = tv["ute_kg_growth"] + plate
                heavy = max(cases, key=lambda x: x["growth"]["mass_kg"])
                row.update(limit=f"<= {lim['gcm_kg']:,.0f} kg", measured=round(total, 1), unit="kg", margin=round(lim["gcm_kg"] - total, 1),
                           ok=total <= lim["gcm_kg"] + 1e-6, governing="the ute with growth plus the trailer's plate (UTE-06)",
                           detail=(f"the ute with the bikes aboard ({tv['gcm_case']}, {_kg(tv['ute_kg_growth'])} kg with growth) plus the "
                                   f"{plate:,.0f} kg plate is {_kg(total)} kg against Ford's {lim['gcm_kg']:,.0f} kg. The heaviest trailer case "
                                   f"with growth, {heavy['id']}, weighs {heavy['growth']['mass_kg']:,.0f} kg, under the plate"),
                           gcm=dict(sum=total, ute_kg_growth=tv["ute_kg_growth"], plate=plate, water_without=math.floor(lay.V["water_travel_l"]),
                                    trailer_case=heavy["id"], trailer_kg_growth=heavy["growth"]["mass_kg"]))
            elif c.type in ("towball_ute", "towball_ute_input"):
                tv, ids = self.tv, ([x["id"] for x in cases] if c.cases == "all" else c.cases)
                bs = "growth" if c.basis != "nominal" else "nominal"
                heavy = max(ids, key=lambda i: by_id[i][bs]["towball_kg"])
                ball = by_id[heavy][bs]["towball_kg"]
                if c.type == "towball_ute":
                    bm = self.ball_max()
                    rear = tv["rear_kg_growth"] + tv["rear_per_ball"] * ball
                    m_axle, m_bar = tv["limits"]["rear_axle_kg"] - rear, bm["rating_kg"] - ball
                    row.update(limit=f"rear axle <= {tv['limits']['rear_axle_kg']:,.0f} kg and ball <= {bm['rating_kg']:.0f} kg", measured=round(rear, 1),
                               unit="kg", margin=round(min(m_axle, m_bar), 1), ok=min(m_axle, m_bar) >= -1e-6,
                               governing=f"{heavy} {by_id[heavy]['name']} (with growth)",
                               detail=(f"heaviest towball {ball:.1f} kg ({heavy}, with growth). The ute's rear axle: {tv['rear_kg_growth']:,.1f} kg with "
                                       f"the bikes aboard ({tv['gcm_case']}, with growth) plus {tv['rear_per_ball']:.3f} kg per kg on the ball "
                                       f"({tv['tow_case']} against {tv['gcm_case']}) is {rear:,.1f} kg, margin {m_axle:.1f} kg. Towbar margin {m_bar:.1f} kg"),
                               ball_max=bm)
                else:
                    d = tv["design_ball_kg"]
                    row.update(limit=f"<= {d:.1f} kg, the ute's design towball ({tv['tow_case']})", measured=round(ball, 1), unit="kg",
                               margin=round(d - ball, 1), ok=ball <= d + 1e-6, governing=f"{heavy} {by_id[heavy]['name']} (with growth)",
                               detail=f"heaviest towball {ball:.1f} kg against the {d:.1f} kg the ute model carries in {tv['tow_case']}")
            elif c.type == "coupling_dv":
                # ADR 62/02 12.3.3 rates a coupling over 3.5 t by its D-value and V-value. The combination's own values, as
                # AS 2213.1 clauses 6 and 7 and UN R55 work them out, stay within the coupling's ratings
                cp, plate = self.reg["coupling"], self.caps()["plated"]
                T, R = self.tv["limits"]["gvm_kg"] / 1000, plate / 1000
                d_val = 9.81 * T * R / (T + R)
                ratio = max(1.0, (lay.V["body_length"] / lay.V["axle_x"]) ** 2)
                axles_t = (plate - self.reg["ball_floor_pct"] / 100 * plate) / 1000
                v_val = cp["a"] * ratio * axles_t
                m_d, m_v = cp["d_kn"] - d_val, cp["v_kn"] - v_val
                row.update(limit=f"D <= {cp['d_kn']:g} kN and V <= {cp['v_kn']:g} kN", measured=round(max(d_val / cp["d_kn"], v_val / cp["v_kn"]) * 100, 1),
                           unit="%", margin=round(100 * min(m_d / cp["d_kn"], m_v / cp["v_kn"]), 1), ok=min(m_d, m_v) >= -1e-6,
                           governing="D-value" if d_val / cp["d_kn"] >= v_val / cp["v_kn"] else "V-value",
                           detail=(f"D = 9.81 x {T:.3f} t x {R:.3f} t / {T + R:.3f} t = {d_val:.1f} kN against {cp['d_kn']:g} kN, the ute's "
                                   f"{T * 1000:,.0f} kg GVM with the {plate:,.0f} kg plate. V = {cp['a']:g} m/s2 x {ratio:.2f} x {axles_t:.2f} t = "
                                   f"{v_val:.1f} kN against {cp['v_kn']:g} kN: X/l is the {lay.V['body_length']:,.0f} mm body over the "
                                   f"{lay.V['axle_x']:,.0f} mm from the ball to the axle group, squared and at least 1, and C the axle group at the "
                                   f"plate with {self.reg['ball_floor_pct']:g} % on the ball"),
                           coupling=dict(d_kn=d_val, v_kn=v_val, d_rating=cp["d_kn"], v_rating=cp["v_kn"]))
            elif c.type == "axle_window":
                w = (getattr(self, "last_solved", None) or {}).get("window") or self.window()
                width = w["width_mm"] if w["width_mm"] is not None else -1e9
                row.update(limit=f">= {c.min:g} mm", measured=round(width, 1), unit="mm", margin=round(width - c.min, 1), ok=width >= c.min - 1e-6,
                           governing=f"towball {w['pct_min']:.1f} % at X {w['x_lo'] or 0:,.0f}, {w['ball_max']['governing']} at X {w['x_hi'] or 0:,.0f}",
                           detail=(f"axle from X {w['x_lo'] or 0:,.1f} (the lightest case at {w['pct_min']:.1f} %) to X {w['x_hi'] or 0:,.1f} (the heaviest towball "
                                   f"at {w['ball_max']['kg']:.1f} kg, {w['ball_max']['governing']}), set at X {lay.V['axle_x']:,.1f}"), window=w)
            elif c.type == "lateral":
                ids = [x["id"] for x in cases] if c.cases == "all" else c.cases
                bases = ["nominal", "growth"] if c.basis == "both" else [c.basis]
                worst = max(((abs(by_id[i][b]["cog"][1]), i, b) for i in ids for b in bases))
                v, cid, bs = worst
                y = by_id[cid][bs]["cog"][1]
                sides = by_id[cid][bs]["side_kg"]
                row.update(limit=f"<= {c.max:g} mm from the centreline", measured=round(v, 1), unit="mm", margin=round(c.max - v, 1), ok=v <= c.max + 1e-6,
                           governing=f"{cid} {by_id[cid]['name']} ({'with growth' if bs == 'growth' else 'no growth'})",
                           detail=(f"centre of gravity {abs(y):.1f} mm to the {'road' if y > 0 else 'kerb'} side in {cid}. Axle group sides: road "
                                   f"{sides['road']:,.0f} kg, kerb {sides['kerb']:,.0f} kg"))
            elif c.type == "bed":
                V = lay.V
                top = V["bed_night_h"] + V["deck_t"] + V["underlay_t"] + V["mattress_t"]
                parts = [("day underside", V["bed_day_h"] - 1600), ("night mattress top from 950", top - 950), ("night mattress top to 1,050", 1050 - top),
                         ("clear over the night mattress", V["interior_h"] - top - 900), ("night stop over the desk", V["bed_night_h"] - V["desk_top_h"] - 40)]
                gov = min(parts, key=lambda q: q[1])
                row.update(limit="H1: day underside >= 1,600, night top 950 to 1,050 with 900 clear, 40 above the desk", measured=round(top, 1), unit="mm",
                           margin=round(gov[1], 1), ok=gov[1] >= -1e-6, governing=gov[0],
                           detail=(f"day underside {V['bed_day_h']:.0f} mm, night underside {V['bed_night_h']:.0f} mm, night mattress top {top:.0f} mm with "
                                   f"{V['interior_h'] - top:.0f} mm clear above it, {V['bed_night_h'] - V['desk_top_h']:.0f} mm over the {V['desk_top_h']:.0f} mm desk"))
            elif c.type == "bed_load":
                from .body import load_data
                L = load_data()["loads"]
                night, moving = L["bed_kg"], L["bed_travel_kg"]
                m_s, m_m = L["bed_static_rating_kg"] - night, L["bed_moving_rating_kg"] - moving
                row.update(limit=f"<= {L['bed_static_rating_kg']:.0f} kg static, <= {L['bed_moving_rating_kg']:.0f} kg moving", measured=night, unit="kg",
                           margin=min(m_s, m_m), ok=min(m_s, m_m) >= 0, governing="the bed at night with two sleepers" if m_s <= m_m else "the bed moving",
                           detail=(f"at night {night:.0f} kg, the {moving:.0f} kg moving bed and two sleepers, against the {L['bed_static_rating_kg']:.0f} kg static "
                                   f"rating ({100 * night / L['bed_static_rating_kg']:.0f} %, so the two together at most about "
                                   f"{L['bed_static_rating_kg'] - moving:.0f} kg). Moving, {moving:.0f} kg against {L['bed_moving_rating_kg']:.0f} kg"))
            elif c.type == "rollover":
                st = self.td["stability"]
                rs = [rollover(lay, by_id[x["id"]], st, bs) for x in cases for bs in ("nominal", "growth")]
                w = min(rs, key=lambda q: q["srt"])
                ssf = min(q["ssf"] for q in rs)
                ute = next((u for u in self.tv["ute_checks"] if u["id"] == "UTE-11"), None)
                per100 = min(rollover(lay, by_id[x["id"]], st, bs, 100.0)["srt"] for x in cases for bs in ("nominal", "growth")) - w["srt"]
                row.update(limit=f">= {c.min:.2f} g", measured=round(w["srt"], 3), unit="g", margin=round(w["srt"] - c.min, 3),
                           ok=w["srt"] >= c.min - 1e-9, governing=f"{w['case']}, centre of gravity {w['h']:,.0f} mm up and {w['y0']:.0f} mm off the centreline",
                           detail=(f"lowest {w['srt']:.2f} g ({w['case']}), against a static stability factor of {w['ssf']:.2f} there and {ssf:.2f} at the "
                                   f"lowest. At the threshold the body has rolled {w['roll_deg']:.1f} degrees, "
                                   f"{'onto its bump stops, ' if w['on_stops'] else ''}and the centre of gravity has moved {w['shift_mm']:.0f} mm toward the "
                                   f"outer wheels. Each 100 mm more track, through the rails, adds about {per100:.2f} g"
                                   + (f". The ute with the bikes aboard: static stability factor {ute['measured']:.2f} (UTE-11)" if ute and ute.get("measured") else "")),
                           rollover=w)
            elif c.type == "yaw":
                low = min(cases, key=lambda x: min(x["nominal"]["towball_pct"], x["growth"]["towball_pct"]))
                pct = min(low["nominal"]["towball_pct"], low["growth"]["towball_pct"])
                heavy = max(cases, key=lambda x: x["growth"]["mass_kg"])
                yi = yaw_inertia(lay, next(cc for cc in self.cases if cc.id == heavy["id"]))
                yl = yaw_inertia(lay, next(cc for cc in self.cases if cc.id == low["id"]))
                row.update(limit="reported", measured=round(yi["I_kgm2"], 0), unit="kg m2", margin=None, ok=True,
                           governing=f"{low['id']}, the lowest towball share", yaw=dict(heavy=yi, low=yl, pct=pct),
                           detail=(f"yaw inertia about the centre of gravity {yi['I_kgm2']:,.0f} kg m2 in {heavy['id']} with growth, radius of gyration "
                                   f"{yi['k_m']:.2f} m against {lay.V['axle_x'] / 1000:.2f} m from the ball to the axles. In {low['id']}, the lowest towball "
                                   f"share at {pct:.1f} %, {yl['I_kgm2']:,.0f} kg m2 with its centre of gravity {yl['x_cg'] - lay.V['axle_x']:+,.0f} mm "
                                   f"from the axles. No snaking speed: the published car and trailer models need the ute's and the trailer's tyre cornering "
                                   f"stiffnesses and the hitch's geometry, none of them known"))
            elif c.type == "overturn":
                from .body import load_data
                st, wd = self.td["stability"], load_data()["wind"]
                sil = side_silhouette(lay, st["overturn"]["cell_mm"])
                ids = [x["id"] for x in cases] if c.cases == "all" else c.cases
                rs = [overturn(lay, by_id[i], st, sil, wd["Mzcat"]) for i in ids]
                w, hv = min(rs, key=lambda q: q["v_low"]), max(rs, key=lambda q: q["v"])
                o = st["overturn"]
                act = min(q["act_kmh"] for q in rs)
                vu = strength_wind(lay, self)
                v_act = act / 3.6 * wd["Mzcat"]
                f_slide, f_tip = (w["v_slide"] / v_act) ** 2, (w["v"] / v_act) ** 2
                how = "slides" if w["v_slide"] <= w["v"] else "tips"
                row.update(limit="reported", measured=round(w["v_low"], 1), unit="m/s", margin=None, ok=True,
                           governing=f"{w['case']} {by_id[w['case']]['name']}, no growth, {how} first",
                           detail=(f"side silhouette {sil['area_m2']:.1f} m2, its centroid {sil['z_mm']:,.0f} mm up, Cf {o['cf']:g} for both. "
                                   + ". ".join(f"{q['case']} at {q['mass_kg']:,.0f} kg slides at {q['v_slide']:.1f} m/s at the trailer on wet grass "
                                               f"(friction {o['friction']:g}, est.), a {q['slide_forecast_kmh']:.0f} km/h forecast gust, and tips at "
                                               f"{q['v']:.1f} m/s, a {q['forecast_kmh']:.0f} km/h forecast gust" for q in rs)
                                   + f". With a box's Cf of {o['cf_box']:g} the heaviest would tip at {hv['v_box']:.1f} m/s. The operating rule acts "
                                   f"at forecast gusts of {act:.0f} km/h, the lower speed over the square root of {o['moment_factor']:g}, rounded down to "
                                   f"5 km/h, so in the lightest case the wind's force has a factor of {f_slide:.2f} against sliding and {f_tip:.2f} "
                                   f"against tipping. The Bureau warns of damaging winds from {o['warning_kmh']:.0f} km/h gusts, so a warning always "
                                   f"meets the rule. Strapped down it holds to region B's 500-year gust (STB-05). The walls' strength wind, "
                                   f"{vu['V']:g} m/s, covers the highest overturning speed, {max(hv['v'], hv['v_box']):.1f} m/s with a box's Cf (H23)"),
                           overturn=dict(cases=rs, silhouette=sil, act_kmh=act, warning_kmh=o["warning_kmh"], v_low=w["v_low"], low_case=w["case"],
                                         how=how, v_u=vu["V"], cf=o["cf"], cf_box=o["cf_box"], factor=o["moment_factor"], friction=o["friction"],
                                         slide_factor=f_slide, tip_factor=f_tip))
            elif c.type == "tie_down":
                from .body import load_data
                st, wd = self.td["stability"], load_data()["wind"]
                o = st["overturn"]
                td = o["tie_down"]
                sil = side_silhouette(lay, o["cell_mm"])
                ids = [x["id"] for x in cases] if c.cases == "all" else c.cases
                rs = [tie_down(lay, overturn(lay, by_id[i], st, sil, wd["Mzcat"]), st, sil, wd["Mzcat"]) for i in ids]
                w = max(rs, key=lambda q: q["util"])
                row.update(limit="<= 1.00 utilisation", measured=round(w["util"], 2), unit="", margin=round(1 - w["util"], 2), ok=w["util"] <= 1.0,
                           governing=f"{w['case']}, {w['governs']}, the {w['governing']}",
                           detail=(f"region B's 500-year gust at 3 m, {td['v_r_ms']:g} m/s times {wd['Mzcat']:g}, {w['v']:.1f} m/s, with Cf {o['cf']:g} on "
                                   f"the {sil['area_m2']:.1f} m2 side silhouette, {w['push_n'] / 1000:.1f} kN. "
                                   + ". ".join(f"{q['case']} at {q['mass_kg']:,.0f} kg: each windward strap {q['t_tip_n'] / 1000:.1f} kN against tipping "
                                               f"and {q['t_slide_n'] / 1000:.1f} kN against sliding on wet grass (friction {o['friction']:g}, est.)" for q in rs)
                                   + f". At {w['t_n'] / 1000:.1f} kN the strap works at {w['utils']['strap']:.2f} of its {td['strap_lc_n'] / 1000:.1f} kN "
                                   f"lashing capacity, the D-ring at {w['utils']['lug']:.2f} of its {td['lug_wll_n'] / 1000:.1f} kN working load limit and "
                                   f"the outrigger at {w['outrigger_mpa']:.0f} MPa, {w['utils']['outrigger']:.2f} of its yield over 1.5. Each strap runs at "
                                   f"{min(w['angles']):g} to {max(w['angles']):g} degrees to the ground, each force taken at its worst angle there, with "
                                   f"the anchor's head {w['head_mm'][0]:,.0f} to {w['head_mm'][1]:,.0f} mm out from the point under its lashing point on "
                                   "level ground. "
                                   + ". ".join(_anchor_txt(a, td) for a in w["anchors"])),
                           tie_down=dict(cases=rs, v=w["v"]))
            elif c.type == "towball_scale":
                m = self.inputs.v("UTE-03")
                model = by_id[self.target_case.id]["nominal"]["towball_kg"]
                if m is None:
                    row.update(limit=f"within {100 * c.tolerance:.0f} % of the model", measured=None, unit="kg", margin=None, ok=False,
                               governing="not measured yet", detail=f"model {model:.0f} kg fully loaded. Not measured yet")
                else:
                    d = (m - model) / model
                    row.update(limit=f"within {100 * c.tolerance:.0f} % of the model", measured=m, unit="kg", margin=round(100 * (c.tolerance - abs(d)), 1),
                               ok=abs(d) <= c.tolerance, governing=f"model {model:.0f} kg", detail=f"scale {m:.0f} kg, model {model:.0f} kg ({100 * d:+.1f} %)")
            elif c.type == "fit":
                f = (self.layout(**{**lay.overrides, **c.state}) if c.state else lay).fit(c.zone)
                f["keep_clear"] = f"{f['keep_clear']}{' in travel' if c.states else ''}"
                for s in c.states:                       # the same zone in a further state, the steps out at camp
                    g = self.layout(**{**lay.overrides, **(c.state or {}), **s}).fit(c.zone)
                    said = "at camp" if s.get("step_state") else ", ".join(f"{k} {v}" for k, v in s.items())
                    f["problems"] += [f"{p} {said}" for p in g["problems"]]
                    if g["smallest_gap_mm"] is not None and (f["smallest_gap_mm"] is None or g["smallest_gap_mm"] < f["smallest_gap_mm"]):
                        f["smallest_gap_mm"], f["governing"] = g["smallest_gap_mm"], f"{g['governing']} {said}"
                    f["ok"] = f["ok"] and g["ok"]
                    f["keep_clear"] += f" and {g['keep_clear']} {said}"
                row.update(limit="inside the zone, no overlap", measured=f["smallest_gap_mm"], unit="mm", margin=f["smallest_gap_mm"],
                           ok=f["ok"], governing=f["governing"], problems=f["problems"],
                           detail=("all fit" if f["ok"] else ". ".join(f["problems"][:4])) + f", {f['items']} items, {f['keep_clear']} keep-clear spaces",
                           sub=lay.zones[c.zone]["name"])
            elif c.type == "kit_fit":
                f = lay.kit_fit()
                said = [f"{p['part']} overlaps {p['kit']} ({p['what']}) by {p['mm']:.0f} mm" for p in f["pairs"]]
                row.update(limit="no overlap with the kit's parts, touching allowed", measured=f["smallest_gap_mm"], unit="mm",
                           margin=f["smallest_gap_mm"], ok=f["ok"], governing=f["governing"], problems=said, pairs=f["pairs"],
                           detail=(". ".join(said) if said else "all clear") + f", {f['parts']} fitting and guard places against {f['kit']} places of the kit's parts")
            elif c.type == "tank_support":
                t = lay.tank_support()
                w = t["worst"] or {}
                row.update(limit="<= 100 % of each part's strength, each reading times its case's factor",
                           measured=round(100 * w.get("util", math.nan), 1), unit="%", margin=round(100 * (1.0 - w.get("util", math.nan)), 1),
                           ok=t["ok"], governing=f"{w.get('part')} in {w.get('case')}" if w else "",
                           detail=t["detail"] + f", over {len(t['rows'])} readings of {t['bearers']} bearers and the rear bay's panel for "
                           f"{len(t['tanks'])} tanks")
            elif c.type == "tyre":
                t = self.tyre_arc(lay)
                row.update(limit=f">= {c.min_gap_mm:g} mm from every rigid part, fixture and run", measured=round(t["gap_mm"], 1), unit="mm",
                           margin=round(t["gap_mm"] - c.min_gap_mm, 1), ok=t["gap_mm"] >= c.min_gap_mm - 1e-6, governing=t["governing"],
                           detail=t["detail"], tyre=dict(t, members_margin=round(t["members_gap_mm"] - c.min_gap_mm, 1)))
            elif c.type.startswith("body_"):
                if not self.analyse_chassis:
                    continue
                from .body import check_row
                row.update(check_row(c, self.body_results(lay)))
            elif c.type.startswith("chassis_"):
                if not self.analyse_chassis:
                    continue
                from .chassis_checks import chassis_row
                row.update(chassis_row(c, self.chassis_results(lay)))
            elif c.type == "width":
                w = lay.width()
                side = lambda s: (f"{_lc(w[s])}, {w[s + '_proj']:.0f} mm proud of the skin" if w[s + "_proj"] is not None  # noqa: E731
                                  else _lc(w[s]))
                row.update(limit=f"<= {c.max:,.0f} mm", measured=round(w["width_mm"], 1), unit="mm", margin=round(c.max - w["width_mm"], 1),
                           ok=w["width_mm"] <= c.max + 1e-6, governing=f"{w['road']} to {w['kerb']}",
                           detail=(f"{w['width_mm']:,.0f} mm over the {lay.V['body_width']:,.0f} mm body. Road side: {side('road')}. "
                                   f"Kerb side: {side('kerb')}. The side marker lamps and reflectors are left out"))
            elif c.type == "overhang":
                V = lay.V
                front = V["axle_x"] - V["body_x0"]
                end = lay.overall()["x1"]   # the rear-most part, the split's outdoor unit on the rear wall
                rear = end - V["axle_x"]
                row.update(limit="front load space >= rear overhang", measured=round(front, 1), unit="mm", margin=round(front - rear, 1),
                           ok=front >= rear - 1e-6, governing=f"axle at X {V['axle_x']:.0f}, rear-most part at X {end:.0f}",
                           detail=f"front load space {front:.0f} mm, rear overhang {rear:.0f} mm to X {end:.0f} ({V['body_x1'] - V['axle_x']:.0f} mm to the rear wall)")
            elif c.type == "coupling":
                z = lay.V["coupling_z"]
                lo_z, hi_z = z - 20, z + 20
                m = min(lo_z - c.min, c.max - hi_z)
                row.update(limit=f"{c.min:g} to {c.max:g} mm", measured=z, unit="mm", margin=m, ok=m >= -1e-6,
                           governing="coupling point 440 +/- 20 mm", detail=f"{lo_z:.0f} to {hi_z:.0f} mm")
            elif c.type == "clearance_ground":
                g = lay.ground_clearance(self.underside_items(lay))
                row.update(limit=f">= {c.min:g} mm", measured=round(g["z_mm"], 1), unit="mm", margin=round(g["z_mm"] - c.min, 1),
                           ok=g["z_mm"] >= c.min, governing=g["governing"], line=g["line"],
                           detail=f"lowest rigid sprung part {g['z_mm']:.1f} mm above the ground at design ride height, {g['governing']}")
            elif c.type == "clearance_leads":
                row.update(self.leads_turned(lay, c.min))
            elif c.type == "breakover":
                ahead = self.tv["ball_behind_axle"]
                leads = self.leads_breakover(lay, ahead)
                held = {x["run"] for x in leads}
                items = [i for i in self.underside_items(lay) if i[1] not in held]
                items += [(x["governing"], x["run"], (x["x_mm"] - 1, 0.0, x["z_mm"], x["x_mm"] + 1, 0.0, x["z_mm"]))
                          for x in leads if x["ball"] == "the design ball"]
                bo = lay.breakover(-ahead, items)
                each = ", ".join(f"{x['run']} {x['deg']:.1f} degrees with {x['ball']}" for x in leads)
                row.update(limit="reported", measured=round(bo["deg"], 1), unit="deg", margin=None, ok=True, governing=bo["governing"],
                           detail=(f"{bo['deg']:.1f} degrees, a crest under {bo['governing']} at X {bo['x_mm']:,.0f} mm, its underside "
                                   f"{bo['z_mm']:.1f} mm up, between the ute's rear axle {ahead:,.0f} mm ahead of the ball and the trailer's "
                                   f"axle group at X {lay.V['axle_x']:,.1f} mm. The leads between the vehicles as their sprung arms hold "
                                   f"them straight ahead (cad/routes.py lifted): {each}"))
            elif c.type in ("jackknife", "jackknife_height"):
                sw = self.tv["sweep"]
                R, under = sw["radius_mm"], sw["underside_z"]
                jk2 = next(x for x in self.prj.trailer_checks if x.type == "jackknife_height").min_gap_mm
                jk1 = next(x for x in self.prj.trailer_checks if x.type == "jackknife").min_gap_mm
                fps = lay.footprints()
                if c.type == "jackknife":
                    high = [f for f in fps if f["top"] > under - jk2]
                    w = min(high, key=lambda f: f["dist"])
                    v = w["dist"] - R
                    row.update(limit=f">= {c.min_gap_mm:g} mm outside the sweep", measured=round(v, 1), unit="mm", margin=round(v - c.min_gap_mm, 1),
                               ok=v >= c.min_gap_mm - 1e-6, governing=f"{w['name']} ({w['iid']})",
                               detail=(f"the bike box's rear corners sweep {R:.1f} mm about the ball ({sw['governing']}). Of the parts higher than "
                                       f"Z {under - jk2:.0f}, the nearest is {_lc(w['name'])}, {w['dist']:.0f} mm from the ball in plan, "
                                       f"{v:.0f} mm outside the sweep"), sweep=sw)
                else:
                    low = [f for f in fps if f["dist"] < R + jk1]
                    w = max(low, key=lambda f: f["top"])
                    v = under - w["top"]
                    row.update(limit=f">= {c.min_gap_mm:g} mm below the box", measured=round(v, 1), unit="mm", margin=round(v - c.min_gap_mm, 1),
                               ok=v >= c.min_gap_mm - 1e-6, governing=f"{w['name']} ({w['iid']})",
                               detail=(f"{len(low)} parts lie within {R + jk1:.0f} mm of the ball. The highest is {_lc(w['name'])}, "
                                       f"its top at Z {w['top']:.0f}, {v:.0f} mm under the bike box's underside at Z {under:.0f}"), sweep=sw)
            row["inputs"] = c.inputs
            row["status"] = ("PASS" if row["ok"] else "FAIL") if c.severity == "fail" else ("MEETS LIMIT" if row["ok"] else "REPORTED")
            out.append(row)
        return out


def _kg(v: float) -> str:
    """A mass to the whole kg, rounded half up as the site rounds it, so a figure such as the combination's 7,120.5 kg
    reads the same in every check, sheet and page (Python's format rounds half to even)."""
    from decimal import ROUND_HALF_UP, Decimal
    return f"{Decimal(str(round(v, 6))).quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"


def rollover(lay: Layout, ev: dict, st: dict, basis: str = "growth", dtrack: float = 0.0) -> dict:
    """Static rollover threshold of one case (data/assemblies/trailer.yaml `stability`, Gillespie 1992 chapter 9): the
    steady lateral acceleration, in g, at which the inner wheels lift. The roll centre is at the ground under the XT's
    trailing arms. The body rolls on its air springs until the outer bump stops land and squash, and on its tyres, and
    the centre of gravity moves out by its height times the roll plus the outer tyres' lateral give. `dtrack` widens the
    track through the rails, so the air springs move out by half of it too (H22)."""
    V = lay.V
    r = ev[basis]
    W, h, y0 = r["mass_kg"] * 9.81, r["cog"][2], abs(r["cog"][1])
    half = (V["track"] + dtrack) / 2
    ys = V["rail_c"] + dtrack / 2                      # the air springs and bump stops sit under the rails
    k_s = 4 * st["air_spring_rate"] * ys ** 2          # N mm/rad, four air springs
    k_t = 4 * st["tyre_rate"] * half ** 2              # N mm/rad, four tyres
    phi_stop = (st["bump_gap_mm"] + st["bump_squash_mm"]) / ys
    a = (half - y0) / h
    phi = dy = 0.0
    for _ in range(200):
        for _ in range(100):                           # roll under the lateral load and the centre of gravity's own shift
            m = W * h * (a + phi)
            phi = min(m / k_s, phi_stop) + m / k_t
        dy = h * phi + W * a / (2 * st["tyre_lateral_rate"])
        a_new = (half - y0 - dy) / h
        if abs(a_new - a) < 1e-6:
            break
        a = 0.5 * (a + a_new)
    return dict(srt=a, ssf=(half - y0) / h, roll_deg=math.degrees(phi), shift_mm=dy, on_stops=W * h * (a + phi) / k_s >= phi_stop,
                h=h, y0=y0, case=ev["id"])


def side_silhouette(lay: Layout, cell: float = 10.0) -> dict:
    """The trailer seen from the side: every solid block, wheel and frame member projected on the X-Z plane on a `cell`
    mm grid, lamps and keep-clear spaces left out. The area and its centroid height, for the wind on the parked trailer
    (STB-04). Gaps between the frame members, the tanks and the wheels stay open."""
    import numpy as np
    shapes = []
    for b in lay.blocks:
        if b.keep_clear or b.load == "none" or b.extra.get("lamp"):
            continue
        if b.box is not None:
            shapes.append(("box", b.box[0], b.box[2], b.box[3], b.box[5]))
        elif b.cyl:
            c, r = b.cyl["c"], b.cyl["r"]
            shapes.append(("cyl", c[0], c[2], r, r))
        elif b.bar:
            (x0, _, z0), (x1, _, z1) = b.bar["p0"], b.bar["p1"]
            shapes.append(("bar", x0, z0, x1, z1, b.bar["h"]))
    def extent(s):     # x0, x1, z1 of a shape
        if s[0] == "box":
            return s[1], s[3], s[4]
        if s[0] == "cyl":
            return s[1] - s[3], s[1] + s[3], s[2] + s[3]
        return min(s[1], s[3]), max(s[1], s[3]), max(s[2], s[4]) + s[5] / 2
    ext = [extent(s) for s in shapes]
    x_lo = min(e[0] for e in ext) - cell
    x_hi = max(e[1] for e in ext) + cell
    z_hi = max(e[2] for e in ext) + cell
    gx = np.arange(x_lo, x_hi, cell) + cell / 2
    gz = np.arange(0.0, z_hi, cell) + cell / 2
    Z, X = np.meshgrid(gz, gx, indexing="ij")
    on = np.zeros(X.shape, dtype=bool)
    for s in shapes:
        if s[0] == "box":
            on |= (X >= s[1]) & (X <= s[3]) & (Z >= s[2]) & (Z <= s[4])
        elif s[0] == "cyl":
            on |= (X - s[1]) ** 2 + (Z - s[2]) ** 2 <= s[3] ** 2
        else:
            x0, z0, x1, z1, hh = s[1:]
            L = math.hypot(x1 - x0, z1 - z0) or 1.0
            t = ((X - x0) * (x1 - x0) + (Z - z0) * (z1 - z0)) / L ** 2
            d = np.abs((X - x0) * (z1 - z0) - (Z - z0) * (x1 - x0)) / L
            on |= (t >= 0) & (t <= 1) & (d <= hh / 2)
    area = on.sum() * cell ** 2
    return dict(area_m2=area / 1e6, z_mm=float((Z * on).sum() * cell ** 2 / area), x_mm=float((X * on).sum() * cell ** 2 / area),
                x0=float(x_lo), x1=float(x_hi))


def overturn(lay: Layout, ev: dict, st: dict, sil: dict, mzcat: float, basis: str = "nominal") -> dict:
    """STB-04 (decision H23): the side wind at which the parked trailer, unhitched on its corner steadies, starts to tip
    about its leeward wheels. The wind is taken toward the side the centre of gravity already leans to. The steadies stand
    under the rails, inboard of the wheels, so they widen nothing, but wound down they hold the body on its springs. The
    weight's lever is the half track less that lean,
    less the roll on the tyres as the leeward pair takes the whole weight and their sideways give under the wind's push
    (the `stability` rates). The push is 0.6 V^2 Cf on the side silhouette, at its centroid height. V is the gust at the
    trailer's height in terrain category 2. The forecast gust, at 10 m in open country, is V over M_z,cat."""
    V, o = lay.V, st["overturn"]
    r = ev[basis]
    W, h, y0 = r["mass_kg"] * 9.81, r["cog"][2], abs(r["cog"][1])
    half = V["track"] / 2
    roll = W / (2 * st["tyre_rate"] * V["track"])           # rad: the leeward tyres take W / 2 each, the windward ones lift
    zc = sil["z_mm"]
    lever = (half - y0 - h * roll) / (1 + W / (4 * st["tyre_lateral_rate"] * zc))
    out = dict(case=ev["id"], basis=basis, mass_kg=r["mass_kg"], lever_mm=lever, h=h, y0=y0, area_m2=sil["area_m2"], z_cp=zc,
               push_n=W * lever / zc)
    for key, cf in (("v", o["cf"]), ("v_box", o["cf_box"])):
        q = W * lever / (cf * sil["area_m2"] * zc)            # Pa: N mm over (m2 mm)
        out[key] = math.sqrt(q / 0.6)
    out["v_slide"] = math.sqrt(o["friction"] * W / (0.6 * o["cf"] * sil["area_m2"]))   # the push passes the friction on wet grass
    out["slide_forecast_kmh"] = out["v_slide"] / mzcat * 3.6
    out["forecast_kmh"] = out["v"] / mzcat * 3.6
    # the rule (H23, F4-06): the lower of the two speeds with the same Cf, over the square root of the factor on force
    out["v_low"] = min(out["v"], out["v_slide"])
    out["v_act"] = out["v_low"] / math.sqrt(o["moment_factor"])
    out["act_kmh"] = 5 * math.floor(out["v_act"] / mzcat * 3.6 / 5)
    return out


def strength_wind(lay: Layout, tr) -> dict:
    """The walls' strength wind by decision H23, for BDY-06 and BDY-25: BDY-19's 40 m/s (`V_u_min`), or STB-04's highest
    overturning speed with either Cf where that is higher, rounded up to 0.1 m/s, so the walls are always checked at a
    wind that tips the parked trailer. Worked out once for each layout."""
    held = getattr(tr, "_strength_wind", None)
    if held and held[0] is lay:
        return held[1]
    from .body import load_data
    st, wd = tr.td["stability"], load_data()["wind"]
    c = next(c for c in tr.prj.trailer_checks if c.id == "STB-04")
    sil = side_silhouette(lay, st["overturn"]["cell_mm"])
    rs = [overturn(lay, lay.evaluate_case(k), st, sil, wd["Mzcat"]) for k in tr.cases if c.cases == "all" or k.id in c.cases]
    w = max(rs, key=lambda q: max(q["v"], q["v_box"]))
    v = max(w["v"], w["v_box"])
    out = dict(V=max(wd["V_u_min"], math.ceil(10 * v - 1e-9) / 10), v_tip=v, case=w["case"], v_min=wd["V_u_min"])
    tr._strength_wind = (lay, out)
    return out


def _anchor_txt(a: dict, td: dict) -> str:
    """STB-05's sentences for the kit's anchor (F5-01, F6-01): the product, the installation its listing tested, the plate
    the kit takes for the listing's device, its listed loads in HUD's soil classes, quoted term by term from 24 CFR
    3285.202's table, and the probe value the soil must read."""
    cl = td["hud_classes"]

    def q(c):
        t = [f'"{x}"' for x in cl[c]["terms"]]
        return ", ".join(t[:-1]) + " and " + t[-1]

    lo, hi = cl[a["soil_class"]]["probe_inlb"]
    name, _, spec = a["name"].partition(", ")
    model = spec.split(",")[0].split()[-1]
    return (f"Each anchor is a {name} ({spec}), installed as {a['listing']} tested it: wound into undisturbed soil, never dug in and "
            f"backfilled, at a {a['back_angle_deg']:g} degree back angle to its full depth, its head at the ground and its helix about "
            f"{a['helix_mm'] / 1000:.2f} m down, with {a['plate']} driven vertically on the trailer side of its rod, and pulled at no less "
            f"than the listing's {a['min_angle_deg']:g} degree minimum angle. The listing's Table 1 names stabilizer {a['listed_plate']} for "
            f"the {model}. The kit takes the {a['plate_no']}, which Tie Down's anchor chart and plate sheet give for the {name.split()[-1]}, "
            f"on the assumption that it is the listing's device under its catalogue number, and Tie Down confirms it in writing before the "
            f"plates are bought (TRAILER.md, open points). The listing rates it at {a['wll_lb']:,} lb ({a['wll_n'] / 1000:.1f} kN) working and {a['ultimate_lb']:,} lb "
            f"({a['ultimate_n'] / 1000:.1f} kN) ultimate in HUD's class {a['soil_class']}, {q(a['soil_class'])}, {lo} to {hi} in-lb on the "
            f"torque probe, and in the firmer classes. It works at {a['util']:.2f} of its working load, a factor of {a['factor']:.2f} on its "
            f"ultimate. The soil is measured, not judged: {td['probe']}, driven to the helix depth, must read at least {a['min_probe_inlb']} "
            f"in-lb ({a['probe_nm']:.1f} N m), the Missouri Public Service Commission's figure for this anchor, above HUD's {lo} in-lb for "
            f"class {a['soil_class']}. Where it reads less, as in class 5, {q('5')}, under {cl['5']['probe_inlb'][1] + 1} in-lb, or where an "
            f"anchor will not wind in to its full depth, no anchor in the kit is rated: hitch the trailer or move it")


def tie_down(lay: Layout, ot: dict, st: dict, sil: dict, mzcat: float) -> dict:
    """STB-05 (F3-03, F5-01): the windward pair of straps from the lashing points under the outrigger ends, holding the
    parked trailer against tipping and sliding in region B's 500-year gust at 3 m. Moments about the leeward wheels' line
    on the ground, with STB-04's weight and lever. Each strap runs down and out to windward at any angle in `angle_deg`,
    so each force is taken at its worst angle there: tipping at the shallowest, sliding and the outrigger at the steepest.
    The anchor counts at its listed working load only if the shallowest angle is no less than its listed minimum."""
    V, o = lay.V, st["overturn"]
    td = o["tie_down"]
    v = td["v_r_ms"] * mzcat
    F = 0.6 * v ** 2 * o["cf"] * sil["area_m2"]
    W = ot["mass_kg"] * 9.81
    angles = list(td["angle_deg"]) if isinstance(td["angle_deg"], (list, tuple)) else [td["angle_deg"]]
    t_tip = t_slide = s_out = 0.0
    for deg in angles:
        a = math.radians(deg)
        sa, ca = math.sin(a), math.cos(a)
        arm = (V["track"] / 2 + td["lug_y_mm"]) * sa + td["lug_z_mm"] * ca       # mm, each strap's restoring lever
        tt = max(0.0, (F * sil["z_mm"] - W * ot["lever_mm"]) / (2 * arm))
        ts = max(0.0, (F - o["friction"] * W) / (2 * (o["friction"] * sa + ca)))
        t_tip, t_slide = max(t_tip, tt), max(t_slide, ts)
        s_out = max(s_out, max(tt, ts) * sa * td["outrigger_l_mm"] / td["outrigger_z_mm3"])
    t = max(t_tip, t_slide)
    utils = dict(strap=t / td["strap_lc_n"], lug=t / td["lug_wll_n"], outrigger=s_out / (td["outrigger_fy"] / 1.5))
    anchors = []
    for an in td["anchors"]:
        listed = min(angles) >= an["min_angle_deg"] - 1e-9
        anchors.append(dict(an, listed=listed, util=t / (an["per_strap"] * an["wll_n"]) if listed else 99.0,
                            factor=an["per_strap"] * an["ultimate_n"] / t if t else 99.0,
                            helix_mm=an["rod_mm"] * math.cos(math.radians(an["back_angle_deg"])), probe_nm=an["min_probe_inlb"] * 0.1129848))
    utils["anchor"] = max(an["util"] for an in anchors)
    gov = max(utils, key=utils.get)
    head = [td["lug_z_mm"] / math.tan(math.radians(d)) for d in angles]
    return dict(case=ot["case"], mass_kg=ot["mass_kg"], v=v, push_n=F, t_tip_n=t_tip, t_slide_n=t_slide, t_n=t, anchors=anchors,
                governs="sliding" if t_slide >= t_tip else "tipping", outrigger_mpa=s_out, utils=utils, governing=gov, util=utils[gov],
                angles=angles, head_mm=(min(head), max(head)))


def yaw_inertia(lay: Layout, case, basis: str = "growth") -> dict:
    """Yaw inertia about the vertical axis through the case's centre of gravity, kg m2: every line as a point mass at its
    centre of gravity plus, for a block, its own inertia as a uniform box."""
    rows = [(m * (1 + b.growth) if basis == "growth" else m, b) for b, m in lay.case_lines(case)]
    M = sum(m for m, _ in rows)
    xc = sum(m * b.cog[0] for m, b in rows) / M
    yc = sum(m * b.cog[1] for m, b in rows) / M
    I = 0.0
    for m, b in rows:
        I += m * ((b.cog[0] - xc) ** 2 + (b.cog[1] - yc) ** 2)
        if b.box is not None and b.load == "tare":
            I += m * ((b.box[3] - b.box[0]) ** 2 + (b.box[4] - b.box[1]) ** 2) / 12
    return dict(I_kgm2=I / 1e6, mass_kg=M, x_cg=xc, k_m=math.sqrt(I / M) / 1000)


def tare_mass(lay: Layout, tr: Trailer) -> float:
    """The registration tare: TC1 as built."""
    tc1 = next(c for c in tr.cases if c.id == "TC1")
    return sum(m for b, m in lay.case_lines(tc1))


def load(prj: Project | None = None) -> Trailer:
    return Trailer(prj or Project())


# ------------------------------------------------------------------ outputs for the site, the drawing and TRAILER.md
def _r(v, n=1):
    if isinstance(v, float):
        return round(v, n)
    if isinstance(v, (list, tuple)):
        return [_r(x, n) for x in v]
    if isinstance(v, dict):
        return {k: _r(x, 3 if k in ("util", "measured", "margin", "damage") else 2 if k == "price_aud" else n) for k, x in v.items()}
    return v


def chassis_inputs(tr: Trailer, ev: dict) -> dict:
    lay = ev["layout"]
    V = lay.V
    cases = {c["id"]: c for c in ev["cases"]}
    tc2 = cases[tr.target_case.id]
    jk = next(r for r in ev["checks"] if r["id"] == "JK-01")
    xms = []
    for b in lay.blocks:
        if not b.extra.get("role", "").startswith("cm"):
            continue
        x = b.box[0]
        under = []
        for t in lay.tanks():
            if t.box[0] - 60 <= x <= t.box[3] + 10:
                under.append("water tank bay")
        grey = lay.find("UF-08").box
        if grey[0] - 60 <= x <= grey[3] + 10:
            under.append("grey tank bay")
        if x < V["body_x0"] - 1:
            under.append("drawbar")
        elif x < V["bed_x1"]:
            under.append("bed")
        elif x < V["rear_x0"]:
            under.append("living area")
        elif x < V["body_x1"] - 60:
            under.append("wet room")
        else:
            under.append("rear wall")
        xms.append(dict(x_front=x, x_rear=b.box[3], station=b.extra.get("station"), section=b.note,
                        under=", ".join(dict.fromkeys(under)), generated=b.generated, mass_kg=b.mass_kg))
    outriggers = sorted({o.box[0] for o in lay.blocks if o.extra.get("role") == "outrigger"})
    bars = [b for b in lay.blocks if b.bar]
    ov = lay.overall()
    spare = [b for b in lay.blocks if b.system == "spare" and b.box]
    return _r(dict(
        datum="X from the ball centre, positive rearward. Y from the centreline, positive to the road side. Z up from the ground at design ride height.",
        rail_outer_width=V["rail_outer_w"], rail_inner_width=2 * V["rail_in"], rail_centres=2 * V["rail_c"],
        track=V["track"], cf=V["cf"], wheel_offset=V["wheel_offset"],
        rail_section="RHS 150 x 50 x 4 C450L0 with a continuous RHS 127 x 51 x 3.5 C350L0 raiser (CHASSIS.md)",
        rail_x0=V["body_x0"], rail_x1=V["body_x1"], rail_length=V["body_length"],
        rail_underside_z=V["rail_underside_z"], rail_top_z=V["rail_top_z"], raiser_h=V["raiser_h"],
        floor_underside_z=V["floor_underside_z"], floor_z=V["floor_z"], ceiling_z=V["ceiling_z"],
        drawbar_length=V["drawbar_length"], drawbar_member_length=[math.dist(b.bar["p0"][:2], b.bar["p1"][:2]) for b in bars][0],
        drawbar_tail=V["db_tail"], coupling_z=V["coupling_z"], drop_rail_to_coupling=V["rail_underside_z"] - V["coupling_z"],
        crossmembers=xms, outriggers_x=outriggers,
        axle_x=V["axle_x"], hubs_x=[V["axle_x"] + V["front_hub_dx"], V["axle_x"] + V["rear_hub_dx"]],
        hub_z=V["hub_z"], hub_y=V["hub_y"], axle_spacing=V["axle_spacing"],
        xt_front_hinge_rear_x=V["axle_x"] + V["xt_front_hinge_rear"], xt_rear_shock_front_x=V["axle_x"] + V["xt_rear_shock_front"],
        overall_length=ov["x1"] - ov["x0"], overall_x0=ov["x0"], overall_x1=ov["x1"], travel_height=ov["z1"],
        overall_width=lay.width()["width_mm"], width_kerb_y=lay.width()["kerb_y"], width_road_y=lay.width()["road_y"],
        travel_height_at=max((b for b in lay.blocks if b.solid), key=lambda b: b.box[5]).id,
        body_x0=V["body_x0"], body_x1=V["body_x1"],
        cog_loaded=tc2["nominal"]["cog"], cog_loaded_growth=tc2["growth"]["cog"],
        cog_height_above_hub=tc2["nominal"]["cog"][2] - V["hub_z"],
        cog_by_case={c["id"]: dict(nominal=c["nominal"]["cog"], growth=c["growth"]["cog"]) for c in ev["cases"]},
        jackknife_mm=jk["measured"], jackknife_governing=jk["governing"], sweep=tr.tv["sweep"],
        spare_box=[min(b.box[i] for b in spare) if i < 3 else max(b.box[i] for b in spare) for i in range(6)],
        drawbar_box=list(lay.find("DX-01").box),
        tyre_d=V["tyre_d"], tyre_floor_clearance=V["tyre_clearance"], tank_capacity_l=lay.tank_capacity_l(),
        bed_x1=V["bed_x1"], rear_x0=V["rear_x0"],
        grey_tank_box=lay.find("UF-08").box, tanks=[t.box for t in lay.tanks()],
    ))


def schedule(lay: Layout, tr: Trailer) -> list[dict]:
    """MASS-01 mass schedule with the MASS-02 load-case flags, and each block's price (cad/trailer_costs.py)."""
    from .trailer_costs import block_prices
    flags = {}
    for c in tr.cases:
        for b, m in lay.case_lines(c):
            flags.setdefault(b.iid, set()).add(c.id)
    prices = block_prices(lay.blocks)
    rows = []
    for b in lay.blocks:
        if b.load == "none" or b.keep_clear:
            continue
        m = b.mass_kg
        price = prices.get(b.iid, {})
        rows.append(_r(dict(
            iid=b.iid, id=b.id, item=b.name, system=b.system, group=SYSTEM_LABELS[b.system], drawing="CT-001",
            qty=b.qty, unit_mass=b.unit_mass, basis=b.basis, mass_kg=m, maturity=b.maturity,
            growth_pct=round(b.growth * 100), mass_with_growth_kg=m * (1 + b.growth),
            source=b.source, note=b.note, mass_note=b.mass_note, load=b.load, material=b.material,
            cog=list(b.cog) if b.cog else None, box=list(b.box) if b.box else None, generated=b.generated,
            cases=sorted(flags.get(b.iid, [])), price_aud=price.get("price_aud"), price_basis=price.get("price_basis"),
            price_url=price.get("price_url"), price_date=price.get("price_date"), price_line=price.get("price_line"))))
    return rows


def measurement_refs(tr: Trailer, ev: dict) -> dict:
    """The model's figures that the measured inputs' ranges refer to ({ref: name} in data/measurements.yaml): the fully
    loaded towball, the model's mass at each weighbridge stage, the wheel and kit ratings the checks need, and the
    shortest ball reach and smallest C/F the clearance checks allow."""
    lay = ev["layout"]
    chk = {c["id"]: c for c in ev["checks"]}
    ute = {c["id"]: c for c in tr.tv["ute_checks"]}
    case = next(c for c in ev["cases"] if c["id"] == tr.target_case.id)
    cases = {c["id"]: c for c in ev["cases"]}
    refs = dict(
        towball_model=case["nominal"]["towball_kg"],
        wheel_need=chk["MAS-09"]["measured"],   # the trailer's own wheel since the Super Duty's 8-stud 18 in wheels
        gtm_need=max(chk["MAS-02"]["measured"], tr.supplier["need_kg"]),
        ball_reach_min=tr.inputs.v("UTE-02") - chk["JK-01"]["margin"],
        # the least tow ball download the truck's label may give with the axle where it is: the heaviest towball with
        # growth plus what H17 keeps in hand under the truck's limit (VEH-08)
        towball_label_min=max(c["growth"]["towball_kg"] for c in ev["cases"])
        + tr.tv["limits"]["towball_rating_kg"] - tr.aw["towball_max_kg"],
        cf_min=tr.inputs.v("SUP-04") - chk["FIT-05"]["tyre"]["members_margin"],
        # the fully loaded weighing (TW-04, TW-05) and the tare centre of gravity height (TR-01), without growth
        model_TC2=cases["TC2"]["nominal"]["mass_kg"], axle_TC2=cases["TC2"]["nominal"]["axle_kg"],
        cog_z_TC1=cases["TC1"]["nominal"]["cog"][2],
        # the car build's and the bike box's design values on the measurement sheet, from the ute's model (F4-06)
        ute_rear_towing=ute["UTE-03"]["measured"], ute_front_bikes=ute["UTE-02"]["measured"],
        ute_added_cog_x=ute["UTE-07"]["measured"], ute_gvm_towing=ute["UTE-01"]["measured"],
        combination=tr.tv["ute_kg_growth"] + cases["TC2"]["growth"]["mass_kg"],
        box_kg=tr.tv["box_kg"],
    )
    for iid, st in weighbridge(tr, lay).items():
        refs[f"model_{iid}"] = st["model_kg"]
    return refs


def weighbridge(tr: Trailer, lay: Layout) -> dict:
    """Each weighbridge stage: the parts it adds to the scale with their model mass, and the model's reading, which
    includes every stage before it."""
    kg: dict[str, float] = {}
    for b in lay.blocks:
        if b.load == "tare":
            kg[_stage_of(b)] = kg.get(_stage_of(b), 0.0) + b.mass_kg
    out, reading = {}, 0.0
    for iid in WEIGHINGS:
        covers = tr.inputs.items[iid].extra["covers"]
        reading += sum(kg.get(k, 0.0) for k in covers)
        out[iid] = dict(adds=[dict(part=WEIGH_LABELS[k], kg=kg.get(k, 0.0)) for k in covers], model_kg=reading)
    return out


def report(tr: Trailer) -> dict:
    ev = tr.evaluate()
    lay = ev["layout"]
    V = lay.V
    zl = lay.zone_lengths()
    tr.inputs.resolve_ranges(measurement_refs(tr, ev))
    sys_tot: dict[str, dict] = {}
    for b, m in lay.case_lines(next(c for c in tr.cases if c.id == "TC1")):
        g = sys_tot.setdefault(SYSTEM_LABELS[b.system], dict(mass_kg=0.0, growth_kg=0.0))
        g["mass_kg"] += m
        g["growth_kg"] += m * (1 + b.growth)
    # the bike and chock inputs set the ute's bike box: their notes come from the ute garage's project
    tr.inputs.ball_behind_axle()
    ute_prj = Project(assembly="ute-garage")
    for k, v in ute_prj.inputs.outcomes.items():
        tr.inputs.outcomes.setdefault(k, v)
    tr.inputs.rule_spacing = ute_prj.inputs.rule_spacing
    tr.inputs.solved = ute_prj.inputs.solved
    tr.inputs.spacing_fits = ute_prj.inputs.spacing_fits
    tv = {k: v for k, v in tr.tv.items() if k != "ute_checks"}
    stages = weighbridge(tr, lay)
    measurements = tr.inputs.report()
    for row in measurements:
        if row["id"] in stages:
            row["adds"] = stages[row["id"]]["adds"]
    return _r(dict(
        assembly=dict(id=tr.td["id"], name=tr.td["name"], revision=tr.td["revision"]),
        body_length=V["body_length"], solved=ev["solved"], target_kg=tr.target,
        params={k: V[k] for k in sorted(V) if isinstance(V[k], (int, float))},
        zones=zl, zone_names={k: z["name"] for k, z in lay.zones.items()},
        cases=ev["cases"], checks=ev["checks"], least_certain=tr.least_certain(ev), chassis=chassis_inputs(tr, ev),
        schedule=schedule(lay, tr), tare_by_group=sys_tot, tare_kg=tare_mass(lay, tr), tow_vehicle=tv,
        target_why=tr.target_why, wheel=tr.wheel, supplier=tr.supplier, caps=tr.caps(), registration=tr.reg,
        weighed=tr.weighed_rows, spacing=dict(rule=ute_prj.inputs.rule_spacing, solved=ute_prj.inputs.solved,
                                              in_use=ute_prj.P.values["bike_spacing"], fits=ute_prj.inputs.spacing_fits),
        measurements=measurements, tanks=dict(nets=lay.tank_nets(), fresh_net_l=lay.fresh_net_l()),
    ))
