"""
Vehicle Survival Challenge scene builder.
Creates a separate scene/vehicle_survival.blend; never edits crash.blend or color_pool.blend.
Uses original vehicle models from cars/, with a continuous road, petrol station,
obstacle levels, rail crossing and cinematic cameras. Vehicle motion is keyframed;
road/obstacles use rigid-body collision. This is a cinematic prototype, not a
soft-body vehicle dynamics solver.
"""
import bpy, json, math, random
from pathlib import Path
from mathutils import Vector, Matrix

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
    factor=4.2/max(dims.x,dims.y,0.001)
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


def procedural_mat(name, color_a, color_b, scale, roughness=0.9, bump_strength=0.22):
    material=bpy.data.materials.new(name)
    material.use_nodes=True
    nodes=material.node_tree.nodes
    links=material.node_tree.links
    bs=nodes.get("Principled BSDF")
    bs.inputs["Roughness"].default_value=roughness
    noise=nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value=scale
    noise.inputs["Detail"].default_value=7.0
    noise.inputs["Roughness"].default_value=.72
    ramp=nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color=(*color_a,1)
    ramp.color_ramp.elements[1].color=(*color_b,1)
    links.new(noise.outputs["Fac"],ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"],bs.inputs["Base Color"])
    bump=nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value=bump_strength
    bump.inputs["Distance"].default_value=.08
    links.new(noise.outputs["Fac"],bump.inputs["Height"])
    links.new(bump.outputs["Normal"],bs.inputs["Normal"])
    return material


def apply_pbr_maps(material, folder, prefix, repeat=18):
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
    mapping.inputs["Scale"].default_value=(repeat,repeat,repeat)
    links.new(texcoord.outputs["Generated"],mapping.inputs["Vector"])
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
    if diff: links.new(diff.outputs["Color"],bs.inputs["Base Color"])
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
    grass=procedural_mat("PBR | natural meadow grass",(.018,.045,.012),(.19,.25,.065),4.2,.98,.34)
    soil=procedural_mat("PBR | exposed soil and gravel",(.045,.032,.018),(.26,.19,.095),22,.98,.3)
    apply_pbr_maps(road,"asphalt_02","asphalt_02",24)
    apply_pbr_maps(soil,"gravel_road","gravel_road",16)
    bark=procedural_mat("PBR | tree bark",(.035,.016,.008),(.19,.075,.025),18,.96,.2)
    leaves=[
        procedural_mat("Foliage | forest green",(.008,.035,.008),(.035,.13,.018),5,.92,.14),
        procedural_mat("Foliage | sunlit green",(.025,.065,.008),(.14,.23,.035),6,.9,.12),
        procedural_mat("Foliage | olive variation",(.035,.055,.008),(.17,.17,.028),7,.92,.12)]
    # Replace the flat terrain slab with a large rolling subdivided landscape.
    old=bpy.data.objects.get("Terrain")
    if old: bpy.data.objects.remove(old,do_unlink=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=110,y_subdivisions=110,size=1,location=(0,24,-.15))
    terrain=bpy.context.object
    terrain.name="Landscape | rolling terrain"
    terrain.scale=(330,290,1)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    for vertex in terrain.data.vertices:
        x=vertex.co.x
        y=vertex.co.y+24
        edge=max(0.0,min(1.0,(abs(x)-10.5)/42.0))
        hills=(math.sin(x*.031+1.4)*math.cos(y*.024)+.42*math.sin(y*.057+x*.019))
        vertex.co.z += edge*(.15+abs(hills)*2.4)+max(0,abs(x)-65)*.025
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
            ground_z=-.15+edge*(.15+abs(hills)*2.4)+max(0,abs(x)-65)*.025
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
    hillmat=procedural_mat("Landscape | distant hill vegetation",(.025,.065,.025),(.13,.19,.055),3,.98,.2)
    for side in (-1,1):
        for i in range(6):
            x=side*(92+i*16)
            y=-35+i*34
            bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=16,radius=1,location=(x,y,1))
            hill=bpy.context.object
            hill.name="Landscape | distant rolling hill"
            hill.scale=(30,25,rng.uniform(9,19))
            hill.data.materials.append(hillmat)
            for poly in hill.data.polygons: poly.use_smooth=True
    # Gravel shoulders, drainage channels and roadside dirt margins.
    for side in (-1,1):
        cube("Roadside gravel shoulder",(side*10.2,24,-.18),(2.3,190,.22),soil)
        cube("Roadside drainage channel",(side*12.0,24,-.38),(.55,190,.5),DARK,.12)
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
    # Forecourt: shop moved to the side so it never blocks the vehicle queue.
    cube("Petrol station forecourt",(0,-60,-.35),(38,55,.7),CONCRETE)
    cube("Station shop building",(-24,-64,3),(14,18,6),CONCRETE,.35)
    cube("Shop glass facade",(-16.88,-64,3),(.08,12,3.8),GLASS,.03)
    cube("Shop entrance",(-16.8,-64,1.55),(.12,2,3.1),METAL,.04)
    cube("Station fascia",(-24,-54.7,5.5),(14,.35,1.2),RED,.08)
    cube("Petrol station canopy roof",(0,-57,6.6),(27,17,.65),RED,.2)
    for x in (-12,12):
        for y in (-63,-51):
            cube("Canopy support column",(x,y,3.2),(.42,.42,6.4),WHITE,.08)
    for x in (-8,0,8):
        cube("Fuel pump island",(x,-59,.28),(2.2,2.2,.55),CONCRETE,.12)
        cube("Fuel pump body",(x,-59,1.35),(.95,.85,2.1),WHITE,.12)
        cube("Digital fuel display",(x,-58.53,1.75),(.72,.035,.42),GLASS,.025)
        cube("Fuel nozzle",(x+.58,-59,1.35),(.12,.18,.38),METAL,.04)
        cylinder("Fuel hose",(x+.58,-59.2,1.05),.045,.65,DARK)
    cube("Station sign pole",(-17,-72,7),(.3,.3,7),METAL)
    cube("Station sign",(-17,-72,10.8),(8,.45,2.1),RED,.12)
    cube("Station logo panel",(-17,-71.73,10.8),(6.8,.04,1.2),WHITE,.04)
    for x in (-2,4):
        for y in (-79,-73,-67):
            cube("Forecourt parking bay line",(x,y,.025),(.12,5,.035),WHITE)
    for x in (-18,15):
        cube("Forecourt light pole",(x,-45,5),(.18,.18,10),METAL)
        cylinder("Forecourt lamp",(x,-45,9.8),.42,.2,WHITE)
    # Shop facade depth, framed glazing, door hardware and architectural trim.
    for x in (-27.8,-24.0,-20.2):
        cube("Shop front window glass",(x,-54.92,3.15),(3.1,.08,2.8),GLASS,.035)
        for dx in (-1.62,1.62):
            cube("Shop window mullion",(x+dx,-54.82,3.15),(.09,.12,3.0),METAL,.025)
        cube("Shop window sill",(x,-54.78,1.68),(3.35,.22,.14),WHITE,.025)
        cube("Shop window lintel",(x,-54.78,4.65),(3.35,.22,.14),WHITE,.025)
    cube("Shop door frame",(-17.0,-54.86,2.0),(1.65,.18,4.1),METAL,.04)
    cube("Shop door glass",(-17.0,-54.74,2.0),(1.35,.06,3.75),GLASS,.025)
    cylinder("Shop door handle",(-16.25,-54.61,2.0),.045,.32,METAL,(math.pi/2,0,0))
    cube("Shop roof parapet",(-24,-64,6.15),(14.4,18.4,.35),WHITE,.08)
    cube("Canopy front fascia",(0,-48.35,6.25),(27,.28,.5),RED,.05)
    cube("Canopy side fascia",(13.35,-57,6.25),(.28,17,.5),RED,.05)
    # Fuel station sign lettering (environment signage, not story subtitles).
    bpy.ops.object.text_add(location=(-20.8,-72.28,10.35),rotation=(math.pi/2,0,0))
    sign_text=bpy.context.object; sign_text.name="Station sign | FUEL"
    sign_text.data.body="FUEL"
    sign_text.data.align_x="CENTER"; sign_text.data.align_y="CENTER"
    sign_text.data.size=1.05; sign_text.data.extrude=.012
    sign_text.data.materials.append(RED)
    # Pump safety bollards and lane guidance.
    for x in (-16,-12,-6,-2,2,6,10,14):
        cylinder("Fuel forecourt safety bollard",(x,-62,.62),.12,1.2,YELLOW)
    for y in (-83,-77,-71):
        cube("Forecourt lane divider",(10,y,.025),(.12,4,.035),YELLOW)

