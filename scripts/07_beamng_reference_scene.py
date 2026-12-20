"""
07_beamng_reference_scene.py
============================
Reference screenshot (BeamNG-style) wala poora scene, project ki apni gaadi se:

  * neeli SUV  (cars/soft-top-4x4.glb, neeli paint)  - config se koi bhi cars/*.glb chun sakte ho
  * orange crash-test dummy (articulated mannequin) gaadi ke paas zameen par
  * asphalt road: safed edge lines, peeli dashed line, peele painted bars,
    peele/kaale speed-bump strips, gravel shoulder
  * hari rolling hills, pine forest, patte wale trees, ghaas, patthar, lakdi ki fence
  * peeche arch bridge, samundar, saaf neela aasmaan (project ka HDRI)
  * right side par rang-birangi stairs (stands)

Run (project root se):
    python run.py ref-quick         # chhota test render  -> output/preview/beamng_reference_quick.png
    python run.py ref-render        # poori quality still -> output/beamng_reference.png
    python run.py ref-build         # sirf scene/beamng_reference.blend banao
    python run.py ref-open          # Blender mein kholo

(10_beamng_scene.py wali scene alag hai; ye file usse alag naam ke outputs banati hai.)

Settings: config.json mein optional "beamng_scene": {...} block (neeche DEFAULTS dekho).
"""
import bpy
import bmesh
import glob
import json
import os
import math
import random
import sys
from pathlib import Path
from mathutils import Vector, Matrix, Quaternion, noise

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
CARS_DIR = ROOT / "cars"
TAG = "[beamng-scene]"

DEFAULTS = {
    "car_file": "soft-top-4x4.glb",
    "car_length": 4.95,                 # metres (Land-Cruiser size SUV)
    "car_color": [0.015, 0.11, 0.85],   # neela
    "car_yaw_deg": -50.0,               # 0 = seedha camera ki taraf
    "car_pos": [0.9, 0.0],
    "dummy": True,
    "pine_trees": 1100,
    "leafy_trees": 40,
    "grass_tufts": 26000,
    "rocks": 22,
    "seed": 11,
    "sun_azimuth_deg": 40.0,            # sun kis taraf se (X axis se Y ki taraf degrees)
    "sky_strength": 1.5,
    "exposure": 0.0,                    # +ve = zyada bright
    "cam_loc": [-0.8, -7.2, 1.7],
    "cam_target": [0.9, 0.6, 0.85],
    "cam_lens": 28.0,
    "render": {"width": 1920, "height": 1080, "samples": 128},
}


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    p = ROOT / "config.json"
    if p.exists():
        try:
            user = json.loads(p.read_text(encoding="utf-8")).get("beamng_scene", {})
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception as e:  # noqa
            print(TAG, "config.json padhne mein dikkat:", e)
    return cfg


CFG = load_cfg()
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def log(*a):
    print(TAG, *a, flush=True)


# ------------------------------------------------------------------ small helpers
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def smooth(a, b, x):
    t = clamp((x - a) / (b - a))
    return t * t * (3 - 2 * t)


def setin(node, name, value):
    if name in node.inputs:
        node.inputs[name].default_value = value


def new_mat(name):
    m = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    return m


def mat_basic(name, color, metallic=0.0, rough=0.5, coat=0.0, spec=0.5):
    m = new_mat(name)
    m.diffuse_color = (*color[:3], 1.0)
    b = m.node_tree.nodes.get("Principled BSDF")
    setin(b, "Base Color", (*color[:3], 1.0))
    setin(b, "Metallic", metallic)
    setin(b, "Roughness", rough)
    setin(b, "Coat Weight", coat)
    setin(b, "Coat Roughness", 0.03)
    setin(b, "Specular IOR Level", spec)
    return m


def find_tex(folder, key):
    hits = glob.glob(str(folder / f"*_{key}.*"))
    return hits[0] if hits else None


def link(obj, coll=None):
    (coll or bpy.context.scene.collection).objects.link(obj)
    return obj


def mesh_obj(name, verts, faces, mat=None, smooth_shade=True, coll=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    if smooth_shade:
        for p in me.polygons:
            p.use_smooth = True
    if mat:
        me.materials.append(mat)
    return link(bpy.data.objects.new(name, me), coll)


def bm_to_mesh(name, bm, mats=()):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    for p in me.polygons:
        p.use_smooth = True
    return me


def box_obj(name, size, loc, mat, rot_z=0.0, coll=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    o = link(bpy.data.objects.new(name, me), coll)
    o.location = loc
    o.rotation_euler.z = rot_z
    return o


def tex_mat(name, tex_id, scale, tint=None, rough_mul=1.0, tint_fac=1.0):
    """PBR material, world-XY (flat) projected - UV ki zaroorat nahi."""
    folder = ASSETS_DIR / "textures" / tex_id
    diff = find_tex(folder, "Diffuse")
    if not diff:
        return None
    m = new_mat(name)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale, scale, scale)
    nt.links.new(tc.outputs["Object"], mp.inputs[0])

    def img(key, color=False):
        p = find_tex(folder, key)
        if not p:
            return None
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(p)
        n.projection = "FLAT"
        if not color:
            n.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mp.outputs[0], n.inputs[0])
        return n

    d = img("Diffuse", True)
    col = d.outputs[0]
    if tint:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = tint_fac
        mix.inputs[7].default_value = (*tint[:3], 1.0)
        nt.links.new(col, mix.inputs[6])
        col = mix.outputs[2]
    nt.links.new(col, b.inputs["Base Color"])
    r = img("Rough")
    if r:
        if rough_mul != 1.0:
            mm = nt.nodes.new("ShaderNodeMath")
            mm.operation = "MULTIPLY"
            mm.inputs[1].default_value = rough_mul
            nt.links.new(r.outputs[0], mm.inputs[0])
            nt.links.new(mm.outputs[0], b.inputs["Roughness"])
        else:
            nt.links.new(r.outputs[0], b.inputs["Roughness"])
    n = img("nor_gl")
    if n:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = 0.8
        nt.links.new(n.outputs[0], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
    return m


# ------------------------------------------------------------------ world layout
# Road +Y ki taraf jaati hai, thodi upar uthti hai, left mudti hai; camera -Y se dekhta hai.
ROAD_HALF = 7.6


def _ref_road_h(y):
    return 5.2 * smooth(8, 78, y) - 11.0 * smooth(84, 115, y)


def _ref_road_x(y):
    return -13.0 * smooth(28, 88, y)


BRIDGE_Y = 118.0
BRIDGE_D0, BRIDGE_D1 = 38.0, 74.0   # road centre se (d) bridge ka start/end
BRIDGE_Z = 10.5


def _ref_terrain_h(x, y):
    d = x - _ref_road_x(y)
    ad = abs(d)
    rh = _ref_road_h(y)
    left = 8.0 * smooth(10, 60, -d) + 5.0 * smooth(60, 120, -d)
    right = 6.0 * smooth(16, 55, d) + 10.0 * smooth(55, 110, d)
    far_boost = 6.0 * smooth(40, 140, y) * smooth(10, 60, ad)
    n1 = noise.fractal(Vector((x * 0.018, y * 0.018, 0.0)), 0.5, 2.0, 4)
    n2 = noise.noise(Vector((x * 0.07, y * 0.07, 3.0)))
    natural = (rh * 0.85 + left + right + far_boost
               + n1 * 5.5 * smooth(9, 40, ad) + n2 * 0.8 * smooth(10, 30, ad))
    # samundar ki taraf right side mein khaai (notch)
    notch = smooth(30, 52, y) * smooth(8.5, 13, d) * (1 - smooth(80, 96, d))
    natural = natural * (1 - notch) + (-6.0) * notch
    # bridge ke dono siron par abutment pahadiyan
    for dc in ((BRIDGE_D0 - 4), (BRIDGE_D1 + 4)):
        natural += 17.0 * math.exp(-((d - dc) / 7.0) ** 2) * math.exp(-((y - BRIDGE_Y) / 20.0) ** 2) * notch
    w = smooth(ROAD_HALF + 0.4, ROAD_HALF + 9.5, ad)
    return rh * (1 - w) + natural * w - (0.03 if w < 0.01 else 0.0)


MODE = "reference"          # "survival" par survival world ke functions chalte hain


def road_h(y):
    return sv_road_h(y) if MODE == "survival" else _ref_road_h(y)


def road_x(y):
    return sv_road_x(y) if MODE == "survival" else _ref_road_x(y)


def terrain_h(x, y):
    return sv_terrain_h(x, y) if MODE == "survival" else _ref_terrain_h(x, y)


# ------------------------------------------------------------------ world / sky / lights
def build_world(sc):
    sc.world = bpy.data.worlds.new("Sky_World")
    if bpy.app.version < (5, 0, 0):
        sc.world.use_nodes = True
    nt = sc.world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])
    bg.inputs[1].default_value = CFG["sky_strength"]

    hdris = glob.glob(str(ASSETS_DIR / "hdri" / "*.hdr")) + glob.glob(str(ASSETS_DIR / "hdri" / "*.exr"))
    if hdris:
        im = bpy.data.images.load(hdris[0])
        # HDRI ka sabse chamakta pixel = sun. Usko CFG["sun_azimuth_deg"] par ghumao.
        az_src = None
        try:
            import numpy as np
            w, h = im.size
            a = np.empty(w * h * 4, dtype=np.float32)
            im.pixels.foreach_get(a)
            lum = a.reshape(h, w, 4)[:, :, :3].sum(2)
            iy, ix = np.unravel_index(lum.argmax(), lum.shape)
            u = (ix + 0.5) / w
            az_src = math.pi - 2 * math.pi * u        # Cycles equirect: u = (pi - azimuth) / 2pi
        except Exception as e:  # noqa
            log("HDRI sun detect nahi hua:", e)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = im
        nt.links.new(tc.outputs["Generated"], mp.inputs[0])
        nt.links.new(mp.outputs[0], env.inputs[0])
        nt.links.new(env.outputs[0], bg.inputs[0])
        if az_src is not None:
            mp.inputs["Rotation"].default_value = (0.0, 0.0, az_src - math.radians(CFG["sun_azimuth_deg"]))
    else:
        sky = nt.nodes.new("ShaderNodeTexSky")
        try:
            sky.sky_type = "NISHITA"
            sky.sun_elevation = math.radians(48)
            sky.sun_rotation = math.radians(CFG["sun_azimuth_deg"] - 90)
        except Exception:
            pass
        nt.links.new(sky.outputs[0], bg.inputs[0])


# ------------------------------------------------------------------ terrain (hari rolling hills)
def axis_coords(lo, hi, bands):
    """bands = [(limit, step), ...] - door jaate hue mesh kam dense."""
    vals, v = [], lo
    while v <= hi:
        vals.append(v)
        step = bands[-1][1]
        for lim, st in bands:
            if abs(v) <= lim:
                step = st
                break
        v += step
    return vals


def mat_terrain():
    m = new_mat("Terrain_Grass")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    setin(b, "Roughness", 0.9)
    tc = nt.nodes.new("ShaderNodeTexCoord")

    # bright, saturated BeamNG-jaisi ghaas: do hare rang, low-freq noise se mix
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 0.05
    nz.inputs["Detail"].default_value = 4.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.30
    ramp.color_ramp.elements[0].color = (0.05, 0.32, 0.01, 1)
    ramp.color_ramp.elements[1].position = 0.70
    ramp.color_ramp.elements[1].color = (0.30, 0.68, 0.03, 1)
    nz2 = nt.nodes.new("ShaderNodeTexNoise")            # baareek mottling: ghaas ke patches
    nz2.inputs["Scale"].default_value = 1.6
    nz2.inputs["Detail"].default_value = 8.0
    nt.links.new(tc.outputs["Object"], nz2.inputs["Vector"])
    fac = nt.nodes.new("ShaderNodeMix")
    fac.data_type = "FLOAT"
    fac.inputs[0].default_value = 0.5
    nt.links.new(nz.outputs["Fac"], fac.inputs[2])
    nt.links.new(nz2.outputs["Fac"], fac.inputs[3])
    nt.links.new(fac.outputs[0], ramp.inputs["Fac"])

    folder = ASSETS_DIR / "textures" / "aerial_grass_rock"
    base_col = ramp.outputs[0]
    rock_col = None
    d = find_tex(folder, "Diffuse")
    if d:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (0.22, 0.22, 0.22)
        nt.links.new(tc.outputs["Object"], mp.inputs[0])
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(d)
        nt.links.new(mp.outputs[0], t.inputs[0])
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(t.outputs[0], bw.inputs[0])
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = 1.7
        nt.links.new(bw.outputs[0], mul.inputs[0])
        det = nt.nodes.new("ShaderNodeMix")
        det.data_type = "RGBA"
        det.blend_type = "MULTIPLY"
        det.inputs[0].default_value = 0.65
        nt.links.new(ramp.outputs[0], det.inputs[6])
        nt.links.new(mul.outputs[0], det.inputs[7])
        base_col = det.outputs[2]
        rock_col = t.outputs[0]
        n = find_tex(folder, "nor_gl")
        if n:
            nti = nt.nodes.new("ShaderNodeTexImage")
            nti.image = bpy.data.images.load(n)
            nti.image.colorspace_settings.name = "Non-Color"
            nt.links.new(mp.outputs[0], nti.inputs[0])
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nm.inputs["Strength"].default_value = 0.6
            nt.links.new(nti.outputs[0], nm.inputs["Color"])
            nt.links.new(nm.outputs[0], b.inputs["Normal"])

    # khadi dhalaan par patthar/mitti
    if rock_col is not None:
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(geo.outputs["Normal"], sep.inputs[0])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 0.40
        mr.inputs["From Max"].default_value = 0.66
        nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        nt.links.new(mr.outputs["Result"], mx.inputs[0])
        nt.links.new(rock_col, mx.inputs[6])
        nt.links.new(base_col, mx.inputs[7])
        base_col = mx.outputs[2]
    nt.links.new(base_col, b.inputs["Base Color"])
    return m


def build_terrain(sc):
    xs = axis_coords(-330, 330, [(45, 1.2), (110, 3.0), (330, 9.0)])
    ys = []
    v = -90.0
    while v <= 760:
        ys.append(v)
        v += 1.2 if v < 150 else (4.0 if v < 280 else 14.0)
    nx = len(xs)
    verts = [(x, y, terrain_h(x, y)) for y in ys for x in xs]
    faces = []
    for j in range(len(ys) - 1):
        for i in range(nx - 1):
            a = j * nx + i
            faces.append((a, a + 1, a + nx + 1, a + nx))
    o = mesh_obj("Terrain", verts, faces, mat_terrain())
    log("terrain verts:", len(verts))
    return o


# ------------------------------------------------------------------ road + markings + bumps
def road_grid(name, u0, u1, y0, y1, mat, z_off=0.0, du=0.8, dy=1.0):
    """road centreline ke saath chalti hui patti (u = centre se side offset)."""
    us = []
    u = u0
    while u < u1 - 1e-6:
        us.append(u)
        u += du
    us.append(u1)
    ys = []
    y = y0
    while y < y1 - 1e-6:
        ys.append(y)
        y += dy
    ys.append(y1)
    verts = [(road_x(y) + u, y, road_h(y) + z_off) for y in ys for u in us]
    nu = len(us)
    faces = []
    for j in range(len(ys) - 1):
        for i in range(nu - 1):
            a = j * nu + i
            faces.append((a, a + 1, a + nu + 1, a + nu))
    return mesh_obj(name, verts, faces, mat)


def flat_quad(name, cx, cy, length, width, rot_z, mat, z_off=0.014):
    """road par seedha rakha hua painted bar (road flat hai y<20 par)."""
    c, s = math.cos(rot_z), math.sin(rot_z)
    hl, hw = length / 2, width / 2
    pts = [(-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw)]
    verts = [(cx + px * c - py * s, cy + px * s + py * c, road_h(cy) + z_off) for px, py in pts]
    return mesh_obj(name, verts, [(0, 1, 2, 3)], mat, smooth_shade=False)


def build_road(sc):
    asphalt = tex_mat("Asphalt", "asphalt_02", 0.45, tint=(1.55, 1.6, 1.7)) or mat_basic("Asphalt", (0.32, 0.32, 0.33), rough=0.85)
    gravel = tex_mat("Gravel_Shoulder", "gravel_road", 0.3) or mat_basic("Gravel", (0.45, 0.35, 0.25), rough=0.95)
    white = mat_basic("Paint_White", (0.86, 0.87, 0.88), rough=0.55)
    yellow = mat_basic("Paint_Yellow", (0.95, 0.72, 0.03), rough=0.5)
    black_grate = mat_basic("Bump_Grate", (0.03, 0.03, 0.035), metallic=0.5, rough=0.45)
    y_lo, y_hi = -70.0, 96.0

    road_grid("Road", -ROAD_HALF, ROAD_HALF, y_lo, y_hi, asphalt, du=1.0, dy=1.0)
    road_grid("Shoulder_L", -ROAD_HALF - 1.8, -ROAD_HALF, y_lo, y_hi, gravel, z_off=-0.01, du=0.9, dy=1.5)
    road_grid("Shoulder_R", ROAD_HALF, ROAD_HALF + 1.8, y_lo, y_hi, gravel, z_off=-0.01, du=0.9, dy=1.5)

    # safed edge lines (left ek, right do - reference ki tarah)
    for nm, u in (("Edge_L", -6.55), ("Edge_R1", 5.2), ("Edge_R2", 7.0)):
        road_grid(nm, u - 0.13, u + 0.13, y_lo, y_hi, white, z_off=0.012, du=0.26, dy=1.0)

    # peeli dashed centre line
    y = -60.0
    while y < 92:
        road_grid("Dash_Y", 1.0 - 0.1, 1.0 + 0.1, y, y + 2.6, yellow, z_off=0.012, du=0.2, dy=1.3)
        y += 5.2

    # peele painted bars (reference ke neeche-left wale)
    flat_quad("Bar_Y1", -3.9, -5.6, 4.6, 0.62, math.radians(-8), yellow)
    flat_quad("Bar_Y2", -2.1, 0.5, 2.2, 0.55, math.radians(-4), yellow)
    flat_quad("Bar_Y3", 2.0, 5.0, 3.0, 0.5, math.radians(-2), yellow)

    # speed bumps: peele + kaali jaali wale segments, halka ubhar
    for by in (7.2, 9.0):
        seg_w, x = 1.25, -ROAD_HALF
        k = 0
        while x < ROAD_HALF - 1e-3:
            w = min(seg_w, ROAD_HALF - x)
            mat = yellow if k % 2 == 0 else black_grate
            verts, faces = [], []
            n = 6
            for i in range(n + 1):
                t = i / n
                hz = 0.075 * (1 - (2 * t - 1) ** 2)
                yy = by - 0.45 + 0.9 * t
                verts += [(x, yy, road_h(yy) + 0.012 + hz), (x + w, yy, road_h(yy) + 0.012 + hz)]
            for i in range(n):
                a = i * 2
                faces.append((a, a + 1, a + 3, a + 2))
            mesh_obj("Bump", verts, faces, mat)
            x += w
            k += 1


# ------------------------------------------------------------------ sea
def build_sea(sc):
    m = mat_basic("Sea", (0.03, 0.27, 0.52), metallic=0.0, rough=0.06, spec=0.8)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 0.08
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.15
    nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs[0], b.inputs["Normal"])
    setin(b, "Emission Color", (0.02, 0.26, 0.60, 1.0))     # gehra saturated neela, aasmaan ke reflection se feeka na pade
    setin(b, "Emission Strength", 0.9)
    verts = [(-900, 100, -3.0), (900, 100, -3.0), (900, 1400, -3.0), (-900, 1400, -3.0)]
    mesh_obj("Sea", verts, [(0, 1, 2, 3)], m, smooth_shade=False)


# ------------------------------------------------------------------ trees (procedural, instanced)
def build_pine_variant(idx, mat_trunk, mat_leaf, rnd):
    """Bhara hua pine: 10-12 jhukti hui, kaante-daar (star) tiers + patla trunk."""
    bm = bmesh.new()
    tiers = 10 + (idx % 3)
    total_h = rnd.uniform(11.0, 13.0)
    bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.34, radius2=0.12, depth=total_h * 0.95,
                          matrix=Matrix.Translation((0, 0, total_h * 0.475)))
    for f in bm.faces:
        f.material_index = 0
    z = 1.6
    seg = 18
    for i in range(tiers):
        t = i / (tiers - 1)
        r = (3.5 - 2.9 * t) * rnd.uniform(0.92, 1.08)          # neeche chaura, upar patla
        hgt = (3.4 - 1.4 * t)
        res = bmesh.ops.create_cone(bm, cap_ends=False, segments=seg, radius1=r, radius2=0.04, depth=hgt,
                                    matrix=Matrix.Translation((0, 0, z + hgt / 2)))
        ring = [v for v in res["verts"] if v.co.z < z + 0.01]
        ring.sort(key=lambda v: math.atan2(v.co.y, v.co.x))
        for k, v in enumerate(ring):
            ang = math.atan2(v.co.y, v.co.x)
            spike = 1.0 if k % 2 == 0 else rnd.uniform(0.62, 0.8)  # ek chhodkar ek andar -> branch jaisa
            rr = r * spike * rnd.uniform(0.92, 1.08)
            v.co.x, v.co.y = math.cos(ang) * rr, math.sin(ang) * rr
            v.co.z -= 0.45 * spike + rnd.uniform(-0.05, 0.15)     # tips neeche jhuke hue
        for v in res["verts"]:
            if v.co.z > z + 0.01 and abs(v.co.x) + abs(v.co.y) > 0.2:   # beech ke vertices halka hilao
                v.co.x += rnd.uniform(-0.06, 0.06)
                v.co.y += rnd.uniform(-0.06, 0.06)
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = 1
        z += hgt * 0.60
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm_to_mesh(f"Pine_{idx}", bm, (mat_trunk, mat_leaf))


def build_leafy_variant(idx, mat_trunk, mat_leaf, rnd):
    """Gol-matol patte wala ped: moti trunk, 2-3 branches, 16-20 chhote leaf-clumps ka dome."""
    bm = bmesh.new()
    h = rnd.uniform(3.0, 4.0)
    bmesh.ops.create_cone(bm, cap_ends=True, segments=9, radius1=0.42, radius2=0.22, depth=h,
                          matrix=Matrix.Translation((0, 0, h / 2)))
    tips = []
    for k in range(3):
        a = rnd.uniform(0, 6.283) + k * 2.1
        d = Vector((math.cos(a) * 1.4, math.sin(a) * 1.4, 1.8))
        base = Vector((0, 0, h * 0.8))
        tips.append(base + d * 1.0)
        L = d.length
        q = d.to_track_quat("Z", "Y")
        bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.16, radius2=0.08, depth=L,
                              matrix=Matrix.Translation(base + d / 2) @ q.to_matrix().to_4x4())
    for f in bm.faces:
        f.material_index = 0
    centre = Vector((0, 0, h + 1.8))
    n = 18
    for k in range(n):
        # dome ke andar random point
        u, v = rnd.random(), rnd.random()
        th, ph = 6.283 * u, math.acos(1 - 0.85 * v)
        rad = rnd.uniform(1.6, 2.7)
        off = centre + Vector((math.sin(ph) * math.cos(th) * rad * 1.2,
                               math.sin(ph) * math.sin(th) * rad * 1.2,
                               math.cos(ph) * rad * 0.95))
        r = rnd.uniform(0.85, 1.35)
        res = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=r, matrix=Matrix.Translation(off))
        for vv in res["verts"]:
            c = vv.co - off
            vv.co = off + c * (1.0 + 0.30 * noise.noise(vv.co * 2.1 + Vector((idx * 5.0, k, 1.0))))
        for f in {f for vv in res["verts"] for f in vv.link_faces}:
            f.material_index = 1
    return bm_to_mesh(f"Leafy_{idx}", bm, (mat_trunk, mat_leaf))


