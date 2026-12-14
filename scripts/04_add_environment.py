import bpy
import bmesh
import os
import math
import random
from mathutils import noise, Vector, Matrix

scene = bpy.context.scene
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets", "models")

# 1. Purane Env_ objects clean karein
for obj in list(bpy.data.objects):
    if obj.name.startswith("Env_"):
        bpy.data.objects.remove(obj, do_unlink=True)

# 2. Badi nadi (Y = 8.5 se Y = 87) aur bridge ke raste mein aane wale purane trees/rocks hatayein
for obj in list(bpy.data.objects):
    if any(k in obj.name.lower() for k in ("tree", "pine", "grass", "rock")):
        in_river = 8.5 <= obj.location.y <= 87.5
        on_bridge_approach = (32.0 <= obj.location.x <= 48.0) and (4.0 <= obj.location.y <= 96.0)
        if in_river or on_bridge_approach:
            bpy.data.objects.remove(obj, do_unlink=True)

# 3. Materials Helper
def new_mat(name):
    mat = bpy.data.materials.new(name=name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    return mat

# Chhote Hills / Mountains Material (Green grass + light rock)
def create_hill_material():
    mat = new_mat("Env_Hill_Mat")
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links

    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.88

    geom = nodes.new("ShaderNodeNewGeometry")
    sep = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geom.outputs["Position"], sep.inputs["Vector"])

    map_range = nodes.new("ShaderNodeMapRange")
    map_range.inputs["From Min"].default_value = 0.0
    map_range.inputs["From Max"].default_value = 20.0
    links.new(sep.outputs["Z"], map_range.inputs["Value"])

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.08
    ramp.color_ramp.elements[0].color = (0.06, 0.15, 0.04, 1.0)  # Lush green base
    e1 = ramp.color_ramp.elements.new(0.55)
    e1.color = (0.11, 0.16, 0.06, 1.0)  # Hill mid green-olive
    ramp.color_ramp.elements[1].position = 0.92
    ramp.color_ramp.elements[1].color = (0.20, 0.18, 0.15, 1.0)  # Rocky hill top
    links.new(map_range.outputs["Result"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    tex_noise = nodes.new("ShaderNodeTexNoise")
    tex_noise.inputs["Scale"].default_value = 3.2
    tex_noise.inputs["Detail"].default_value = 7.0
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    links.new(geom.outputs["Position"], tex_noise.inputs["Vector"])
    links.new(tex_noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat

# River Water Material
def create_water_material():
    mat = new_mat("Env_Water_Mat")
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links

    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.018, 0.12, 0.16, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.03
    bsdf.inputs["IOR"].default_value = 1.333
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.80

    geom = nodes.new("ShaderNodeNewGeometry")
    tex_noise = nodes.new("ShaderNodeTexNoise")
    tex_noise.inputs["Scale"].default_value = 1.4
    tex_noise.inputs["Detail"].default_value = 6.0
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.13
    links.new(geom.outputs["Position"], tex_noise.inputs["Vector"])
    links.new(tex_noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat

hill_mat = create_hill_material()
water_mat = create_water_material()

# 4. BADI NADI (Y = 10 se Y = 86 tak -> 76m chaudi, 440m lambi)
bpy.ops.mesh.primitive_plane_add(size=1.0, location=(80.0, 48.0, -0.55))
bed = bpy.context.active_object
bed.name = "Env_River_Bed"
bed.scale = (440.0, 76.0, 1.0)
bpy.ops.object.transform_apply(scale=True)
bed_mat = new_mat("Env_RiverBed_Mat")
bed_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.035, 0.03, 0.02, 1.0)
bed.data.materials.append(bed_mat)

bpy.ops.mesh.primitive_plane_add(size=1.0, location=(80.0, 48.0, -0.16))
water = bpy.context.active_object
water.name = "Env_River_Water"
water.scale = (440.0, 76.0, 1.0)
bpy.ops.object.transform_apply(scale=True)
water.data.materials.append(water_mat)

# Nadi ke dono kinare (Y = 9.5 aur Y = 86.5)
for idx, bank_y in enumerate([9.5, 86.5]):
    bpy.ops.mesh.primitive_grid_add(
        x_subdivisions=150,
        y_subdivisions=12,
        size=1.0,
        location=(80.0, bank_y, -0.50)
    )
    bank = bpy.context.active_object
    bank.name = f"Env_River_Bank_{idx}"
    bank.scale = (440.0, 4.5, 1.0)
    bpy.ops.object.transform_apply(scale=True)
    for v in bank.data.vertices:
        # Bridge approach ke paas bank flat rakhein
        wx = v.co.x + 80.0
        bridge_flat = 0.15 if (34.0 <= wx <= 46.0) else 1.0
        dist = 1.0 - min(1.0, abs(v.co.y) / 2.25)
        bump_n = noise.fractal(Vector((wx * 0.16, v.co.y * 0.4, idx * 4.0)), 0.8, 2.0, 3)
        v.co.z = dist * (0.42 + bump_n * 0.20) * bridge_flat
    for p in bank.data.polygons:
        p.use_smooth = True
    bank.data.materials.append(hill_mat)

# 5. NADI KE UPAR BRIDGE (X = 40.0 par, Y = 5.0 se Y = 93.0 tak)
BRIDGE_X = 40.0
Y_START = 5.0
Y_END = 93.0
BRIDGE_W = 9.0

def deck_z(y):
    t = max(0.0, min(1.0, (y - Y_START) / (Y_END - Y_START)))
    return 0.04 + 2.8 * math.sin(math.pi * t)

def arch_z(y):
    t = max(0.0, min(1.0, (y - Y_START) / (Y_END - Y_START)))
    return 0.20 + 8.5 * math.sin(math.pi * t)

concrete_mat = new_mat("Env_Bridge_Concrete")
concrete_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.34, 0.34, 0.35, 1.0)
concrete_mat.node_tree.nodes.get("Principled BSDF").inputs["Roughness"].default_value = 0.78

asphalt_mat = new_mat("Env_Bridge_Asphalt")
asphalt_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.06, 0.06, 0.065, 1.0)
asphalt_mat.node_tree.nodes.get("Principled BSDF").inputs["Roughness"].default_value = 0.85

steel_mat = new_mat("Env_Bridge_Steel")
steel_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.65, 0.12, 0.10, 1.0)
steel_mat.node_tree.nodes.get("Principled BSDF").inputs["Metallic"].default_value = 0.7
steel_mat.node_tree.nodes.get("Principled BSDF").inputs["Roughness"].default_value = 0.35

