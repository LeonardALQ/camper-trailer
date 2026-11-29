"""The walkthrough video of the trailer's inside, rendered by Blender 4.5 in camper-trailer-render:0.1 (docker/render).

    blender -b --factory-startup -P render/walkthrough.py -- --glb build/trailer/trailer.glb --mode MODE --out DIR

Modes: check (the camera's clearance and pace only), stills (the six stills), video (every frame, skipping frames
already in DIR, so a stopped render resumes), calibrate (the sun against the sky). The model is the build's glb, in
metres, X forward to back, Y kerb side negative, Z up from the ground. The camp glb (build/trailer/trailer-camp.glb)
has the steps folded out and both doors open, so the walk climbs the entry door's treads. On the travel glb the
entry door is swung open here and the eye climbs the nominal treads' heights. Every part takes a material from
render/materials.yaml. The lights inside are render-only: the model has no light fittings.
"""
import argparse
import json
import math
import os
import re
import sys
import time

import bpy
import numpy as np
import yaml
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
CLEAR_M = 0.150          # the camera stays this far from every surface on every frame
EYE_M = 1.65             # eye height above the ground outside and above the floor inside
FLOOR_Z = 0.925          # the floor's top above the ground (BODY.md)
MAX_WALK_MS = 1.0        # a slow walk
MAX_TURN_DS = 40.0       # degrees a second

# The sun: from the kerb side and a little behind, 38 degrees up, so it shines in through the open door.
SUN_ELEVATION = math.radians(38.0)
SUN_FROM = (0.45, -0.89)                  # horizontal direction toward the sun
SUN_STRENGTH = 70.0                       # W/m2 (Blender units): 4.5 times the Nishita sky on the ground (--mode calibrate)
SKY_STRENGTH = 1.0

STILLS = {                                # name: time in s on the walk
    "1-outside-at-the-steps": 1.5,
    "2-climbing": 7.4,
    "3-the-doorway": 10.6,
    "4-desk-and-bed": 16.6,
    "5-kitchen": 21.8,
    "6-wet-room": 40.4,
}
POSTER = "3-the-doorway"

# The entry door's fold-out steps (BD-16.1, Torklift's five-step A9105) at camp: each tread's top above the ground
# and its middle out from the kerb wall's face, m (fx42-detail). The camp glb's own treads replace these.
TREADS = [(0.885, 0.142), (0.695, 0.332), (0.504, 0.522), (0.314, 0.712), (0.123, 0.902)]
WALL_Y = -1.2                             # the kerb wall's outer face
DOOR_X = 3.773                            # the entry door's middle
DOOR_HEAD = 2.660                         # the entry door's head above the ground, read from the model when it can
BD07_KNUCKLES = (3.4605, -1.205)          # the entry door's hinge line (fx42-detail)
BD07_OPEN = -100.0                        # the travel glb's entry door swung open on it. The camp glb's stands open
BD07_SWING = {"door leaf", "tinted window", "pleated blind", "handle, outside", "handle, inside", "hinge leaf",
              "security door, frame", "security door, mesh", "security door, hinge leaf", "door catch"}
IN_Z = FLOOR_Z + EYE_M

# The walk inside, after the climb, as (time after stepping in s, eye m, point looked at m): the desk under the bed,
# round to the kitchen and the laundry, to the inner door as it opens, into the wet room from the rear door to the
# toilet, then back out turning to the entry door.
INSIDE = [
    (0.0, (3.80, -0.72, IN_Z), (3.95, 1.00, 2.10)),
    (2.5, (3.84, -0.42, IN_Z), (3.00, 0.60, 2.00)),
    (5.0, (3.88, -0.30, IN_Z), (2.15, 0.00, 1.70)),
    (6.5, (3.90, -0.25, IN_Z), (2.15, -0.25, 1.75)),
    (11.0, (3.98, -0.22, IN_Z), (4.45, 1.00, 1.90)),
    (13.0, (4.08, -0.05, IN_Z), (4.95, 0.90, 1.85)),
    (17.5, (4.18, 0.18, IN_Z), (4.70, -0.90, 1.85)),
    (20.5, (4.50, 0.06, IN_Z), (5.19, 0.01, 2.20)),
    (22.5, (4.95, 0.02, IN_Z), (5.80, 0.00, 2.10)),
    (25.0, (5.30, 0.00, IN_Z), (6.20, -0.05, 2.25)),
    (29.5, (5.32, 0.00, IN_Z), (6.00, -0.85, 2.00)),
    (33.0, (4.65, -0.15, IN_Z), (3.77, -1.20, 1.90)),
]
WR04_OPEN = (19.0, 21.5, 92.0)            # after stepping in, the inner door opens between these times, to this angle
WET_ROOM = (20.5, 31.5)                   # after stepping in, the frames that look into the wet room
EXPOSURE_OUT = -4.6                       # EV in the sun outside
EXPOSURE_CLIMB = [(5.0, -4.6), (7.4, -1.3), (9.0, -0.4)]   # eased up as the doorway fills the view on the steps
# EV inside, by time after stepping in: down while the open rear door shows the sunlit ground, and at the end, when
# the open entry door does
EXPOSURE_INSIDE = [(0.3, 0.3), (21.0, 0.3), (23.5, -1.9), (27.0, -1.9), (29.5, -1.5), (31.0, -1.0), (33.0, -1.0)]

# render-only lights: the services give zones, not places (data/services.yaml): soft ceiling discs in the living
# area and the wet room's 24 V light. Position m, diameter m, power W.
LIGHTS = [
    ((3.80, -0.30, 2.917), 0.13, 6.0),
    ((4.62, 0.05, 2.917), 0.13, 6.0),
    ((5.70, 0.00, 2.912), 0.24, 16.0),
]
LIGHT_COLOUR = (1.0, 0.86, 0.72)          # about 3,500 K


