"""
Vehicle Survival Challenge scene builder.
Creates a separate scene/vehicle_survival.blend; never edits crash.blend or color_pool.blend.
Uses original vehicle models from cars/, with a continuous road, petrol station,
obstacle levels, rail crossing and cinematic cameras. Vehicle motion is keyframed;
road/obstacles use rigid-body collision. This is a cinematic prototype, not a
soft-body vehicle dynamics solver.
"""
import bpy, json, math, os, random
from pathlib import Path
from mathutils import Vector, Matrix
from mathutils import noise as mnoise

ROOT = Path(__file__).resolve().parent.parent
CARS = ROOT / "cars"
SCENE_DIR = ROOT / "scene"
OUTPUT = ROOT / "output"
REPORT = OUTPUT / "vehicle_asset_audit.json"
OUT = SCENE_DIR / "vehicle_survival.blend"
FPS = 30
END = 900
VEHICLES = [
    "kei-hatchback.glb", "rally-raid-pickup.glb", "rallycross-car.glb",
    "soft-top-4x4.glb", "vintage-wedding-limousine.glb", "walk-in-parcel-van.glb"
]

def log(*a): print("[survival]", *a, flush=True)

# ---------------------------------------------------------------- quality profile
# Change these numbers (or set env SURVIVAL_ENGINE=CYCLES for the final film render).
QUALITY = {
    "width": 1920, "height": 1080,      # final render size (use 3840x2160 for 4K)
    "eevee_samples": 256,               # was 64
    "cycles_samples": 192,              # used only with SURVIVAL_ENGINE=CYCLES
    "exposure": 0.0,
    "sun_strength": 3.6,                # W/m2, real daylight is ~3-5 in Blender
    "sun_angle_deg": 0.9,               # small angle = crisp, believable shadows
    "haze_density": 0.0011,             # subtle atmospheric depth; 0 disables
    "road_tile_m": 3.2,                 # asphalt texture tile size in metres
}
# Road spans Y_START..Y_END so that all six queued vehicles and the finish arch sit on asphalt.
ROAD_Y0, ROAD_Y1 = -118.0, 150.0
ROAD_C, ROAD_L = (ROAD_Y0 + ROAD_Y1) / 2, ROAD_Y1 - ROAD_Y0
# Real-world-ish lengths (metres) instead of forcing every vehicle to 4.2.
LENGTHS = {
    "kei-hatchback.glb": 3.5, "rally-raid-pickup.glb": 5.2, "rallycross-car.glb": 4.2,
    "soft-top-4x4.glb": 4.0, "vintage-wedding-limousine.glb": 5.6, "walk-in-parcel-van.glb": 5.8,
}
FLAT_ZONES = []   # (cx, cy, half_x, half_y) areas where terrain is flattened (petrol station, driveway)


def safe_set(owner, attr, value):
    try:
        if hasattr(owner, attr):
            setattr(owner, attr, value)
            return True
    except Exception as exc:
        log("skip", attr, "->", exc)
    return False


def flatten_factor(x, y):
    f = 1.0
    for cx, cy, hx, hy in FLAT_ZONES:
        d = math.hypot(max(0.0, abs(x - cx) - hx), max(0.0, abs(y - cy) - hy))
        t = max(0.0, min(1.0, d / 14.0))
        f = min(f, t * t * (3 - 2 * t))
    return f


def terrain_height(x, y):
    edge = max(0.0, min(1.0, (abs(x) - 10.5) / 42.0))
    hills = math.sin(x * .031 + 1.4) * math.cos(y * .024) + .42 * math.sin(y * .057 + x * .019)
    h = edge * (.15 + abs(hills) * 2.4) + max(0, abs(x) - 65) * .025
    h += edge * .45 * mnoise.fractal(Vector((x * .085, y * .085, 3.7)), .8, 2.0, 4)   # small bumps
    return h * flatten_factor(x, y)


def apply_quality(scene):
    """Render-quality setup that tolerates differences between Blender 4.x and 5.x."""
    want_cycles = os.environ.get("SURVIVAL_ENGINE", "").upper() == "CYCLES"
    if want_cycles:
        try:
            scene.render.engine = "CYCLES"
        except Exception as exc:
            log("Cycles unavailable, staying on EEVEE:", exc)
            want_cycles = False
    if want_cycles:
        cy = scene.cycles
        cy.samples = QUALITY["cycles_samples"]
        cy.use_adaptive_sampling = True
        cy.adaptive_threshold = 0.01
        cy.use_denoising = True
        safe_set(cy, "denoiser", "OPENIMAGEDENOISE")
        cy.max_bounces = 8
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
                        break
                except Exception:
                    continue
        except Exception as exc:
            log("GPU setup skipped:", exc)
        log("Engine: CYCLES", QUALITY["cycles_samples"], "samples")
    ev = scene.eevee
    safe_set(ev, "taa_render_samples", QUALITY["eevee_samples"])
    safe_set(ev, "taa_samples", 32)
    # Blender 4.2+/5.x EEVEE (ray traced shadows + screen-space GI = contact shadows / occlusion)
    safe_set(ev, "use_raytracing", True)
    safe_set(ev, "shadow_ray_count", 3)
    safe_set(ev, "shadow_step_count", 12)
    safe_set(ev, "use_shadows", True)
    safe_set(ev, "volumetric_end", 300.0)
    safe_set(ev, "volumetric_samples", 96)
    safe_set(ev, "use_volumetric_shadows", True)
    # Legacy EEVEE (Blender <= 4.1)
    safe_set(ev, "use_gtao", True)
    safe_set(ev, "gtao_distance", 2.0)
    safe_set(ev, "gtao_factor", 1.3)
    safe_set(ev, "use_ssr", True)
    safe_set(ev, "use_soft_shadows", True)
    safe_set(ev, "shadow_cube_size", "2048")
    safe_set(ev, "shadow_cascade_size", "4096")
    safe_set(ev, "use_shadow_high_bitdepth", True)
    safe_set(ev, "use_bloom", True)
    safe_set(ev, "bloom_intensity", 0.04)
    scene.render.filter_size = 1.25
    log("Quality profile applied:", QUALITY["width"], "x", QUALITY["height"], "| eevee samples", QUALITY["eevee_samples"])

