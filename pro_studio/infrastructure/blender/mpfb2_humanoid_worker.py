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
MAX_BONE_INFLUENCES = 4

# Node types that Blender's glTF exporter cannot serialize faithfully without baking.
_GLTF_SAFE_SHADER_NODES = frozenset(
    {
        "BSDF_PRINCIPLED",
        "OUTPUT_MATERIAL",
        "TEX_IMAGE",
        "NORMAL_MAP",
        "MAPPING",
        "TEX_COORD",
        "UVMAP",
        "VALUE",
        "RGB",
        "SEPARATE_COLOR",
        "COMBINE_COLOR",
        "MATH",
        "REROUTE",
        "FRAME",
    }
)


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


def _cleanup_custom_bone_shapes(armature: bpy.types.Object | None, kept_objects: set[bpy.types.Object]) -> None:
    """Clear pose-bone custom shapes and remove unused widget objects."""
    if armature is None or armature.pose is None:
        return
    widget_objects: set[bpy.types.Object] = set()
    for pbone in armature.pose.bones:
        if pbone.custom_shape is not None:
            widget_objects.add(pbone.custom_shape)
            pbone.custom_shape = None
    for widget in widget_objects:
        if widget not in kept_objects:
            try:
                bpy.data.objects.remove(widget, do_unlink=True)
            except RuntimeError:
                pass


def _purge_orphan_collections_and_data(kept_objects: set[bpy.types.Object]) -> None:
    """Remove unused objects/empty collections and purge orphan datablocks before export."""
    for obj in list(bpy.data.objects):
        if obj not in kept_objects:
            bpy.data.objects.remove(obj, do_unlink=True)

    # Remove empty non-master collections bottom-up.
    removed = True
    while removed:
        removed = False
        for coll in list(bpy.data.collections):
            if len(coll.objects) == 0 and len(coll.children) == 0:
                bpy.data.collections.remove(coll)
                removed = True

    if hasattr(bpy.data, "orphans_purge"):
        bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)


def _normalize_rigged_objects_to_height(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    armature: bpy.types.Object | None,
    target_height_m: float,
) -> float:
    """Scale body (+ rig & Phase 2 meshes) uniformly to target_height_m, feet at Z = 0, identity transforms."""
    all_meshes = [basemesh, *extra_meshes]
    bmin, bmax = _evaluated_world_bounds(basemesh)
    current_height = max(bmax[2] - bmin[2], 1e-6)
    factor = float(target_height_m) / current_height
    cx = 0.5 * (bmin[0] + bmax[0])
    cy = 0.5 * (bmin[1] + bmax[1])
    min_z = bmin[2]

    bpy.ops.object.select_all(action="DESELECT")
    if armature is not None:
        armature.scale = (
            armature.scale.x * factor,
            armature.scale.y * factor,
            armature.scale.z * factor,
        )
        armature.location = (
            (armature.location.x - cx) * factor,
            (armature.location.y - cy) * factor,
            (armature.location.z - min_z) * factor,
        )
        bpy.context.view_layer.update()
        armature.select_set(True)
        for mesh_obj in all_meshes:
            mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    else:
        for mesh_obj in all_meshes:
            for vert in mesh_obj.data.vertices:
                vert.co.x = (vert.co.x - cx) * factor
                vert.co.y = (vert.co.y - cy) * factor
                vert.co.z = (vert.co.z - min_z) * factor
            mesh_obj.data.update()
            mesh_obj.location = (0.0, 0.0, 0.0)
            mesh_obj.rotation_euler = (0.0, 0.0, 0.0)
            mesh_obj.scale = (1.0, 1.0, 1.0)
        bpy.context.view_layer.update()

    # Second grounding pass eliminates any sub-millimeter residual offset.
    bmin, bmax = _evaluated_world_bounds(basemesh)
    dz = -bmin[2]
    if abs(dz) > 1e-6:
        bpy.ops.object.select_all(action="DESELECT")
        root = armature if armature is not None else basemesh
        root.location.z += dz
        bpy.context.view_layer.update()
        root.select_set(True)
        if armature is not None:
            for mesh_obj in all_meshes:
                mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = root
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        bmin, bmax = _evaluated_world_bounds(basemesh)

    return float(bmax[2] - bmin[2])


