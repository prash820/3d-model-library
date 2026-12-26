"""Build a small courtyard from plain shapes, add the ten effects one by one, render after each.

  blender -b --python demo.py -- OUT_DIR [--percent 50] [--samples 32] [--only N]
  python3 demo.py OUT_DIR                          # with `pip install bpy`

Doubles as the test for effects.py: every effect runs, twice, to show that repeating one is safe.
"""
import math
import random
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.append(str(Path(__file__).parent))
import effects as fx


def flat(name, colour, roughness=0.8, metallic=0.0):
    m = bpy.data.materials.new(name)
    p = fx._principled(m)
    p.inputs["Base Color"].default_value = (*colour, 1)
    p.inputs["Roughness"].default_value, p.inputs["Metallic"].default_value = roughness, metallic
    return m


def add(kind, name, at, scale, mat, **kw):
    getattr(bpy.ops.mesh, f"primitive_{kind}_add")(location=at, **kw)
    o = bpy.context.object
    o.name, o.scale = name, scale
    o.data.materials.append(mat)
    return o


def courtyard():
    """Grey-box stage: shapes and flat colours only."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rng = random.Random(4)
    s = {}
    brick, stone = flat("brick", (0.36, 0.13, 0.08)), flat("stone", (0.32, 0.30, 0.27))
    earth, copper, iron = flat("earth", (0.10, 0.13, 0.05)), flat("copper", (0.60, 0.26, 0.13), 0.4, 1.0), flat("iron", (0.05, 0.05, 0.055), 0.5, 0.6)
    s["bricks"] = []
    first = None
    for row in range(9):
        for col in range(11):
            at = (-2.5 + col * 0.5 + (row % 2) * 0.25, 1.6, 0.13 + row * 0.24)
            if first is None:
                first = add("cube", "brick", at, (0.235, 0.14, 0.105), brick, size=2)
                bevel = first.modifiers.new("Bevel", "BEVEL")
                bevel.width, bevel.segments = 0.03, 2
                o = first
            else:
                o = first.copy()
                bpy.context.scene.collection.objects.link(o)
                o.location = at
            o.rotation_euler = (0, rng.uniform(-0.015, 0.015), rng.uniform(-0.03, 0.03))
            s["bricks"].append(o)
    # A bank with a square pool cut into it, as four slabs and a bed.
    s["ground"] = []
    for name, at, size in (("back", (0, 0.95, -0.25), (3, 0.75, 0.25)), ("front", (0, -2.3, -0.25), (3, 0.8, 0.25)),
                           ("left", (-2.1, -0.65, -0.25), (0.9, 0.85, 0.25)), ("right", (2.3, -0.65, -0.25), (0.7, 0.85, 0.25))):
        o = add("grid", f"ground {name}", (at[0], at[1], 0), (size[0], size[1], 1), earth, size=2, x_subdivisions=20, y_subdivisions=20)
        solid = o.modifiers.new("Solidify", "SOLIDIFY")
        solid.thickness = 0.5
        s["ground"].append(o)
    s["bed"] = add("cube", "bed", (0.2, -0.65, -0.55), (1.6, 1, 0.1), stone, size=2)
    s["water"] = add("cube", "water", (0.2, -0.65, -0.29), (1.5, 0.95, 0.19), flat("flat water", (0.10, 0.30, 0.32), 0.3), size=2)
    s["rocks"] = []
    for x, y, r in ((-0.75, -0.25, 0.32), (0.1, -1.05, 0.26), (1.2, -0.5, 0.34), (0.55, -0.1, 0.2), (-0.6, -1.25, 0.2)):
        o = add("ico_sphere", "rock", (x, y, -0.2), (r * 1.2, r, r * 0.8), stone, subdivisions=4)
        push = o.modifiers.new("Displace", "DISPLACE")
        push.texture = bpy.data.textures.get("lumps") or bpy.data.textures.new("lumps", "CLOUDS")
        push.strength, push.texture_coords = 0.35, "GLOBAL"
        bpy.ops.object.shade_smooth()
        s["rocks"].append(o)
    s["pot"] = add("uv_sphere", "pot", (1.25, 0.75, 0.42), (0.42, 0.42, 0.40), copper, segments=48, ring_count=24)
    bpy.ops.object.shade_smooth()
    s["spout"] = add("cylinder", "spout", (1.25, 0.75, 0.86), (0.13, 0.13, 0.1), copper, radius=1, depth=2)
    s["post"] = add("cylinder", "post", (-1.45, 0.75, 0.5), (0.04, 0.04, 0.5), iron, radius=1, depth=2)
    s["lamp"] = add("cylinder", "lamp", (-1.45, 0.75, 1.13), (0.11, 0.11, 0.13), flat("lamp", (0.8, 0.6, 0.3)), radius=1, depth=2)
    s["cap"] = add("cone", "cap", (-1.45, 0.75, 1.32), (0.17, 0.17, 0.07), iron, radius1=1, depth=2)
    s["clump"] = add("ico_sphere", "clump", (0, 0, 0), (1, 1, 1), flat("moss", (0.10, 0.20, 0.03)), subdivisions=2, radius=0.028)
    for v in s["clump"].data.vertices:
        v.co = v.co * rng.uniform(0.6, 1.3) + Vector((0, 0, 0.015))
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    bpy.context.scene.collection.objects.link(cam)
    cam.location, cam.data.lens = (0.5, -5.6, 2.5), 50
    cam.rotation_euler = (Vector((0, 0.2, 0.45)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene = bpy.context.scene
    scene.camera = s["camera"] = cam
    scene.render.resolution_x, scene.render.resolution_y = 960, 720
    # Even grey light, so the plain scene can be read before it is lit.
    scene.world = bpy.data.worlds.new("World")
    if not fx.V5:
        scene.world.use_nodes = True
    next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND").inputs[0].default_value = (0.7, 0.7, 0.7, 1)
    return s


def steps(s):
    stage = [*s["bricks"], *s["rocks"], s["pot"], *s["ground"]]
    still = [*s["bricks"][:1], *s["rocks"], s["bed"]]
    front = s["rocks"][1].location + Vector((0, -0.26, 0.15))
    return [
        ("noise colour", lambda: fx.noise_colour([*s["bricks"][:1], *s["rocks"][:1], *s["ground"][:1]], 0.22)),
        ("softbox", lambda: fx.softbox(stage, s["camera"], 0.9)),
        ("bump", lambda: fx.bump(still, 0.5)),
        ("scatter", lambda: [fx.scatter(o, s["clump"], 2500, seed=i) for i, o in enumerate(s["ground"])]),
        ("roughness", lambda: (fx.roughness(s["pot"], 0.08, 0.38), fx.roughness(s["bricks"][:1], 0.6, 0.95),
                               fx.roughness(s["rocks"][:1], 0.6, 0.9, wet_below=-0.06, soak=0.08))),
        ("water", lambda: fx.water(s["water"])),
        ("practical", lambda: fx.practical(s["lamp"], glow=9, spill=0.5)),
        ("steam", lambda: fx.steam((1.25, 0.75, 0.96), 1.5, 0.2, drift=(-0.3, 0.1))),
        ("depth of field", lambda: fx.depth_of_field(s["camera"], front, 0.012, behind=2.5)),
        ("bloom and grade", lambda: fx.bloom_and_grade()),
    ]


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]

    def option(name, default):
        return int(args[args.index(name) + 1]) if name in args else default
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    percent, samples, only = option("--percent", 50), option("--samples", 32), option("--only", None)
    s = courtyard()
    if only in (None, 0):
        start = time.time()
        fx.preview(out / "00_plain.png", percent, samples)
        print(f"STEP  0 plain            {time.time() - start:5.1f} s", flush=True)
    for n, (name, effect) in enumerate(steps(s), 1):
        effect()
        count = lambda: (len(bpy.data.objects), len(bpy.data.materials), len(bpy.data.node_groups), sum(1 for x in bpy.data.lights if x.users))
        once = count()
        effect()
        assert count() == once, f"{name} left something behind when run twice: {once} -> {count()}"
        if only in (None, n):
            start = time.time()
            fx.preview(out / f"{n:02d}_{name.replace(' ', '_')}.png", percent, samples)
            print(f"STEP {n:2d} {name:16s} {time.time() - start:5.1f} s", flush=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "courtyard.blend"))


if __name__ == "__main__":
    main()
