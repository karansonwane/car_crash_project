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
import math
import random
import sys
from pathlib import Path
from mathutils import Vector, Matrix, noise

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


def road_h(y):
    return 5.2 * smooth(8, 78, y) - 11.0 * smooth(84, 115, y)


def road_x(y):
    return -13.0 * smooth(28, 88, y)


BRIDGE_Y = 118.0
BRIDGE_D0, BRIDGE_D1 = 38.0, 74.0   # road centre se (d) bridge ka start/end
BRIDGE_Z = 10.5


def terrain_h(x, y):
    d = x - road_x(y)
    ad = abs(d)
    rh = road_h(y)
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


def main():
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