def _enforce_game_ready_weights(
    mesh_objs: list[bpy.types.Object],
    armature: bpy.types.Object | None,
) -> list[str]:
    """Clamp bone influences to MAX_BONE_INFLUENCES (4) and normalize deform-bone weights."""
    warnings: list[str] = []
    if armature is None:
        return warnings

    deform_bone_names = {bone.name for bone in armature.data.bones if bone.use_deform}
    if not deform_bone_names:
        warnings.append("Armature has zero deform bones (use_deform=True).")
        return warnings

    for obj in mesh_objs:
        has_armature_mod = any(
            mod.type == "ARMATURE" and mod.object == armature for mod in obj.modifiers
        )
        if not has_armature_mod or not obj.vertex_groups:
            continue

        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        if obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        bpy.ops.object.vertex_group_limit_total(
            group_select_mode="BONE_DEFORM",
            limit=MAX_BONE_INFLUENCES,
        )
        bpy.ops.object.vertex_group_normalize_all(
            group_select_mode="BONE_DEFORM",
            lock_active=False,
        )

        # Verify post-normalization invariants on deform bone groups only.
        deform_indices = {
            vg.index for vg in obj.vertex_groups if vg.name in deform_bone_names
        }
        over_limit = 0
        unnormalized = 0
        for vert in obj.data.vertices:
            weights = [g.weight for g in vert.groups if g.group in deform_indices and g.weight > 1e-6]
            if not weights:
                continue
            if len(weights) > MAX_BONE_INFLUENCES:
                over_limit += 1
            if abs(sum(weights) - 1.0) > 0.02:
                unnormalized += 1
        if over_limit:
            warnings.append(
                f"Mesh '{obj.name}' still has {over_limit} vertices with >{MAX_BONE_INFLUENCES} deform bone influences."
            )
        if unnormalized:
            warnings.append(
                f"Mesh '{obj.name}' has {unnormalized} vertices whose deform bone weights do not sum to 1.0."
            )
    return warnings


def _validate_gltf_materials(mesh_objs: list[bpy.types.Object]) -> list[str]:
    """Check assigned materials use glTF-exportable Principled BSDF graphs (no unbaked complex trees)."""
    warnings: list[str] = []
    seen_materials: set[str] = set()
    for obj in mesh_objs:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen_materials:
                continue
            seen_materials.add(mat.name)
            if not mat.use_nodes or mat.node_tree is None:
                warnings.append(
                    f"Material '{mat.name}' does not use shader nodes; glTF export may appear flat/gray."
                )
                continue

            nodes = mat.node_tree.nodes
            outputs = [n for n in nodes if n.type == "OUTPUT_MATERIAL"]
            active_output = next((n for n in outputs if getattr(n, "is_active_output", False)), None)
            output_node = active_output or (outputs[0] if outputs else None)
            if output_node is None or not output_node.inputs["Surface"].is_linked:
                warnings.append(
                    f"Material '{mat.name}' has no connected Material Output Surface; glTF export may lose material."
                )
                continue

            surface_node = output_node.inputs["Surface"].links[0].from_node
            if surface_node.type != "BSDF_PRINCIPLED":
                warnings.append(
                    f"Material '{mat.name}' uses '{surface_node.type}' instead of Principled BSDF; bake before glTF export."
                )
                continue

            # Walk upstream from Principled BSDF to catch unbaked Enhanced Skin / procedural graphs.
            visited: set[Any] = {output_node, surface_node}
            stack: list[Any] = [surface_node]
            unsupported: set[str] = set()
            while stack:
                current = stack.pop()
                for sock in current.inputs:
                    for link in sock.links:
                        upstream = link.from_node
                        if upstream in visited:
                            continue
                        visited.add(upstream)
                        if upstream.type not in _GLTF_SAFE_SHADER_NODES:
                            unsupported.add(upstream.type)
                        stack.append(upstream)
            if unsupported:
                node_list = ", ".join(sorted(unsupported))
                warnings.append(
                    f"Material '{mat.name}' contains non-glTF shader nodes ({node_list}); bake to textures before Godot export."
                )
    return warnings


def _mesh_counts(mesh_objs: list[bpy.types.Object]) -> tuple[int, int]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    total_verts = 0
    total_tris = 0
    for obj in mesh_objs:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            total_verts += len(mesh.vertices)
            total_tris += sum(max(0, len(poly.vertices) - 2) for poly in mesh.polygons)
        finally:
            evaluated.to_mesh_clear()
    return int(total_verts), int(total_tris)


def _select_for_export(mesh_objs: list[bpy.types.Object], armature: bpy.types.Object | None) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objs:
        obj.select_set(True)
    if armature is not None:
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
    else:
        bpy.context.view_layer.objects.active = mesh_objs[0]


def _export_glb(
    out_path: Path,
    mesh_objs: list[bpy.types.Object],
    armature: bpy.types.Object | None,
) -> None:
    _select_for_export(mesh_objs, armature)
    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=False,
        export_skins=armature is not None,
        export_def_bones=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
    )


def _export_fbx(
    out_path: Path,
    mesh_objs: list[bpy.types.Object],
    armature: bpy.types.Object | None,
) -> None:
    _select_for_export(mesh_objs, armature)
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