def foliage_mat(name, dark, light, bump=0.5, scale=9.0):
    m = new_mat(name)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    setin(b, "Roughness", 0.7)
    setin(b, "Specular IOR Level", 0.3)
    oi = nt.nodes.new("ShaderNodeObjectInfo")          # har ped ka alag shade
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nz = nt.nodes.new("ShaderNodeTexNoise")            # ped ke andar patton ke patches
    nz.inputs["Scale"].default_value = 2.2
    nz.inputs["Detail"].default_value = 3.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    nt.links.new(oi.outputs["Random"], add.inputs[0])
    nt.links.new(nz.outputs["Fac"], add.inputs[1])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 0.8
    nt.links.new(add.outputs[0], mul.inputs[0])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs[6].default_value = (*dark, 1)
    mix.inputs[7].default_value = (*light, 1)
    nt.links.new(mul.outputs[0], mix.inputs[0])
    nt.links.new(mix.outputs[2], b.inputs["Base Color"])
    # chhote patte/needles ka bump
    n2 = nt.nodes.new("ShaderNodeTexNoise")
    n2.inputs["Scale"].default_value = scale
    n2.inputs["Detail"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], n2.inputs["Vector"])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = bump
    nt.links.new(n2.outputs["Fac"], bp.inputs["Height"])
    nt.links.new(bp.outputs[0], b.inputs["Normal"])
    return m


def in_stands(x, y, margin=2.5):
    """build_stands ke rotated rectangle ke andar? (ghaas/ped/patthar wahan nahi)"""
    yaw = math.radians(-22)
    dx, dy = x - 24.0, y - 21.0
    lx = dx * math.cos(yaw) + dy * math.sin(yaw)
    ly = -dx * math.sin(yaw) + dy * math.cos(yaw)
    return -margin < lx < 24.0 + margin and abs(ly) < 9.0 + margin


def tree_allowed(x, y, strict_road=14.0):
    d = x - road_x(y)
    if abs(d) < strict_road and y < 30:
        return False
    if abs(d) < 10.5:
        return False
    if y < 70 and (0 < d < 26 or -18 < d <= 0):
        return False
    if in_stands(x, y, 6.0):      # stands ke liye jagah
        return False
    if y > 175 or y < -60:
        return False
    return terrain_h(x, y) > -0.8


def scatter_trees(sc, rnd):
    coll = bpy.data.collections.new("Trees")
    sc.collection.children.link(coll)
    trunk = mat_basic("Bark", (0.30, 0.17, 0.09), rough=0.95)
    pine_leaf = foliage_mat("Pine_Needles", (0.035, 0.20, 0.05), (0.10, 0.42, 0.08), bump=0.6, scale=12.0)
    leafy_leaf = foliage_mat("Leaf_Canopy", (0.14, 0.50, 0.04), (0.45, 0.78, 0.08), bump=0.7, scale=7.0)
    pines = [build_pine_variant(i, trunk, pine_leaf, rnd) for i in range(4)]
    leafies = [build_leafy_variant(i, trunk, leafy_leaf, rnd) for i in range(3)]

    n_pine, tries = 0, 0
    while n_pine < CFG["pine_trees"] and tries < CFG["pine_trees"] * 40:
        tries += 1
        x, y = rnd.uniform(-170, 170), rnd.uniform(-55, 175)
        if not tree_allowed(x, y):
            continue
        d = x - road_x(y)
        m = noise.fractal(Vector((x * 0.03 + 10, y * 0.03, 0.0)), 0.5, 2.0, 3)
        thr = -0.05 if d > 0 else 0.45
        if m < thr:
            continue
        o = link(bpy.data.objects.new("Pine", rnd.choice(pines)), coll)
        s = rnd.uniform(0.6, 1.25)
        o.location = (x, y, terrain_h(x, y) - 0.25)
        o.scale = (s * rnd.uniform(0.9, 1.1), s * rnd.uniform(0.9, 1.1), s)
        o.rotation_euler.z = rnd.uniform(0, 6.283)
        n_pine += 1

    n_leaf, tries = 0, 0
    while n_leaf < CFG["leafy_trees"] and tries < 4000:
        tries += 1
        x, y = rnd.uniform(-60, 4), rnd.uniform(-8, 70)
        d = x - road_x(y)
        if d > -15 or not tree_allowed(x, y):
            continue
        o = link(bpy.data.objects.new("Leafy", rnd.choice(leafies)), coll)
        s = rnd.uniform(0.8, 1.5)
        o.location = (x, y, terrain_h(x, y) - 0.2)
        o.scale = (s, s, s * rnd.uniform(0.9, 1.2))
        o.rotation_euler.z = rnd.uniform(0, 6.283)
        n_leaf += 1
    log(f"trees: {n_pine} pine, {n_leaf} leafy")


# ------------------------------------------------------------------ ghaas + patthar (project ke gltf assets)
def import_variants(gltf_path, name_filter=None):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(gltf_path))
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH" and (not name_filter or name_filter(o.name))]
    for o in new:
        if o not in meshes:
            bpy.data.objects.remove(o, do_unlink=True)
    for o in meshes:
        o.parent = None
        for c in list(o.users_collection):
            c.objects.unlink(o)
    return meshes


def grass_mat():
    """Neeche gehra hara -> upar chamakta peela-hara; blade ke dono taraf dikhe."""
    m = new_mat("Grass_Blade")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    setin(b, "Roughness", 0.55)
    setin(b, "Specular IOR Level", 0.35)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.0
    mr.inputs["From Max"].default_value = 0.55
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.06, 0.28, 0.02, 1)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = (0.55, 0.88, 0.10, 1)
    # har tuft ka thoda alag shade
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    nt.links.new(mr.outputs["Result"], add.inputs[0])
    sc_ = nt.nodes.new("ShaderNodeMath")
    sc_.operation = "MULTIPLY_ADD"
    sc_.inputs[1].default_value = 0.35
    sc_.inputs[2].default_value = -0.17
    nt.links.new(oi.outputs["Random"], sc_.inputs[0])
    nt.links.new(sc_.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    setin(b, "Emission Strength", 0.12)
    nt.links.new(ramp.outputs[0], b.inputs["Emission Color"])
    return m


def build_grass_variant(idx, mat, rnd, blades):
    """Ek tuft = kai curved, nokdaar blades (3 segment, upar patle)."""
    bm = bmesh.new()
    for _ in range(blades):
        a = rnd.uniform(0, 6.283)
        dist = rnd.uniform(0.0, 0.16)
        base = Vector((math.cos(a) * dist, math.sin(a) * dist, 0.0))
        h = rnd.uniform(0.35, 0.75)
        w = rnd.uniform(0.035, 0.06)
        lean = Vector((math.cos(a), math.sin(a), 0.0)) * rnd.uniform(0.04, 0.22)   # bahar jhukti hui
        side = Vector((-math.sin(a), math.cos(a), 0.0))
        rows = []
        for k in range(4):
            t = k / 3
            pos = base + lean * (t ** 1.6) + Vector((0, 0, h * t))
            ww = w * (1.0 - t) if k < 3 else 0.0
            rows.append((pos - side * ww, pos + side * ww))
        vs = [(bm.verts.new(l), bm.verts.new(r)) for l, r in rows]
        for k in range(3):
            if k < 2:
                bm.faces.new((vs[k][0], vs[k][1], vs[k + 1][1], vs[k + 1][0]))
            else:
                bm.faces.new((vs[k][0], vs[k][1], vs[k + 1][0]))
    me = bpy.data.meshes.new(f"GrassTuft_{idx}")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    return me


def scatter_assets(sc, rnd):
    coll = bpy.data.collections.new("Ground_Cover")
    sc.collection.children.link(coll)

    # ---- ghaas: procedural. Do zone: camera ke paas ghana carpet, door ki pahadiyon par bade tufts
    if CFG["grass_tufts"] > 0:
        gm = grass_mat()
        near_v = [build_grass_variant(i, gm, rnd, rnd.choice((9, 12, 15))) for i in range(6)]
        far_v = [build_grass_variant(10 + i, gm, rnd, rnd.choice((7, 9))) for i in range(4)]
        total = CFG["grass_tufts"]
        n_near, n_far, tries = 0, 0, 0
        while (n_near < total * 0.8 or n_far < total * 0.2) and tries < total * 40:
            tries += 1
            near = n_near < total * 0.8 and (n_far >= total * 0.2 or rnd.random() < 0.8)
            if near:
                x, y = rnd.uniform(-34, 40), rnd.uniform(-16, 48)
            else:
                x, y = rnd.uniform(-60, 85), rnd.uniform(20, 105)
            d = x - road_x(y)
            if abs(d) < ROAD_HALF + 1.9:
                continue
            h = terrain_h(x, y)
            if h < -0.5 or in_stands(x, y):
                continue
            patch = noise.noise(Vector((x * 0.09, y * 0.09, 7.0))) * 0.5 + 0.5
            if rnd.random() > 0.55 + 0.6 * patch:
                continue
            o = bpy.data.objects.new("Grass", rnd.choice(near_v if near else far_v))
            link(o, coll)
            if near:
                s_ = rnd.uniform(0.30, 0.50) * (1.0 + max(y, 0) / 50.0)
                n_near += 1
            else:
                s_ = rnd.uniform(0.9, 1.5) * (1.0 + max(y, 0) / 45.0)
                n_far += 1
            o.scale = (s_, s_, s_ * rnd.uniform(0.85, 1.4))
            o.rotation_euler.z = rnd.uniform(0, 6.283)
            o.location = (x, y, h - 0.02)
        log("grass tufts:", n_near, "near +", n_far, "far")

    # ---- patthar (project ka gltf asset)
    r = ASSETS_DIR / "models" / "rock_moss_set_02" / "rock_moss_set_02_2k.gltf"
    if r.exists() and CFG["rocks"] > 0:
        rocks = import_variants(r)
        n, tries = 0, 0
        while n < CFG["rocks"] and tries < 3000:
            tries += 1
            x, y = rnd.uniform(-50, 60), rnd.uniform(-10, 120)
            d = x - road_x(y)
            if abs(d) < ROAD_HALF + 3.5 or terrain_h(x, y) < -0.5 or in_stands(x, y, 4.0):
                continue
            src = rnd.choice(rocks)
            o = bpy.data.objects.new("Rock", src.data)
            link(o, coll)
            s_ = rnd.uniform(0.9, 2.6) * (1.0 + y / 60.0)
            o.scale = (s_, s_, s_)
            o.rotation_euler = (0, 0, rnd.uniform(0, 6.283))
            o.location = (x, y, terrain_h(x, y) - 0.12 * s_)
            n += 1
        for t in rocks:
            bpy.data.objects.remove(t, do_unlink=True)
        log("rocks:", n)


# ------------------------------------------------------------------ lakdi ki fence (left)
def build_fence(sc):
    wood = mat_basic("Fence_Wood", (0.33, 0.20, 0.10), rough=0.9)
    coll = bpy.data.collections.new("Fence")
    sc.collection.children.link(coll)
    prev = None
    y = 6.0
    while y <= 40.0:
        x = road_x(y) - 15.5
        z = terrain_h(x, y)
        box_obj("Post", (0.16, 0.16, 1.25), (x, y, z + 0.55), wood, coll=coll)
        if prev:
            px, py, pz = prev
            for hz in (0.55, 1.0):
                L = math.hypot(x - px, y - py)
                rail = box_obj("Rail", (0.1, L, 0.1), ((x + px) / 2, (y + py) / 2, (z + pz) / 2 + hz), wood, coll=coll)
                rail.rotation_euler.z = math.atan2(-(x - px), (y - py))
        prev = (x, y, z)
        y += 2.6


# ------------------------------------------------------------------ arch bridge
def build_bridge(sc):
    steel = mat_basic("Bridge_Steel", (0.36, 0.07, 0.06), metallic=0.35, rough=0.4)
    concrete = mat_basic("Bridge_Concrete", (0.55, 0.55, 0.54), rough=0.8)
    coll = bpy.data.collections.new("Bridge")
    sc.collection.children.link(coll)
    xc = road_x(BRIDGE_Y)
    x0, x1 = xc + BRIDGE_D0, xc + BRIDGE_D1
    L = x1 - x0
    xm = (x0 + x1) / 2
    box_obj("Deck", (L, 6.2, 0.7), (xm, BRIDGE_Y, BRIDGE_Z), concrete, coll=coll)
    for xe, sgn in ((x0, -1), (x1, 1)):
        box_obj("Abutment", (7.0, 7.0, BRIDGE_Z + 9.0), (xe + sgn * 2.2, BRIDGE_Y, (BRIDGE_Z - 9.0) / 2 - 0.5), concrete, coll=coll)
    arch_h = 8.0
    for side in (-2.9, 2.9):
        cu = bpy.data.curves.new("Arch", "CURVE")
        cu.dimensions = "3D"
        cu.bevel_depth = 0.28
        cu.bevel_resolution = 3
        sp = cu.splines.new("POLY")
        n = 28
        sp.points.add(n)
        for i in range(n + 1):
            t = i / n * 2 - 1
            sp.points[i].co = (xm + t * L / 2, BRIDGE_Y + side, BRIDGE_Z + 0.3 + arch_h * (1 - t * t), 1)
        cu.materials.append(steel)
        link(bpy.data.objects.new("Arch", cu), coll)
        for i in range(1, 14):
            t = i / 14 * 2 - 1
            hh = arch_h * (1 - t * t)
            box_obj("Hanger", (0.09, 0.09, hh), (xm + t * L / 2, BRIDGE_Y + side, BRIDGE_Z + 0.3 + hh / 2), steel, coll=coll)
    for xx in (-0.35, 0.35):
        pass
    # arches ke beech cross-braces
    for i in (4, 7, 10):
        t = i / 14 * 2 - 1
        box_obj("Brace", (0.12, 5.8, 0.12), (xm + t * L / 2, BRIDGE_Y, BRIDGE_Z + 0.3 + arch_h * (1 - t * t)), steel, coll=coll)


# ------------------------------------------------------------------ rang-birangi stands (right)
def build_stands(sc):
    """Reference ki tarah patli rang-birangi seedhiyaan: dhalaan ke saath chadhti hui patti."""
    colors = [(0.95, 0.15, 0.55), (0.05, 0.75, 0.95), (0.10, 0.25, 0.95), (0.95, 0.10, 0.10),
              (0.10, 0.80, 0.20), (0.98, 0.80, 0.05), (0.55, 0.15, 0.85), (0.98, 0.45, 0.05)]
    coll = bpy.data.collections.new("Stands")
    sc.collection.children.link(coll)
    base_x, base_y = 24.0, 21.0
    yaw = math.radians(-22)
    steps, run, width = 24, 1.0, 18.0
    for i in range(steps):
        m = mat_basic(f"Stand_{i}", colors[i % len(colors)], rough=0.45, spec=0.6)
        lx = i * run
        cx = base_x + lx * math.cos(yaw)
        cy = base_y + lx * math.sin(yaw)
        ground = terrain_h(cx, cy)
        # har step ground se 0.45 m upar, neeche zameen mein dhansa hua (koi lamba diwar nahi)
        box_obj(f"Step_{i}", (run * 0.92, width, 1.6), (cx, cy, ground + 0.45 - 0.8), m, rot_z=yaw, coll=coll)


# ------------------------------------------------------------------ gaadi (project ke cars/*.glb se)
def world_bbox(objs):
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def paint_car(meshes):
    """sirf body-paint neeli; glass/chrome/tyre jaisa kuch nahi chhedte."""
    col = (*CFG["car_color"][:3], 1.0)
    seen = set()
    for o in meshes:
        for slot in o.material_slots:
            m = slot.material
            if not m or m.name in seen:
                continue
            seen.add(m.name)
            n = m.name.lower()
            b = m.node_tree.nodes.get("Principled BSDF") if m.node_tree else None
            if not b:
                continue
            if n.startswith("paint") or n in ("body", "bodywork", "carpaint"):
                setin(b, "Base Color", col)
                setin(b, "Metallic", 0.35)
                setin(b, "Roughness", 0.22)
                setin(b, "Coat Weight", 1.0)
                setin(b, "Coat Roughness", 0.02)
                m.diffuse_color = col
            elif n in ("glass", "frit"):
                # dekhne laayak shisha: semi-transparent, andar ki seat dikhe
                setin(b, "Base Color", (0.03, 0.05, 0.06, 1.0))
                setin(b, "Transmission Weight", 0.92)
                setin(b, "Roughness", 0.02)
                setin(b, "IOR", 1.45)
                setin(b, "Metallic", 0.0)


def load_car(sc):
    path = CARS_DIR / CFG["car_file"]
    if not path.exists():
        log("WARNING: car file nahi mili:", path)
        return None, []
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH"]
    root = link(bpy.data.objects.new("Car_Root", None))
    for o in new:
        if o.parent is None:
            o.parent = root
    for o in new:                       # sab kuch scene collection mein, ek hi jagah
        for c in list(o.users_collection):
            if c != sc.collection:
                c.objects.unlink(o)
        if o.name not in sc.collection.objects:
            sc.collection.objects.link(o)
    mn, mx = world_bbox(meshes)
    s = CFG["car_length"] / max(mx.y - mn.y, 0.1)
    root.scale = (s, s, s)
    root.rotation_euler.z = math.radians(CFG["car_yaw_deg"])
    mn, mx = world_bbox(meshes)
    cx, cy = (mn.x + mx.x) / 2, (mn.y + mx.y) / 2
    px, py = CFG["car_pos"]
    root.location = (px - cx, py - cy, road_h(py) - mn.z)
    paint_car(meshes)
    bpy.context.view_layer.update()
    log("car loaded:", CFG["car_file"], "scale", round(s, 3))
    return root, meshes


# ------------------------------------------------------------------ crash-test dummy (orange mannequin)
def limb(name, p1, p2, r1, r2, mat, coll, parent):
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=14, radius1=r1, radius2=r2, depth=d.length)
    q = d.to_track_quat("Z", "Y")
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat)
    o = link(bpy.data.objects.new(name, me), coll)
    o.rotation_euler = q.to_euler()
    o.location = (p1 + p2) / 2
    o.parent = parent
    return o


def blob(name, c, radii, mat, coll, parent, sub=3):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=1.0)
    bmesh.ops.scale(bm, vec=radii, verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat)
    o = link(bpy.data.objects.new(name, me), coll)
    o.location = c
    o.parent = parent
    return o


def build_dummy(sc, car_root, car_meshes, cam_obj):
    skin = mat_basic("Dummy_Orange", (0.92, 0.40, 0.07), rough=0.5, coat=0.25, spec=0.5)
    joint = mat_basic("Dummy_Joint", (0.55, 0.24, 0.05), rough=0.55)
    coll = bpy.data.collections.new("Dummy")
    sc.collection.children.link(coll)
    root = link(bpy.data.objects.new("Dummy_Root", None), coll)

    # local frame: X = sir ki taraf, Y = side, Z = upar (peeth ke bal leta hua)
    z = 0.11
    blob("Pelvis", (0.00, 0, z), (0.14, 0.19, 0.10), skin, coll, root)
    blob("Abdomen", (0.20, 0, z + 0.005), (0.15, 0.16, 0.09), skin, coll, root)
    blob("Chest", (0.46, 0, z + 0.02), (0.24, 0.20, 0.12), skin, coll, root)
    limb("Neck", (0.66, 0, z + 0.01), (0.76, 0, z + 0.01), 0.055, 0.05, skin, coll, root)
    blob("Head", (0.88, 0, z + 0.02), (0.115, 0.095, 0.115), skin, coll, root)
    # haath
    arms = {
        +1: [(0.60, 0.21, 0.09), (0.50, 0.50, 0.07), (0.30, 0.78, 0.05)],     # seedha faila hua
        -1: [(0.60, -0.21, 0.09), (0.45, -0.46, 0.09), (0.68, -0.66, 0.06)],  # mudha hua
    }
    for sgn, (sh, el, wr) in arms.items():
        blob(f"Shoulder{sgn}", sh, (0.07, 0.07, 0.07), joint, coll, root, 2)
        limb(f"UpperArm{sgn}", sh, el, 0.055, 0.047, skin, coll, root)
        blob(f"Elbow{sgn}", el, (0.05, 0.05, 0.05), joint, coll, root, 2)
        limb(f"Forearm{sgn}", el, wr, 0.046, 0.038, skin, coll, root)
        blob(f"Hand{sgn}", wr, (0.07, 0.04, 0.025), skin, coll, root, 2)
    # taangein
    legs = {
        +1: [(-0.02, 0.10, 0.10), (-0.46, 0.15, 0.08), (-0.90, 0.24, 0.06)],
        -1: [(-0.02, -0.10, 0.10), (-0.40, -0.20, 0.09), (-0.84, -0.10, 0.06)],
    }
    for sgn, (hp, kn, an) in legs.items():
        blob(f"Hip{sgn}", hp, (0.07, 0.07, 0.07), joint, coll, root, 2)
        limb(f"Thigh{sgn}", hp, kn, 0.075, 0.058, skin, coll, root)
        blob(f"Knee{sgn}", kn, (0.06, 0.06, 0.06), joint, coll, root, 2)
        limb(f"Shin{sgn}", kn, an, 0.056, 0.040, skin, coll, root)
        blob(f"Foot{sgn}", (an[0] - 0.07, an[1], an[2] - 0.0), (0.12, 0.05, 0.035), skin, coll, root, 2)

    # camera ke "right" taraf wale aage ke pahiye ke paas rakho, taangein gaadi ke neeche
    bpy.context.view_layer.update()
    right = cam_obj.matrix_world.to_quaternion() @ Vector((1, 0, 0))
    right.z = 0
    right.normalize()
    wheels = [o for o in car_meshes if o.name.startswith("Wheel_F")]
    pos = None
    if wheels:
        best = max(wheels, key=lambda o: (o.matrix_world.translation).dot(right))
        pos = best.matrix_world.translation.copy()
    else:
        mn, mx = world_bbox(car_meshes)
        pos = Vector(((mn.x + mx.x) / 2, mn.y, 0))
    pos = pos + right * 0.6 + Vector((0, 0, 0))
    px, py = pos.x, pos.y
    root.location = (px, py, road_h(py) + 0.01)
    root.rotation_euler.z = math.atan2(right.y, right.x)
    log("dummy placed at", tuple(round(v, 2) for v in root.location))
    return root


# ------------------------------------------------------------------ camera + render
def setup_camera(sc):
    cd = bpy.data.cameras.new("Main_Cam")
    cd.lens = CFG["cam_lens"]
    cd.clip_end = 3000.0
    cam = link(bpy.data.objects.new("Main_Cam", cd))
    cam.location = Vector(CFG["cam_loc"])
    d = Vector(CFG["cam_target"]) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    bpy.context.view_layer.update()
    return cam