def mat(name, color, metallic=0.0, rough=0.55, emission=0.0):
    m=bpy.data.materials.new(name); m.diffuse_color=(*color,1); m.use_nodes=True
    p=m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value=(*color,1)
    p.inputs["Metallic"].default_value=metallic; p.inputs["Roughness"].default_value=rough
    if emission:
        p.inputs["Emission Color"].default_value=(*color,1); p.inputs["Emission Strength"].default_value=emission
    return m

# Material datablocks are initialized only after factory settings are loaded.
ASPHALT=CONCRETE=YELLOW=WHITE=RED=GLASS=GRASS=METAL=DARK=None

def setup_materials():
    global ASPHALT, CONCRETE, YELLOW, WHITE, RED, GLASS, GRASS, METAL, DARK
    ASPHALT=mat("Road | textured charcoal",(.045,.05,.055),0,.88)
    CONCRETE=mat("Concrete",(.28,.30,.31),0,.82)
    YELLOW=mat("Safety yellow",(.95,.55,.025),.1,.45)
    WHITE=mat("Road marking",(.88,.88,.82),0,.5)
    RED=mat("Station red",(.72,.025,.018),.15,.35)
    GLASS=mat("Station glass",(.035,.12,.16),.25,.18)
    GRASS=mat("Landscape",(.055,.13,.045),0,.95)
    METAL=mat("Obstacle steel",(.12,.15,.18),.75,.28)
    DARK=mat("Tyre rubber",(.012,.014,.016),0,.92)

