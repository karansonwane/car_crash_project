"""
Blender car-crash scene builder.

Chalane ke tareeke:
    python run.py build                       (recommended)
    blender -b --python scripts/02_build_scene.py
    VS Code -> 'Blender Development' extension -> Blender: Run Script

Saari settings config.json mein hain. Output: scene/crash.blend

Physics ka design:
  * Car = alag-alag parts (Body, Hood, Doors, Bumpers, Wheels...) jo toot-ne wale (breakable)
    constraints se juday hain  -> impact pe hood/doors/bumper/wheels realistic tareeke se ud-te hain.
  * Car pehle 'animated' (kinematic) chalti hai, release frame pe free ho jaati hai (speed bani rehti hai).
  * Impact frame script khud simulate karke dhoondhti hai, aur usi frame pe car ke aage ka hissa
    crumple (pichak-na) hota hai (shape-key, noise ke saath), hood upar ki taraf fold hota hai.
"""
import bpy, bmesh, os, glob, math, random, json
from pathlib import Path
from mathutils import Vector, Matrix, noise

# ----------------------------------------------------------------- config
try:
    ROOT = Path(__file__).resolve().parent.parent
except NameError:
    ROOT = Path(os.environ.get("PROJECT_DIR", os.getcwd()))

DEFAULTS = {
    "speed_kmh": 80, "fps": 60, "release_frame": 60, "end_frame": 330, "slowmo": 0.5,
    "obstacle": "WALL", "impact_offset_x": 0.35, "break_strength": 1.0, "crush_amount": 1.0,
    "car_file": "", "car_rotation_z": 0, "car_scale": 1.0, "car_color": [0.55, 0.02, 0.03],
    "trees": 70, "grass": 500, "rocks": 30, "seed": 7, "hdri_rotation_deg": 0,
    "render": {"width": 1920, "height": 1080, "samples": 128, "motion_blur": True},
}


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    p = ROOT / "config.json"
    if p.exists():
        user = json.loads(p.read_text())
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


CFG = load_cfg()
ASSETS = json.loads((ROOT / "assets.json").read_text())
FPS = CFG["fps"]
RELEASE = CFG["release_frame"]
END = CFG["end_frame"]
SLOWMO = CFG["slowmo"]
SPEED = CFG["speed_kmh"] / 3.6                  # m/s (real-world)
random.seed(CFG["seed"])


def log(*a):
    print("[crash]", *a)


# ----------------------------------------------------------------- small helpers
def setin(node, name, value):
    """Blender versions ke beech input-name farq se bachne ke liye."""
    if name in node.inputs:
        node.inputs[name].default_value = value


def select_only(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def smooth(obj):
    select_only(obj)
    try:
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35))
    except Exception:
        bpy.ops.object.shade_smooth()


def bevel(obj, width=0.03, segments=3):
    m = obj.modifiers.new("Bevel", "BEVEL")
    m.width = width
    m.segments = segments
    m.limit_method = "ANGLE"
    m.angle_limit = math.radians(40)


