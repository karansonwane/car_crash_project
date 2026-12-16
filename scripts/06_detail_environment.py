"""06 - Detailed environment (river, bridge, terrain, vegetation, far mountains).

Run AFTER 04_add_environment.py, on the opened crash.blend:
    python run.py env-detail
 (ya) blender -b scene/crash.blend --python scripts/06_detail_environment.py

Ye 04 ke coordinates (river Y 10..86, bridge X=40, hills) ko hi follow karta hai aur
sab kuch "Env2" collection mein banata hai. Dobara chalane par purana Env2 hat jaata hai
(idempotent), 04 ke Env_* objects safe rehte hain.

Kya add hota hai:
  * Terrain material: grass/rock slope blend, anti-tiling, bump, aerial haze + hills mein micro-relief
  * Paani: 2-layer flowing waves (frame driver), foam rings pillars ke around
  * Bridge: handrails, lamp posts, edge lines, expansion joints, arch cross-beams, pier caps, footings
  * Vegetation: procedural pine + broadleaf trees (assets missing ho tab bhi), bushes, flowers, reeds
  * Rocks/pebbles (Polyhaven rock_moss_set_02 agar hai, warna procedural)
  * Far mountain ranges (horizon bharne ke liye, distance haze ke saath)
  * Optional volumetric haze (ADD_HAZE)
"""
import bpy
import bmesh
import os
import math
import random
import glob
from mathutils import noise, Vector, Matrix

# ------------------------------------------------------------------ tweakables
SEED = 11
DENSITY = 1.0        # vegetation multiplier (0.5 = halka/fast, 1.5 = ghana)
ADD_HAZE = False     # True = volumetric haze (depth zyada, render slow)
FAR_MOUNTAINS = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
scene = bpy.context.scene
rng = random.Random(SEED)

# 04_add_environment.py ke same coordinates
BRIDGE_X, Y_START, Y_END, BRIDGE_W = 40.0, 5.0, 93.0, 9.0
RIVER_Y0, RIVER_Y1 = 10.0, 86.0
PILLARS_Y = (22.0, 48.0, 74.0)


def log(*a):
    print("[env-detail]", *a)


def deck_z(y):
    t = max(0.0, min(1.0, (y - Y_START) / (Y_END - Y_START)))
    return 0.04 + 2.8 * math.sin(math.pi * t)


def arch_z(y):
    t = max(0.0, min(1.0, (y - Y_START) / (Y_END - Y_START)))
    return 0.20 + 8.5 * math.sin(math.pi * t)


def smoothstep(a, b, x):
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


# ------------------------------------------------------------------ cleanup / collection
def cleanup():
    old = bpy.data.collections.get("Env2")
    if old:
        for o in list(old.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(old)
    for o in list(bpy.data.objects):
        if o.name.startswith("Env2_"):
            bpy.data.objects.remove(o, do_unlink=True)
    for o in bpy.data.objects:
        if o.name.startswith("Env_Hills"):
            for m in list(o.modifiers):
                if m.name.startswith("Env2_"):
                    o.modifiers.remove(m)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)


cleanup()
bpy.context.view_layer.update()
COLL = bpy.data.collections.new("Env2")
scene.collection.children.link(COLL)


