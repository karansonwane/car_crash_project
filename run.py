#!/usr/bin/env python3
"""Ek command se poora pipeline.

  python run.py download              Polyhaven assets download
  python run.py build                 scene/crash.blend banao (physics + crumple + cameras)
  python run.py preview 70 85 140     chhote preview stills (output/preview/)
  python run.py render                poori video render (output/crash_*.mp4)
  python run.py all                   download -> build -> render
  python run.py open                  crash.blend Blender mein kholo
  python run.py env-detail            detailed environment (river/bridge/terrain/trees/mountains)
  python run.py pool-build            scene/color_pool.blend banao
  python run.py pool-open             color_pool.blend Blender mein kholo
  python run.py pool-render           color pool video render
  python run.py beamng-build          BeamNG-style scene -> scene/beamng_scene.blend
  python run.py beamng-quick          chhota test render -> output/preview/beamng_quick.png
  python run.py beamng-render         final still render -> output/beamng_scene.png
  python run.py beamng-open           beamng_scene.blend Blender mein kholo
  python run.py ref-build             reference-style scene (07) -> scene/beamng_reference.blend
  python run.py ref-quick             chhota test render -> output/preview/beamng_reference_quick.png
  python run.py ref-render            final still render -> output/beamng_reference.png
  python run.py ref-open              beamng_reference.blend Blender mein kholo
  python run.py survival-build        Vehicle Survival Challenge (07): scene + physics bake -> scene/vehicle_survival_reference07.blend
  python run.py survival-stills       12 test frames -> output/preview/survival_f*.png
  python run.py survival-quick        chhota video (960x540) -> output/vehicle_survival_preview.mp4
  python run.py survival-render       full video (1920x1080) -> output/vehicle_survival.mp4
  python run.py survival-open         survival .blend Blender mein kholo
"""
import glob, os, shutil, subprocess, sys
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
    for c in sorted(cands, reverse=True):
        if Path(c).exists():
            return c
    sys.exit("Blender nahi mila. Blender install karo aur BLENDER env variable set karo.")


def run(cmd):
    print(">", " ".join(map(str, cmd)))
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode:
        sys.exit(r.returncode)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd, rest = sys.argv[1], sys.argv[2:]
    scene = ROOT / "scene" / "crash.blend"
    pool_scene = ROOT / "scene" / "color_pool.blend"
    beamng_scene = ROOT / "scene" / "beamng_scene.blend"

    if cmd == "download":
        run([sys.executable, "scripts/01_download_assets.py"])
    elif cmd == "build":
        run([find_blender(), "-b", "--python", "scripts/02_build_scene.py"])
    elif cmd == "preview":
        run([find_blender(), "-b", str(scene), "--python", "scripts/03_preview.py", "--"] + rest)
    elif cmd == "render":
        if not scene.exists():
            sys.exit("Pehle: python run.py build")
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", str(scene), "-a"])
    elif cmd == "all":
        run([sys.executable, "scripts/01_download_assets.py"])
        run([find_blender(), "-b", "--python", "scripts/02_build_scene.py"])
        run([find_blender(), "-b", str(scene), "-a"])
    elif cmd == "env-detail":
        if not scene.exists():
            sys.exit("Pehle: python run.py build")
        run([find_blender(), "-b", str(scene), "--python", "scripts/04_add_environment.py"])
        run([find_blender(), "-b", str(scene), "--python", "scripts/06_detail_environment.py"])
    elif cmd == "open":
        subprocess.Popen([find_blender(), str(scene)])
    elif cmd == "pool-build":
        run([find_blender(), "-b", "--python", "scripts/05_color_pool_scene.py"])
    elif cmd == "pool-open":
        subprocess.Popen([find_blender(), str(pool_scene)])
    elif cmd == "pool-render":
        if not pool_scene.exists():
            sys.exit("Pehle: python run.py pool-build")
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", str(pool_scene), "-a"])
    elif cmd == "beamng-build":
        run([find_blender(), "-b", "--python", "scripts/10_beamng_scene.py"])
    elif cmd == "beamng-quick":
        run([find_blender(), "-b", "--python", "scripts/10_beamng_scene.py", "--", "quick"])
    elif cmd == "beamng-render":
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", "--python", "scripts/10_beamng_scene.py", "--", "render"])
    elif cmd == "beamng-open":
        if not beamng_scene.exists():
            sys.exit("Pehle: python run.py beamng-build")
        subprocess.Popen([find_blender(), str(beamng_scene)])
    elif cmd == "survival-build":
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "survival"])
    elif cmd == "survival-stills":
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "survival", "quick", "stills"])
    elif cmd == "survival-quick":
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "survival", "quick", "render"])
    elif cmd == "survival-render":
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "survival", "render"])
    elif cmd == "survival-open":
        sv_scene = ROOT / "scene" / "vehicle_survival_reference07.blend"
        if not sv_scene.exists():
            sys.exit("Pehle: python run.py survival-build")
        subprocess.Popen([find_blender(), str(sv_scene)])
    elif cmd == "ref-build":
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py"])
    elif cmd == "ref-quick":
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "quick"])
    elif cmd == "ref-render":
        (ROOT / "output").mkdir(exist_ok=True)
        run([find_blender(), "-b", "--python", "scripts/07_beamng_reference_scene.py", "--", "render"])
    elif cmd == "ref-open":
        ref_scene = ROOT / "scene" / "beamng_reference.blend"
        if not ref_scene.exists():
            sys.exit("Pehle: python run.py ref-build")
        subprocess.Popen([find_blender(), str(ref_scene)])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()