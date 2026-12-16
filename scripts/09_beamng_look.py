"""
09 - BeamNG-style bright "toy-realistic" environment pass for scene/vehicle_survival.blend

    python run.py survival-look          (existing .blend par apply karke save)
    python run.py survival-build         (build ke baad ye khud chalta hai)

Kya karta hai (idempotent - dobara chalane par purana "BeamNG_Look" collection hat jaata hai):
  * Bright blue-sky HDRI + warm high sun + 'Standard' view transform (AgX ka dull look hat gaya)
  * Asphalt ko light grey, center dash ko yellow, edge lines ko clean white
  * Grass / hills / soil ko saturated bright green & warm earth colours
  * Kaale dikhne wale scanned trees (alpha-card foliage) hata kar procedural trees (round + pine)
  * Road ke dono taraf background mein ghar / buildings (terracotta + slate roofs, windows, towers)
  * Giant dark hill domes ko chhota karke bright green kiya

Sab kuch neeche CONFIG dict se badal sakte ho. Vehicle, animation, cameras, physics ko haath nahi lagaya.
"""
import bpy, bmesh, math, random
from mathutils import Vector, Matrix

CONFIG = {
    "seed": 2026,
    "sky_strength": 1.35,          # HDRI brightness
    "sun_energy": 3.2,
    "sun_color": (1.0, 0.95, 0.86),
    "sun_rotation_deg": (48, 0, -38),
    "exposure": 0.15,
    "asphalt_lift": 2.6,           # >1 = lighter asphalt
    "tree_count": 150,
    "building_count": 14,
    "replace_scanned_trees": True, # scanned tree/pine instances hata ke procedural trees lagao
    "hill_height_factor": 0.45,
}

rng = random.Random(CONFIG["seed"])
scene = bpy.context.scene


def log(*a):
    print("[beamng-look]", *a, flush=True)


# ----------------------------------------------------------------- helpers
def principled(mat):
    if not mat or not mat.node_tree:
        return None
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def new_mat(name, color, rough=0.6, metallic=0.0, emission=0.0, spec=0.5):
    old = bpy.data.materials.get(name)
    if old:
        bpy.data.materials.remove(old)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = principled(m)
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metallic
    if emission:
        p.inputs["Emission Color"].default_value = (*color, 1)
        p.inputs["Emission Strength"].default_value = emission
    m.diffuse_color = (*color, 1)
    return m


def lift_material(mat, value=1.0, saturation=1.0):
    """Base Color ke aage Hue/Saturation/Value node daal ke material ko halka/saturated karo."""
    p = principled(mat)
    if p is None:
        return
    nt = mat.node_tree
    hsv = nt.nodes.get("BeamNG lift")
    if hsv is None:
        hsv = nt.nodes.new("ShaderNodeHueSaturation")
        hsv.name = "BeamNG lift"
        links = p.inputs["Base Color"].links
        if links:
            src = links[0].from_socket
            nt.links.new(src, hsv.inputs["Color"])
        else:
            hsv.inputs["Color"].default_value = p.inputs["Base Color"].default_value
        nt.links.new(hsv.outputs["Color"], p.inputs["Base Color"])
    hsv.inputs["Value"].default_value = value
    hsv.inputs["Saturation"].default_value = saturation


def set_ramp(mat, col_a, col_b):
    if not mat or not mat.node_tree:
        return False
    for n in mat.node_tree.nodes:
        if n.type == "VALTORGB":
            n.color_ramp.elements[0].color = (*col_a, 1)
            n.color_ramp.elements[-1].color = (*col_b, 1)
            return True
    return False


def mat_by_prefix(prefix):
    return [m for m in bpy.data.materials if m.name.startswith(prefix)]