def obj_from_bm(name, bm, mats=(), smooth=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    o = bpy.data.objects.new(name, me)
    COLL.objects.link(o)
    return o


def mesh_from_bm(name, bm, mats=(), smooth=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    return me


def to_coll(o):
    for c in list(o.users_collection):
        c.objects.unlink(o)
    COLL.objects.link(o)


def place(name, sources, loc, rot_z=0.0, scale=1.0, tilt=(0.0, 0.0)):
    """sources = [(mesh, matrix), ...]  -> linked duplicates (mesh data shared)."""
    s = scale if isinstance(scale, (tuple, list)) else (scale, scale, scale)
    xform = (Matrix.Translation(loc)
             @ Matrix.Rotation(rot_z, 4, 'Z')
             @ Matrix.Rotation(tilt[0], 4, 'X')
             @ Matrix.Rotation(tilt[1], 4, 'Y')
             @ Matrix.Diagonal((s[0], s[1], s[2], 1.0)))
    for mesh, mat in sources:
        o = bpy.data.objects.new(name, mesh)
        o.matrix_world = xform @ mat
        COLL.objects.link(o)


# ------------------------------------------------------------------ shader node helpers
def get_mat(name):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    nt = m.node_tree
    if nt.animation_data:
        nt.animation_data_clear()
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, b


def setb(b, name, val):
    if name in b.inputs:
        b.inputs[name].default_value = val


def _in(nt, socket, val):
    if hasattr(val, "node"):
        nt.links.new(val, socket)
    else:
        socket.default_value = val


def mixc(nt, fac, a, b, blend='MIX'):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = 'RGBA'
    n.blend_type = blend
    _in(nt, n.inputs[0], fac)
    _in(nt, n.inputs[6], a)
    _in(nt, n.inputs[7], b)
    return n.outputs[2]


def math_(nt, op, a, b=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    _in(nt, n.inputs[0], a)
    if b is not None:
        _in(nt, n.inputs[1], b)
    return n.outputs[0]


def maprange(nt, val, fmin, fmax, tmin=0.0, tmax=1.0):
    n = nt.nodes.new("ShaderNodeMapRange")
    n.clamp = True
    _in(nt, n.inputs["Value"], val)
    n.inputs["From Min"].default_value = fmin
    n.inputs["From Max"].default_value = fmax
    n.inputs["To Min"].default_value = tmin
    n.inputs["To Max"].default_value = tmax
    return n.outputs["Result"]


def ramp(nt, fac, stops, const=False):
    n = nt.nodes.new("ShaderNodeValToRGB")
    cr = n.color_ramp
    cr.elements[0].position, cr.elements[0].color = stops[0]
    cr.elements[1].position, cr.elements[1].color = stops[-1]
    for p, c in stops[1:-1]:
        cr.elements.new(p).color = c
    if const:
        cr.interpolation = 'CONSTANT'
    _in(nt, n.inputs["Fac"], fac)
    return n.outputs["Color"]


def noise_tex(nt, vec, scale, detail=5.0, rough=0.5):
    n = nt.nodes.new("ShaderNodeTexNoise")
    nt.links.new(vec, n.inputs["Vector"])
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    return n


def mapping(nt, vec, scale=(1, 1, 1)):
    m = nt.nodes.new("ShaderNodeMapping")
    nt.links.new(vec, m.inputs["Vector"])
    m.inputs["Scale"].default_value = scale
    return m


def img_node(nt, path, vec, color=True):
    n = nt.nodes.new("ShaderNodeTexImage")
    n.image = bpy.data.images.load(path, check_existing=True)
    if not color:
        n.image.colorspace_settings.name = "Non-Color"
    nt.links.new(vec, n.inputs["Vector"])
    return n


def bump(nt, height, strength, distance, normal=None):
    n = nt.nodes.new("ShaderNodeBump")
    n.inputs["Strength"].default_value = strength
    n.inputs["Distance"].default_value = distance
    nt.links.new(height, n.inputs["Height"])
    if normal is not None:
        nt.links.new(normal, n.inputs["Normal"])
    return n.outputs["Normal"]


def drive(socket_owner, index, expr):
    """Node-socket value ko frame se animate karo (simple driver, Python auto-exec nahi chahiye)."""
    try:
        fc = socket_owner.driver_add("default_value", index)
        fc.driver.type = 'SCRIPTED'
        fc.driver.expression = expr
    except Exception as e:
        log("driver skipped:", e)


# ------------------------------------------------------------------ materials
def terrain_material(name, haze=0.0, tint=(0.52, 0.62, 0.76, 1.0)):
    m, nt, b = get_mat(name)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    pos = geo.outputs["Position"]
    sep_p = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(pos, sep_p.inputs[0])

    diff = glob.glob(os.path.join(ASSETS, "textures", "aerial_grass_rock", "*_Diffuse.*"))
    patch = noise_tex(nt, pos, 0.09, 3.0)
    if diff:
        ta = img_node(nt, diff[0], mapping(nt, pos, (0.23, 0.23, 0.23)).outputs[0])
        tb = img_node(nt, diff[0], mapping(nt, pos, (0.037, 0.037, 0.037)).outputs[0])
        grass = mixc(nt, patch.outputs["Fac"], ta.outputs["Color"], tb.outputs["Color"])
    else:
        gn = noise_tex(nt, pos, 1.6, 8.0)
        grass = ramp(nt, gn.outputs["Fac"], [(0.3, (0.05, 0.13, 0.035, 1)),
                                              (0.55, (0.10, 0.20, 0.05, 1)),
                                              (0.8, (0.17, 0.22, 0.07, 1))])
    var = noise_tex(nt, pos, 0.025, 3.0)
    tintcol = ramp(nt, var.outputs["Fac"], [(0.3, (0.72, 0.82, 0.55, 1)), (0.7, (1.0, 0.96, 0.78, 1))])
    grass = mixc(nt, 0.65, grass, tintcol, 'MULTIPLY')

    rn = noise_tex(nt, pos, 5.0, 12.0, 0.6)
    rock = ramp(nt, rn.outputs["Fac"], [(0.25, (0.10, 0.095, 0.085, 1)),
                                         (0.55, (0.22, 0.20, 0.17, 1)),
                                         (0.8, (0.36, 0.34, 0.30, 1))])

    sep_n = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["True Normal"], sep_n.inputs[0])
    jit = noise_tex(nt, pos, 0.35, 5.0)
    jit_c = math_(nt, 'SUBTRACT', jit.outputs["Fac"], 0.5)
    jit_s = math_(nt, 'MULTIPLY', jit_c, 0.35)
    slope = math_(nt, 'ADD', sep_n.outputs["Z"], jit_s)
    steep = maprange(nt, slope, 0.55, 0.82, 1.0, 0.0)
    alt = maprange(nt, sep_p.outputs["Z"], 6.0, 22.0, 0.0, 0.55)
    rock_fac = math_(nt, 'MAXIMUM', steep, alt)
    col = mixc(nt, rock_fac, grass, rock)

    if haze > 0.0:
        cam = nt.nodes.new("ShaderNodeCameraData")
        hz = maprange(nt, cam.outputs["View Distance"], 250.0, 1200.0, 0.0, haze)
        col = mixc(nt, hz, col, tint)
    nt.links.new(col, b.inputs["Base Color"])

    hn = noise_tex(nt, pos, 14.0, 10.0, 0.6)
    n1 = bump(nt, hn.outputs["Fac"], 0.5, 0.15)
    hn2 = noise_tex(nt, pos, 1.6, 8.0, 0.55)
    n2 = bump(nt, hn2.outputs["Fac"], 0.8, 1.0, n1)
    nt.links.new(n2, b.inputs["Normal"])
    setb(b, "Roughness", 0.92)
    setb(b, "Specular IOR Level", 0.2)
    return m


def water_material():
    m, nt, b = get_mat("Env2_Water")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    pos = geo.outputs["Position"]
    m1 = mapping(nt, pos, (0.55, 1.6, 1.0))      # X ke saath lambe ripples (river X ki taraf behti hai)
    m2 = mapping(nt, pos, (1.9, 4.2, 1.0))
    drive(m1.inputs["Location"], 0, "frame*0.025")
    drive(m2.inputs["Location"], 0, "frame*0.04")
    drive(m2.inputs["Location"], 1, "frame*0.006")
    w1 = noise_tex(nt, m1.outputs[0], 1.8, 8.0, 0.55)
    w2 = noise_tex(nt, m2.outputs[0], 6.5, 4.0, 0.5)
    h = math_(nt, 'ADD', math_(nt, 'MULTIPLY', w1.outputs["Fac"], 0.65),
              math_(nt, 'MULTIPLY', w2.outputs["Fac"], 0.35))
    nt.links.new(bump(nt, h, 0.22, 0.25), b.inputs["Normal"])
    # halka colour variation (gehra/chhichhla paani)
    cvar = noise_tex(nt, pos, 0.05, 2.0)
    col = ramp(nt, cvar.outputs["Fac"], [(0.35, (0.015, 0.10, 0.13, 1)), (0.7, (0.04, 0.20, 0.20, 1))])
    nt.links.new(col, b.inputs["Base Color"])
    setb(b, "Roughness", 0.04)
    setb(b, "IOR", 1.333)
    setb(b, "Transmission Weight", 0.85)
    return m


def foam_material():
    m, nt, b = get_mat("Env2_Foam")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    ln = nt.nodes.new("ShaderNodeVectorMath")
    ln.operation = 'LENGTH'
    nt.links.new(tc.outputs["Object"], ln.inputs[0])
    r = ln.outputs["Value"]
    ring_in = maprange(nt, r, 0.55, 0.9)
    ring_out = math_(nt, 'SUBTRACT', 1.0, maprange(nt, r, 0.9, 1.6))
    nz = noise_tex(nt, tc.outputs["Object"], 5.0, 6.0)
    ragged = maprange(nt, nz.outputs["Fac"], 0.42, 0.62)
    a = math_(nt, 'MULTIPLY', math_(nt, 'MULTIPLY', ring_in, ring_out), ragged)
    a = math_(nt, 'MULTIPLY', a, 0.85)
    nt.links.new(a, b.inputs["Alpha"])
    setb(b, "Base Color", (0.9, 0.95, 0.95, 1.0))
    setb(b, "Roughness", 0.8)
    return m


def bark_material():
    m, nt, b = get_mat("Env2_Bark")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    n = noise_tex(nt, geo.outputs["Position"], 9.0, 10.0, 0.6)
    col = ramp(nt, n.outputs["Fac"], [(0.3, (0.025, 0.017, 0.010, 1)), (0.7, (0.09, 0.06, 0.04, 1))])
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(bump(nt, n.outputs["Fac"], 0.6, 0.05), b.inputs["Normal"])
    setb(b, "Roughness", 0.9)
    return m


def leaf_material(name, stops):
    m, nt, b = get_mat(name)
    oi = nt.nodes.new("ShaderNodeObjectInfo")      # har instance ka apna random shade
    base = ramp(nt, oi.outputs["Random"], stops)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n = noise_tex(nt, tc.outputs["Object"], 2.5, 6.0)
    dark = mixc(nt, 0.45, base, (0.01, 0.03, 0.01, 1.0), 'MULTIPLY')
    col = mixc(nt, n.outputs["Fac"], base, dark)
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(bump(nt, n.outputs["Fac"], 0.35, 0.05), b.inputs["Normal"])
    setb(b, "Roughness", 0.6)
    return m


def flower_material():
    m, nt, b = get_mat("Env2_Flower")
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    col = ramp(nt, oi.outputs["Random"], [(0.0, (0.9, 0.78, 0.08, 1)), (0.25, (0.85, 0.85, 0.82, 1)),
                                           (0.5, (0.45, 0.25, 0.65, 1)), (0.75, (0.85, 0.20, 0.12, 1))],
               const=True)
    nt.links.new(col, b.inputs["Base Color"])
    setb(b, "Roughness", 0.5)
    return m


def reed_material():
    m, nt, b = get_mat("Env2_Reed")
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    col = ramp(nt, oi.outputs["Random"], [(0.0, (0.10, 0.20, 0.04, 1)), (1.0, (0.28, 0.27, 0.08, 1))])
    nt.links.new(col, b.inputs["Base Color"])
    setb(b, "Roughness", 0.55)
    return m


def simple_mat(name, color, metallic=0.0, rough=0.5, emit=None):
    m, nt, b = get_mat(name)
    setb(b, "Base Color", color)
    setb(b, "Metallic", metallic)
    setb(b, "Roughness", rough)
    if emit:
        setb(b, "Emission Color", emit[0])
        setb(b, "Emission Strength", emit[1])
    return m


def existing_or(name, fallback):
    return bpy.data.materials.get(name) or fallback


# ------------------------------------------------------------------ geometry helpers
def add_boxes(name, boxes, mat, rot=True):
    """boxes = [(center(x,y,z), size(x,y,z), rot_z)] -> ek joined mesh."""
    bm = bmesh.new()
    for c, s, rz in boxes:
        bmesh.ops.create_cube(bm, size=1.0, matrix=(Matrix.Translation(c) @ Matrix.Rotation(rz, 4, 'Z')
                                                    @ Matrix.Diagonal((s[0], s[1], s[2], 1.0))))
    return obj_from_bm(name, bm, [mat], smooth=False)


def curved_strip(name, x_center, width, z_func, top, bottom, segments, mat, y0=Y_START, y1=Y_END):
    bm = bmesh.new()
    hx = width * 0.5
    rings = []
    for i in range(segments + 1):
        y = y0 + (y1 - y0) * (i / segments)
        z = z_func(y)
        rings.append((bm.verts.new((x_center - hx, y, z + bottom)), bm.verts.new((x_center + hx, y, z + bottom)),
                      bm.verts.new((x_center + hx, y, z + top)), bm.verts.new((x_center - hx, y, z + top))))
    for i in range(segments):
        a, c = rings[i], rings[i + 1]
        bm.faces.new((a[0], a[1], c[1], c[0]))
        bm.faces.new((a[3], c[3], c[2], a[2]))
        bm.faces.new((a[0], c[0], c[3], a[3]))
        bm.faces.new((a[1], a[2], c[2], c[1]))
    bm.faces.new((rings[0][0], rings[0][3], rings[0][2], rings[0][1]))
    bm.faces.new((rings[-1][0], rings[-1][1], rings[-1][2], rings[-1][3]))
    return obj_from_bm(name, bm, [mat], smooth=False)


def grid_terrain(name, cx, cy, cz, lx, ly, nx, ny, height_fn, mat):
    bm = bmesh.new()
    verts = []
    for j in range(ny + 1):
        row = []
        for i in range(nx + 1):
            lxp = (i / nx - 0.5) * lx
            lyp = (j / ny - 0.5) * ly
            row.append(bm.verts.new((lxp, lyp, height_fn(cx + lxp, cy + lyp, lxp, lyp))))
        verts.append(row)
    for j in range(ny):
        for i in range(nx):
            bm.faces.new((verts[j][i], verts[j][i + 1], verts[j + 1][i + 1], verts[j + 1][i]))
    o = obj_from_bm(name, bm, [mat])
    o.location = (cx, cy, cz)
    return o


# ------------------------------------------------------------------ 1. terrain upgrade
def upgrade_terrain():
    terr = terrain_material("Env2_Terrain", haze=0.25)
    # micro-relief (render-time subdivision + displace) sirf hills par
    tex = bpy.data.textures.get("Env2_RockDisp") or bpy.data.textures.new("Env2_RockDisp", type='CLOUDS')
    tex.noise_scale = 1.3
    tex.noise_depth = 4
    n = 0
    for o in bpy.data.objects:
        if o.type != 'MESH':
            continue
        if o.name.startswith("Env_Hills") or o.name.startswith("Env_River_Bank"):
            o.data.materials.clear()
            o.data.materials.append(terr)
            n += 1
        if o.name.startswith("Env_Hills"):
            sub = o.modifiers.new("Env2_Subsurf", 'SUBSURF')
            sub.subdivision_type = 'SIMPLE'
            sub.levels = 0
            sub.render_levels = 2
            dis = o.modifiers.new("Env2_Displace", 'DISPLACE')
            dis.texture = tex
            dis.texture_coords = 'GLOBAL'
            dis.strength = 0.9
            dis.mid_level = 0.45
    log("terrain material applied to", n, "objects")


# ------------------------------------------------------------------ 2. river water + foam + river bed detail
def upgrade_water():
    wm = water_material()
    w = bpy.data.objects.get("Env_River_Water")
    if w:
        w.data.materials.clear()
        w.data.materials.append(wm)
    else:
        log("Env_River_Water nahi mila (pehle 04 chalao)")


# ------------------------------------------------------------------ 3. bridge details
def detail_bridge():
    concrete = existing_or("Env_Bridge_Concrete", simple_mat("Env2_Concrete", (0.34, 0.34, 0.35, 1), 0, 0.78))
    dark = simple_mat("Env2_DarkSteel", (0.03, 0.03, 0.035, 1), 0.8, 0.4)
    asphalt_dark = simple_mat("Env2_Joint", (0.015, 0.015, 0.017, 1), 0, 0.9)
    paint = simple_mat("Env2_EdgePaint", (0.85, 0.85, 0.82, 1), 0, 0.55)
    lamp_emit = simple_mat("Env2_LampGlow", (1.0, 0.9, 0.7, 1), 0, 0.3, emit=((1.0, 0.85, 0.6, 1), 12.0))
    steel = existing_or("Env_Bridge_Steel", simple_mat("Env2_Steel", (0.65, 0.12, 0.10, 1), 0.7, 0.35))
    foam = foam_material()

    xl, xr = BRIDGE_X - BRIDGE_W * 0.5, BRIDGE_X + BRIDGE_W * 0.5

    # handrail + posts (concrete wall ke upar)
    for side, x in (("L", xl), ("R", xr)):
        curved_strip(f"Env2_Bridge_Handrail_{side}", x, 0.12, deck_z, 1.02, 0.92, 72, dark)
    posts = []
    y = Y_START + 1.0
    while y < Y_END - 0.9:
        for x in (xl, xr):
            posts.append(((x, y, deck_z(y) + 0.93), (0.10, 0.10, 0.18), 0.0))
        y += 2.2
    add_boxes("Env2_Bridge_RailPosts", posts, dark)

    # road edge lines + expansion joints
    for side, x in (("L", BRIDGE_X - 3.75), ("R", BRIDGE_X + 3.75)):
        curved_strip(f"Env2_Bridge_EdgeLine_{side}", x, 0.14, deck_z, 0.052, 0.032, 72, paint)
    joints = []
    for jy in (Y_START + 0.8, 27.0, 48.0, 69.0, Y_END - 0.8):
        joints.append(((BRIDGE_X, jy, deck_z(jy) + 0.036), (BRIDGE_W - 0.8, 0.12, 0.012), 0.0))
    add_boxes("Env2_Bridge_Joints", joints, asphalt_dark)

    # lamp posts (rail ke upar, alternate sides)
    poles, arms, heads = [], [], []
    k = 0
    y = Y_START + 6.0
    while y < Y_END - 5.0:
        x = xl if k % 2 == 0 else xr
        dz = deck_z(y)
        inward = 1.0 if x == xl else -1.0
        poles.append(((x, y, dz + 3.2), (0.12, 0.12, 4.6), 0.0))
        arms.append(((x + inward * 0.8, y, dz + 5.45), (1.7, 0.10, 0.10), 0.0))
        heads.append(((x + inward * 1.55, y, dz + 5.35), (0.55, 0.22, 0.12), 0.0))
        y += 11.0
        k += 1
    add_boxes("Env2_Bridge_LampPoles", poles + arms, dark)
    add_boxes("Env2_Bridge_LampHeads", heads, lamp_emit)

    # arch cross-beams (sirf wahan jahan gaadi ke upar jagah ho)
    beams = []
    for i in range(1, 32):
        by = Y_START + (Y_END - Y_START) * (i / 32.0)
        if arch_z(by) - deck_z(by) >= 5.2 and i % 2 == 0:
            beams.append(((BRIDGE_X, by, arch_z(by) + 0.0), (BRIDGE_W, 0.28, 0.30), 0.0))
    add_boxes("Env2_Bridge_ArchBeams", beams, steel)

    # pier cap beams + footings + foam rings
    caps, foots = [], []
    for py in PILLARS_Y:
        dz = deck_z(py)
        caps.append(((BRIDGE_X, py, dz - 0.62), (BRIDGE_W - 1.2, 1.6, 0.55), 0.0))
        for sx in (BRIDGE_X - 3.2, BRIDGE_X + 3.2):
            foots.append(((sx, py, -0.42), (2.3, 2.7, 0.55), 0.0))
            bm = bmesh.new()
            bmesh.ops.create_circle(bm, cap_ends=True, cap_tris=False, segments=32, radius=1.6)
            f = obj_from_bm(f"Env2_Foam_{py:.0f}_{sx:.0f}", bm, [foam], smooth=False)
            f.location = (sx, py, -0.135)
    add_boxes("Env2_Bridge_PierCaps", caps, concrete)
    add_boxes("Env2_Bridge_PierFootings", foots, concrete)
    log("bridge detail done")


# ------------------------------------------------------------------ 4. procedural vegetation sources
def load_gltf_sources(rel, recenter=False):
    path = os.path.join(ASSETS, "models", rel)
    if not os.path.exists(path):
        return []
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except Exception as e:
        log("gltf import fail", rel, e)
        return []
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    out = []
    for o in new:
        if o.type == 'MESH':
            mat = o.matrix_world.copy()
            if recenter:
                mat.translation = Vector((0.0, 0.0, 0.0))
            out.append((o.data, mat))
    for o in new:
        bpy.data.objects.remove(o, do_unlink=True)
    return out


def make_pine(seed, bark, leaf):
    r = random.Random(seed)
    bm = bmesh.new()
    H = r.uniform(7.5, 10.5)
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=8, radius1=0.24, radius2=0.10,
                          depth=H * 0.45, matrix=Matrix.Translation((0, 0, H * 0.225)))
    lv = []
    layers = r.randint(5, 7)
    for i in range(layers):
        t = i / (layers - 1)
        z = H * 0.22 + t * H * 0.72
        rad = (1.0 - t * 0.85) * r.uniform(1.7, 2.2)
        depth = rad * 1.25
        res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=12, radius1=rad, radius2=0.04,
                                    depth=depth, matrix=Matrix.Translation((0, 0, z + depth * 0.5)))
        lv += res["verts"]
    for v in lv:
        p = v.co * 1.7
        v.co += Vector((noise.noise(p + Vector((seed, 0, 0))), noise.noise(p + Vector((0, seed, 3))),
                        noise.noise(p + Vector((5, 3, seed))))) * 0.28
    for f in {f for v in lv for f in v.link_faces}:
        f.material_index = 1
    return mesh_from_bm(f"Env2_PineMesh_{seed}", bm, [bark, leaf])