white_mat = new_mat("Env_Bridge_Line")
white_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.85, 0.85, 0.85, 1.0)

def create_curved_box(name, x_center, width_x, z_func, top_offset, bottom_offset, segments, mat):
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    bm = bmesh.new()

    hx = width_x * 0.5
    rings = []
    for i in range(segments + 1):
        y = Y_START + (Y_END - Y_START) * (i / segments)
        z = z_func(y)
        v0 = bm.verts.new((x_center - hx, y, z + bottom_offset))
        v1 = bm.verts.new((x_center + hx, y, z + bottom_offset))
        v2 = bm.verts.new((x_center + hx, y, z + top_offset))
        v3 = bm.verts.new((x_center - hx, y, z + top_offset))
        rings.append((v0, v1, v2, v3))

    for i in range(segments):
        a = rings[i]
        b = rings[i + 1]
        bm.faces.new((a[0], a[1], b[1], b[0]))  # Bottom
        bm.faces.new((a[3], b[3], b[2], a[2]))  # Top
        bm.faces.new((a[0], b[0], b[3], a[3]))  # Left
        bm.faces.new((a[1], a[2], b[2], b[1]))  # Right

    bm.faces.new((rings[0][0], rings[0][3], rings[0][2], rings[0][1]))
    bm.faces.new((rings[-1][0], rings[-1][1], rings[-1][2], rings[-1][3]))

    bm.to_mesh(mesh)
    bm.free()
    obj.data.materials.append(mat)
    return obj

# Bridge Deck (Asphalt top + Concrete base)
create_curved_box("Env_Bridge_Base", BRIDGE_X, BRIDGE_W + 0.6, deck_z, 0.0, -0.45, 48, concrete_mat)
create_curved_box("Env_Bridge_Road", BRIDGE_X, BRIDGE_W - 0.8, deck_z, 0.03, 0.0, 48, asphalt_mat)

# Side Concrete Guardrails
create_curved_box("Env_Bridge_Rail_L", BRIDGE_X - BRIDGE_W * 0.5, 0.35, deck_z, 0.85, -0.1, 48, concrete_mat)
create_curved_box("Env_Bridge_Rail_R", BRIDGE_X + BRIDGE_W * 0.5, 0.35, deck_z, 0.85, -0.1, 48, concrete_mat)