def setup_render(sc, quick=False):
    r = sc.render
    r.engine = "CYCLES"
    cy = sc.cycles
    rc = CFG["render"]
    if quick:
        r.resolution_x, r.resolution_y = 640, 360
        cy.samples = 24
    else:
        r.resolution_x, r.resolution_y = rc["width"], rc["height"]
        cy.samples = rc["samples"]
    r.resolution_percentage = 100
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.02
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    cy.max_bounces = 6
    cy.diffuse_bounces = 3
    cy.glossy_bounces = 3
    cy.transmission_bounces = 6
    cy.sample_clamp_indirect = 8.0
    r.image_settings.file_format = "PNG"
    r.image_settings.color_depth = "8"
    try:
        sc.view_settings.view_transform = "Standard"      # AgX hare rang feeke kar deta hai; Standard vivid rakhta hai
        sc.view_settings.look = "None"
        sc.view_settings.exposure = CFG["exposure"]
    except Exception:
        try:
            sc.view_settings.view_transform = "Standard"
        except Exception:
            pass
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dt in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = dt
                prefs.get_devices()
                if any(d.type == dt for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = d.type == dt
                    cy.device = "GPU"
                    log("GPU render:", dt)
                    break
            except Exception:
                continue
    except Exception:
        cy.device = "CPU"


# =====================================================================================
#                          ULTIMATE VEHICLE SURVIVAL CHALLENGE
#  python run.py survival-build | survival-stills | survival-render | survival-open
#  (cars/ ki saari asli gaadiyan auto-discover hoti hain; custom raycast-vehicle physics)
# =====================================================================================
G_ACC = 9.81
SV_HALF = 7.6                       # road ki aadhi chaudai
SV_BRIDGE = (735.0, 855.0)          # samundar wali khaai (gorge), upar bridge
SV_SEA_Z = -3.0
PIT_Z = -8.0
SV_BUMPS = [(100, .09), (114, .11), (128, .13), (142, .15), (156, .17), (170, .20)]   # Level 1
SV_RAMP2 = (240.0, 257.0, 2.6)      # Level 2: ramp (start, end, rise)
SV_PIT2 = (257.0, 272.0)
SV_LAND2 = (272.0, 292.0, 0.6)
SV_GANTRY = [365.0, 395.0, 425.0]   # Level 3: wrecking balls
SV_HILL = (500.0, 592.0)            # Level 4: uphill + rolling boulders
SV_CROSS_Y = 650.0                  # Level 5: train level-crossing
SV_SWEEP = [770.0, 800.0, 830.0]    # Level 6: bridge sweepers
SV_RAMP7 = (895.0, 925.0, 6.0)      # Level 7: finale jump
SV_PIT7 = (925.0, 957.0)
SV_FINISH_Y = 1040.0
SV_END_Y = 1090.0
SV_RUN_MAX = 95.0                   # ek gaadi ke run ki max length (sec)
_SV_H = [(-300, 0.0), (500, 0.0), (592, 13.0), (690, 13.0), (728, 6.0), (1300, 3.0)]


def sv_road_x(y):
    return 42.0 * math.sin(y / 230.0) * smooth(0, 120, y)


def sv_road_h(y):
    pts = _SV_H
    if y <= pts[0][0]:
        return pts[0][1]
    for (y0, h0), (y1, h1) in zip(pts, pts[1:]):
        if y < y1:
            return h0 + (h1 - h0) * smooth(y0, y1, y) if (y1 - y0) > 150 else h0 + (h1 - h0) * ((y - y0) / (y1 - y0))
    return pts[-1][1]


def sv_half(y):
    g = smooth(SV_BRIDGE[0] - 6, SV_BRIDGE[0] + 4, y) * (1 - smooth(SV_BRIDGE[1] - 4, SV_BRIDGE[1] + 6, y))
    return SV_HALF + (4.7 - SV_HALF) * g


def sv_in_pit(y):
    return SV_PIT2[0] <= y < SV_PIT2[1] or SV_PIT7[0] <= y < SV_PIT7[1]


def sv_obstacle_z(y):
    z = 0.0
    for by, bh in SV_BUMPS:
        t = (y - by) / 1.5
        if abs(t) < 1:
            z += bh * (1 - t * t) ** 2
    if SV_RAMP2[0] <= y <= SV_RAMP2[1]:
        z += SV_RAMP2[2] * (y - SV_RAMP2[0]) / (SV_RAMP2[1] - SV_RAMP2[0])
    if SV_LAND2[0] <= y <= SV_LAND2[1]:
        z += SV_LAND2[2] * (SV_LAND2[1] - y) / (SV_LAND2[1] - SV_LAND2[0])
    if SV_RAMP7[0] <= y <= SV_RAMP7[1]:
        z += SV_RAMP7[2] * (y - SV_RAMP7[0]) / (SV_RAMP7[1] - SV_RAMP7[0])
    if y > SV_PIT7[1]:
        z -= 0.8                                     # landing pad thoda neeche
    if abs(y - SV_CROSS_Y) < 1.6:
        z += 0.07                                    # rail crossing planks
    return z


def sv_surface_z(y):
    return sv_road_h(y) + sv_obstacle_z(y)


def sv_pit_mask(y):
    m = 0.0
    for a, b in (SV_PIT2, SV_PIT7):
        m = max(m, smooth(a - 0.35, a + 0.15, y) * (1 - smooth(b - 0.15, b + 0.35, y)))
    return m


def sv_terrain_h(x, y):
    xc = sv_road_x(y)
    d = x - xc
    ad = abs(d)
    half = sv_half(y)
    rh = sv_road_h(y)
    gorge = smooth(SV_BRIDGE[0] - 22, SV_BRIDGE[0] - 2, y) * (1 - smooth(SV_BRIDGE[1] + 2, SV_BRIDGE[1] + 22, y))
    # sirf road ke paas shaant, door pahadiyan
    hills = 7.5 * smooth(14, 80, ad) + 9.0 * smooth(70, 190, ad)
    n1 = noise.fractal(Vector((x * 0.014, y * 0.014, 0.0)), 0.5, 2.0, 4)
    n2 = noise.noise(Vector((x * 0.06, y * 0.06, 3.0)))
    station = 1.0 - smooth(-10, 60, y) * 0.0
    flat_station = smooth(-90, -50, y) * (1 - smooth(20, 70, y))      # station ke aas-paas samtal
    natural = (rh * 0.92 + hills * (1 - 0.8 * flat_station) + n1 * 5.0 * smooth(10, 60, ad) * (1 - flat_station)
               + n2 * 0.7 * smooth(12, 30, ad))
    natural = natural * (1 - gorge) + (-12.0) * gorge
    wr = 9.5 + (0.9 - 9.5) * gorge
    w = smooth(half + 0.4, half + wr, ad)
    z = rh * (1 - w) + natural * w - (0.03 if w < 0.01 else 0.0)
    z += sv_obstacle_z(y) * (1 - w)
    # khaai / canyon poori chaudai mein
    pm = sv_pit_mask(y) * (1 - smooth(85, 130, ad))
    return z * (1 - pm) + PIT_Z * pm


def sv_ground(x, y):
    """Physics + mesh dono ke liye ek hi jawab: zameen ki unchai."""
    u = x - sv_road_x(y)
    half = sv_half(y)
    if abs(u) < half:
        if sv_in_pit(y):
            return PIT_Z
        return sv_surface_z(y)
    return sv_terrain_h(x, y)


def sv_normal(x, y, e=0.35):
    gx = (sv_ground(x + e, y) - sv_ground(x - e, y)) / (2 * e)
    gy = (sv_ground(x, y + e) - sv_ground(x, y - e)) / (2 * e)
    n = Vector((-gx, -gy, 1.0))
    n.normalize()
    return n


# ---------------------------------------------------------------- vehicle spec + physics
MASS_BY_KEY = {"kei": 880.0, "rallycross": 1280.0, "soft-top": 2150.0, "rally-raid": 2750.0, "limousine": 2350.0, "parcel": 3500.0}
ACCEL_BY_KEY = {"kei": 5.8, "rallycross": 8.6, "soft-top": 6.4, "rally-raid": 6.6, "limousine": 4.6, "parcel": 4.4}


def _key_for(name, table, default):
    n = name.lower()
    for k, v in table.items():
        if k in n:
            return v
    return default


class SVehicle:
    """Ek swatantra gaadi: apna mass, suspension, tyre grip, driver (AI) aur damage."""

    def __init__(self, spec, rnd, slot):
        self.spec = spec
        self.name = spec["name"]
        w, l, h = spec["size"]
        self.m = spec.get("mass") or _key_for(self.name, MASS_BY_KEY, 150.0 * w * l * h)
        self.a_max = _key_for(self.name, ACCEL_BY_KEY, 5.5)
        self.com = Vector(spec["com"])
        m = self.m
        self.I = Vector((m / 12 * (l * l + h * h), m / 12 * (w * w + h * h), m / 12 * (w * w + l * l)))
        self.wheels = []
        for wd in spec["wheels"]:
            self.wheels.append({"attach": Vector((wd["hub"].x, wd["hub"].y, wd["hub"].z + 0.25)), "r": wd["r"],
                                "front": wd["front"], "L": 0.25, "spin": 0.0, "steer": 0.0, "contact": False,
                                "dL": 0.0})
        # contact points (model space): niche ke points wheel-track ke andar aur wheel-radius se upar,
        # warna bahari kone zameen pakad kar gaadi ko trip kar dete hain
        r_avg = sum(wd["r"] for wd in spec["wheels"]) / 4.0
        track = max(abs(wd["hub"].x) for wd in spec["wheels"])
        w2, l2 = w * 0.46, l * 0.47
        zl, zm, zt = 1.25 * r_avg + 0.08, h * 0.60, h * 0.96
        tx = min(w2, track + 0.12)
        pts = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                pts += [Vector((sx * tx, sy * l2, zl)), Vector((sx * w2, sy * l2, zm)), Vector((sx * w2, sy * l2, zt))]
        pts += [Vector((0, -l2, zm)), Vector((0, l2, zm)), Vector((w2, 0, zm)), Vector((-w2, 0, zm)),
                Vector((0, -l2 * .6, zl - 0.05)), Vector((0, l2 * .6, zl - 0.05)), Vector((0, 0, zt))]
        self.pts = pts
        self.vs = [Vector((0, y, h * 0.46)) for y in (-l * 0.3, 0.0, l * 0.3)]      # vehicle-vehicle spheres
        self.vr = max(w * 0.5 * 0.92, 0.7)
        # state
        sx, sy, psi = slot["x"], slot["y"], slot["psi"]
        self.q = Quaternion((0, 0, 1), psi)
        self.pos = Vector((sx, sy, 0.0)) + self.q.to_matrix() @ self.com
        self.pos.z = sv_ground(sx, sy) + self.com.z + 0.02
        self.v = Vector((0, 0, 0))
        self.w = Vector((0, 0, 0))
        self.lane = slot["lane"]
        self.t_go = slot["t_go"]
        self.cruise = rnd.uniform(25.0, 30.0) * (0.93 if self.m > 3000 else 1.0)
        self.skill = rnd.uniform(0.15, 1.0)
        self.jump_speed = rnd.uniform(27.0, 33.0)
        self.steer = 0.0
        self.damage = 0.0
        self.events = []           # (t, local_point, intensity)
        self.dead = None           # (t, reason)
        self.finished = None
        self.flip_t = 0.0
        self.stop_t = 0.0
        self.frame_imp = 0.0
        self.frame_imp_pt = None
        self.part_state = {}       # detach edilen parts
        self.wake_water = False
        self.asleep = False        # sequential mode: apni baari tak so rahi hai
        self.gone = False
        self.done_t = None
        self.gone_t = None
        self.log = []              # (pos, quat, wheel data) har sample

    # ---- coordinate helpers
    def R(self):
        return self.q.to_matrix()

    def to_world(self, p, R=None):
        R = R or self.R()
        return self.pos + R @ (p - self.com)

    def point_vel(self, rw):
        return self.v + self.w.cross(rw)


def road_lane_target(veh, y):
    half = sv_half(y)
    lane = veh.lane * (half / SV_HALF) * 0.92
    if half < 7.0:
        lane = max(-2.1, min(2.1, lane))
    if veh.skill > 0.3:                      # samajhdaar driver gantry se pehle dheere-dheere kinare ki lane lete hain
        wgt = smooth(SV_GANTRY[0] - 170, SV_GANTRY[0] - 45, y) * (1 - smooth(SV_GANTRY[-1] + 8, SV_GANTRY[-1] + 135, y))
        outer = (1.0 if veh.lane >= 0 else -1.0) * 6.8
        lane = lane * (1 - wgt) + outer * wgt
    return sv_road_x(y) + lane


def spd_hint(veh):
    return max(0.0, veh.v.length)


def target_speed(veh, y, t, sim):
    c = veh.cruise
    if veh.dead or veh.finished:
        return 0.0
    if y < 0:
        return 9.0 + (c - 9.0) * smooth(-40, -5, y)
    if SV_BUMPS[0][0] - 25 < y < SV_BUMPS[-1][0] + 12:
        return c * (0.6 + 0.35 * veh.skill)
    if SV_RAMP2[0] - 70 < y < SV_RAMP2[0] + 5:
        return 25.0 + 1.2 * veh.skill          # bas itni speed ki gap clear ho (zyada tez = ulti landing)
    if SV_GANTRY[0] - 25 < y < SV_GANTRY[-1] + 20:
        return c * 0.85
    if SV_HILL[0] - 10 < y < SV_HILL[1] + 20:
        return c * 0.82
    ign = t < getattr(veh, "ignore_until", 0.0)
    if SV_CROSS_Y - 70 < y < SV_CROSS_Y - 5 and not ign:
        tr_act, tr_x = sim.train_state(t)
        if veh.skill > 0.45 and tr_act:
            return 0.0 if y > SV_CROSS_Y - 30 else 6.0          # samajhdaar driver rukte hain
        return c * 0.85
    if SV_BRIDGE[0] - 15 < y < SV_BRIDGE[1] + 5:
        if veh.skill > 0.45 and not ign:           # sweeper ka gap predict karke nikalte hain
            for sw in sim.sweepers:
                if sw["y"] - 24 < y < sw["y"] - 1.0:
                    tau = (sw["y"] - y) / max(spd_hint(veh), 3.2)
                    blocked = any(abs(math.cos(sw["w"] * (t + tau + d) + sw["ph"])) > 0.42 for d in (-0.12, 0.0, 0.12))
                    return 0.0 if blocked and y > sw["y"] - 11 else (6.5 if not blocked else 5.5)
        return c * (0.62 if veh.skill > 0.5 else 0.85)
    if SV_RAMP7[0] - 70 < y < SV_RAMP7[0] + 5:
        return veh.jump_speed
    if y > SV_PIT7[1]:
        return 0.0 if y > SV_FINISH_Y + 35 else c * 0.7
    return c


def drive_vehicle(veh, t, sim):
    """AI: pure-pursuit steering + speed controller. returns (steer, force_per_wheel_long)."""
    R = veh.R()
    fwd = R @ Vector((0, -1, 0))
    fwd2 = Vector((fwd.x, fwd.y, 0.0))
    spd = veh.v.dot(fwd2.normalized()) if fwd2.length > 1e-3 else 0.0
    if t < veh.t_go:
        return 0.0, -veh.m * 5.0 * math.tanh(spd / 0.3) / 4.0, spd           # parked: hand-brake
    if veh.dead:
        return 0.0, -veh.m * 2.2 * math.tanh(spd / 0.5) / 4.0, spd
    ld = 5.0 + 0.5 * abs(spd)
    y_f = veh.pos.y + ld
    tx = road_lane_target(veh, y_f)
    to = Vector((tx - veh.pos.x, ld, 0.0))
    if fwd2.length > 1e-3:
        ang = math.atan2(fwd2.x * to.y - fwd2.y * to.x, fwd2.x * to.x + fwd2.y * to.y)
    else:
        ang = 0.0
    wb = abs(veh.wheels[0]["attach"].y - veh.wheels[-1]["attach"].y)
    steer = math.atan2(2.0 * wb * math.sin(ang), ld)
    smax = min(0.5, max(0.045, 5.4 * wb / max(spd * spd, 4.0)))      # lateral accel ~0.55 g se zyada nahi
    steer = max(-smax, min(smax, steer))
    vt = target_speed(veh, veh.pos.y, t, sim)
    if vt < 0.3 and abs(spd) < 0.8 and veh.pos.y > 0:           # intezaar bahut lamba ho to aage badho
        veh.wait_t = getattr(veh, "wait_t", 0.0) + 1.0 / 60.0
        if veh.wait_t > 5.0:
            veh.ignore_until = t + 9.0
            veh.wait_t = 0.0
    elif vt >= 0.3:
        veh.wait_t = 0.0
    err = vt - spd
    F = veh.m * max(-9.0, min(veh.a_max, 1.6 * err))
    return steer, F / 4.0, spd


# ---------------------------------------------------------------- obstacles (kinematic + dynamic)
class Debris:
    """Gaadi se toota hua hissa (darwaza, tailgate...) - apna alag rigid body."""

    def __init__(self, name, pos, q, v, w, size, mass=35.0):
        self.name, self.pos, self.q, self.v, self.w = name, pos.copy(), q.copy(), v.copy(), w.copy()
        sx, sy, sz = [max(s, 0.05) * 0.5 for s in size]
        self.pts = [Vector((a * sx, b * sy, c * sz)) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
        self.m = mass
        self.I = mass / 12.0 * max(size) ** 2 * 1.2
        self.log = []

    def step(self, dt):
        R = self.q.to_matrix()
        F = Vector((0, 0, -G_ACC * self.m))
        T = Vector((0, 0, 0))
        for p in self.pts:
            rw = R @ p
            pw = self.pos + rw
            g = sv_ground(pw.x, pw.y)
            if pw.z < g:
                n = Vector((0, 0, 1))
                vp = self.v + self.w.cross(rw)
                pen = g - pw.z
                fn = max(0.0, self.m * 900 * pen - 2 * 0.3 * math.sqrt(self.m * 900 * self.m / 8) * vp.z * 0.5)
                vt = Vector((vp.x, vp.y, 0))
                ft = -vt / (vt.length + 0.3) * 0.55 * fn
                f = Vector((ft.x, ft.y, fn))
                F += f
                T += rw.cross(f)
        self.v += F / self.m * dt
        self.w += T / self.I * dt
        self.w *= (1 - 0.15 * dt)
        self.pos += self.v * dt
        ww = self.w.length
        if ww > 1e-6:
            self.q = (Quaternion(self.w / ww, ww * dt) @ self.q).normalized()


class Sim:
    def __init__(self, vehicles, rnd, dt=1.0 / 240.0):
        self.veh = vehicles
        self.rnd = rnd
        self.dt = dt
        self.t = 0.0
        self.step_i = 0
        self.log_t = []
        self.debris = []
        self.balls = []            # dynamic boulders
        self.pend = []
        self.sweepers = []
        self.train = {"t_arrive": None, "speed": 31.0, "length": 34.0,
                      "state": lambda t: (False, -999.0)}
        self.trig = {"train": False, "boulders": False}
        self.fx = {"sparks": [], "fires": [], "explosions": [], "splashes": [], "detach": []}
        for i, gy in enumerate(SV_GANTRY):
            self.pend.append({"y": gy, "L": 9.6, "A": 0.42, "T": 3.9, "ph": i * 1.9, "z": 11.8, "R": 1.4, "m": 3200.0})
        for i, sy in enumerate(SV_SWEEP):
            self.sweepers.append({"y": sy, "w": (0.8 if i % 2 == 0 else -0.9), "ph": i * 1.1, "half": 2.9, "r": 0.2})
        self._pending_boulders = []
        self.sequential = False
        self.order = []
        self.active = None
        self.train_hist = []

    def begin_sequence(self, order, first_go=3.5):
        """Ek-ek gaadi: sirf active gaadi chalti hai; baaki station par so rahi hain."""
        self.sequential = True
        self.order = list(order)
        for v in self.order:
            v.asleep = True
            v.t_go = float("inf")
        self.active = 0
        self.order[0].asleep = False
        self.order[0].t_go = first_go

    def train_state(self, t):
        if not self.train_hist:
            return (False, -999.0)
        ta, L, sp = self.train_hist[-1], self.train["length"], self.train["speed"]
        return ((t > ta - 7.0) and (t < ta + (L + 14) / sp), sp * (t - ta))

    # --- analytic kinematics
    def pend_state(self, p, t):
        th = p["A"] * math.sin(2 * math.pi * t / p["T"] + p["ph"])
        dth = p["A"] * 2 * math.pi / p["T"] * math.cos(2 * math.pi * t / p["T"] + p["ph"])
        xc = sv_road_x(p["y"])
        pos = Vector((xc + p["L"] * math.sin(th), p["y"], p["z"] - p["L"] * math.cos(th)))
        vel = Vector((p["L"] * math.cos(th) * dth, 0, p["L"] * math.sin(th) * dth))
        return pos, vel, th

    def sweeper_state(self, s, t):
        a = s["w"] * t + s["ph"]
        xc = sv_road_x(s["y"])
        z = sv_surface_z(s["y"]) + 0.72
        c = Vector((xc, s["y"], z))
        d = Vector((math.cos(a), math.sin(a), 0.0))
        return c, d, a

    def train_chain(self, t):
        """locomotive + 3 wagons ke sphere chain (x-direction mein chalti hai)."""
        tr = self.train
        if tr["t_arrive"] is None:
            return []
        xc = sv_road_x(SV_CROSS_Y)
        xh = tr["speed"] * (t - tr["t_arrive"])
        out = []
        n = int(tr["length"] / 3.2)
        for i in range(n):
            x = xh - 1.6 - i * 3.2
            r = 2.0 if i < 6 else 1.55
            out.append((Vector((xc + x, SV_CROSS_Y, sv_road_h(SV_CROSS_Y) + r + 0.15)), Vector((tr["speed"], 0, 0)), r))
        return out

    # --- helpers
    def add_impulse(self, veh, p_local, j):
        veh.frame_imp += j
        if veh.frame_imp_pt is None:
            veh.frame_imp_pt = Vector((0, 0, 0))
        veh.frame_imp_pt += p_local * j

    def contact(self, veh, pw, vp, c, R_s, vc, mass_s, F, T, k_scale=1.0):
        """vehicle point vs sphere (R_s radius). returns reaction force on sphere or None"""
        d = pw - c
        dist = d.length
        rp = 0.14
        if dist >= R_s + rp or dist < 1e-6:
            return None
        n = d / dist
        pen = R_s + rp - dist
        meff = veh.m if mass_s is None else veh.m * mass_s / (veh.m + mass_s)
        k = veh.m * 1900.0 * k_scale
        cd = 2 * 0.32 * math.sqrt(k * meff / 6.0)
        vn = (vp - vc).dot(n)
        fmag = max(0.0, k * pen - cd * vn)
        f = n * fmag
        F += f
        T += (pw - veh.pos).cross(f)
        return f

    # --- main step
    def step(self):
        dt = self.dt
        t = self.t
        vehs = [v for v in self.veh if not v.asleep and not v.gone]
        sub_ai = (self.step_i % 4 == 0)
        lead = max((v for v in vehs if not v.dead), key=lambda v: v.pos.y, default=None)

        # triggers
        if lead:
            if not self.trig["train"] and lead.pos.y > SV_CROSS_Y - 75:
                self.trig["train"] = True
                self.train["t_arrive"] = t + 3.4
                self.train_hist.append(self.train["t_arrive"])
                ta, L, sp = self.train["t_arrive"], self.train["length"], self.train["speed"]
                self.train["state"] = lambda tt, ta=ta, L=L, sp=sp: ((tt > ta - 7.0) and (tt < ta + (L + 14) / sp), sp * (tt - ta))
            if not self.trig["boulders"] and lead.pos.y > SV_HILL[0] - 45:
                self.trig["boulders"] = True
                kinds = [(1.9, 900.0, "ball"), (1.35, 1500.0, "rock"), (1.9, 900.0, "ball"), (1.5, 1700.0, "rock"), (1.9, 900.0, "ball")]
                for i, (R, m, kind) in enumerate(kinds):
                    ox = self.rnd.uniform(-4.5, 4.5)
                    self._pending_boulders.append({"t": t + 0.5 + i * 1.35, "R": R, "m": m, "kind": kind, "ox": ox})
        for pb in list(self._pending_boulders):
            if t >= pb["t"]:
                y0 = SV_HILL[1] + 6.0
                x0 = sv_road_x(y0) + pb["ox"]
                b = {"pos": Vector((x0, y0, sv_ground(x0, y0) + pb["R"] + 0.1)), "vel": Vector((0, -7.0, 0)), "R": pb["R"], "m": pb["m"],
                     "kind": pb["kind"], "q": Quaternion((1, 0, 0, 0)), "log": [], "t0": t}
                self.balls.append(b)
                self._pending_boulders.remove(pb)

        # kinematic obstacle states (frame ke liye ek baar)
        spheres = []   # (c, vel, R, mass or None, ball ref)
        for p in self.pend:
            pos, vel, _ = self.pend_state(p, t)
            spheres.append((pos, vel, p["R"], None, None))
        for (pos, vel, r) in self.train_chain(t):
            spheres.append((pos, vel, r, None, None))
        for b in self.balls:
            if not b.get("retired"):
                spheres.append((b["pos"], b["vel"], b["R"], b["m"], b))
        segs = []
        for s in self.sweepers:
            c, d, a = self.sweeper_state(s, t)
            segs.append((c, d, s["half"], s["r"], s["w"]))
        ball_force = {id(b): Vector((0, 0, 0)) for b in self.balls if not b.get("retired")}

        for veh in vehs:
            R = veh.R()
            F = Vector((0, 0, -G_ACC * veh.m))
            T = Vector((0, 0, 0))
            if sub_ai or not hasattr(veh, "_ai"):
                veh._ai = drive_vehicle(veh, t, self)
            steer, f_drive, spd = veh._ai
            veh.steer += (steer - veh.steer) * min(1.0, 8.0 * dt)
            up_c = R @ Vector((0, 0, 1))
            fwd0 = R @ Vector((0, -1, 0))
            k_w = veh.m * G_ACC / (4 * 0.10)
            c_w = 2 * 0.55 * math.sqrt(k_w * veh.m / 4)
            n_contact = 0
            # pass 1: geometry (suspension length, contact)
            geo = []
            for wd in veh.wheels:
                a_w = veh.to_world(wd["attach"], R)
                L0 = wd["L"]
                cc = a_w - up_c * L0
                gz = sv_ground(cc.x, cc.y)
                n = sv_normal(cc.x, cc.y)
                dd = (cc - Vector((cc.x, cc.y, gz))).dot(n)
                un = max(0.35, up_c.dot(n))
                Lraw = L0 + (dd - wd["r"]) / un
                L = min(0.46, max(0.07, Lraw))
                contact = Lraw < 0.46
                dLr = (Lraw - wd.get("Lraw", Lraw)) / dt
                wd["Lraw"] = Lraw
                wd["L"] = L
                geo.append((wd, cc, n, Lraw, L, contact, dLr))
            # anti-roll bar: aage/peeche ke jode ka compression difference
            comp = [0.35 - g[4] for g in geo]
            arb = [0.0] * len(geo)
            for i in range(len(geo)):
                for j in range(i + 1, len(geo)):
                    wi, wj = geo[i][0], geo[j][0]
                    if wi["front"] == wj["front"] and abs(wi["attach"].x - wj["attach"].x) > 0.5:
                        d_ = 0.55 * k_w * (comp[i] - comp[j])
                        arb[i] += d_
                        arb[j] -= d_
            # pass 2: forces
            for gi, (wd, cc, n, Lraw, L, contact, dLr) in enumerate(geo):
                if contact:
                    n_contact += 1
                    cp = cc - n * wd["r"]
                    fs = k_w * (0.35 - L) - c_w * dLr + arb[gi]
                    if Lraw < 0.07:
                        fs += k_w * 14.0 * (0.07 - Lraw) - c_w * 3.0 * min(0.0, dLr)
                    N = max(0.0, min(fs, veh.m * G_ACC * 6.0))
                    rwp = cp - veh.pos
                    vcp = veh.point_vel(rwp)
                    fd = fwd0
                    if wd["front"]:
                        fd = Quaternion(up_c, veh.steer) @ fwd0
                    f_dir = fd - n * fd.dot(n)
                    if f_dir.length < 1e-4:
                        f_dir = Vector((0, 1, 0))
                    f_dir.normalize()
                    s_dir = n.cross(f_dir)
                    v_lon = vcp.dot(f_dir)
                    v_lat = vcp.dot(s_dir)
                    on_road = abs(cc.x - sv_road_x(cc.y)) < sv_half(cc.y) + 0.2
                    mu = 1.15 if on_road else 0.62
                    Fy = -mu * N * math.tanh(v_lat / 0.55)
                    Fx = f_drive - 0.012 * N * math.tanh(v_lon / 0.5) - 0.002 * veh.m * v_lon
                    lim = mu * N
                    rem = math.sqrt(max(0.0, lim * lim - Fy * Fy))
                    Fx = max(-rem, min(rem, Fx))
                    f = n * N + f_dir * Fx + s_dir * Fy
                    F += f
                    T += rwp.cross(f)
                    wd["spin"] += v_lon / wd["r"] * dt
                    wd["omega"] = v_lon / wd["r"]
                else:
                    wd["spin"] += wd.get("omega", 0.0) * dt
                    wd["omega"] = wd.get("omega", 0.0) * (1 - 0.6 * dt)
                wd["contact"] = contact

            # body points: zameen se takrao + obstacles
            hard = 0.0
            for p in veh.pts:
                rw = R @ (p - veh.com)
                pw = veh.pos + rw
                vp = veh.v + veh.w.cross(rw)
                g = sv_ground(pw.x, pw.y)
                if pw.z < g:
                    n = sv_normal(pw.x, pw.y)
                    pen = g - pw.z
                    kb = veh.m * 1500.0
                    cb = 2 * 0.35 * math.sqrt(kb * veh.m / 5.0)
                    vn = vp.dot(n)
                    fn = max(0.0, kb * pen - cb * vn)
                    vt = vp - n * vn
                    ft = -vt / (vt.length + 0.4) * 0.7 * fn
                    f = n * fn + ft
                    F += f
                    T += rw.cross(f)
                    if vn < -3.0:
                        self.add_impulse(veh, p, fn * dt)
                    elif fn > veh.m * 14.0:
                        veh.scrape = t
                for (c, vc, Rr, ms, ref) in spheres:
                    if abs(c.x - veh.pos.x) > Rr + 6.0 or abs(c.y - veh.pos.y) > Rr + 6.0:
                        continue
                    fr = self.contact(veh, pw, vp, c, Rr, vc, ms, F, T, 0.6 if ms is None else 1.0)
                    if fr is not None:
                        self.add_impulse(veh, p, fr.length * dt)
                        if ref is not None:
                            ball_force[id(ref)] -= fr
                for (c, d, hl, rad, om) in segs:
                    if abs(c.y - pw.y) > hl + 2.5:
                        continue
                    tt = max(-hl, min(hl, (pw - c).dot(d)))
                    cp = c + d * tt
                    vseg = Vector((-d.y, d.x, 0)) * (om * tt)
                    fr = self.contact(veh, pw, vp, cp, rad, vseg, None, F, T, 1.4)
                    if fr is not None:
                        self.add_impulse(veh, p, fr.length * dt)

            # gaadi-gaadi takrao
            for other in vehs:
                if other is veh or id(other) < id(veh):
                    continue
                if (other.pos - veh.pos).length > 9.0:
                    continue
                Ro = other.R()
                for sa in veh.vs:
                    pa = veh.pos + R @ (sa - veh.com)
                    for sb in other.vs:
                        pb = other.pos + Ro @ (sb - other.com)
                        d = pa - pb
                        dist = d.length
                        rr = veh.vr + other.vr
                        if dist < rr and dist > 1e-6:
                            n = d / dist
                            pen = rr - dist
                            meff = veh.m * other.m / (veh.m + other.m)
                            k = meff * 2400.0
                            cd = 2 * 0.3 * math.sqrt(k * meff / 3)
                            vrel = (veh.point_vel(pa - veh.pos) - other.point_vel(pb - other.pos)).dot(n)
                            fm = max(0.0, k * pen - cd * vrel)
                            f = n * fm
                            F += f
                            T += (pa - veh.pos).cross(f)
                            other._extra_F = getattr(other, "_extra_F", Vector((0, 0, 0))) - f
                            other._extra_T = getattr(other, "_extra_T", Vector((0, 0, 0))) - (pb - other.pos).cross(f)
                            self.add_impulse(veh, sa, fm * dt)
                            self.add_impulse(other, sb, fm * dt)
            if hasattr(veh, "_extra_F"):
                F += veh._extra_F
                T += veh._extra_T
                veh._extra_F = Vector((0, 0, 0))
                veh._extra_T = Vector((0, 0, 0))

            # paani: sink + drag
            in_gorge = SV_BRIDGE[0] < veh.pos.y < SV_BRIDGE[1]
            if in_gorge and veh.pos.z < SV_SEA_Z + 0.3:
                veh.v *= (1 - 2.6 * dt)
                veh.w *= (1 - 2.2 * dt)
                F += Vector((0, 0, veh.m * G_ACC * 0.55))
                if veh.dead is None:
                    veh.dead = (t, "water")
                    self.fx["splashes"].append((t, Vector((veh.pos.x, veh.pos.y, SV_SEA_Z)), min(1.0, abs(veh.v.z) / 12.0 + 0.3)))
            # integrate
            veh.v += F / veh.m * dt
            Rm = R
            Iw_inv = Rm @ Matrix.Diagonal((1 / veh.I.x, 1 / veh.I.y, 1 / veh.I.z)) @ Rm.transposed()
            Iw = Rm @ Matrix.Diagonal((veh.I.x, veh.I.y, veh.I.z)) @ Rm.transposed()
            if n_contact >= 2:                         # suspension/tyre ki roll+pitch damping
                wl = Rm.transposed() @ veh.w
                T -= Rm @ Vector((veh.I.x * 2.6 * wl.x, veh.I.y * 3.4 * wl.y, veh.I.z * 1.1 * wl.z))
            veh.w += Iw_inv @ (T - veh.w.cross(Iw @ veh.w)) * dt
            veh.w *= (1 - 0.05 * dt)
            veh.pos += veh.v * dt
            ww = veh.w.length
            if ww > 1e-7:
                veh.q = (Quaternion(veh.w / ww, ww * dt) @ veh.q).normalized()
            veh.n_contact = n_contact
            veh.up_z = up_c.z

        # dynamic boulders
        for b in self.balls:
            if b.get("retired"):
                continue
            b["vel"].z -= G_ACC * dt
            b["vel"] += ball_force[id(b)] / b["m"] * dt
            b["pos"] += b["vel"] * dt
            g = sv_ground(b["pos"].x, b["pos"].y)
            if b["pos"].z - b["R"] < g:
                n = sv_normal(b["pos"].x, b["pos"].y)
                b["pos"].z = g + b["R"]
                vn = b["vel"].dot(n)
                if vn < 0:
                    b["vel"] -= n * vn * 1.15
                b["vel"] *= (1 - 0.03 * dt)
            if b["pos"].y < SV_HILL[0] - 100 or b["pos"].z < PIT_Z - 4:
                b["vel"] *= (1 - 0.9 * dt)
            ww = Vector((-b["vel"].y, b["vel"].x, 0.0)) / b["R"]
            if ww.length > 1e-6:
                b["q"] = (Quaternion(ww / ww.length, ww.length * dt) @ b["q"]).normalized()

        for d in self.debris:
            if not d.car.gone:
                d.step(dt)

        # state checks (har frame-equivalent par)
        self.step_i += 1
        self.t += dt
        if self.step_i % 10 == 0:
            self._post(self.t)
            self._sequence_manager(self.t)
        if self.step_i % 2 == 0:
            self._log()

    def _post(self, t):
        for veh in self.veh:
            if veh.asleep or veh.gone:
                continue
            # impact events
            if veh.frame_imp > veh.m * 2.4:
                inten = max(0.08, min(1.0, veh.frame_imp / (veh.m * 15.0)))
                lp = veh.frame_imp_pt / veh.frame_imp
                veh.events.append((t, lp, inten))
                veh.damage += inten * 0.30
                if inten > 0.3:
                    self.fx["sparks"].append((t, veh.to_world(lp), inten))
                if inten > 0.55 and veh.spec.get("detach"):
                    names = [n for n in veh.spec["detach"] if n not in veh.part_state]
                    if names:
                        nm = names[0] if lp.x * 0 == 0 else names[0]
                        pick = self.rnd.choice(names)
                        veh.part_state[pick] = t
                        self.fx["detach"].append((t, veh, pick, lp, inten))
            veh.frame_imp = 0.0
            veh.frame_imp_pt = None
            # death / finish
            if veh.finished is None and veh.pos.y > SV_FINISH_Y and (veh.dead is None or veh.dead[1] in ("flipped", "wrecked")):
                veh.finished = t
                veh.dead = None
            if veh.dead is None and veh.finished is None:
                if not (abs(veh.up_z) < 0.38 or veh.up_z < 0.0):
                    veh.flip_t = max(0.0, veh.flip_t - 0.02)
                if veh.pos.z < PIT_Z + 3.5 and (sv_in_pit(veh.pos.y) or veh.pos.z < PIT_Z + 1.5):
                    veh.dead = (t, "pit")
                    sp = veh.v.length
                    self.fx["explosions"].append((t + 0.15, Vector((veh.pos.x, veh.pos.y, PIT_Z + 0.6)), min(1.0, sp / 18.0 + 0.2)))
                    veh.events.append((t, Vector((0, 0, veh.spec["size"][2] * .5)), min(1.0, sp / 14.0)))
                    veh.damage += 2.5
                elif veh.damage > 3.4:
                    veh.dead = (t, "wrecked")
                    if veh.damage > 4.0:
                        self.fx["explosions"].append((t + 0.4, veh.pos.copy(), 0.5))
                elif abs(veh.up_z) < 0.38 or veh.up_z < 0.0:
                    veh.flip_t += 0.0416
                    if veh.flip_t > 1.6:
                        veh.dead = (t, "flipped")
                elif veh.pos.y > SV_FINISH_Y and veh.finished is None:
                    veh.finished = t
                if veh.finished is None and veh.t_go + 12 < t and veh.v.length < 0.4 and veh.dead is None:
                    st = target_speed(veh, veh.pos.y, t, self)
                    if st > 3.0:
                        veh.stop_t += 0.0416
                        if veh.stop_t > 6.0:
                            veh.dead = (t, "stuck")
                    else:
                        veh.stop_t = 0.0
            if veh.dead and veh.dead[1] in ("wrecked", "flipped", "stuck", "pit") and not hasattr(veh, "fire_t") and veh.damage > 1.8:
                veh.fire_t = t + 0.7
                self.fx["fires"].append((veh.fire_t, veh))

    def _sequence_manager(self, t):
        if not self.sequential or self.active is None:
            return
        v = self.order[self.active]
        if v.done_t is None:
            fin_done = v.finished is not None and v.v.length < 1.0 and t > v.finished + 2.5
            dead_done = v.dead is not None and v.v.length < 1.2 and t > v.dead[0] + 3.5
            if fin_done or dead_done or t > v.t_go + SV_RUN_MAX:
                v.done_t = t
                if v.dead is None and v.finished is None:
                    v.dead = (t, "timeout")
        if v.done_t is not None and t > v.done_t + 5.0:
            v.gone, v.gone_t = True, t
            self.trig = {"train": False, "boulders": False}
            self._pending_boulders = []
            for b in self.balls:
                if not b.get("retired"):
                    b["retired"], b["t_end"] = True, t
            self.active += 1
            if self.active < len(self.order):
                n = self.order[self.active]
                n.asleep = False
                n.t_go = t + 3.5
            else:
                self.active = None

    def _log(self):
        self.log_t.append(self.t)
        for veh in self.veh:
            if veh.gone:
                continue
            veh.log.append((veh.pos.copy(), veh.q.copy(), tuple(w["L"] for w in veh.wheels), veh.steer,
                            tuple(w["spin"] for w in veh.wheels)))
        for b in self.balls:
            if not b.get("retired"):
                b["log"].append((self.t, b["pos"].copy(), b["q"].copy()))
        for d in self.debris:
            if not d.car.gone:
                d.log.append((self.t, d.pos.copy(), d.q.copy()))

    def spawn_debris_pending(self):
        """_post ke detach events ko Debris bodies mein badlo (turant)."""
        for (t, veh, pick, lp, inten) in self.fx["detach"]:
            if getattr(veh, "_deb_done", None) is None:
                veh._deb_done = set()
            if pick in veh._deb_done:
                continue
            veh._deb_done.add(pick)
            part = veh.spec["parts"][pick]
            R = veh.R()
            wp = veh.to_world(part["center"], R)
            vel = veh.v + veh.w.cross(wp - veh.pos) + (R @ Vector((part["center"].x, 0, 0))).normalized() * (3 + 5 * inten) + Vector((0, 0, 2 + 3 * inten))
            wv = Vector((self.rnd.uniform(-6, 6), self.rnd.uniform(-6, 6), self.rnd.uniform(-6, 6)))
            d = Debris(pick, wp, veh.q, vel, wv, part["size"], mass=max(25.0, veh.m * 0.02))
            d.t0 = t
            d.car = veh
            self.debris.append(d)
        self.fx["detach"] = [x for x in self.fx["detach"] if False]

    def run(self, t_max=130.0, verbose=True):
        t_last = -1
        while self.t < t_max:
            self.step()
            if self.step_i % 10 == 0:
                self.spawn_debris_pending()
                if self.sequential:
                    if self.active is None:
                        break
                else:
                    done = all((v.dead or v.finished) and v.v.length < 1.0 for v in self.veh)
                    if done and self.t > 20:
                        break
                    fins = [v.finished for v in self.veh if v.finished]
                    if fins and self.t > min(fins) + 24.0:
                        break
                if verbose and int(self.t) != t_last and int(self.t) % 10 == 0:
                    t_last = int(self.t)
                    print(TAG, f"sim t={self.t:5.1f}s", " ".join(f"{v.name[:5]}:y{v.pos.y:6.0f}" for v in self.veh if not v.asleep and not v.gone), flush=True)
        return self.t




# ---------------------------------------------------------------- vehicle discovery (cars/*.glb)
def _md5(path):
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def import_glb(path):
    """glb import karo, naye objects ki list lauta do (fail ho to None)."""
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=str(path))
    except Exception as e:  # noqa
        log("import fail:", Path(path).name, str(e)[:80])
        return None
    return [o for o in bpy.data.objects if o not in before]


def bbox_of(objs):
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


DETACH_KEYS = ("Door", "Tailgate", "Rear_Door", "Spare_Wheel")


def discover_vehicles(sc):
    """cars/ ke har asli drivable model (4 pahiye) ko khojo. 'copy' duplicates aur non-vehicles skip."""
    specs, seen = [], set()
    for path in sorted(CARS_DIR.glob("*.glb")):
        if " copy" in path.name.lower():
            log("duplicate skip (copy):", path.name)
            continue
        digest = _md5(path)
        if digest in seen:
            log("duplicate skip (same file):", path.name)
            continue
        seen.add(digest)
        new = import_glb(path)
        if new is None:
            continue
        meshes = [o for o in new if o.type == "MESH"]
        wheels = [o for o in meshes if o.name.startswith("Wheel_") and "Spare" not in o.name]
        if len(wheels) < 4:
            for o in new:
                bpy.data.objects.remove(o, do_unlink=True)
            log("non-drivable asset (surviva mein alag use):", path.name)
            continue
        for o in new:
            if o.type != "MESH":
                bpy.data.objects.remove(o, do_unlink=True)
        meshes = [o for o in bpy.data.objects if o in meshes and o.name in bpy.data.objects]
        bpy.context.view_layer.update()
        M0 = {o: o.matrix_world.copy() for o in meshes}
        for o in meshes:                              # sab ko swatantra karo (parenting nahi)
            o.parent = None
            o.matrix_world = M0[o]
            for c in list(o.users_collection):
                if c != sc.collection:
                    c.objects.unlink(o)
            if o.name not in sc.collection.objects:
                sc.collection.objects.link(o)
        bpy.context.view_layer.update()
        mn, mx = bbox_of([o for o in meshes if o not in wheels])
        wmn, wmx = bbox_of(meshes)
        size = (wmx.x - wmn.x, wmx.y - wmn.y, wmx.z - wmn.z)
        wl = []
        ys = [o.matrix_world.translation.y for o in wheels]
        ymid = (min(ys) + max(ys)) / 2
        for o in wheels:
            hub = o.matrix_world.translation.copy()
            r = max(o.dimensions.y, o.dimensions.z) / 2.0
            wl.append({"obj": o, "hub": hub, "r": r, "front": hub.y < ymid, "left": hub.x > 0})
        wl.sort(key=lambda d: (not d["front"], d["hub"].x))
        body = max([o for o in meshes if o not in wheels], key=lambda o: len(o.data.vertices))
        parts, detach = {}, []
        for o in meshes:
            if o in wheels:
                continue
            ctr = (o.matrix_world @ (sum((Vector(c) for c in o.bound_box), Vector()) / 8.0))
            if any(k in o.name for k in DETACH_KEYS):
                parts[o.name] = {"obj": o, "center": Vector((ctr.x, ctr.y, ctr.z)), "size": tuple(o.dimensions)}
                detach.append(o.name)
        ywheel = sum(ys) / 4
        zr = sum(d["r"] for d in wl) / 4
        spec = {
            "name": path.stem, "file": path.name, "size": size, "meshes": meshes, "wheels": wl, "body": body,
            "M0": M0, "parts": parts, "detach": detach,
            "com": (0.0, ywheel * 0.9, zr + 0.10 * size[2]),
        }
        specs.append(spec)
        log(f"vehicle: {path.name:32s} size=({size[0]:.2f},{size[1]:.2f},{size[2]:.2f}) wheels={len(wl)} detachable={detach}")
    return specs




# ================================================================ SURVIVAL: 3D WORLD BUILDERS
_PRIM = {}


def prim_mesh(kind, mat):
    key = (kind, mat.name)
    if key in _PRIM:
        return _PRIM[key]
    bm = bmesh.new()
    if kind == "box":
        bmesh.ops.create_cube(bm, size=1.0)
    elif kind == "cyl":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=0.5, radius2=0.5, depth=1.0)
    elif kind == "sphere":
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.5)
    me = bpy.data.meshes.new(f"P_{kind}_{mat.name}")
    bm.to_mesh(me)
    bm.free()
    if kind != "box":
        for p in me.polygons:
            p.use_smooth = True
    me.materials.append(mat)
    _PRIM[key] = me
    return me