def walk_keys(treads, head):
    """The whole walk as (time s, eye m, point looked at m), with the times it steps in and the exposure's keys. It
    walks up to the entry door's steps from the kerb side, climbs them with the eye 1.65 m over each tread in turn,
    ducks under the door's head by enough to keep CLEAR_M, and goes on with INSIDE."""
    x = DOOR_X
    keys = [
        (0.0, (5.25, -4.45, EYE_M), (3.77, -1.30, 1.30)),
        (2.6, (4.45, -3.30, EYE_M), (3.77, -1.40, 1.05)),
        (5.0, (x, -2.40, EYE_M), (x, -1.50, 1.10)),
    ]
    looks = [(x + 0.01, -1.10, 1.30), (x + 0.02, -0.60, 1.60), (x + 0.04, 0.00, 1.85), (x + 0.07, 0.50, 2.05),
             (x + 0.10, 0.90, 2.20)]
    t = 5.0
    climb = sorted(treads, key=lambda r: -r[1])                 # from the bottom tread up
    duck = min(head - CLEAR_M - 0.04, climb[-1][0] + EYE_M)
    for i, (top, out) in enumerate(climb):
        y = WALL_Y - out + 0.03
        z = top + EYE_M if i < len(climb) - 1 else min(top + EYE_M, duck + 0.04)  # stooping on the top one
        look = looks[min(i, len(looks) - 1)]
        t += 0.55                                               # the rise onto the tread
        keys.append((t, (x, y, z), look))
        t += 0.25                                               # a moment on it
        keys.append((t, (x, y + 0.04, z), look))
    t += 0.7
    keys.append((t, (x + 0.005, WALL_Y + 0.03, duck), (x + 0.12, 1.00, 2.25)))
    t += 0.65
    keys.append((t, (x + 0.015, -0.95, 0.5 * (duck + IN_Z) + 0.02), (x + 0.17, 1.00, 2.15)))
    t_in = t + 0.6
    keys += [(t_in + dt, p, q) for dt, p, q in INSIDE]
    exposure = [(0.0, EXPOSURE_OUT)] + EXPOSURE_CLIMB + [(t_in + dt, ev) for dt, ev in EXPOSURE_INSIDE]
    return keys, t_in, exposure


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="walkthrough.py")
    p.add_argument("--glb", required=True)
    p.add_argument("--parts", default=None, help="trailer.parts.json, beside the glb by default")
    p.add_argument("--materials", default=os.path.join(HERE, "materials.yaml"))
    p.add_argument("--mode", choices=("check", "stills", "video", "calibrate"), default="check")
    p.add_argument("--out", required=True)
    p.add_argument("--samples", type=int, default=128)
    p.add_argument("--samples-wet", type=int, default=0, help="samples for the frames that look into the wet room")
    p.add_argument("--threshold", type=float, default=0.02)
    p.add_argument("--threads", type=int, default=64)
    p.add_argument("--percent", type=int, default=100)
    p.add_argument("--frames", default="", help="first-last or a comma list, a subset of the video's frames")
    p.add_argument("--stills", default="", help="comma-separated still names, all by default")
    p.add_argument("--guiding", type=int, default=0, help="Cycles path guiding, 1 for the stills")
    p.add_argument("--save-blend", default="")
    return p.parse_args(argv)


# ---------- the walk ----------

