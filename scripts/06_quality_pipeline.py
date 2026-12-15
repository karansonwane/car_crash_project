"""
Blender 5.x-compatible quality pipeline for the crash scene.

This script detects the render engines actually exposed by the installed
Blender build. It prefers Cycles when available; otherwise it uses Eevee Next
or legacy Eevee. It never assumes that Cycles is installed.

Run from the project root:
    python run.py build

Important:
- If Blender has no FFmpeg support, output is a PNG image sequence.
- Eevee uses Blender's normal GPU rendering path; Cycles device settings
  are only configured when the Cycles engine is available.
- This is a render-quality setup, not a FEM/soft-body vehicle physics solver.
"""

import json
from pathlib import Path
import bpy


# ---------------------------------------------------------------------
# PATHS / CONFIG
# ---------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
OUTPUT_DIR = ROOT / "output"
FRAMES_DIR = OUTPUT_DIR / "frames"
SCENE_DIR = ROOT / "scene"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
FRAMES_DIR.mkdir(parents=True, exist_ok=True)
SCENE_DIR.mkdir(parents=True, exist_ok=True)

if not CONFIG_PATH.exists():
    raise FileNotFoundError(f"Missing config.json: {CONFIG_PATH}")

with CONFIG_PATH.open("r", encoding="utf-8") as f:
    CFG = json.load(f)

R = CFG.get("render", {})
scene = bpy.context.scene


# ---------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------

def log(*args):
    print("[quality]", *args)


def get_enum_values(owner, property_name):
    try:
        prop = owner.bl_rna.properties[property_name]
        return {item.identifier for item in prop.enum_items}
    except Exception:
        return set()


def safe_set(owner, prop, value, label=None):
    label = label or prop
    try:
        if not hasattr(owner, prop):
            log("Skipping unsupported setting:", label)
            return False
        setattr(owner, prop, value)
        return True
    except Exception as exc:
        log("Could not set", label, ":", exc)
        return False


def cfg_int(key, default, minimum=0):
    try:
        return max(minimum, int(R.get(key, default)))
    except (TypeError, ValueError):
        return max(minimum, int(default))


