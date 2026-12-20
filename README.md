# 🚗 3D Car Crash – Blender + VS Code project (v2)

Photoreal (Cycles) car-crash video: road, trees, grass, HDRI sky (Polyhaven), rigid-body physics,
**crumple deformation**, toot-ne wale car parts, 3 cinematic cameras, ready-to-render MP4.

> **Honest note:** BeamNG ka soft-body engine Blender mein nahi hai. Yahan crash =
> rigid-body physics + breakable parts + impact-synced crumple (shape keys). Cinematic video ke liye
> bahut accha, lekin BeamNG ka node-by-node bending nahi. Wo chahiye to BeamNG.drive (paid, ~$25) mein
> replay record karo.

Is project ko mene Blender 5.0 (Python API) mein sach mein run karke test kiya hai: scene build, physics,
impact detection, crumple, preview renders, imported car (.glb) path. Blender **4.2+ / 5.x** pe chalna chahiye.
Polyhaven download aur final MP4 (FFMPEG) mere sandbox mein test nahi ho sake (internet/ffmpeg nahi tha).

---
## 1) Ek baar ka setup
1. **Blender 4.2+** (blender.org) aur **Python 3.9+**, **VS Code** install karo.
2. VS Code mein folder kholo → recommended extensions install karo (*Blender Development*, *Python*).
3. Blender path:
   - Windows: `set BLENDER=C:\Program Files\Blender Foundation\Blender 4.x\blender.exe`
   - Mac/Linux: `export BLENDER=/path/to/blender`
   (Agar Blender PATH mein hai ya default jagah par hai to ye zaroori nahi; `run.py` khud dhoondhta hai.)

## 2) Pipeline (Ctrl+Shift+P → *Tasks: Run Task*  ya terminal)
| Step | Command | Kya hota hai |
|---|---|---|
| 1 | `python run.py download` | Polyhaven: HDRI sky, road/grass/gravel textures, trees, grass, rocks → `assets/` |
| 2 | `python run.py build` | `scene/crash.blend` banta hai (physics simulate + impact detect + crumple + cameras) |
| 3 | `python run.py preview 60 72 85 140` | Chhote still frames → `output/preview/` (sab check karo) |
| 4 | `python run.py render` | Poori video → `output/crash_*.mp4` |
| – | `python run.py all` | download → build → render |
| – | `python run.py open` | crash.blend Blender mein kholo (Space dabake animation dekho) |

**Bina assets ke bhi chalta hai:** agar download nahi kiya to procedural sky/road/grass/trees use hote hain
(test ke liye), baad mein download karke dobara `build` karo.

## 3) Settings – sab `config.json` mein (code edit nahi karna)
| Key | Matlab |
|---|---|
| `speed_kmh` | crash speed (80 default) |
| `slowmo` | 1.0 = real, 0.5 = half-speed slow motion |
| `obstacle` | `"WALL"` ya `"TREE"` |
| `impact_offset_x` | 0 = seedha takkar, 0.35 = thoda offset (zyada dramatic) |
| `break_strength` | **kam = parts jaldi tootenge** (0.5 = nazuk, 2 = mazboot) |
| `crush_amount` | crumple depth multiplier |
| `car_file` | apni car ka path, e.g. `"cars/mycar.glb"` (khali = test car) |
| `car_rotation_z`, `car_scale` | imported car ko ghumao/scale karo |
| `car_color` | test car ka rang [r,g,b] |
| `trees`, `grass`, `rocks` | kitne scatter hone hain |
| `render.width/height/samples` | quality (4K = 3840×2160, samples 256+) |

Frames: `fps` 60, `release_frame` (car free hoti hai), `end_frame`.

## 4) Apni car lagana (best quality ka main raaz)
Polyhaven mein cars nahi hain. Free sources: **Sketchfab** (Downloadable + CC0/CC-BY), **BlenderKit**, Free3D, CGTrader free.
Format: `.glb` / `.fbx` / `.blend` / `.obj`.

Realistic crash ke liye car **alag-alag parts** mein honi chahiye. Blender mein objects ko ye naam do:

