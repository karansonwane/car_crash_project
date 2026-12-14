"""
Non-destructive vehicle asset audit.

Run from the project root:
    python run.py vehicle-audit

Imports each unique vehicle candidate into a temporary Blender scene, records
mesh/material/part information, then removes the temporary imported objects.
It does not modify source assets or existing .blend files.
"""
import hashlib
import json
import re
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parent.parent
CARS_DIR = ROOT / "cars"
OUTPUT_DIR = ROOT / "output"
REPORT_PATH = OUTPUT_DIR / "vehicle_asset_audit.json"
SUPPORTED = {".glb", ".gltf", ".fbx", ".obj", ".blend"}
NON_VEHICLE_TOKENS = ("football", "railway-track")
WHEEL_TOKENS = ("wheel", "tire", "tyre", "rim")


def log(*args):
    print("[vehicle-audit]", *args, flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def classify(path):
    name = path.stem.lower()
    if any(token in name for token in NON_VEHICLE_TOKENS):
        return "support_asset"
    if any(token in name for token in ("locomotive", "train")):
        return "rail_vehicle"
    return "road_vehicle"


def import_asset(path):
    before = set(bpy.data.objects)
    suffix = path.suffix.lower()
    if suffix in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif suffix == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    elif suffix == ".blend":
        with bpy.data.libraries.load(str(path), link=False) as (source, target):
            target.objects = list(source.objects)
        for obj in target.objects:
            if obj is not None:
                bpy.context.scene.collection.objects.link(obj)
    else:
        raise RuntimeError("Unsupported asset extension: " + suffix)

    return [obj for obj in bpy.data.objects if obj not in before]


def inspect_asset(path):
    imported = []
    try:
        imported = import_asset(path)
        meshes = [obj for obj in imported if obj.type == "MESH"]
        if not meshes:
            raise RuntimeError("No mesh objects were imported")

        bpy.context.view_layer.update()
        points = [
            obj.matrix_world @ Vector(corner)
            for obj in meshes
            for corner in obj.bound_box
        ]
        minimum = [min(point[i] for point in points) for i in range(3)]
        maximum = [max(point[i] for point in points) for i in range(3)]
        dimensions = [round(maximum[i] - minimum[i], 5) for i in range(3)]

        part_names = [obj.name for obj in meshes]
        material_names = sorted({
            slot.material.name
            for obj in meshes
            for slot in obj.material_slots
            if slot.material
        })
        wheel_parts = [
            name for name in part_names
            if any(token in name.lower() for token in WHEEL_TOKENS)
            and "steering" not in name.lower()
        ]

        return {
            "status": "inspected",
            "mesh_count": len(meshes),
            "part_names": part_names,
            "wheel_candidate_parts": wheel_parts,
            "material_count": len(material_names),
            "material_names": material_names,
            "dimensions_xyz_maybe": dimensions,
            "has_separate_wheel_meshes": len(wheel_parts) >= 2,
            "has_multiple_mesh_parts": len(meshes) > 1,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    finally:
        for obj in imported:
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)


def main():
    if not CARS_DIR.is_dir():
        raise FileNotFoundError("Vehicle assets folder not found: " + str(CARS_DIR))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        path for path in CARS_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED
    )

    seen_hashes = {}
    report = {
        "project": "car_crash_project",
        "purpose": "Read-only inspection of vehicle assets; no source assets modified.",
        "cars_directory": str(CARS_DIR),
        "asset_count": len(files),
        "assets": [],
    }

    for path in files:
        category = classify(path)
        digest = sha256(path)
        record = {
            "file": str(path.relative_to(ROOT)).replace("\\", "/"),
            "category": category,
            "size_bytes": path.stat().st_size,
            "sha256": digest,
        }

        if category == "support_asset":
            record["status"] = "excluded_non_vehicle_support_asset"
        elif digest in seen_hashes:
            record["status"] = "duplicate_binary"
            record["duplicate_of"] = seen_hashes[digest]
        else:
            seen_hashes[digest] = record["file"]
            log("Inspecting:", record["file"])
            record.update(inspect_asset(path))

        report["assets"].append(record)

    report["summary"] = {
        "road_vehicles": sum(
            1 for item in report["assets"]
            if item["category"] == "road_vehicle" and item["status"] == "inspected"
        ),
        "rail_vehicles": sum(
            1 for item in report["assets"]
            if item["category"] == "rail_vehicle" and item["status"] == "inspected"
        ),
        "duplicate_binaries": sum(
            1 for item in report["assets"] if item["status"] == "duplicate_binary"
        ),
        "inspection_errors": sum(
            1 for item in report["assets"] if item["status"] == "error"
        ),
    }

    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    log("Summary:", report["summary"])
    log("Report saved:", REPORT_PATH)


if __name__ == "__main__":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    main()
