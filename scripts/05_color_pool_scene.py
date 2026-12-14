import bpy
import bmesh
import glob
import math
import random
from pathlib import Path
from mathutils import Vector, Matrix, noise

print("[scene-v4] Build start ho raha hai...", flush=True)

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
CARS_DIR = ROOT / "cars"

FPS = 30
END_FRAME = 480

# All 6 cars face forward (-Y) toward stairs & pools
CAR_SPECS = [
    {"file": "kei-hatchback.glb", "label": "Kei_Hatchback", "length": 3.5, "yaw": 0.0, "color": (1.00, 0.04, 0.08)},
    {"file": "rallycross-car.glb", "label": "Rallycross_Car", "length": 4.1, "yaw": 0.0, "color": (0.02, 0.36, 1.00)},
    {"file": "soft-top-4x4.glb", "label": "SoftTop_4x4", "length": 4.2, "yaw": 0.0, "color": (1.00, 0.84, 0.00)},
    {"file": "rally-raid-pickup.glb", "label": "Rally_Pickup", "length": 4.6, "yaw": 0.0, "color": (0.02, 0.90, 0.24)},
    {"file": "walk-in-parcel-van.glb", "label": "Parcel_Van", "length": 4.8, "yaw": 180.0, "color": (1.00, 0.34, 0.00)},
    {"file": "vintage-wedding-limousine.glb", "label": "Wedding_Limo", "length": 5.2, "yaw": 0.0, "color": (0.78, 0.06, 1.00)},
]

WHITE_PAINT = (0.94, 0.96, 1.00)
LANE_XS = [-22.5, -13.5, -4.5, 4.5, 13.5, 22.5]


def log(*args):
    print("[scene-v4]", *args, flush=True)


def setin(node, name, value):
    if name in node.inputs:
        node.inputs[name].default_value = value