def mat_basic(name, color, metallic=0.0, rough=0.5, coat=0.0, emission=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    setin(b, "Base Color", (*color[:3], 1))
    setin(b, "Metallic", metallic)
    setin(b, "Roughness", rough)
    setin(b, "Coat Weight", coat)
    setin(b, "Coat Roughness", 0.03)
    if emission:
        setin(b, "Emission Color", (*emission, 1))
        setin(b, "Emission Strength", 8.0)
    return m


def link_chain(nt, *nodes):
    for a, b in zip(nodes, nodes[1:]):
        nt.links.new(a.outputs[0], b.inputs[0])


def mat_proc_asphalt():
    m = bpy.data.materials.new("Asphalt_proc")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 120
    n1.inputs["Detail"].default_value = 10
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.008, 0.008, 0.009, 1)
    ramp.color_ramp.elements[1].color = (0.035, 0.035, 0.038, 1)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.4
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
    nt.links.new(n1.outputs["Fac"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    nt.links.new(n1.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs[0], b.inputs["Normal"])
    setin(b, "Roughness", 0.85)
    return m


def mat_proc_grass():
    m = bpy.data.materials.new("Grass_proc")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 0.35
    n1.inputs["Detail"].default_value = 6
    n2 = nt.nodes.new("ShaderNodeTexNoise")
    n2.inputs["Scale"].default_value = 40
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "FLOAT"
    mix.inputs[0].default_value = 0.35
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (0.02, 0.07, 0.01, 1)
    ramp.color_ramp.elements[1].position = 0.75
    ramp.color_ramp.elements[1].color = (0.13, 0.22, 0.045, 1)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.3
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], n2.inputs["Vector"])
    nt.links.new(n1.outputs["Fac"], mix.inputs[2])
    nt.links.new(n2.outputs["Fac"], mix.inputs[3])
    nt.links.new(mix.outputs[0], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    nt.links.new(n2.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs[0], b.inputs["Normal"])
    setin(b, "Roughness", 0.95)
    return m


def find_tex(folder, key):
    hits = glob.glob(str(folder / f"*_{key}.*"))
    return hits[0] if hits else None


def mat_pbr(name, tex_id, scale_xy):
    """Polyhaven PBR textures -> material. Textures na ho to None."""
    folder = ROOT / "assets/textures" / (tex_id or "_none_")
    diff = find_tex(folder, "Diffuse")
    if not diff:
        return None
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale_xy[0], scale_xy[1], 1)
    nt.links.new(tc.outputs["UV"], mp.inputs[0])

    def tex(key, color=False):
        p = find_tex(folder, key)
        if not p:
            return None
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(p)
        if not color:
            n.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mp.outputs[0], n.inputs[0])
        return n

    d = tex("Diffuse", True)
    nt.links.new(d.outputs[0], b.inputs["Base Color"])
    r = tex("Rough")
    if r:
        nt.links.new(r.outputs[0], b.inputs["Roughness"])
    n = tex("nor_gl")
    if n:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(n.outputs[0], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
    return m


def slab(name, size, loc, mat, collide=False):
    """Seedha cube (slab). Top surface = loc.z + size.z/2."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(mat)
    return o


def add_rb(obj, type_, mass=1.0, shape="CONVEX_HULL", friction=0.8, bounce=0.05, layers=None):
    select_only(obj)
    bpy.ops.rigidbody.object_add()
    rb = obj.rigid_body
    rb.type = type_
    rb.mass = mass
    rb.collision_shape = shape
    rb.friction = friction
    rb.restitution = bounce
    rb.use_margin = True
    rb.collision_margin = 0.002
    if layers is not None:
        rb.collision_collections = [i in layers for i in range(20)]
    obj.select_set(False)
    return rb


# ----------------------------------------------------------------- mesh builders (placeholder car)
def build_box_mesh(name, size, loc, res=0.15, taper=None):
    """Subdivided box (crumple ke liye vertices chahiye)."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    for ax in range(3):
        cuts = int(size[ax] / res) - 1
        if cuts < 1:
            continue
        o1, o2 = [(a) for a in range(3) if a != ax]
        edges = [e for e in bm.edges
                 if abs(e.verts[0].co[o1] - e.verts[1].co[o1]) < 1e-6
                 and abs(e.verts[0].co[o2] - e.verts[1].co[o2]) < 1e-6]
        bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, use_grid_fill=True)
    if taper:
        half_z = size[2] / 2
        for v in bm.verts:
            t = (v.co.z + half_z) / size[2]
            v.co.x *= 1 - taper.get("x", 0) * t
            front = 1 if v.co.y > 0 else -1
            v.co.y = v.co.y * (1 - taper.get("y", 0) * t) - taper.get("shift", 0) * t
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    return o


def build_wheel(name, loc, radius=0.33, width=0.24):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=36,
                          radius1=radius, radius2=radius, depth=width)
    tire_faces = [f for f in bm.faces]
    for f in tire_faces:
        f.material_index = 0
    r2 = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=24,
                               radius1=radius * 0.64, radius2=radius * 0.64, depth=width + 0.012)
    for f in bm.faces:
        if f not in tire_faces:
            f.material_index = 1
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                     matrix=Matrix.Rotation(math.pi / 2, 3, "Y"))     # axle = local X
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    o.data.materials.append(mat_basic("Tire", (0.015, 0.015, 0.015), 0.0, 0.8))
    o.data.materials.append(mat_basic("Rim", (0.6, 0.6, 0.62), 1.0, 0.25))
    smooth(o)
    return o


