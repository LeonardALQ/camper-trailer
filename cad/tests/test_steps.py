"""The fold-out steps BD-16 and the doors they stand in, in travel and at camp (step_state).

In travel each step stows upright inside its doorway behind the closed doors, where its mass point is. At camp the
doors stand open and the steps fold out to the ground on their landing gear (BDY-27 reads their reach, BDY-28 how far
each stows in), and the trailer stage writes that state as trailer-camp.glb beside trailer.glb. The fit and clearance
checks read the doors by their blocks and the side projections, and those stay as they were.
"""
from __future__ import annotations

import functools
import json
import struct

import pytest

from cad.model import products as PR
from cad.partsdb import ROOT, Project
from cad.trailer import Trailer

TOL = 1.0


@functools.lru_cache(maxsize=None)
def layouts():
    tr = Trailer(Project(), ute=False)
    return tr.layout(), tr.layout(step_state=1)


def _bb(shapes) -> tuple:
    from build123d import Compound
    b = Compound(children=list(shapes)).bounding_box()
    return (b.min.X, b.min.Y, b.min.Z, b.max.X, b.max.Y, b.max.Z)


@functools.lru_cache(maxsize=None)
def steps(state: int) -> dict:
    """Each door's step as its pieces, by door: the entry door's (front -y) and the rear door's (front +x)."""
    lay = layouts()[state]
    spec = next(i["model"] for i in lay.td["items"] if i["id"] == "BD-16")
    out = {}
    for b in (x for x in lay.blocks if x.id == "BD-16"):
        for p, bx in PR.placements(spec, b, lay):
            out["entry" if p["front"] == "-y" else "rear"] = (b, PR.pieces(p, bx, lay.V, b))
    return out


def _door(lay, iid):
    from cad.body_model import body_solids
    return next(s for label, s, _ in body_solids(lay) if label.startswith(iid))


def test_each_door_has_its_step_in_both_states():
    for state in (0, 1):
        assert set(steps(state)) == {"entry", "rear"}, f"step_state {state}: {sorted(steps(state))}"


def test_steps_stow_inside_their_doorways_in_travel():
    """Stowed, each step stands inside the body in its own doorway's width, on the floor or the wet room tray, no
    taller than Torklift's 24 1/2 in, and its mass point lies inside it."""
    lay = layouts()[0]
    V = lay.V
    for door, (b, kids) in steps(0).items():
        x0, y0, z0, x1, y1, z1 = _bb(kids)
        if door == "entry":
            assert y0 >= -V["half_in"] - TOL, f"the entry step reaches out past the kerb wall's inner face: {y0:.1f}"
            assert V["lz_door_x"] - TOL <= x0 and x1 <= V["lz_door_x"] + V["lz_door_w"] + TOL, (x0, x1)
            assert abs(z0 - V["floor_z"]) <= TOL, z0
        else:
            assert x1 <= V["in_x1"] + TOL, f"the rear step reaches out past the rear wall's inner face: {x1:.1f}"
            lo, hi = V["rear_door_y0"], V["rear_door_y0"] + V["rear_door_w"]
            assert lo - TOL <= y0 and y1 <= hi + TOL, (y0, y1)
        assert z1 - z0 <= 24.5 * 25.4 + 30 + TOL, f"{door} step {z1 - z0:.0f} mm tall"
        assert all(lo - TOL <= c <= hi + TOL for c, lo, hi in zip(b.cog, (x0, y0, z0), (x1, y1, z1))), (door, b.cog)


def test_steps_fold_out_to_the_ground_at_camp():
    """Out, each step's treads stand outside its wall, the landing gear's feet on the ground, and BDY-27's reach
    holds for the floor's height."""
    from cad.model.products.steps import reach
    lay = layouts()[1]
    V = lay.V
    assert reach(V["floor_z"])["five_reach"], reach(V["floor_z"])
    for door, (b, kids) in steps(1).items():
        treads = [k for k in kids if k.label.startswith("tread") and "strip" not in k.label]
        feet = [k for k in kids if k.label == "landing gear foot"]
        assert len(treads) == 5 and len(feet) == 2, (door, len(treads), len(feet))
        t = _bb(treads)
        if door == "entry":
            assert t[4] <= -V["half_bw"] - 20, f"the entry step's treads at {t[4]:.0f}, not outside the kerb wall"
        else:
            assert t[0] >= V["body_x1"] + 20, f"the rear step's treads at {t[0]:.0f}, not outside the rear wall"
        f = _bb(feet)
        assert abs(f[2]) <= 0.5, f"{door} step's feet at Z {f[2]:.1f}, not on the ground"
        top = max(_bb([k])[5] for k in treads)
        assert 0 < V["floor_z"] - top <= 7.5 * 25.4, f"{door}: the top tread {V['floor_z'] - top:.0f} mm below the threshold"