def select_only(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def new_mat(name):
    m = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    return m


def mat_basic(name, color, metallic=0.0, rough=0.35, coat=0.0, emission=None, em_strength=4.0):
    m = new_mat(name)
    m.diffuse_color = (*color[:3], 1.0)
    b = m.node_tree.nodes.get("Principled BSDF")
    setin(b, "Base Color", (*color[:3], 1.0))
    setin(b, "Metallic", metallic)
    setin(b, "Roughness", rough)
    setin(b, "Coat Weight", coat)
    setin(b, "Coat Roughness", 0.03)
    if emission:
        setin(b, "Emission Color", (*emission[:3], 1.0))
        setin(b, "Emission Strength", em_strength)
    return m


def find_tex(folder, key):
    hits = glob.glob(str(folder / f"*_{key}.*"))
    return hits[0] if hits else None


def mat_pbr(name, tex_id, scale_xy):
    folder = ASSETS_DIR / "textures" / (tex_id or "_none_")
    diff = find_tex(folder, "Diffuse")
    if not diff:
        return None
    m = new_mat(name)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale_xy[0], scale_xy[1], 1.0)
    nt.links.new(tc.outputs["UV"], mp.inputs[0])

    def load_img(key, is_color=False):
        p = find_tex(folder, key)
        if not p:
            return None
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(p)
        if not is_color:
            n.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mp.outputs[0], n.inputs[0])
        return n

    d = load_img("Diffuse", True)
    nt.links.new(d.outputs[0], b.inputs["Base Color"])
    r = load_img("Rough")
    if r:
        nt.links.new(r.outputs[0], b.inputs["Roughness"])
    n = load_img("nor_gl")
    if n:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(n.outputs[0], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
    return m


def make_box(name, size, loc, mat):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if mat:
        o.data.materials.append(mat)
    return o


def add_rb(obj, rb_type, mass=1.0, shape="BOX", friction=0.7, bounce=0.1, margin=0.004):
    select_only(obj)
    bpy.ops.rigidbody.object_add()
    rb = obj.rigid_body
    rb.type = rb_type
    rb.mass = mass
    rb.collision_shape = shape
    rb.friction = friction
    rb.restitution = bounce
    rb.use_margin = True
    rb.collision_margin = margin
    obj.select_set(False)
    return rb


def iter_fcurves(obj):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    act = ad.action
    if hasattr(act, "fcurves"):
        yield from act.fcurves
        return
    for layer in act.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                yield from cb.fcurves


def make_linear(obj):
    for fc in iter_fcurves(obj):
        if fc.data_path in ("location", "rotation_euler") or fc.data_path.startswith("rigid_body"):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
                kp.handle_left_type = kp.handle_right_type = "VECTOR"


# ----------------------------------------------------------------- 1. Bright Daylight + High-Contrast Stage Lighting
def build_world_and_lights(sc):
    sc.world = bpy.data.worlds.new("Bright_World")
    if bpy.app.version < (5, 0, 0):
        sc.world.use_nodes = True
    nt = sc.world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])

    hdris = glob.glob(str(ASSETS_DIR / "hdri" / "*.hdr")) + glob.glob(str(ASSETS_DIR / "hdri" / "*.exr"))
    if hdris:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdris[0])
        nt.links.new(env.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 1.15
    else:
        sky = nt.nodes.new("ShaderNodeTexSky")
        nt.links.new(sky.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 0.75

    sun_data = bpy.data.lights.new("Bright_Sun", type="SUN")
    sun_data.energy = 3.8
    sun_data.color = (1.0, 0.98, 0.94)
    sun = bpy.data.objects.new("Bright_Sun", sun_data)
    sun.rotation_euler = (math.radians(44), math.radians(20), math.radians(-30))
    sc.collection.objects.link(sun)

    for idx, lx in enumerate([-16.0, 0.0, 16.0]):
        area_data = bpy.data.lights.new(f"Pool_Light_{idx}", type="AREA")
        area_data.shape = "RECTANGLE"
        area_data.size = 18.0
        area_data.size_y = 22.0
        area_data.energy = 2600.0
        area = bpy.data.objects.new(f"Pool_Light_{idx}", area_data)
        area.location = (lx, 12.0, 16.0)
        area.rotation_euler = (math.radians(15), 0.0, 0.0)
        sc.collection.objects.link(area)


# ----------------------------------------------------------------- 2. Dark Stage, Stairs, 6 Deep Pools & Road
def build_arena_and_ground(sc):
    grass_mat = mat_pbr("Poly_Grass", "aerial_grass_rock", (90.0, 90.0)) or mat_basic("Grass_Bright", (0.06, 0.22, 0.04), rough=0.85)
    road_mat = mat_pbr("Poly_Asphalt", "asphalt_02", (60.0, 2.5)) or mat_basic("Road_Asphalt", (0.025, 0.026, 0.03), rough=0.78)
    dark_stage = mat_basic("Stage_Obsidian", (0.010, 0.012, 0.016), metallic=0.45, rough=0.20, coat=0.95)
    stair_dark = mat_basic("Stair_Dark", (0.018, 0.020, 0.026), metallic=0.2, rough=0.42)
    cyan_glow = mat_basic("Neon_Cyan", (0.05, 0.92, 1.0), emission=(0.05, 0.92, 1.0), em_strength=6.0)
    white_glow = mat_basic("Neon_White", (0.95, 0.97, 1.0), emission=(0.95, 0.97, 1.0), em_strength=3.5)
    road_line_mat = mat_basic("Road_WhiteLine", (0.92, 0.92, 0.90), rough=0.4)

    g_front = make_box("Ground_Front", (440.0, 180.0, 1.0), (0.0, -87.2, -0.52), grass_mat)
    add_rb(g_front, "PASSIVE", shape="BOX", friction=0.85)

    g_back = make_box("Ground_Back", (440.0, 180.0, 1.0), (0.0, 102.2, -0.52), grass_mat)
    add_rb(g_back, "PASSIVE", shape="BOX", friction=0.85)

    g_left = make_box("Ground_Left", (192.6, 9.4, 1.0), (-123.7, 7.5, -0.52), grass_mat)
    add_rb(g_left, "PASSIVE", shape="BOX", friction=0.85)

    g_right = make_box("Ground_Right", (192.6, 9.4, 1.0), (123.7, 7.5, -0.52), grass_mat)
    add_rb(g_right, "PASSIVE", shape="BOX", friction=0.85)

    road = make_box("Main_Road", (440.0, 9.0, 1.0), (0.0, -2.0, -0.50), road_mat)
    add_rb(road, "PASSIVE", shape="BOX", friction=0.90)

    bm = bmesh.new()
    for x in range(-180, 181, 8):
        bmesh.ops.create_cube(
            bm, size=1.0,
            matrix=Matrix.Translation((x, -2.0, 0.004)) @ Matrix.Diagonal((3.5, 0.16, 0.005, 1.0))
        )
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0.0, 2.2, 0.004)) @ Matrix.Diagonal((440.0, 0.16, 0.005, 1.0)))
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0.0, -6.2, 0.004)) @ Matrix.Diagonal((440.0, 0.16, 0.005, 1.0)))
    me = bpy.data.meshes.new("Road_Markings_Mesh")
    bm.to_mesh(me)
    bm.free()
    mk = bpy.data.objects.new("Road_Markings", me)
    sc.collection.objects.link(mk)
    mk.data.materials.append(road_line_mat)

    # Full Dark Stage
    stage = make_box("Dark_Stage_Platform", (54.8, 8.8, 3.60), (0.0, 22.4, 1.80), dark_stage)
    add_rb(stage, "PASSIVE", shape="BOX", friction=0.75)

    make_box("Dark_Stage_BackRail", (55.2, 0.45, 1.05), (0.0, 26.75, 4.12), dark_stage)
    make_box("Dark_Stage_FrontLED", (54.8, 0.14, 0.10), (0.0, 17.98, 3.56), cyan_glow)
    make_box("Dark_Stage_BackLED", (55.2, 0.14, 0.10), (0.0, 26.72, 4.66), cyan_glow)

    # Stairs
    num_steps = 12
    step_depth = 5.8 / num_steps
    step_height = 3.60 / num_steps
    for s in range(num_steps):
        yc = 18.0 - (s + 0.5) * step_depth
        top_z = 3.60 - s * step_height
        step = make_box(f"Dark_Stair_{s+1}", (54.2, step_depth + 0.04, top_z), (0.0, yc, top_z * 0.5), stair_dark)
        add_rb(step, "PASSIVE", shape="BOX", friction=0.35, bounce=0.12)
        if s % 2 == 0:
            make_box(f"Stair_LED_{s+1}", (53.8, 0.05, 0.03), (0.0, yc - step_depth * 0.45, top_z + 0.005), white_glow)

    # 6 Separate Deep Pools
    POOL_DEPTH = 2.50
    pool_floor = make_box("Deep_Pools_Floor", (55.6, 9.6, 0.40), (0.0, 7.6, -POOL_DEPTH - 0.20), dark_stage)
    add_rb(pool_floor, "PASSIVE", shape="BOX", friction=0.7, bounce=0.1)

    front_wall = make_box("Pools_Front_Wall", (55.6, 0.45, POOL_DEPTH + 0.12), (0.0, 2.80, (-POOL_DEPTH + 0.12) * 0.5), dark_stage)
    add_rb(front_wall, "PASSIVE", shape="BOX", friction=0.5, bounce=0.2)

    divider_xs = [-27.0, -18.0, -9.0, 0.0, 9.0, 18.0, 27.0]
    for idx, dx in enumerate(divider_xs):
        p_div = make_box(f"Pool_Divider_{idx}", (0.65, 9.4, POOL_DEPTH + 0.18), (dx, 7.5, (-POOL_DEPTH + 0.18) * 0.5), dark_stage)
        add_rb(p_div, "PASSIVE", shape="BOX", friction=0.4, bounce=0.2)

        s_curb = make_box(f"Stair_Curb_{idx}", (0.55, 14.6, 4.05), (dx, 19.5, 2.025), dark_stage)
        add_rb(s_curb, "PASSIVE", shape="BOX", friction=0.3, bounce=0.1)

    for i, spec in enumerate(CAR_SPECS):
        lx = LANE_XS[i]
        rim_mat = mat_basic(f"Pool_RimGlow_{spec['label']}", spec["color"], emission=spec["color"], em_strength=4.5)
        make_box(f"Rim_Front_{i}", (8.2, 0.12, 0.08), (lx, 2.80, 0.14), rim_mat)
        make_box(f"Rim_Left_{i}", (0.10, 9.2, 0.08), (lx - 4.15, 7.5, 0.20), rim_mat)
        make_box(f"Rim_Right_{i}", (0.10, 9.2, 0.08), (lx + 4.15, 7.5, 0.20), rim_mat)


