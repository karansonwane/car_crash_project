# 3D Car Crash Simulation — Blender / Python

A reproducible Blender scene-generation and rendering project. It uses imported GLB vehicles, Blender rigid-body simulation, breakable rigid-body constraints, cinematic mesh deformation, HDRI/PBR environment assets, and Cycles rendering.

> **Physics honesty:** this is not BeamNG.drive. Blender's built-in rigid-body system does not provide BeamNG's node-based soft-body vehicle solver. The current deformation is a scripted, impact-timed mesh/shape-key effect; it is not FEM and does not calculate structural stress, plastic strain, or panel tearing. Detached parts are rigid bodies connected with breakable constraints. Results are cinematic approximations, not engineering crash simulation.

## Requirements

- Blender 4.2+ (Blender 5.x recommended; Blender Python API is used by the scene scripts).
- Python 3.9+ for the command-line runner and asset downloader.
- Windows / macOS / Linux.
- NVIDIA RTX GPU is optional. The render pipeline attempts OptiX, then CUDA, then other supported backends, and falls back to CPU.
- Internet is needed only for downloading optional Poly Haven assets.

The repository already includes a GLB vehicle, an HDRI, and several environment assets. The crash configuration now selects the included `cars/soft-top-4x4.glb` model rather than silently falling back to the procedural test car.

## Setup (Windows PowerShell)

```powershell
git clone https://github.com/karansonwane/car_crash_project.git
cd car_crash_project
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Blender is a separate application; install Blender 4.2+ from blender.org. If Blender is not on PATH, set its executable path:

```powershell
$env:BLENDER = "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

Check the repository configuration and selected car:

```powershell
python run.py validate
python run.py vehicle-audit
```

## Vehicle asset audit

Run `python run.py vehicle-audit` to inspect every unique model file in `cars/` using the installed Blender importer. The report is written to `output/vehicle_asset_audit.json` and includes mesh names, dimensions, material names, possible wheel meshes, duplicate file hashes, and import errors. This audit is read-only: it does not edit source models or existing `.blend` scenes. Road vehicles and rail vehicles are classified separately; support assets such as footballs and railway tracks are not treated as vehicle candidates.

## Crash pipeline

```powershell
python run.py build
python run.py preview 50 60 70 85 110 140
python run.py render
```

- `build`: constructs `scene/crash.blend`, runs the existing rigid-body simulation / impact detection / part constraints / cinematic deformation, then applies the configured Cycles quality profile.
- `preview`: renders selected frames at preview resolution (not the final 4K settings).
- `render`: renders the saved animation to `output/crash_*.mp4`.
- `all`: downloads optional assets, builds the scene and renders.

Other commands:

```powershell
python run.py download
python run.py open
python run.py pool-build
python run.py pool-open
python run.py pool-render
```

## Quality configuration

Edit `config.json`; no source edits are required for the exposed settings.

| Setting | Purpose |
|---|---|
| `car_file` | Vehicle model path relative to the repository root |
| `car_rotation_z`, `car_scale` | Imported vehicle orientation and scale |
| `speed_kmh`, `slowmo` | Approach speed and simulation time scale |
| `break_strength` | Breakable-constraint threshold multiplier |
| `crush_amount` | Strength of the existing cinematic deformation effect |
| `seed` | Reproducible procedural environment seed |
| `fps`, `release_frame`, `end_frame` | Timeline configuration |
| `render.width/height` | Output dimensions (default profile: 3840 × 2160) |
| `render.samples` | Cycles sample count |
| `render.denoising` | Cycles denoising |
| `render.motion_blur` | Motion blur |
| `render.glare` | Subtle compositor highlight glow |

### Hardware guidance

The committed default is 4K / 60 FPS / 64 Cycles samples with denoising. This is a quality target, not a real-time playback promise. 4K rendering can exceed 6 GB of VRAM depending on the imported model, textures, scene complexity and Blender version. If GPU memory is exhausted, try 1920 × 1080 or 2560 × 1440, 32 samples, and disable glare. The pipeline will attempt GPU rendering and otherwise use CPU.

## Vehicle model requirements

For meaningful independent damage, use a licensed, detailed vehicle asset with separately modeled parts (chassis/body, hood, doors, bumpers, glass, wheels, mirrors, interior). Mesh names should include recognizable terms such as `Body`, `Hood`, `Door_L`, `Bumper_F`, and `Wheel_FL` where possible. The current importer can load GLB/GLTF, FBX, OBJ and Blender files, but a single combined mesh cannot detach panels independently.

The included model is a visual starting point; its exact mesh separation and topology determine which components can be independently constrained or deformed. Do not assume every imported GLB contains physically separable panels.

## What is and is not implemented

**Current project capabilities**
- Imported vehicle geometry and existing material slots.
- Blender rigid-body simulation and breakable constraints for imported objects.
- Impact detection and scripted localized front-end mesh deformation.
- HDRI world lighting, PBR road / ground materials and environment assets.
- Cinematic camera cuts, motion blur, Cycles rendering, denoising and GPU backend selection.
- Reproducible procedural scatter using a configured random seed.

**Not BeamNG-equivalent**
- No FEM / nonlinear shell solver for sheet metal.
- No physically validated crumple zones, strain-rate material model, weld failure, or crash-energy model.
- No guaranteed per-panel glass fracture or physically simulated laminated windshield.
- No validated suspension kinematics / tire model comparable to a dedicated vehicle simulator.
- No promise of 60 rendered frames per second; 60 FPS is the output timeline rate.

A future FEM/soft-body stage would require purpose-built panel meshes, material calibration, a solver integration, and extensive collision / stability tests. Merely increasing mesh density or adding shape keys does not create FEM.

## Repository layout

