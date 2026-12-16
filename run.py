#!/usr/bin/env python3
"""One-command Blender pipeline.

  python run.py download
  python run.py build                 build crash scene + apply quality profile
  python run.py preview 70 85 140
  python run.py render
  python run.py all                   download -> build -> render
  python run.py open
  python run.py pool-build | pool-open | pool-render
  python run.py validate              validate project files and config without Blender
  python run.py vehicle-audit         inspect all vehicle models without changing assets
  python run.py survival-build        build separate vehicle survival scene
  python run.py survival-look         apply BeamNG-style bright environment (trees, houses, sky, colours)
  python run.py survival-preview      render one low-cost preview frame
  python run.py survival-open         open survival scene in Blender
  python run.py survival-render       render survival animation
"""
import ast, glob, json, os, shutil, subprocess, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def find_blender():
    env = os.environ.get("BLENDER")
    if env and Path(env).exists():
        return env
    exe = shutil.which("blender")
    if exe:
        return exe
    cands = (glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe")
             + glob.glob("/Applications/Blender.app/Contents/MacOS/Blender")
             + ["/snap/bin/blender", "/usr/bin/blender", "/usr/local/bin/blender"]
             + glob.glob(str(Path.home() / "Downloads/blender*/blender")))
    for candidate in sorted(cands, reverse=True):
        if Path(candidate).exists():
            return candidate
    sys.exit("Blender not found. Install Blender 4.2+ and set BLENDER if needed.")


def run(cmd):
    print(">", " ".join(map(str, cmd)), flush=True)
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode:
        sys.exit(result.returncode)



def open_blend(blender, scene):
    """Launch a .blend file in a detached GUI process on Windows and desktop OSes."""
    if not scene.is_file():
        sys.exit("Scene file not found: " + str(scene))
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        process = subprocess.Popen([blender, str(scene)], cwd=str(ROOT), creationflags=flags)
    except OSError as exc:
        sys.exit("Could not launch Blender GUI: " + str(exc))
    print("Blender GUI launch requested.")
    print("Scene:", scene)
    print("Process ID:", process.pid, flush=True)


def build_crash(blender):
    run([blender, "-b", "--python", "scripts/02_build_scene.py"])
    scene = ROOT / "scene" / "crash.blend"
    run([blender, "-b", str(scene), "--python", "scripts/06_quality_pipeline.py", "scripts/07_vehicle_asset_audit.py"])