# ----------------------------------------------------------------- 3. Full Scenic Environment (River, Arch Bridge, Hills & Trees)
def build_nature_environment(sc):
    hill_mat = new_mat("Env_Hill_Mat")
    hill_mat.diffuse_color = (0.08, 0.24, 0.05, 1.0)
    nt = hill_mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.85
    geom = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geom.outputs["Position"], sep.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.0
    mr.inputs["From Max"].default_value = 24.0
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.08
    ramp.color_ramp.elements[0].color = (0.06, 0.22, 0.04, 1.0)
    e1 = ramp.color_ramp.elements.new(0.55)
    e1.color = (0.14, 0.22, 0.06, 1.0)
    ramp.color_ramp.elements[1].position = 0.90
    ramp.color_ramp.elements[1].color = (0.28, 0.26, 0.22, 1.0)
    nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    water_mat = new_mat("Env_Water_Mat")
    water_mat.diffuse_color = (0.03, 0.25, 0.40, 1.0)
    wnt = water_mat.node_tree
    wbsdf = wnt.nodes.get("Principled BSDF")
    wbsdf.inputs["Base Color"].default_value = (0.02, 0.22, 0.34, 1.0)
    wbsdf.inputs["Roughness"].default_value = 0.04
    wbsdf.inputs["Coat Weight"].default_value = 1.0
    wgeom = wnt.nodes.new("ShaderNodeNewGeometry")
    wnoise = wnt.nodes.new("ShaderNodeTexNoise")
    wnoise.inputs["Scale"].default_value = 1.6
    wbump = wnt.nodes.new("ShaderNodeBump")
    wbump.inputs["Strength"].default_value = 0.14
    wnt.links.new(wgeom.outputs["Position"], wnoise.inputs["Vector"])
    wnt.links.new(wnoise.outputs["Fac"], wbump.inputs["Height"])
    wnt.links.new(wbump.outputs["Normal"], wbsdf.inputs["Normal"])

    make_box("Env_River_Water", (440.0, 54.0, 0.08), (0.0, 58.0, 0.04), water_mat)

    BX, YS, YE, BW = 26.0, 28.0, 88.0, 8.5

    def deck_z(y):
        t = max(0.0, min(1.0, (y - YS) / (YE - YS)))
        return 0.15 + 3.4 * math.sin(math.pi * t)

    def arch_z(y):
        t = max(0.0, min(1.0, (y - YS) / (YE - YS)))
        return 0.30 + 9.8 * math.sin(math.pi * t)

    b_conc = mat_basic("Env_Bridge_Concrete", (0.45, 0.46, 0.48), rough=0.72)
    b_road = mat_basic("Env_Bridge_Road", (0.06, 0.06, 0.07), rough=0.80)
    b_steel = mat_basic("Env_Bridge_Steel", (0.95, 0.06, 0.08), metallic=0.65, rough=0.28)

    def curved_strip(name, xc, wx, zf, top_off, bot_off, segs, mat):
        mesh = bpy.data.meshes.new(name)
        obj = bpy.data.objects.new(name, mesh)
        sc.collection.objects.link(obj)
        bm = bmesh.new()
        hx = wx * 0.5
        rings = []
        for i in range(segs + 1):
            y = YS + (YE - YS) * (i / segs)
            z = zf(y)
            rings.append((
                bm.verts.new((xc - hx, y, z + bot_off)),
                bm.verts.new((xc + hx, y, z + bot_off)),
                bm.verts.new((xc + hx, y, z + top_off)),
                bm.verts.new((xc - hx, y, z + top_off)),
            ))
        for i in range(segs):
            a, b = rings[i], rings[i + 1]
            bm.faces.new((a[0], a[1], b[1], b[0]))
            bm.faces.new((a[3], b[3], b[2], a[2]))
            bm.faces.new((a[0], b[0], b[3], a[3]))
            bm.faces.new((a[1], a[2], b[2], b[1]))
        bm.faces.new((rings[0][0], rings[0][3], rings[0][2], rings[0][1]))
        bm.faces.new((rings[-1][0], rings[-1][1], rings[-1][2], rings[-1][3]))
        bm.to_mesh(mesh)
        bm.free()
        obj.data.materials.append(mat)

    curved_strip("Env_Bridge_Base", BX, BW + 0.6, deck_z, 0.0, -0.45, 44, b_conc)
    curved_strip("Env_Bridge_Asphalt", BX, BW - 0.8, deck_z, 0.04, 0.0, 44, b_road)
    curved_strip("Env_Bridge_RailL", BX - BW * 0.5, 0.35, deck_z, 0.85, -0.1, 44, b_conc)
    curved_strip("Env_Bridge_RailR", BX + BW * 0.5, 0.35, deck_z, 0.85, -0.1, 44, b_conc)
    curved_strip("Env_Bridge_ArchL", BX - BW * 0.5, 0.45, arch_z, 0.35, -0.35, 44, b_steel)
    curved_strip("Env_Bridge_ArchR", BX + BW * 0.5, 0.45, arch_z, 0.35, -0.35, 44, b_steel)

    for i in range(1, 14):
        hy = YS + (YE - YS) * (i / 14.0)
        dz, az = deck_z(hy), arch_z(hy)
        if az - dz > 0.3:
            for s_idx, sx in enumerate([BX - BW * 0.5, BX + BW * 0.5]):
                bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=0.08, depth=az - dz, location=(sx, hy, (az + dz) * 0.5))
                h = bpy.context.active_object
                h.name = f"Env_Bridge_Hanger_{i}_{s_idx}"
                h.data.materials.append(b_steel)

    for p_idx, py in enumerate([42.0, 58.0, 74.0]):
        dz = deck_z(py)
        for s_idx, sx in enumerate([BX - 3.0, BX + 3.0]):
            make_box(f"Env_Bridge_Pillar_{p_idx}_{s_idx}", (1.1, 1.3, dz + 0.3), (sx, py, (dz - 0.3) * 0.5), b_conc)

    def build_small_hills(name, cx, cy, lx, wy, max_h, seed_off):
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=120, y_subdivisions=60, size=1.0, location=(cx, cy, -0.05))
        hill = bpy.context.active_object
        hill.name = name
        hill.scale = (lx, wy, 1.0)
        bpy.ops.object.transform_apply(scale=True)
        hx, hy = lx * 0.5, wy * 0.5
        for v in hill.data.vertices:
            wx, wy_w = v.co.x + cx, v.co.y + cy
            mask = max(0.0, 1.0 - (abs(v.co.y) / hy) ** 2.2) * max(0.0, 1.0 - (abs(v.co.x) / hx) ** 2.6)
            n1 = max(0.0, 1.0 - abs(noise.fractal(Vector((wx * 0.028, wy_w * 0.028, seed_off)), 0.85, 2.0, 5)))
            n2 = noise.fractal(Vector((wx * 0.07, wy_w * 0.07, seed_off + 6.0)), 0.8, 2.0, 4) * 0.14
            v.co.z = max(0.0, (n1 ** 1.35 + n2)) * max_h * mask
        for p in hill.data.polygons:
            p.use_smooth = True
        hill.data.materials.append(hill_mat)

    build_small_hills("Env_Hills_Left", -64.0, 20.0, 68.0, 75.0, 17.0, 2.1)
    build_small_hills("Env_Hills_Right", 68.0, 20.0, 68.0, 75.0, 17.0, 5.7)
    build_small_hills("Env_Hills_AcrossRiver", 0.0, 118.0, 320.0, 65.0, 22.0, 9.4)

    rng = random.Random(42)
    tree_colls = []
    for mid in ("tree_small_02", "pine_sapling_small"):
        folder = ASSETS_DIR / "models" / mid
        files = glob.glob(str(folder / "*.gltf")) + glob.glob(str(folder / "*.glb"))
        if not files:
            continue
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=files[0])
        imported = [o for o in bpy.data.objects if o not in before]
        coll = bpy.data.collections.new("SRC_" + mid)
        sc.collection.children.link(coll)
        for o in imported:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            coll.objects.link(o)
        bpy.context.view_layer.layer_collection.children[coll.name].exclude = True
        tree_colls.append(coll)

    if tree_colls:
        for i in range(135):
            tx = rng.uniform(-75.0, 75.0)
            ty = rng.choice([
                rng.uniform(-35.0, -8.5),
                rng.uniform(27.5, 30.2),
                rng.uniform(86.5, 98.0),
                rng.uniform(-5.0, 26.0),
            ])
            if -31.0 <= tx <= 31.0 and -24.0 <= ty <= 27.3:
                continue
            if 20.0 <= tx <= 32.0 and 26.0 <= ty <= 90.0:
                continue
            e = bpy.data.objects.new(f"Env_Tree_{i}", None)
            e.instance_type = "COLLECTION"
            e.instance_collection = rng.choice(tree_colls)
            e.location = (tx, ty, -0.02)
            e.rotation_euler[2] = rng.uniform(0, math.tau)
            s = rng.uniform(1.0, 1.9)
            e.scale = (s, s, s)
            e.empty_display_size = 0.1
            sc.collection.objects.link(e)


