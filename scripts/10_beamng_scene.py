"""
10_beamng_style_scene.py  --  BeamNG.drive jaisa bright scene (ek still frame)

Reference look: neeli SUV, road pe orange crash-test dummy, yellow/black speed bumps,
safed + peeli road lines, rolling green hills, pine forest, lakdi ki fence, ocean,
arch bridge aur rang-birange stands.

Gadi `cars/` folder ke .glb models mein se li jati hai (default: soft-top-4x4.glb).

Run (run.py ke through):
    python run.py beamng-build          -> scene/beamng_scene.blend
    python run.py beamng-quick          -> chhota test render  (output/preview/beamng_quick.png)
    python run.py beamng-render         -> final render        (output/beamng_scene.png)
    python run.py beamng-open           -> Blender mein kholo

Settings: config.json mein optional "beamng_scene": { ... } key (neeche DEFAULTS dekho).
"""
import glob
import json
import math
import random
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Matrix, Vector, noise

TAG = "[beamng-scene]"
ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
CARS_DIR = ROOT / "cars"

DEFAULTS = {
    "car_file": "soft-top-4x4.glb",
    "car_length": 4.95,                 # meters (Land-Cruiser size SUV)
    "car_color": [0.012, 0.09, 0.80],   # neela
    "car_yaw_deg": -50.0,               # gadi ka munh camera ki taraf, thoda left
    "car_pos": [0.9, 0.0],
    "dummy": True,                      # orange crash-test dummy
    "trees_pine": 700,
    "trees_leafy": 26,
    "grass": 260,
    "rocks": 16,
    "seed": 11,
    "sun_azimuth_deg": 65,              # sun ki disha (X axis se Y ki taraf)
    "hdri_strength": 1.35,
    "cam_loc": [-2.0, -6.9, 1.45],
    "cam_target": [1.0, 0.5, 0.8],
    "cam_lens": 28.0,
    "render": {"width": 1920, "height": 1080, "samples": 128},
    "quick": {"width": 640, "height": 360, "samples": 24},
}


def log(*a):
    print(TAG, *a, flush=True)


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
            log("config.json padh nahi paya, defaults use ho rahe hain:", e)
    return cfg


CFG = load_cfg()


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


def mat_basic(name, color, metallic=0.0, rough=0.5, coat=0.0, emission=None, em_strength=1.0):
    m = new_mat(name)
    m.diffuse_color = (*color[:3], 1.0)
    b = m.node_tree.nodes.get("Principled BSDF")
    setin(b, "Base Color", (*color[:3], 1.0))
    setin(b, "Metallic", metallic)
    setin(b, "Roughness", rough)
    setin(b, "Coat Weight", coat)
    if emission:
        setin(b, "Emission Color", (*emission[:3], 1.0))
        setin(b, "Emission Strength", em_strength)
    return m


def find_tex(folder, key):
    hits = glob.glob(str(folder / f"*_{key}.*"))
    return hits[0] if hits else None