def prim(kind, name, loc, size, mat, rot=(0.0, 0.0, 0.0), coll=None, parent=None):
    o = bpy.data.objects.new(name, prim_mesh(kind, mat))
    link(o, coll)
    o.location = loc
    o.scale = size
    o.rotation_euler = rot
    if parent is not None:
        o.parent = parent
    return o


def sv_materials():
    M = {}
    M["concrete"] = mat_basic("SV_Concrete", (0.20, 0.20, 0.195), rough=0.9)
    M["concrete_dark"] = mat_basic("SV_ConcreteDark", (0.30, 0.30, 0.31), rough=0.9)
    M["steel"] = mat_basic("SV_Steel", (0.62, 0.64, 0.66), metallic=0.95, rough=0.32)
    M["steel_dark"] = mat_basic("SV_SteelDark", (0.12, 0.12, 0.13), metallic=0.8, rough=0.4)
    M["red"] = mat_basic("SV_Red", (0.80, 0.03, 0.03), rough=0.35, coat=0.6)
    M["white"] = mat_basic("SV_White", (0.70, 0.70, 0.70), rough=0.5)
    M["yellow"] = mat_basic("SV_Yellow", (0.98, 0.72, 0.02), rough=0.45)
    M["black"] = mat_basic("SV_Black", (0.02, 0.02, 0.025), rough=0.6)
    M["blue"] = mat_basic("SV_Blue", (0.02, 0.12, 0.65), rough=0.4, coat=0.5)
    M["rubber"] = mat_basic("SV_Rubber", (0.025, 0.025, 0.025), rough=0.8)
    M["wood"] = mat_basic("SV_Wood", (0.33, 0.20, 0.10), rough=0.9)
    M["orange"] = mat_basic("SV_Orange", (0.95, 0.35, 0.02), rough=0.5)
    M["asphalt_dark"] = mat_basic("SV_PadAsphalt", (0.20, 0.20, 0.21), rough=0.85)
    g = new_mat("SV_Glass")
    b = g.node_tree.nodes.get("Principled BSDF")
    setin(b, "Base Color", (0.35, 0.55, 0.65, 1))
    setin(b, "Roughness", 0.03)
    setin(b, "Transmission Weight", 0.95)
    setin(b, "IOR", 1.45)
    M["glass"] = g
    # hazard stripes (peela/kaala tirchi patti)
    h = new_mat("SV_Hazard")
    nt = h.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    setin(bsdf, "Roughness", 0.5)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wv = nt.nodes.new("ShaderNodeTexWave")
    wv.wave_type = "BANDS"
    wv.bands_direction = "DIAGONAL"
    wv.inputs["Scale"].default_value = 1.6
    nt.links.new(tc.outputs["Object"], wv.inputs["Vector"])
    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.interpolation = "CONSTANT"
    cr.color_ramp.elements[0].position = 0.0
    cr.color_ramp.elements[0].color = (0.02, 0.02, 0.02, 1)
    cr.color_ramp.elements[1].position = 0.5
    cr.color_ramp.elements[1].color = (0.98, 0.72, 0.02, 1)
    nt.links.new(wv.outputs["Fac"], cr.inputs["Fac"])
    nt.links.new(cr.outputs[0], bsdf.inputs["Base Color"])
    M["hazard"] = h
    # lava
    lv = new_mat("SV_Lava")
    nt = lv.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 0.35
    n1.inputs["Detail"].default_value = 8.0
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.elements[0].position = 0.42
    cr.color_ramp.elements[0].color = (0.02, 0.01, 0.01, 1)
    cr.color_ramp.elements[1].position = 0.55
    cr.color_ramp.elements[1].color = (1.0, 0.30, 0.03, 1)
    nt.links.new(n1.outputs["Fac"], cr.inputs["Fac"])
    nt.links.new(cr.outputs[0], bsdf.inputs["Base Color"])
    nt.links.new(cr.outputs[0], bsdf.inputs["Emission Color"])
    setin(bsdf, "Emission Strength", 4.0)
    M["lava"] = lv
    lm = new_mat("SV_lamp_dim")
    bb = lm.node_tree.nodes.get("Principled BSDF")
    setin(bb, "Base Color", (0.9, 0.9, 0.85, 1))
    setin(bb, "Emission Color", (1.0, 0.95, 0.85, 1))
    setin(bb, "Emission Strength", 3.0)
    M["lamp_dim"] = lm
    for nm, col, st in (("lamp_green", (0.1, 1.0, 0.2), 25.0), ("lamp_amber", (1.0, 0.55, 0.05), 25.0),
                        ("lamp_red", (1.0, 0.04, 0.02), 30.0), ("lamp_white", (1.0, 0.95, 0.85), 18.0)):
        m = new_mat("SV_" + nm)
        b = m.node_tree.nodes.get("Principled BSDF")
        setin(b, "Base Color", (*col, 1))
        setin(b, "Emission Color", (*col, 1))
        setin(b, "Emission Strength", st)
        M[nm] = m
    return M