def placeholder_car():
    col = CFG["car_color"]
    paint = mat_basic("CarPaint", col, 0.45, 0.28, coat=1.0)
    glass = mat_basic("Glass", (0.01, 0.015, 0.02), 0.0, 0.04)
    plastic = mat_basic("Plastic", (0.02, 0.02, 0.022), 0.0, 0.6)
    lamp_f = mat_basic("HeadLamp", (1, 1, 0.9), 0.0, 0.1, emission=(1, 0.95, 0.8))
    lamp_r = mat_basic("TailLamp", (0.8, 0.0, 0.0), 0.0, 0.1, emission=(1, 0.0, 0.0))
    P = {}

    def part(name, size, loc, mats, res=0.15, taper=None):
        o = build_box_mesh(name, size, loc, res, taper)
        for m in mats:
            o.data.materials.append(m)
        smooth(o)
        bevel(o)
        P[name] = o
        return o

    part("Body", (1.8, 4.3, 0.55), (0, 0, 0.625), [paint])
    cab = part("Cabin", (1.55, 2.0, 0.5), (0, -0.25, 1.17), [paint, glass],
               taper={"x": 0.14, "y": 0.34, "shift": 0.15})
    for p in cab.data.polygons:            # chhat = paint, baaki = sheesha
        p.material_index = 0 if p.normal.z > 0.9 else 1
    part("Hood", (1.74, 1.25, 0.10), (0, 1.55, 0.945), [paint])
    part("Trunk", (1.74, 0.9, 0.10), (0, -1.7, 0.945), [paint], res=0.3)
    part("Bumper_F", (1.84, 0.22, 0.34), (0, 2.28, 0.5), [plastic], res=0.12)
    part("Bumper_R", (1.84, 0.22, 0.34), (0, -2.28, 0.5), [plastic], res=0.3)
    part("Door_L", (0.06, 1.1, 0.46), (-0.93, 0.0, 0.72), [paint], res=0.3)
    part("Door_R", (0.06, 1.1, 0.46), (0.93, 0.0, 0.72), [paint], res=0.3)
    # lights -> Body mein join (alag rigid body nahi)
    extras = []
    for sx in (-1, 1):
        for y, mat in ((2.17, lamp_f), (-2.17, lamp_r)):
            e = build_box_mesh("lamp", (0.36, 0.05, 0.12), (sx * 0.6, y, 0.78), res=1)
            e.data.materials.append(mat)
            extras.append(e)
    select_only(P["Body"])
    for e in extras:
        e.select_set(True)
    P["Body"].data.materials.append(lamp_f)
    P["Body"].data.materials.append(lamp_r)
    bpy.ops.object.join()
    # join ke baad lamp ke faces ko sahi material do
    me = P["Body"].data
    for poly in me.polygons:
        c = Vector((0, 0, 0))
        for vi in poly.vertices:
            c += me.vertices[vi].co
        c /= len(poly.vertices)
        if abs(c.y) > 2.16 and 0.7 < c.z < 0.86 and abs(c.x) > 0.4 and abs(c.x) < 0.8 and abs(poly.normal.y) > 0.8:
            poly.material_index = 1 if c.y > 0 else 2
    for name, (x, y) in {"Wheel_FL": (-0.93, 1.35), "Wheel_FR": (0.93, 1.35),
                         "Wheel_RL": (-0.93, -1.3), "Wheel_RR": (0.93, -1.3)}.items():
        P[name] = build_wheel(name, (x, y, 0.33))
    return list(P.values())


# ----------------------------------------------------------------- car import / prep
def is_wheel(o):
    n = o.name.lower()
    return any(k in n for k in ("wheel", "tire", "tyre", "rim"))


def import_car(path):
    ext = Path(path).suffix.lower()
    before = set(bpy.data.objects)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        try:
            bpy.ops.wm.obj_import(filepath=path)
        except Exception:
            bpy.ops.import_scene.obj(filepath=path)
    elif ext == ".blend":
        with bpy.data.libraries.load(path) as (src, dst):
            dst.objects = list(src.objects)
        for o in dst.objects:
            if o is not None:
                bpy.context.scene.collection.objects.link(o)
    else:
        raise RuntimeError("Unsupported car file: " + ext)
    meshes = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    for o in bpy.data.objects:                       # empties etc. hata do
        if o not in before and o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    return meshes