def mat_tex(name, tex_id, scale, tint=None, tint_fac=0.0, rough_mul=1.0, value=1.0):
    """PBR material, world-XY planar mapping (UV ki zaroorat nahi). None agar texture nahi mili."""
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
        if not color:
            n.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mp.outputs[0], n.inputs[0])
        return n

    d = img("Diffuse", True)
    out = d.outputs[0]
    if tint is not None and tint_fac > 0:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = tint_fac
        mix.inputs[7].default_value = (*tint[:3], 1.0)
        nt.links.new(out, mix.inputs[6])
        out = mix.outputs[2]
    if value != 1.0:
        hs = nt.nodes.new("ShaderNodeHueSaturation")
        hs.inputs["Value"].default_value = value
        nt.links.new(out, hs.inputs["Color"])
        out = hs.outputs["Color"]
    nt.links.new(out, b.inputs["Base Color"])
    r = img("Rough")
    if r:
        nt.links.new(r.outputs[0], b.inputs["Roughness"])
    n = img("nor_gl")
    if n:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = 0.8
        nt.links.new(n.outputs[0], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
    return m


def mesh_obj(name, verts, faces, mat=None, smooth_shade=True, coll=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    if smooth_shade:
        for p in me.polygons:
            p.use_smooth = True
    if mat:
        me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    (coll or bpy.context.scene.collection).objects.link(o)
    return o


def bm_to_mesh(name, bm, mats=()):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    return me


def link_obj(name, data, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), coll=None):
    o = bpy.data.objects.new(name, data)
    o.location = loc
    o.rotation_euler = rot
    o.scale = scale
    (coll or bpy.context.scene.collection).objects.link(o)
    return o


def box_mesh(name, mat=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    return bm_to_mesh(name, bm, [mat] if mat else [])


# ------------------------------------------------------------------ geometry functions
# World: +Y road ke saath door jata hai, camera -Y pe hai, Z upar.
def road_x(y):
    return -13.0 * smooth(28, 88, y)


def road_h(y):
    return 0.9 * smooth(8, 70, y) - 4.0 * smooth(84, 115, y)


BRIDGE_Y = 118.0
BRIDGE_D0, BRIDGE_D1 = 8.0, 40.0       # road-center se doori (d = x - road_x)
BRIDGE_Z = 10.5
SEA_Z = -3.0
ROAD_HALF = 6.2


def terrain_h(x, y):
    d = x - road_x(y)
    ad = abs(d)
    rh = road_h(y)
    left = 12.0 * smooth(8, 45, -d) + 7.0 * smooth(45, 110, -d)
    right = 6.0 * smooth(16, 55, d) + 10.0 * smooth(55, 110, d)
    far = 6.0 * smooth(40, 140, y) * smooth(10, 60, ad)
    n = noise.fractal(Vector((x * 0.018, y * 0.018, 0.0)), 0.5, 2.0, 4)
    n2 = noise.noise(Vector((x * 0.07, y * 0.07, 3.0)))
    nat = rh * 0.85 + left + right + far + n * 5.5 * smooth(9, 40, ad) + n2 * 0.7 * smooth(10, 30, ad)
    # right side mein khaai -> samundar
    notch = smooth(14, 38, y) * smooth(3, 9, d) * (1 - smooth(24, 32, d))
    nat = nat * (1 - notch) + (-6.5) * notch
    # bridge ke dono sire ki pahadiyan
    for dc in ((BRIDGE_D0 - 3.0), (BRIDGE_D1 + 3.0)):
        nat += 18.0 * math.exp(-((d - dc) / 7.0) ** 2) * math.exp(-((y - BRIDGE_Y) / 20.0) ** 2)
    w = smooth(ROAD_HALF + 0.2, 17.0, ad)
    return rh * (1 - w) + nat * w


# ------------------------------------------------------------------ materials
def build_materials():
    M = {}
    M["asphalt"] = mat_tex("Asphalt", "asphalt_02", 0.28, value=1.9) or \
        mat_basic("Asphalt", (0.17, 0.17, 0.17), rough=0.85)
    M["gravel"] = mat_tex("Gravel", "gravel_road", 0.3, tint=(0.55, 0.55, 0.52), tint_fac=1.0) or \
        mat_basic("Gravel", (0.35, 0.28, 0.2), rough=0.95)
    M["white"] = mat_basic("Road_White", (0.78, 0.78, 0.76), rough=0.6)
    M["yellow"] = mat_basic("Road_Yellow", (0.95, 0.65, 0.02), rough=0.55)
    M["bump_yellow"] = mat_basic("Bump_Yellow", (0.95, 0.62, 0.01), rough=0.4)
    M["bump_black"] = mat_basic("Bump_Black", (0.02, 0.02, 0.02), metallic=0.6, rough=0.45)
    M["wood"] = mat_basic("Fence_Wood", (0.30, 0.17, 0.08), rough=0.85)
    M["trunk"] = mat_basic("Trunk", (0.16, 0.09, 0.05), rough=0.95)
    M["concrete"] = mat_basic("Concrete", (0.55, 0.55, 0.53), rough=0.9)
    M["steel_red"] = mat_basic("Bridge_Steel", (0.32, 0.06, 0.06), metallic=0.35, rough=0.4)
    M["dummy"] = mat_basic("Dummy_Orange", (0.88, 0.40, 0.09), rough=0.5, coat=0.15)
    M["dummy_joint"] = mat_basic("Dummy_Joint", (0.55, 0.22, 0.05), rough=0.6)

    # ---- terrain: chamakdar green + texture detail + steep slope pe patthar
    t = new_mat("Terrain_Grass")
    nt = t.node_tree
    b = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noi = nt.nodes.new("ShaderNodeTexNoise")
    noi.inputs["Scale"].default_value = 0.035
    noi.inputs["Detail"].default_value = 4.0
    nt.links.new(tc.outputs["Object"], noi.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.10, 0.34, 0.03, 1)
    ramp.color_ramp.elements[1].color = (0.36, 0.62, 0.07, 1)
    nt.links.new(noi.outputs["Fac"], ramp.inputs["Fac"])
    base_out = ramp.outputs["Color"]
    folder = ASSETS_DIR / "textures" / "aerial_grass_rock"
    dpath = find_tex(folder, "Diffuse")
    rough_in = None
    if dpath:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (0.35, 0.35, 0.35)
        nt.links.new(tc.outputs["Object"], mp.inputs[0])
        di = nt.nodes.new("ShaderNodeTexImage")
        di.image = bpy.data.images.load(dpath)
        nt.links.new(mp.outputs[0], di.inputs[0])
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(di.outputs[0], bw.inputs[0])
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = 2.1
        nt.links.new(bw.outputs[0], mul.inputs[0])
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        mx.blend_type = "MULTIPLY"
        mx.inputs[0].default_value = 0.7
        nt.links.new(base_out, mx.inputs[6])
        nt.links.new(mul.outputs[0], mx.inputs[7])
        base_out = mx.outputs[2]
        npath = find_tex(folder, "nor_gl")
        if npath:
            ni = nt.nodes.new("ShaderNodeTexImage")
            ni.image = bpy.data.images.load(npath)
            ni.image.colorspace_settings.name = "Non-Color"
            nt.links.new(mp.outputs[0], ni.inputs[0])
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nm.inputs["Strength"].default_value = 0.6
            nt.links.new(ni.outputs[0], nm.inputs["Color"])
            nt.links.new(nm.outputs[0], b.inputs["Normal"])
    # slope -> rock
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Normal"], sep.inputs[0])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.42
    mr.inputs["From Max"].default_value = 0.62
    mr.inputs["To Min"].default_value = 0.0   # khadi dhalan -> patthar
    mr.inputs["To Max"].default_value = 1.0   # samtal -> ghaas
    mr.clamp = True
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    rockmix = nt.nodes.new("ShaderNodeMix")
    rockmix.data_type = "RGBA"
    nt.links.new(mr.outputs["Result"], rockmix.inputs[0])
    nt.links.new(base_out, rockmix.inputs[7])
    rockmix.inputs[6].default_value = (0.20, 0.18, 0.14, 1.0)
    nt.links.new(rockmix.outputs[2], b.inputs["Base Color"])
    setin(b, "Roughness", 0.92)
    M["terrain"] = t

    # ---- foliage (instance ke hisaab se random shade)
    def foliage(name, c1, c2):
        m = new_mat(name)
        n = m.node_tree
        bb = n.nodes.get("Principled BSDF")
        oi = n.nodes.new("ShaderNodeObjectInfo")
        r = n.nodes.new("ShaderNodeValToRGB")
        r.color_ramp.elements[0].color = (*c1, 1)
        r.color_ramp.elements[1].color = (*c2, 1)
        n.links.new(oi.outputs["Random"], r.inputs["Fac"])
        n.links.new(r.outputs["Color"], bb.inputs["Base Color"])
        setin(bb, "Roughness", 0.8)
        return m
    M["pine"] = foliage("Pine_Needles", (0.015, 0.11, 0.03), (0.04, 0.22, 0.05))
    M["leaf"] = foliage("Leaf_Canopy", (0.08, 0.34, 0.04), (0.20, 0.50, 0.06))

    # ---- sea
    s = new_mat("Sea")
    sb = s.node_tree.nodes.get("Principled BSDF")
    setin(sb, "Base Color", (0.02, 0.30, 0.62, 1))
    setin(sb, "Emission Color", (0.03, 0.30, 0.70, 1))
    setin(sb, "Emission Strength", 0.6)
    setin(sb, "Roughness", 0.12)
    setin(sb, "Metallic", 0.0)
    setin(sb, "IOR", 1.33)
    M["sea"] = s
    return M


# ------------------------------------------------------------------ world + light
def build_world(sc):
    sc.world = bpy.data.worlds.new("BeamNG_Sky")
    if bpy.app.version < (5, 0, 0):
        sc.world.use_nodes = True
    nt = sc.world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])
    az_d = math.radians(CFG["sun_azimuth_deg"])

    hdris = glob.glob(str(ASSETS_DIR / "hdri" / "*.hdr")) + glob.glob(str(ASSETS_DIR / "hdri" / "*.exr"))
    if hdris:
        img = bpy.data.images.load(hdris[0])
        rot_z = 0.0
        try:
            import numpy as np
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            lum = px.reshape(h, w, 4)[:, :, :3].sum(axis=2)
            iy, ix = np.unravel_index(lum.argmax(), lum.shape)
            u, v = (ix + 0.5) / w, (iy + 0.5) / h
            # Blender equirect: u = atan2(dir.y, -dir.x) / (2*pi) + 0.5
            ang = (u - 0.5) * 2 * math.pi            # atan2(dir.y, -dir.x)
            az0 = math.atan2(math.sin(ang), -math.cos(ang))
            rot_z = az0 - az_d
            log(f"HDRI sun azimuth {math.degrees(az0):.0f} deg -> {CFG['sun_azimuth_deg']} deg")
        except Exception as e:  # noqa
            log("HDRI sun detect nahi hua:", e)
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = img
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Rotation"].default_value = (0, 0, rot_z)
        nt.links.new(tc.outputs["Generated"], mp.inputs[0])
        nt.links.new(mp.outputs[0], env.inputs[0])
        nt.links.new(env.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = CFG["hdri_strength"]
    else:
        sky = nt.nodes.new("ShaderNodeTexSky")
        for t in ("NISHITA", "HOSEK_WILKIE", "PREETHAM"):
            try:
                sky.sky_type = t
                break
            except Exception:
                continue
        if hasattr(sky, "sun_elevation"):
            sky.sun_elevation = math.radians(50)
            sky.sun_rotation = az_d
        nt.links.new(sky.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 1.0
        log("HDRI nahi mila -> procedural sky")


# ------------------------------------------------------------------ terrain / road / sea
def graded(lo, hi, near, mid, far, a=40, b=140):
    out, v = [], lo
    while v <= hi:
        out.append(v)
        s = near if abs(v) < a else (mid if abs(v) < b else far)
        v += s
    return out


def build_terrain(M):
    xs = graded(-320, 320, 1.4, 3.5, 10, a=45, b=120)
    ys = []
    v = -90.0
    while v <= 560:
        ys.append(v)
        v += 1.4 if v < 150 else (4.5 if v < 260 else 14)
    nx, ny = len(xs), len(ys)
    verts = []
    for y in ys:
        for x in xs:
            z = terrain_h(x, y)
            if abs(x - road_x(y)) <= ROAD_HALF + 2.5 and y < 100:
                z -= 0.06          # road ke neeche thoda dabaya hua
            verts.append((x, y, z))
    faces = [(j * nx + i, j * nx + i + 1, (j + 1) * nx + i + 1, (j + 1) * nx + i)
             for j in range(ny - 1) for i in range(nx - 1)]
    o = mesh_obj("Terrain", verts, faces, M["terrain"])
    log(f"Terrain: {len(verts)} verts")
    return o


def ribbon(name, u0, u1, y0, y1, dy, zoff, mat, du=None):
    """road ke saath chalne wali patti (u = road-center se side offset)."""
    verts, faces = [], []
    ys, v = [], y0
    while v < y1 + 1e-6:
        ys.append(v)
        v += dy
    us = [u0, u1] if du is None else [u0 + k * du for k in range(int(round((u1 - u0) / du)) + 1)]
    for y in ys:
        for u in us:
            verts.append((road_x(y) + u, y, road_h(y) + zoff))
    nu = len(us)
    for j in range(len(ys) - 1):
        for i in range(nu - 1):
            faces.append((j * nu + i, j * nu + i + 1, (j + 1) * nu + i + 1, (j + 1) * nu + i))
    return mesh_obj(name, verts, faces, mat, smooth_shade=False)


def build_road(M):
    ribbon("Road", -ROAD_HALF, ROAD_HALF, -90, 100, 1.0, 0.0, M["asphalt"], du=0.5)
    ribbon("Shoulder_L", -ROAD_HALF - 2.4, -ROAD_HALF, -90, 100, 1.0, -0.02, M["gravel"], du=0.8)
    ribbon("Shoulder_R", ROAD_HALF, ROAD_HALF + 2.4, -90, 100, 1.0, -0.02, M["gravel"], du=0.8)
    z = 0.012
    ribbon("Line_Left", -5.0, -4.75, -90, 98, 1.0, z, M["white"])
    ribbon("Line_Right_A", 3.9, 4.12, -90, 98, 1.0, z, M["white"])
    ribbon("Line_Right_B", 5.7, 5.92, -90, 98, 1.0, z, M["white"])
    # peeli dashed center line
    y = -70.0
    k = 0
    while y < 96:
        ribbon(f"Dash_{k}", 0.9, 1.15, y, y + 3.0, 1.0, z, M["yellow"])
        y += 7.0
        k += 1
    # chaudi peeli patti (reference ki tarah)
    for i, (u, y0, ln, wd) in enumerate([(-4.2, -5.6, 4.2, 0.55), (-2.6, 0.2, 1.8, 0.45), (-1.0, -12.5, 3.0, 0.5)]):
        ribbon(f"Yellow_Bar_{i}", u, u + ln, y0, y0 + wd, wd, z, M["yellow"])
    # speed bumps (peele/kaale hisse, thoda ubhre hue)
    for bi, by in enumerate((6.6, 8.6)):
        yel, blk = ([], []), ([], [])
        segs = 14
        w = (2 * ROAD_HALF) / segs
        for s in range(segs):
            tgt = yel if s % 2 == 0 else blk
            x0 = -ROAD_HALF + s * w
            base = len(tgt[0])
            prof = [(0.0, 0.0), (0.18, 0.045), (0.5, 0.075), (0.82, 0.045), (1.0, 0.0)]
            for (t, hgt) in prof:
                for xx in (x0, x0 + w):
                    tgt[0].append((xx, by + t * 0.9, hgt + 0.012))
            for r in range(len(prof) - 1):
                a = base + r * 2
                tgt[1].append((a, a + 1, a + 3, a + 2))
        mesh_obj(f"Bump_{bi}_Y", yel[0], yel[1], M["bump_yellow"])
        mesh_obj(f"Bump_{bi}_K", blk[0], blk[1], M["bump_black"])


def build_sea(M):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=2, y_segments=2, size=1.0)
    me = bm_to_mesh("Sea", bm, [M["sea"]])
    o = link_obj("Sea", me, loc=(0, 380, SEA_Z), scale=(1500, 520, 1))
    return o


# ------------------------------------------------------------------ vegetation
def pine_mesh(name, M, seed, tiers=8):
    rnd = random.Random(seed)
    bm_t, bm_f = bmesh.new(), bmesh.new()
    bmesh.ops.create_cone(bm_t, cap_ends=True, segments=7, radius1=0.30, radius2=0.18, depth=3.0,
                          matrix=Matrix.Translation((0, 0, 1.5)))
    z = 1.6
    for i in range(tiers):
        f = i / (tiers - 1)
        rad = 2.7 * (1 - f * 0.78) * rnd.uniform(0.9, 1.1)
        hgt = 3.4 - f * 0.7
        segs = 14
        ret = bmesh.ops.create_cone(bm_f, cap_ends=False, segments=segs, radius1=rad, radius2=0.0, depth=hgt,
                                    matrix=Matrix.Translation((0, 0, z + hgt * 0.5)) @
                                    Matrix.Rotation(rnd.uniform(0, 6.28), 4, "Z"))
        for v in ret["verts"]:
            if v.co.z < z + 0.01:
                v.co.x *= rnd.uniform(0.85, 1.12)
                v.co.y *= rnd.uniform(0.85, 1.12)
                v.co.z -= rnd.uniform(0.0, 0.35)
        z += hgt * 0.52
    me_t = bm_to_mesh(name + "_T", bm_t)
    me_f = bm_to_mesh(name + "_F", bm_f)
    # ek mesh, 2 material
    bm = bmesh.new()
    bm.from_mesh(me_t)
    for f in bm.faces:
        f.material_index = 0
    bm2 = bmesh.new()
    bm2.from_mesh(me_f)
    tmp = bpy.data.meshes.new("tmp")
    bm2.to_mesh(tmp)
    bm.from_mesh(tmp)
    for f in bm.faces[len(me_t.polygons):]:
        f.material_index = 1
    bm2.free()
    me = bm_to_mesh(name, bm, [M["trunk"], M["pine"]])
    for p in me.polygons:
        p.use_smooth = p.material_index == 0
    for m in (me_t, me_f, tmp):
        bpy.data.meshes.remove(m)
    return me


def leafy_mesh(name, M, seed):
    rnd = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=7, radius1=0.28, radius2=0.16, depth=3.2,
                          matrix=Matrix.Translation((0, 0, 1.6)))
    for f in bm.faces:
        f.material_index = 0
    n0 = len(bm.faces)
    for k in range(6):
        c = Vector((rnd.uniform(-1.3, 1.3), rnd.uniform(-1.3, 1.3), rnd.uniform(3.6, 5.4)))
        r = rnd.uniform(1.5, 2.3)
        ret = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=r, matrix=Matrix.Translation(c))
        for v in ret["verts"]:
            d = noise.noise(v.co * 1.3 + Vector((seed, 0, 0)))
            v.co += (v.co - c).normalized() * d * 0.35
    for f in bm.faces[n0:]:
        f.material_index = 1
    me = bm_to_mesh(name, bm, [M["trunk"], M["leaf"]])
    for p in me.polygons:
        p.use_smooth = True
    return me


