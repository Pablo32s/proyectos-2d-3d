#!/usr/bin/env python3
"""Headless Blender 5.2 worker for B2 Phase 1 modular humanoids using MPFB2.

Runs strictly inside Blender's Python runtime without ``--factory-startup`` so the
installed ``bl_ext.blender_org.mpfb`` extension is discovered and loaded cleanly.

Standalone by design: imports only stdlib, ``addon_utils``, ``bpy``, and MPFB2.
Exit codes:
  0  Success (exports + metrics JSON written).
  1  Generation / normalization / export error.
  2  MPFB2 extension is unavailable or could not be enabled.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import addon_utils
import bpy

MPFB_ADDON_ID = "bl_ext.blender_org.mpfb"
EXIT_MPFB_UNAVAILABLE = 2


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a parametric humanoid with MPFB2.")
    parser.add_argument("--config", required=True, help="Path to input JSON configuration.")
    parser.add_argument("--out-dir", required=True, help="Output directory for exported files.")
    parser.add_argument("--metrics", required=True, help="Path to output metrics JSON.")
    raw = argv[argv.index("--") + 1 :] if "--" in argv else argv
    return parser.parse_args(raw)


def _ensure_mpfb2_enabled() -> None:
    try:
        _loaded, enabled = addon_utils.check(MPFB_ADDON_ID)
        if not enabled:
            result = addon_utils.enable(MPFB_ADDON_ID, default_set=False, persistent=False)
            if result is None:
                raise RuntimeError(f"addon_utils.enable('{MPFB_ADDON_ID}') returned None.")
    except Exception as exc:
        print(f"MPFB2 extension '{MPFB_ADDON_ID}' is unavailable: {exc}", file=sys.stderr)
        raise SystemExit(EXIT_MPFB_UNAVAILABLE) from exc


def _clear_scene() -> None:
    bpy.ops.wm.read_homefile(use_empty=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def _evaluated_world_bounds(obj: bpy.types.Object) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        if not mesh.vertices:
            raise RuntimeError("Humanoid mesh contains zero visible vertices.")
        world = obj.matrix_world
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for vert in mesh.vertices:
            co = world @ vert.co
            xs.append(co.x)
            ys.append(co.y)
            zs.append(co.z)
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
    finally:
        evaluated.to_mesh_clear()


def _bake_shape_keys(obj: bpy.types.Object) -> None:
    if obj.data.shape_keys is None:
        return
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.shape_key_remove(all=True, apply_mix=True)


def _normalize_basemesh_to_height(basemesh: bpy.types.Object, target_height_m: float) -> None:
    """Scale basemesh uniformly to target_height_m and place visible body feet at Z = 0."""
    bmin, bmax = _evaluated_world_bounds(basemesh)
    current_height = max(bmax[2] - bmin[2], 1e-6)
    factor = float(target_height_m) / current_height
    cx = 0.5 * (bmin[0] + bmax[0])
    cy = 0.5 * (bmin[1] + bmax[1])
    min_z = bmin[2]

    for vert in basemesh.data.vertices:
        vert.co.x = (vert.co.x - cx) * factor
        vert.co.y = (vert.co.y - cy) * factor
        vert.co.z = (vert.co.z - min_z) * factor
    basemesh.data.update()
    basemesh.location = (0.0, 0.0, 0.0)
    basemesh.rotation_euler = (0.0, 0.0, 0.0)
    basemesh.scale = (1.0, 1.0, 1.0)


def _apply_hide_helpers_modifier(basemesh: bpy.types.Object) -> None:
    """Apply the MPFB2 'Hide helpers' MASK modifier while keeping Armature + weights intact."""
    if "Hide helpers" not in basemesh.modifiers:
        return
    bpy.ops.object.select_all(action="DESELECT")
    basemesh.select_set(True)
    bpy.context.view_layer.objects.active = basemesh
    if list(basemesh.modifiers).index(basemesh.modifiers["Hide helpers"]) != 0:
        bpy.ops.object.modifier_move_to_index(modifier="Hide helpers", index=0)
    bpy.ops.object.modifier_apply(modifier="Hide helpers")


def _ground_final_objects(
    basemesh: bpy.types.Object,
    armature: bpy.types.Object | None,
) -> float:
    bmin, bmax = _evaluated_world_bounds(basemesh)
    dz = -bmin[2]
    if abs(dz) > 1e-6:
        root = armature if armature is not None else basemesh
        root.location.z += dz
        bpy.context.view_layer.update()
        bmin, bmax = _evaluated_world_bounds(basemesh)
    return float(bmax[2] - bmin[2])


def _mesh_counts(basemesh: bpy.types.Object) -> tuple[int, int]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = basemesh.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        verts = len(mesh.vertices)
        tris = sum(max(0, len(poly.vertices) - 2) for poly in mesh.polygons)
        return int(verts), int(tris)
    finally:
        evaluated.to_mesh_clear()


def _select_for_export(basemesh: bpy.types.Object, armature: bpy.types.Object | None) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    basemesh.select_set(True)
    if armature is not None:
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
    else:
        bpy.context.view_layer.objects.active = basemesh


def _export_glb(out_path: Path, basemesh: bpy.types.Object, armature: bpy.types.Object | None) -> None:
    _select_for_export(basemesh, armature)
    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=False,
        export_skins=armature is not None,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
    )


def _export_fbx(out_path: Path, basemesh: bpy.types.Object, armature: bpy.types.Object | None) -> None:
    _select_for_export(basemesh, armature)
    object_types = {"ARMATURE", "MESH"} if armature is not None else {"MESH"}
    bpy.ops.export_scene.fbx(
        filepath=str(out_path),
        use_selection=True,
        object_types=object_types,
        use_mesh_modifiers=True,
        add_leaf_bones=False,
        path_mode="COPY",
        embed_textures=True,
        axis_forward="-Z",
        axis_up="Y",
        apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_ALL",
    )


def _run(config: dict[str, Any], out_dir: Path, metrics_path: Path) -> None:
    _ensure_mpfb2_enabled()

    from bl_ext.blender_org.mpfb.services.humanservice import HumanService
    from bl_ext.blender_org.mpfb.services.targetservice import TargetService

    macro_input = config.get("macro") or {}
    target_height_m = float(config["height_m"])
    rig_type = str(config.get("rig_type", "none")).strip().lower()
    export_fbx = bool(config.get("export_fbx", False))

    macro_dict = TargetService.get_default_macro_info_dict()
    for key in ("gender", "age", "muscle", "weight", "proportions"):
        if key in macro_input:
            macro_dict[key] = float(macro_input[key])

    _clear_scene()
    basemesh = HumanService.create_human(
        mask_helpers=True,
        detailed_helpers=True,
        extra_vertex_groups=True,
        feet_on_ground=True,
        scale=0.1,
        macro_detail_dict=macro_dict,
    )
    if basemesh is None:
        raise RuntimeError("MPFB2 HumanService.create_human returned None.")

    basemesh.name = "Humanoid"
    basemesh.data.name = "HumanoidMesh"

    _bake_shape_keys(basemesh)
    _normalize_basemesh_to_height(basemesh, target_height_m)

    armature: bpy.types.Object | None = None
    if rig_type != "none":
        armature = HumanService.add_builtin_rig(basemesh, rig_type, import_weights=True)
        if armature is None:
            raise RuntimeError(f"MPFB2 failed to add built-in rig '{rig_type}'.")
        armature.name = "HumanoidRig"
        armature.data.name = "HumanoidRigData"

    _apply_hide_helpers_modifier(basemesh)
    bpy.context.view_layer.update()
    final_height_m = _ground_final_objects(basemesh, armature)

    verts, tris = _mesh_counts(basemesh)
    bones = len(armature.data.bones) if armature is not None else 0

    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "humanoid.glb"
    _export_glb(glb_path, basemesh, armature)
    if not glb_path.is_file() or glb_path.stat().st_size == 0:
        raise RuntimeError("humanoid.glb export failed or produced an empty file.")

    exported_files = ["humanoid.glb"]
    if export_fbx:
        fbx_path = out_dir / "humanoid.fbx"
        _export_fbx(fbx_path, basemesh, armature)
        if not fbx_path.is_file() or fbx_path.stat().st_size == 0:
            raise RuntimeError("humanoid.fbx export failed or produced an empty file.")
        exported_files.append("humanoid.fbx")

    metrics = {
        "verts": verts,
        "tris": tris,
        "bones": bones,
        "height_m": round(final_height_m, 4),
        "rig_type": rig_type,
        "files": exported_files,
    }
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def main() -> int:
    args = _parse_args(sys.argv)
    config_path = Path(args.config).resolve()
    out_dir = Path(args.out_dir).resolve()
    metrics_path = Path(args.metrics).resolve()
    if not config_path.is_file():
        print(f"Config file not found: {config_path}", file=sys.stderr)
        return 1
    config = json.loads(config_path.read_text(encoding="utf-8"))
    _run(config, out_dir, metrics_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
