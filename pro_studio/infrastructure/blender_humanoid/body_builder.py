"""MPFB2 body builder and neutral-to-target Surface Deform cage (Blender 5.2)."""

from __future__ import annotations

from typing import Any

import bpy


def clear_scene() -> None:
    """Reset the active Blender scene to an empty workspace."""
    bpy.ops.wm.read_homefile(use_empty=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def _make_clean_body_copy(source_obj: bpy.types.Object, name: str) -> bpy.types.Object:
    """Duplicate an MPFB2 basemesh, bake shape keys, and apply Hide helpers for clean body geometry."""
    copy_obj = source_obj.copy()
    copy_obj.data = source_obj.data.copy()
    copy_obj.name = name
    bpy.context.collection.objects.link(copy_obj)

    bpy.ops.object.select_all(action="DESELECT")
    copy_obj.select_set(True)
    bpy.context.view_layer.objects.active = copy_obj
    if copy_obj.data.shape_keys is not None:
        bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
    if "Hide helpers" in copy_obj.modifiers:
        if list(copy_obj.modifiers).index(copy_obj.modifiers["Hide helpers"]) != 0:
            bpy.ops.object.modifier_move_to_index(modifier="Hide helpers", index=0)
        bpy.ops.object.modifier_apply(modifier="Hide helpers")
    return copy_obj


def build_body_and_deform_cage(
    config: dict[str, Any],
    human_service: Any,
    target_service: Any,
    *,
    need_deform_cage: bool,
) -> tuple[bpy.types.Object, bpy.types.Object | None]:
    """Instantiate the MPFB2 target basemesh and (when clothing/hair is requested) a Surface Deform cage.

    The cage starts at neutral MPFB2 macro morphology (matching authored wardrobe .obj assets)
    and stores the target character morphology in Shape Key ``TargetMorph`` (value=0.0 initially).
    """
    macro_input = config.get("macro") or {}
    neutral_macro = target_service.get_default_macro_info_dict()
    target_macro = dict(neutral_macro)
    for key in ("gender", "age", "muscle", "weight", "proportions"):
        if key in macro_input:
            target_macro[key] = float(macro_input[key])

    clear_scene()

    deform_cage: bpy.types.Object | None = None
    if need_deform_cage:
        neutral_basemesh = human_service.create_human(
            mask_helpers=True,
            detailed_helpers=True,
            extra_vertex_groups=True,
            feet_on_ground=True,
            scale=0.1,
            macro_detail_dict=neutral_macro,
        )
        if neutral_basemesh is None:
            raise RuntimeError("MPFB2 HumanService.create_human returned None for neutral cage.")
        deform_cage = _make_clean_body_copy(neutral_basemesh, "WardrobeDeformCage")
        bpy.data.objects.remove(neutral_basemesh, do_unlink=True)

    basemesh = human_service.create_human(
        mask_helpers=True,
        detailed_helpers=True,
        extra_vertex_groups=True,
        feet_on_ground=True,
        scale=0.1,
        macro_detail_dict=target_macro,
    )
    if basemesh is None:
        raise RuntimeError("MPFB2 HumanService.create_human returned None.")

    basemesh.name = "Humanoid"
    basemesh.data.name = "HumanoidMesh"

    if deform_cage is not None:
        target_cage = _make_clean_body_copy(basemesh, "WardrobeDeformTargetTmp")
        if len(target_cage.data.vertices) != len(deform_cage.data.vertices):
            bpy.data.objects.remove(target_cage, do_unlink=True)
            raise RuntimeError(
                "Neutral deform cage and target basemesh vertex counts diverged unexpectedly."
            )
        deform_cage.shape_key_add(name="Basis", from_mix=False)
        morph_key = deform_cage.shape_key_add(name="TargetMorph", from_mix=False)
        for idx, vert in enumerate(target_cage.data.vertices):
            morph_key.data[idx].co = vert.co.copy()
        morph_key.value = 0.0
        bpy.data.objects.remove(target_cage, do_unlink=True)
        bpy.context.view_layer.update()

    return basemesh, deform_cage


def attach_builtin_rig(
    basemesh: bpy.types.Object,
    rig_type: str,
    human_service: Any,
) -> bpy.types.Object | None:
    """Attach an MPFB2 built-in rig to the basemesh while helper geometry is still active."""
    if rig_type == "none":
        return None
    armature = human_service.add_builtin_rig(basemesh, rig_type, import_weights=True)
    if armature is None:
        raise RuntimeError(f"MPFB2 failed to add built-in rig '{rig_type}'.")
    armature.name = "HumanoidRig"
    armature.data.name = "HumanoidRigData"
    return armature


__all__ = ["attach_builtin_rig", "build_body_and_deform_cage", "clear_scene"]