def scatter_vegetation(M):
    rnd = random.Random(CFG["seed"])
    noise.seed_set(CFG["seed"])
    coll = bpy.data.collections.new("Vegetation")
    bpy.context.scene.collection.children.link(coll)

    pines = [pine_mesh(f"Pine_{i}", M, 100 + i, tiers=7 + i % 3) for i in range(4)]
    leafy = [leafy_mesh(f"Leafy_{i}", M, 200 + i) for i in range(3)]

    def free(x, y):
        d = x - road_x(y)
        if abs(d) < 9.0 or (abs(d) < 13 and y < 28):
            return False
        if 24 < x < 60 and 36 < y < 70:         # stands ki jagah
            return False
        if 1 < x < 26 and 10 < y < 150:        # samundar/bridge ka view khula rakho
            return False
        if y < -30 or y > 175:
            return False
        h = terrain_h(x, y)
        return h > SEA_Z + 1.0

    n = 0
    tries = 0
    while n < CFG["trees_pine"] and tries < CFG["trees_pine"] * 40:
        tries += 1
        x, y = rnd.uniform(-170, 170), rnd.uniform(-25, 170)
        if not free(x, y):
            continue
        d = x - road_x(y)
        m = noise.fractal(Vector((x * 0.022 + 10, y * 0.022, 0)), 0.5, 2.0, 3)
        thr = -0.12 if d > 0 else 0.22
        if y < 20 and abs(d) < 30:
            thr += 0.35
        if m < thr:
            continue
        s = rnd.uniform(0.75, 1.5)
        o = link_obj("Pine", rnd.choice(pines), (x, y, terrain_h(x, y) - 0.25),
                     (0, 0, rnd.uniform(0, 6.28)), (s, s, s * rnd.uniform(0.9, 1.25)), coll)
        n += 1
    log("pines:", n)

    n = 0
    tries = 0
    while n < CFG["trees_leafy"] and tries < 4000:
        tries += 1
        x, y = rnd.uniform(-75, -14), rnd.uniform(-5, 70)
        d = x - road_x(y)
        if d > -17 or not free(x, y):
            continue
        s = rnd.uniform(0.8, 1.35)
        link_obj("Leafy", rnd.choice(leafy), (x, y, terrain_h(x, y) - 0.2),
                 (0, 0, rnd.uniform(0, 6.28)), (s, s, s), coll)
        n += 1
    log("leafy trees:", n)


