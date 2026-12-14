"""Quick preview stills (low-res, low samples).
   python run.py preview 40 64 80 120
   (ya) blender -b scene/crash.blend --python scripts/03_preview.py -- 40 64 80
"""
import bpy, sys
from pathlib import Path

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
frames = sorted({int(a) for a in args}) or [30, 70, 90, 130]
sc = bpy.context.scene
root = Path(bpy.data.filepath).resolve().parent.parent
out = root / "output" / "preview"
out.mkdir(parents=True, exist_ok=True)

sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 960, 540, 100
sc.cycles.samples = int(__import__("os").environ.get("PREVIEW_SAMPLES", 24))
sc.render.image_settings.file_format = "PNG"

sc.frame_set(1)
for f in range(1, frames[-1] + 1):          # physics ko sequence mein simulate karna zaroori hai
    sc.frame_set(f)
    if f in frames:
        sc.render.filepath = str(out / f"frame_{f:04d}.png")
        bpy.ops.render.render(write_still=True)
        print("saved", sc.render.filepath)