def make_broadleaf(seed, bark, leaf):
    r = random.Random(seed)
    bm = bmesh.new()
    Ht = r.uniform(3.0, 4.2)
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=8, radius1=0.30, radius2=0.14,
                          depth=Ht, matrix=Matrix.Translation((0, 0, Ht * 0.5)))
    lv = []
    for _ in range(r.randint(5, 7)):
        c = Vector((r.uniform(-1.3, 1.3), r.uniform(-1.3, 1.3), Ht + r.uniform(0.2, 2.3)))
        rad = r.uniform(1.4, 2.1)
        res = bmesh.ops.create_icosphere(bm, subdivisions=3, radius=rad, matrix=Matrix.Translation(c))
        for v in res["verts"]:
            d = v.co - c
            v.co = c + d * (1.0 + 0.24 * noise.noise(v.co * 1.3 + Vector((seed, 0, 0))))
        lv += res["verts"]
    for f in {f for v in lv for f in v.link_faces}:
        f.material_index = 1
    return mesh_from_bm(f"Env2_BroadMesh_{seed}", bm, [bark, leaf])


def make_bush(seed, leaf):
    r = random.Random(seed)
    bm = bmesh.new()
    for _ in range(r.randint(3, 5)):
        c = Vector((r.uniform(-0.5, 0.5), r.uniform(-0.5, 0.5), r.uniform(0.25, 0.6)))
        rad = r.uniform(0.45, 0.8)
        res = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=rad, matrix=Matrix.Translation(c))
        for v in res["verts"]:
            d = v.co - c
            v.co = c + d * (1.0 + 0.3 * noise.noise(v.co * 2.0 + Vector((seed, 1, 2))))
    return mesh_from_bm(f"Env2_BushMesh_{seed}", bm, [leaf])