# ----------------------------------------------------------------- cleanup
def cleanup():
    old = bpy.data.collections.get("BeamNG_Look")
    if old:
        for o in list(old.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(old)
    for me in [m for m in bpy.data.meshes if m.users == 0 and m.name.startswith("BNG_")]:
        bpy.data.meshes.remove(me)


cleanup()
COLL = bpy.data.collections.new("BeamNG_Look")
scene.collection.children.link(COLL)


# ----------------------------------------------------------------- 1. sky / light / colour
def sky_and_light():
    world = scene.world
    if world and world.use_nodes:
        bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            bg.inputs["Strength"].default_value = CONFIG["sky_strength"]
    sun = bpy.data.objects.get("Natural late-afternoon sun")
    if sun is None:
        sun = next((o for o in scene.objects if o.type == "LIGHT" and o.data.type == "SUN"), None)
    if sun:
        sun.name = "Bright daylight sun"
        sun.data.energy = CONFIG["sun_energy"]
        sun.data.color = CONFIG["sun_color"]
        sun.data.angle = math.radians(2.0)
        sun.rotation_euler = [math.radians(v) for v in CONFIG["sun_rotation_deg"]]
    for name, energy in (("Petrol canopy fill", 900), ("Roadside cinematic fill", 600)):
        o = bpy.data.objects.get(name)
        if o:
            o.data.energy = energy
    # Dull AgX hata ke natural saturated "Standard".
    vs = scene.view_settings
    vs.view_transform = "Standard"
    try:
        vs.look = "None"
    except Exception:
        pass
    vs.exposure = CONFIG["exposure"]
    vs.gamma = 1.0
    try:
        scene.cycles.sample_clamp_indirect = 10.0
    except Exception:
        pass
    log("sky/sun/view transform set")


# ----------------------------------------------------------------- 2. materials
def tune_materials():
    for m in mat_by_prefix("Road | textured charcoal"):
        lift_material(m, CONFIG["asphalt_lift"], 0.7)
        p = principled(m)
        if p:
            p.inputs["Roughness"].default_value = 0.82
    for m in mat_by_prefix("Concrete"):
        p = principled(m)
        if p:
            p.inputs["Base Color"].default_value = (0.52, 0.53, 0.52, 1)
    for m in mat_by_prefix("PBR | lush green natural grass"):
        set_ramp(m, (0.035, 0.24, 0.015), (0.16, 0.46, 0.035))
    for m in mat_by_prefix("Landscape | distant hill vegetation"):
        set_ramp(m, (0.04, 0.26, 0.02), (0.20, 0.50, 0.05))
    for m in mat_by_prefix("PBR | exposed soil and gravel"):
        lift_material(m, 1.5, 1.1)
    for m in mat_by_prefix("Landscape"):
        if m.name == "Landscape":
            p = principled(m)
            if p:
                p.inputs["Base Color"].default_value = (0.07, 0.30, 0.025, 1)
    for m in mat_by_prefix("Road marking"):
        p = principled(m)
        if p:
            p.inputs["Base Color"].default_value = (0.95, 0.95, 0.92, 1)
            p.inputs["Roughness"].default_value = 0.55
    for m in mat_by_prefix("Safety yellow"):
        p = principled(m)
        if p:
            p.inputs["Base Color"].default_value = (1.0, 0.72, 0.02, 1)
    for m in mat_by_prefix("Station red"):
        p = principled(m)
        if p:
            p.inputs["Base Color"].default_value = (0.85, 0.04, 0.03, 1)

    # BeamNG jaisa yellow center dashed line
    yellow_line = new_mat("BNG road centre line yellow", (1.0, 0.70, 0.02), 0.5)
    for o in scene.objects:
        if o.type == "MESH" and o.name.startswith("Center lane dash"):
            o.data.materials.clear()
            o.data.materials.append(yellow_line)
    log("materials tuned")


# ----------------------------------------------------------------- 3. hills lower + bright
def tame_hills():
    for o in scene.objects:
        if o.name.startswith("Landscape | distant rolling hill"):
            if o.get("bng_scaled") is None:
                o.scale.z *= CONFIG["hill_height_factor"]
                o["bng_scaled"] = True
    log("hills lowered")


# ----------------------------------------------------------------- 4. procedural trees
def ground_z(x, y):
    edge = max(0.0, min(1.0, (abs(x) - 10.5) / 42.0))
    hills = (math.sin(x * .031 + 1.4) * math.cos(y * .024) + .42 * math.sin(y * .057 + x * .019))
    return -.15 + edge * (.15 + abs(hills) * 2.4) + max(0, abs(x) - 65) * .025


def bm_to_mesh(name, bm, mats):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    for p in me.polygons:
        p.use_smooth = True
    return me


def add_cone(bm, r1, r2, depth, z, mat_idx, seg=14):
    n0 = len(bm.faces)
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg,
                          radius1=r1, radius2=r2, depth=depth,
                          matrix=Matrix.Translation((0, 0, z)))
    bm.faces.ensure_lookup_table()
    for f in list(bm.faces)[n0:]:
        f.material_index = mat_idx


