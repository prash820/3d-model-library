"""Ten named look-development effects for Blender, one function each.

Tested in Blender 5.3.1 and 4.5.18 LTS with Cycles on a CPU. Run inside Blender:

    import sys; sys.path.append("<skill>/scripts")
    import effects as fx
    fx.softbox(target=hero, camera=cam)
    fx.preview("/tmp/02_softbox.png")

Calling an effect again with new values replaces the old one, so tuning never stacks copies.
Everything an effect adds has a name starting "FX ". Sizes are relative to the object or the
scene, so the starting values work for a thimble and for a street.
"""
import math

import bpy
from mathutils import Vector

AMBER = (1.0, 0.50, 0.16)
V5 = bpy.app.version >= (5, 0, 0)


# --- helpers ---------------------------------------------------------------------------

def bounds(objects):
    """(centre, radius, low corner, high corner) of the objects, in world space."""
    bpy.context.view_layer.update()
    points = [o.matrix_world @ Vector(c) for o in _list(objects) for c in o.bound_box]
    low = Vector(min(p[i] for p in points) for i in range(3))
    high = Vector(max(p[i] for p in points) for i in range(3))
    return (low + high) / 2, (high - low).length / 2, low, high


def _list(x):
    return list(x) if isinstance(x, (list, tuple, set, bpy.types.bpy_prop_collection)) else [x]


def _materials(things):
    """The materials of objects, or materials given directly, each once."""
    found = []
    for t in _list(things):
        for m in [t] if isinstance(t, bpy.types.Material) else [s.material for s in t.material_slots]:
            if m and m not in found:
                found.append(m)
    if not found:
        raise ValueError("no materials: give the object a flat-colour material first")
    return found


def _principled(mat):
    if not V5:
        mat.use_nodes = True
    for n in mat.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    raise ValueError(f"{mat.name} has no Principled BSDF")


def _drop(name):
    """Remove the object an earlier call made."""
    old = bpy.data.objects.get(name)
    if old:
        bpy.data.objects.remove(old, do_unlink=True)


def _link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _insert(mat, socket_name, label, build):
    """Put a node group in front of one Principled input, keeping whatever fed it before.

    build(tree, upstream) wires the group and returns its output socket. An earlier group with
    the same label is taken out first, so the call can be repeated.
    """
    tree, target = mat.node_tree, _principled(mat).inputs[socket_name]
    old = tree.nodes.get(label)
    if old:
        feed = old.inputs[0].links[0].from_socket if old.inputs[0].is_linked else None
        ends = [link.to_socket for link in old.outputs[0].links]
        group = old.node_tree
        tree.nodes.remove(old)
        for end in ends if feed else []:
            tree.links.new(feed, end)
        if not group.users:
            bpy.data.node_groups.remove(group)
    kind = {"RGBA": "NodeSocketColor", "VECTOR": "NodeSocketVector"}.get(target.type, "NodeSocketFloat")
    group = bpy.data.node_groups.new(label, "ShaderNodeTree")
    group.interface.new_socket("In", in_out="INPUT", socket_type=kind)
    group.interface.new_socket("Out", in_out="OUTPUT", socket_type=kind)
    start, end = group.nodes.new("NodeGroupInput"), group.nodes.new("NodeGroupOutput")
    node = tree.nodes.new("ShaderNodeGroup")
    node.node_tree, node.name, node.label = group, label, label
    node.location = _principled(mat).location - Vector((220, 0))
    if target.is_linked:
        tree.links.new(target.links[0].from_socket, node.inputs[0])
    elif kind != "NodeSocketVector":
        node.inputs[0].default_value = target.default_value
    group.links.new(build(group, start.outputs[0], target.is_linked), end.inputs[0])
    tree.links.new(node.outputs[0], target)
    return node


def _node(tree, kind, **inputs):
    n = tree.nodes.new(kind)
    for key, value in inputs.items():
        socket = n.inputs[key.replace("_", " ")]
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, socket)
        else:
            socket.default_value = value
    return n


def _math(tree, op, a, b=0.0, clamp=False):
    n = tree.nodes.new("ShaderNodeMath")
    n.operation, n.use_clamp = op, clamp
    for socket, value in zip(n.inputs, (a, b)):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, socket)
        else:
            socket.default_value = value
    return n.outputs[0]