def _stage_build_morphology(
    config: dict[str, Any],
    human_service: Any,
    target_service: Any,
) -> bpy.types.Object:
    """Stage 1: Build parametric basemesh with helpers and shape keys kept active."""
    macro_input = config.get("macro") or {}
    macro_dict = target_service.get_default_macro_info_dict()
    for key in ("gender", "age", "muscle", "weight", "proportions"):
        if key in macro_input:
            macro_dict[key] = float(macro_input[key])

    _clear_scene()
    basemesh = human_service.create_human(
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
    return basemesh


def _stage_attach_phase2_assets(
    basemesh: bpy.types.Object,
    config: dict[str, Any],
) -> list[bpy.types.Object]:
    """Stage 2 (Phase 2 hook): Attach skin, eyes, hair, and clothing while helpers are active.

    Phase 1 returns an empty list so geometry remains body-only without breaking contracts.
    """
    _ = basemesh, config
    return []


def _stage_attach_rig_and_transfer_weights(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    rig_type: str,
    human_service: Any,
) -> bpy.types.Object | None:
    """Stage 3: Attach MPFB2 built-in rig and (in Phase 2) transfer weights to extra meshes."""
    if rig_type == "none":
        return None
    armature = human_service.add_builtin_rig(basemesh, rig_type, import_weights=True)
    if armature is None:
        raise RuntimeError(f"MPFB2 failed to add built-in rig '{rig_type}'.")
    armature.name = "HumanoidRig"
    armature.data.name = "HumanoidRigData"
    # Phase 2 hook: transfer weights (Data Transfer + Armature modifier) from basemesh to extra_meshes.
    _ = extra_meshes
    return armature


def _stage_bake_and_cleanup_helpers(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    armature: bpy.types.Object | None,
) -> None:
    """Stage 4: Bake shape keys, apply Hide helpers modifier, clear custom shapes and orphans."""
    all_meshes = [basemesh, *extra_meshes]
    for mesh_obj in all_meshes:
        _bake_shape_keys(mesh_obj)
    _apply_hide_helpers_modifier(basemesh)

    kept_objects: set[bpy.types.Object] = set(all_meshes)
    if armature is not None:
        kept_objects.add(armature)
    _cleanup_custom_bone_shapes(armature, kept_objects)
    _purge_orphan_collections_and_data(kept_objects)
    bpy.context.view_layer.update()


def _stage_normalize_weights_transforms_and_export(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    armature: bpy.types.Object | None,
    *,
    target_height_m: float,
    rig_type: str,
    export_fbx: bool,
    out_dir: Path,
    metrics_path: Path,
) -> None:
    """Stage 5: Normalize height/Z=0 with applied transforms, clamp weights, check materials, export."""
    all_meshes = [basemesh, *extra_meshes]
    final_height_m = _normalize_rigged_objects_to_height(
        basemesh, extra_meshes, armature, target_height_m
    )

    warnings: list[str] = []
    warnings.extend(_enforce_game_ready_weights(all_meshes, armature))
    warnings.extend(_validate_gltf_materials(all_meshes))

    verts, tris = _mesh_counts(all_meshes)
    bones = (
        sum(1 for bone in armature.data.bones if bone.use_deform)
        if armature is not None
        else 0
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "humanoid.glb"
    _export_glb(glb_path, all_meshes, armature)
    if not glb_path.is_file() or glb_path.stat().st_size == 0:
        raise RuntimeError("humanoid.glb export failed or produced an empty file.")

    exported_files = ["humanoid.glb"]
    if export_fbx:
        fbx_path = out_dir / "humanoid.fbx"
        _export_fbx(fbx_path, all_meshes, armature)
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
        "warnings": warnings,
    }
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def _run(config: dict[str, Any], out_dir: Path, metrics_path: Path) -> None:
    _ensure_mpfb2_enabled()

    from bl_ext.blender_org.mpfb.services.humanservice import HumanService
    from bl_ext.blender_org.mpfb.services.targetservice import TargetService

    target_height_m = float(config["height_m"])
    rig_type = str(config.get("rig_type", "none")).strip().lower()
    export_fbx = bool(config.get("export_fbx", False))

    # 1. Morphology (helpers & shape keys remain active)
    basemesh = _stage_build_morphology(config, HumanService, TargetService)
    # 2. Phase 2 hook: skin, eyes, hair, and clothing while helpers are active
    extra_meshes = _stage_attach_phase2_assets(basemesh, config)
    # 3. Rig & weight transfer hook
    armature = _stage_attach_rig_and_transfer_weights(
        basemesh, extra_meshes, rig_type, HumanService
    )
    # 4. Bake shape keys & clean up helpers / custom shapes / orphans
    _stage_bake_and_cleanup_helpers(basemesh, extra_meshes, armature)
    # 5. Normalize transforms & weights, check glTF materials, and export
    _stage_normalize_weights_transforms_and_export(
        basemesh,
        extra_meshes,
        armature,
        target_height_m=target_height_m,
        rig_type=rig_type,
        export_fbx=export_fbx,
        out_dir=out_dir,
        metrics_path=metrics_path,
    )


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