def add_blob(bm, radius, loc, squash, mat_idx):
    n0 = len(bm.faces)
    m = Matrix.Translation(loc) @ Matrix.Diagonal((1.0, 1.0, squash, 1.0))
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=radius, matrix=m)
    bm.faces.ensure_lookup_table()
    for f in list(bm.faces)[n0:]:
        f.material_index = mat_idx


def make_tree_prototypes():
    bark = new_mat("BNG bark", (0.20, 0.10, 0.045), 0.9)
    leaf = [
        new_mat("BNG leaf fresh green", (0.07, 0.36, 0.03), 0.8),
        new_mat("BNG leaf deep green", (0.03, 0.24, 0.025), 0.8),
        new_mat("BNG leaf yellow green", (0.18, 0.42, 0.04), 0.8),
    ]
    pine = new_mat("BNG pine green", (0.02, 0.19, 0.04), 0.85)
    protos = []
    for i, lm in enumerate(leaf):
        bm = bmesh.new()
        add_cone(bm, 0.30, 0.20, 2.6, 1.3, 0)
        add_blob(bm, 1.9, (0, 0, 3.9), 0.85, 1)
        add_blob(bm, 1.35, (0.9, 0.3, 3.3), 0.85, 1)
        add_blob(bm, 1.25, (-0.8, -0.4, 3.5), 0.85, 1)
        add_blob(bm, 1.1, (0.1, 0.7, 5.0), 0.85, 1)
        protos.append(bm_to_mesh("BNG_tree_round_%d" % i, bm, [bark, lm]))
    for i in range(2):
        bm = bmesh.new()
        add_cone(bm, 0.28, 0.2, 1.8, 0.9, 0)
        add_cone(bm, 2.1, 0.12, 3.0, 2.9, 1, seg=16)
        add_cone(bm, 1.7, 0.1, 2.8, 4.4, 1, seg=16)
        add_cone(bm, 1.2, 0.05, 2.5, 5.7, 1, seg=16)
        protos.append(bm_to_mesh("BNG_tree_pine_%d" % i, bm, [bark, pine]))
    return protos


def in_keepout(x, y):
    if abs(x) < 17.5:
        return True                      # road + shoulders
    if -52 < x < -13 and -102 < y < -16:
        return True                      # petrol station + forecourt
    return False


def plant_trees():
    if CONFIG["replace_scanned_trees"]:
        gone = 0
        for o in list(scene.objects):
            if o.name.startswith(("Forest instance | tree_small_02", "Forest instance | pine_sapling_small")):
                bpy.data.objects.remove(o, do_unlink=True)
                gone += 1
        log("removed scanned (black) tree instances:", gone)
    protos = make_tree_prototypes()
    made, tries = 0, 0
    placed = []
    while made < CONFIG["tree_count"] and tries < CONFIG["tree_count"] * 30:
        tries += 1
        side = rng.choice((-1, 1))
        # road ke paas zyada, door kam
        x = side * (17.5 + rng.random() ** 1.6 * 75)
        y = rng.uniform(-95, 155)
        if in_keepout(x, y):
            continue
        if any((x - px) ** 2 + (y - py) ** 2 < 14 for px, py in placed):
            continue
        placed.append((x, y))
        o = bpy.data.objects.new("BNG tree", rng.choice(protos))
        s = rng.uniform(0.8, 1.55)
        o.location = (x, y, ground_z(x, y) - 0.1)
        o.rotation_euler.z = rng.uniform(0, math.tau)
        o.scale = (s * rng.uniform(.9, 1.15), s * rng.uniform(.9, 1.15), s)
        COLL.objects.link(o)
        made += 1
    log("procedural trees:", made)