def sv_ys(y0, y1):
    """adaptive y-samples: bumps/ramps par dense, baaki jagah dheela."""
    ys, y = [], y0
    while y < y1:
        ys.append(y)
        st = 3.0
        for by, _ in SV_BUMPS:
            if abs(y - by) < 3.2:
                st = 0.18
        for a, b, _ in (SV_RAMP2, SV_LAND2, SV_RAMP7):
            if a - 2.0 < y < b + 2.0:
                st = min(st, 0.6)
        if abs(y - SV_CROSS_Y) < 4.0:
            st = min(st, 0.3)
        if SV_BRIDGE[0] - 12 < y < SV_BRIDGE[0] + 8 or SV_BRIDGE[1] - 8 < y < SV_BRIDGE[1] + 12:
            st = min(st, 1.0)
        if 480 < y < 700 or y > 1000:
            st = min(st, 2.0)
        y += st
    ys.append(y1)
    return ys


def sv_strip(name, ys, u_fn, mat, z_off=0.0, ncols=1):
    """road ke saath chalti hui patti: u_fn(y) -> (u0, u1)."""
    verts, faces = [], []
    for y in ys:
        u0, u1 = u_fn(y)
        for k in range(ncols + 1):
            u = u0 + (u1 - u0) * k / ncols
            verts.append((sv_road_x(y) + u, y, sv_surface_z(y) + z_off))
    nc = ncols + 1
    for j in range(len(ys) - 1):
        for i in range(ncols):
            a = j * nc + i
            faces.append((a, a + 1, a + nc + 1, a + nc))
    return mesh_obj(name, verts, faces, mat)


def road_segments():
    return [(-140.0, SV_PIT2[0]), (SV_PIT2[1], SV_PIT7[0]), (SV_PIT7[1], 1150.0)]


def build_sv_terrain(sc):
    xs, x = [], -440.0
    while x <= 440:
        xs.append(x)
        x += 2.2 if abs(x) < 80 else (5.0 if abs(x) < 170 else 14.0)
    ys, y = [], -150.0
    edges = [SV_PIT2[0], SV_PIT2[1], SV_PIT7[0], SV_PIT7[1]]
    while y <= 1320:
        ys.append(y)
        near = min(abs(y - e) for e in edges)
        y += 0.4 if near < 2.5 else (2.2 if y < 1150 else 6.0)
    nx = len(xs)
    verts = [(x, y, sv_terrain_h(x, y)) for y in ys for x in xs]
    faces = []
    for j in range(len(ys) - 1):
        for i in range(nx - 1):
            a = j * nx + i
            faces.append((a, a + 1, a + nx + 1, a + nx))
    o = mesh_obj("SV_Terrain", verts, faces, mat_terrain())
    log("survival terrain verts:", len(verts))
    return o


def build_sv_road(sc, M):
    asphalt = tex_mat("SV_Asphalt", "asphalt_02", 0.45, tint=(1.55, 1.6, 1.7)) or M["concrete_dark"]
    gravel = tex_mat("SV_Gravel", "gravel_road", 0.3) or M["concrete"]
    white = mat_basic("SV_PaintWhite", (0.86, 0.87, 0.88), rough=0.55)
    yellow = mat_basic("SV_PaintYellow", (0.95, 0.72, 0.03), rough=0.5)
    for (a, b) in road_segments():
        ys = sv_ys(a, b)
        sv_strip("Road", ys, lambda y: (-sv_half(y), sv_half(y)), asphalt, ncols=10)
        sv_strip("ShoulderL", ys, lambda y: (-sv_half(y) - 1.9, -sv_half(y)) if sv_half(y) > 7 else (0, 0), gravel, -0.012, 2)
        sv_strip("ShoulderR", ys, lambda y: (sv_half(y), sv_half(y) + 1.9) if sv_half(y) > 7 else (0, 0), gravel, -0.012, 2)
        sv_strip("EdgeL", ys, lambda y: (-sv_half(y) + 0.45, -sv_half(y) + 0.72), white, 0.014)
        sv_strip("EdgeR", ys, lambda y: (sv_half(y) - 0.72, sv_half(y) - 0.45), white, 0.014)
        # beech ki peeli dashed line
        y = a + 1.0
        while y < b - 4:
            if sv_half(y) > 7 and not any(abs(y - by) < 4 for by, _ in SV_BUMPS):
                sv_strip("Dash", sv_ys(y, y + 3.0), lambda yy: (-0.11, 0.11), yellow, 0.014)
            y += 9.0
    # speed-bump stripes (peela/kaala)
    for by, bh in SV_BUMPS:
        for k, x0 in enumerate([(-SV_HALF) + i * 1.9 for i in range(8)]):
            mt = M["yellow"] if k % 2 == 0 else M["black"]
            ys = [by - 1.5 + 0.1 * i for i in range(31)]
            sv_strip("BumpStripe", ys, lambda y, x0=x0: (x0 + 0.04, x0 + 1.86) if sv_half(y) > 7 else (0, 0), mt, 0.016)
    # ramp ke chevron/hazard stripes
    for (a, b, _h) in (SV_RAMP2, SV_RAMP7):
        ys = [a + (b - a) * i / 24 for i in range(25)]
        for k, x0 in enumerate([(-SV_HALF) + i * 3.8 for i in range(4)]):
            sv_strip("RampStripe", ys, lambda y, x0=x0: (x0 + 0.1, x0 + 3.7), M["hazard"], 0.02)


def build_sv_pits(sc, M):
    """khaai ke kinare: hazard rim + lava aur railing."""
    for (a, b) in (SV_PIT2, SV_PIT7):
        yc = (a + b) / 2
        xc = sv_road_x(yc)
        depth = sv_road_h(yc) - PIT_Z
        w = 2 * SV_HALF + 6.0
        prim("box", "LavaPit", (xc, yc, PIT_Z + 0.25), (130.0, (b - a) + 0.2, 0.2), M["lava"])
        for ye, sgn in ((a, -1), (b, 1)):
            z_top = sv_surface_z(ye - sgn * 0.5)
            prim("box", "PitRim", (xc, ye + sgn * 0.0, z_top + 0.07), (w, 0.7, 0.16), M["hazard"])
            prim("box", "PitWall", (xc, ye + sgn * 0.25, (z_top + PIT_Z) / 2), (w, 0.5, z_top - PIT_Z), M["concrete_dark"])
        light = bpy.data.lights.new("PitGlow", "POINT")
        light.energy = 18000
        light.color = (1.0, 0.35, 0.08)
        light.shadow_soft_size = 3.0
        lo = link(bpy.data.objects.new("PitGlow", light))
        lo.location = (xc, yc, PIT_Z + 4.0)


def build_sv_water_and_bridge(sc, M):
    water = mat_basic("SV_Sea", (0.03, 0.27, 0.52), rough=0.05, spec=0.8)
    b = water.node_tree.nodes.get("Principled BSDF")
    setin(b, "Emission Color", (0.01, 0.18, 0.50, 1.0))
    setin(b, "Emission Strength", 0.15)
    nz = water.node_tree.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 0.12
    bump = water.node_tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.2
    water.node_tree.links.new(nz.outputs["Fac"], bump.inputs["Height"])
    water.node_tree.links.new(bump.outputs[0], b.inputs["Normal"])
    y0, y1 = SV_BRIDGE[0] - 25, SV_BRIDGE[1] + 25
    mesh_obj("SV_Sea", [(-900, y0, SV_SEA_Z), (900, y0, SV_SEA_Z), (900, y1, SV_SEA_Z), (-900, y1, SV_SEA_Z)], [(0, 1, 2, 3)], water, smooth_shade=False)
    # deck ke neeche beam + piers
    steel = mat_basic("SV_BridgeSteel", (0.36, 0.07, 0.06), metallic=0.35, rough=0.4)
    ya, yb = SV_BRIDGE[0] + 4, SV_BRIDGE[1] - 4
    n = int((yb - ya) / 6)
    for i in range(n + 1):
        y = ya + (yb - ya) * i / n
        xc = sv_road_x(y)
        zs = sv_surface_z(y)
        prim("box", "DeckBeam", (xc, y, zs - 0.55), (10.4, 1.0, 0.8), M["concrete"])
    for i in range(0, n + 1, 4):
        y = ya + (yb - ya) * i / n
        xc = sv_road_x(y)
        zs = sv_surface_z(y)
        prim("cyl", "Pier", (xc, y, (zs - 1.0 + SV_SEA_Z - 8) / 2), (1.6, 1.6, zs - 1.0 - (SV_SEA_Z - 8)), M["concrete"])
    # arches (2 spans x 2 sides)
    for (s0, s1) in ((SV_BRIDGE[0] + 6, (SV_BRIDGE[0] + SV_BRIDGE[1]) / 2), ((SV_BRIDGE[0] + SV_BRIDGE[1]) / 2, SV_BRIDGE[1] - 6)):
        L = s1 - s0
        rise = 13.0
        for side in (-1, 1):
            cu = bpy.data.curves.new("Arch", "CURVE")
            cu.dimensions = "3D"
            cu.bevel_depth = 0.3
            cu.bevel_resolution = 3
            sp = cu.splines.new("POLY")
            N = 30
            sp.points.add(N)
            for i in range(N + 1):
                t = i / N * 2 - 1
                y = (s0 + s1) / 2 + t * L / 2
                sp.points[i].co = (sv_road_x(y) + side * 5.05, y, sv_surface_z(y) + 0.3 + rise * (1 - t * t), 1)
            cu.materials.append(steel)
            link(bpy.data.objects.new("BridgeArch", cu))
            for i in range(1, 14):
                t = i / 14 * 2 - 1
                y = (s0 + s1) / 2 + t * L / 2
                hh = rise * (1 - t * t)
                prim("cyl", "Hanger", (sv_road_x(y) + side * 5.05, y, sv_surface_z(y) + 0.3 + hh / 2), (0.09, 0.09, hh), steel)
        for i in (4, 7, 10):
            t = i / 14 * 2 - 1
            y = (s0 + s1) / 2 + t * L / 2
            prim("box", "Brace", (sv_road_x(y), y, sv_surface_z(y) + 0.3 + rise * (1 - t * t)), (10.4, 0.14, 0.14), steel)
    # railing posts (dikhne wali, collision nahi)
    y = SV_BRIDGE[0] + 3
    while y < SV_BRIDGE[1] - 3:
        for side in (-1, 1):
            prim("box", "RailPost", (sv_road_x(y) + side * 4.85, y, sv_surface_z(y) + 0.45), (0.12, 0.12, 0.9), M["steel"])
        y += 5.0


def build_sv_station(sc, M):
    """Petrol station: canopy, pumps, shop, sign pole, cones - sab procedural, koi text nahi."""
    slab = M["concrete"]
    prim("box", "StationSlab", (0.0, -26.0, 0.0), (44.0, 70.0, 0.12), slab)
    red, white = M["red"], M["white"]
    # canopy
    cz, cy0, cy1 = 5.8, -44.0, -4.0
    prim("box", "CanopyRoof", (0.0, (cy0 + cy1) / 2, cz), (22.0, cy1 - cy0, 0.55), white)
    prim("box", "CanopyBand", (0.0, (cy0 + cy1) / 2, cz - 0.1), (22.4, cy1 - cy0 + 0.4, 0.28), red)
    for sx in (-9.5, 9.5):
        for yy in (cy0 + 2.0, (cy0 + cy1) / 2, cy1 - 2.0):
            prim("box", "CanopyPillar", (sx, yy, cz / 2), (0.7, 0.7, cz), M["steel"])
    for xx in (-6.0, 0.0, 6.0):
        for yy in (-12.0, -24.0, -36.0):
            prim("box", "CanopyLight", (xx, yy, cz - 0.45), (1.6, 3.2, 0.06), M["lamp_dim"])
    # pump islands + pumps
    for yy in (-12.0, -24.0, -36.0):
        prim("box", "Island", (0.0, yy, 0.14), (1.6, 5.2, 0.3), M["concrete_dark"])
        for dy in (-1.2, 1.2):
            prim("box", "PumpBody", (0.0, yy + dy, 1.05), (0.65, 0.55, 1.75), red)
            prim("box", "PumpScreen", (0.0, yy + dy, 1.5), (0.5, 0.58, 0.45), M["black"])
            prim("box", "PumpTop", (0.0, yy + dy, 2.0), (0.8, 0.7, 0.14), white)
            prim("cyl", "Hose", (0.34, yy + dy, 0.95), (0.06, 0.06, 1.0), M["rubber"])
            prim("box", "Nozzle", (0.37, yy + dy, 1.5), (0.1, 0.18, 0.2), M["steel_dark"])
    # shop
    prim("box", "Shop", (-21.0, -22.0, 2.1), (13.0, 20.0, 4.2), white)
    prim("box", "ShopRoof", (-21.0, -22.0, 4.35), (13.6, 20.6, 0.35), red)
    prim("box", "ShopGlass", (-14.45, -22.0, 1.7), (0.15, 17.0, 2.6), M["glass"])
    prim("box", "ShopDoorFrame", (-14.4, -22.0, 1.5), (0.2, 0.16, 3.0), M["steel_dark"])
    for yy in (-30.0, -26.0, -18.0, -14.0):
        prim("box", "ShopFrame", (-14.4, yy, 1.7), (0.2, 0.14, 2.7), M["steel_dark"])
    # brand pole (text nahi - sirf peela gola + laal ring)
    prim("cyl", "SignPole", (14.0, -10.0, 5.5), (0.45, 0.45, 11.0), M["steel"])
    prim("cyl", "SignRing", (14.0, -10.0, 11.3), (3.2, 0.45, 3.2), red, rot=(math.pi / 2, 0, 0))
    prim("cyl", "SignDisc", (14.0, -9.72, 11.3), (2.5, 0.2, 2.5), M["lamp_amber"], rot=(math.pi / 2, 0, 0))
    # props: cones, drums, tyres
    rnd = random.Random(5)
    for (x, y) in ((-6, 6), (6, 6), (-3, 14), (3, 14), (10, -46), (-10, -46), (12.5, -2), (-12.5, -2)):
        prim("cyl", "Cone", (x, y, 0.35), (0.55, 0.55, 0.7), M["orange"])
        prim("cyl", "ConeBand", (x, y, 0.45), (0.38, 0.38, 0.1), M["white"])
    for (x, y) in ((16.0, -34.0), (16.8, -34.8), (16.4, -33.2)):
        prim("cyl", "Drum", (x, y, 0.55), (0.75, 0.75, 1.1), M["blue"])
    for k in range(4):
        prim("cyl", "Tyre", (-12.0, -48.0 - 0.0, 0.18 + k * 0.38), (1.0, 1.0, 0.36), M["rubber"])
    # start-line gantry (1 lamp)
    return


def build_sv_gantries(sc, M):
    """Har level ke start par gantry: N lamps jalte hain (1..7). Koi text nahi."""
    starts = [80.0, 205.0, 325.0, 478.0, 622.0, 715.0, 872.0]
    for n, y in enumerate(starts, 1):
        xc = sv_road_x(y)
        z0 = sv_surface_z(y)
        hw = sv_half(y) + 1.6
        prim("box", f"GantryL{n}", (xc - hw, y, z0 + 3.5), (0.7, 0.7, 7.0), M["steel"])
        prim("box", f"GantryR{n}", (xc + hw, y, z0 + 3.5), (0.7, 0.7, 7.0), M["steel"])
        prim("box", f"GantryBeam{n}", (xc, y, z0 + 7.0), (2 * hw + 0.8, 1.0, 1.0), M["steel_dark"])
        prim("box", f"GantryPlate{n}", (xc, y - 0.55, z0 + 7.0), (n * 1.5 + 1.0, 0.1, 0.7), M["black"])
        for k in range(n):
            col = M["lamp_green"] if n < 4 else (M["lamp_amber"] if n < 7 else M["lamp_red"])
            prim("sphere", "GantryLamp", (xc - (n - 1) * 0.65 + k * 1.3, y - 0.62, z0 + 7.0), (0.5, 0.3, 0.5), col)


def build_sv_crossing_and_finish(sc, M, notes):
    """Level crossing (rails + barriers + lights), finish arch, landing pad stands."""
    y = SV_CROSS_Y
    xc = sv_road_x(y)
    z0 = sv_road_h(y)
    # rails
    track_path = CARS_DIR / "railway-track.glb"
    tiles = []
    if track_path.exists():
        new = import_glb(track_path)
        if new:
            base = [o for o in new if o.type == "MESH"][0]
            for o in new:
                if o is not base:
                    bpy.data.objects.remove(o, do_unlink=True)
            base.parent = None
            tiles.append(base)
            for c in list(base.users_collection):
                c.objects.unlink(base)
    n_tiles = 36
    if tiles:
        base = tiles[0]
        for i in range(n_tiles):
            o = bpy.data.objects.new(f"Rail_{i}", base.data)
            link(o)
            o.rotation_euler.z = math.pi / 2
            o.location = (xc - n_tiles * 3.0 + 3.0 + i * 6.0, y, z0 - 0.02)
        bpy.data.objects.remove(base, do_unlink=True)
        notes.append("railway-track.glb: rails")
    else:
        for dy in (-0.72, 0.72):
            prim("box", "Rail", (xc, y + dy, z0 + 0.08), (220.0, 0.1, 0.16), M["steel"])
    prim("box", "Ballast", (xc, y, z0 - 0.25), (230.0, 5.6, 0.35), M["concrete_dark"])
    # crossing lights + barrier arms
    arms = []
    for side in (-1, 1):
        px = xc + side * (SV_HALF + 1.4)
        pole = prim("cyl", "CrossPole", (px, y - 3.0, z0 + 2.0), (0.22, 0.22, 4.0), M["steel"])
        lamps = []
        for k, dx in enumerate((-0.35, 0.35)):
            lamps.append(prim("sphere", "CrossLampRed", (px + dx, y - 3.0 - 0.2, z0 + 3.9), (0.42, 0.3, 0.42), M["lamp_red"]))
        cross1 = prim("box", "Crossbuck", (px, y - 3.0, z0 + 3.2), (1.5, 0.08, 0.2), M["white"], rot=(0, math.radians(35), 0))
        cross2 = prim("box", "Crossbuck", (px, y - 3.0, z0 + 3.2), (1.5, 0.08, 0.2), M["white"], rot=(0, math.radians(-35), 0))
        piv = bpy.data.objects.new("BarrierPivot", None)
        link(piv)
        piv.location = (px, y - 3.0, z0 + 1.1)
        piv.rotation_euler = (0.0, 0.0, 0.0)
        arm = prim("box", "BarrierArm", (-(SV_HALF + 0.4) * side * 0 + 0.0, 0, 0), (0.12, 0.12, 0.12), M["hazard"], parent=piv)
        # arm: x-direction mein road ki taraf phailti hui
        arm.scale = ((SV_HALF + 0.8), 0.14, 0.14)
        arm.location = (-side * (SV_HALF + 0.8) / 2, 0, 0)
        arms.append((piv, side, lamps))
    notes.append("crossing built")
    # finish arch
    yf = SV_FINISH_Y
    xf = sv_road_x(yf)
    zf = sv_surface_z(yf)
    chk_w = mat_basic("SV_ChkW", (0.95, 0.95, 0.95), rough=0.5)
    chk_b = mat_basic("SV_ChkB", (0.02, 0.02, 0.02), rough=0.5)
    hw = SV_HALF + 1.8
    prim("box", "FinishL", (xf - hw, yf, zf + 4.5), (1.0, 1.0, 9.0), M["steel"])
    prim("box", "FinishR", (xf + hw, yf, zf + 4.5), (1.0, 1.0, 9.0), M["steel"])
    nck = 24
    for i in range(nck):
        for r in range(2):
            m = chk_w if (i + r) % 2 == 0 else chk_b
            prim("box", "FinishCheck", (xf - hw + (i + 0.5) * (2 * hw / nck), yf - 0.1, zf + 8.2 + r * 0.7), (2 * hw / nck, 0.4, 0.7), m)
    # finish line (chaukor)
    for i in range(16):
        for r in range(2):
            m = chk_w if (i + r) % 2 == 0 else chk_b
            sv_strip("FinishLine", [yf - 0.9 + r * 0.9, yf + r * 0.9], lambda yy, i=i: (-SV_HALF + i * (2 * SV_HALF / 16), -SV_HALF + (i + 1) * (2 * SV_HALF / 16)), m, 0.02)
    # rang-birange stands (reference wale) pad ke dono taraf
    colors = [(0.95, 0.15, 0.55), (0.05, 0.75, 0.95), (0.10, 0.25, 0.95), (0.95, 0.10, 0.10),
              (0.10, 0.80, 0.20), (0.98, 0.80, 0.05), (0.55, 0.15, 0.85), (0.98, 0.45, 0.05)]
    for side in (-1, 1):
        for i in range(9):
            m = mat_basic(f"SV_Stand{side}_{i}", colors[i % len(colors)], rough=0.45)
            prim("box", "Stand", (xf + side * (SV_HALF + 5.0 + i * 1.1), yf - 6.0, zf + 0.2 + i * 0.42), (1.05, 26.0, 0.5 + i * 0.4), m)
    return arms


# ================================================================ SURVIVAL: obstacle rigs, scatter
def make_cam_clear(cam_lines):
    segs = [(a.x, a.y, b.x, b.y) for (a, b) in cam_lines]

    def blocked(x, y, r=4.0):
        for (ax, ay, bx, by) in segs:
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 < 1e-6 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
            px, py = ax + dx * t, ay + dy * t
            if (x - px) ** 2 + (y - py) ** 2 < r * r:
                return True
            if (x - ax) ** 2 + (y - ay) ** 2 < (r * 2.4) ** 2:
                return True
        return False
    return blocked