def prepare_imported(parts):
    for p in parts:
        if p.parent:
            m = p.matrix_world.copy()
            p.parent = None
            p.matrix_world = m
    R = Matrix.Rotation(math.radians(CFG["car_rotation_z"]), 4, "Z") @ Matrix.Scale(CFG["car_scale"], 4)
    for p in parts:
        p.matrix_world = R @ p.matrix_world
    for p in parts:
        select_only(p)
        try:
            bpy.ops.object.make_single_user(object=True, obdata=True)
        except Exception:
            pass
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
    pts = [p.matrix_world @ Vector(c) for p in parts for c in p.bound_box]
    cx = (max(v.x for v in pts) + min(v.x for v in pts)) / 2
    cy = (max(v.y for v in pts) + min(v.y for v in pts)) / 2
    minz = min(v.z for v in pts)
    for p in parts:
        p.location -= Vector((cx, cy, minz))
    bpy.context.view_layer.update()


# ----------------------------------------------------------------- environment
def build_world(sc):
    sc.world = bpy.data.worlds.new("World")
    try:
        sc.world.use_nodes = True
    except Exception:
        pass
    nt = sc.world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])
    hdris = glob.glob(str(ROOT / "assets/hdri/*.hdr")) + glob.glob(str(ROOT / "assets/hdri/*.exr"))
    if hdris:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdris[0])
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Rotation"].default_value[2] = math.radians(CFG["hdri_rotation_deg"])
        nt.links.new(tc.outputs["Generated"], mp.inputs[0])
        nt.links.new(mp.outputs[0], env.inputs[0])
        nt.links.new(env.outputs[0], bg.inputs[0])
        log("HDRI:", Path(hdris[0]).name)
    else:
        log("HDRI nahi mila -> procedural sky use ho rahi hai (python run.py download).")
        sky = nt.nodes.new("ShaderNodeTexSky")
        if hasattr(sky, "sun_elevation"):
            sky.sun_elevation = math.radians(28)
            sky.sun_rotation = math.radians(200)
        nt.links.new(sky.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 0.28
        if hasattr(sky, "sun_intensity"):
            sky.sun_intensity = 0.6


def build_ground():
    t = ASSETS["textures"]
    road_m = mat_pbr("Road", t.get("road"), (8 / 3, 600 / 3)) or mat_proc_asphalt()
    grass_m = mat_pbr("Ground", t.get("ground"), (100, 100)) or mat_proc_grass()
    shoulder_m = mat_pbr("Shoulder", t.get("shoulder"), (1, 100)) or mat_proc_grass()

    ground = slab("Ground", (600, 600, 1.0), (0, 0, -0.51), grass_m)
    add_rb(ground, "PASSIVE", shape="BOX", friction=0.9, layers=range(20))
    road = slab("Road", (8, 600, 1.0), (0, 0, -0.5 + 0.0), road_m)
    road.location.z = -0.5
    add_rb(road, "PASSIVE", shape="BOX", friction=1.0, layers=range(20))
    for sx in (-1, 1):
        slab(f"Shoulder_{sx}", (2.5, 600, 0.02), (sx * 5.25, 0, -0.012), shoulder_m)

    # lane markings (ek hi mesh)
    bm = bmesh.new()

    def strip(x, y0, y1, w=0.12):
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((x, (y0 + y1) / 2, 0.003))
                              @ Matrix.Diagonal((w, y1 - y0, 0.004, 1)))
    y = -290
    while y < 290:
        strip(0, y, y + 3.0)
        y += 9
    strip(-3.6, -300, 300, 0.15)
    strip(3.6, -300, 300, 0.15)
    me = bpy.data.meshes.new("Markings")
    bm.to_mesh(me)
    bm.free()
    mk = bpy.data.objects.new("RoadMarkings", me)
    bpy.context.scene.collection.objects.link(mk)
    me.materials.append(mat_basic("PaintWhite", (0.7, 0.7, 0.68), 0.0, 0.5))


def import_model_collection(model_id):
    folder = ROOT / "assets/models" / model_id
    files = glob.glob(str(folder / "*.gltf")) + glob.glob(str(folder / "*.glb"))
    if not files:
        return None
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=files[0])
    except Exception as e:
        log("import fail", model_id, e)
        return None
    new = [o for o in bpy.data.objects if o not in before]
    coll = bpy.data.collections.new("SRC_" + model_id)
    bpy.context.scene.collection.children.link(coll)
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    bpy.context.view_layer.layer_collection.children[coll.name].exclude = True
    return coll