def test_doors_open_over_their_steps_at_camp_and_close_in_travel():
    day, camp = layouts()
    V = day.V
    for iid, out_of in (("BD-07", lambda bb: bb[1] < -V["half_bw"] - 300), ("BD-15", lambda bb: bb[3] > V["body_x1"] + 300)):
        leaf = lambda lay: next(k for k in _door(lay, iid).children if k.label == "door leaf")
        assert not out_of(_bb([leaf(day)])), f"{iid}'s leaf stands open in travel"
        assert out_of(_bb([leaf(camp)])), f"{iid}'s leaf is not open at camp"


def test_the_checks_still_read_the_doors_as_before():
    """The fit and clearance checks read the doors by their blocks, the same in both states, and the width check
    reads the entry door's handle as 40 mm proud (data/body/body.yaml): the door model keeps inside both."""
    import yaml
    from cad.partsdb import DATA
    day, camp = layouts()
    for iid in ("BD-07", "BD-15"):
        assert day.find(iid).box == camp.find(iid).box, iid
    proj = next(o["proj"] for o in yaml.safe_load((DATA / "body" / "body.yaml").read_text())["openings"] if o["id"] == "OP-02")
    bb = _bb([_door(day, "BD-07")])
    assert -day.V["half_bw"] - bb[1] <= proj + 0.1, f"the entry door stands {-day.V['half_bw'] - bb[1]:.1f} mm proud, {proj} mm allowed"
    rep = ROOT / "build" / "trailer" / "trailer.json"
    if not rep.exists():
        pytest.skip("no trailer build")
    rows = {c["id"]: c for c in json.loads(rep.read_text())["checks"]}
    assert rows["BDY-27"]["ok"], rows["BDY-27"]["detail"]
    assert rows["BDY-28"]["ok"], rows["BDY-28"]["detail"]


def test_the_rear_steps_zone_is_kept_in_travel_only_and_the_grate_clears_its_mount():
    """LA-K6 keeps the stowed rear step's 330 mm inside the rear door in travel, where the walk band LA-K5 ends. At camp
    the step is out, K6 is not kept and K5 runs to the rear wall. The sand grate WR-02 starts inboard of the step's
    mount, so it lifts out with the step in place."""
    from cad.trailer_model import model_specs
    day, camp = layouts()
    V = day.V
    k5, k6 = day.find("LA-K5").box, day.find("LA-K6").box
    assert k6[3] == V["in_x1"] and k6[3] - k6[0] == V["rear_step_keep"], k6
    assert k5[3] == k6[0], (k5, k6)
    assert not any(b.id == "LA-K6" for b in camp.blocks), "LA-K6 is kept at camp"
    assert camp.find("LA-K5").box[3] == V["in_x1"], camp.find("LA-K5").box
    for state in (0, 1):
        mount = _bb([k for k in steps(state)["rear"][1] if k.label.startswith("mount")])
        lay = layouts()[state]
        g = next(b for b in lay.blocks if b.id == "WR-02")
        grate = _bb([k for p, bx in PR.placements(model_specs(lay)["WR-02"], g, lay) for k in PR.pieces(p, bx, lay.V, g)])
        assert grate[3] <= mount[0] + TOL, f"step_state {state}: the grate reaches X {grate[3]:.0f}, the mount starts at {mount[0]:.0f}"


def _glb_names(path) -> set:
    data = path.read_bytes()
    n = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + n])
    return {x.get("name", "") for x in doc.get("nodes", [])} | {x.get("name", "") for x in doc.get("meshes", [])}


def test_the_camp_glb_has_the_steps_out():
    out = ROOT / "build" / "trailer"
    if not (out / "trailer.glb").exists():
        pytest.skip("no trailer build")
    camp = out / "trailer-camp.glb"
    assert camp.exists(), "the trailer stage wrote no trailer-camp.glb"
    names = _glb_names(camp)
    assert any("BD-16" in n for n in names) and any(n.startswith("tread 5") for n in names), sorted(names)[:20]
    assert any(n.startswith("BD-07") and "open" in n for n in names), "the camp glb's entry door is not open"
    assert not any(n.startswith("BD-07") and "open" in n for n in _glb_names(out / "trailer.glb"))