def sv_scatter_nature(sc, rnd, focus, cam_lines=()):
    """Trees poori road ke saath; ghaas sirf camera-shots ke aas-paas (focus = [(y0, y1)...])."""
    coll = bpy.data.collections.new("SV_Nature")
    sc.collection.children.link(coll)
    trunk = mat_basic("Bark", (0.30, 0.17, 0.09), rough=0.95)
    pine_leaf = foliage_mat("Pine_Needles", (0.035, 0.20, 0.05), (0.10, 0.42, 0.08), bump=0.6, scale=12.0)
    leafy_leaf = foliage_mat("Leaf_Canopy", (0.14, 0.50, 0.04), (0.45, 0.78, 0.08), bump=0.7, scale=7.0)
    pines = [build_pine_variant(i, trunk, pine_leaf, rnd) for i in range(4)]
    leafies = [build_leafy_variant(i, trunk, leafy_leaf, rnd) for i in range(3)]
    blocked = make_cam_clear(cam_lines) if cam_lines else (lambda x, y, r=4.0: False)
    n, tries = 0, 0
    while n < CFG["sv"]["pines"] and tries < CFG["sv"]["pines"] * 30:
        tries += 1
        y = rnd.uniform(-120, 1180)
        side = rnd.choice((-1, 1))
        u = side * rnd.uniform(sv_half(y) + 11.0, sv_half(y) + 110.0)
        x = sv_road_x(y) + u
        if y < 25 and abs(x) < 46:
            continue
        h = sv_terrain_h(x, y)
        if h < -1.0 or sv_pit_mask(y) > 0.0 or blocked(x, y, 5.5):
            continue
        m = noise.fractal(Vector((x * 0.02 + 5, y * 0.02, 0.0)), 0.5, 2.0, 3)
        if m < -0.1:
            continue
        o = link(bpy.data.objects.new("Pine", rnd.choice(pines)), coll)
        s_ = rnd.uniform(0.7, 1.45)
        o.location = (x, y, h - 0.25)
        o.scale = (s_ * rnd.uniform(0.9, 1.1), s_ * rnd.uniform(0.9, 1.1), s_)
        o.rotation_euler.z = rnd.uniform(0, 6.283)
        n += 1
    nl, tries = 0, 0
    while nl < CFG["sv"]["leafy"] and tries < 4000:
        tries += 1
        y = rnd.uniform(-80, 1100)
        side = rnd.choice((-1, 1))
        u = side * rnd.uniform(sv_half(y) + 9.0, sv_half(y) + 40.0)
        x = sv_road_x(y) + u
        if y < 25 and abs(x) < 46:
            continue
        h = sv_terrain_h(x, y)
        if h < -1.0 or sv_pit_mask(y) > 0.0 or blocked(x, y, 6.5):
            continue
        o = link(bpy.data.objects.new("Leafy", rnd.choice(leafies)), coll)
        s_ = rnd.uniform(0.8, 1.4)
        o.location = (x, y, h - 0.2)
        o.scale = (s_, s_, s_)
        o.rotation_euler.z = rnd.uniform(0, 6.283)
        nl += 1
    # ghaas
    total = CFG["sv"]["grass"]
    if total > 0 and focus:
        gm = grass_mat()
        variants = [build_grass_variant(i, gm, rnd, rnd.choice((9, 12, 15))) for i in range(6)]
        g, tries = 0, 0
        while g < total and tries < total * 30:
            tries += 1
            y0, y1 = rnd.choice(focus)
            y = rnd.uniform(y0, y1)
            side = rnd.choice((-1, 1))
            u = side * (sv_half(y) + 1.9 + rnd.random() ** 1.6 * 28.0)
            x = sv_road_x(y) + u
            h = sv_ground(x, y)
            if h < -0.5 or sv_pit_mask(y) > 0.0 or (y < 25 and abs(x) < 46):
                continue
            patch = noise.noise(Vector((x * 0.09, y * 0.09, 7.0))) * 0.5 + 0.5
            if rnd.random() > 0.5 + 0.6 * patch:
                continue
            o = link(bpy.data.objects.new("Grass", rnd.choice(variants)), coll)
            sc_ = rnd.uniform(0.30, 0.50) * (1.0 + abs(u) / 30.0)
            o.scale = (sc_, sc_, sc_ * rnd.uniform(0.85, 1.4))
            o.rotation_euler.z = rnd.uniform(0, 6.283)
            o.location = (x, y, h - 0.02)
            g += 1
        log("grass tufts:", g)
    # patthar
    r = ASSETS_DIR / "models" / "rock_moss_set_02" / "rock_moss_set_02_2k.gltf"
    if r.exists() and CFG["sv"]["rocks"] > 0:
        rocks = import_variants(r)
        k, tries = 0, 0
        while k < CFG["sv"]["rocks"] and tries < 3000:
            tries += 1
            y = rnd.uniform(-60, 1100)
            u = rnd.choice((-1, 1)) * rnd.uniform(sv_half(y) + 5.0, sv_half(y) + 45.0)
            x = sv_road_x(y) + u
            h = sv_terrain_h(x, y)
            if h < -0.5 or sv_pit_mask(y) > 0.0 or (y < 25 and abs(x) < 46) or blocked(x, y, 4.0):
                continue
            src = rnd.choice(rocks)
            o = link(bpy.data.objects.new("Rock", src.data), coll)
            s_ = rnd.uniform(1.0, 3.2)
            o.scale = (s_, s_, s_)
            o.rotation_euler.z = rnd.uniform(0, 6.283)
            o.location = (x, y, h - 0.15 * s_)
            k += 1
        for t in rocks:
            bpy.data.objects.remove(t, do_unlink=True)


_FOOTBALL_FAILED = False


def soccer_material():
    m = new_mat("SV_SoccerBall")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    setin(b, "Roughness", 0.35)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    vo = nt.nodes.new("ShaderNodeTexVoronoi")
    vo.inputs["Scale"].default_value = 3.2
    nt.links.new(tc.outputs["Object"], vo.inputs["Vector"])
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    nt.links.new(vo.outputs["Color"], bw.inputs[0])
    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.interpolation = "CONSTANT"
    cr.color_ramp.elements[0].color = (0.02, 0.02, 0.02, 1)
    cr.color_ramp.elements[1].position = 0.38
    cr.color_ramp.elements[1].color = (0.96, 0.96, 0.96, 1)
    nt.links.new(bw.outputs[0], cr.inputs["Fac"])
    nt.links.new(cr.outputs[0], b.inputs["Base Color"])
    return m


def make_ball_asset(kind, R, M):
    """football (glb) ya fallback soccer-ball; rock = gltf rock. Returns object (sab frames mein animate hoga)."""
    global _FOOTBALL_FAILED
    if kind == "ball":
        fpath = CARS_DIR / "football-v1-lod0.glb"
        new = import_glb(fpath) if (fpath.exists() and not _FOOTBALL_FAILED) else None
        if new is None:
            _FOOTBALL_FAILED = True
        if new:
            meshes = [o for o in new if o.type == "MESH"]
            if len(meshes) == 1:
                o = meshes[0]
                o.parent = None
                for o2 in new:
                    if o2 is not o:
                        bpy.data.objects.remove(o2, do_unlink=True)
                bpy.context.view_layer.update()
                d = max(o.dimensions)
                s_ = 2 * R / max(d, 1e-3)
                o.scale = (s_, s_, s_)
                o.rotation_mode = "QUATERNION"
                for c in list(o.users_collection):
                    c.objects.unlink(o)
                link(o)
                # glb ke textures (KTX2/basisu) load na hon to procedural soccer-ball material
                bad = [im for im in bpy.data.images if "football" in im.name.lower() and (im.size[0] == 0 or im.size[1] == 0)]
                if bad:
                    o.data.materials.clear()
                    o.data.materials.append(soccer_material())
                    log("football textures load nahi hue -> procedural material")
                return o
            for o2 in new:
                bpy.data.objects.remove(o2, do_unlink=True)
        # fallback: procedural soccer ball
        m = new_mat("SV_SoccerBall")
        nt = m.node_tree
        b = nt.nodes.get("Principled BSDF")
        setin(b, "Roughness", 0.35)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        vo = nt.nodes.new("ShaderNodeTexVoronoi")
        vo.inputs["Scale"].default_value = 3.2
        nt.links.new(tc.outputs["Object"], vo.inputs["Vector"])
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(vo.outputs["Color"], bw.inputs[0])
        cr = nt.nodes.new("ShaderNodeValToRGB")
        cr.color_ramp.interpolation = "CONSTANT"
        cr.color_ramp.elements[0].color = (0.02, 0.02, 0.02, 1)
        cr.color_ramp.elements[1].position = 0.38
        cr.color_ramp.elements[1].color = (0.96, 0.96, 0.96, 1)
        nt.links.new(bw.outputs[0], cr.inputs["Fac"])
        nt.links.new(cr.outputs[0], b.inputs["Base Color"])
        o = prim("sphere", "Football", (0, 0, 0), (2 * R, 2 * R, 2 * R), m)
        o.rotation_mode = "QUATERNION"
        return o
    # rock
    m = mat_basic("SV_BoulderRock", (0.36, 0.34, 0.31), rough=0.95)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
    for v in bm.verts:
        v.co *= 1.0 + 0.28 * noise.noise(v.co * 1.7 + Vector((R, 0, 0)))
    me = bm_to_mesh("BoulderMesh", bm, (m,))
    o = link(bpy.data.objects.new("Boulder", me))
    o.scale = (R, R, R)
    o.rotation_mode = "QUATERNION"
    return o


def build_sv_obstacle_rigs(sc, sim, M):
    rigs = {"pend": [], "sweep": [], "boulders": [], "train": None, "debris_parts": {}}
    # pendulum gantries
    for p in sim.pend:
        xc = sv_road_x(p["y"])
        z0 = sv_surface_z(p["y"])
        hw = SV_HALF + 2.4
        for side in (-1, 1):
            prim("box", "PendPillar", (xc + side * hw, p["y"], z0 + p["z"] / 2), (0.9, 0.9, p["z"] + 0.6), M["steel_dark"])
            prim("box", "PendBrace", (xc + side * (hw - 1.6), p["y"], z0 + p["z"] - 1.0), (0.3, 0.3, 3.2), M["steel_dark"], rot=(0, side * 0.7, 0))
        prim("box", "PendBeam", (xc, p["y"], z0 + p["z"] + 0.4), (2 * hw + 1.0, 1.1, 1.0), M["hazard"])
        rig = bpy.data.objects.new("PendRig", None)
        link(rig)
        rig.location = (xc, p["y"], z0 + p["z"] - 0.0)
        rig.rotation_mode = "XYZ"
        prim("cyl", "Chain", (0, 0, -p["L"] / 2), (0.1, 0.1, p["L"]), M["steel_dark"], parent=rig)
        ball = prim("sphere", "WreckBall", (0, 0, -p["L"]), (2 * p["R"], 2 * p["R"], 2 * p["R"]), M["steel"], parent=rig)
        prim("cyl", "BallBand", (0, 0, -p["L"]), (2 * p["R"] * 1.01, 2 * p["R"] * 1.01, 0.35), M["hazard"], rot=(math.pi / 2, 0, 0), parent=rig)
        rigs["pend"].append((p, rig, z0))
    # bridge sweepers
    for s in sim.sweepers:
        xc = sv_road_x(s["y"])
        z0 = sv_surface_z(s["y"])
        prim("cyl", "SweepHub", (xc, s["y"], z0 + 0.4), (0.9, 0.9, 0.8), M["steel_dark"])
        rig = bpy.data.objects.new("SweepRig", None)
        link(rig)
        rig.location = (xc, s["y"], z0 + 0.72)
        prim("box", "SweepBar", (0, 0, 0), (2 * s["half"], 0.45, 0.45), M["hazard"], parent=rig)
        prim("cyl", "SweepCap", (0, 0, 0), (0.7, 0.7, 0.7), M["red"], parent=rig)
        rigs["sweep"].append((s, rig))
    # boulders / football
    tpl = {}
    for i, b in enumerate(sim.balls):
        key = (b["kind"], round(b["R"], 2))
        if key not in tpl:
            o = make_ball_asset(b["kind"], b["R"], M)
            tpl[key] = o
        else:
            o = tpl[key].copy()
            link(o)
            o.rotation_mode = "QUATERNION"
        rigs["boulders"].append((b, o))
    # train (locomotive + 3 wagons)
    rigs["train"] = build_train(sc, sim)
    return rigs


def build_train(sc, sim):
    path = CARS_DIR / "steam-locomotive.glb"
    if not path.exists():
        return None
    new = import_glb(path)
    if not new:
        return None
    root = bpy.data.objects.new("Train_Root", None)
    link(root)
    meshes = [o for o in new if o.type == "MESH"]
    for o in new:
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.context.view_layer.update()
    M0 = {o: o.matrix_world.copy() for o in meshes}
    drivers = []
    tender = None
    for o in meshes:
        o.parent = None
        o.matrix_world = M0[o]
        for c in list(o.users_collection):
            if c != sc.collection:
                c.objects.unlink(o)
        if o.name not in sc.collection.objects:
            sc.collection.objects.link(o)
        o.parent = root
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = M0[o]
        if o.name.startswith("Driver"):
            drivers.append(o)
        if o.name.startswith("Tender"):
            tender = o
    wagons = []
    if tender is not None:
        for k in range(3):
            w = bpy.data.objects.new(f"Wagon_{k}", tender.data)
            link(w)
            w.parent = root
            w.matrix_parent_inverse = Matrix.Identity(4)
            w.matrix_basis = M0[tender]
            w.location = M0[tender].translation + Vector((0, 7.3 * (k + 1), 0))
            wagons.append(w)
    root.rotation_euler = (0, 0, math.pi / 2)
    ymin = min((M0[o] @ Vector(c)).y for o in meshes for c in o.bound_box)
    log(f"train: {len(meshes)} parts, {len(drivers)} driver wheels, {len(wagons)} wagons")
    return {"root": root, "drivers": drivers, "ymin": ymin, "M0": M0}


# ================================================================ SURVIVAL: timeline + sampling + camera director
def log_sample(logl, tau, t0=0.0, kind="veh"):
    f = (tau - t0) * 120.0
    n = len(logl)
    if n < 2:
        return None
    i = max(0, min(int(math.floor(f)), n - 2))
    a = max(0.0, min(1.0, f - i))
    return i, a


def veh_pose(veh, tau):
    r = log_sample(veh.log, tau)
    if r is None:
        return None
    i, a = r
    p0, q0, L0, s0, sp0 = veh.log[i]
    p1, q1, L1, s1, sp1 = veh.log[i + 1]
    pos = p0.lerp(p1, a)
    q = q0.slerp(q1, a)
    Ls = tuple(l0 + (l1 - l0) * a for l0, l1 in zip(L0, L1))
    spins = tuple(x0 + (x1 - x0) * a for x0, x1 in zip(sp0, sp1))
    if veh.gone_t is not None and tau >= veh.gone_t:
        pos = pos + Vector((0, 0, -400.0))                  # run khatam: gaadi frame se hata do
    return pos, q, Ls, s0 + (s1 - s0) * a, spins


def build_timeline(sim, fps=24):
    T = sim.t
    wins = []
    ev = sorted(((inten, t) for v in sim.veh for (t, lp, inten) in v.events), reverse=True)
    for inten, t in ev:
        if inten < 0.55 or len(wins) >= 5:
            continue
        if all(abs(t - c) > 5.0 for c, _ in wins):
            wins.append((t, 1.0))
    for v in sim.veh:                       # finish aur bade crash ke moments par bhi slow-mo
        if v.finished and all(abs(v.finished - c) > 4.0 for c, _ in wins):
            wins.append((v.finished, 1.0))
        if v.dead and v.dead[1] in ("pit", "water") and all(abs(v.dead[0] - c) > 4.0 for c, _ in wins):
            wins.append((v.dead[0] + 0.2, 1.0))
    # jump apex (L2 / L7): koi bhi gaadi hawa mein unchai par
    for v in sim.veh:
        best, bt = 0.0, None
        for k in range(0, len(v.log), 6):
            pos = v.log[k][0]
            if sv_in_pit(pos.y) or SV_PIT2[0] - 6 < pos.y < SV_PIT2[1] + 6 or SV_PIT7[0] - 8 < pos.y < SV_PIT7[1] + 8:
                h = pos.z - sv_ground(pos.x, pos.y)
                if h > best and v.log[k][2][0] > 0.4:
                    best, bt = h, k / 120.0
        if bt is not None and best > 1.4 and all(abs(bt - c) > 4.0 for c, _ in wins):
            wins.append((bt, 1.1))
    taus, tau = [0.0], 0.0
    while tau < T:
        sp = 1.0
        for c, hw in wins:
            sp = min(sp, 1.0 - 0.78 * math.exp(-((tau - c) / hw) ** 2))
        tau += max(0.2, sp) / fps
        taus.append(min(tau, T))
    return taus, wins


ZONES = [  # (name, y0, y1, anchor_y, kind)
    ("start", -50.0, 15.0, -20.0, "station"),
    ("bumps", 85.0, 190.0, 138.0, "bumps"),
    ("jump", 215.0, 300.0, 262.0, "jump"),
    ("balls", 345.0, 445.0, 395.0, "balls"),
    ("hill", 495.0, 625.0, 560.0, "hill"),
    ("train", 622.0, 685.0, 650.0, "train"),
    ("bridge", 725.0, 860.0, 795.0, "bridge"),
    ("finale", 870.0, 1000.0, 928.0, "jump"),
    ("finish", 1000.0, 1090.0, 1040.0, "finish"),
]


def veh_score(v, tau, sim):
    r = veh_pose(v, tau)
    if r is None:
        return None
    return r[0]


def sv_cam_shot_pose(shot, subj_pos, tau, sim, prev):
    """style ke hisaab se camera position aur look-at target."""
    st = shot["style"]
    y = shot["anchor_y"]
    xc = sv_road_x(y)
    half = sv_half(y)
    side = shot["side"]
    z0 = sv_ground(xc, y)
    if shot["zone"][4] == "station":
        pos = Vector((19.0, y + 2.0, 1.7))
    elif st == "side":
        pos = Vector((xc + side * (half + 9.5), y, z0 + 1.7))
    elif st == "head":
        yy = shot["anchor_y"] + 38.0
        pos = Vector((sv_road_x(yy) + side * (half + 5.5), yy, sv_ground(sv_road_x(yy), yy) + 1.1))
    elif st == "high":
        yy = shot["anchor_y"] - 8.0
        pos = Vector((sv_road_x(yy) - side * (half + 15.0), yy, sv_ground(sv_road_x(yy), yy) + 11.5))
    else:  # chase
        d = Vector((0.0, 1.0, 0.0))
        pos = Vector((subj_pos.x + shot["side"] * 3.0, subj_pos.y - 11.0, subj_pos.z + 3.4))
        if prev is not None:
            pos = prev.lerp(pos, 0.12)
    return pos


def plan_camera(sim, taus, fps=24):
    """Har output frame ke liye camera (pos, look-at, lens). Intro + director + outro."""
    veh = sim.veh
    frames = []
    shots = []
    cur = None
    last_cut = -99.0
    rnd = random.Random(21)
    smooth_target = None
    prev_pos = None
    n_shot = 0
    T_end = sim.t
    first_fin = min((v.finished for v in veh if v.finished), default=None)
    for fi, tau in enumerate(taus):
        poses = {id(v): veh_pose(v, tau) for v in veh}
        # --- intro shots
        if tau < 2.6:
            k = tau / 2.6
            ctr = Vector((-2.0, -24.0, 1.5))
            pos = Vector((-48.0 + 30.0 * k, -72.0 + 22.0 * k, 26.0 - 17.0 * k))
            frames.append((pos, ctr, 30.0 + 0 * k, 0.0, None))
            smooth_target = ctr
            cur = None
            continue
        # --- outro (jab pehla finisher aa jaye ya sab khatam)
        t_out = None
        if first_fin is not None:
            t_out = first_fin + 3.2
        else:
            t_out = max((v.dead[0] for v in veh if v.dead), default=T_end) + 4.0
        if tau >= t_out or tau >= T_end - 0.5:
            yf = SV_FINISH_Y
            xf = sv_road_x(yf)
            k = clamp((tau - t_out) / max(1.0, (T_end - t_out)), 0.0, 1.0)
            pos = Vector((xf - 16.0 - 14.0 * k, yf - 26.0 - 20.0 * k, sv_ground(xf, yf) + 3.5 + 22.0 * k))
            tgt = Vector((xf, yf + 6.0, sv_ground(xf, yf) + 4.0 + 3.0 * k))
            frames.append((pos, tgt, 24.0, 0.0, None))
            smooth_target = tgt
            continue
        # --- director: zone score
        best, bz = -1.0, None
        for z in ZONES:
            sc_ = 0.0
            for v in veh:
                pz = poses[id(v)]
                if pz is None:
                    continue
                p = pz[0]
                if z[1] <= p.y <= z[2] and not (v.finished and v.finished < tau - 1.0):
                    w = 1.0
                    if v.dead and v.dead[0] < tau - 3.0:
                        continue
                    for (te, lp, inten) in v.events:
                        if 0 <= tau - te < 1.5:
                            w += 3.0 * inten
                    if p.z - sv_ground(p.x, p.y) > 1.5:
                        w += 2.0
                    sc_ += w
            if z[4] == "station" and tau > 9.0:
                sc_ = 0.0
            if sc_ > best:
                best, bz = sc_, z
        # shot change rules
        need = cur is None
        if cur is not None:
            age = tau - cur["t0"]
            if age > 5.5 and bz is not None and bz[0] != cur["zone"][0] and best > 0:
                need = True
            elif age > 2.8 and bz is not None and bz[0] != cur["zone"][0] and best > cur["score"] + 2.0:
                need = True
            elif age > 6.5:
                need = True
            elif cur["subj"].dead and cur["subj"].dead[0] < tau - 2.5 and any(not v.dead for v in veh):
                need = True
            elif poses[id(cur["subj"])] and poses[id(cur["subj"])][0].z < SV_SEA_Z - 0.6 and SV_BRIDGE[0] < poses[id(cur["subj"])][0].y < SV_BRIDGE[1]:
                need = True
        if need and bz is None:
            alive = [v for v in veh if poses[id(v)] and not v.dead]
            pool = alive or [v for v in veh if poses[id(v)]]
            lead = max(pool, key=lambda v: poses[id(v)][0].y)
            ly = poses[id(lead)][0].y
            bz = ("transit", ly - 30.0, ly + 30.0, ly, "transit")
            best = 0.5
        if need and bz is not None:
            # subject: zone mein sabse interesting gaadi
            cand = []
            for v in veh:
                pz = poses[id(v)]
                if pz is None or not (bz[1] <= pz[0].y <= bz[2]):
                    continue
                sc_ = 1.0 - abs(pz[0].y - bz[3]) / 200.0
                for (te, lp, inten) in v.events:
                    if 0 <= tau - te < 2.0:
                        sc_ += inten
                if (v.dead and v.dead[0] < tau - 3.0) or pz[0].z < SV_SEA_Z - 0.6 and SV_BRIDGE[0] < pz[0].y < SV_BRIDGE[1]:
                    continue
                cand.append((sc_, v))
            if cand:
                cand.sort(key=lambda a: -a[0])
                subj = cand[0][1]
            else:
                subj = max(veh, key=lambda v: (poses[id(v)][0].y if poses[id(v)] else -999))
            styles = {"jump": ["side", "high", "head"], "bumps": ["head", "side"], "balls": ["head", "side", "high"],
                      "hill": ["head", "chase", "side"], "train": ["side", "high"], "bridge": ["high", "side", "chase"],
                      "finish": ["head", "side"], "station": ["side"], "transit": ["chase", "side", "head"]}
            sl = styles.get(bz[4], ["side", "chase"])
            style = sl[n_shot % len(sl)]
            n_shot += 1
            ay = bz[3] if bz[4] in ("jump", "train", "finish", "station") else (poses[id(subj)][0].y if poses[id(subj)] else bz[3])
            if bz[4] == "bridge":
                ay = clamp(ay, 760, 840)
            cur = {"zone": bz, "t0": tau, "subj": subj, "style": style, "anchor_y": ay, "side": rnd.choice((-1, 1)), "score": best}
            prev_pos = None
            shots.append((tau, bz[0], subj.name, style))
        if cur is None:
            frames.append((Vector((0, -60, 10)), Vector((0, 0, 1)), 35.0, 0.0, None))
            continue
        sp = poses[id(cur["subj"])]
        subj_pos = sp[0] if sp else Vector((0, 0, 0))
        tgt_raw = subj_pos + Vector((0, 0, 0.9))
        smooth_target = tgt_raw if smooth_target is None else smooth_target.lerp(tgt_raw, 0.22)
        pos = sv_cam_shot_pose(cur, subj_pos, tau, sim, prev_pos)
        floor_z = sv_ground(pos.x, pos.y)
        if SV_BRIDGE[0] - 20 < pos.y < SV_BRIDGE[1] + 20:
            floor_z = max(floor_z, SV_SEA_Z)
        pos.z = max(pos.z, floor_z + 1.5)                      # camera zameen/paani ke andar kabhi nahi
        prev_pos = pos
        dist = (smooth_target - pos).length
        lens = clamp(dist * 1.35, 24.0, 90.0) if cur["style"] != "chase" else 32.0
        # camera shake (impact ke paas)
        shake = 0.0
        for v in veh:
            for (te, lp, inten) in v.events[-8:]:
                if 0 <= tau - te < 0.7 and inten > 0.35:
                    pv = poses[id(v)][0]
                    if (pv - pos).length < 70:
                        shake = max(shake, inten * math.exp(-(tau - te) / 0.25))
        frames.append((pos, smooth_target.copy(), lens, shake, subj_pos))
    log("camera shots:", len(shots))
    return frames, shots