def make_flower_patch(seed, flower, stem):
    r = random.Random(seed)
    bm = bmesh.new()
    for _ in range(18):
        x, y = r.uniform(-0.6, 0.6), r.uniform(-0.6, 0.6)
        h = r.uniform(0.25, 0.5)
        res = bmesh.ops.create_cone(bm, cap_ends=False, segments=4, radius1=0.012, radius2=0.006, depth=h,
                                    matrix=Matrix.Translation((x, y, h * 0.5)))
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = 1
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r.uniform(0.04, 0.065),
                                   matrix=Matrix.Translation((x, y, h)))
    return mesh_from_bm(f"Env2_FlowerMesh_{seed}", bm, [flower, stem], smooth=False)


def make_reed_patch(seed, mat):
    r = random.Random(seed)
    bm = bmesh.new()
    for _ in range(46):
        x, y = r.uniform(-0.55, 0.55), r.uniform(-0.55, 0.55)
        h = r.uniform(0.9, 1.7)
        lean = Vector((r.uniform(-1, 1), r.uniform(-1, 1), 0)).normalized() * r.uniform(0.1, 0.45)
        w = 0.035
        rows = []
        for k in range(5):
            t = k / 4.0
            c = Vector((x, y, t * h)) + lean * (t * t)
            ww = w * (1.0 - t * 0.9)
            rows.append((bm.verts.new(c + Vector((-ww, 0, 0))), bm.verts.new(c + Vector((ww, 0, 0)))))
        for k in range(4):
            bm.faces.new((rows[k][0], rows[k][1], rows[k + 1][1], rows[k + 1][0]))
    return mesh_from_bm(f"Env2_ReedMesh_{seed}", bm, [mat], smooth=False)