def procedural_tree_collection():
    """Assets na ho to simple tree (test/fallback)."""
    coll = bpy.data.collections.new("SRC_proc_tree")
    bpy.context.scene.collection.children.link(coll)
    bark = mat_basic("Bark", (0.07, 0.045, 0.025), 0, 0.9)
    leaf = mat_basic("Leaf", (0.04, 0.16, 0.03), 0, 0.7)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.22, depth=4, location=(0, 0, 2))
    t = bpy.context.active_object
    t.data.materials.append(bark)
    objs = [t]
    for i, (z, r) in enumerate([(4.2, 1.7), (5.6, 1.3), (6.7, 0.9)]):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=r, location=(0, 0, z))
        s = bpy.context.active_object
        for v in s.data.vertices:
            v.co += Vector((noise.noise(v.co * 2.0), noise.noise(v.co * 2.0 + Vector((5, 1, 2))),
                            noise.noise(v.co * 2.0 + Vector((1, 7, 3))))) * 0.35 * r
        s.data.materials.append(leaf)
        smooth(s)
        objs.append(s)
    for o in objs:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    bpy.context.view_layer.layer_collection.children[coll.name].exclude = True
    return coll


def scatter(coll, count, x_min, x_max, scale_rng, name):
    for i in range(count):
        side = random.choice([-1, 1])
        e = bpy.data.objects.new(f"{name}_{i}", None)
        e.instance_type = "COLLECTION"
        e.instance_collection = coll
        e.location = (side * random.uniform(x_min, x_max), random.uniform(-200, 200), 0)
        e.rotation_euler[2] = random.uniform(0, math.tau)
        s = random.uniform(*scale_rng)
        e.scale = (s, s, s)
        e.empty_display_size = 0.1
        bpy.context.scene.collection.objects.link(e)


