---
name: blender-effects
description: Make a plain or CG-looking Blender scene look real by adding ten effects one at a time (colour variation, softbox light, bump, scatter, roughness, water, practical lights, steam, depth of field, bloom and grade), with a small test render after each. Use when a Blender scene, a still or a video shot built from 3D models looks flat, plastic, too clean or "CG", when someone asks for better lighting, materials or look development in Blender Python, or when a render has to stay cheap on a CPU.
---

# Blender effects

Vague requests ("make it cinematic") give vague scenes. Named effects with numbers give something you can
render, judge and change. This skill has ten of them, in an order that works, as Python functions in
[`scripts/effects.py`](scripts/effects.py).

Tested in Blender 5.3.1 and 4.5.18 LTS (the `bpy` Python module), with Cycles on a CPU. Not tested with EEVEE or on a GPU.

## Method

1. **Build the plain scene first.** Real models or simple shapes, one flat colour each, camera fixed. If the
   shapes and the framing don't read in grey light, no effect will save them.
2. **Render it small** and keep the picture. Every later picture is compared with the one before.
3. **Add one effect.** Never two, or you won't know which one helped.
4. **Render again, look at both pictures, then decide:** keep it, change one number, or take it out. An effect
   that nobody would notice is only render time.
5. **Next effect,** in the order below. Light comes early because bump and roughness can't be judged without it.
   Focus and bloom come last because they hide mistakes.
6. **Final render** at full size only when the last small one looks right.

Skip what the scene has no reason for. No water in the scene means no water effect, and steam needs something
hot. Six fitting effects beat ten forced ones.

```python
import sys; sys.path.append(".claude/skills/blender-effects/scripts")  # or the full path
import bpy, effects as fx

cam = bpy.context.scene.camera
hero = [o for o in bpy.context.scene.objects if o.type == "MESH"]
fx.preview("/tmp/look/00_plain.png")           # half size, 32 samples, denoised
fx.noise_colour(hero, amount=0.12)
fx.preview("/tmp/look/01_noise.png")
fx.softbox(hero, cam)
fx.preview("/tmp/look/02_softbox.png")
```

Calling a function again replaces what it did before, so change a number and call it again. Sizes follow the
size of the object, so the starting values hold for a cup and for a house. Materials need a Principled BSDF,
which every glTF import has. Textures and normal maps that came with a model are kept, except that `roughness`
replaces a roughness map.

To see all ten on one small scene: `blender -b --python .claude/skills/blender-effects/scripts/demo.py -- /tmp/look`

## The ten effects

"Cost" is the extra time in the demo scene on four CPU cores, where the plain picture took about 2 s and the
finished one about 8 s (384 x 288, 32 samples). It grows with how much of the picture the effect fills.

### 1. Colour variation: `fx.noise_colour(things, amount=0.12, patches=2.0)`
- **Use it for** anything repeated or large in one flat colour: bricks, tiles, leaves, planks, walls.
- **How:** a random value per object and per loose part shifts brightness and hue, and soft noise varies it inside.
- **Start:** `amount` 0.05 for new and clean, 0.12 normal, 0.25 weathered.
- **Usual mistake:** so much that it looks like dirt or camouflage. Leave product and logo colours alone.
- **Cost:** almost none.

### 2. Softbox: `fx.softbox(target, camera, strength=1.0, rim=0.35, size=1.2)`
- **Use it for** every scene without daylight or an HDRI of its own.
- **How:** one large warm area light from the camera's upper left, a weaker cool one behind to cut the edge out,
  and a dim surrounding. Power is worked out from distance, so 1.0 is a normal exposure at any scale.
  It changes the scene's world background.
- **Start:** `strength` 1.0, `rim` 0.35. A `size` of 0.4 gives hard shadows, 2 very soft ones.
- **Usual mistake:** leaving the old lights and a bright world on. The shadows fill in and it looks flat again.
- **Cost:** low.

### 3. Bump: `fx.bump(things, strength=0.35, grain=9, depth=0.02)`
- **Use it for** stone, plaster, brick, cast metal, bark, cloth, seen from close or middle distance.
- **How:** fine noise bends the shading, not the shape.
- **Start:** `strength` 0.2 for painted, 0.35 for brick, 0.6 for rough stone. Raise `grain` for finer texture.
- **Usual mistake:** bump on smooth things like glass, car paint and plastic. Outlines also stay smooth, so a big
  silhouette near the camera needs real geometry.
- **Cost:** low.

### 4. Scatter: `fx.scatter(surface, clump, count=3000, size=(0.5, 1.3), flattest=0.5)`
- **Use it for** grass, moss, gravel, leaves, snow lumps, crumbs.
- **How:** Geometry Nodes puts copies of one small object on the surface, each turned, tilted and sized
  differently. Copies share memory, so thousands are fine.
- **Start:** enough that no ground shows between them. `flattest` 0.5 covers what faces up, 0 covers all sides.
- **Usual mistake:** one size and one direction, which reads as a pattern. Next is a clump of 10,000 faces: stay
  under about 200. Put its origin at its base.
- **Cost:** medium. Cheaper: scatter only where the camera looks, and use noise and bump on far ground.

### 5. Roughness variation: `fx.roughness(things, low=0.35, high=0.75, wet_below=None)`
- **Use it for** metal, worn paint, floors, wet stone. This does the most against the plastic look.
- **How:** noise moves the shine between two values. `wet_below` makes everything under a world height glossy,
  for a waterline or a rain-soaked base.
- **Start:** polished metal 0.05 to 0.35, painted 0.3 to 0.6, stone 0.6 to 0.95.
- **Usual mistake:** judging it with nothing to reflect. Shiny metal in an empty dark world is just black.
- **Cost:** almost none.