def make_rock(seed, mat):
    r = random.Random(seed)
    bm = bmesh.new()
    res = bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
    sx, sy, sz = r.uniform(0.8, 1.4), r.uniform(0.8, 1.4), r.uniform(0.5, 0.9)
    for v in res["verts"]:
        p = v.co.copy()
        k = 1.0 + 0.35 * noise.noise(p * 1.4 + Vector((seed, 0, 0))) + 0.12 * noise.noise(p * 4.0 + Vector((0, seed, 0)))
        v.co = Vector((p.x * sx * k, p.y * sy * k, p.z * sz * k))
    return mesh_from_bm(f"Env2_RockMesh_{seed}", bm, [mat])


# ------------------------------------------------------------------ 5. scatter
def in_bridge_zone(x, pad=0.0):
    return (BRIDGE_X - 8.0 - pad) <= x <= (BRIDGE_X + 8.0 + pad)


def hill_points(hill, count, zmin_frac, zmax_frac, grove_scale=0.05):
    vs = hill.data.vertices
    mw = hill.matrix_world
    pts = [mw @ v.co for v in vs]
    zs = [p.z for p in pts]
    zlo, zhi = min(zs), max(zs)
    out, tries = [], 0
    while len(out) < count and tries < count * 40:
        tries += 1
        p = pts[rng.randrange(len(pts))]
        f = (p.z - zlo) / max(0.001, (zhi - zlo))
        if not (zmin_frac <= f <= zmax_frac):
            continue
        if noise.fractal(Vector((p.x * grove_scale, p.y * grove_scale, 3.3)), 0.8, 2.0, 3) < -0.08:
            continue
        out.append(p)
    return out