def cfg_float(key, default, minimum=None):
    try:
        value = float(R.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    if minimum is not None:
        value = max(minimum, value)
    return value


# ---------------------------------------------------------------------
# 1. DETECT THE RENDER ENGINE AVAILABLE IN THIS BLENDER BUILD
# ---------------------------------------------------------------------

log("Starting render pipeline...")
log("Blender version:", bpy.app.version_string)

engine_values = get_enum_values(scene.render, "engine")
log("Available render engines:", sorted(engine_values))

if "CYCLES" in engine_values:
    render_engine = "CYCLES"
elif "BLENDER_EEVEE_NEXT" in engine_values:
    render_engine = "BLENDER_EEVEE_NEXT"
elif "BLENDER_EEVEE" in engine_values:
    render_engine = "BLENDER_EEVEE"
else:
    raise RuntimeError(
        "No supported render engine found. Available engines: "
        + ", ".join(sorted(engine_values))
    )

scene.render.engine = render_engine
log("Selected render engine:", render_engine)

# Resolution and frame rate
scene.render.resolution_x = cfg_int("width", 1920, 16)
scene.render.resolution_y = cfg_int("height", 1080, 16)
scene.render.resolution_percentage = min(
    100, max(1, cfg_int("percentage", 100, 1))
)
scene.render.fps = cfg_int("fps", CFG.get("fps", 60), 1)
scene.render.fps_base = 1.0
scene.render.use_file_extension = True

log(
    "Resolution:",
    f"{scene.render.resolution_x}x{scene.render.resolution_y}",
    f"at {scene.render.resolution_percentage}%",
)
log("FPS:", scene.render.fps)


# ---------------------------------------------------------------------
# 2. OUTPUT FORMAT
# ---------------------------------------------------------------------

file_formats = get_enum_values(scene.render.image_settings, "file_format")
output_format = "PNG_SEQUENCE"

# Try MP4 only if this Blender build exposes FFmpeg.
if "FFMPEG" in file_formats:
    try:
        scene.render.image_settings.file_format = "FFMPEG"

        ffmpeg_formats = get_enum_values(scene.render.ffmpeg, "format")
        ffmpeg_codecs = get_enum_values(scene.render.ffmpeg, "codec")

        if "MPEG4" not in ffmpeg_formats or "H264" not in ffmpeg_codecs:
            raise RuntimeError("MPEG4/H.264 is not available")

        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        safe_set(
            scene.render.ffmpeg,
            "constant_rate_factor",
            "HIGH",
            "FFmpeg quality",
        )
        safe_set(
            scene.render.ffmpeg,
            "ffmpeg_preset",
            "GOOD",
            "FFmpeg preset",
        )

        scene.render.filepath = str(OUTPUT_DIR / "crash")
        output_format = "MP4"
        log("Output format: MP4 / H.264")
    except Exception as exc:
        log("MP4 setup failed; falling back to PNG:", exc)
        output_format = "PNG_SEQUENCE"

if output_format != "MP4":
    if "PNG" not in file_formats:
        raise RuntimeError(
            "PNG output is unavailable and FFmpeg could not be configured."
        )
    scene.render.image_settings.file_format = "PNG"
    safe_set(scene.render.image_settings, "color_mode", "RGBA", "PNG color mode")
    safe_set(scene.render.image_settings, "color_depth", "8", "PNG color depth")
    scene.render.filepath = str(FRAMES_DIR / "crash_")
    log("Output format: PNG image sequence")
    log("Frames folder:", FRAMES_DIR)


# ---------------------------------------------------------------------
# 3. ENGINE-SPECIFIC QUALITY SETTINGS
# ---------------------------------------------------------------------

if render_engine == "CYCLES":
    # Only access scene.cycles after confirming Cycles is available.
    cycles = getattr(scene, "cycles", None)
    if cycles is not None:
        safe_set(cycles, "samples", cfg_int("samples", 64, 1), "Cycles samples")
        safe_set(
            cycles,
            "use_adaptive_sampling",
            bool(R.get("adaptive_sampling", True)),
            "Adaptive sampling",
        )
        safe_set(
            cycles,
            "adaptive_threshold",
            cfg_float("adaptive_threshold", 0.025, 0.0),
            "Adaptive threshold",
        )
        safe_set(
            cycles,
            "use_denoising",
            bool(R.get("denoising", True)),
            "Cycles denoising",
        )
        safe_set(cycles, "max_bounces", cfg_int("max_bounces", 8), "Max bounces")
        safe_set(
            cycles,
            "diffuse_bounces",
            cfg_int("diffuse_bounces", 3),
            "Diffuse bounces",
        )
        safe_set(
            cycles,
            "glossy_bounces",
            cfg_int("glossy_bounces", 4),
            "Glossy bounces",
        )
        safe_set(
            cycles,
            "transmission_bounces",
            cfg_int("transmission_bounces", 6),
            "Transmission bounces",
        )

        denoisers = get_enum_values(cycles, "denoiser")
        if "OPENIMAGEDENOISE" in denoisers:
            safe_set(
                cycles,
                "denoiser",
                "OPENIMAGEDENOISE",
                "OpenImageDenoise",
            )

        # Configure a GPU only when Cycles is the active render engine.
        cycles.device = "CPU"
        gpu_selected = False
        selected_backend = "CPU"
        selected_devices = []

        try:
            cycles_addon = bpy.context.preferences.addons.get("cycles")
            if cycles_addon:
                prefs = cycles_addon.preferences
                backend_values = get_enum_values(prefs, "compute_device_type")

                for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
                    if backend not in backend_values:
                        continue
                    try:
                        prefs.compute_device_type = backend
                        prefs.get_devices()
                        devices = list(getattr(prefs, "devices", []))
                        usable = [
                            d for d in devices
                            if getattr(d, "type", "CPU") != "CPU"
                        ]
                        if not usable:
                            continue

                        for device in devices:
                            device.use = device in usable

                        cycles.device = "GPU"
                        gpu_selected = True
                        selected_backend = backend
                        selected_devices = [
                            getattr(d, "name", "GPU") for d in usable
                        ]
                        break
                    except Exception as exc:
                        log("GPU backend", backend, "not usable:", exc)
        except Exception as exc:
            log("GPU detection issue:", exc)

        if gpu_selected:
            log("Cycles GPU:", selected_backend, selected_devices)
        else:
            log("Cycles CPU rendering selected.")

    else:
        log("Cycles engine is listed, but scene.cycles is unavailable.")

else:
    # Eevee settings vary between Blender releases; set only properties
    # that exist in this installed build.
    eevee = getattr(scene, "eevee", None)

    if eevee is not None:
        safe_set(
            eevee,
            "taa_render_samples",
            cfg_int("eevee_samples", 64, 1),
            "Eevee render samples",
        )
        safe_set(
            eevee,
            "taa_samples",
            cfg_int("eevee_viewport_samples", 32, 1),
            "Eevee viewport samples",
        )
        safe_set(
            eevee,
            "use_gtao",
            True,
            "Eevee ambient occlusion",
        )
        safe_set(
            eevee,
            "gtao_distance",
            cfg_float("ao_distance", 3.0, 0.0),
            "Eevee AO distance",
        )
        safe_set(
            eevee,
            "gtao_factor",
            cfg_float("ao_factor", 1.25, 0.0),
            "Eevee AO factor",
        )

    log(
        "Cycles is not available in this Blender build; "
        "using the selected Eevee engine."
    )
    log("Eevee rendering is handled by Blender's display/GPU backend.")


# ---------------------------------------------------------------------
# 4. MOTION BLUR
# ---------------------------------------------------------------------

safe_set(
    scene.render,
    "use_motion_blur",
    bool(R.get("motion_blur", True)),
    "Motion blur",
)
safe_set(
    scene.render,
    "motion_blur_shutter",
    cfg_float("motion_blur_shutter", 0.35, 0.0),
    "Motion blur shutter",
)


# ---------------------------------------------------------------------
# 5. COLOR MANAGEMENT
# ---------------------------------------------------------------------

view_transforms = get_enum_values(scene.view_settings, "view_transform")

if "AgX" in view_transforms:
    safe_set(scene.view_settings, "view_transform", "AgX", "AgX transform")
elif "Standard" in view_transforms:
    safe_set(
        scene.view_settings,
        "view_transform",
        "Standard",
        "Standard transform",
    )

available_looks = get_enum_values(scene.view_settings, "look")
requested_look = str(R.get("look", "AgX - Medium High Contrast"))

if requested_look in available_looks:
    safe_set(scene.view_settings, "look", requested_look, "Color look")
else:
    log("Color look not supported; keeping Blender default:", requested_look)

safe_set(
    scene.view_settings,
    "exposure",
    cfg_float("exposure", 0.0),
    "Exposure",
)
safe_set(scene.view_settings, "gamma", 1.0, "Gamma")


# ---------------------------------------------------------------------
# 6. COMPOSITOR
# ---------------------------------------------------------------------
# Do not access scene.node_tree or scene.use_nodes here. This Blender
# installation previously raised an AttributeError for scene.node_tree.
# Bloom is skipped safely; render setup should not fail because of it.

if bool(R.get("glare", True)):
    log("Compositor bloom skipped for this Blender build's API compatibility.")
else:
    log("Compositor effects disabled by config.")


# ---------------------------------------------------------------------
# 7. SCENE METADATA
# ---------------------------------------------------------------------

metadata = {
    "quality_profile": str(R.get("profile", "configured")),
    "render_engine_selected": render_engine,
    "render_backend": (
        selected_backend if render_engine == "CYCLES" else "BLENDER_DEFAULT"
    ),
    "output_format": output_format,
    "simulation_seed": int(CFG.get("seed", 7)),
    "physics_note": (
        "Rigid bodies and scripted/cinematic mesh deformation; "
        "not FEM or a full soft-body vehicle solver."
    ),
}

for key, value in metadata.items():
    try:
        scene[key] = value
    except Exception as exc:
        log("Could not save metadata", key, ":", exc)


# ---------------------------------------------------------------------
# 8. SAVE BLEND FILE
# ---------------------------------------------------------------------

blend_output = SCENE_DIR / "crash.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_output))

print("\n========================================")
print("[quality] PIPELINE CONFIGURATION SAVED")
print("========================================")
print("[quality] Blender:", bpy.app.version_string)
print("[quality] Render engine:", render_engine)
print(
    "[quality] Resolution:",
    f"{scene.render.resolution_x} x {scene.render.resolution_y}",
    f"at {scene.render.resolution_percentage}%",
)
print("[quality] FPS:", scene.render.fps)
print("[quality] Output:", output_format)
print("[quality] File:", scene.render.filepath)
print("[quality] Saved:", blend_output)
print("========================================\n")