def _range(tree, value, a, b, c, d, smooth=False):
    n = tree.nodes.new("ShaderNodeMapRange")
    if smooth:
        n.interpolation_type = "SMOOTHSTEP"
    tree.links.new(value, n.inputs[0])
    for socket, v in zip(list(n.inputs)[1:5], (a, b, c, d)):
        socket.default_value = v
    return n.outputs[0]


def _noise(tree, scale, detail=3.0, vector=None):
    """Noise in object space, so it doesn't stretch with the object's box or need UVs."""
    n = _node(tree, "ShaderNodeTexNoise", Scale=scale, Detail=detail)
    tree.links.new(vector or tree.nodes.new("ShaderNodeTexCoord").outputs["Object"], n.inputs["Vector"])
    return n.outputs[0]


def _size(mat):
    """Radius of the smallest object using a material: noise is scaled to it."""
    users = [o for o in bpy.context.scene.objects if o.type == "MESH" and any(s.material == mat for s in o.material_slots)]
    sizes = []
    for o in users:
        scale = max(abs(v) for v in o.scale) or 1
        sizes.append(max(o.dimensions) / scale / 2)
    return min((s for s in sizes if s > 0), default=1.0)


# --- before the effects ----------------------------------------------------------------

def preview(path, percent=50, samples=32, denoise=True):
    """A small, quick Cycles render to compare one step with the last."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    r, c = scene.render, scene.cycles
    before = (r.resolution_percentage, c.samples, c.use_denoising, r.filepath)
    r.resolution_percentage, c.samples, c.use_denoising, r.filepath = percent, samples, denoise, str(path)
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        r.resolution_percentage, c.samples, c.use_denoising, r.filepath = before
    return path


# --- 1. procedural noise -----------------------------------------------------------------

def noise_colour(things, amount=0.12, patches=2.0):
    """Shift each object's (and each loose part's) colour a little, plus soft patches inside it.

    amount: largest change in brightness, 0.05 subtle to 0.3 weathered. patches: blotches across one object.
    """
    def build(tree, colour, _):
        ident = _math(tree, "FRACT", _math(tree, "ADD", tree.nodes.new("ShaderNodeObjectInfo").outputs["Random"],
                                         tree.nodes.new("ShaderNodeNewGeometry").outputs["Random Per Island"]))
        other = _math(tree, "FRACT", _math(tree, "MULTIPLY", ident, 7.31))  # a second random number, for hue
        inside = _range(tree, _noise(tree, patches / size), 0.3, 0.7, -amount / 2, amount / 2)
        value = _math(tree, "ADD", _range(tree, ident, 0, 1, 1 - amount, 1 + amount), inside)
        hue = _range(tree, other, 0, 1, 0.5 - amount / 10, 0.5 + amount / 10)
        return _node(tree, "ShaderNodeHueSaturation", Hue=hue, Value=value, Color=colour).outputs[0]
    for mat in _materials(things):
        size = _size(mat)
        _insert(mat, "Base Color", "FX noise colour", build)


# --- 2. softbox --------------------------------------------------------------------------

def softbox(target, camera, strength=1.0, warmth=(1.0, 0.86, 0.70), rim=0.35, rim_colour=(0.72, 0.84, 1.0), size=1.2, ambient=0.06):
    """One big light from the camera's upper left, a weaker one behind, and a dim surrounding.

    strength: 1 is a normal exposure at any scene size. rim: the back light's share of the key.
    size: softbox width against the target's radius; larger is softer.
    """
    centre, radius, _, _ = bounds(target)
    m = camera.matrix_world.to_3x3()
    right, back = m @ Vector((1, 0, 0)), m @ Vector((0, 0, 1))
    up = Vector((0, 0, 1))
    back = (back - up * back.dot(up)).normalized()  # level, so the angles don't depend on the camera's tilt
    for name, way, share, colour, wide in (("FX key", -right * 0.9 + up * 1.1 + back * 0.7, 1.0, warmth, size),
                                           ("FX rim", right * 0.7 + up * 0.8 - back * 1.1, rim, rim_colour, size * 0.6)):
        if share <= 0:
            _drop(name)
            continue
        _drop(name)
        light = bpy.data.lights.new(name, "AREA")
        light.shape, light.size, light.color = "SQUARE", radius * wide, colour
        distance = radius * 2.6
        light.energy = 14 * distance ** 2 * strength * share  # light falls with distance squared
        obj = _link(bpy.data.objects.new(name, light))
        obj.location = centre + way.normalized() * distance
        obj.rotation_euler = (centre - obj.location).to_track_quat("-Z", "Y").to_euler()
        obj.visible_camera = False
    scene = bpy.context.scene
    scene.world = scene.world or bpy.data.worlds.new("World")
    if not V5:
        scene.world.use_nodes = True
    sky = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs[0].default_value, sky.inputs[1].default_value = (0.75, 0.85, 1.0, 1), ambient


# --- 3. bump -----------------------------------------------------------------------------

def bump(things, strength=0.35, grain=9.0, depth=0.02):
    """Fine relief in the shading only: outlines stay smooth.

    grain: bumps across one object. depth: height against the object's radius.
    """
    def build(tree, normal, had_normal):
        n = _node(tree, "ShaderNodeBump", Strength=strength, Distance=depth * size, Height=_noise(tree, grain / size, 6))
        if had_normal:  # keep a normal map that came with the model
            tree.links.new(normal, n.inputs["Normal"])
        return n.outputs[0]
    for mat in _materials(things):
        size = _size(mat)
        _insert(mat, "Normal", "FX bump", build)


# --- 4. scatter --------------------------------------------------------------------------

def scatter(surface, clump, count=3000, size=(0.5, 1.3), tilt=0.35, flattest=0.5, seed=1):
    """Cover a surface with instances of `clump`, each turned and sized differently.

    count: how many. flattest: 0 covers every side, 0.5 only what faces up, 0.9 only near-level parts.
    `clump` stays hidden; its origin should be at its base.
    """
    old = surface.modifiers.get("FX scatter")
    if old:
        group = old.node_group
        surface.modifiers.remove(old)
        if group and not group.users:
            bpy.data.node_groups.remove(group)
    bpy.context.view_layer.update()
    area = sum(p.area for p in surface.data.polygons) or 1
    g = bpy.data.node_groups.new("FX scatter", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    new, link = g.nodes.new, g.links.new
    start, end, join = new("NodeGroupInput"), new("NodeGroupOutput"), new("GeometryNodeJoinGeometry")
    points, place = new("GeometryNodeDistributePointsOnFaces"), new("GeometryNodeInstanceOnPoints")
    points.inputs["Density"].default_value, points.inputs["Seed"].default_value = count / area, seed
    up = new("ShaderNodeSeparateXYZ")
    link(new("GeometryNodeInputNormal").outputs[0], up.inputs[0])
    link(_math(g, "GREATER_THAN", up.outputs["Z"], flattest if flattest > 0 else -2), points.inputs["Selection"])
    info = new("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value, info.inputs["As Instance"].default_value = clump, True

    def rand(kind, low, high, n):
        r = new("FunctionNodeRandomValue")
        r.data_type = kind
        ins = [i for i in r.inputs if i.enabled]
        ins[0].default_value, ins[1].default_value = low, high
        next(i for i in r.inputs if i.name == "Seed").default_value = seed + n
        return next(o for o in r.outputs if o.enabled)
    link(start.outputs[0], points.inputs["Mesh"])
    link(points.outputs["Points"], place.inputs["Points"])
    link(info.outputs["Geometry"], place.inputs["Instance"])
    link(rand("FLOAT_VECTOR", (-tilt, -tilt, 0), (tilt, tilt, math.tau), 1), place.inputs["Rotation"])
    link(rand("FLOAT", *size, 2), place.inputs["Scale"])
    link(start.outputs[0], join.inputs[0])
    link(place.outputs[0], join.inputs[0])
    link(join.outputs[0], end.inputs[0])
    mod = surface.modifiers.new("FX scatter", "NODES")
    mod.node_group = g
    clump.hide_render = clump.hide_viewport = True
    return mod


# --- 5. roughness ------------------------------------------------------------------------

def roughness(things, low=0.35, high=0.75, patches=3.0, wet_below=None, wet=0.08, soak=0.05):
    """Uneven shine: worn and dusty parts of one surface. Polished 0.05-0.25, painted 0.3-0.6, stone 0.6-0.95.

    wet_below: a world height under which the surface turns glossy, for a waterline or a rain-soaked base.
    soak: how far the damp edge fades, in scene units.
    """
    def build(tree, _, __):
        value = _range(tree, _noise(tree, patches / size, 5), 0.32, 0.68, low, high)
        if wet_below is None:
            return value
        z = tree.nodes.new("ShaderNodeSeparateXYZ")
        tree.links.new(tree.nodes.new("ShaderNodeNewGeometry").outputs["Position"], z.inputs[0])
        ragged = _math(tree, "ADD", z.outputs["Z"], _range(tree, _noise(tree, 4 / size), 0, 1, -soak / 2, soak / 2))
        dry = _range(tree, ragged, wet_below, wet_below + soak, 0, 1, smooth=True)
        return _math(tree, "ADD", _math(tree, "MULTIPLY", value, dry), _math(tree, "MULTIPLY", wet, _math(tree, "SUBTRACT", 1, dry)))
    for mat in _materials(things):
        size = _size(mat)
        _insert(mat, "Roughness", "FX roughness", build)


# --- 6. water ----------------------------------------------------------------------------

def water(obj, colour=(0.05, 0.55, 0.55), clear_depth=None, ripples=0.12, foam=None):
    """Refracting water (IOR 1.33) that turns to `colour` with depth, with foam against what it touches.

    obj: a closed mesh whose sides and bottom reach into the banks. clear_depth: how deep you can see,
    default the whole depth. foam: width of the foam line in scene units; 0 for none.
    """
    _, _, low, high = bounds(obj)
    depth = max(high.z - low.z, 1e-4)
    wide = max(high.x - low.x, high.y - low.y)
    clear_depth = clear_depth or depth
    foam = wide * 0.008 if foam is None else foam
    old = bpy.data.materials.get("FX water")
    if old:
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new("FX water")
    p = _principled(mat)
    tree = mat.node_tree
    out = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
    p.inputs["Base Color"].default_value = (1, 1, 1, 1)
    p.inputs["Transmission Weight"].default_value, p.inputs["IOR"].default_value, p.inputs["Roughness"].default_value = 1, 1.33, 0.0
    waves = _noise(tree, 14 / wide, 3)
    ripple = _node(tree, "ShaderNodeBump", Strength=ripples, Distance=wide * 0.03, Height=waves)
    tree.links.new(ripple.outputs[0], p.inputs["Normal"])
    surface = p.outputs[0]
    if foam > 0:
        near = tree.nodes.new("ShaderNodeAmbientOcclusion")  # dark where something else is within `foam`
        near.samples = 8
        near.inputs["Distance"].default_value = foam * 2
        edge = _range(tree, near.outputs["AO"], 0.55, 0.95, 1, 0)
        broken = _math(tree, "MULTIPLY", edge, _range(tree, _noise(tree, 90 / wide, 6), 0.42, 0.56, 0, 1), clamp=True)
        white = _node(tree, "ShaderNodeBsdfDiffuse", Color=(0.85, 0.92, 0.92, 1))
        mix = tree.nodes.new("ShaderNodeMixShader")
        for a, b in ((broken, mix.inputs[0]), (surface, mix.inputs[1]), (white.outputs[0], mix.inputs[2])):
            tree.links.new(a, b)
        surface = mix.outputs[0]
    # Let light through to the bed without caustics, which a CPU can't clean up in reasonable time.
    path, clear = tree.nodes.new("ShaderNodeLightPath"), tree.nodes.new("ShaderNodeBsdfTransparent")
    shadow = tree.nodes.new("ShaderNodeMixShader")
    for a, b in ((path.outputs["Is Shadow Ray"], shadow.inputs[0]), (surface, shadow.inputs[1]), (clear.outputs[0], shadow.inputs[2])):
        tree.links.new(a, b)
    tree.links.new(shadow.outputs[0], out.inputs["Surface"])
    tint = _node(tree, "ShaderNodeVolumeAbsorption", Color=(*colour, 1), Density=0.55 / clear_depth)
    tree.links.new(tint.outputs[0], out.inputs["Volume"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    c = bpy.context.scene.cycles
    c.caustics_reflective = c.caustics_refractive = False
    c.transmission_bounces = max(c.transmission_bounces, 8)
    return mat


def painted_water(obj, colour=(0.02, 0.08, 0.08), roughness=0.03):
    """The cheap stand-in: a dark, mirror-smooth surface. Fine when nobody needs to see the bottom."""
    mat = bpy.data.materials.get("FX painted water") or bpy.data.materials.new("FX painted water")
    p = _principled(mat)
    p.inputs["Base Color"].default_value, p.inputs["Roughness"].default_value = (*colour, 1), roughness
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return mat


# --- 7. practical lights -----------------------------------------------------------------

def practical(obj, colour=AMBER, glow=6.0, spill=1.0, reach=None):
    """Make a lamp, window or screen in the scene glow, and light what's around it.

    glow: how bright it looks to the camera. spill: how much it lights nearby things; 1 matches the softbox's
    level at `reach` (default four times its own size).
    """
    centre, radius, _, _ = bounds(obj)
    reach = reach or radius * 4
    mat = bpy.data.materials.get(f"FX glow {obj.name}") or bpy.data.materials.new(f"FX glow {obj.name}")
    p = _principled(mat)
    p.inputs["Base Color"].default_value = (0, 0, 0, 1)
    p.inputs["Emission Color"].default_value, p.inputs["Emission Strength"].default_value = (*colour, 1), glow
    mat.cycles.emission_sampling = "NONE"  # the point light below does the lighting, with far less noise
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj.visible_shadow = False  # the light sits inside it
    name = f"FX spill {obj.name}"
    _drop(name)
    light = bpy.data.lights.new(name, "POINT")
    light.color, light.energy, light.shadow_soft_size = colour, 40 * reach ** 2 * spill, radius * 0.6
    lamp = _link(bpy.data.objects.new(name, light))
    lamp.location = centre
    lamp.visible_camera = False
    return lamp


# --- 8. steam ----------------------------------------------------------------------------

def steam(base, height, width=None, density=1.0, drift=(0.25, 0.0), detail=1.0, seed=0.0):
    """A plume of real volume: thick at `base`, wider and thinner as it rises, leaning by `drift` (x, y of its height).

    density: 1 is thick at the base. detail: 1 fine, 0.5 roughly half the cost. Change `seed` over time to animate.
    """
    base = Vector(base)
    width = width or height * 0.12
    _drop("FX steam")
    half = Vector((width * 2.6 + abs(drift[0]) * height, width * 2.6 + abs(drift[1]) * height, height / 2))
    bpy.ops.mesh.primitive_cube_add(size=2, location=base + Vector((0, 0, height * 0.505)))  # clear of the floor, or the two surfaces fight
    box = bpy.context.object
    box.name, box.scale = "FX steam", half
    old = bpy.data.materials.get("FX steam")
    if old:
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new("FX steam")
    if not V5:
        mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    where = _node(tree, "ShaderNodeVectorMath")
    where.operation = "SUBTRACT"
    tree.links.new(tree.nodes.new("ShaderNodeNewGeometry").outputs["Position"], where.inputs[0])
    where.inputs[1].default_value = base
    xyz = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(where.outputs[0], xyz.inputs[0])
    t = _math(tree, "DIVIDE", xyz.outputs["Z"], height, clamp=True)  # 0 at the base, 1 at the top
    bend = _math(tree, "POWER", t, 1.6)
    curls = tree.nodes.new("ShaderNodeTexNoise")
    curls.noise_dimensions = "4D"
    curls.inputs["Scale"].default_value, curls.inputs["Detail"].default_value, curls.inputs["W"].default_value = 0.55 / width, 4, seed
    tree.links.new(where.outputs[0], curls.inputs["Vector"])
    axis = []
    for i, name in enumerate("XY"):
        axis.append(_math(tree, "SUBTRACT", xyz.outputs[name], _math(tree, "MULTIPLY", bend, drift[i] * height)))
    away = _math(tree, "SQRT", _math(tree, "ADD", _math(tree, "MULTIPLY", axis[0], axis[0]), _math(tree, "MULTIPLY", axis[1], axis[1])))
    radius = _math(tree, "ADD", width * 0.5, _math(tree, "MULTIPLY", t, width * 1.6))
    inside = _math(tree, "SUBTRACT", 1, _math(tree, "DIVIDE", away, radius))
    billow = _math(tree, "ADD", inside, _range(tree, curls.outputs[0], 0.3, 0.7, -0.6, 0.45))
    billow = _math(tree, "SUBTRACT", billow, _math(tree, "MULTIPLY", _math(tree, "POWER", t, 3), 1.2))  # break up before the top
    body = _range(tree, billow, 0.0, 0.45, 0, 1, smooth=True)
    fade = _math(tree, "MULTIPLY", _math(tree, "POWER", _math(tree, "SUBTRACT", 1, t), 1.7), _range(tree, t, 0, 0.02, 0, 1))
    amount = _math(tree, "MULTIPLY", _math(tree, "MULTIPLY", body, fade), density * 7 / width)
    vol = _node(tree, "ShaderNodeVolumePrincipled", Color=(0.96, 0.97, 1, 1), Density=amount, Anisotropy=0.3)
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(vol.outputs[0], out.inputs["Volume"])
    box.data.materials.append(mat)
    c = bpy.context.scene.cycles
    if hasattr(c, "volume_biased"):
        c.volume_biased = True  # stepping, as before 5.0: much less noise at low sample counts
    c.volume_step_rate = 1 / max(detail, 0.1)
    c.volume_max_steps = 256
    c.volume_bounces = max(c.volume_bounces, 2)
    return box


def steam_card(base, height, camera, width=None, density=0.8, seed=0.0):
    """The cheap stand-in: one flat sheet of see-through wisps turned to the camera.

    It throws no soft shadow and gives itself away if the camera circles it or passes through.
    """
    base = Vector(base)
    width = width or height * 0.45
    _drop("FX steam")
    bpy.ops.mesh.primitive_plane_add(size=2, location=base + Vector((0, 0, height / 2)))
    card = bpy.context.object
    card.name, card.scale = "FX steam", (width / 2, height / 2, 1)
    away = camera.matrix_world.translation - card.location
    card.rotation_euler = (math.pi / 2, 0, math.atan2(away.x, -away.y))
    mat = bpy.data.materials.get("FX steam card")
    if mat:
        bpy.data.materials.remove(mat)
    mat = bpy.data.materials.new("FX steam card")
    p, tree = _principled(mat), mat.node_tree
    p.inputs["Base Color"].default_value, p.inputs["Roughness"].default_value = (0.9, 0.93, 1.0, 1), 1.0
    here = tree.nodes.new("ShaderNodeTexCoord").outputs["Object"]  # -1 to 1 across the card
    stretch = _node(tree, "ShaderNodeMapping", Scale=(1.0, height / width * 0.6, 1.0), Location=(seed * 7.3, seed * 3.1, 0))
    tree.links.new(here, stretch.inputs["Vector"])
    ball = tree.nodes.new("ShaderNodeTexGradient")
    ball.gradient_type = "SPHERICAL"
    tree.links.new(here, ball.inputs[0])
    wisps = _range(tree, _noise(tree, 2.2, 4, stretch.outputs[0]), 0.4, 0.65, 0, 1)
    tree.links.new(_math(tree, "MULTIPLY", _math(tree, "MULTIPLY", wisps, ball.outputs[1]), density * 1.5, clamp=True), p.inputs["Alpha"])
    card.data.materials.append(mat)
    card.visible_shadow = False
    return card


# --- 9. depth of field -------------------------------------------------------------------

def depth_of_field(camera, focus, blur=0.02, behind=None):
    """Focus on a point or an object, and blur what is `behind` it by a set share of the picture's width.

    blur: 0.005 is a normal photo, 0.02 a portrait, 0.05 a macro shot of a miniature. behind: distance past the
    focus where that blur is reached, default the focus distance. The f-stop is worked out, because the right
    number depends on how big the scene is: f/2.8 blurs nothing in a ten-metre model.
    """
    spot = Vector(focus) if not isinstance(focus, bpy.types.Object) else focus.matrix_world.translation
    view = camera.matrix_world.inverted() @ spot
    distance = -view.z
    if distance <= 0:
        raise ValueError("the focus is behind the camera")
    behind = behind or distance
    cam = camera.data
    lens, sensor = cam.lens / 1000, cam.sensor_width / 1000
    units = bpy.context.scene.unit_settings.scale_length or 1
    s, far = distance * units, (distance + behind) * units
    aperture = blur * sensor * far * (s - lens) / (behind * units * lens)
    cam.dof.use_dof, cam.dof.focus_object, cam.dof.focus_distance = True, None, distance
    cam.dof.aperture_fstop = max(lens / aperture, 0.001)
    cam.dof.aperture_blades = 0
    return cam.dof.aperture_fstop


# --- 10. bloom and grade ----------------------------------------------------------------

def bloom_and_grade(bloom=0.6, spread=0.6, shadows=(0.90, 1.01, 1.06), highlights=(1.07, 1.0, 0.90), amount=1.0):
    """Glow around the lamps only, then shadows one way and highlights the other.

    The glow is made from the light that surfaces emit, so white walls and reflections never bloom.
    shadows, highlights: colour multipliers near 1; more than about 0.12 away looks like a filter.
    """
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    layer.use_pass_emit = True
    if V5:
        old = scene.compositing_node_group
        tree = bpy.data.node_groups.new("FX grade", "CompositorNodeTree")
        tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        scene.compositing_node_group = tree
        if old and old.name.startswith("FX grade"):
            bpy.data.node_groups.remove(old)
        out = tree.nodes.new("NodeGroupOutput")
    else:
        scene.use_nodes = True
        tree = scene.node_tree
        tree.nodes.clear()
        out = tree.nodes.new("CompositorNodeComposite")
    scene.render.use_compositing = True
    if hasattr(scene.render, "compositor_device") and bpy.app.background:
        scene.render.compositor_device = "CPU"  # the default, GPU, kills Blender 5.3 on a server with no display driver
    link = tree.links.new
    layers = tree.nodes.new("CompositorNodeRLayers")
    emit = next(o for o in layers.outputs if o.name in ("Emission", "Emit"))
    glare = tree.nodes.new("CompositorNodeGlare")
    if V5:
        glare.inputs["Type"].default_value, glare.inputs["Quality"].default_value = "Bloom", "High"
    else:
        glare.glare_type, glare.quality = "BLOOM", "HIGH"
    glare.inputs["Threshold"].default_value, glare.inputs["Size"].default_value = 0.0, spread
    glare.inputs["Strength"].default_value = 1
    link(emit, glare.inputs["Image"])

    def mix(blend, factor, a, b):
        n = tree.nodes.new("ShaderNodeMix") if V5 else tree.nodes.new("CompositorNodeMixRGB")
        if V5:
            n.data_type, n.blend_type = "RGBA", blend
            ins, result = [i for i in n.inputs if i.enabled], next(o for o in n.outputs if o.enabled)
        else:
            n.blend_type = blend
            ins, result = list(n.inputs), n.outputs[0]
        for socket, value in zip(ins, (factor, a, b)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, socket)
            else:
                socket.default_value = value
        return result
    image = mix("ADD", bloom, layers.outputs["Image"], glare.outputs["Glare"])
    grey = tree.nodes.new("CompositorNodeRGBToBW")
    link(image, grey.inputs[0])
    # Middle grey is 0.18 in linear light, so the split sits there and not at 0.5.
    curve = tree.nodes.new("ShaderNodeMath" if V5 else "CompositorNodeMath")
    curve.operation = "DIVIDE"
    link(grey.outputs[0], curve.inputs[0])
    plus = tree.nodes.new("ShaderNodeMath" if V5 else "CompositorNodeMath")
    link(grey.outputs[0], plus.inputs[0])
    plus.inputs[1].default_value = 0.18
    link(plus.outputs[0], curve.inputs[1])
    tint = mix("MIX", curve.outputs[0], (*shadows, 1), (*highlights, 1))
    link(mix("MULTIPLY", amount, image, tint), out.inputs[0])