def _pchip(ts, ys):
    """Monotone cubic slopes (Fritsch-Carlson): no overshoot, so the eye never swings past a key into a wall."""
    n = len(ts)
    h = [ts[i + 1] - ts[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    return m


def _hermite(ts, ys, ms, t):
    if t <= ts[0]:
        return ys[0]
    if t >= ts[-1]:
        return ys[-1]
    i = max(k for k in range(len(ts) - 1) if ts[k] <= t)
    h = ts[i + 1] - ts[i]
    s = (t - ts[i]) / h
    h00, h10 = 2 * s ** 3 - 3 * s ** 2 + 1, s ** 3 - 2 * s ** 2 + s
    h01, h11 = -2 * s ** 3 + 3 * s ** 2, s ** 3 - s ** 2
    return h00 * ys[i] + h10 * h * ms[i] + h01 * ys[i + 1] + h11 * h * ms[i + 1]


class Walk:
    def __init__(self, keys):
        self.ts = [k[0] for k in keys]
        self.ch = []
        yaws, pitches = [], []
        for _, p, q in keys:
            dx, dy, dz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
            yaw = math.atan2(-dx, dy)
            if yaws:                                   # unwrap so the turn takes the short way
                while yaw - yaws[-1] > math.pi:
                    yaw -= 2 * math.pi
                while yaw - yaws[-1] < -math.pi:
                    yaw += 2 * math.pi
            yaws.append(yaw)
            pitches.append(math.atan2(dz, math.hypot(dx, dy)))
        cols = [[k[1][j] for k in keys] for j in range(3)] + [yaws, pitches]
        for ys in cols:
            self.ch.append((ys, _pchip(self.ts, ys)))

    def at(self, t):
        v = [_hermite(self.ts, ys, ms, t) for ys, ms in self.ch]
        return Vector(v[:3]), v[3], v[4]


# ---------- the scene ----------

def import_model(glb):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    lo = Vector((1e9, 1e9, 1e9))
    hi = -lo
    for o in meshes:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
    print("model bounds lo %s hi %s, %d meshes" % (tuple(round(v, 3) for v in lo), tuple(round(v, 3) for v in hi),
                                                   len(meshes)))
    floor = next(o for o in meshes if o.name.startswith("BD-01"))
    fz = max((floor.matrix_world @ Vector(c)).z for c in floor.bound_box)
    if abs(fz - FLOOR_Z) > 0.01 or not (4.3 < hi.x - lo.x < 9.0):
        raise SystemExit("the glb is not in metres with the floor's top at %.3f m (found %.3f)" % (FLOOR_Z, fz))
    return meshes, lo, hi


def part_info(obj):
    """(group, part id, part node, sub-part name or None) from the object's place in the tree."""
    chain = []
    o = obj
    while o is not None:
        chain.append(o)
        o = o.parent
    # chain[-1] is the assembly ASM-TR, chain[-2] its group, chain[-3] the part
    if len(chain) < 3:
        return None, obj.name.split(" ")[0], obj, None
    group = re.sub(r"\.\d{3}$", "", chain[-2].name)
    part = chain[-3]
    pid = part.name.split(" ")[0]
    sub = None if obj is part else re.sub(r"\.\d{3}$", "", obj.name)
    return group, pid, part, sub


class Shaders:
    def __init__(self, spec):
        self.spec = spec
        self.bevel = spec.get("bevel_mm", 2.0) / 1000.0
        self.bevel_samples = int(spec.get("bevel_samples", 2))
        self.made = {}

    def get(self, name):
        if name not in self.made:
            self.made[name] = self.build(name, self.spec["shaders"][name])
        return self.made[name]

    def satin(self, colour):
        key = "satin %.3f %.3f %.3f" % tuple(colour[:3])
        if key not in self.made:
            self.made[key] = self.build(key, {"kind": "principled", "color": list(colour[:3]), "roughness": 0.5})
        return self.made[key]

    def build(self, name, s):
        mat = bpy.data.materials.new("R " + name)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        N, L = nt.nodes, nt.links
        out = N.new("ShaderNodeOutputMaterial")
        kind = s["kind"]
        geo = N.new("ShaderNodeNewGeometry")

        def noise(scale, detail=6.0, rough=0.55, stretch=(1, 1, 1), distortion=0.0):
            mp = N.new("ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (scale * stretch[0], scale * stretch[1], scale * stretch[2])
            L.new(geo.outputs["Position"], mp.inputs["Vector"])
            nz = N.new("ShaderNodeTexNoise")
            nz.inputs["Detail"].default_value = detail
            nz.inputs["Roughness"].default_value = rough
            nz.inputs["Distortion"].default_value = distortion
            L.new(mp.outputs["Vector"], nz.inputs["Vector"])
            return nz

        def ramp(fac, c1, c2, a=0.35, b=0.65):
            r = N.new("ShaderNodeValToRGB")
            r.color_ramp.elements[0].position = a
            r.color_ramp.elements[0].color = (*c2, 1)
            r.color_ramp.elements[1].position = b
            r.color_ramp.elements[1].color = (*c1, 1)
            L.new(fac, r.inputs["Fac"])
            return r.outputs["Color"]

        def front_fresnel():
            # a thin pane: the Fresnel reflection on the face a ray enters, none on the face it leaves, where a
            # glass Fresnel would reflect it all back past the critical angle and the pane would look black
            fr = N.new("ShaderNodeFresnel")
            fr.inputs["IOR"].default_value = 1.49
            inv = N.new("ShaderNodeMath")
            inv.operation = "SUBTRACT"
            inv.inputs[0].default_value = 1.0
            L.new(geo.outputs["Backfacing"], inv.inputs[1])
            mul = N.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            L.new(fr.outputs["Fac"], mul.inputs[0])
            L.new(inv.outputs["Value"], mul.inputs[1])
            return mul.outputs["Value"]

        if kind == "glass":
            # the tint is the pane's transmission, split over its two faces
            t = [math.sqrt(c) for c in s["tint"]]
            tr = N.new("ShaderNodeBsdfTransparent")
            tr.inputs["Color"].default_value = (*t, 1)
            gl = N.new("ShaderNodeBsdfGlossy")
            gl.inputs["Roughness"].default_value = s.get("roughness", 0.0)
            mix = N.new("ShaderNodeMixShader")
            L.new(front_fresnel(), mix.inputs["Fac"])
            L.new(tr.outputs["BSDF"], mix.inputs[1])
            L.new(gl.outputs["BSDF"], mix.inputs[2])
            L.new(mix.outputs["Shader"], out.inputs["Surface"])
            return mat
        if kind == "mesh":
            # a fine woven mesh seen from a metre or more: a see-through veil of wire, its open area the
            # transparent share, since a true 2 mm weave would shimmer in moire at this resolution
            tr = N.new("ShaderNodeBsdfTransparent")
            wire = N.new("ShaderNodeBsdfPrincipled")
            wire.inputs["Base Color"].default_value = (*s["color"], 1)
            wire.inputs["Metallic"].default_value = s.get("metallic", 1.0)
            wire.inputs["Roughness"].default_value = s.get("roughness", 0.45)
            mix = N.new("ShaderNodeMixShader")
            mix.inputs["Fac"].default_value = s.get("cover", 0.5)
            L.new(tr.outputs["BSDF"], mix.inputs[1])
            L.new(wire.outputs["BSDF"], mix.inputs[2])
            L.new(mix.outputs["Shader"], out.inputs["Surface"])
            return mat
        if kind == "frosted":
            ff = front_fresnel()
            tl = N.new("ShaderNodeBsdfTranslucent")
            tl.inputs["Color"].default_value = (*s["tint"], 1)
            tr = N.new("ShaderNodeBsdfTransparent")
            tr.inputs["Color"].default_value = (0.25, 0.25, 0.25, 1)
            m1 = N.new("ShaderNodeAddShader")
            L.new(tl.outputs["BSDF"], m1.inputs[0])
            L.new(tr.outputs["BSDF"], m1.inputs[1])
            gl = N.new("ShaderNodeBsdfGlossy")
            gl.inputs["Roughness"].default_value = 0.25
            mix = N.new("ShaderNodeMixShader")
            L.new(ff, mix.inputs["Fac"])
            L.new(m1.outputs["Shader"], mix.inputs[1])
            L.new(gl.outputs["BSDF"], mix.inputs[2])
            L.new(mix.outputs["Shader"], out.inputs["Surface"])
            return mat

        # every other kind is a Principled BSDF, its colour and bump set by the kind
        colour = None
        bump_h = None
        bump_strength = s.get("bump", 0.0)
        extra = {}
        if kind in ("principled", "screen", "tread"):
            colour = tuple(s["color"])
            if bump_strength:
                bump_h = noise(s.get("bump_scale", 200.0)).outputs["Fac"]
            if kind == "tread":
                vo = N.new("ShaderNodeTexVoronoi")
                vo.feature = "DISTANCE_TO_EDGE"
                mp = N.new("ShaderNodeMapping")
                mp.inputs["Scale"].default_value = (40, 40, 40)
                L.new(geo.outputs["Position"], mp.inputs["Vector"])
                L.new(mp.outputs["Vector"], vo.inputs["Vector"])
                bump_h = vo.outputs["Distance"]
                bump_strength = 0.25
        elif kind == "speckle":
            nz = noise(s.get("scale", 100.0), detail=8.0, rough=0.6)
            colour = ramp(nz.outputs["Fac"], s["color"], s["color2"], 0.42, 0.58)
            bump_h = nz.outputs["Fac"]
        elif kind == "wood":
            ax = s.get("axis", "z")
            stretch = {"x": (0.04, 1, 1), "y": (1, 0.04, 1), "z": (1, 1, 0.04)}[ax]
            nz = noise(s.get("scale", 6.0), detail=10.0, rough=0.62, stretch=stretch, distortion=0.6)
            fine = noise(s.get("scale", 6.0) * 12, detail=4.0, rough=0.5, stretch=stretch)
            mixf = N.new("ShaderNodeMath")
            mixf.operation = "MULTIPLY_ADD"
            mixf.inputs[1].default_value = 0.35
            L.new(fine.outputs["Fac"], mixf.inputs[0])
            L.new(nz.outputs["Fac"], mixf.inputs[2])
            colour = ramp(mixf.outputs["Value"], s["color"], s["color2"], 0.45, 0.85)
            bump_h = fine.outputs["Fac"]
            bump_strength = 0.03
        elif kind in ("fabric", "quilted"):
            colour = tuple(s["color"])
            extra = {"Sheen Weight": s.get("sheen", 0.6), "Sheen Roughness": 0.4}
            if kind == "fabric":
                bump_h = noise(s.get("scale", 300.0), detail=3.0).outputs["Fac"]
                bump_strength = 0.15
            else:
                vo = N.new("ShaderNodeTexVoronoi")
                vo.feature = "DISTANCE_TO_EDGE"
                mp = N.new("ShaderNodeMapping")
                mp.inputs["Scale"].default_value = (s.get("scale", 9.0),) * 3
                L.new(geo.outputs["Position"], mp.inputs["Vector"])
                L.new(mp.outputs["Vector"], vo.inputs["Vector"])
                cl = N.new("ShaderNodeMath")
                cl.operation = "MINIMUM"
                cl.inputs[1].default_value = 0.08
                L.new(vo.outputs["Distance"], cl.inputs[0])
                bump_h = cl.outputs["Value"]
                bump_strength = 0.6
        elif kind == "ground":
            # red-brown dirt, varied gently over metres, strewn with fine gravel in drifts: small stones from a
            # Voronoi pattern (about 20 mm), each its own shade, and a sandy grain over everything in the bump
            def maprange(sock, a0, a1, b0, b1):
                m = N.new("ShaderNodeMapRange")
                m.interpolation_type = "SMOOTHSTEP"
                m.inputs["From Min"].default_value, m.inputs["From Max"].default_value = a0, a1
                m.inputs["To Min"].default_value, m.inputs["To Max"].default_value = b0, b1
                L.new(sock, m.inputs["Value"])
                return m.outputs["Result"]

            def vmath(op, a_, b_):
                v = N.new("ShaderNodeVectorMath")
                v.operation = op
                for i, x in enumerate((a_, b_)):
                    if isinstance(x, (int, float)):
                        v.inputs["Scale"].default_value = x
                    elif isinstance(x, tuple):
                        v.inputs[i].default_value = x
                    else:
                        L.new(x, v.inputs["Scale"] if op == "SCALE" and i == 1 else v.inputs[i])
                return v.outputs["Vector"]

            big = noise(0.25, detail=2.0, rough=0.5)
            dirt = ramp(big.outputs["Fac"], s["dirt"], s["dirt2"], 0.25, 0.75)
            drift = maprange(noise(1.1, detail=3.0, rough=0.5).outputs["Fac"], 0.36, 0.56, 0.0, 1.0)
            mp = N.new("ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (s.get("stone_scale", 50.0),) * 3
            L.new(geo.outputs["Position"], mp.inputs["Vector"])
            vo = N.new("ShaderNodeTexVoronoi")
            vo.feature = "F1"
            L.new(mp.outputs["Vector"], vo.inputs["Vector"])
            stone = maprange(vo.outputs["Distance"], 0.42, 0.28, 0.0, 1.0)
            cover = N.new("ShaderNodeMath")
            cover.operation = "MULTIPLY"
            L.new(stone, cover.inputs[0])
            L.new(drift, cover.inputs[1])
            shade = N.new("ShaderNodeSeparateColor")
            L.new(vo.outputs["Color"], shade.inputs["Color"])
            pebble = ramp(shade.outputs["Red"], s["stone2"], s["stone"], 0.0, 1.0)
            mixed = vmath("ADD", dirt, vmath("SCALE", vmath("SUBTRACT", pebble, dirt), cover.outputs["Value"]))
            grain = noise(240.0, detail=3.0, rough=0.6)
            colour = vmath("SCALE", mixed, maprange(grain.outputs["Fac"], 0.3, 0.7, 0.86, 1.1))
            h = N.new("ShaderNodeMath")
            h.operation = "MULTIPLY_ADD"
            h.inputs[1].default_value = 0.25
            L.new(grain.outputs["Fac"], h.inputs[0])
            L.new(cover.outputs["Value"], h.inputs[2])
            bump_h = h.outputs["Value"]
            bump_strength = 0.8
            s = dict(s, roughness=0.9, bump_distance=0.004)
        else:
            raise SystemExit("unknown shader kind %s in %s" % (kind, name))

        def bsdf(normal):
            b = N.new("ShaderNodeBsdfPrincipled")
            if isinstance(colour, tuple):
                b.inputs["Base Color"].default_value = (*colour, 1)
            else:
                L.new(colour, b.inputs["Base Color"])
            b.inputs["Roughness"].default_value = s.get("roughness", 0.5)
            b.inputs["Metallic"].default_value = s.get("metallic", 0.0)
            if s.get("coat"):
                b.inputs["Coat Weight"].default_value = s["coat"]
                b.inputs["Coat Roughness"].default_value = 0.05
            if s.get("anisotropic"):
                b.inputs["Anisotropic"].default_value = s["anisotropic"]
            if "specular" in s:
                b.inputs["Specular IOR Level"].default_value = s["specular"]
            for k, v in extra.items():
                b.inputs[k].default_value = v
            if kind == "screen":
                b.inputs["Emission Color"].default_value = (*s["emission"], 1)
                b.inputs["Emission Strength"].default_value = s.get("strength", 1.0)
            if normal is not None:
                L.new(normal, b.inputs["Normal"])
            return b.outputs["BSDF"]

        def bump(normal_in):
            if bump_h is None or not bump_strength:
                return normal_in
            bp = N.new("ShaderNodeBump")
            bp.inputs["Strength"].default_value = min(1.0, bump_strength)
            bp.inputs["Distance"].default_value = s.get("bump_distance", 0.001)
            L.new(bump_h, bp.inputs["Height"])
            if normal_in is not None:
                L.new(normal_in, bp.inputs["Normal"])
            return bp.outputs["Normal"]

        plain = bsdf(bump(None))
        if kind == "ground" or self.bevel <= 0:
            L.new(plain, out.inputs["Surface"])
            return mat
        # the bevel rounds the CAD's sharp edges for camera rays only, where it shows, and costs nothing elsewhere
        bv = N.new("ShaderNodeBevel")
        bv.samples = self.bevel_samples
        bv.inputs["Radius"].default_value = self.bevel
        soft = bsdf(bump(bv.outputs["Normal"]))
        lp = N.new("ShaderNodeLightPath")
        mix = N.new("ShaderNodeMixShader")
        L.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
        L.new(plain, mix.inputs[1])
        L.new(soft, mix.inputs[2])
        L.new(mix.outputs["Shader"], out.inputs["Surface"])
        return mat


def gltf_colour(obj):
    for slot in obj.material_slots:
        m = slot.material
        if m and m.use_nodes:
            for n in m.node_tree.nodes:
                if n.type == "BSDF_PRINCIPLED":
                    return tuple(n.inputs["Base Color"].default_value)
    return (0.5, 0.5, 0.5, 1.0)


def assign_materials(meshes, spec, parts_json):
    texts = {}
    if parts_json and os.path.exists(parts_json):
        texts = {k: (p.get("material") or "") for k, p in json.load(open(parts_json))["parts"].items()}
    sh = Shaders(spec)
    parts, subs = spec.get("parts", {}), spec.get("subparts", {})
    patterns = [(re.compile(p["match"]), p["shader"]) for p in spec.get("subpart_patterns", [])]
    used = {}
    fallback = []
    for o in meshes:
        group, pid, _, sub = part_info(o)
        name = None
        pattern = next((shader for rx, shader in patterns if sub and rx.fullmatch(sub)), None)
        if sub and "%s/%s" % (pid, sub) in parts:
            name = parts["%s/%s" % (pid, sub)]["shader"]
        elif sub and sub in subs:
            name = subs[sub]
        elif pattern:
            name = pattern
        elif pid in parts:
            name = parts[pid]["shader"]
        else:
            text = texts.get(pid, "")
            for kw in spec.get("keywords", []):
                if kw["match"] in text:
                    name = kw["shader"]
                    break
            if name is None and group in spec.get("groups", {}):
                name = spec["groups"][group]
        mat = sh.get(name) if name else sh.satin(gltf_colour(o))
        if not name:
            fallback.append("%s/%s" % (pid, sub or ""))
        used[name or "satin"] = used.get(name or "satin", 0) + 1
        if not o.material_slots:
            o.data.materials.append(None)
        for slot in o.material_slots:
            slot.link = "OBJECT"
            slot.material = mat
    print("materials:", json.dumps(used, sort_keys=True))
    print("glTF colour fallback for %d meshes: %s" % (len(fallback), ", ".join(sorted(set(fallback)))[:1500]))
    return sh


def find(pid, sub=None):
    for o in bpy.data.objects:
        g, p, part, s = part_info(o)
        if p == pid and (sub is None and o is part or sub is not None and s == sub):
            yield o


STATE = {"t_in": 10.95}                   # the walk's time of stepping in, set by build


def wr04_angle(t):
    """The inner door's angle in degrees at time t: shut, then eased open, then held."""
    t0, t1, ang = WR04_OPEN
    t -= STATE["t_in"]
    s = min(1.0, max(0.0, (t - t0) / (t1 - t0)))
    return ang * s * s * (3 - 2 * s)


def hinge(pid, moving, axis_xy, angle_deg, frames=0):
    """Swing a door's leaf and the parts on it about its hinge line (vertical, at axis_xy). With frames, the angle
    follows wr04_angle with a key on every frame."""
    part = next(o for o in bpy.data.objects if part_info(o)[1] == pid and part_info(o)[2] is o)
    e = bpy.data.objects.new("hinge " + pid, None)
    bpy.context.scene.collection.objects.link(e)
    e.location = (axis_xy[0], axis_xy[1], 0.0)
    bpy.context.view_layer.update()
    for o in list(part.children):
        if re.sub(r"\.\d{3}$", "", o.name) in moving:
            mw = o.matrix_world.copy()
            o.parent = e
            o.matrix_parent_inverse = e.matrix_world.inverted()
            o.matrix_world = mw
    if not frames:
        e.rotation_euler = (0, 0, math.radians(angle_deg))
        return e
    edit = bpy.context.preferences.edit
    edit.keyframe_new_interpolation_type = "LINEAR"
    for f in range(1, frames + 1):
        e.rotation_euler = (0, 0, math.radians(wr04_angle((f - 1) / FPS)))
        e.keyframe_insert("rotation_euler", index=2, frame=f)
    edit.keyframe_new_interpolation_type = "BEZIER"
    return e


def setup_world_and_lights(lo):
    sc = bpy.context.scene
    world = bpy.data.worlds.new("sky")
    sc.world = world
    world.use_nodes = True
    N = world.node_tree.nodes
    N.clear()
    sky = N.new("ShaderNodeTexSky")
    sky.sky_type = "NISHITA"
    sky.sun_disc = False
    sky.sun_elevation = SUN_ELEVATION
    sky.sun_rotation = math.atan2(-SUN_FROM[0], SUN_FROM[1])
    sky.altitude = 300.0
    sky.air_density = 1.0
    sky.dust_density = 1.5
    bg = N.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = SKY_STRENGTH
    out = N.new("ShaderNodeOutputWorld")
    world.node_tree.links.new(sky.outputs["Color"], bg.inputs["Color"])
    world.node_tree.links.new(bg.outputs["Background"], out.inputs["Surface"])
    world.cycles.sampling_method = "MANUAL"
    world.cycles.sample_map_resolution = 1024

    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = SUN_STRENGTH
    sun.angle = math.radians(0.53)
    so = bpy.data.objects.new("sun", sun)
    sc.collection.objects.link(so)
    toward = Vector((SUN_FROM[0] * math.cos(SUN_ELEVATION), SUN_FROM[1] * math.cos(SUN_ELEVATION),
                     math.sin(SUN_ELEVATION)))
    so.rotation_euler = (-toward).to_track_quat("-Z", "Y").to_euler()

    for i, (p, d, w) in enumerate(LIGHTS):
        li = bpy.data.lights.new("ceiling light %d" % i, "AREA")
        li.shape = "DISK"
        li.size = d
        li.energy = w
        li.color = LIGHT_COLOUR
        lo_ = bpy.data.objects.new("ceiling light %d" % i, li)
        lo_.location = p
        lo_.visible_camera = True
        sc.collection.objects.link(lo_)

    # the ground: a 400 m square at Z 0, the model's ground, so the tyres sit 20 mm into it as if loaded
    bpy.ops.mesh.primitive_plane_add(size=400.0, location=(4.0, 0.0, 0.0))
    g = bpy.context.active_object
    g.name = "ground"
    return g


def setup_camera(walk, frames, exposure):
    sc = bpy.context.scene
    cam = bpy.data.cameras.new("eye")
    cam.lens = 20.0
    cam.sensor_width = 36.0
    cam.clip_start = 0.05
    co = bpy.data.objects.new("eye", cam)
    sc.collection.objects.link(co)
    sc.camera = co
    co.rotation_mode = "XYZ"
    # a key on every frame from the walk's spline, linear between them for the motion blur's half frames
    edit = bpy.context.preferences.edit
    edit.keyframe_new_interpolation_type = "LINEAR"
    for f in range(1, frames + 1):
        p, yaw, pitch = walk.at((f - 1) / FPS)
        co.location = p
        co.rotation_euler = (math.pi / 2 + pitch, 0.0, yaw)
        co.keyframe_insert("location", frame=f)
        co.keyframe_insert("rotation_euler", frame=f)
    edit.keyframe_new_interpolation_type = "BEZIER"
    ex = sc.view_settings
    for t, ev in exposure:
        ex.exposure = ev
        ex.keyframe_insert("exposure", frame=1 + t * FPS)
    return co


def render_settings(a):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    cy = sc.cycles
    cy.device = "CPU"
    sc.render.threads_mode = "FIXED"
    sc.render.threads = a.threads
    cy.samples = a.samples
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = a.threshold
    cy.use_denoising = True
    cy.denoiser = "OPENIMAGEDENOISE"
    cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    cy.denoising_prefilter = "ACCURATE"
    try:
        cy.denoising_quality = "HIGH"
    except (AttributeError, TypeError):
        pass
    cy.max_bounces = 8
    cy.diffuse_bounces = 3
    cy.glossy_bounces = 3
    cy.transmission_bounces = 6
    cy.transparent_max_bounces = 16
    cy.volume_bounces = 0
    cy.caustics_reflective = False
    cy.caustics_refractive = False
    cy.blur_glossy = 1.0
    cy.sample_clamp_indirect = 8.0
    cy.use_light_tree = True
    cy.seed = 7
    cy.use_animated_seed = False
    if a.guiding:
        cy.use_guiding = True
        cy.use_surface_guiding = True
        cy.use_volume_guiding = False
    sc.render.use_persistent_data = True
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter = 0.5
    sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
    sc.render.resolution_percentage = a.percent
    sc.render.fps = FPS
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 95
    sc.view_settings.view_transform = "AgX"
    for look in ("AgX - Medium High Contrast", "AgX - Base Contrast", "None"):
        try:
            sc.view_settings.look = look
            break
        except TypeError:
            continue


# ---------- the clearance check ----------

def fib_dirs(n):
    out = []
    g = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        z = 1 - 2 * (i + 0.5) / n
        r = math.sqrt(1 - z * z)
        out.append(Vector((r * math.cos(g * i), r * math.sin(g * i), z)))
    return out


def mesh_arrays(objs):
    """World-space vertices and triangles of the objects, as numpy arrays."""
    dg = bpy.context.evaluated_depsgraph_get()
    verts, tris = [], []
    base = 0
    for o in objs:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        nv = len(me.vertices)
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(o.matrix_world)
        co = co @ mw[:3, :3].T + mw[:3, 3]
        lt = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get("vertices", lt)
        verts.append(co)
        tris.append(lt.reshape(-1, 3) + base)
        base += nv
        ev.to_mesh_clear()
    return np.concatenate(verts), np.concatenate(tris)


def bvh_of(v, t):
    return BVHTree.FromPolygons(v.tolist(), t.tolist())


def check_clearance(walk, frames, moving):
    """On every frame and half frame (the motion blur's shutter): 400 rays out from the eye and the nearest surface,
    against the static model and the inner door's leaf at its angle then. Fails the render under CLEAR_M."""
    sc = bpy.context.scene
    sc.frame_set(1)
    movers = {o.name for o in moving}
    static = [o for o in bpy.data.objects
              if o.type == "MESH" and o.name != "ground" and o.name not in movers and not o.hide_render]
    sv, st = mesh_arrays(static)
    bvh = bvh_of(sv, st)
    dv0, dt0 = mesh_arrays([o for o in moving if o.type == "MESH"])
    axis = np.array([5.195, 0.294, 0.0])
    print("clearance: %d static triangles, %d on the inner door" % (len(st), len(dt0)))
    dirs = fib_dirs(400)
    worst = (1e9, None)
    bad = []
    door, door_ang = None, None
    for f2 in range(2, 2 * frames + 1):
        f = f2 / 2.0
        t = (f - 1) / FPS
        ang = round(wr04_angle(t), 3)
        if ang != door_ang:
            c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            r = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1]])
            door = bvh_of((dv0 - axis) @ r.T + axis, dt0)
            door_ang = ang
        p, _, _ = walk.at(t)
        dmin = 1e9
        for tree in (bvh, door):
            near = tree.find_nearest(p)
            if near[0] is not None:
                dmin = min(dmin, near[3])
            for d in dirs:
                hit = tree.ray_cast(p, d, CLEAR_M + 0.05)
                if hit[0] is not None:
                    dmin = min(dmin, hit[3])
        if dmin < worst[0]:
            worst = (dmin, f)
        if dmin < CLEAR_M:
            bad.append((f, round(dmin, 3)))
    speeds, turns = [], []
    dt = 1.0 / FPS
    for f in range(1, frames):
        p0, y0, q0 = walk.at((f - 1) * dt)
        p1, y1, q1 = walk.at(f * dt)
        speeds.append((p1 - p0).length / dt)
        turns.append(math.degrees(math.hypot(y1 - y0, q1 - q0)) / dt)
    report = {"frames": frames, "min_clearance_m": round(worst[0], 3), "at_frame": worst[1],
              "max_speed_m_s": round(max(speeds), 3), "max_turn_deg_s": round(max(turns), 1), "too_close": bad[:40]}
    print("clearance:", json.dumps(report))
    sc.frame_set(1)
    if bad:
        raise SystemExit("the camera comes within %.3f m of a surface (frames %s)" % (worst[0], bad[:10]))
    if max(speeds) > MAX_WALK_MS or max(turns) > MAX_TURN_DS:
        raise SystemExit("the walk is too fast: %.2f m/s, %.1f deg/s" % (max(speeds), max(turns)))
    return report


# ---------- calibration: the sun against the sky on a white plane ----------

def calibrate(a):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    render_settings(a)
    sc = bpy.context.scene
    sc.view_settings.view_transform = "Standard"
    sc.render.resolution_x = sc.render.resolution_y = 32
    sc.render.resolution_percentage = 100
    sc.cycles.samples = 256
    sc.cycles.use_denoising = False
    bpy.ops.mesh.primitive_plane_add(size=2000.0)
    m = bpy.data.materials.new("white")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 1, 1, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 1.0
    m.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.0
    bpy.context.active_object.data.materials.append(m)
    g = setup_world_and_lights(Vector((0, 0, 0)))
    bpy.data.objects.remove(g)
    for o in list(bpy.data.objects):
        if o.name.startswith("ceiling light"):
            bpy.data.objects.remove(o)
    cam = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    sc.collection.objects.link(cam)
    cam.location = (0, 0, 1.0)
    cam.rotation_euler = (0, 0, 0)
    sc.camera = cam
    vals = {}
    sun = bpy.data.objects["sun"]
    bg = sc.world.node_tree.nodes["Background"]
    for case, sun_on, sky_on in (("sky", False, True), ("sun", True, False)):
        sun.hide_render = not sun_on
        bg.inputs["Strength"].default_value = SKY_STRENGTH if sky_on else 0.0
        path = os.path.join(a.out, "cal-%s.png" % case)
        sc.render.image_settings.file_format = "OPEN_EXR"
        sc.render.filepath = path.replace(".png", ".exr")
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(sc.render.filepath)
        px = np.array(img.pixels[:]).reshape(-1, 4)[:, :3]
        vals[case] = float(px.mean())
    ratio = vals["sun"] / max(vals["sky"], 1e-9)
    print("calibrate: white plane, sky %.4f, sun %.4f at strength %.2f, sun/sky %.2f" %
          (vals["sky"], vals["sun"], SUN_STRENGTH, ratio))
    print("for sun/sky = 5 on the ground: SUN_STRENGTH = %.2f" % (SUN_STRENGTH * 5.0 / ratio))


# ---------- main ----------

def world_box(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return Vector(map(min, *pts)), Vector(map(max, *pts))


def camp_treads():
    """The entry door's treads as (top m, middle out from the wall m), read from BD-16.1's grip strips at camp."""
    out = []
    for o in bpy.data.objects:
        g, pid, part, sub = part_info(o)
        if pid == "BD-16.1" and sub and re.fullmatch(r"tread \d+ grip strip", sub):
            lo, hi = world_box([o])
            out.append((round(hi.z, 4), round(WALL_Y - 0.5 * (lo.y + hi.y), 4)))
    return sorted(out, key=lambda r: r[1])


def door_head():
    """The entry door's head: the lowest of its frame and trim ring over the doorway's middle."""
    objs = [o for o in find("BD-07", "door frame")] + [o for o in find("BD-07", "inner trim ring")]
    if not objs:
        return DOOR_HEAD
    v, t = mesh_arrays(objs)
    tree = bvh_of(v, t)
    heads = []
    for y in (WALL_Y - 0.004, WALL_Y + 0.02, WALL_Y + 0.038):
        hit = tree.ray_cast(Vector((DOOR_X, y, 1.8)), Vector((0, 0, 1)), 2.0)
        if hit[0] is not None:
            heads.append(hit[0].z)
    return min(heads) if heads else DOOR_HEAD


def build(a):
    meshes, lo, hi = import_model(a.glb)
    spec = yaml.safe_load(open(a.materials))
    parts_json = a.parts or os.path.join(os.path.dirname(a.glb), "trailer.parts.json")
    assign_materials(meshes, spec, parts_json)
    bd07 = next(o for o in bpy.data.objects if part_info(o)[1] == "BD-07" and part_info(o)[2] is o)
    camp = bd07.name.rstrip(".0123456789").endswith(", open")
    treads = camp_treads() if camp else []
    if len(treads) != len(TREADS) or any(abs(p[0] - q[0]) > 0.03 or abs(p[1] - q[1]) > 0.03
                                         for p, q in zip(treads, TREADS)):
        print("treads in the model %s, so the walk climbs the nominal %s" % (treads, TREADS))
        treads = TREADS
    if not camp:
        hinge("BD-07", BD07_SWING, BD07_KNUCKLES, BD07_OPEN)
    head = door_head()
    keys, t_in, exposure = walk_keys(treads, head)
    STATE.update(t_in=t_in, camp=camp, treads=treads, head=round(head, 4))
    print("camp state %s, treads %s, door head %.3f m, in at %.2f s" % (camp, treads, head, t_in))
    frames = int(round(keys[-1][0] * FPS)) + 1
    wr04 = hinge("WR-04", {"door leaf", "lever, living side", "lever, wet room side"}, (5.195, 0.294), 0.0,
                 frames=frames)
    ground = setup_world_and_lights(lo)
    ground.data.materials.append(Shaders(spec).get("ground"))
    walk = Walk(keys)
    setup_camera(walk, frames, exposure)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, frames
    moving = list(wr04.children_recursive)
    return walk, frames, moving


def samples_at(a, f):
    """The frame's samples: more in the wet room, where the light is mostly bounced and the denoiser blots."""
    t = (f - 1) / FPS - STATE["t_in"]
    return a.samples_wet if a.samples_wet and WET_ROOM[0] <= t <= WET_ROOM[1] else a.samples


def main():
    sys.stdout.reconfigure(line_buffering=True)
    a = parse()
    os.makedirs(a.out, exist_ok=True)
    if a.mode == "calibrate":
        calibrate(a)
        return
    t0 = time.time()
    walk, frames, moving = build(a)
    render_settings(a)
    print("scene built in %.1f s, %d frames, %.1f s" % (time.time() - t0, frames, (frames - 1) / FPS))
    if a.save_blend:
        bpy.ops.wm.save_as_mainfile(filepath=a.save_blend)
    report = check_clearance(walk, frames, moving)
    with open(os.path.join(a.out, "clearance.json"), "w") as f:
        json.dump(report, f, indent=1)
    if a.mode == "check":
        return
    sc = bpy.context.scene
    if a.mode == "stills":
        names = [n for n in STILLS if not a.stills or n in a.stills.split(",")]
        jobs = [(n, int(round(STILLS[n] * FPS)) + 1) for n in names]
    else:
        if "," in a.frames:
            todo = [int(x) for x in a.frames.split(",")]
        elif a.frames:
            first, last = (int(x) for x in a.frames.split("-"))
            todo = range(first, last + 1)
        else:
            todo = range(1, frames + 1)
        jobs = [("f%04d" % f, f) for f in todo]
    log = open(os.path.join(a.out, "frames.log"), "a")
    for name, f in jobs:
        final = os.path.join(a.out, name + ".jpg")
        if os.path.exists(final):
            continue
        sc.frame_set(f)
        sc.cycles.samples = samples_at(a, f)
        tmp = os.path.join(a.out, "." + name + ".part.jpg")
        sc.render.filepath = tmp
        t1 = time.time()
        bpy.ops.render.render(write_still=True)
        os.replace(tmp, final)
        dt = time.time() - t1
        log.write("%s %d %.2f\n" % (name, f, dt))
        log.flush()
        print("rendered %s (frame %d) in %.1f s" % (name, f, dt), flush=True)
    log.close()
    if a.mode == "video" and all(os.path.exists(os.path.join(a.out, "f%04d.jpg" % f)) for f in range(1, frames + 1)):
        times = {}
        for line in open(os.path.join(a.out, "frames.log")):
            n, f, dt = line.split()
            times[int(f)] = float(dt)
        info = {
            "frames": frames, "fps": FPS, "poster_frame": int(round(STILLS[POSTER] * FPS)) + 1,
            "seconds_per_frame": round(sum(times.values()) / max(1, len(times)), 2),
            "render_minutes": round(sum(times.values()) / 60.0, 1),
            "clearance": report,
            "model": {"glb": os.path.basename(a.glb), "camp_state": STATE["camp"],
                      "tread_tops_m": [r[0] for r in STATE["treads"]], "door_head_m": STATE["head"]},
            "settings": {"engine": "Cycles %s, CPU" % bpy.app.version_string, "threads": a.threads,
                         "resolution": "1920 x 1080", "samples": a.samples,
                         "samples_wet_room": a.samples_wet or a.samples, "adaptive_threshold": a.threshold,
                         "denoiser": "OpenImageDenoise, albedo and normal", "path_guiding": bool(a.guiding),
                         "view": "AgX", "motion_blur_shutter": 0.5, "lens_mm": 20.0},
        }
        with open(os.path.join(a.out, "render.json"), "w") as f:
            json.dump(info, f, indent=1)
        print("render.json:", json.dumps(info), flush=True)


if __name__ == "__main__":
    main()