def scatter_all():
    bark = bark_material()
    pine_leaf = leaf_material("Env2_PineLeaf", [(0.0, (0.02, 0.07, 0.04, 1)), (1.0, (0.05, 0.14, 0.07, 1))])
    broad_leaf = leaf_material("Env2_BroadLeaf", [(0.0, (0.07, 0.18, 0.04, 1)), (1.0, (0.20, 0.28, 0.06, 1))])
    bush_leaf = leaf_material("Env2_BushLeaf", [(0.0, (0.05, 0.14, 0.04, 1)), (1.0, (0.16, 0.24, 0.05, 1))])
    flower, stem, reed, rock_mat = flower_material(), simple_mat("Env2_Stem", (0.05, 0.15, 0.04, 1), 0, 0.6), \
        reed_material(), simple_mat("Env2_RockProc", (0.2, 0.19, 0.17, 1), 0, 0.85)

    ident = Matrix.Identity(4)
    pines = [[(make_pine(s, bark, pine_leaf), ident)] for s in (1, 2, 3, 4)]
    broads = [[(make_broadleaf(s, bark, broad_leaf), ident)] for s in (11, 12, 13, 14)]
    bushes = [[(make_bush(s, bush_leaf), ident)] for s in (21, 22, 23)]
    flowers = [[(make_flower_patch(s, flower, stem), ident)] for s in (31, 32, 33)]
    reeds = [[(make_reed_patch(s, reed), ident)] for s in (41, 42, 43)]

    asset_rocks = load_gltf_sources(os.path.join("rock_moss_set_02", "rock_moss_set_02_2k.gltf"), recenter=True)
    rocks = [[r] for r in asset_rocks] or [[(make_rock(s, rock_mat), ident)] for s in (51, 52, 53, 54)]
    asset_trees = []
    for rel in (os.path.join("tree_small_02", "tree_small_02_2k.gltf"),
                os.path.join("pine_sapling_small", "pine_sapling_small_2k.gltf")):
        got = load_gltf_sources(rel)
        if got:
            asset_trees.append(got)
    trees = pines + broads + asset_trees
    log("tree variants:", len(trees), "| rock variants:", len(rocks), "(assets)" if asset_rocks else "(procedural)")

    D = DENSITY
    n_tree = n_bush = 0

    def xr(lo=-60.0, hi=170.0, pad=0.0):
        while True:
            x = rng.uniform(lo, hi)
            if not in_bridge_zone(x, pad):
                return x

    # banks par trees
    for _ in range(int(30 * D)):
        place("Env2_Tree", rng.choice(trees), (xr(), rng.uniform(5.2, 8.6), -0.35), rng.uniform(0, math.tau),
              rng.uniform(0.85, 1.35))
        n_tree += 1
    for _ in range(int(36 * D)):
        place("Env2_Tree", rng.choice(trees), (xr(), rng.uniform(88.0, 100.0), -0.35), rng.uniform(0, math.tau),
              rng.uniform(1.1, 1.9))
        n_tree += 1
    # hills par groves
    for hill in [o for o in bpy.data.objects if o.name.startswith("Env_Hills")]:
        for p in hill_points(hill, int(110 * D), 0.06, 0.78):
            place("Env2_Tree", rng.choice(trees), (p.x, p.y, p.z - 0.2), rng.uniform(0, math.tau),
                  rng.uniform(1.3, 2.5))
            n_tree += 1
        for p in hill_points(hill, int(90 * D), 0.02, 0.9, 0.09):
            place("Env2_Bush", rng.choice(bushes), (p.x, p.y, p.z - 0.05), rng.uniform(0, math.tau),
                  rng.uniform(0.9, 2.0))
            n_bush += 1
    # bushes + flowers kinaron par
    for _ in range(int(90 * D)):
        y = rng.choice([rng.uniform(5.0, 9.3), rng.uniform(86.8, 95.0)])
        place("Env2_Bush", rng.choice(bushes), (xr(), y, -0.3), rng.uniform(0, math.tau), rng.uniform(0.6, 1.4))
        n_bush += 1
    for _ in range(int(70 * D)):
        y = rng.choice([rng.uniform(4.8, 9.2), rng.uniform(87.0, 94.0)])
        place("Env2_Flowers", rng.choice(flowers), (xr(), y, -0.3), rng.uniform(0, math.tau), rng.uniform(0.9, 1.6))
    # reeds (paani ke kinare)
    for _ in range(int(95 * D)):
        y = rng.choice([rng.uniform(9.85, 10.6), rng.uniform(85.4, 86.15)])
        place("Env2_Reeds", rng.choice(reeds), (xr(-60, 170, 2.0), y, -0.32), rng.uniform(0, math.tau),
              rng.uniform(0.8, 1.5))
    # rocks: kinare, paani ke andar, pebbles
    for _ in range(int(45 * D)):
        y = rng.choice([rng.uniform(10.3, 14.0), rng.uniform(82.0, 85.8)])
        s = rng.uniform(0.35, 1.5)
        place("Env2_RiverRock", rng.choice(rocks), (xr(-60, 170, 3.0), y, -0.42), rng.uniform(0, math.tau), s)
    for _ in range(int(12 * D)):
        place("Env2_MidRock", rng.choice(rocks), (xr(-40, 150, 6.0), rng.uniform(20.0, 76.0), -0.45),
              rng.uniform(0, math.tau), rng.uniform(0.5, 1.1))
    for _ in range(int(90 * D)):
        place("Env2_Pebble", rng.choice(rocks), (xr(), rng.uniform(8.0, 11.2), -0.30), rng.uniform(0, math.tau),
              rng.uniform(0.10, 0.32))
    log("scattered ~", n_tree, "trees,", n_bush, "bush on hills")