# Twin Red Steel Arches
create_curved_box("Env_Bridge_Arch_L", BRIDGE_X - BRIDGE_W * 0.5, 0.45, arch_z, 0.35, -0.35, 48, steel_mat)
create_curved_box("Env_Bridge_Arch_R", BRIDGE_X + BRIDGE_W * 0.5, 0.45, arch_z, 0.35, -0.35, 48, steel_mat)

# Vertical Hangers (Arch se Deck tak) aur River Pillars (Deck se Riverbed tak)
for i in range(1, 16):
    hy = Y_START + (Y_END - Y_START) * (i / 16.0)
    dz = deck_z(hy)
    az = arch_z(hy)
    h_len = az - dz
    if h_len > 0.3:
        for side_idx, sx in enumerate([BRIDGE_X - BRIDGE_W * 0.5, BRIDGE_X + BRIDGE_W * 0.5]):
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=10,
                radius=0.08,
                depth=h_len,
                location=(sx, hy, dz + h_len * 0.5)
            )
            hanger = bpy.context.active_object
            hanger.name = f"Env_Bridge_Hanger_{i}_{side_idx}"
            hanger.data.materials.append(steel_mat)

for p_idx, py in enumerate([22.0, 48.0, 74.0]):
    dz = deck_z(py)
    p_height = dz + 0.65
    for s_idx, sx in enumerate([BRIDGE_X - 3.2, BRIDGE_X + 3.2]):
        bpy.ops.mesh.primitive_cube_add(
            size=1.0,
            location=(sx, py, dz - p_height * 0.5)
        )
        pillar = bpy.context.active_object
        pillar.name = f"Env_Bridge_Pillar_{p_idx}_{s_idx}"
        pillar.scale = (1.1, 1.4, p_height)
        bpy.ops.object.transform_apply(scale=True)
        pillar.data.materials.append(concrete_mat)

# Bridge ke beech white dashed road lines
for d_idx in range(22):
    ly = Y_START + 2.5 + d_idx * 4.0
    if ly < Y_END - 2.0:
        lz = deck_z(ly) + 0.045
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(BRIDGE_X, ly, lz))
        dash = bpy.context.active_object
        dash.name = f"Env_Bridge_Dash_{d_idx}"
        dash.scale = (0.18, 1.8, 0.02)
        bpy.ops.object.transform_apply(scale=True)
        dash.data.materials.append(white_mat)

# 6. SIDE MEIN CHHOTE-CHHOTE MOUNTAINS (Gadi ke saamne +X road ke paas nahi!)
def build_small_hills(name, center_x, center_y, length_x, width_y, max_height, seed_offset):
    bpy.ops.mesh.primitive_grid_add(
        x_subdivisions=140,
        y_subdivisions=70,
        size=1.0,
        location=(center_x, center_y, -0.50)
    )
    hill = bpy.context.active_object
    hill.name = name
    hill.scale = (length_x, width_y, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    hx = length_x * 0.5
    hy = width_y * 0.5
    for v in hill.data.vertices:
        wx = v.co.x + center_x
        wy = v.co.y + center_y
        edge_y = max(0.0, 1.0 - (abs(v.co.y) / hy) ** 2.2)
        edge_x = max(0.0, 1.0 - (abs(v.co.x) / hx) ** 2.6)
        mask = edge_y * edge_x

        raw_n1 = 1.0 - abs(noise.fractal(Vector((wx * 0.028, wy * 0.028, seed_offset)), 0.85, 2.0, 5))
        n1 = max(0.0, raw_n1)
        n2 = noise.fractal(Vector((wx * 0.07, wy * 0.07, seed_offset + 7.5)), 0.8, 2.0, 4) * 0.15
        v.co.z = max(0.0, (n1 ** 1.35 + n2)) * max_height * mask

    for p in hill.data.polygons:
        p.use_smooth = True
    hill.data.materials.append(hill_mat)
    return hill

# Badi nadi ke paar side mein chhote hills (Y = 96 se Y = 176, height sirf 18m)
build_small_hills(
    name="Env_Hills_AcrossRiver",
    center_x=75.0,
    center_y=136.0,
    length_x=380.0,
    width_y=80.0,
    max_height=18.5,
    seed_offset=2.4
)

# Left side (gadi ke peeche left corner mein) chhote hills (X = -115 se X = -25, height 15m)
build_small_hills(
    name="Env_Hills_LeftSide",
    center_x=-70.0,
    center_y=55.0,
    length_x=90.0,
    width_y=85.0,
    max_height=15.0,
    seed_offset=8.1
)

# Camera side ke far right/back corner mein chhote hills (Y = -78 se Y = -32, height 14m)
build_small_hills(
    name="Env_Hills_CameraSideFar",
    center_x=50.0,
    center_y=-55.0,
    length_x=280.0,
    width_y=46.0,
    max_height=14.0,
    seed_offset=14.6
)

# 7. Trees & Rocks (Nadi ke dono kinaron aur chhote hills ke base par)
def load_gltf_meshes(rel_path):
    full_path = os.path.join(ASSETS_DIR, rel_path)
    if not os.path.exists(full_path):
        return [], []
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=full_path)
    imported = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in imported if o.type == 'MESH']
    return meshes, imported