### 6. Water: `fx.water(obj, colour=(0.05, 0.55, 0.55), clear_depth=None, ripples=0.12, foam=None)`
- **Use it only** when the scene has water. `obj` is a closed box or bowl shape, not a flat sheet.
- **How:** refraction at IOR 1.33, colour that deepens with depth, small ripples, and a thin broken foam line
  where it touches things.
- **Start:** the defaults, then `clear_depth`, the depth you can see into. `foam=0` for a still pond or a glass.
- **Usual mistakes:** gaps or exactly matching faces between water and bank, so let the water reach a little into
  the bank. Water also goes black over a dark bed: make the bed lighter before touching the colour.
- **Cost:** medium, and high when it fills the picture. Cheaper: `foam=0`, or `fx.painted_water(obj)`, a dark
  mirror surface that works whenever nobody has to see the bottom.

### 7. Practical lights: `fx.practical(obj, colour=fx.AMBER, glow=6, spill=1.0)`
- **Use it for** lamps, windows, screens and signs that are visible in the shot.
- **How:** the object glows for the camera, and a hidden point light inside it lights what is around. That is far
  less noisy than letting a small glowing mesh do the lighting.
- **Start:** `spill` 0.3 to 0.5 beside a softbox, 1 or more at night with the softbox near 0.2.
- **Usual mistake:** `glow` so high that the lamp is a white hole with no colour. Give it only the glass part of a
  lamp, since it replaces that object's material.
- **Cost:** low for a few, more with dozens.

### 8. Steam: `fx.steam(base, height, width=None, density=1.0, drift=(0.25, 0), detail=1.0)`
- **Use it only** when something is hot, or for smoke and breath.
- **How:** real volume, thick at the bottom, wider and thinner as it rises, broken up before the top.
- **Start:** `density` 1 for a kettle, 0.3 for a cup of tea. Light from behind shows it best. For video, raise
  `seed` slowly over the frames.
- **Usual mistake:** steam in front of a bright wall, where it can't be seen. Put something dark behind it.
- **Cost:** the highest of the ten. In the demo it took about 2 s of the 8, for one small plume.
  Cheaper: `detail=0.5` saved about half of that, and `fx.steam_card(base, height, camera)`, one flat sheet of
  wisps, saved about four fifths. The sheet gives itself away if the camera moves around it.

### 9. Depth of field: `fx.depth_of_field(camera, focus, blur=0.02, behind=None)`
- **Use it for** close-ups, products, miniatures, and backgrounds that pull the eye away.
- **How:** `focus` is an object or a point. You choose how blurred the background is, as a share of the picture's
  width, and the f-stop is worked out. A fixed f-stop fails because the right one depends on the scene's scale.
- **Start:** `blur` 0.005 normal, 0.02 portrait, 0.05 miniature.
- **Usual mistakes:** strong blur on a wide shot, which turns a real street into a toy. And focusing on an
  object's origin, which can lie at its foot or far away: pass the point you want sharp.
- **Cost:** low, but strong blur needs more samples to be clean.

### 10. Bloom and grade: `fx.bloom_and_grade(bloom=0.6, spread=0.6, amount=1.0)`
- **Use it** last, once.
- **How:** in the compositor. The glow is made from emitted light only, so white walls don't bloom. Shadows then
  shift slightly cool and highlights slightly warm.
- **Start:** the defaults. `bloom=0` if no lamp is in the shot, `amount=0.5` for product colours.
- **Usual mistake:** using it to fix bad light. Go back to step 2 instead.
- **Cost:** almost none.

## Keeping it cheap on a CPU

- Test at half size with 32 samples and denoising. For a final frame try 128 before anything higher.
- Order to cut in: steam, scatter, water. Colour variation, bump, roughness and grade are nearly free, and they
  do most of the work.
- For video, render one frame from the start, the middle and the end before the whole shot.

## Models

Take real models from this library before building stand-ins. From the repo root:

```bash
python3 scripts/catalog.py index      # once
python3 scripts/catalog.py search "copper pot" --commercial --modifiable --top 5
```

These effects change a model, so keep `--modifiable` on. The hosted API and MCP server ([`api/`](../../../api/README.md))
do the same search and hand over the file.

- **Look at the model's page before using it.** A name can match the wrong thing.
- **Keep the licence and the credit line** beside the scene file, and show the credit where viewers see the
  video when the licence asks for it. Effects don't change who made the model.
- **Stay clear of NoAI models.** Their makers don't allow them as input to generative AI, and that includes
  rendering one and feeding the picture to an AI video tool. The API leaves them out. The command above doesn't,
  so check the tags of a Sketchfab model:

```bash
python3 -c "import sqlite3, sys; print(sqlite3.connect('catalog/index.sqlite').execute('SELECT name, tags FROM models WHERE id = ?', sys.argv[1:]).fetchone())" sketchfab-<uid>
```

## Version traps

- **Blender 5.x without a display:** the compositor runs on the GPU by default and ends Blender mid-render
  on a server with no display driver (the last line is about `libEGL`). Set `scene.render.compositor_device = "CPU"`. `bloom_and_grade` does this in background mode.
- **The compositor changed in 5.0:** `scene.node_tree` became `scene.compositing_node_group`, and glare settings
  became inputs. The function handles both. 5.3 warns that this name will go too, in 6.0.
- **Steam in 5.x:** the new default volume method is noisy at low sample counts, so `steam` switches to the older one.

The idea of asking for named effects one by one comes from a prompt sheet by @design.ajax1. The text and
code here were written for this library, and the values are starting points to change by eye.
