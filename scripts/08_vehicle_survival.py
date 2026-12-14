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
from mathutils import Vector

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

def make_station():
    # Forecourt and realistic simple petrol-station architecture.
    cube("Petrol station forecourt",(0,-60,-.35),(34,55,.7),CONCRETE)
    cube("Station building",(0,-75,3),(25,12,6),CONCRETE,.25)
    cube("Station fascia",(0,-68.8,5.7),(25,.35,1.5),RED,.08)
    cube("Station canopy roof",(0,-55,6.6),(31,15,.65),RED,.2)
    for x in (-12,12):
        cube("Canopy column",(x,-55,3.2),(.55,.55,6.4),WHITE,.08)
    for x in (-7,0,7):
        cube("Fuel pump base",(x,-59,1.0),(1.5,1.2,2),WHITE,.12)
        cube("Fuel pump display",(x,-59,2.2),(1.25,.12,.5),GLASS,.04)
        for dx in (-.45,.45): cylinder("Pump hose reel",(x+dx,-59.5,1.8),.09,.12,METAL,(math.pi/2,0,0))
    cube("Station sign post",(-15,-68,8),(.35,.35,8),METAL)
    cube("Station sign",(-15,-68,12),(7,.35,2.4),RED,.12)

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
    bpy.ops.object.light_add(type="SUN", location=(0,-20,35))
    sun=bpy.context.object; sun.name="Late afternoon sun"; sun.data.energy=2.0
    sun.rotation_euler=(math.radians(25),math.radians(-20),math.radians(-25))
    bpy.ops.object.light_add(type="AREA", location=(0,-50,22))
    area=bpy.context.object; area.name="Station softbox"; area.data.energy=4500; area.data.shape="DISK"; area.data.size=18
    area.rotation_euler=(0,0,0)
    # Opening composition: show the petrol station exit and the six-vehicle queue.
    # Keep the camera low enough for the vehicles to read clearly, rather than
    # looking down the entire empty road from a distant aerial position.
    bpy.ops.object.camera_add(location=(32,-112,22))
    cam=bpy.context.object; cam.name="Survival opening camera"
    target=Vector((0,-49,1.2)); direction=target-cam.location
    cam.rotation_euler=direction.to_track_quat("-Z","Y").to_euler()
    cam.data.lens=35; bpy.context.scene.camera=cam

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
    scene.render.use_motion_blur=True
    scene.render.image_settings.color_mode="RGBA"
    scene.render.resolution_percentage=70
    make_station(); make_road(); make_levels()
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