# ----------------------------------------------------------------- 5. buildings
def make_building_mats():
    walls = [
        new_mat("BNG wall sand", (0.80, 0.64, 0.44), 0.85),
        new_mat("BNG wall salmon", (0.82, 0.46, 0.34), 0.85),
        new_mat("BNG wall cream", (0.86, 0.80, 0.66), 0.85),
        new_mat("BNG wall stone", (0.62, 0.55, 0.45), 0.9),
    ]
    roofs = [
        new_mat("BNG roof terracotta", (0.72, 0.24, 0.06), 0.7),
        new_mat("BNG roof orange", (0.85, 0.40, 0.08), 0.7),
        new_mat("BNG roof slate", (0.10, 0.17, 0.30), 0.55),
    ]
    glass = new_mat("BNG window glass", (0.20, 0.42, 0.62), 0.04, 0.0)
    trim = new_mat("BNG window trim white", (0.92, 0.92, 0.88), 0.6)
    door = new_mat("BNG door wood", (0.28, 0.14, 0.06), 0.7)
    tower_roof = new_mat("BNG tower blue roof", (0.05, 0.28, 0.62), 0.5)
    return walls, roofs, glass, trim, door, tower_roof


def box(bm, center, size, mat_idx):
    n0 = len(bm.faces)
    m = Matrix.Translation(center) @ Matrix.Diagonal((size[0], size[1], size[2], 1.0))
    bmesh.ops.create_cube(bm, size=1.0, matrix=m)
    bm.faces.ensure_lookup_table()
    for f in list(bm.faces)[n0:]:
        f.material_index = mat_idx


def gable_roof(bm, w, d, z0, h, overhang, mat_idx, wall_idx):
    """Ridge Y ke saath chalta hai (facade -Y par)."""
    x0, x1 = -w / 2 - overhang, w / 2 + overhang
    y0, y1 = -d / 2 - overhang, d / 2 + overhang
    a = bm.verts.new((x0, y0, z0)); b = bm.verts.new((x1, y0, z0))
    c = bm.verts.new((x1, y1, z0)); e = bm.verts.new((x0, y1, z0))
    r0 = bm.verts.new((0, y0, z0 + h)); r1 = bm.verts.new((0, y1, z0 + h))
    quads = [(a, r0, r1, e), (b, c, r1, r0)]
    for q in quads:
        f = bm.faces.new(q); f.material_index = mat_idx
    for tri in ((a, b, r0), (c, e, r1)):
        f = bm.faces.new(tri); f.material_index = wall_idx
    f = bm.faces.new((a, e, c, b)); f.material_index = mat_idx
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))


