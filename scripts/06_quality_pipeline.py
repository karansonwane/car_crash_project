"""Apply configurable, hardware-aware Cycles settings to the generated crash scene.

This is a render-pipeline enhancement, not a vehicle soft-body/FEM solver.
Run after scene generation: blender -b scene/crash.blend --python scripts/06_quality_pipeline.py
"""
import json
from pathlib import Path
import bpy

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text())
R = CFG.get("render", {})
scene = bpy.context.scene

# Render format and deterministic output.
scene.render.engine = "CYCLES"
scene.render.resolution_x = int(R.get("width", 1920))
scene.render.resolution_y = int(R.get("height", 1080))
scene.render.resolution_percentage = int(R.get("percentage", 100))
scene.render.fps = int(CFG.get("fps", 60))
scene.render.fps_base = 1.0
scene.render.image_settings.file_format = "FFMPEG"
scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"
scene.render.ffmpeg.constant_rate_factor = "HIGH"
scene.render.ffmpeg.ffmpeg_preset = "GOOD"
scene.render.filepath = str(ROOT / "output" / "crash_")
scene.render.use_file_extension = True

cycles = scene.cycles
cycles.samples = int(R.get("samples", 64))
cycles.use_adaptive_sampling = True
cycles.adaptive_threshold = float(R.get("adaptive_threshold", 0.025))
cycles.use_denoising = bool(R.get("denoising", True))
cycles.max_bounces = int(R.get("max_bounces", 8))
cycles.diffuse_bounces = int(R.get("diffuse_bounces", 3))
cycles.glossy_bounces = int(R.get("glossy_bounces", 4))
cycles.transmission_bounces = int(R.get("transmission_bounces", 6))
cycles.transparent_max_bounces = 4

try:
    cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass

scene.render.use_motion_blur = bool(R.get("motion_blur", True))
scene.render.motion_blur_shutter = float(R.get("motion_blur_shutter", 0.35))

# Filmic/AgX display transform with a restrained contrast look.
try:
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = R.get("look", "AgX - Medium High Contrast")
except Exception:
    try:
        scene.view_settings.view_transform = "Filmic"
        scene.view_settings.look = "Medium High Contrast"
    except Exception:
        pass
scene.view_settings.exposure = float(R.get("exposure", 0.0))
scene.view_settings.gamma = 1.0

# Subtle highlight bloom; avoids changing the scene's material/geometry.
if R.get("glare", True):
    scene.use_nodes = True
    tree = scene.node_tree
    if tree:
        nodes, links = tree.nodes, tree.links
        comp = next((n for n in nodes if n.type == "COMPOSITE"), None)
        rl = next((n for n in nodes if n.type == "R_LAYERS"), None)
        if comp and rl and not any(n.type == "GLARE" and n.label == "Crash highlight bloom" for n in nodes):
            glare = nodes.new("CompositorNodeGlare")
            glare.name = "Crash_Highlight_Bloom"
            glare.label = "Crash highlight bloom"
            try:
                glare.glare_type = "FOG_GLOW"
                glare.quality = "HIGH"
                glare.threshold = float(R.get("glare_threshold", 1.5))
                glare.size = 7
            except Exception:
                pass
            # Route Render Layers through glare into Composite.
            for link in list(links):
                if link.to_node == comp and link.to_socket.name == "Image":
                    links.remove(link)
            links.new(rl.outputs["Image"], glare.inputs["Image"])
            links.new(glare.outputs["Image"], comp.inputs["Image"])

# Prefer NVIDIA OptiX on RTX cards, then CUDA; safely retain CPU fallback.
cycles.device = "CPU"
gpu_selected = False
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            devices = list(prefs.devices)
            usable = [d for d in devices if d.type == backend]
            if usable:
                for device in devices:
                    device.use = device in usable
                cycles.device = "GPU"
                gpu_selected = True
                print("[quality] GPU backend:", backend, "devices:", [d.name for d in usable])
                break
        except Exception as exc:
            print("[quality] backend unavailable:", backend, exc)
except Exception as exc:
    print("[quality] GPU discovery failed; CPU fallback:", exc)

# Reproducibility metadata for the .blend file.
scene["quality_profile"] = str(R.get("profile", "configured"))
scene["render_device_selected"] = "GPU" if gpu_selected else "CPU"
scene["simulation_seed"] = int(CFG.get("seed", 7))
scene["physics_note"] = "Rigid bodies and breakable part constraints; deformation is cinematic mesh deformation, not FEM."

out = ROOT / "scene" / "crash.blend"
out.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out))
print("[quality] saved:", out)
print("[quality] resolution:", scene.render.resolution_x, "x", scene.render.resolution_y,
      "@", scene.render.fps, "fps; samples:", cycles.samples,
      "; device:", scene["render_device_selected"])