rng = random.Random(42)
tree_sets = []
all_temp_objs = []

for gltf_rel in [
    os.path.join("tree_small_02", "tree_small_02_2k.gltf"),
    os.path.join("pine_sapling_small", "pine_sapling_small_2k.gltf"),
]:
    meshes, imported = load_gltf_meshes(gltf_rel)
    if meshes:
        tree_sets.append(meshes)
        all_temp_objs.extend(imported)

rock_meshes, rock_imported = load_gltf_meshes(os.path.join("rock_moss_set_02", "rock_moss_set_02_2k.gltf"))
if rock_imported:
    all_temp_objs.extend(rock_imported)

tree_count = 0
if tree_sets:
    for i in range(65):
        tx = rng.uniform(-35.0, 150.0)
        # Bridge ke approach (X = 33..47) ko chhod kar trees lagayein
        if 33.0 <= tx <= 47.0:
            tx += 16.0

        if i < 22:
            ty = rng.uniform(7.2, 8.8)     # Road aur river ke beech kinare par
            sc = rng.uniform(0.85, 1.3)
        else:
            ty = rng.uniform(87.5, 99.0)   # Nadi ke paar hills ke base par
            sc = rng.uniform(1.1, 1.85)
        tz = -0.35
        rot_z = rng.uniform(0, math.tau)
        xform = (
            Matrix.Translation((tx, ty, tz))
            @ Matrix.Rotation(rot_z, 4, 'Z')
            @ Matrix.Diagonal((sc, sc, sc, 1.0))
        )
        chosen_meshes = rng.choice(tree_sets)
        for src in chosen_meshes:
            dup = src.copy()
            dup.data = src.data
            dup.name = f"Env_Tree_{i}_{src.name}"
            dup.matrix_world = xform @ src.matrix_world
            scene.collection.objects.link(dup)
        tree_count += 1

if rock_meshes:
    for i in range(36):
        rx = rng.uniform(-30.0, 140.0)
        if 34.0 <= rx <= 46.0:
            rx += 14.0
        ry = rng.choice([rng.uniform(9.2, 10.6), rng.uniform(85.2, 86.8)])
        rz = -0.30
        sc = rng.uniform(0.6, 1.4)
        rot_z = rng.uniform(0, math.tau)
        xform = (
            Matrix.Translation((rx, ry, rz))
            @ Matrix.Rotation(rot_z, 4, 'Z')
            @ Matrix.Diagonal((sc, sc, sc, 1.0))
        )
        src = rng.choice(rock_meshes)
        dup = src.copy()
        dup.data = src.data
        dup.name = f"Env_Rock_{i}"
        dup.matrix_world = xform @ src.matrix_world
        scene.collection.objects.link(dup)

for tmp in all_temp_objs:
    if tmp.name in bpy.data.objects:
        bpy.data.objects.remove(tmp, do_unlink=True)

# 8. Cameras ka Clip End 1000m set karein
for cam in bpy.data.cameras:
    cam.clip_end = 1000.0
    if cam.lens > 26.0:
        cam.lens = 24.0
    cam.shift_y = 0.05

for area in bpy.context.screen.areas if bpy.context.screen else []:
    if area.type == 'VIEW_3D':
        for space in area.spaces:
            if space.type == 'VIEW_3D':
                space.clip_end = 1000.0

bpy.ops.wm.save_mainfile()
print(f"[env] Done! Badi Nadi, Arch Bridge, Chhote Hills aur {tree_count} Trees add ho gaye!")