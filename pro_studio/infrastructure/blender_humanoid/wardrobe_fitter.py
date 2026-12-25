"""Modular wardrobe & hair fitter using Surface Deform + Data Transfer (POLYINTERP_NEAREST)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import bpy
from mathutils.bvhtree import BVHTree

from pro_studio.infrastructure.blender_humanoid.cloth_tagging import (
    CLOTH_PIN_GROUP,
    tag_loose_cloth,
)
from pro_studio.infrastructure.blender_humanoid.color_mask_baker import apply_garment_material


def _load_manifest(pack_dir: Path) -> dict[str, Any]:
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"Wardrobe manifest not found: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _import_obj_mesh(mesh_path: Path, name: str) -> bpy.types.Object:
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(
        filepath=str(mesh_path),
        forward_axis="Y",
        up_axis="Z",
    )
    created = [obj for obj in bpy.data.objects if obj not in before and obj.type == "MESH"]
    if not created:
        raise RuntimeError(f"Importing wardrobe mesh '{mesh_path}' produced no mesh objects.")
    mesh_obj = created[0]
    for extra in created[1:]:
        bpy.data.objects.remove(extra, do_unlink=True)
    mesh_obj.name = name
    mesh_obj.data.name = f"{name}Mesh"
    for poly in mesh_obj.data.polygons:
        poly.use_smooth = True
    return mesh_obj


def _fit_mesh_with_surface_deform(
    garment_obj: bpy.types.Object,
    deform_cage: bpy.types.Object,
) -> list[str]:
    """Bind garment to neutral deform cage via Surface Deform, deform to target morphology, and apply."""
    warnings: list[str] = []
    sk = deform_cage.data.shape_keys
    if sk is None or "TargetMorph" not in sk.key_blocks:
        raise RuntimeError("Deform cage is missing required 'TargetMorph' shape key.")

    # Ensure cage is at neutral (0.0) when binding.
    sk.key_blocks["TargetMorph"].value = 0.0
    bpy.context.view_layer.update()

    sd = garment_obj.modifiers.new(name="SurfaceDeform", type="SURFACE_DEFORM")
    sd.target = deform_cage
    sd.falloff = 4.0

    bpy.ops.object.select_all(action="DESELECT")
    garment_obj.select_set(True)
    bpy.context.view_layer.objects.active = garment_obj
    bpy.ops.object.surfacedeform_bind(modifier=sd.name)

    if not sd.is_bound:
        warnings.append(
            f"Surface Deform failed to bind '{garment_obj.name}' cleanly; keeping neutral fit."
        )
        garment_obj.modifiers.remove(sd)
        return warnings

    # Activate target morphology (1.0) and apply Surface Deform cleanly.
    sk.key_blocks["TargetMorph"].value = 1.0
    bpy.context.view_layer.update()
    bpy.ops.object.modifier_apply(modifier=sd.name)

    # Anti-clipping guard against the evaluated target body surface (zero intersections in A-Pose).
    deps = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(deform_cage, deps)
    min_clearance_m = 0.0025
    mesh = garment_obj.data
    for _pass in range(2):
        for vert in mesh.vertices:
            loc, norm, _idx, _dist = bvh.find_nearest(vert.co)
            if loc is None or norm is None:
                continue
            signed = (vert.co - loc).dot(norm)
            if signed < min_clearance_m:
                vert.co = loc + norm * min_clearance_m
                if vert.co.z < 0.0:
                    vert.co.z = 0.0
    mesh.update()

    # Restore neutral state for the next piece in the pack.
    sk.key_blocks["TargetMorph"].value = 0.0
    bpy.context.view_layer.update()
    return warnings


def load_and_fit_wardrobe(
    deform_cage: bpy.types.Object | None,
    *,
    outfit_preset: str,
    hair_preset: str,
    team_colors: dict[str, Any],
    wardrobe_root: Path,
    work_dir: Path,
) -> tuple[list[bpy.types.Object], list[str], list[str], list[str]]:
    """Load requested outfit and hair packs, fit via Surface Deform, tag loose cloth, and apply materials.

    Returns ``(extra_meshes, piece_ids, cloth_pin_mesh_names, warnings)``.
    """
    pack_dirs: list[Path] = []
    if outfit_preset and outfit_preset != "none":
        pack_dirs.append(wardrobe_root / outfit_preset)
    if hair_preset and hair_preset != "none":
        pack_dirs.append(wardrobe_root / "hair" / hair_preset)

    if not pack_dirs:
        return [], [], [], []
    if deform_cage is None:
        raise RuntimeError("Deform cage is required to fit modular wardrobe or hair packs.")

    extra_meshes: list[bpy.types.Object] = []
    piece_ids: list[str] = []
    cloth_pin_meshes: list[str] = []
    warnings: list[str] = []

    for pack_dir in pack_dirs:
        manifest = _load_manifest(pack_dir)
        for entry in manifest.get("pieces", []):
            piece_id = str(entry["id"])
            mesh_path = (pack_dir / entry["mesh"]).resolve()
            albedo_path = (pack_dir / entry["albedo_neutral"]).resolve()
            mask_path = (pack_dir / entry["color_mask"]).resolve()
            roughness = float(entry.get("roughness", 0.60))
            loose_cloth = bool(entry.get("loose_cloth", False))
            top_ratio = float(entry.get("cloth_pin_top_ratio", 0.16))

            obj_name = f"Wardrobe_{piece_id}"
            garment_obj = _import_obj_mesh(mesh_path, obj_name)
            warnings.extend(_fit_mesh_with_surface_deform(garment_obj, deform_cage))

            if loose_cloth:
                warnings.extend(tag_loose_cloth(garment_obj, top_ratio=top_ratio))
                cloth_pin_meshes.append(garment_obj.name)

            apply_garment_material(
                garment_obj,
                piece_id=piece_id,
                albedo_neutral_path=albedo_path,
                color_mask_path=mask_path,
                team_colors=team_colors,
                roughness=roughness,
                work_dir=work_dir,
            )

            extra_meshes.append(garment_obj)
            piece_ids.append(piece_id)

    # Remove the temporary Surface Deform cage once all pieces are fitted.
    bpy.data.objects.remove(deform_cage, do_unlink=True)
    return extra_meshes, piece_ids, cloth_pin_meshes, warnings


def transfer_rig_weights_to_wardrobe(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    armature: bpy.types.Object | None,
) -> list[str]:
    """Transfer skeletal Vertex Groups from clean body mesh using Data Transfer (POLYINTERP_NEAREST)."""
    warnings: list[str] = []
    if armature is None or not extra_meshes:
        return warnings

    deform_bone_names = {bone.name for bone in armature.data.bones if bone.use_deform}
    preserved_non_bone = {CLOTH_PIN_GROUP}

    for mesh_obj in extra_meshes:
        # Preserve cloth_pin weights before Data Transfer so REPLACE only updates transferred groups.
        saved_cloth_pin: list[tuple[int, float]] = []
        existing_pin = mesh_obj.vertex_groups.get(CLOTH_PIN_GROUP)
        if existing_pin is not None:
            pin_idx = existing_pin.index
            for vert in mesh_obj.data.vertices:
                for grp in vert.groups:
                    if grp.group == pin_idx and grp.weight > 0.0:
                        saved_cloth_pin.append((vert.index, float(grp.weight)))

        dt = mesh_obj.modifiers.new(name="TransferWeights", type="DATA_TRANSFER")
        dt.object = basemesh
        dt.use_vert_data = True
        dt.data_types_verts = {"VGROUP_WEIGHTS"}
        dt.vert_mapping = "POLYINTERP_NEAREST"
        dt.layers_vgroup_select_src = "ALL"
        dt.layers_vgroup_select_dst = "NAME"
        dt.mix_mode = "REPLACE"

        bpy.ops.object.select_all(action="DESELECT")
        mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh_obj
        bpy.ops.object.datalayout_transfer(modifier=dt.name)
        bpy.ops.object.modifier_apply(modifier=dt.name)

        # Prune copied helper vertex groups while strictly preserving deform bones + cloth_pin.
        for vg in list(mesh_obj.vertex_groups):
            if vg.name not in deform_bone_names and vg.name not in preserved_non_bone:
                mesh_obj.vertex_groups.remove(vg)

        # Restore cloth_pin deterministically if it existed on this loose cloth garment.
        if saved_cloth_pin:
            pin_vg = mesh_obj.vertex_groups.get(CLOTH_PIN_GROUP)
            if pin_vg is None:
                pin_vg = mesh_obj.vertex_groups.new(name=CLOTH_PIN_GROUP)
            for v_idx, weight in saved_cloth_pin:
                pin_vg.add([v_idx], weight, "REPLACE")

        # Parent mesh to armature and bind via Armature modifier.
        mesh_obj.parent = armature
        mesh_obj.parent_type = "OBJECT"
        mesh_obj.matrix_parent_inverse = armature.matrix_world.inverted()

        arm_mod = next((m for m in mesh_obj.modifiers if m.type == "ARMATURE"), None)
        if arm_mod is None:
            arm_mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
        arm_mod.object = armature

        assigned_deform = sum(1 for vg in mesh_obj.vertex_groups if vg.name in deform_bone_names)
        if assigned_deform == 0:
            warnings.append(
                f"Wardrobe mesh '{mesh_obj.name}' received zero deform bone vertex groups from Data Transfer."
            )

    return warnings


__all__ = ["load_and_fit_wardrobe", "transfer_rig_weights_to_wardrobe"]