# ----------------------------------------------------------------- 4. Exact-Size Football Template & Pool Filling
def create_football_mesh(name, target_diameter, color):
    fb_path = CARS_DIR / "football-v1-lod0.glb"
    fb = None
    if fb_path.exists():
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(fb_path))
        imported = [o for o in bpy.data.objects if o not in before]
        meshes = [o for o in imported if o.type == "MESH"]
        for m in meshes:
            if m.parent:
                mw = m.matrix_world.copy()
                m.parent = None
                m.matrix_world = mw
            if m.data and m.data.users > 1:
                m.data = m.data.copy()
        for o in imported:
            if o.type != "MESH" and o.name in bpy.data.objects:
                bpy.data.objects.remove(o, do_unlink=True)
        if meshes:
            select_only(meshes[0])
            for extra in meshes[1:]:
                extra.select_set(True)
            if len(meshes) > 1:
                bpy.ops.object.join()
            fb = bpy.context.active_object
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
            bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
            fb.location = (0.0, 0.0, 0.0)
            pts = [Vector(c) for c in fb.bound_box]
            dx = max(v.x for v in pts) - min(v.x for v in pts)
            dy = max(v.y for v in pts) - min(v.y for v in pts)
            dz = max(v.z for v in pts) - min(v.z for v in pts)
            cur_diam = max(dx, dy, dz, 0.001)
            s = target_diameter / cur_diam
            fb.scale = (s, s, s)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    if fb is None:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=14, radius=target_diameter * 0.5, location=(0, 0, 0))
        fb = bpy.context.active_object

    fb.name = name
    primary_mat = mat_basic(f"{name}_Primary", color, metallic=0.1, rough=0.22, coat=1.0, emission=color, em_strength=0.18)
    panel_mat = mat_basic(f"{name}_Panel", (0.96, 0.97, 0.99), metallic=0.05, rough=0.25, coat=1.0)

    if len(fb.material_slots) >= 2:
        fb.material_slots[0].material = primary_mat
        for idx in range(1, len(fb.material_slots)):
            fb.material_slots[idx].material = panel_mat
    else:
        fb.data.materials.clear()
        fb.data.materials.append(primary_mat)

    return fb