# ------------------------------------------------------------------ 6. far mountains
def far_mountains():
    mat = terrain_material("Env2_FarTerrain", haze=0.75)
    specs = [  # name, cx, cy, lx, ly, hmax, seed, base_z, axis
        ("N", 0.0, 500.0, 1500.0, 440.0, 95.0, 3.1, -0.04, "y+"),
        ("E", 500.0, 0.0, 440.0, 1500.0, 70.0, 6.7, -0.05, "x+"),
        ("W", -500.0, 0.0, 440.0, 1500.0, 60.0, 9.3, -0.06, "x-"),
        ("S", 0.0, -500.0, 1500.0, 440.0, 50.0, 12.9, -0.07, "y-"),
    ]
    for tag, cx, cy, lx, ly, hmax, so, bz, axis in specs:
        def hfn(wx, wy, lxp, lyp, cx=cx, cy=cy, lx=lx, ly=ly, hmax=hmax, so=so, axis=axis):
            if axis[0] == "y":
                t = (lyp / ly + 0.5) if axis == "y+" else (0.5 - lyp / ly)
                along = abs(lxp) / (lx * 0.5)
            else:
                t = (lxp / lx + 0.5) if axis == "x+" else (0.5 - lxp / lx)
                along = abs(lyp) / (ly * 0.5)
            mask = smoothstep(0.0, 0.4, t) * (1.0 - 0.7 * smoothstep(0.8, 1.0, t)) * (1.0 - smoothstep(0.85, 1.0, along))
            raw = 1.0 - abs(noise.fractal(Vector((wx * 0.0045, wy * 0.0045, so)), 0.9, 2.0, 5))
            fine = noise.fractal(Vector((wx * 0.02, wy * 0.02, so + 4.0)), 0.8, 2.0, 4) * 0.08
            return max(0.0, raw ** 1.7 + fine) * hmax * mask
        grid_terrain(f"Env2_FarMountains_{tag}", cx, cy, bz, lx, ly, 230, 90, hfn, mat)
    log("far mountains added")