`Body` (main chassis – zaroori), `Cabin`, `Hood`, `Trunk`, `Door_L`, `Door_R`, `Bumper_F`, `Bumper_R`,
`Wheel_FL`, `Wheel_FR`, `Wheel_RL`, `Wheel_RR` (naam mein "wheel/tire/tyre/rim" ho to wheel maana jaata hai).
- Car ka **front +Y** ki taraf ho (nahi to `car_rotation_z` se ghumao: 90, -90, 180).
- Single-mesh car bhi chalti hai (poori ek body ki tarah crumple hogi), par part-separation nahi dikhega.
- Crumple ke liye mesh mein enough vertices chahiye (high-poly / subdivided panels best). Low-poly car ho to
  Blender mein Subdivide/Remesh karke panels ko dense kar lo.

Phir `config.json`: `"car_file": "cars/mycar.glb"` → `python run.py build`.

## 5) Quality tips
- Samples 256–512, 4K, denoise ON (already), GPU (RTX/OptiX) ho to bahut fast.
- Car paint shader: Clearcoat 1.0, Roughness 0.15–0.3, Metallic 0.4+.
- Crash ke baad dhool/smoke: Object → Quick Effects → Quick Smoke impact point pe.
- Glass shatter: *Cell Fracture* addon se windshield todo.
- Color grading/sound: DaVinci Resolve (free) + crash SFX (freesound.org).
- Slow-motion ke liye `slowmo` 0.25; fast ke liye 1.0.

## 6) Problems?
- **Parts bahut ud rahe / bilkul nahi toot rahe** → `break_strength` badlo (0.5 / 2.0).
- **Car ghalat direction** → `car_rotation_z`.
- **Impact frame mismatch** → physics badalne ke baad dobara `python run.py build`.
- **Render slow** → samples 64, 1080p, ya pehle `preview` se check karo.
- **Polyhaven ID nahi mila** → downloader khud milta-julta asset chunta hai; ya `assets.json` mein ID badlo.
- Blender mein physics scrub karne se sim reset hota hai – frame 1 se Space dabake dekho.

## Folder
```
config.json         <- sab settings
assets.json         <- Polyhaven IDs
run.py              <- ek-command runner
scripts/01_download_assets.py   (Polyhaven downloader)
scripts/02_build_scene.py       (scene + physics + crumple + cameras + render)
scripts/03_preview.py           (preview stills)
cars/  assets/  scene/  output/
```
Polyhaven assets CC0 hain (free, commercial use OK). Car model ka license khud check karo.

---
## 4) BeamNG-style scene (`scripts/10_beamng_scene.py`)
Ek still scene jo BeamNG.drive ke bright look jaisa hai: neeli SUV (`cars/` ke `.glb` model se), road pe orange
crash-test dummy, peele/kaale speed bumps, safed + peeli road lines, hills, pine forest, arch bridge, samundar,
rang-birange stands. Sab kuch code se banta hai; sirf HDRI / road-grass textures / grass-rock models `assets/` se
use hote hain (pehle `python run.py download`; na ho to procedural fallback chalta hai).

| Command | Kya hota hai |
|---|---|
| `python run.py beamng-build` | `scene/beamng_scene.blend` banta hai (render nahi) |
| `python run.py beamng-quick` | 640x360 test render -> `output/preview/beamng_quick.png` |
| `python run.py beamng-render` | final render (default 1920x1080, 128 samples) -> `output/beamng_scene.png` |
| `python run.py beamng-open` | Blender mein kholo (camera, gadi, dummy khud move kar sakte ho) |

Settings `config.json` mein optional `"beamng_scene"` key se badlo (defaults script ke upar `DEFAULTS` mein):
```json
"beamng_scene": {
  "car_file": "rally-raid-pickup.glb",
  "car_color": [0.9, 0.05, 0.05],
  "car_yaw_deg": -50,
  "dummy": true,
  "trees_pine": 700,
  "sun_azimuth_deg": 65,
  "render": {"width": 1920, "height": 1080, "samples": 128}
}
```
`output/beamng_scene_preview.png` 1280x720 / 64 samples ka sample render hai (Blender 5.0.1 + Cycles CPU).