def populate_football_pools(sc):
    template = create_football_mesh("Football_Pool_Template", 0.46, (1.0, 0.1, 0.1))

    rb = add_rb(template, "ACTIVE", mass=0.35, shape="SPHERE", friction=0.4, bounce=0.65, margin=0.004)
    rb.linear_damping = 0.12
    rb.angular_damping = 0.20
    rb.use_deactivation = True
    rb.use_start_deactivated = True

    rb_coll = sc.rigidbody_world.collection
    rng = random.Random(77)

    z_layers = [-2.20, -1.64, -1.08, -0.52]
    xs_local = [-3.30, -2.20, -1.10, 0.0, 1.10, 2.20, 3.30]
    ys_pool = [3.55, 4.70, 5.85, 7.00, 8.15, 9.30, 10.45, 11.55]

    total_balls = 0
    for pool_idx, spec in enumerate(CAR_SPECS):
        lx = LANE_XS[pool_idx]
        p_mat = mat_basic(f"Ball_Pri_{spec['label']}", spec["color"], metallic=0.1, rough=0.20, coat=1.0, emission=spec["color"], em_strength=0.20)
        w_mat = mat_basic(f"Ball_Wht_{spec['label']}", (0.96, 0.97, 0.99), metallic=0.05, rough=0.24, coat=1.0)

        for layer_i, lz in enumerate(z_layers):
            shift = 0.28 if (layer_i % 2 == 1) else -0.28
            for xi in xs_local:
                for yi in ys_pool:
                    bx = lx + xi + shift + rng.uniform(-0.10, 0.10)
                    by = yi + rng.uniform(-0.10, 0.10)
                    bz = lz + rng.uniform(-0.03, 0.03)
                    if abs(bx - lx) > 3.75 or by < 3.25 or by > 11.85:
                        continue
                    dup = template.copy()
                    dup.data = template.data.copy()
                    dup.name = f"Ball_P{pool_idx}_{total_balls}"
                    dup.location = (bx, by, bz)
                    dup.rotation_euler = (rng.uniform(0, math.tau), rng.uniform(0, math.tau), rng.uniform(0, math.tau))
                    if len(dup.material_slots) >= 2:
                        dup.material_slots[0].material = p_mat
                        for s_i in range(1, len(dup.material_slots)):
                            dup.material_slots[s_i].material = w_mat
                    else:
                        dup.data.materials.clear()
                        dup.data.materials.append(p_mat)
                    sc.collection.objects.link(dup)
                    if rb_coll and dup.name not in rb_coll.objects:
                        rb_coll.objects.link(dup)
                    total_balls += 1

    bpy.data.objects.remove(template, do_unlink=True)
    log(f"Total {total_balls} exact-size bright footballs 6 deep pools mein fill ho gayi!")