def download_survival_station():
    """Download the CC0 petrol station starter GLB if it is not already present."""
    target = ROOT / "assets" / "models" / "petrol_station_cc0.glb"
    if target.is_file() and target.stat().st_size > 500_000:
        print("Petrol station asset already downloaded:", target, flush=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    url = "https://cdn.3dassets.dev/assets/33992/v1/model.glb"
    print("Downloading CC0 petrol station pack (3DAssets.dev)...", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "CarCrashProject/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response, target.open("wb") as output:
            shutil.copyfileobj(response, output)
    except Exception:
        if target.exists():
            target.unlink()
        raise
    if target.stat().st_size < 500_000:
        target.unlink(missing_ok=True)
        sys.exit("Petrol station download looks incomplete; please retry.")
    print("Downloaded petrol station:", target.stat().st_size, "bytes", flush=True)


def validate():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    required = ["run.py", "config.json", "assets.json", "scripts/02_build_scene.py",
                "scripts/03_preview.py", "scripts/05_color_pool_scene.py",
                "scripts/06_quality_pipeline.py", "scripts/07_vehicle_asset_audit.py",
                "scripts/08_vehicle_survival.py", "scripts/09_beamng_look.py"]
    missing = [p for p in required if not (ROOT / p).is_file()]
    if missing:
        sys.exit("Missing project files: " + ", ".join(missing))
    syntax_targets = ["run.py", "scripts/08_vehicle_survival.py", "scripts/09_beamng_look.py"]
    for relative in syntax_targets:
        try:
            ast.parse((ROOT / relative).read_text(encoding="utf-8"), filename=relative)
        except SyntaxError as exc:
            sys.exit("Python syntax error in " + relative + ", line " + str(exc.lineno) + ": " + exc.msg)
    car = ROOT / cfg.get("car_file", "")
    if not car.is_file():
        sys.exit(f"Configured vehicle model not found: {car}")
    render = cfg.get("render", {})
    if int(render.get("width", 0)) < 1 or int(render.get("height", 0)) < 1:
        sys.exit("Render width and height must be positive.")
    if int(cfg.get("fps", 0)) < 1 or int(cfg.get("end_frame", 0)) < 2:
        sys.exit("Invalid FPS or end_frame.")
    print("Project validation passed.")
    print("Vehicle:", car.relative_to(ROOT))
    print("Render:", render["width"], "x", render["height"], "@", cfg["fps"], "fps")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd, rest = sys.argv[1], sys.argv[2:]
    scene = ROOT / "scene" / "crash.blend"
    pool_scene = ROOT / "scene" / "color_pool.blend"
    survival_scene = ROOT / "scene" / "vehicle_survival.blend"

    if cmd == "validate":
        validate()
    elif cmd == "download":
        run([sys.executable, "scripts/01_download_assets.py"])
    elif cmd == "build":
        build_crash(find_blender())
    elif cmd == "preview":
        run([find_blender(), "-b", str(scene), "--python", "scripts/03_preview.py", "--"] + rest)
    elif cmd == "render":
        if not scene.exists():
            sys.exit("Build first: python run.py build")
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", str(scene), "-a"])
    elif cmd == "all":
        run([sys.executable, "scripts/01_download_assets.py"])
        build_crash(find_blender())
        run([find_blender(), "-b", str(scene), "-a"])
    elif cmd == "open":
        open_blend(find_blender(), scene)
    elif cmd == "vehicle-audit":
        run([find_blender(), "-b", "--python", "scripts/07_vehicle_asset_audit.py"])
    elif cmd == "survival-build":
        download_survival_station()
        run([find_blender(), "-b", "--python", "scripts/08_vehicle_survival.py"])
        run([find_blender(), "-b", str(survival_scene), "--python", "scripts/09_beamng_look.py"])
    elif cmd == "survival-look":
        if not survival_scene.exists():
            sys.exit("Build first: python run.py survival-build")
        run([find_blender(), "-b", str(survival_scene), "--python", "scripts/09_beamng_look.py"])
    elif cmd == "survival-preview":
        if not survival_scene.exists():
            sys.exit("Build first: python run.py survival-build")
        run([find_blender(), "-b", str(survival_scene), "--python-expr", "import bpy; s=bpy.context.scene; s.frame_set(1); s.render.image_settings.file_format=\"PNG\"; s.render.resolution_percentage=60; s.render.filepath=r\"" + str(ROOT / "output" / "survival_preview") + "\"; bpy.ops.render.render(write_still=True)"])
    elif cmd == "survival-open":
        if not survival_scene.exists():
            sys.exit("Build first: python run.py survival-build")
        open_blend(find_blender(), survival_scene)
    elif cmd == "survival-render":
        if not survival_scene.exists():
            sys.exit("Build first: python run.py survival-build")
        OUTPUT.mkdir(exist_ok=True)
        sequence = OUTPUT / "vehicle_survival_challenge_"
        run([find_blender(), "-b", str(survival_scene), "-a"])
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            mp4 = OUTPUT / "vehicle_survival_challenge.mp4"
            pattern = str(sequence) + "%04d.png"
            command = [ffmpeg, "-y", "-framerate", "30", "-i", pattern,
                       "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)]
            run(command)
            print("MP4 saved:", mp4)
        else:
            print("FFmpeg was not found. Blender rendered the PNG image sequence:")
            print(str(sequence) + "####.png")
            print("Install FFmpeg and rerun the conversion, or keep the PNG frames.")
    elif cmd == "pool-build":
        run([find_blender(), "-b", "--python", "scripts/05_color_pool_scene.py"])
    elif cmd == "pool-open":
        open_blend(find_blender(), pool_scene)
    elif cmd == "pool-render":
        if not pool_scene.exists():
            sys.exit("Build first: python run.py pool-build")
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", str(pool_scene), "-a"])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