```
run.py
config.json
assets.json
cars/                         # GLB vehicle assets
assets/                       # HDRI, PBR textures and environment models
scripts/01_download_assets.py
scripts/02_build_scene.py     # crash scene + rigid bodies + deformation
scripts/03_preview.py
scripts/04_add_environment.py
scripts/05_color_pool_scene.py
scripts/06_quality_pipeline.py # configurable Cycles quality post-process
scene/                        # generated .blend files
output/                       # generated previews and renders
```

Generated `.blend`, previews and videos are local build outputs; do not commit large generated renders unless intentionally versioning them.


## Vehicle survival challenge (separate scene)

The survival prototype is built independently and does not overwrite `scene/crash.blend` or `scene/color_pool.blend`.

```powershell
python run.py vehicle-audit
python run.py download
python run.py survival-build
python run.py survival-preview
python run.py survival-open
python run.py survival-render
```

The builder imports the six road-vehicle GLBs, creates a petrol-station forecourt and a continuous obstacle route, and places the steam locomotive as a railway-crossing hazard. It writes `scene/vehicle_survival.blend` and preview/render outputs under `output/`.

This first stage is a cinematic prototype: vehicle travel is keyframed and course obstacles use rigid-body collision. It is **not** a full vehicle dynamics, suspension, FEM or soft-body crash solver. Inspect the preview before attempting a full animation render.

## Survival environment quality upgrade

The separate `vehicle_survival.blend` builder now creates a more detailed natural setting:
- rolling subdivided terrain with a natural green procedural base and distant hills;
- optimized linked instances of scanned CC0 tree, pine sapling, grass and mossy-rock GLTF assets (downloaded through the existing Poly Haven asset downloader);
- repository HDRI lighting when the HDR file is present;
- scanned PBR asphalt and gravel diffuse, roughness and normal maps;
- a more detailed side-positioned petrol-station shop with divided glazing, door hardware, fascia lettering, pump details, bollards, canopy trim and forecourt lights;
- higher-quality cinematic sunlight and a 60% preview render for visual review.

The scanned vegetation assets are decimated once per source mesh and then instanced with shared mesh data to reduce memory use. Run `python run.py download` before building so the models listed in `assets.json` are present.

Build and inspect the low-cost preview before attempting a full animation render:

```powershell
git pull origin upgrade/beamng-style-v1
python run.py survival-build
python run.py survival-preview
```

This is still an Eevee environment/animation prototype. Vehicle travel is keyframed and rigid-body collision geometry is provided for selected course objects; this does not implement BeamNG's soft-body vehicle solver, full suspension simulation, or mesh deformation. Do not treat the scene as a finished BeamNG-equivalent simulation.


### Survival course layout and petrol station update

The survival build automatically downloads the CC0 Petrol Station and Forecourt Shop starter GLB from 3DAssets.dev into `assets/models/petrol_station_cc0.glb` before Blender starts. The full modular pack includes a canopy, dispensers, islands, shop facade, signage, wash/air equipment and forecourt props. Its source pack is 54 models / 8.1 MB total and CC0 1.0 Universal.

The imported station is positioned to the **left side of the road**, with a separate access driveway connecting the forecourt to the route. The road builder no longer creates continuous roadside metal guardrails or drainage strips; it uses open paved shoulders, edge markings and natural grass/gravel verges. The railway rails are perpendicular to the road and the locomotive is animated across the crossing from one side to the other.

Use:

```powershell
git pull origin upgrade/beamng-style-v1
python run.py survival-build
python run.py survival-preview
```

The station download is automatic on `survival-build`; no manual browser download is required. Existing crash and color-pool scene files remain separate and are not overwritten.


## Survival cinematic quality pass

The latest survival-scene update adds:
- six marked parking bays at the roadside petrol station, with all six vehicles staged there and departing one by one onto the main road;\n- seven timeline camera cuts covering the station departure, slalom/rough road, jump/bridge, railway crossing and finish;
- roadside warning boards, slalom cones, reflective impact barrels, bridge edge reflectors, luminous rail signals and a chequered finish marking;
- restrained keyframed body reactions at the speed breaker, rough section, jump and landing to make the challenge easier to read on camera;
- detached Blender GUI launching with a process ID printed by the runner;
- a Blender-compatible 1920 × 1080 PNG frame sequence at 30 FPS; `survival-render` automatically encodes an H.264 MP4 if the FFmpeg executable is installed, otherwise it keeps the PNG frames.

Run the updated pipeline in PowerShell:

```powershell
git pull origin upgrade/beamng-style-v1
python run.py validate
python run.py survival-build
python run.py survival-preview
python run.py survival-open
```

After checking the preview, render the animation with:

```powershell
python run.py survival-render
```

When FFmpeg is installed, the final video is written to `output/vehicle_survival_challenge.mp4`; without it, Blender still produces `output/vehicle_survival_challenge_####.png` frames. The scene remains a cinematic prototype: obstacle-response motion is keyframed and the rigid-body world does not turn imported vehicles into a BeamNG-style soft-body / suspension simulation. The existing crash and color-pool scenes are preserved.

## BeamNG-style bright environment (survival scene)
`python run.py survival-look` (ya `survival-build`, jo ise automatically chalata hai) -
`scripts/09_beamng_look.py` bright sky/sun, light-grey asphalt, yellow centre dashes, saturated grass,
procedural trees (scanned black-alpha trees ki jagah) aur road ke dono taraf houses/towers lagata hai.
Tweaks: `CONFIG` dict (file ke top par) - `tree_count`, `building_count`, `sky_strength`, `sun_energy`, `exposure`.
Vehicles, animation, cameras aur physics unchanged. Idempotent: dobara chalane par purana "BeamNG_Look" collection replace hota hai.