# ----------------------------------------------------------------- 5. Vehicles with Football Tires & Color Change
def is_non_paint_material(mat):
    n = mat.name.lower()
    skip_words = (
        "glass", "window", "windshield", "tire", "tyre", "rubber", "wheel",
        "rim", "chrome", "metal", "steel", "light", "lamp", "emissive",
        "interior", "seat", "grill", "black", "dark", "mirror", "plate", "alpha"
    )
    if any(w in n for w in skip_words):
        return True
    if mat.node_tree:
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            if "Transmission Weight" in bsdf.inputs and bsdf.inputs["Transmission Weight"].default_value > 0.2:
                return True
            if "Emission Strength" in bsdf.inputs and bsdf.inputs["Emission Strength"].default_value > 0.4:
                return True
            col = bsdf.inputs["Base Color"].default_value
            lum = 0.2126 * col[0] + 0.7152 * col[1] + 0.0722 * col[2]
            if not bsdf.inputs["Base Color"].is_linked and lum < 0.08:
                return True
    return False


def setup_vehicle_paint(meshes):
    paint_bsdfs, mix_nodes, seen = [], [], set()
    for m_obj in meshes:
        for slot in m_obj.material_slots:
            mat = slot.material
            if not mat or mat.name in seen:
                continue
            seen.add(mat.name)
            if is_non_paint_material(mat):
                continue
            if bpy.app.version < (5, 0, 0):
                mat.use_nodes = True
            mat.diffuse_color = (*WHITE_PAINT, 1.0)
            nt = mat.node_tree
            bsdf = nt.nodes.get("Principled BSDF")
            if not bsdf:
                continue
            setin(bsdf, "Metallic", 0.30)
            setin(bsdf, "Roughness", 0.16)
            setin(bsdf, "Coat Weight", 1.0)
            setin(bsdf, "Coat Roughness", 0.03)
            base_in = bsdf.inputs["Base Color"]
            if base_in.is_linked:
                orig_socket = base_in.links[0].from_socket
                nt.links.remove(base_in.links[0])
                mix = nt.nodes.new("ShaderNodeMix")
                mix.data_type = "RGBA"
                mix.blend_type = "MULTIPLY"
                mix.inputs[0].default_value = 1.0
                mix.inputs[7].default_value = (*WHITE_PAINT, 1.0)
                nt.links.new(orig_socket, mix.inputs[6])
                nt.links.new(mix.outputs[2], base_in)
                mix_nodes.append(mix)
            else:
                base_in.default_value = (*WHITE_PAINT, 1.0)
                paint_bsdfs.append(bsdf)
    return paint_bsdfs, mix_nodes