def make_road():
    cube("Continuous asphalt survival route",(0,24,-.55),(18,190,1.1),ASPHALT)
    cube("Left road shoulder",(-10,24,-.48),(2,190,.8),CONCRETE)
    cube("Right road shoulder",(10,24,-.48),(2,190,.8),CONCRETE)
    for y in range(-65,115,8):
        cube("Center lane dash",(0,y,-.005),(.16,3,.025),WHITE)
    for x in (-9,9):
        cube("Road edge line",(x,24,.01),(.14,190,.03),YELLOW)
    cube("Terrain",(0,24,-1.35),(300,260,.7),GRASS)
    # Crash barriers
    for x in (-10.2,10.2):
        cube("Guardrail beam",(x,25,1.0),(.22,180,.32),METAL,.06)
        for y in range(-60,112,8): cube("Guardrail post",(x,y,.35),(.25,.3,1.7),METAL)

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
    # Rail crossing hazard, rails and warning gantry.
    for x in (-1.2,1.2):
        cube("Rail track",(x,119,.12),(.16,18,.24),METAL)
    for y in range(111,129,2):
        cube("Rail sleeper",(0,y,-.02),(3.5,.35,.18),CONCRETE)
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
    world.node_tree.nodes["Background"].inputs[1].default_value=.45
    bpy.ops.object.light_add(type="SUN", location=(-35,-25,48))
    sun=bpy.context.object; sun.name="Natural late-afternoon sun"; sun.data.energy=2.2
    sun.data.angle=math.radians(8)
    sun.rotation_euler=(math.radians(28),math.radians(-24),math.radians(-32))
    bpy.ops.object.light_add(type="AREA", location=(-8,-54,18))
    area=bpy.context.object; area.name="Petrol canopy fill"; area.data.energy=2600
    area.data.shape="DISK"; area.data.size=16
    area.rotation_euler=(0,0,0)
    bpy.ops.object.light_add(type="AREA", location=(12,-20,25))
    rim=bpy.context.object; rim.name="Roadside cinematic fill"; rim.data.energy=1800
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
    scene.render.resolution_x=1920; scene.render.resolution_y=1080; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"; scene.render.filepath=str(OUTPUT/"survival_")
    scene.render.film_transparent=False
    scene.view_settings.view_transform="AgX"
    scene.view_settings.look="AgX - Medium High Contrast"
    scene.view_settings.exposure=0.25
    scene.render.use_motion_blur=True
    scene.render.image_settings.color_mode="RGBA"
    scene.render.resolution_percentage=100
    if hasattr(scene,"eevee") and hasattr(scene.eevee,"taa_render_samples"):
        scene.eevee.taa_render_samples=64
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
            root.location=(0,119,-lo.z+.05); root.scale=(.55,.55,.55)
            root.location.y=110; root.keyframe_insert(data_path="location",frame=430)
            root.location.y=128; root.keyframe_insert(data_path="location",frame=510)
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