# ================================================================ SURVIVAL: sequential (ek-ek gaadi) cinematic director
SEQ_STYLES = {
    "station": ["chase", "track", "low"], "bumps": ["track", "head", "chase", "low"], "jump": ["side", "high", "head"],
    "balls": ["head", "side", "track", "high"], "hill": ["chase", "head", "top", "track"], "train": ["side", "high", "head"],
    "bridge": ["high", "track", "orbit", "chase"], "finish": ["head", "orbit", "side"], "transit": ["chase", "track", "top"],
}


def seq_zone(y):
    for z in ZONES:
        if z[1] <= y <= z[2]:
            return z
    return ("transit", y - 30, y + 30, y, "transit")


def cam_floor(pos, low=1.2):
    fz = sv_ground(pos.x, pos.y)
    if SV_BRIDGE[0] - 20 < pos.y < SV_BRIDGE[1] + 20:
        fz = max(fz, SV_SEA_Z)
    pos.z = max(pos.z, fz + low)
    return pos


def plan_camera_seq(sim, taus, fps=24):
    """Har gaadi ka alag cinematic run: title shot -> badalte angles -> finish/wreck reveal."""
    order = sim.order
    runs = []
    for v in order:
        tgo = v.t_go
        runs.append((v, tgo - 3.5, tgo, v.done_t if v.done_t is not None else sim.t, v.gone_t if v.gone_t is not None else sim.t))
    rnd = random.Random(33)
    frames, shots = [], []
    cur, smooth_t, prev_pos = None, None, None
    last_style = None
    n_shot = 0
    for fi, tau in enumerate(taus):
        run = runs[-1]
        for r in runs:
            if r[1] <= tau < r[4] + 0.01:
                run = r
                break
        v, ts, tgo, tdone, tgone = run
        pose = veh_pose(v, min(tau, tgone - 0.05))
        pv = pose[0]
        diag = max(v.spec["size"])
        # ---- A) title / hero shot (gaadi station par khadi)
        if tau < tgo:
            age = max(0.0, tau - ts)
            if v is order[0]:
                k = clamp(age / 3.5, 0.0, 1.0)
                pos = Vector((-46.0 + 28.0 * k, -70.0 + 20.0 * k, 24.0 - 15.5 * k))
                tgt = Vector((pv.x, pv.y, 1.0))
                lens = 30.0
            else:
                a = -1.0 + 0.5 * age
                R_ = diag * 1.55 + 2.2
                pos = Vector((pv.x + math.cos(a) * R_ * 0.8 + 5.0, pv.y + math.sin(a) * R_, pv.z + 1.0 + 0.4 * math.sin(age * 1.3)))
                tgt = pv + Vector((0, 0, 0.8))
                lens = 40.0
            frames.append((cam_floor(pos, 0.6), tgt, lens, 0.0, None))
            cur, smooth_t, prev_pos = None, None, None
            if fi == 0 or (taus[fi - 1] < ts <= tau):
                shots.append((tau, "title", v.name, "hero"))
            continue
        # ---- C) result (finish celebration / wreck reveal)
        if tau >= tdone:
            age = tau - tdone
            if v.finished:
                a = 0.5 + 0.38 * age
                R_ = 11.0 + diag
                pos = Vector((pv.x + math.cos(a) * R_, pv.y + math.sin(a) * R_, pv.z + 2.4))
                lens = 32.0
            elif v.dead and v.dead[1] == "water":               # paani mein gaadi: splash point par upar se dekho
                pv = Vector((pv.x, pv.y, SV_SEA_Z + 0.6))
                R_ = 17.0 - 5.0 * clamp(age / 5.0, 0, 1)
                pos = Vector((pv.x + math.cos(1.2) * R_, pv.y + math.sin(1.2) * R_ - 4.0, SV_SEA_Z + 9.0))
                lens = 36.0
            else:
                a0 = 2.2
                R_ = (14.0 - 5.0 * clamp(age / 5.0, 0, 1)) + diag * 0.4
                pos = Vector((pv.x + math.cos(a0) * R_, pv.y + math.sin(a0) * R_, pv.z + 2.6 - 0.9 * clamp(age / 5.0, 0, 1)))
                lens = 38.0
            frames.append((cam_floor(pos, 1.0), pv + Vector((0, 0, 0.9)), lens, 0.0, None))
            if cur is None or cur.get("phase") != "result" or cur.get("v") is not v:
                cur = {"phase": "result", "v": v}
                shots.append((tau, "result", v.name, "orbit" if v.finished else "wreck"))
            smooth_t = None
            continue
        # ---- B) run: director
        zone = seq_zone(pv.y)
        recent = [e for e in v.events[-6:] if 0 <= tau - e[0] < 0.25 and e[2] > 0.55]
        need = cur is None or cur.get("phase") != "run" or cur.get("v") is not v
        if not need:
            age = tau - cur["t0"]
            if age > cur["len"]:
                need = True
            elif zone[0] != cur["zone"][0] and age > 1.6:
                need = True
            elif recent and age > 1.3 and cur["style"] != "impact":
                need = True
        if need:
            age0 = 0.0
            if recent:
                style = "impact"
            else:
                sl = SEQ_STYLES.get(zone[4], SEQ_STYLES["transit"])
                style = sl[n_shot % len(sl)]
                if style == last_style:
                    style = sl[(n_shot + 1) % len(sl)]
            n_shot += 1
            last_style = style
            side = 1 if pv.y < 30 else rnd.choice((-1, 1))
            cur = {"phase": "run", "v": v, "t0": tau, "zone": zone, "style": style, "side": side,
                   "len": 2.2 if style == "impact" else rnd.uniform(3.0, 5.2), "a0": rnd.uniform(0, 6.283),
                   "imp": (v.to_world(recent[0][1]) if recent else pv.copy())}
            shots.append((tau, zone[0], v.name, style))
            prev_pos = None
            cur["anchor"] = None
            half = sv_half(pv.y)
            xc = sv_road_x(pv.y)
            st_ = style
            ay = zone[3] if zone[4] in ("jump", "train", "finish") and st_ in ("side", "high", "head") else pv.y
            if st_ == "side":
                yy = ay + (0 if zone[4] in ("jump", "train", "finish") else 14.0)
                cur["anchor"] = Vector((sv_road_x(yy) + side * (sv_half(yy) + 9.0), yy, sv_ground(sv_road_x(yy), yy) + 1.7))
            elif st_ == "head":
                yy = ay + 34.0
                cur["anchor"] = Vector((sv_road_x(yy) + side * (sv_half(yy) + 5.0), yy, sv_ground(sv_road_x(yy), yy) + 1.1))
            elif st_ == "low":
                yy = pv.y + 24.0
                cur["anchor"] = Vector((sv_road_x(yy) + side * (sv_half(yy) + 2.6), yy, sv_ground(sv_road_x(yy), yy) + 0.55))
            elif st_ == "high":
                yy = ay + (0 if zone[4] in ("jump", "train", "finish") else 4.0)
                cur["anchor"] = Vector((sv_road_x(yy) - side * (sv_half(yy) + 12.0), yy, sv_ground(sv_road_x(yy), yy) + 11.0))
            elif st_ == "impact":
                ip = cur["imp"]
                a = cur["a0"]
                cur["anchor"] = Vector((ip.x + math.cos(a) * 10.0, ip.y + math.sin(a) * 10.0, ip.z + 1.6))
        age = tau - cur["t0"]
        st_ = cur["style"]
        tgt_raw = pv + Vector((0, 0, 0.9))
        smooth_t = tgt_raw if smooth_t is None else smooth_t.lerp(tgt_raw, 0.3)
        half = sv_half(pv.y)
        xc = sv_road_x(pv.y)
        if st_ in ("side", "head", "low", "high", "impact"):
            pos = cur["anchor"].copy()
            dist = (smooth_t - pos).length
            lens = clamp(dist * 1.3, 24.0, 85.0) if st_ != "low" else clamp(dist * 0.8, 20.0, 40.0)
        elif st_ == "track":
            want = Vector((xc + cur["side"] * (half + 9.5), pv.y - 3.0, pv.z + 1.5))
            prev_pos = want if prev_pos is None else prev_pos.lerp(want, 0.28)
            pos = prev_pos.copy()
            lens = 30.0
        elif st_ == "chase":
            want = Vector((pv.x + cur["side"] * 2.4, pv.y - (9.5 + diag), pv.z + 3.0))
            prev_pos = want if prev_pos is None else prev_pos.lerp(want, 0.15)
            pos = prev_pos.copy()
            lens = 30.0
        elif st_ == "orbit":
            a = cur["a0"] + 0.5 * age
            pos = Vector((pv.x + math.cos(a) * (9.0 + diag), pv.y + math.sin(a) * (9.0 + diag), pv.z + 2.4))
            lens = 34.0
        else:  # top
            want = Vector((pv.x, pv.y - 5.0, pv.z + 19.0))
            prev_pos = want if prev_pos is None else prev_pos.lerp(want, 0.2)
            pos = prev_pos.copy()
            lens = 34.0
        cam_floor(pos, 0.5 if st_ == "low" else 1.3)
        shake = 0.0
        for (te, lp, inten) in v.events[-8:]:
            if 0 <= tau - te < 0.7 and inten > 0.3 and (pv - pos).length < 80:
                shake = max(shake, inten * math.exp(-(tau - te) / 0.25))
        frames.append((pos, smooth_t.copy(), lens, shake, pv))
    log("camera shots:", len(shots))
    return frames, shots


# ================================================================ SURVIVAL: animation writer
def train_xh_at(sim, tau):
    L, sp = sim.train["length"], sim.train["speed"]
    for ta in sim.train_hist:
        if ta - 8.0 < tau < ta + (L + 40) / sp + 2.0:
            return sp * (tau - ta), ta
    return None, None


def frame_of(taus, t):
    import bisect
    return max(1, min(len(taus), bisect.bisect_left(taus, t) + 1))


def deb_pose(d, tau):
    r = log_sample(d.log, tau, t0=d.log[0][0]) if len(d.log) > 1 else None
    if r is None:
        return None
    i, a = r
    _, p0, q0 = d.log[i]
    _, p1, q1 = d.log[i + 1]
    return p0.lerp(p1, a), q0.slerp(q1, a)


def key_xform(o, f):
    o.keyframe_insert("location", frame=f)
    o.keyframe_insert("rotation_quaternion", frame=f)


def apply_dent_shapekeys(veh, taus):
    """Impact events ke hisaab se body mesh par crumple (shape keys), time ke saath animate."""
    spec = veh.spec
    body = spec["body"]
    try:
        import numpy as np
    except Exception:
        return 0
    events = sorted(veh.events, key=lambda e: -e[2])
    events = [e for e in events if e[2] >= 0.18][:CFG["sv"]["max_dents"]]
    if not events:
        return 0
    me = body.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    nr = np.empty(n * 3, dtype=np.float32)
    try:
        me.vertex_normals.foreach_get("vector", nr)
    except Exception:
        me.vertices.foreach_get("normal", nr)
    nr = nr.reshape(n, 3)
    inv = spec["M0"][body].inverted()
    if body.data.shape_keys is None:
        body.shape_key_add(name="Basis", from_mix=False)
    cnt = 0
    for k, (t, lp, inten) in enumerate(sorted(events, key=lambda e: e[0])):
        pl = inv @ lp
        c = np.array([pl.x, pl.y, pl.z], dtype=np.float32)
        d = np.linalg.norm(co - c, axis=1)
        rad = 0.55 + 1.15 * inten
        w = np.clip(1.0 - d / rad, 0.0, 1.0) ** 2
        depth = 0.07 + 0.34 * inten
        jit = np.sin(co[:, 0] * 41.0 + co[:, 1] * 23.0) * np.cos(co[:, 2] * 31.0 + co[:, 1] * 17.0)
        disp = -nr * (w * depth)[:, None] + nr * (w * jit * depth * 0.45)[:, None]
        kb = body.shape_key_add(name=f"Dent_{k}", from_mix=False)
        arr = (co + disp).astype(np.float32).reshape(-1)
        kb.data.foreach_set("co", arr)
        f = frame_of(taus, t)
        kb.value = 0.0
        kb.keyframe_insert("value", frame=max(1, f - 1))
        kb.value = 1.0
        kb.keyframe_insert("value", frame=f + 2)
        cnt += 1
    return cnt


def animate_vehicles(sim, taus):
    n_frames = len(taus)
    for v in sim.veh:
        sp = v.spec
        for o in sp["meshes"]:
            o.rotation_mode = "QUATERNION"
        debs = {d.name: d for d in sim.debris if d.car is v}
    for fi, tau in enumerate(taus):
        f = fi + 1
        for v in sim.veh:
            sp = v.spec
            pose = veh_pose(v, tau)
            if pose is None:
                continue
            pos, q, Ls, steer, spins = pose
            Xcar = Matrix.Translation(pos) @ q.to_matrix().to_4x4() @ Matrix.Translation(-v.com)
            wheel_objs = [w["obj"] for w in sp["wheels"]]
            for o in sp["meshes"]:
                if o in wheel_objs:
                    continue
                M0 = sp["M0"][o]
                d = None
                if o.name in sp["parts"]:
                    for dd in sim.debris:
                        if dd.car is v and dd.name == o.name:
                            d = dd
                dp = deb_pose(d, tau) if (d is not None and tau >= d.log[0][0]) else None
                if dp is not None:
                    ctr = sp["parts"][o.name]["center"]
                    off = Vector((0, 0, -400.0)) if (v.gone_t is not None and tau >= v.gone_t) else Vector((0, 0, 0))
                    M = Matrix.Translation(dp[0] + off) @ dp[1].to_matrix().to_4x4() @ Matrix.Translation(-ctr) @ M0
                else:
                    M = Xcar @ M0
                o.matrix_world = M
                key_xform(o, f)
            for i, wd in enumerate(sp["wheels"]):
                o = wd["obj"]
                hub = wd["hub"]
                ds = 0.25 - Ls[i]
                Rz = Matrix.Rotation(steer if wd["front"] else 0.0, 4, "Z")
                Rx = Matrix.Rotation(spins[i], 4, "X")
                Mw = Matrix.Translation(hub) @ Rz @ Rx @ Matrix.Translation(-hub) @ sp["M0"][o]
                o.matrix_world = Xcar @ Matrix.Translation((0, 0, ds)) @ Mw
                key_xform(o, f)


def animate_obstacles(sim, rigs, taus):
    for (p, rig, z0) in rigs["pend"]:
        rig.rotation_mode = "XYZ"
    tr = rigs["train"]
    if tr:
        tr["root"].rotation_mode = "XYZ"
        for o in tr["drivers"]:
            o.rotation_mode = "XYZ"
    for (b, o) in rigs["boulders"]:
        o.rotation_mode = "QUATERNION"
    for fi, tau in enumerate(taus):
        f = fi + 1
        for (p, rig, z0) in rigs["pend"]:
            _, _, th = sim.pend_state(p, tau)
            rig.rotation_euler = (0.0, -th, 0.0)
            rig.keyframe_insert("rotation_euler", frame=f)
        for (s, rig) in rigs["sweep"]:
            _, _, a = sim.sweeper_state(s, tau)
            rig.rotation_euler = (0.0, 0.0, a)
            rig.keyframe_insert("rotation_euler", frame=f)
        for (b, o) in rigs["boulders"]:
            lg = b["log"]
            if len(lg) < 2 or tau < b["t0"] or (b.get("t_end") is not None and tau > b["t_end"]):
                o.hide_render = True
                o.keyframe_insert("hide_render", frame=f)
                continue
            i = max(0, min(int((tau - lg[0][0]) * 120.0), len(lg) - 2))
            a = max(0.0, min(1.0, (tau - lg[0][0]) * 120.0 - i))
            o.location = lg[i][1].lerp(lg[i + 1][1], a)
            o.rotation_quaternion = lg[i][2].slerp(lg[i + 1][2], a)
            o.hide_render = False
            key_xform(o, f)
            o.keyframe_insert("hide_render", frame=f)
        xh, ta_ = train_xh_at(sim, tau)
        if tr and xh is not None:
            xc = sv_road_x(SV_CROSS_Y)
            tr["root"].location = (xc + xh + tr["ymin"], SV_CROSS_Y, sv_road_h(SV_CROSS_Y) + 0.12)
            tr["root"].keyframe_insert("location", frame=f)
            tr["root"].keyframe_insert("rotation_euler", frame=f)
            ang = xh / 0.95
            for o in tr["drivers"]:
                o.rotation_euler = (ang, 0, 0)
                o.keyframe_insert("rotation_euler", frame=f)
        elif tr:
            tr["root"].location = (sv_road_x(SV_CROSS_Y) - 400.0, SV_CROSS_Y, sv_road_h(SV_CROSS_Y))
            tr["root"].keyframe_insert("location", frame=f)
            tr["root"].keyframe_insert("rotation_euler", frame=f)


def animate_crossing(sim, arms, taus):
    for (piv, side, lamps) in arms:
        piv.rotation_mode = "XYZ"
    L, sp = sim.train["length"], sim.train["speed"]
    for fi, tau in enumerate(taus):
        f = fi + 1
        up = math.radians(80)
        ang, active = up, False
        for ta in sim.train_hist:
            t0, t1 = ta - 7.0, ta + (L + 14) / sp
            if t0 < tau < t1:
                active = True
                ang = up * (1.0 - clamp((tau - t0) / 1.6, 0.0, 1.0))
            elif t1 <= tau < t1 + 1.6:
                ang = up * clamp((tau - t1) / 1.6, 0.0, 1.0)
        blink = int(tau * 2.6) % 2 == 0
        for (piv, side, lamps) in arms:
            piv.rotation_euler = (0.0, side * ang, 0.0)
            piv.keyframe_insert("rotation_euler", frame=f)
            for k2, lp in enumerate(lamps):
                lp.hide_render = not (active and (blink if k2 == 0 else not blink))
                lp.keyframe_insert("hide_render", frame=f)


# ---------------------------------------------------------------- effects
def fx_materials():
    M = {}
    for nm, col, st in (("spark", (1.0, 0.65, 0.2), 60.0), ("flame", (1.0, 0.35, 0.04), 14.0), ("core", (1.0, 0.85, 0.35), 30.0),
                        ("fw0", (1.0, 0.2, 0.2), 30.0), ("fw1", (0.2, 0.8, 1.0), 30.0), ("fw2", (1.0, 0.9, 0.2), 30.0),
                        ("fw3", (0.4, 1.0, 0.3), 30.0), ("fw4", (0.9, 0.3, 1.0), 30.0)):
        m = new_mat("FX_" + nm)
        b = m.node_tree.nodes.get("Principled BSDF")
        setin(b, "Base Color", (*col, 1))
        setin(b, "Emission Color", (*col, 1))
        setin(b, "Emission Strength", st)
        M[nm] = m
    sm = mat_basic("FX_smoke", (0.05, 0.05, 0.055), rough=1.0)
    setin(sm.node_tree.nodes.get("Principled BSDF"), "Alpha", 0.92)
    nzs = sm.node_tree.nodes.new("ShaderNodeTexNoise")
    nzs.inputs["Scale"].default_value = 3.0
    bps = sm.node_tree.nodes.new("ShaderNodeBump")
    bps.inputs["Strength"].default_value = 0.8
    sm.node_tree.links.new(nzs.outputs["Fac"], bps.inputs["Height"])
    sm.node_tree.links.new(bps.outputs[0], sm.node_tree.nodes.get("Principled BSDF").inputs["Normal"])
    M["smoke"] = sm
    wd = mat_basic("FX_water", (0.85, 0.95, 1.0), rough=0.05)
    setin(wd.node_tree.nodes.get("Principled BSDF"), "Alpha", 0.7)
    M["water"] = wd
    return M


def fx_obj(kind, name, mat, coll):
    o = prim(kind, name, (0, 0, -500), (0.1, 0.1, 0.1), mat, coll=coll)
    o.hide_render = True
    return o


def key_visible(o, f, vis):
    o.hide_render = not vis
    o.keyframe_insert("hide_render", frame=f)


def animate_particles(objs, taus, t0, life, p0, vel, grav, scale0, scale1, rnd_spin=False):
    """ek ballistic particle ko uski life ke frames mein keyframe karo."""
    fs = frame_of(taus, t0)
    fe = frame_of(taus, t0 + life)
    key_visible(objs, max(1, fs - 1), False)
    for f in range(fs, min(fe, len(taus)) + 1):
        tau = taus[f - 1]
        a = clamp((tau - t0) / life, 0.0, 1.0)
        age = tau - t0
        objs.location = p0 + vel * age + Vector((0, 0, -0.5 * grav * age * age))
        s_ = scale0 + (scale1 - scale0) * a
        objs.scale = (s_, s_, s_)
        objs.keyframe_insert("location", frame=f)
        objs.keyframe_insert("scale", frame=f)
        key_visible(objs, f, True)
    key_visible(objs, min(len(taus), fe + 1), False)