def load_physics_car_with_football_tires(sc, spec, idx):
    path = CARS_DIR / spec["file"]
    if not path.exists():
        log("WARNING: Car file nahi mili:", path)
        return None

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in imported if o.type == "MESH"]

    for m in meshes:
        if m.parent:
            mw = m.matrix_world.copy()
            m.parent = None
            m.matrix_world = mw
        # Make shared wheel/part meshes single-user before transform_apply!
        if m.data and m.data.users > 1:
            m.data = m.data.copy()

    for o in imported:
        if o.type != "MESH" and o.name in bpy.data.objects:
            bpy.data.objects.remove(o, do_unlink=True)

    # Apply exact yaw rotation (0 for standard cars, 180 for parcel van)
    yaw_mat = Matrix.Rotation(math.radians(spec["yaw"]), 4, "Z")
    for m in meshes:
        m.matrix_world = yaw_mat @ m.matrix_world
        select_only(m)
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bpy.context.view_layer.update()

    pts = [m.matrix_world @ Vector(c) for m in meshes for c in m.bound_box]
    min_x, max_x = min(v.x for v in pts), max(v.x for v in pts)
    min_y, max_y = min(v.y for v in pts), max(v.y for v in pts)
    min_z, max_z = min(v.z for v in pts), max(v.z for v in pts)

    cur_len = max(max_y - min_y, 0.1)
    scale_factor = spec["length"] / cur_len
    cx = (min_x + max_x) * 0.5
    cy = (min_y + max_y) * 0.5

    for m in meshes:
        m.location = (m.location - Vector((cx, cy, min_z))) * scale_factor
        m.scale = m.scale * scale_factor
        select_only(m)
        bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)
    bpy.context.view_layer.update()

    w_scaled = (max_x - min_x) * scale_factor
    l_scaled = (max_y - min_y) * scale_factor
    h_scaled = (max_z - min_z) * scale_factor

    # Detect existing road wheel meshes (excluding Steering_Wheel!)
    wheel_kw = ("wheel", "tire", "tyre", "rim")
    wheel_objs = [
        m for m in meshes
        if any(k in m.name.lower() for k in wheel_kw)
        and "steering" not in m.name.lower()
        and m.dimensions.y < l_scaled * 0.45
    ]

    wheel_positions = []
    wheel_diam = max(0.58, min(0.76, h_scaled * 0.44))

    if len(wheel_objs) >= 4:
        # Sort by Z ascending and pick the 4 lowest wheels just in case
        wheel_objs.sort(key=lambda o: o.matrix_world.translation.z)
        for wo in wheel_objs[:4]:
            w_pts = [wo.matrix_world @ Vector(c) for c in wo.bound_box]
            wx = (min(v.x for v in w_pts) + max(v.x for v in w_pts)) * 0.5
            wy = (min(v.y for v in w_pts) + max(v.y for v in w_pts)) * 0.5
            wz = (min(v.z for v in w_pts) + max(v.z for v in w_pts)) * 0.5
            wd = max(wo.dimensions.y, wo.dimensions.z, 0.54)
            wheel_positions.append((wx, wy, wz, wd))
            meshes.remove(wo)
            bpy.data.objects.remove(wo, do_unlink=True)
    else:
        wr = wheel_diam * 0.5
        ax = w_scaled * 0.43
        ay = l_scaled * 0.31
        for m in meshes:
            bm = bmesh.new()
            bm.from_mesh(m.data)
            del_faces = []
            for f in bm.faces:
                fc = f.calc_center_median()
                if abs(fc.x) > w_scaled * 0.33 and fc.z < wheel_diam * 1.05:
                    d_front = math.hypot(fc.y - ay, fc.z - wr)
                    d_rear = math.hypot(fc.y + ay, fc.z - wr)
                    if d_front < wr * 1.15 or d_rear < wr * 1.15:
                        del_faces.append(f)
            if del_faces:
                bmesh.ops.delete(bm, geom=del_faces, context="FACES")
                bm.to_mesh(m.data)
            bm.free()
        for sx in (-ax, ax):
            for sy in (-ay, ay):
                wheel_positions.append((sx, sy, wr, wheel_diam))

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= w_scaled * 0.92
        v.co.y *= l_scaled * 0.94
        v.co.z *= h_scaled * 0.90
        if v.co.y < 0 and v.co.z < 0:
            v.co.z += h_scaled * 0.12
            v.co.y += l_scaled * 0.05
    hull_me = bpy.data.meshes.new(f"PhysHull_{spec['label']}")
    bm.to_mesh(hull_me)
    bm.free()

    phys_obj = bpy.data.objects.new(f"CarPhys_{spec['label']}", hull_me)
    sc.collection.objects.link(phys_obj)
    phys_obj.hide_render = True
    phys_obj.display_type = "WIRE"

    z_offset = -h_scaled * 0.46
    for m in meshes:
        m.parent = phys_obj
        m.location = Vector((0.0, 0.0, z_offset))

    # Attach 4 Football Tires at exact wheel positions
    fb_tire_bsdfs = []
    for w_idx, (wx, wy, wz, wd) in enumerate(wheel_positions):
        fb_wheel = create_football_mesh(f"FootballTire_{spec['label']}_{w_idx}", wd * 1.04, WHITE_PAINT)
        fb_wheel.parent = phys_obj
        fb_wheel.location = Vector((wx, wy, wz + z_offset))
        if fb_wheel.material_slots and fb_wheel.material_slots[0].material:
            b_node = fb_wheel.material_slots[0].material.node_tree.nodes.get("Principled BSDF")
            if b_node:
                fb_tire_bsdfs.append(b_node)
        fb_wheel.rotation_mode = "XYZ"
        fb_wheel.rotation_euler[0] = 0.0
        fb_wheel.keyframe_insert("rotation_euler", index=0, frame=1)
        t0 = 35 + idx * 52
        t_rel = t0 + 18
        fb_wheel.rotation_euler[0] = 0.0
        fb_wheel.keyframe_insert("rotation_euler", index=0, frame=t0)
        fb_wheel.rotation_euler[0] = -14.0
        fb_wheel.keyframe_insert("rotation_euler", index=0, frame=t_rel + 12)

    lx = LANE_XS[idx]
    start_z = 3.60 + h_scaled * 0.47
    phys_obj.location = (lx, 22.8, start_z)

    rb = add_rb(phys_obj, "ACTIVE", mass=1400.0, shape="CONVEX_HULL", friction=0.40, bounce=0.14, margin=0.005)
    rb.linear_damping = 0.03
    rb.angular_damping = 0.16
    rb.use_deactivation = False

    t0 = 35 + idx * 52
    t_release = t0 + 18

    phys_obj.location = (lx, 22.8, start_z)
    phys_obj.keyframe_insert("location", index=1, frame=1)
    phys_obj.location.y = 22.8
    phys_obj.keyframe_insert("location", index=1, frame=t0)
    phys_obj.location.y = 17.8
    phys_obj.keyframe_insert("location", index=1, frame=t_release)

    rb.kinematic = True
    phys_obj.keyframe_insert("rigid_body.kinematic", frame=1)
    rb.kinematic = False
    phys_obj.keyframe_insert("rigid_body.kinematic", frame=t_release)
    make_linear(phys_obj)

    paint_bsdfs, mix_nodes = setup_vehicle_paint(meshes)
    target_col = spec["color"]
    t_splash = t_release + 14
    t_submerged = t_release + 26

    for bsdf in paint_bsdfs + fb_tire_bsdfs:
        c_in = bsdf.inputs["Base Color"]
        c_in.default_value = (*WHITE_PAINT, 1.0)
        c_in.keyframe_insert("default_value", frame=t_splash)
        c_in.default_value = (*target_col, 1.0)
        c_in.keyframe_insert("default_value", frame=t_submerged)

    for mix in mix_nodes:
        b_in = mix.inputs[7]
        b_in.default_value = (*WHITE_PAINT, 1.0)
        b_in.keyframe_insert("default_value", frame=t_splash)
        b_in.default_value = (*target_col, 1.0)
        b_in.keyframe_insert("default_value", frame=t_submerged)

    log(f"Loaded {spec['file']} with {len(wheel_positions)} Football Tires!")
    return phys_obj