def windows_on_facade(bm, w, d, floors, fh, y_face, glass_i, trim_i, door_i):
    cols = max(2, int(w // 2.6))
    step = w / cols
    for fl in range(floors):
        zc = fh * fl + fh * 0.58
        for c in range(cols):
            xc = -w / 2 + step * (c + 0.5)
            if fl == 0 and c == cols // 2:
                box(bm, (xc, y_face - 0.02, 1.05), (1.1, 0.12, 2.1), door_i)
                continue
            box(bm, (xc, y_face - 0.03, zc), (1.25, 0.10, 1.55), trim_i)
            box(bm, (xc, y_face - 0.07, zc), (1.0, 0.08, 1.30), glass_i)
    # back / side windows
    for side in (-1, 1):
        for fl in range(floors):
            for k in range(max(1, int(d // 3.5))):
                yc = -d / 2 + (k + 0.5) * d / max(1, int(d // 3.5))
                zc = fh * fl + fh * 0.58
                box(bm, (side * (w / 2 + 0.03), yc, zc), (0.10, 1.0, 1.3), glass_i)


def build_house(idx, mats):
    walls, roofs, glass, trim, door, tower_roof = mats
    w = rng.uniform(7.5, 13.0)
    d = rng.uniform(7.0, 11.0)
    floors = rng.choice((1, 2, 2, 3))
    fh = 3.1
    wall_h = floors * fh
    mats_list = walls + roofs + [glass, trim, door, tower_roof]
    wi = rng.randrange(len(walls))
    ri = len(walls) + rng.randrange(len(roofs))
    gi, ti, di, tri = len(walls) + len(roofs), len(walls) + len(roofs) + 1, len(walls) + len(roofs) + 2, len(walls) + len(roofs) + 3
    bm = bmesh.new()
    box(bm, (0, 0, wall_h / 2), (w, d, wall_h), wi)
    box(bm, (0, 0, 0.18), (w + 0.3, d + 0.3, 0.36), ti)          # plinth
    gable_roof(bm, w, d, wall_h, rng.uniform(2.6, 4.2), 0.6, ri, wi)
    windows_on_facade(bm, w, d, floors, fh, -d / 2, gi, ti, di)
    # small chimney
    box(bm, (w * 0.22, d * 0.15, wall_h + 3.2), (0.8, 0.8, 2.2), ti)
    # castle-style tower with blue cone roof (kuch gharon mein)
    if rng.random() < 0.35:
        n0 = len(bm.faces)
        tx, ty, tr = w / 2 - 0.2, -d / 2 + 0.6, 1.8
        th = wall_h + 3.0
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=18, radius1=tr, radius2=tr,
                              depth=th, matrix=Matrix.Translation((tx, ty, th / 2)))
        for f in list(bm.faces)[n0:]:
            f.material_index = wi
        n1 = len(bm.faces)
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=18, radius1=tr + 0.35, radius2=0.0,
                              depth=4.2, matrix=Matrix.Translation((tx, ty, th + 2.1)))
        for f in list(bm.faces)[n1:]:
            f.material_index = tri
        for k in range(2):
            box(bm, (tx, ty - tr + 0.02, 3.0 + k * 3.2), (0.8, 0.12, 1.3), gi)
    me = bpy.data.meshes.new("BNG_house_%02d" % idx)
    bm.to_mesh(me)
    bm.free()
    for m in mats_list:
        me.materials.append(m)
    for p in me.polygons:
        p.use_smooth = False
    return me, w, d


def place_buildings():
    mats = make_building_mats()
    placed = []
    made, tries = 0, 0
    while made < CONFIG["building_count"] and tries < 400:
        tries += 1
        side = rng.choice((-1, 1))
        x = side * rng.uniform(34, 78)
        y = rng.uniform(-20, 150) if side < 0 else rng.uniform(-90, 150)
        if in_keepout(x, y) or (-60 < x < -13 and -105 < y < -12):
            continue
        if any((x - px) ** 2 + (y - py) ** 2 < 22 ** 2 for px, py in placed):
            continue
        placed.append((x, y))
        me, w, d = build_house(made, mats)
        o = bpy.data.objects.new("BNG building %02d" % made, me)
        o.location = (x, y, ground_z(x, y) - 0.05)
        # facade (-Y local) road ki taraf
        o.rotation_euler.z = math.radians((-90 if x > 0 else 90) + rng.uniform(-14, 14))
        COLL.objects.link(o)
        made += 1
    log("buildings:", made)


# ----------------------------------------------------------------- run
sky_and_light()
tune_materials()
tame_hills()
plant_trees()
place_buildings()

try:
    bpy.ops.wm.save_mainfile()
    log("saved", bpy.data.filepath)
except Exception as exc:
    log("save failed:", exc)