## 5) BeamNG reference scene (`scripts/07_beamng_reference_scene.py`)
Ek reference screenshot (neeli Toyota-style SUV, road par orange dummy, peele/kaale speed bumps, khula aasmaan,
road ke peeche arch bridge, kinare par rang-birange stands) ki composition ko dobara banata hai. Gaadi `cars/` ke
`.glb` se aati hai (default `soft-top-4x4.glb`, neeli paint). `10_beamng_scene.py` se alag file hai: output names
alag hain (`beamng_reference.*`), isliye dono saath chal sakte hain.

| Command | Kya hota hai |
|---|---|
| `python run.py ref-build` | `scene/beamng_reference.blend` banta hai |
| `python run.py ref-quick` | 640x360 test -> `output/preview/beamng_reference_quick.png` |
| `python run.py ref-render` | final still (default 1920x1080, 128 samples) -> `output/beamng_reference.png` |
| `python run.py ref-open` | Blender mein kholo |

Settings `config.json` ke optional `"beamng_scene"` block se (keys: `car_file`, `car_color`, `car_yaw_deg`, `dummy`,
`pine_trees`, `leafy_trees`, `grass_tufts`, `rocks`, `sun_azimuth_deg`, `cam_loc`, `cam_target`, `render`...;
defaults script ke upar `DEFAULTS` mein). `output/beamng_reference_preview.png` 1280x720 / 64 samples ka sample render hai.

## 6) Ultimate Vehicle Survival Challenge (`07_beamng_reference_scene.py`, survival mode)
`cars/` ki **saari asli drivable gaadiyan** (4 pahiye wale `.glb`, "copy" duplicates skip) auto-discover hoti hain aur ek hi
lambi road par 7 levels se guzarti hain, petrol station se shuru -> finish arch tak. `steam-locomotive` + `railway-track`
level-crossing train banti hain, `football` giant rolling ball (import na ho to procedural fallback). Scene mein koi text nahi.

| Command | Kya hota hai |
|---|---|
| `python run.py survival-build` | physics simulate + keyframes bake -> `scene/vehicle_survival_reference07.blend` |
| `python run.py survival-stills` | 12 test frames -> `output/preview/survival_f*.png` |
| `python run.py survival-quick` | 960x540 low-sample video -> `output/vehicle_survival_preview.mp4` |
| `python run.py survival-render` | full 1920x1080 video -> `output/vehicle_survival.mp4` |
| `python run.py survival-open` | Blender mein kholo |

Levels: 1 speed bumps - 2 ramp + lava gap - 3 wrecking balls - 4 uphill + rolling football/boulders - 5 train crossing -
6 narrow bridge + rotating sweepers - 7 finale jump + finish. Physics custom raycast-vehicle solver (suspension, tyre friction,
rollover, collisions, damage, toote darwaze) hai, jo keyframes mein bake hota hai (real-time game nahi, cinematic video).
Dents shape-keys se bante hain (soft-body nahi).

`config.json` mein optional `"vehicle_survival"` block: `seed`, `auto_seed_tries` (aisa seed chunta hai jisme 1-3 gaadiyan
finish karein), `grass`, `pines`, `leafy`, `rocks`, `render` (`width`, `height`, `samples`), `fireworks`... Defaults script ke
`SV_DEFAULTS` mein. Sandbox test: Blender 5.0.1, Cycles. Heavy scene hai - viewport slow ho to `grass` / `pines` kam karo.
Preview: `output/survival_preview_sheet.png`.


### Survival: ek-ek gaadi ka cinematic run (default `mode: "sequential"`)
Ab har gaadi ka **alag run** hota hai: pehli gaadi ka kaam (finish ya crash) khatam hone ke baad hi agli start hoti hai.
Har run: title/hero shot -> 7 levels par badalte camera angles (side, head-on, low, high, top, tracking, chase, orbit, impact) ->
finish celebration ya wreck reveal. 6 gaadiyon ka poora video lagbhag 7-8 minute ka banta hai.

    # sab gaadiyan ek lambi video mein
    blender -b --python scripts/07_beamng_reference_scene.py -- survival render
    # sirf ek gaadi ka video (PowerShell):  $env:SV_CFG='{"only":"kei"}'
    # sab saath (purana tareeka):          "vehicle_survival": {"mode": "parallel"}  ya  $env:SV_CFG='{"mode":"parallel"}'

`config.json` / `SV_CFG` keys: `mode`, `only`, `max_vehicles`, `seed`, `auto_seed_tries`, `grass`, `pines`, `render`...