# ----------------------------------------------------------------- 6. Camera & Render Setup
def setup_camera_and_render(sc):
    cam_data = bpy.data.cameras.new("Main_Cam")
    cam_data.lens = 24.0
    cam_data.clip_end = 1000.0
    cam = bpy.data.objects.new("Main_Cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam

    tgt = bpy.data.objects.new("Cam_Target", None)
    sc.collection.objects.link(tgt)

    tc = cam.constraints.new("TRACK_TO")
    tc.target = tgt
    tc.track_axis = "TRACK_NEGATIVE_Z"
    tc.up_axis = "UP_Y"

    def cam_kf(frame, cam_loc, tgt_loc):
        cam.location = cam_loc
        tgt.location = tgt_loc
        cam.keyframe_insert("location", frame=frame)
        tgt.keyframe_insert("location", frame=frame)

    cam_kf(1, (-22.0, -16.0, 14.5), (0.0, 17.0, 1.2))
    cam_kf(45, (-16.0, -14.0, 13.0), (-8.0, 12.0, 0.6))
    cam_kf(175, (0.0, -15.0, 13.5), (0.0, 11.5, 0.4))
    cam_kf(335, (18.0, -14.0, 13.0), (12.0, 11.5, 0.4))
    cam_kf(405, (23.0, -17.5, 15.5), (2.0, 15.0, 0.5))
    cam_kf(END_FRAME, (-23.0, -17.5, 15.5), (2.0, 15.0, 0.5))

    r = sc.render
    r.engine = "CYCLES"
    cy = sc.cycles
    cy.samples = 96
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.025
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    r.resolution_x = 1920
    r.resolution_y = 1080
    r.fps = FPS
    r.image_settings.file_format = "PNG"
    r.filepath = str(ROOT / "output" / "pool_")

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
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.frame_start = 1
    sc.frame_end = END_FRAME

    bpy.ops.rigidbody.world_add()
    rw = sc.rigidbody_world
    rw.substeps_per_frame = 28
    rw.solver_iterations = 28
    rw.point_cache.frame_start = 1
    rw.point_cache.frame_end = END_FRAME

    build_world_and_lights(sc)
    build_arena_and_ground(sc)
    build_nature_environment(sc)
    populate_football_pools(sc)

    for idx, spec in enumerate(CAR_SPECS):
        load_physics_car_with_football_tires(sc, spec, idx)

    setup_camera_and_render(sc)

    log("Physics simulation bake ho rahi hai (10-15 seconds)...")
    bpy.ops.ptcache.bake_all(bake=True)
    log("Physics bake complete!")

    out = ROOT / "scene" / "color_pool.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log(f"Saved: {out} (Ready!)")


if __name__ == "__main__":
    main()