def build_vegetation():
    plan = [("trees", CFG["trees"], 7, 70, (0.8, 1.6)),
            ("grass", CFG["grass"], 4.6, 40, (0.8, 1.5)),
            ("rocks", CFG["rocks"], 5, 40, (0.5, 1.4))]
    got_tree = False
    for group, count, xmin, xmax, sr in plan:
        ids = ASSETS["models"].get(group, [])
        colls = [c for c in (import_model_collection(i) for i in ids) if c]
        if group == "trees" and not colls:
            colls = [procedural_tree_collection()]
            log("tree assets nahi mile -> procedural trees")
        for c in colls:
            scatter(c, max(1, count // len(colls)), xmin, xmax, sr, group)


# ----------------------------------------------------------------- car physics setup
BREAK = {"bumper": 300, "hood": 320, "trunk": 600, "door": 600, "cabin": 30000,
         "wheel": 1800, "default": 800}      # impulse units (config: break_strength = multiplier)      # impulse units (config: break_strength = multiplier)


def break_value(name):
    n = name.lower()
    for k, v in BREAK.items():
        if k in n:
            return v * CFG["break_strength"]
    return BREAK["default"] * CFG["break_strength"]



def iter_fcurves(obj):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    act = ad.action
    if hasattr(act, "fcurves"):                      # Blender <= 4.3
        yield from act.fcurves
        return
    for layer in act.layers:                         # Blender 4.4+ / 5.x (slotted actions)
        for strip in layer.strips:
            for cb in strip.channelbags:
                yield from cb.fcurves


def make_linear(obj):
    for fc in iter_fcurves(obj):
        if fc.data_path in ("location", "rotation_euler") or fc.data_path.startswith("rigid_body"):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
                kp.handle_left_type = kp.handle_right_type = "VECTOR"


def split_wheel_visuals(parts):
    """Rigid wheel = (render mein chhupa) collision body; uska bachcha 'visual' mesh spin karta hai.
    (Seedha rigid body pe rotation keyframe karne se physics bigad jaati hai.)"""
    vis = []
    for p in parts:
        if not is_wheel(p):
            continue
        v = bpy.data.objects.new(p.name + "_vis", p.data)
        bpy.context.scene.collection.objects.link(v)
        v.parent = p
        v.matrix_parent_inverse = Matrix.Identity(4)
        v.location = (0, 0, 0)
        p.hide_render = True
        p.display_type = "WIRE"
        v["radius"] = max(p.dimensions.y, p.dimensions.z) / 2
        vis.append(v)
    return vis


def add_wheel_spin(car, impact):
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    for v in car["wheel_vis"]:
        rate = car["dist"] / max(v["radius"], 0.05) / (RELEASE - 1)      # rad / frame
        a1 = rate * (RELEASE - 1)
        a2 = a1 + rate * (impact - RELEASE)
        a3 = a2 + rate * 0.35 * 25                                       # impact ke baad slow hota spin
        v.rotation_mode = "XYZ"
        for f, a in ((1, 0.0), (RELEASE, -a1), (impact, -a2)):
            v.rotation_euler[0] = a
            v.keyframe_insert("rotation_euler", index=0, frame=f)
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "BEZIER"
        v.rotation_euler[0] = -a3
        v.keyframe_insert("rotation_euler", index=0, frame=impact + 25)
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "BEZIER"


def setup_car():
    sc = bpy.context.scene
    path = CFG["car_file"]
    if path and not os.path.isabs(path):
        path = str(ROOT / path)
    if path and os.path.exists(path):
        parts = import_car(path)
        prepare_imported(parts)
        log("car imported:", len(parts), "mesh parts")
    else:
        if path:
            log("!! car_file nahi mili:", path, "-> placeholder car")
        parts = placeholder_car()

    chassis = next((p for p in parts if p.name.lower().startswith("body")), None)
    if chassis is None:
        chassis = max(parts, key=lambda p: p.dimensions.x * p.dimensions.y * p.dimensions.z)
    bpy.context.view_layer.update()

    pts = [p.matrix_world @ Vector(c) for p in parts if not is_wheel(p) for c in p.bound_box]
    front_y = max(v.y for v in pts)

    # distance jo car release tak chalegi (slow-mo ka hisaab included)
    dist = SPEED * SLOWMO * (RELEASE - 1) / FPS
    gap = SPEED * SLOWMO / FPS * 6          # release ke baad ~6 frame free-flight
    wall_y = front_y + dist + gap
    ox = CFG["impact_offset_x"]

    if CFG["obstacle"].upper() == "TREE":
        bpy.ops.mesh.primitive_cylinder_add(radius=0.38, depth=9, location=(ox, wall_y + 0.38, 4.5))
        ob = bpy.context.active_object
        ob.name = "Obstacle_Tree"
        ob.data.materials.append(mat_basic("Bark2", (0.08, 0.05, 0.03), 0, 0.9))
        smooth(ob)
        add_rb(ob, "PASSIVE", shape="CYLINDER", friction=0.9, layers=range(20))
    else:
        concrete = mat_basic("Concrete", (0.38, 0.38, 0.37), 0.0, 0.9)
        ob = slab("Obstacle_Wall", (7, 0.7, 2.4), (0, wall_y + 0.35, 1.2), concrete)
        add_rb(ob, "PASSIVE", shape="BOX", friction=0.9, layers=range(20))

    # rigid bodies. Har part apni alag collision layer mein -> part-part collision nahi (overlap jitter nahi),
    # par ground/obstacle (sab layers) se sab ke collisions hote hain.
    for i, p in enumerate(parts):
        n = p.name.lower()
        if p is chassis:
            mass, shape = 900, "CONVEX_HULL"
        elif is_wheel(p):
            mass, shape = 22, "CONVEX_HULL"
        elif "cabin" in n:
            mass, shape = 150, "CONVEX_HULL"
        elif "bumper" in n:
            mass, shape = 15, "CONVEX_HULL"
        else:
            mass, shape = 22, "CONVEX_HULL"
        rb = add_rb(p, "ACTIVE", mass=mass, shape=shape, friction=0.75, bounce=0.05,
                    layers=[(i % 19) + 1])
        rb.linear_damping = 0.02
        rb.angular_damping = 0.12
        rb.use_deactivation = False

    # breakable constraints (body se)
    for p in parts:
        if p is chassis:
            continue
        e = bpy.data.objects.new("CON_" + p.name, None)
        e.location = p.matrix_world.translation.copy()
        sc.collection.objects.link(e)
        e.parent = chassis                                   # pivot chassis ke saath chalta rahe
        e.matrix_parent_inverse = chassis.matrix_world.inverted()
        select_only(e)
        bpy.ops.rigidbody.constraint_add(type="FIXED")
        c = e.rigid_body_constraint
        c.object1, c.object2 = chassis, p
        c.disable_collisions = True
        c.use_breaking = True
        c.breaking_threshold = break_value(p.name)
        c.use_override_solver_iterations = True
        c.solver_iterations = 30
        e.select_set(False)

    # approach animation: linear, kinematic -> release pe free
    for p in parts:
        y0 = p.location.y
        p.location.y = y0
        p.keyframe_insert("location", index=1, frame=1)
        p.location.y = y0 + dist
        p.keyframe_insert("location", index=1, frame=RELEASE)
        p.rigid_body.kinematic = True
        p.keyframe_insert("rigid_body.kinematic", frame=1)
        p.rigid_body.kinematic = False
        p.keyframe_insert("rigid_body.kinematic", frame=RELEASE)
        p.location.y = y0
        make_linear(p)
    wheel_vis = split_wheel_visuals(parts)
    return {"wheel_vis": wheel_vis, "parts": parts, "chassis": chassis, "front_y": front_y, "wall_y": wall_y, "dist": dist, "ox": ox}


# ----------------------------------------------------------------- simulation, impact detect, crumple
def setup_physics(sc):
    rw = sc.rigidbody_world
    rw.time_scale = SLOWMO
    rw.substeps_per_frame = 40
    rw.solver_iterations = 40
    rw.point_cache.frame_start = 1
    rw.point_cache.frame_end = END


def simulate_find_impact(sc, car):
    chassis = car["chassis"]
    ys = {}
    sc.frame_set(1)
    for f in range(1, END + 1):
        sc.frame_set(f)
        ys[f] = chassis.matrix_world.translation.y
    pre = ys[RELEASE - 1] - ys[RELEASE - 2]                 # release se pehle per-frame distance
    expect = SPEED * SLOWMO / FPS
    log(f"speed check: per-frame {pre:.3f} m (expected {expect:.3f} m)")
    impact = None
    for f in range(RELEASE + 1, END):
        if ys[f] - ys[f - 1] < 0.6 * pre:
            impact = f
            break
    if impact is None:
        impact = int(RELEASE + (car["wall_y"] - car["front_y"]) / max(expect, 1e-3)) + 1
        log("!! impact detect nahi hua; estimate:", impact)
    else:
        log("impact frame:", impact)
    sc.frame_set(1)
    return impact, ys


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def crush_delta(co, front_y, C, ix, seed=0.0):
    """World-space point -> displacement (dx,dy,dz)."""
    d = front_y - co.y
    if d < 0:
        d = 0
    L = 2.6 * C + 0.4
    f = 1 - smoothstep(d / L)
    if f <= 0:
        return Vector((0, 0, 0))
    g = 0.55 + 0.45 * math.exp(-((co.x - ix) / 1.3) ** 2)          # impact side zyada daba
    n1 = noise.noise(co * 3.1 + Vector((seed, 0, 0)))
    n2 = noise.noise(co * 3.1 + Vector((9.1, seed, 2.0)))
    n3 = noise.noise(co * 2.2 + Vector((4.4, 1.0, seed)))
    dy = -C * g * f * (1.0 + 0.25 * n1)
    dx = n2 * C * 0.18 * f * (1 - f) * 4 + (ix - co.x) * 0.10 * f * C
    dz = n3 * C * 0.22 * f
    # hood fold: upar ki taraf bucking
    if co.z > 0.75:
        dz += C * 0.55 * math.sin(math.pi * min(1.0, d / L)) * g * (0.6 + 0.4 * n3)
    dz -= 0.05 * C * f * (1 if co.z < 0.7 else 0)
    return Vector((dx, dy, dz))


def add_crush(sc, car, impact):
    C = 0.85 * (SPEED / 22.2) ** 1.0 * CFG["crush_amount"]
    C = max(0.2, min(C, 1.6))
    front_y = car["front_y"]
    ix = car["ox"]
    n_keyed = 0
    for p in car["parts"]:
        if is_wheel(p):
            continue
        me = p.data
        mw = p.matrix_world
        deltas = []
        mx = 0.0
        for v in me.vertices:
            w = mw @ v.co
            dw = crush_delta(w, front_y, C, ix)
            dl = mw.to_3x3().inverted() @ dw
            deltas.append(dl)
            mx = max(mx, dl.length)
        if mx < 1e-3:
            continue
        if me.shape_keys is None:
            p.shape_key_add(name="Basis", from_mix=False)
        kb = p.shape_key_add(name="Crush", from_mix=False)
        for v, dl in zip(me.vertices, deltas):
            kb.data[v.index].co = v.co + dl
        kb.value = 0.0
        kb.keyframe_insert("value", frame=max(1, impact - 3))
        kb.value = 0.8
        kb.keyframe_insert("value", frame=impact + 2)
        kb.value = 1.0
        kb.keyframe_insert("value", frame=impact + 12)
        n_keyed += 1
    log(f"crumple: {n_keyed} parts, depth ~{C:.2f} m")


# ----------------------------------------------------------------- cameras
def make_cam(name, loc, lens, target, fstop=4.0):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.dof.use_dof = True
    cd.dof.focus_object = target
    cd.dof.aperture_fstop = fstop
    cam = bpy.data.objects.new(name, cd)
    cam.location = loc
    bpy.context.scene.collection.objects.link(cam)
    tc = cam.constraints.new("TRACK_TO")
    tc.target = target
    tc.track_axis, tc.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"
    return cam


def setup_cameras(sc, car, impact):
    wy, ox = car["wall_y"], car["ox"]
    tgt = bpy.data.objects.new("Target_Impact", None)
    tgt.location = (ox * 0.5, wy - 1.3, 0.8)
    sc.collection.objects.link(tgt)
    a = make_cam("Cam_A_Approach", (3.6, wy - 17, 0.7), 45, tgt, 5.6)
    b = make_cam("Cam_B_Impact", (7.6, wy - 4.2, 1.1), 35, tgt, 4.0)
    c = make_cam("Cam_C_Wide", (11.0, wy - 11.0, 2.4), 28, tgt, 8.0)
    s1 = max(2, impact - 10)
    s2 = impact + 55
    for name, fr, cam in (("A", 1, a), ("B", s1, b), ("C", s2, c)):
        m = sc.timeline_markers.new(name, frame=fr)
        m.camera = cam
    sc.camera = a
    log(f"camera cuts: A@1  B@{s1}  C@{s2}")


# ----------------------------------------------------------------- render
def render_settings(sc):
    r = sc.render
    R = CFG["render"]
    r.engine = "CYCLES"
    cy = sc.cycles
    cy.samples = R["samples"]
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.02
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    cy.max_bounces = 8
    r.use_motion_blur = bool(R["motion_blur"])
    r.motion_blur_shutter = 0.5
    r.resolution_x, r.resolution_y, r.resolution_percentage = R["width"], R["height"], 100
    r.fps = FPS
    try:
        r.image_settings.file_format = "FFMPEG"
        r.ffmpeg.format = "MPEG4"
        r.ffmpeg.codec = "H264"
        r.ffmpeg.constant_rate_factor = "HIGH"
    except TypeError:
        log("FFMPEG available nahi (pip-bpy build) -> PNG frames")
        r.image_settings.file_format = "PNG"
    r.filepath = str(ROOT / "output" / "crash_")
    sc.view_settings.view_transform = "AgX" if "AgX" in [i.identifier for i in
        sc.view_settings.bl_rna.properties["view_transform"].enum_items] else "Filmic"
    sc.view_settings.look = "None"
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
                    return
            except Exception:
                continue
    except Exception as e:
        log("GPU setup skip:", e)
    cy.device = "CPU"


def report_breaks(sc, car):
    """Impact ke baad kaun-se parts chassis se alag hue (debug info)."""
    sc.frame_set(min(END, car["_impact"] + 40))
    ch = car["chassis"]
    away = []
    for p in car["parts"]:
        if p is ch:
            continue
        d = (p.matrix_world.translation - ch.matrix_world.translation)
        rest = car["rest"][p.name]
        if (d - rest).length > 0.5 or (p.matrix_world.translation.z < 0.0):
            away.append(p.name)
    log("parts jo alag/displace hue:", away if away else "koi nahi (break_strength kam karo)")
    sc.frame_set(1)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, END
    bpy.ops.rigidbody.world_add()
    build_world(sc)
    build_ground()
    build_vegetation()
    car = setup_car()
    # rest offsets (debug)
    ch = car["chassis"]
    car["rest"] = {p.name: p.matrix_world.translation - ch.matrix_world.translation for p in car["parts"]}
    setup_physics(sc)
    impact, _ = simulate_find_impact(sc, car)
    car["_impact"] = impact
    add_crush(sc, car, impact)
    add_wheel_spin(car, impact)
    setup_cameras(sc, car, impact)
    render_settings(sc)
    try:
        report_breaks(sc, car)
    except Exception as e:
        log("break report skip:", e)
    out = ROOT / "scene" / "crash.blend"
    out.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    log("Saved:", out)


main()