def import_asset_variants(gltf_path):
    """gltf import karke meshes ko ek side collection mein rakho (instance source)."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(gltf_path))
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH"]
    for m in meshes:
        if m.parent:
            mw = m.matrix_world.copy()
            m.parent = None
            m.matrix_world = mw
    for o in new:
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    out = []
    for m in meshes:
        for c in list(m.users_collection):
            c.objects.unlink(m)
        out.append(m)
    return out


def scatter_assets():
    rnd = random.Random(CFG["seed"] + 5)
    coll = bpy.data.collections.new("Grass_Rocks")
    bpy.context.scene.collection.children.link(coll)
    gp = ASSETS_DIR / "models" / "grass_medium_01" / "grass_medium_01_2k.gltf"
    rp = ASSETS_DIR / "models" / "rock_moss_set_02" / "rock_moss_set_02_2k.gltf"

    if gp.exists() and CFG["grass"] > 0:
        vs = [m for m in import_asset_variants(gp) if len(m.data.polygons) < 1500]
        n = tries = 0
        while vs and n < CFG["grass"] and tries < CFG["grass"] * 30:
            tries += 1
            y = rnd.uniform(-14, 40)
            d = rnd.choice((-1, 1)) * rnd.uniform(ROAD_HALF + 2.6, ROAD_HALF + 20)
            x = road_x(y) + d
            if 24 < x < 60 and 36 < y < 70:
                continue
            s = rnd.uniform(1.5, 3.4)
            link_obj("Grass", rnd.choice(vs).data, (x, y, terrain_h(x, y) - 0.02),
                     (0, 0, rnd.uniform(0, 6.28)), (s, s, s), coll)
            n += 1
        log("grass tufts:", n)
    if rp.exists() and CFG["rocks"] > 0:
        vs = import_asset_variants(rp)
        n = tries = 0
        while vs and n < CFG["rocks"] and tries < 4000:
            tries += 1
            y = rnd.uniform(10, 105)
            side = rnd.choice((-1, 1))
            d = side * rnd.uniform(ROAD_HALF + 3, ROAD_HALF + 30)
            x = road_x(y) + d
            if terrain_h(x, y) < SEA_Z + 1.0 or (24 < x < 60 and 36 < y < 70):
                continue
            s = rnd.uniform(1.2, 3.4)
            link_obj("Rock", rnd.choice(vs).data, (x, y, terrain_h(x, y) + 0.1 * s),
                     (rnd.uniform(-0.2, 0.2), rnd.uniform(-0.2, 0.2), rnd.uniform(0, 6.28)), (s, s, s), coll)
            n += 1
        log("rocks:", n)


# ------------------------------------------------------------------ props: fence, stands, bridge
def build_fence(M):
    post = box_mesh("Fence_Post", M["wood"])
    rail = box_mesh("Fence_Rail", M["wood"])
    ys = [y for y in [6 + 2.4 * k for k in range(16)]]
    pts = []
    for y in ys:
        x = road_x(y) - 10.5
        pts.append(Vector((x, y, terrain_h(x, y))))
    for p in pts:
        link_obj("Post", post, (p.x, p.y, p.z + 0.55), scale=(0.12, 0.12, 1.1))
    for a, b in zip(pts[:-1], pts[1:]):
        for hz in (0.5, 0.95):
            A, B = a + Vector((0, 0, hz)), b + Vector((0, 0, hz))
            mid, dv = (A + B) / 2, B - A
            ang = math.atan2(dv.y, dv.x)
            pitch = math.atan2(dv.z, math.hypot(dv.x, dv.y))
            o = link_obj("Rail", rail, mid, (0, -pitch, ang), (dv.length, 0.07, 0.09))
            o.rotation_mode = "ZYX"
            o.rotation_euler = (0, -pitch, ang)


def build_stands():
    cols = [(0.95, 0.20, 0.55), (0.05, 0.75, 0.95), (0.10, 0.30, 0.95), (0.95, 0.10, 0.10),
            (0.10, 0.80, 0.25), (0.98, 0.78, 0.05), (0.60, 0.20, 0.90), (1.0, 0.45, 0.05)]
    mats = [mat_basic(f"Stand_{i}", c, rough=0.45) for i, c in enumerate(cols)]
    cube = box_mesh("Stand_Cube")
    yaw = math.radians(-14)
    origin = Vector((33.0, 50.0, 0.0))
    steps, run, rise, wid = 9, 1.5, 0.5, 12.0
    base_z = terrain_h(origin.x + 6, origin.y) - 0.6
    for i in range(steps):
        local = Vector((i * run, 0, 0))
        p = origin + Matrix.Rotation(yaw, 3, "Z") @ local
        top = base_z + (i + 1) * rise
        bottom = base_z - 2.5
        o = link_obj(f"Step_{i}", cube, (p.x, p.y, (top + bottom) / 2), (0, 0, yaw),
                     (run, wid, top - bottom))
        o.data = cube.copy()
        o.data.materials.clear()
        o.data.materials.append(mats[i % len(mats)])


def poly_tube(name, pts, radius, mat):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 2
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for p, c in zip(sp.points, pts):
        p.co = (c[0], c[1], c[2], 1.0)
    cu.materials.append(mat)
    o = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(o)
    return o


def build_bridge(M):
    y = BRIDGE_Y
    x0 = road_x(y) + BRIDGE_D0
    x1 = road_x(y) + BRIDGE_D1
    L = x1 - x0
    cx = (x0 + x1) / 2
    dz = BRIDGE_Z
    deck = box_mesh("Bridge_Deck", M["concrete"])
    link_obj("Bridge_Deck", deck, (cx, y, dz - 0.35), scale=(L + 8, 6.4, 0.7))
    # kinaare ki pillar/abutments
    for sx in (x0 - 2.0, x1 + 2.0):
        link_obj("Abutment", box_mesh("Abut", M["concrete"]), (sx, y, dz / 2 - 3.5), scale=(5, 6.4, dz + 7))
    arch_h = 8.0
    for sy in (-2.9, 2.9):
        pts = []
        N = 28
        for i in range(N + 1):
            t = i / N * 2 - 1
            pts.append((cx + t * L / 2, y + sy, dz + arch_h * (1 - t * t)))
        poly_tube(f"Arch_{sy}", pts, 0.28, M["steel_red"])
        for i in range(2, N - 1, 2):
            px, py, pz = pts[i]
            poly_tube(f"Hanger_{sy}_{i}", [(px, py, dz), (px, py, pz)], 0.05, M["steel_red"])
    # upar ki aadi baar
    for i in range(4, 25, 5):
        t = i / 28 * 2 - 1
        px = cx + t * L / 2
        pz = dz + arch_h * (1 - t * t)
        poly_tube(f"Brace_{i}", [(px, y - 2.9, pz), (px, y + 2.9, pz)], 0.12, M["steel_red"])


# ------------------------------------------------------------------ car
def load_car(sc, M):
    path = CARS_DIR / CFG["car_file"]
    if not path.exists():
        raise SystemExit(f"{TAG} Car file nahi mili: {path}")
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new("Car_Root", None)
    sc.collection.objects.link(root)
    for o in new:
        if o.parent is None:
            o.parent = root
    meshes = [o for o in new if o.type == "MESH"]
    bpy.context.view_layer.update()

    def bbox():
        pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
        return (Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
                Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))))

    mn, mx = bbox()
    s = CFG["car_length"] / max(mx.y - mn.y, 0.1)
    root.scale = (s, s, s)
    root.rotation_euler = (0, 0, math.radians(CFG["car_yaw_deg"]))
    bpy.context.view_layer.update()
    mn, mx = bbox()
    c = (mn + mx) / 2
    px, py = CFG["car_pos"]
    root.location = (px - c.x, py - c.y, road_h(py) - mn.z)
    bpy.context.view_layer.update()

    # ---- paint
    col = (*CFG["car_color"][:3], 1.0)
    painted = 0
    car_mats = {sl.material for o in meshes for sl in o.material_slots if sl.material}
    for m in car_mats:
        if m.name.startswith("Paint") and m.node_tree:
            b = m.node_tree.nodes.get("Principled BSDF")
            if b and not b.inputs["Base Color"].is_linked:
                setin(b, "Base Color", col)
                setin(b, "Metallic", 0.35)
                setin(b, "Roughness", 0.22)
                setin(b, "Coat Weight", 1.0)
                setin(b, "Coat Roughness", 0.03)
                m.diffuse_color = col
                painted += 1
    log("car paint materials:", painted)
    # glass ko halka transparent
    for m in car_mats:
        if m.name in ("Glass",) and m.node_tree:
            b = m.node_tree.nodes.get("Principled BSDF")
            if b:
                setin(b, "Transmission Weight", 0.92)
                setin(b, "Base Color", (0.35, 0.42, 0.45, 1))
                setin(b, "Roughness", 0.02)
                setin(b, "IOR", 1.45)
    return root, meshes


# ------------------------------------------------------------------ crash-test dummy
def part(name, kind, p1, p2, r, mat, coll_parent):
    p1, p2 = Vector(p1), Vector(p2)
    bm = bmesh.new()
    if kind == "limb":
        d = (p2 - p1)
        L = d.length
        quat = d.to_track_quat("Z", "Y")
        mtx = Matrix.Translation((p1 + p2) / 2) @ quat.to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=14, radius1=r, radius2=r * 0.78, depth=L, matrix=mtx)
        # gol sire
        for p, rr in ((p1, r), (p2, r * 0.78)):
            bmesh.ops.create_uvsphere(bm, u_segments=14, v_segments=8, radius=rr, matrix=Matrix.Translation(p))
    else:  # ellipsoid: p1=center, p2=(rx,ry,rz)
        sc = Matrix.Diagonal((p2.x, p2.y, p2.z, 1.0))
        bmesh.ops.create_uvsphere(bm, u_segments=18, v_segments=12, radius=1.0, matrix=Matrix.Translation(p1) @ sc)
    me = bm_to_mesh(name, bm, [mat])
    for p in me.polygons:
        p.use_smooth = True
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.parent = coll_parent
    return o


def build_dummy(M, root, car_meshes, cam_obj):
    """Pehle aage wale wheel ke paas (camera ke right wale side) crash dummy lita do."""
    wheel = None
    best = -1e9
    right = cam_obj.matrix_world.to_quaternion() @ Vector((1, 0, 0))
    right.z = 0
    right.normalize()
    for o in bpy.data.objects:
        if o.name.startswith("Wheel_F"):
            pos = o.matrix_world.translation
            sc_ = pos.dot(right)
            if sc_ > best:
                best, wheel = sc_, o
    if wheel is None:
        pos = Vector((CFG["car_pos"][0] + 1.0, CFG["car_pos"][1] - 1.5, 0))
    else:
        pos = wheel.matrix_world.translation.copy()
    gz = road_h(pos.y)
    ang = math.atan2(right.y, right.x)
    holder = bpy.data.objects.new("Dummy", None)
    bpy.context.scene.collection.objects.link(holder)
    holder.location = (pos.x + right.x * 0.55, pos.y + right.y * 0.55 + 0.2, gz)
    holder.rotation_euler = (0, 0, ang)
    jm, om = M["dummy_joint"], M["dummy"]
    P = lambda x, y, z: (x, y, z)  # noqa
    # torso / sar
    part("D_Head", "ell", P(0.80, 0, 0.115), P(0.115, 0.095, 0.115), 0, om, holder)
    part("D_Neck", "limb", P(0.64, 0, 0.10), P(0.72, 0, 0.11), 0.045, jm, holder)
    part("D_Chest", "ell", P(0.42, 0, 0.125), P(0.27, 0.175, 0.115), 0, om, holder)
    part("D_Abdomen", "ell", P(0.16, 0, 0.105), P(0.15, 0.13, 0.095), 0, jm, holder)
    part("D_Pelvis", "ell", P(-0.02, 0, 0.10), P(0.14, 0.17, 0.095), 0, om, holder)
    # haath
    for s, (el, wr, hd) in ((1, ((0.50, 0.46, 0.07), (0.40, 0.80, 0.055), (0.38, 0.93, 0.05))),
                            (-1, ((0.60, -0.40, 0.08), (0.85, -0.58, 0.07), (0.97, -0.62, 0.06)))):
        sh = (0.55, 0.20 * s, 0.10)
        part("D_Shoulder", "ell", P(*sh), P(0.065, 0.065, 0.065), 0, jm, holder)
        part("D_UpperArm", "limb", sh, el, 0.052, om, holder)
        part("D_Elbow", "ell", P(*el), P(0.05, 0.05, 0.05), 0, jm, holder)
        part("D_Forearm", "limb", el, wr, 0.045, om, holder)
        part("D_Hand", "ell", P(*hd), P(0.07, 0.04, 0.03), 0, jm, holder)
    # pair (gadi ke neeche ja rahe)
    for s, (kn, an, ft) in ((1, ((-0.44, 0.17, 0.085), (-0.90, 0.26, 0.07), (-1.02, 0.28, 0.055))),
                            (-1, ((-0.40, -0.12, 0.085), (-0.86, -0.18, 0.07), (-0.99, -0.21, 0.055)))):
        hp = (-0.02, 0.09 * s, 0.10)
        part("D_Hip", "ell", P(*hp), P(0.075, 0.075, 0.075), 0, jm, holder)
        part("D_Thigh", "limb", hp, kn, 0.075, om, holder)
        part("D_Knee", "ell", P(*kn), P(0.065, 0.065, 0.065), 0, jm, holder)
        part("D_Shin", "limb", kn, an, 0.058, om, holder)
        part("D_Foot", "ell", P(*ft), P(0.12, 0.05, 0.04), 0, jm, holder)
    log("dummy placed near", wheel.name if wheel else "car")


# ------------------------------------------------------------------ camera + render
def setup_camera(sc):
    cd = bpy.data.cameras.new("BeamNG_Cam")
    cd.lens = CFG["cam_lens"]
    cd.clip_end = 3000
    cam = bpy.data.objects.new("BeamNG_Cam", cd)
    sc.collection.objects.link(cam)
    cam.location = Vector(CFG["cam_loc"])
    d = Vector(CFG["cam_target"]) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    bpy.context.view_layer.update()
    return cam


def setup_render(sc, quick):
    r = sc.render
    r.engine = "CYCLES"
    prof = CFG["quick"] if quick else CFG["render"]
    r.resolution_x, r.resolution_y = prof["width"], prof["height"]
    r.resolution_percentage = 100
    r.image_settings.file_format = "PNG"
    cy = sc.cycles
    cy.samples = prof["samples"]
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.02
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    cy.max_bounces = 6
    cy.diffuse_bounces = 3
    cy.glossy_bounces = 4
    cy.transmission_bounces = 6
    cy.caustics_reflective = False
    cy.caustics_refractive = False
    sc.view_settings.view_transform = "AgX"
    for look in ("AgX - Punchy", "Punchy"):
        try:
            sc.view_settings.look = look
            break
        except Exception:
            continue
    sc.view_settings.exposure = 0.35
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dt in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = dt
                prefs.get_devices()
                if any(dd.type == dt for dd in prefs.devices):
                    for dd in prefs.devices:
                        dd.use = dd.type == dt
                    cy.device = "GPU"
                    log("GPU render:", dt)
                    break
            except Exception:
                continue
    except Exception:
        pass
    out = ROOT / "output" / ("preview/beamng_quick" if quick else "beamng_scene")
    out.parent.mkdir(parents=True, exist_ok=True)
    r.filepath = str(out)


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    quick = "quick" in args
    do_render = "render" in args or quick
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    noise.seed_set(CFG["seed"])

    M = build_materials()
    build_world(sc)
    build_terrain(M)
    build_road(M)
    build_sea(M)
    scatter_vegetation(M)
    scatter_assets()
    build_fence(M)
    build_stands()
    build_bridge(M)
    root, car_meshes = load_car(sc, M)
    cam = setup_camera(sc)
    if CFG["dummy"]:
        build_dummy(M, root, car_meshes, cam)
    setup_render(sc, quick)

    out = ROOT / "scene" / "beamng_scene.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log("Saved:", out)
    if do_render:
        log("Render shuru...")
        bpy.ops.render.render(write_still=True)
        log("Render done ->", sc.render.filepath + ".png")


if __name__ == "__main__":
    main()