# ------------------------------------------------------------------ 7. optional haze
def add_haze():
    w = scene.world
    if not w or not w.node_tree:
        return
    nt = w.node_tree
    out = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputWorld"), None)
    if not out:
        return
    for n in [n for n in nt.nodes if n.name == "Env2_Haze"]:
        nt.nodes.remove(n)
    v = nt.nodes.new("ShaderNodeVolumeScatter")
    v.name = "Env2_Haze"
    v.inputs["Density"].default_value = 0.0012
    v.inputs["Anisotropy"].default_value = 0.35
    v.inputs["Color"].default_value = (0.75, 0.84, 0.95, 1.0)
    nt.links.new(v.outputs[0], out.inputs["Volume"])
    log("volumetric haze ON")


# ------------------------------------------------------------------ run
def step(name, fn):
    try:
        fn()
    except Exception as e:
        import traceback
        log("STEP FAILED:", name, "->", e)
        traceback.print_exc()


step("terrain", upgrade_terrain)
step("water", upgrade_water)
step("bridge", detail_bridge)
step("vegetation", scatter_all)
if FAR_MOUNTAINS:
    step("far mountains", far_mountains)
if ADD_HAZE:
    step("haze", add_haze)

for cam in bpy.data.cameras:
    cam.clip_end = max(cam.clip_end, 3000.0)

log("objects in Env2:", len(COLL.objects))
bpy.ops.wm.save_mainfile()