def build_effects(sc, sim, taus, notes):
    rnd = random.Random(99)
    coll = bpy.data.collections.new("SV_FX")
    sc.collection.children.link(coll)
    FM = fx_materials()
    fx = sim.fx
    count = 0
    # sparks
    sp = sorted(fx["sparks"], key=lambda e: -e[2])[:CFG["sv"]["max_spark_events"]]
    expl = list(fx["explosions"])
    for (t, p, inten) in sp:
        for i in range(12):
            o = fx_obj("sphere", "Spark", FM["spark"], coll)
            d = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(0.2, 1.3))).normalized()
            animate_particles(o, taus, t, rnd.uniform(0.35, 0.8), p, d * rnd.uniform(5, 13) * (0.5 + inten), 9.8, 0.09, 0.01)
            count += 1
    # explosions
    for (t, p, inten) in expl:
        big = 2.5 + 5.5 * inten
        for kind, nm, sc0, sc1, dur in (("sphere", "core", 0.5, big * 0.9, 0.55), ("sphere", "flame", 0.8, big * 1.5, 0.9)):
            o = fx_obj(kind, "Boom", FM[nm], coll)
            fs, fe = frame_of(taus, t), frame_of(taus, t + dur)
            key_visible(o, max(1, fs - 1), False)
            for f in range(fs, min(fe, len(taus)) + 1):
                a = clamp((taus[f - 1] - t) / dur, 0.0, 1.0)
                s_ = sc0 + (sc1 - sc0) * (1 - (1 - a) ** 3)
                s_ *= (1.0 - 0.9 * a ** 2)
                o.location = p + Vector((0, 0, s_ * 0.45))
                o.scale = (s_, s_, s_)
                o.keyframe_insert("location", frame=f)
                o.keyframe_insert("scale", frame=f)
                key_visible(o, f, True)
            key_visible(o, min(len(taus), fe + 1), False)
        for i in range(26):
            o = fx_obj("sphere", "BoomSpark", FM["spark"], coll)
            d = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(0.3, 1.6))).normalized()
            animate_particles(o, taus, t, rnd.uniform(0.7, 1.5), p, d * rnd.uniform(8, 20) * (0.5 + inten), 9.8, 0.12, 0.01)
        for k in range(6):
            o = fx_obj("sphere", "BoomSmoke", FM["smoke"], coll)
            d = Vector((rnd.uniform(-0.5, 0.5), rnd.uniform(-0.5, 0.5), 1.0))
            animate_particles(o, taus, t + 0.25 + k * 0.12, 3.6, p, d * rnd.uniform(2.5, 4.5), -0.3, 1.3, 4.5 + inten * 3)
        light = bpy.data.lights.new("BoomLight", "POINT")
        light.color = (1.0, 0.55, 0.15)
        lo = link(bpy.data.objects.new("BoomLight", light), coll)
        lo.location = p + Vector((0, 0, 3.0))
        fs, fe = frame_of(taus, t), frame_of(taus, t + 1.4)
        light.energy = 0
        light.keyframe_insert("energy", frame=max(1, fs - 1))
        for f in range(fs, min(fe, len(taus)) + 1):
            age = taus[f - 1] - t
            light.energy = 7.0e5 * math.exp(-age * 4.2) * (0.5 + inten)
            light.keyframe_insert("energy", frame=f)
        light.energy = 0
        light.keyframe_insert("energy", frame=min(len(taus), fe + 1))
        count += 1
    # fire + smoke on dead/wrecked vehicles
    for (t_fire, veh) in fx["fires"]:
        T_len = min(taus[-1] - t_fire, CFG["sv"]["fire_secs"])
        if T_len <= 0:
            continue
        flames = [fx_obj("sphere", "Flame", FM["flame"], coll) for _ in range(4)]
        cores = [fx_obj("sphere", "FlameCore", FM["core"], coll) for _ in range(2)]
        slots = [fx_obj("sphere", "Smoke", FM["smoke"], coll) for _ in range(6)]
        light = bpy.data.lights.new("FireLight", "POINT")
        light.color = (1.0, 0.5, 0.12)
        lo = link(bpy.data.objects.new("FireLight", light), coll)
        fs = frame_of(taus, t_fire)
        fe = frame_of(taus, t_fire + T_len)
        for o in flames + cores + slots:
            key_visible(o, max(1, fs - 1), False)
        light.energy = 0
        light.keyframe_insert("energy", frame=max(1, fs - 1))
        for f in range(fs, min(fe, len(taus)) + 1):
            tau = taus[f - 1]
            age = tau - t_fire
            pose = veh_pose(veh, tau)
            base = pose[0] + Vector((0, 0, 0.5))
            grow = clamp(age / 2.0, 0.0, 1.0)
            for i, o in enumerate(flames):
                fl = 0.7 + 0.5 * noise.noise(Vector((f * 0.35, i * 3.1, 1.7)))
                s_ = (0.55 + 0.35 * i * 0.2) * fl * (0.4 + 0.6 * grow)
                o.location = base + Vector((0.55 * math.sin(i * 1.7), 0.8 * math.cos(i * 2.3), 0.5 + 0.35 * fl * i * 0.5))
                o.scale = (s_, s_, s_ * 1.7)
                o.keyframe_insert("location", frame=f)
                o.keyframe_insert("scale", frame=f)
                key_visible(o, f, True)
            for i, o in enumerate(cores):
                fl = 0.6 + 0.6 * noise.noise(Vector((f * 0.5, i * 5.0, 8.2)))
                s_ = 0.32 * fl * (0.4 + 0.6 * grow)
                o.location = base + Vector((0.2 * i, 0.15, 0.4 + 0.25 * i))
                o.scale = (s_, s_, s_ * 1.6)
                o.keyframe_insert("location", frame=f)
                o.keyframe_insert("scale", frame=f)
                key_visible(o, f, True)
            light.energy = (4.0e4 + 1.5e4 * noise.noise(Vector((f * 0.4, 2.0, 0.0)))) * (0.4 + 0.6 * grow)
            lo.location = base + Vector((0, 0, 1.2))
            lo.keyframe_insert("location", frame=f)
            light.keyframe_insert("energy", frame=f)
            for k, o in enumerate(slots):
                ph = (age - k * 0.4) % 2.4
                vis = (age - k * 0.4) > 0
                s_ = 0.5 + ph * 0.95
                o.location = base + Vector((0.5 * math.sin(k * 2.1) * ph, 0.4 * math.cos(k * 1.3) * ph, 0.9 + ph * 2.6))
                o.scale = (s_, s_, s_)
                o.keyframe_insert("location", frame=f)
                o.keyframe_insert("scale", frame=f)
                key_visible(o, f, vis)
        for o in flames + cores + slots:
            key_visible(o, min(len(taus), fe + 1), False)
        light.energy = 0
        light.keyframe_insert("energy", frame=min(len(taus), fe + 1))
        count += 1
    # water splashes
    for (t, p, inten) in fx["splashes"]:
        for i in range(22):
            o = fx_obj("sphere", "Droplet", FM["water"], coll)
            ang = rnd.uniform(0, 6.283)
            sp_ = rnd.uniform(1.5, 5.5) * (0.6 + inten)
            vel = Vector((math.cos(ang) * sp_, math.sin(ang) * sp_, rnd.uniform(5.5, 11.0) * (0.6 + inten)))
            animate_particles(o, taus, t, rnd.uniform(1.0, 1.6), p, vel, 9.8, 0.35, 0.05)
        o = fx_obj("cyl", "SplashRing", FM["water"], coll)
        fs, fe = frame_of(taus, t), frame_of(taus, t + 1.8)
        key_visible(o, max(1, fs - 1), False)
        for f in range(fs, min(fe, len(taus)) + 1):
            a = clamp((taus[f - 1] - t) / 1.8, 0.0, 1.0)
            r = 1.0 + 9.0 * a
            o.location = p + Vector((0, 0, 0.04))
            o.scale = (r, r, 0.05 * (1 - a))
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
            key_visible(o, f, True)
        key_visible(o, min(len(taus), fe + 1), False)
    # fireworks har finisher ke liye
    fins = sorted(v.finished for v in sim.veh if v.finished)
    if fins and CFG["sv"]["fireworks"]:
        xf = sv_road_x(SV_FINISH_Y)
        zf = sv_surface_z(SV_FINISH_Y)
        bi = 0
        for tf in fins:
            for b in range(3):
                tb = tf + 0.4 + b * 0.9
                if tb > taus[-1] - 0.5:
                    break
                c = Vector((xf + rnd.uniform(-26, 26), SV_FINISH_Y + rnd.uniform(18, 60), zf + rnd.uniform(26, 48)))
                mat = FM["fw%d" % (bi % 5)]
                bi += 1
                for i in range(50):
                    o = fx_obj("sphere", "Firework", mat, coll)
                    d = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).normalized()
                    animate_particles(o, taus, tb, rnd.uniform(1.5, 2.2), c, d * rnd.uniform(9, 17), 3.5, 0.45, 0.02)
                count += 1
    notes.append(f"effects: {count} groups")


# ---------------------------------------------------------------- camera keyframes
def write_camera(sc, plan, taus):
    cd = bpy.data.cameras.new("SV_Cam")
    cd.clip_end = 4000.0
    cd.sensor_width = 36.0
    cam = link(bpy.data.objects.new("SV_Cam", cd))
    cam.rotation_mode = "QUATERNION"
    sc.camera = cam
    rnd = random.Random(8)
    for fi, (pos, tgt, lens, shake, subj) in enumerate(plan):
        f = fi + 1
        p = pos.copy()
        t_ = tgt.copy()
        if shake > 0.01:
            nz = Vector((noise.noise(Vector((f * 0.9, 1.0, 0))), noise.noise(Vector((f * 0.9, 2.0, 0))), noise.noise(Vector((f * 0.9, 3.0, 0)))))
            p += nz * shake * 0.45
            t_ += nz * shake * 0.35
        d = t_ - p
        if d.length < 1e-3:
            d = Vector((0, 1, 0))
        cam.location = p
        cam.rotation_quaternion = d.to_track_quat("-Z", "Y")
        cd.lens = lens
        key_xform(cam, f)
        cd.keyframe_insert("lens", frame=f)
    return cam




# ---------------------------------------------------------------- sim cache (sirf testing/iteration ke liye, env SV_SIM_CACHE)
def _freeze(o):
    if isinstance(o, Vector):
        return ("__V", tuple(o))
    if isinstance(o, Quaternion):
        return ("__Q", tuple(o))
    if isinstance(o, (list, tuple)):
        return type(o)(_freeze(x) for x in o) if not isinstance(o, tuple) else tuple(_freeze(x) for x in o)
    if isinstance(o, dict):
        return {k: _freeze(v) for k, v in o.items()}
    return o


def _thaw(o):
    if isinstance(o, tuple) and len(o) == 2 and o[0] == "__V":
        return Vector(o[1])
    if isinstance(o, tuple) and len(o) == 2 and o[0] == "__Q":
        return Quaternion(o[1])
    if isinstance(o, (list, tuple)):
        r = [_thaw(x) for x in o]
        return r if isinstance(o, list) else tuple(r)
    if isinstance(o, dict):
        return {k: _thaw(v) for k, v in o.items()}
    return o


def sim_save(path, sim):
    import pickle
    d = {"train_hist": sim.train_hist, "order": [v.name for v in sim.order], "seq": sim.sequential,
         "seed": getattr(sim, "seed", None), "t": sim.t, "log_t": sim.log_t, "t_arrive": sim.train["t_arrive"], "trig": sim.trig,
         "balls": [dict({k: b[k] for k in ("kind", "R", "m", "t0", "log")}, t_end=b.get("t_end")) for b in sim.balls],
         "debris": [{"name": x.name, "car": x.car.name, "t0": x.t0, "log": x.log} for x in sim.debris],
         "fx": {"sparks": sim.fx["sparks"], "explosions": sim.fx["explosions"], "splashes": sim.fx["splashes"],
                "fires": [(t, v.name) for (t, v) in sim.fx["fires"]]},
         "veh": {v.name: {"log": v.log, "events": v.events, "dead": v.dead, "finished": v.finished, "damage": v.damage,
                          "part_state": v.part_state, "pos": v.pos, "v": v.v, "done_t": v.done_t, "gone_t": v.gone_t,
                          "t_go": v.t_go} for v in sim.veh}}
    with open(path, "wb") as f:
        pickle.dump(_freeze(d), f)


def sim_load(path, sim):
    import pickle
    with open(path, "rb") as f:
        d = _thaw(pickle.load(f))
    byname = {v.name: v for v in sim.veh}
    sim.t, sim.log_t = d["t"], d["log_t"]
    sim.train_hist = d.get("train_hist", [])
    sim.sequential = d.get("seq", False)
    sim.order = [byname[n] for n in d.get("order", [])]
    ta, L, sp = d["t_arrive"], sim.train["length"], sim.train["speed"]
    sim.train["t_arrive"] = ta
    if ta is not None:
        sim.train["state"] = lambda tt, ta=ta, L=L, sp=sp: ((tt > ta - 7.0) and (tt < ta + (L + 14) / sp), sp * (tt - ta))
    sim.balls = [dict(b, pos=Vector((0, 0, 0)), vel=Vector((0, 0, 0)), q=Quaternion((1, 0, 0, 0))) for b in d["balls"]]
    sim.debris = []
    for x in d["debris"]:
        dd = Debris(x["name"], Vector((0, 0, 0)), Quaternion((1, 0, 0, 0)), Vector((0, 0, 0)), Vector((0, 0, 0)), (0.1, 0.1, 0.1))
        dd.car, dd.t0, dd.log = byname[x["car"]], x["t0"], x["log"]
        sim.debris.append(dd)
    sim.fx = {"sparks": d["fx"]["sparks"], "explosions": d["fx"]["explosions"], "splashes": d["fx"]["splashes"],
              "fires": [(t, byname[n]) for (t, n) in d["fx"]["fires"]], "detach": []}
    for n, vd in d["veh"].items():
        v = byname[n]
        v.log, v.events, v.dead, v.finished, v.damage, v.part_state = vd["log"], vd["events"], vd["dead"], vd["finished"], vd["damage"], vd["part_state"]
        v.pos, v.v = vd["pos"], vd["v"]
        v.done_t, v.gone_t, v.t_go = vd.get("done_t"), vd.get("gone_t"), vd.get("t_go", v.t_go)


# ================================================================ SURVIVAL: main pipeline
SV_DEFAULTS = {
    "pines": 1100, "leafy": 50, "grass": 22000, "rocks": 40,
    "max_dents": 4, "max_spark_events": 40, "fire_secs": 28.0, "fireworks": True,
    "fps": 24, "seed": 3, "sim_max": 105.0, "auto_seed_tries": 3,
    "mode": "sequential",            # "sequential" = ek-ek gaadi ka alag run, "parallel" = sab saath
    "only": "",                      # sirf is naam wali gaadi ka video, jaise "kei" ya "limousine"
    "seq_sim_max": 900.0,
    "render": {"width": 1920, "height": 1080, "samples": 64, "motion_blur": True},
    "quick": {"width": 960, "height": 540, "samples": 10},
}


def survival_cfg():
    sv = json.loads(json.dumps(SV_DEFAULTS))
    p = ROOT / "config.json"
    if p.exists():
        try:
            user = json.loads(p.read_text(encoding="utf-8")).get("vehicle_survival", {})
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(sv.get(k), dict):
                    sv[k].update(v)
                else:
                    sv[k] = v
        except Exception as e:  # noqa
            log("config.json (vehicle_survival) padhne mein dikkat:", e)
    env = os.environ.get("SV_CFG")                    # quick override: SV_CFG='{"grass": 3000}'
    if env:
        try:
            for k, v in json.loads(env).items():
                if isinstance(v, dict) and isinstance(sv.get(k), dict):
                    sv[k].update(v)
                else:
                    sv[k] = v
        except Exception as e:  # noqa
            log("SV_CFG parse error:", e)
    CFG["sv"] = sv
    return sv


def make_slots(n, rnd):
    lanes = [-5.4, -3.2, -1.0, 1.0, 3.2, 5.4]
    rnd.shuffle(lanes)
    slots = []
    for i in range(n):
        row, col = divmod(i, 2)
        slots.append({"x": (-3.9 if col == 0 else 3.9), "y": -9.0 - 13.0 * row, "psi": math.pi,
                      "lane": lanes[i % len(lanes)], "t_go": 2.0 + 0.95 * row + 0.45 * col})
    return slots


def build_sim(specs, seed, sv):
    rnd = random.Random(seed)
    order = list(specs)
    rnd.shuffle(order)
    slots = make_slots(len(order), rnd)
    vehs = [SVehicle(sp, rnd, slots[i]) for i, sp in enumerate(order)]
    sim = Sim(vehs, rnd)
    sim.seed = seed
    if sv.get("mode", "sequential") == "sequential":
        sim.begin_sequence(sorted(vehs, key=lambda v: (-v.pos.y, v.pos.x)))
    return sim, vehs


def sim_drama(vehs, sequential=False):
    f = sum(1 for v in vehs if v.finished)
    d = sum(1 for v in vehs if v.dead and not v.finished)
    if sequential:
        n = len(vehs)
        score = -abs(f - max(1, n // 2)) - (0 if d >= 1 else 3) - (0 if f >= 1 else 4)
    else:
        score = -abs(f - 2) * 2 - (0 if d >= 2 else 2) - (0 if f >= 1 else 3)
    return f, d, score


def run_best_sim(specs, sv, cache):
    """Kai seeds try karo: 1-3 gaadiyan finish karein aur >=2 crash hon, tab dramatic hota hai."""
    import pickle
    if cache and os.path.exists(cache):
        with open(cache, "rb") as fh:
            seed = pickle.load(fh).get("seed")
        sim, vehs = build_sim(specs, seed, sv)
        sim_load(cache, sim)
        for v in vehs:
            v.gone = v.gone_t is not None
        log("sim cache se load hua (seed %s):" % seed, cache)
        return sim, vehs
    best = None
    for k in range(max(1, int(sv.get("auto_seed_tries", 4)))):
        seed = int(sv["seed"]) + k
        sim, vehs = build_sim(specs, seed, sv)
        log(f"physics simulation: seed {seed} ({len(vehs)} gaadiyan, 240 Hz)...")
        seq = sv.get("mode", "sequential") == "sequential"
        sim.run(t_max=(sv["seq_sim_max"] if seq else sv["sim_max"]))
        f, d, score = sim_drama(vehs, seq)
        log(f"  seed {seed}: finishers={f} crashes={d} score={score}")
        if len(vehs) == 1 or (seq and 1 <= f <= max(1, len(vehs) - 1) and d >= 1) or (not seq and f in (1, 2, 3) and d >= 2):
            best = (score, sim, vehs)
            break
        if best is None or score > best[0]:
            best = (score, sim, vehs)
    sim, vehs = best[1], best[2]
    if cache:
        sim_save(cache, sim)
        log("sim cache saved:", cache)
    return sim, vehs


def survival_main():
    global MODE
    sv = survival_cfg()
    quick = "quick" in ARGS
    MODE = "survival"
    rnd = random.Random(sv["seed"])
    noise.seed_set(sv["seed"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    notes = []
    build_world(sc)
    M = sv_materials()

    # 1) gaadiyan (cars/ se auto-discover) + physics simulation
    specs = discover_vehicles(sc)
    if sv.get("only"):
        specs = [sp for sp in specs if sv["only"].lower() in sp["name"].lower()]
    if sv.get("max_vehicles"):
        specs = specs[: int(sv["max_vehicles"])]
    if not specs:
        sys.exit("cars/ mein koi drivable gaadi nahi mili (ya 'only' filter se koi match nahi hui).")
    cache = os.environ.get("SV_SIM_CACHE")
    sim, vehs = run_best_sim(specs, sv, cache)
    T = sim.t
    if os.environ.get("SV_SIM_ONLY"):
        for v in vehs:
            log(f"  {v.name:28s} fin={v.finished} dead={v.dead and v.dead[1]} t_go={v.t_go:.1f} done={v.done_t} run_len={(v.done_t - v.t_go) if v.done_t else None}")
        return
    for v in vehs:
        res = "FINISHED %.1fs" % v.finished if v.finished else ("%s @ y=%.0f" % (v.dead[1], v.pos.y) if v.dead else "stopped")
        log(f"  {v.name:28s} {res:28s} damage={v.damage:.2f} dents={len(v.events)} parts_lost={len(v.part_state)}")
    # sim ke baad: jo vehicle abhi bhi chal rahi thi unko stuck maan lo
    # 2) timeline (slow-mo) + camera plan
    taus, wins = build_timeline(sim, sv["fps"])
    plan, shots = (plan_camera_seq(sim, taus, sv["fps"]) if sim.sequential else plan_camera(sim, taus, sv["fps"]))
    n_frames = len(taus)
    log(f"timeline: {n_frames} frames = {n_frames / sv['fps']:.1f}s video, slow-mo windows: {len(wins)}")
    focus = [(-60.0, 30.0)] + [(s[0] - 55.0, s[1] + 55.0) for s in [(z[3] - 40, z[3] + 40) for z in ZONES]]
    # 3) 3D world
    build_sv_terrain(sc)
    build_sv_road(sc, M)
    build_sv_pits(sc, M)
    build_sv_water_and_bridge(sc, M)
    build_sv_station(sc, M)
    build_sv_gantries(sc, M)
    arms = build_sv_crossing_and_finish(sc, M, notes)
    cam_lines = [(plan[i][0], plan[i][1]) for i in range(0, len(plan), 4)]
    sv_scatter_nature(sc, rnd, focus, cam_lines)
    rigs = build_sv_obstacle_rigs(sc, sim, M)
    # 4) animation
    sc.render.fps = sv["fps"]
    sc.frame_start, sc.frame_end = 1, n_frames
    log("keyframes likhe ja rahe hain (vehicles, wheels, doors, obstacles)...")
    animate_vehicles(sim, taus)
    animate_obstacles(sim, rigs, taus)
    animate_crossing(sim, arms, taus)
    nd = 0
    for v in vehs:
        nd += apply_dent_shapekeys(v, taus)
    log("dent shape-keys:", nd)
    build_effects(sc, sim, taus, notes)
    write_camera(sc, plan, taus)
    for (t_, zone_, subj_, style_) in shots:
        sc.timeline_markers.new(f"{zone_}:{style_}:{subj_[:10]}", frame=frame_of(taus, t_))
    for c_, hw_ in wins:
        sc.timeline_markers.new("SLOW-MO", frame=frame_of(taus, c_))
    log(f"timeline markers: {len(sc.timeline_markers)} (har cut ek marker)")
    # 5) render settings
    setup_render(sc, quick=False)
    r = sc.render
    rc = sv["quick"] if quick else sv["render"]
    r.resolution_x, r.resolution_y = rc["width"], rc["height"]
    r.resolution_percentage = 100
    sc.cycles.samples = rc["samples"]
    if quick:
        sc.cycles.max_bounces = 4
    try:
        r.use_motion_blur = bool(sv["render"].get("motion_blur", False)) and not quick
        r.motion_blur_shutter = 0.4
    except Exception:
        pass
    out = ROOT / "scene" / "vehicle_survival_reference07.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log("saved:", out)
    summary = {"frames": n_frames, "seconds": round(n_frames / sv["fps"], 1),
               "results": {v.name: (round(v.finished, 1) if v.finished else (v.dead[1] if v.dead else "stopped")) for v in vehs},
               "order": [v.name for v in sim.order],
               "shots": [list(s) for s in shots[:40]]}
    (ROOT / "output").mkdir(exist_ok=True)
    (ROOT / "output" / "survival_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

    # 6) render
    frames_arg = [a for a in ARGS if a.startswith("frames=")]
    if "stills" in ARGS:
        fl = [int(x) for x in frames_arg[0].split("=")[1].split(",")] if frames_arg else [int(1 + i * (n_frames - 1) / 11) for i in range(12)]
        (ROOT / "output" / "preview").mkdir(parents=True, exist_ok=True)
        for fnum in fl:
            sc.frame_set(max(1, min(n_frames, fnum)))
            r.image_settings.file_format = "PNG"
            r.filepath = str(ROOT / "output" / "preview" / f"survival_f{fnum:04d}.png")
            bpy.ops.render.render(write_still=True)
            log("still:", r.filepath)
    elif "render" in ARGS:
        try:
            r.image_settings.file_format = "FFMPEG"
            r.ffmpeg.format = "MPEG4"
            r.ffmpeg.codec = "H264"
            r.ffmpeg.constant_rate_factor = "HIGH"
            r.ffmpeg.ffmpeg_preset = "GOOD"
            tag = ("_" + sv["only"].lower().replace(" ", "-")) if sv.get("only") else ""
            r.filepath = str(ROOT / "output" / (f"vehicle_survival{tag}_preview.mp4" if quick else f"vehicle_survival{tag}.mp4"))
        except Exception as e:  # noqa
            log("FFMPEG output nahi mila, PNG sequence:", e)
            r.image_settings.file_format = "PNG"
            r.filepath = str(ROOT / "output" / "survival_frames" / "f_")
        bpy.ops.render.render(animation=True)
        log("video saved:", r.filepath)


def main():
    if "survival" in ARGS:
        return survival_main()
    quick = "quick" in ARGS
    do_render = "render" in ARGS or quick
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    rnd = random.Random(CFG["seed"])
    noise.seed_set(CFG["seed"])

    build_world(sc)
    build_terrain(sc)
    build_road(sc)
    build_sea(sc)
    scatter_trees(sc, rnd)
    scatter_assets(sc, rnd)
    build_fence(sc)
    build_bridge(sc)
    build_stands(sc)
    cam = setup_camera(sc)
    car_root, car_meshes = load_car(sc)
    if car_root and CFG["dummy"]:
        build_dummy(sc, car_root, car_meshes, cam)
    setup_render(sc, quick=quick)

    out = ROOT / "scene" / "beamng_reference.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log("saved:", out)

    if do_render:
        if quick:
            target = ROOT / "output" / "preview" / "beamng_reference_quick.png"
        else:
            target = ROOT / "output" / "beamng_reference.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        sc.render.filepath = str(target)
        bpy.ops.render.render(write_still=True)
        log("render saved:", target)


if __name__ == "__main__":
    main()