def cube(name, loc, scale, material, bevel=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o=bpy.context.object; o.name=name; o.dimensions=scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if material: o.data.materials.append(material)
    if bevel:
        mod=o.modifiers.new("Edge highlights","BEVEL"); mod.width=bevel; mod.segments=3
        o.modifiers.new("Weighted normals","WEIGHTED_NORMAL")
    return o

def cylinder(name, loc, radius, depth, material, rot=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=radius, depth=depth, location=loc)
    o=bpy.context.object; o.name=name
    if rot: o.rotation_euler=rot
    if material: o.data.materials.append(material)
    return o

def rigid(o, typ="PASSIVE", mass=1):
    bpy.context.view_layer.objects.active=o
    o.select_set(True)
    bpy.ops.rigidbody.object_add()
    o.rigid_body.type=typ; o.rigid_body.mass=mass
    o.rigid_body.collision_shape="MESH" if typ=="PASSIVE" else "CONVEX_HULL"
    o.rigid_body.friction=.82; o.rigid_body.restitution=.08
    o.select_set(False)

def import_vehicle(path, index, y):
    before=set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported=[o for o in bpy.data.objects if o not in before]
    meshes=[o for o in imported if o.type=="MESH"]
    if not meshes: raise RuntimeError("No mesh objects in "+path.name)
    bpy.context.view_layer.update()
    pts=[o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo=Vector((min(p.x for p in pts),min(p.y for p in pts),min(p.z for p in pts)))
    hi=Vector((max(p.x for p in pts),max(p.y for p in pts),max(p.z for p in pts)))
    dims=hi-lo
    # Normalize length to 4.2 Blender units while retaining original proportions.
    factor=LENGTHS.get(path.name,4.2)/max(dims.x,dims.y,0.001)
    root=bpy.data.objects.new("VehicleRoot_%02d_%s"%(index,path.stem),None)
    bpy.context.scene.collection.objects.link(root)
    # Parent while preserving world transforms; shift model center to root origin.
    center=(lo+hi)*.5
    for o in imported:
        world=o.matrix_world.copy()
        o.parent=root
        o.matrix_world=world
    root.location=(0,y,0)
    root.scale=(factor,factor,factor)
    # Models are expected to be Z-up; put their lowest point on the road.
    root.location.z=-lo.z*factor + .04
    # Center lateral offset based on source bounds.
    root.location.x=-center.x*factor
    root["source_asset"]=path.name
    root["vehicle_index"]=index
    # Glossy clear-coated paint on body materials (names such as paint/body/car).
    for o in meshes:
        for slot in o.material_slots:
            m=slot.material
            if not m or not m.use_nodes: continue
            if not any(k in m.name.lower() for k in ("paint","body","carpaint","car_")): continue
            b=m.node_tree.nodes.get("Principled BSDF")
            if not b: continue
            for key,val in (("Coat Weight",1.0),("Coat Roughness",0.04)):
                if key in b.inputs: b.inputs[key].default_value=val
            if "Roughness" in b.inputs: b.inputs["Roughness"].default_value=min(b.inputs["Roughness"].default_value,.32)
    for o in meshes:
        if any(k in o.name.lower() for k in ("wheel","tire","tyre")):
            o["wheel_candidate"]=True
    log("Imported",path.name,"mesh parts",len(meshes),"dimensions",tuple(round(v,2) for v in dims))
    return root, imported

def animate_vehicle(root, start, finish, start_frame, end_frame):
    root.location.y=start; root.keyframe_insert(data_path="location",frame=start_frame)
    root.location.y=finish; root.keyframe_insert(data_path="location",frame=end_frame)
    root.rotation_euler.z=0; root.keyframe_insert(data_path="rotation_euler",frame=start_frame)
    # Blender 5.x uses layered/slotted Actions; avoid legacy action.fcurves access.
    # Blender's default keyframe interpolation is Bezier, which is suitable here.
    root["motion"]="cinematic keyframed path; obstacle collisions are scene rigid bodies"


def procedural_mat(name, color_a, color_b, scale, roughness=0.9, bump_strength=0.22, patch=None):
    """Object-space (metre based) material: big colour patches + fine detail, so large
    surfaces no longer look like one flat colour. `scale` = fine detail per metre."""
    material=bpy.data.materials.new(name)
    material.use_nodes=True
    nodes=material.node_tree.nodes
    links=material.node_tree.links
    bs=nodes.get("Principled BSDF")
    bs.inputs["Roughness"].default_value=roughness
    coord=nodes.new("ShaderNodeTexCoord")
    fine=nodes.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value=scale
    fine.inputs["Detail"].default_value=8.0
    fine.inputs["Roughness"].default_value=.7
    big=nodes.new("ShaderNodeTexNoise")
    big.inputs["Scale"].default_value=patch if patch else max(.02,scale*.07)
    big.inputs["Detail"].default_value=4.0
    links.new(coord.outputs["Object"],fine.inputs["Vector"])
    links.new(coord.outputs["Object"],big.inputs["Vector"])
    fine_w=nodes.new("ShaderNodeMath"); fine_w.operation="MULTIPLY"
    fine_w.inputs[1].default_value=.45
    links.new(fine.outputs["Fac"],fine_w.inputs[0])
    comb=nodes.new("ShaderNodeMath"); comb.operation="MULTIPLY_ADD"
    comb.inputs[1].default_value=.55
    links.new(big.outputs["Fac"],comb.inputs[0])
    links.new(fine_w.outputs["Value"],comb.inputs[2])
    ramp=nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position=.3
    ramp.color_ramp.elements[1].position=.7
    ramp.color_ramp.elements[0].color=(*color_a,1)
    ramp.color_ramp.elements[1].color=(*color_b,1)
    links.new(comb.outputs["Value"],ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"],bs.inputs["Base Color"])
    bump=nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value=bump_strength
    bump.inputs["Distance"].default_value=.08
    links.new(fine.outputs["Fac"],bump.inputs["Height"])
    links.new(bump.outputs["Normal"],bs.inputs["Normal"])
    return material


def apply_ground_detail(material, folder, prefix, tile_m=2.5):
    """Keep the procedural colour but add scanned roughness + normal detail (metre based)."""
    texture_dir=ROOT/"assets"/"textures"/folder
    rough_p=texture_dir/(prefix+"_Rough.jpg"); normal_p=texture_dir/(prefix+"_nor_gl.jpg")
    nodes=material.node_tree.nodes; links=material.node_tree.links
    bs=nodes.get("Principled BSDF")
    bump=next((n for n in nodes if n.type=="BUMP"),None)
    coord=nodes.new("ShaderNodeTexCoord")
    mapping=nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value=(1/tile_m,1/tile_m,1/tile_m)
    links.new(coord.outputs["Object"],mapping.inputs["Vector"])
    def img(path,cs):
        if not path.exists(): return None
        n=nodes.new("ShaderNodeTexImage")
        n.image=bpy.data.images.load(str(path),check_existing=True)
        n.image.colorspace_settings.name=cs
        links.new(mapping.outputs["Vector"],n.inputs["Vector"])
        return n
    r=img(rough_p,"Non-Color"); nrm=img(normal_p,"Non-Color")
    if r: links.new(r.outputs["Color"],bs.inputs["Roughness"])
    if nrm and bump:
        nm=nodes.new("ShaderNodeNormalMap"); nm.inputs["Strength"].default_value=.8
        links.new(nrm.outputs["Color"],nm.inputs["Color"])
        links.new(nm.outputs["Normal"],bump.inputs["Normal"])
    log("Applied scanned ground detail:",folder)


def apply_pbr_maps(material, folder, prefix, tile_m=3.0):
    texture_dir=ROOT/"assets"/"textures"/folder
    diffuse=texture_dir/(prefix+"_Diffuse.jpg")
    rough=texture_dir/(prefix+"_Rough.jpg")
    normal=texture_dir/(prefix+"_nor_gl.jpg")
    if not diffuse.exists():
        log("PBR diffuse map missing:",diffuse)
        return
    nodes=material.node_tree.nodes
    links=material.node_tree.links
    bs=nodes.get("Principled BSDF")
    texcoord=nodes.new("ShaderNodeTexCoord")
    mapping=nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value=(1/tile_m,1/tile_m,1/tile_m)
    links.new(texcoord.outputs["Object"],mapping.inputs["Vector"])
    def image_node(path, label, color_space):
        if not path.exists(): return None
        node=nodes.new("ShaderNodeTexImage")
        node.label=label
        node.image=bpy.data.images.load(str(path),check_existing=True)
        node.image.colorspace_settings.name=color_space
        links.new(mapping.outputs["Vector"],node.inputs["Vector"])
        return node
    # Remove previous procedural colour/roughness/normal links before applying scanned maps.
    for socket in (bs.inputs["Base Color"],bs.inputs["Roughness"],bs.inputs["Normal"]):
        for link in list(socket.links): links.remove(link)
    diff=image_node(diffuse,"Scanned PBR albedo","sRGB")
    rough_node=image_node(rough,"Scanned PBR roughness","Non-Color")
    normal_node=image_node(normal,"Scanned tangent-space normal","Non-Color")
    if diff:
        color_out=diff.outputs["Color"]
        try:  # break visible texture repetition with a large soft brightness variation
            vary=nodes.new("ShaderNodeTexNoise"); vary.inputs["Scale"].default_value=.05; vary.inputs["Detail"].default_value=3
            links.new(texcoord.outputs["Object"],vary.inputs["Vector"])
            vr=nodes.new("ShaderNodeValToRGB")
            vr.color_ramp.elements[0].color=(.6,.6,.6,1); vr.color_ramp.elements[1].color=(1,1,1,1)
            links.new(vary.outputs["Fac"],vr.inputs["Fac"])
            mix=nodes.new("ShaderNodeMix"); mix.data_type="RGBA"; mix.blend_type="MULTIPLY"
            mix.inputs[0].default_value=1.0
            links.new(diff.outputs["Color"],mix.inputs[6]); links.new(vr.outputs["Color"],mix.inputs[7])
            color_out=mix.outputs[2]
        except Exception as exc:
            log("tile-break skipped:",exc)
        links.new(color_out,bs.inputs["Base Color"])
    if rough_node: links.new(rough_node.outputs["Color"],bs.inputs["Roughness"])
    if normal_node:
        normal_map=nodes.new("ShaderNodeNormalMap")
        links.new(normal_node.outputs["Color"],normal_map.inputs["Color"])
        links.new(normal_map.outputs["Normal"],bs.inputs["Normal"])
    log("Applied scanned PBR maps:",folder)

def build_real_environment():
    rng=random.Random(731)
    scene=bpy.context.scene
    # Detailed PBR asphalt: aggregate colour variation and fine surface relief.
    road=ASPHALT
    nodes=road.node_tree.nodes
    links=road.node_tree.links
    bs=nodes.get("Principled BSDF")
    bs.inputs["Roughness"].default_value=.94
    noise=nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value=155
    noise.inputs["Detail"].default_value=4
    ramp=nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color=(.012,.014,.016,1)
    ramp.color_ramp.elements[1].color=(.085,.09,.095,1)
    links.new(noise.outputs["Fac"],ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"],bs.inputs["Base Color"])
    bump=nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value=.28
    bump.inputs["Distance"].default_value=.035
    links.new(noise.outputs["Fac"],bump.inputs["Height"])
    links.new(bump.outputs["Normal"],bs.inputs["Normal"])
    grass=procedural_mat("PBR | lush green natural grass",(.006,.026,.004),(.07,.20,.02),2.2,.95,.3,patch=.035)
    apply_ground_detail(grass,"aerial_grass_rock","aerial_grass_rock",3.0)
    soil=procedural_mat("PBR | exposed soil and gravel",(.045,.032,.018),(.26,.19,.095),3.5,.98,.3,patch=.12)
    apply_pbr_maps(road,"asphalt_02","asphalt_02",QUALITY["road_tile_m"])
    apply_pbr_maps(soil,"gravel_road","gravel_road",2.5)
    bark=procedural_mat("PBR | tree bark",(.035,.016,.008),(.19,.075,.025),6,.96,.2)
    leaves=[
        procedural_mat("Foliage | forest green",(.008,.035,.008),(.035,.13,.018),2,.92,.14),
        procedural_mat("Foliage | sunlit green",(.025,.065,.008),(.14,.23,.035),2.4,.9,.12),
        procedural_mat("Foliage | olive variation",(.035,.055,.008),(.17,.17,.028),2.8,.92,.12)]
    # Replace the flat terrain slab with a large rolling subdivided landscape.
    old=bpy.data.objects.get("Terrain")
    if old: bpy.data.objects.remove(old,do_unlink=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=220,y_subdivisions=200,size=1,location=(0,24,-.15))
    terrain=bpy.context.object
    terrain.name="Landscape | rolling terrain"
    terrain.scale=(330,290,1)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    for vertex in terrain.data.vertices:
        x=vertex.co.x
        y=vertex.co.y+24
        vertex.co.z += terrain_height(x,y)
    for poly in terrain.data.polygons: poly.use_smooth=True
    terrain.data.materials.append(grass)
    # Load real CC0 scanned GLTF vegetation and instance linked mesh data.
    # Each source mesh is decimated once, then reused as linked geometry to keep VRAM sane.
    def scatter_gltf(asset_id, count, scale_range, target_faces, y_range=(-92,145), x_range=(16,88)):
        folder=ROOT/"assets"/"models"/asset_id
        gltf=next(iter(folder.glob("*.gltf")),None) if folder.exists() else None
        if gltf is None:
            log("Missing scanned environment model:",asset_id,"- run python run.py download")
            return 0
        before=set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(gltf))
        imported=[o for o in bpy.data.objects if o not in before]
        meshes=[o for o in imported if o.type=="MESH"]
        if not meshes:
            log("No mesh data in environment asset:",asset_id)
            return 0
        bpy.context.view_layer.update()
        # Decimate the source geometry once; linked instances reuse the same optimized mesh.
        for source in meshes:
            poly_count=len(source.data.polygons)
            if poly_count>target_faces:
                mod=source.modifiers.new("Optimized forest LOD","DECIMATE")
                mod.ratio=max(.008,min(1.0,target_faces/float(poly_count)))
                bpy.context.view_layer.objects.active=source
                source.select_set(True)
                bpy.ops.object.modifier_apply(modifier=mod.name)
                source.select_set(False)
        bpy.context.view_layer.update()
        points=[o.matrix_world @ Vector(corner) for o in meshes for corner in o.bound_box]
        lo=Vector((min(p.x for p in points),min(p.y for p in points),min(p.z for p in points)))
        hi=Vector((max(p.x for p in points),max(p.y for p in points),max(p.z for p in points)))
        center=(lo+hi)*.5
        made=0
        for index in range(count):
            side=rng.choice((-1,1))
            x=side*rng.uniform(*x_range)
            y=rng.uniform(*y_range)
            if -88<y<-28 and abs(x)<31: continue
            scale=rng.uniform(*scale_range)
            rotation=math.radians(rng.uniform(0,360))
            # Follow the same broad terrain profile as the landscape grid.
            local_y=y-24
            edge=max(0.0,min(1.0,(abs(x)-10.5)/42.0))
            hills=(math.sin(x*.031+1.4)*math.cos(y*.024)+.42*math.sin(y*.057+x*.019))
            ground_z=-.15+terrain_height(x,y)
            transform=(Matrix.Translation(Vector((x,y,ground_z)))
                       @ Matrix.Rotation(rotation,4,"Z")
                       @ Matrix.Diagonal((scale,scale,scale,1.0))
                       @ Matrix.Translation(Vector((-center.x,-center.y,-lo.z))))
            for source in meshes:
                dup=source.copy()
                dup.data=source.data
                dup.name="Forest instance | "+asset_id
                scene.collection.objects.link(dup)
                dup.matrix_world=transform @ source.matrix_world
            made+=1
        for obj in imported:
            if obj.name in bpy.data.objects: bpy.data.objects.remove(obj,do_unlink=True)
        log("Scanned asset instances:",asset_id,made,"| source meshes:",len(meshes))
        return made
    scatter_gltf("tree_small_02",52,(1.25,2.15),42000)
    scatter_gltf("pine_sapling_small",38,(1.4,2.4),18000)
    scatter_gltf("grass_medium_01",260,(.35,.85),2500,y_range=(-88,140),x_range=(10.5,32))
    scatter_gltf("rock_moss_set_02",44,(.45,1.2),7000,y_range=(-82,138),x_range=(11.5,38))
    # Groundcover uses a restrained green palette rather than the tan aerial grass/rock scan.
    # Low shrubs are instanced as small clumps, not repeated primitive spheres.
    log("Scanned forest dressing complete")
    # Soft distant hills break the flat horizon.
    hillmat=procedural_mat("Landscape | distant hill vegetation",(.02,.06,.02),(.16,.22,.06),.35,.98,.35,patch=.025)
    for side in (-1,1):
        for i in range(6):
            x=side*(92+i*16)
            y=-35+i*34
            bpy.ops.mesh.primitive_uv_sphere_add(segments=96,ring_count=48,radius=1,location=(x,y,1))
            hill=bpy.context.object
            hill.name="Landscape | distant rolling hill"
            for v in hill.data.vertices:
                n=mnoise.fractal(Vector((v.co.x*1.6+i*5.3+side*11,v.co.y*1.6+i*2.1,v.co.z*1.6)),.8,2.0,5)
                v.co*=1.0+.24*n
            hill.scale=(30,25,rng.uniform(9,19))
            bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
            hill.data.materials.append(hillmat)
            for poly in hill.data.polygons: poly.use_smooth=True
    # Gravel shoulders, drainage channels and roadside dirt margins.
    for side in (-1,1):
        cube("Roadside gravel shoulder",(side*10.2,ROAD_C,-.18),(2.3,ROAD_L,.22),soil)
        for i in range(35):
            y=rng.uniform(-68,130)
            x=side*rng.uniform(10.8,14.8)
            cylinder("Roadside gravel scatter",(x,y,-.055),rng.uniform(.12,.42),.08,soil)
    # HDRI from the repository for believable sky reflections and ambient light.
    hdr=ROOT/"assets"/"hdri"/"kloofendal_48d_partly_cloudy_puresky.hdr"
    world=scene.world or bpy.data.worlds.new("Survival | natural HDRI world")
    scene.world=world
    world.use_nodes=True
    bg=world.node_tree.nodes.get("Background")
    if hdr.exists():
        try:
            env=world.node_tree.nodes.new("ShaderNodeTexEnvironment")
            env.image=bpy.data.images.load(str(hdr),check_existing=True)
            coord=world.node_tree.nodes.new("ShaderNodeTexCoord")
            mapping=world.node_tree.nodes.new("ShaderNodeMapping")
            world.node_tree.links.new(coord.outputs["Generated"],mapping.inputs["Vector"])
            world.node_tree.links.new(mapping.outputs["Vector"],env.inputs["Vector"])
            world.node_tree.links.new(env.outputs["Color"],bg.inputs["Color"])
            bg.inputs["Strength"].default_value=.55
            log("Loaded repository HDRI:",hdr.name)
        except Exception as exc:
            log("HDRI could not be loaded:",exc)
    log("Natural environment generated: rolling terrain, trees, shrubs, rocks, gravel and HDRI")


def make_station():
    """Import the complete CC0 station pack and place it beside (not on) the road."""
    path=ROOT/"assets"/"models"/"petrol_station_cc0.glb"
    if not path.is_file():
        raise FileNotFoundError("Missing petrol station model. Run python run.py survival-build to download it.")
    before=set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported=[o for o in bpy.data.objects if o not in before]
    meshes=[o for o in imported if o.type=="MESH"]
    if not meshes:
        raise RuntimeError("The downloaded petrol station GLB contains no mesh objects.")
    bpy.context.view_layer.update()
    pts=[o.matrix_world @ Vector(corner) for o in meshes for corner in o.bound_box]
    lo=Vector((min(p.x for p in pts),min(p.y for p in pts),min(p.z for p in pts)))
    hi=Vector((max(p.x for p in pts),max(p.y for p in pts),max(p.z for p in pts)))
    center=(lo+hi)*.5
    root=bpy.data.objects.new("Imported CC0 Petrol Station Root",None)
    bpy.context.scene.collection.objects.link(root)
    root.location=center
    for obj in imported:
        world=obj.matrix_world.copy()
        obj.parent=root
        obj.matrix_world=world
    # The source pack is authored with its forecourt frontage along -Y.
    # Rotate the station so its entrance/forecourt faces the road from the left side.
    root.rotation_euler.z=math.radians(90)
    root.location=(-37.0,-58.0,(hi.z-lo.z)*.5+.03)
    root["asset_source"]="3DAssets.dev Petrol Station and Forecourt Shop"
    root["license"]="CC0 1.0 Universal"
    # Dedicated paved access spur from the forecourt to the road shoulder.
    # Station footprint after the 90 degree rotation: world X extent = source Y size and vice versa.
    half_x=(hi.y-lo.y)*.5; half_y=(hi.x-lo.x)*.5
    FLAT_ZONES.append((-37.0,-58.0,half_x+2.5,half_y+2.5))
    FLAT_ZONES.append((-18.0,-58.0,10.5,7.0))
    cube("Petrol station foundation",(-37.0,-58.0,-.5),(half_x*2+5.0,half_y*2+5.0,1.1),CONCRETE,.1)
    cube("Petrol station access driveway",(-18.0,-58.0,-.12),(20.0,13.0,.24),ASPHALT,.08)
    cube("Station driveway road edge marking",(-9.25,-58.0,.015),(.14,12.0,.03),WHITE)
    log("Imported CC0 petrol station pack:",len(meshes),"mesh objects | placed left of road")


def make_road():
    # Wide continuous asphalt route with paved shoulders; intentionally NO metal guardrails.
    cube("Continuous asphalt survival route",(0,ROAD_C,-.55),(18,ROAD_L,1.1),ASPHALT)
    cube("Left asphalt safety shoulder",(-10.0,ROAD_C,-.43),(2.0,ROAD_L,.78),ASPHALT,.06)
    cube("Right asphalt safety shoulder",(10.0,ROAD_C,-.43),(2.0,ROAD_L,.78),ASPHALT,.06)
    # Natural gravel verges, soft grass margins and white edge lines.
    for side in (-1,1):
        cube("Roadside gravel verge",(side*12.1,ROAD_C,-.36),(2.2,ROAD_L,.32),CONCRETE,.08)
        cube("Road edge painted line",(side*9.0,ROAD_C,.012),(.14,ROAD_L,.025),WHITE)
    for y in range(-112,148,8):
        if 112<y<126: continue   # keep the rail crossing clear
        cube("Center lane dash",(0,y,-.005),(.16,3,.025),WHITE)
    # Large natural landscape base sits below the sculpted grass terrain.
    cube("Terrain",(0,24,-1.35),(330,290,.7),GRASS)

def make_levels():
    # Speed breaker with beveled raised profile (collision-safe solid).
    for y in (-5,-2):
        cube("Speed breaker base",(0,y,.13),(17,1.0,.26),YELLOW,.12)
    for x in (-5.5,0,5.5):
        cube("Rough terrain rumble strip",(x,15,.12),(2.0,5,.24),CONCRETE,.18)
    # Pothole-like recessed visual panels and raised broken asphalt lips.
    for x,y in ((-4,27),(3,32),(-2,37),(5,42)):
        cylinder("Pothole dark depression",(x,y,.015),1.05,.025,DARK)
        for a in range(8):
            ang=a*math.tau/8
            cube("Broken asphalt fragment",(x+1.05*math.cos(ang),y+1.05*math.sin(ang),.06),(.55,.22,.12),CONCRETE,.04)
    # Moving obstacle gate with animated arm.
    cube("Obstacle gate frame left",(-7,52,3),(.6,.6,6),YELLOW,.08)
    cube("Obstacle gate frame right",(7,52,3),(.6,.6,6),YELLOW,.08)
    arm=cube("Animated swinging obstacle arm",(0,52,4.8),(13,.5,.5),RED,.12)
    arm.rotation_euler[1]=-.5; arm.keyframe_insert(data_path="rotation_euler",frame=300)
    arm.rotation_euler[1]=.5; arm.keyframe_insert(data_path="rotation_euler",frame=360)
    arm.rotation_euler[1]=-.5; arm.keyframe_insert(data_path="rotation_euler",frame=420)
    # Jump ramp and landing zone.
    ramp=cube("Survival jump ramp",(0,68,1.1),(15,10,1.2),CONCRETE,.2)
    ramp.rotation_euler[0]=math.radians(-8)
    cube("Landing impact zone",(0,87,-.05),(18,18,.4),ASPHALT)
    # Narrow bridge with side rails.
    cube("Narrow bridge deck",(0,103,.1),(9,18,.8),CONCRETE,.12)
    for x in (-4.7,4.7):
        cube("Bridge steel rail",(x,103,1.2),(.3,18,2.2),METAL,.08)
    # Railway crosses the road at 90 degrees. Rails run across X; sleepers sit under them.
    for y in (117.8,120.2):
        cube("Rail track | transverse crossing",(0,y,.12),(38,.16,.24),METAL)
    for x in range(-18,19,2):
        cube("Rail sleeper | transverse crossing",(x,119,-.02),(.35,3.5,.18),CONCRETE)
    for x in (-8,8):
        cube("Rail crossing signal pole",(x,119,3),(.35,.35,6),RED)
        cylinder("Crossing signal lamp",(x,118.7,4.3),.32,.2,RED,(math.pi/2,0,0))
    # Finish arch and cinematic marker.
    for x in (-8,8): cube("Finish arch pillar",(x,139,4),(.7,.7,8),YELLOW,.1)
    cube("Finish arch beam",(0,139,7.8),(17,.8,.8),RED,.12)

def make_lights_camera():
    world=bpy.context.scene.world or bpy.data.worlds.new("Survival World")
    bpy.context.scene.world=world; world.use_nodes=True
    world.node_tree.nodes["Background"].inputs[0].default_value=(.22,.28,.38,1)
    world.node_tree.nodes["Background"].inputs[1].default_value=.9
    if QUALITY["haze_density"]>0 and bpy.context.scene.render.engine!="CYCLES":   # infinite world volume darkens Cycles
        try:   # thin atmospheric haze for depth / aerial perspective
            wn=world.node_tree.nodes; wl=world.node_tree.links
            out=wn.get("World Output")
            vs=wn.new("ShaderNodeVolumeScatter")
            vs.inputs["Density"].default_value=QUALITY["haze_density"]
            vs.inputs["Anisotropy"].default_value=.35
            vs.inputs["Color"].default_value=(.78,.86,1.0,1)
            wl.new(vs.outputs["Volume"],out.inputs["Volume"])
        except Exception as exc:
            log("haze skipped:",exc)
    bpy.ops.object.light_add(type="SUN", location=(-35,-25,48))
    sun=bpy.context.object; sun.name="Natural late-afternoon sun"; sun.data.energy=QUALITY["sun_strength"]
    sun.data.angle=math.radians(QUALITY["sun_angle_deg"])
    sun.data.color=(1.0,.93,.82)
    safe_set(sun.data,"use_contact_shadow",True)
    # ~35 degrees above the horizon, coming from right/behind the camera: long readable shadows.
    sun.rotation_euler=(math.radians(55),math.radians(0),math.radians(40))
    bpy.ops.object.light_add(type="AREA", location=(-8,-54,18))
    area=bpy.context.object; area.name="Petrol canopy fill"; area.data.energy=900
    area.data.shape="DISK"; area.data.size=16
    area.rotation_euler=(0,0,0)
    bpy.ops.object.light_add(type="AREA", location=(12,-20,25))
    rim=bpy.context.object; rim.name="Roadside cinematic fill"; rim.data.energy=500
    rim.data.shape="DISK"; rim.data.size=22
    rim.rotation_euler=(math.radians(12),0,math.radians(155))
    # Opening composition: show the petrol station exit and the six-vehicle queue.
    # Keep the camera low enough for the vehicles to read clearly, rather than
    # looking down the entire empty road from a distant aerial position.
    bpy.ops.object.camera_add(location=(34,-112,25))
    cam=bpy.context.object; cam.name="Survival opening camera"
    target=Vector((0,-55,1.8)); direction=target-cam.location
    cam.rotation_euler=direction.to_track_quat("-Z","Y").to_euler()
    cam.data.lens=38; cam.data.clip_end=1000; bpy.context.scene.camera=cam

def main():
    if not REPORT.exists(): raise FileNotFoundError("Run python run.py vehicle-audit first.")
    audit=json.loads(REPORT.read_text(encoding="utf-8"))
    # Duplicate binaries can be marked duplicate_binary by the audit; the original path remains usable.
    missing=[n for n in VEHICLES if not (CARS/n).is_file()]
    if missing: raise FileNotFoundError("Required audited vehicle file(s) missing: "+", ".join(missing))
    SCENE_DIR.mkdir(exist_ok=True); OUTPUT.mkdir(exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    setup_materials()
    scene=bpy.context.scene
    # Blender 4.x commonly exposes BLENDER_EEVEE_NEXT; Blender 5.3 in this
    # environment exposes BLENDER_EEVEE. Select an engine supported at runtime.
    engines={item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in engines:
        scene.render.engine="BLENDER_EEVEE_NEXT"
    elif "BLENDER_EEVEE" in engines:
        scene.render.engine="BLENDER_EEVEE"
    else:
        raise RuntimeError("No supported Eevee render engine found. Available: "+", ".join(sorted(engines)))
    scene.frame_start=1; scene.frame_end=END; scene.render.fps=FPS
    scene.render.resolution_x=QUALITY["width"]; scene.render.resolution_y=QUALITY["height"]; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"; scene.render.filepath=str(OUTPUT/"survival_")
    scene.render.film_transparent=False
    scene.view_settings.view_transform="AgX"
    scene.view_settings.look="AgX - Medium High Contrast"
    scene.view_settings.exposure=QUALITY["exposure"]
    scene.render.use_motion_blur=True
    scene.render.image_settings.color_mode="RGBA"
    scene.render.resolution_percentage=100
    apply_quality(scene)
    make_station(); make_road(); make_levels(); build_real_environment()
    roots=[]
    # Queue vehicles at the forecourt exit; they depart in sequence toward the challenge.
    for i,name in enumerate(VEHICLES):
        root,objs=import_vehicle(CARS/name,i+1,-40-i*8.2)
        roots.append(root)
        start=1+i*75; finish=start+300
        animate_vehicle(root,-40-i*8.2,145,start,finish)
    # Train is a moving rail-crossing hazard, not a road entrant.
    train=CARS/"steam-locomotive.glb"
    if train.exists():
        before=set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=str(train))
        train_objs=[o for o in bpy.data.objects if o not in before]
        mesh=[o for o in train_objs if o.type=="MESH"]
        if mesh:
            pts=[o.matrix_world @ Vector(c) for o in mesh for c in o.bound_box]
            lo=Vector((min(p.x for p in pts),min(p.y for p in pts),min(p.z for p in pts)))
            hi=Vector((max(p.x for p in pts),max(p.y for p in pts),max(p.z for p in pts)))
            center=(lo+hi)*.5
            root=bpy.data.objects.new("RailHazardRoot",None); scene.collection.objects.link(root)
            for o in train_objs:
                w=o.matrix_world.copy(); o.parent=root; o.matrix_world=w
            root.location=(0,119,-lo.z*.55+.05); root.scale=(.55,.55,.55)
            # Rotate the locomotive 90 degrees so it travels across the road, not along it.
            root.rotation_euler.z=math.radians(90)
            root.location.x=-38; root.keyframe_insert(data_path="location",frame=430)
            root.location.x=38; root.keyframe_insert(data_path="location",frame=510)
    make_lights_camera()
    # Rigid-body world and static collision geometry for the course.
    bpy.ops.rigidbody.world_add()
    rw=scene.rigidbody_world; rw.substeps_per_frame=8; rw.solver_iterations=20
    for o in list(scene.objects):
        if o.type=="MESH" and (o.name.startswith(("Continuous asphalt","Speed breaker","Rough terrain","Survival jump","Narrow bridge","Rail track","Rail sleeper","Guardrail","Bridge steel"))):
            rigid(o,"PASSIVE")
    scene.frame_set(1)
    scene["project"]="Ultimate Vehicle Survival Challenge"
    scene["vehicle_count"]=len(roots)
    scene["physics_scope"]="Rigid-body collision surfaces and obstacles; vehicle travel is cinematic keyframed motion."
    scene["preserved_scenes"]="crash.blend, color_pool.blend"
    # Set camera and output quality to a GPU-friendly preview profile.
    scene.render.filepath=str(OUTPUT/"survival_")
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT))
    log("Saved separate survival scene:",OUT)
    log("Vehicles:",len(roots),"| frames:",END,"| fps:",FPS)
    log("Next: python run.py survival-preview")

if __name__=="__main__": main()
