"""Socket accessory attachment, normalization, weight clamping, glTF validation, and export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import bpy
from mathutils import Vector

from pro_studio.infrastructure.blender_humanoid.socket_resolver import (
    SOCKET_BONE_CANDIDATES,
    resolve_socket_bone_name,
)

MAX_BONE_INFLUENCES = 4

# Node types that Blender's glTF exporter serializes faithfully without baking.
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

_DEFAULT_SOCKET_OFFSETS_M: dict[str, tuple[float, float, float]] = {
    "head": (0.0, -0.01, 0.04),
    "spine_03": (0.0, 0.14, 0.04),
    "hand_r": (0.0, -0.02, 0.0),
}


def evaluated_world_bounds(
    obj: bpy.types.Object,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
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


def bake_shape_keys(obj: bpy.types.Object) -> None:
    if obj.data.shape_keys is None:
        return
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.shape_key_remove(all=True, apply_mix=True)


def apply_hide_helpers_modifier(basemesh: bpy.types.Object) -> None:
    """Apply the MPFB2 'Hide helpers' MASK modifier while keeping Armature + weights intact."""
    if "Hide helpers" not in basemesh.modifiers:
        return
    bpy.ops.object.select_all(action="DESELECT")
    basemesh.select_set(True)
    bpy.context.view_layer.objects.active = basemesh
    if list(basemesh.modifiers).index(basemesh.modifiers["Hide helpers"]) != 0:
        bpy.ops.object.modifier_move_to_index(modifier="Hide helpers", index=0)
    bpy.ops.object.modifier_apply(modifier="Hide helpers")


def cleanup_custom_bone_shapes(
    armature: bpy.types.Object | None,
    kept_objects: set[bpy.types.Object],
) -> None:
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


def purge_orphan_collections_and_data(kept_objects: set[bpy.types.Object]) -> None:
    """Remove unused objects/empty collections and purge orphan datablocks before export."""
    for obj in list(bpy.data.objects):
        if obj not in kept_objects:
            bpy.data.objects.remove(obj, do_unlink=True)

    removed = True
    while removed:
        removed = False
        for coll in list(bpy.data.collections):
            if len(coll.objects) == 0 and len(coll.children) == 0:
                bpy.data.collections.remove(coll)
                removed = True

    if hasattr(bpy.data, "orphans_purge"):
        bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)


def normalize_rigged_objects_to_height(
    basemesh: bpy.types.Object,
    extra_meshes: list[bpy.types.Object],
    armature: bpy.types.Object | None,
    target_height_m: float,
) -> float:
    """Scale body (+ rig & wardrobe meshes) uniformly to target_height_m, feet at Z = 0, identity transforms."""
    all_meshes = [basemesh, *extra_meshes]
    bmin, bmax = evaluated_world_bounds(basemesh)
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
    bmin, bmax = evaluated_world_bounds(basemesh)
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
        bmin, bmax = evaluated_world_bounds(basemesh)

    return float(bmax[2] - bmin[2])


def _load_accessory_offsets(wardrobe_root: Path) -> dict[str, tuple[float, float, float]]:
    manifest_path = wardrobe_root / "accessories" / "manifest.json"
    if not manifest_path.is_file():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    offsets: dict[str, tuple[float, float, float]] = {}
    for entry in payload.get("accessories", []):
        if isinstance(entry, dict) and isinstance(entry.get("offset"), list) and len(entry["offset"]) == 3:
            mesh_name = str(entry.get("mesh", ""))
            offsets[mesh_name] = tuple(float(v) for v in entry["offset"])  # type: ignore[assignment]
    return offsets


def _import_accessory_mesh(path: Path, name: str) -> bpy.types.Object:
    before = set(bpy.data.objects)
    suffix = path.suffix.lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path), forward_axis="Y", up_axis="Z")
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        raise RuntimeError(f"Unsupported accessory file extension: {suffix}")

    created_all = [obj for obj in bpy.data.objects if obj not in before]
    meshes = [obj for obj in created_all if obj.type == "MESH"]
    non_meshes = [obj for obj in created_all if obj.type != "MESH"]
    if not meshes:
        for obj in non_meshes:
            bpy.data.objects.remove(obj, do_unlink=True)
        raise RuntimeError(f"Accessory '{path.name}' contained zero mesh objects.")

    # Clear imported parenting and apply imported world transforms before joining.
    for obj in meshes:
        world_mat = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = world_mat

    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    acc_obj = bpy.context.view_layer.objects.active
    for obj in non_meshes:
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except RuntimeError:
            pass

    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    acc_obj.name = name
    acc_obj.data.name = f"{name}Mesh"

    # Ensure a glTF-safe Principled BSDF material exists if the imported prop had none.
    if not acc_obj.data.materials:
        mat = bpy.data.materials.new(name=f"Mat_{name}")
        if not getattr(mat, "use_nodes", True):
            mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (0.35, 0.40, 0.48, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.45
        acc_obj.data.materials.append(mat)
    return acc_obj


def attach_socket_accessories(
    armature: bpy.types.Object | None,
    socket_accessories: Mapping[str, str],
    *,
    rig_type: str,
    target_height_m: float,
    wardrobe_root: Path,
) -> tuple[list[bpy.types.Object], list[str], list[str]]:
    """Attach external/built-in accessory props to canonical bone sockets without altering the rig hierarchy."""
    if not socket_accessories:
        return [], [], []

    warnings: list[str] = []
    if armature is None:
        warnings.append("Socket accessories skipped because rig_type is 'none'.")
        return [], [], warnings

    bone_names = [bone.name for bone in armature.data.bones if bone.use_deform]
    manifest_offsets = _load_accessory_offsets(wardrobe_root)
    scale_ratio = float(target_height_m) / 1.75

    attached_objs: list[bpy.types.Object] = []
    attached_sockets: list[str] = []

    for socket_name, raw_path in socket_accessories.items():
        acc_path = Path(raw_path).resolve()
        if not acc_path.is_file():
            warnings.append(f"Socket '{socket_name}' accessory file not found: {acc_path.name}.")
            continue

        bone_name = resolve_socket_bone_name(bone_names, socket_name, rig_type)
        if bone_name is None:
            warnings.append(
                f"Socket '{socket_name}' could not map to a deform bone on rig '{rig_type}'."
            )
            continue

        acc_obj = _import_accessory_mesh(acc_path, f"Socket_{socket_name}")
        if abs(scale_ratio - 1.0) > 1e-4:
            acc_obj.scale = (scale_ratio, scale_ratio, scale_ratio)
            bpy.ops.object.select_all(action="DESELECT")
            acc_obj.select_set(True)
            bpy.context.view_layer.objects.active = acc_obj
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

        pbone = armature.pose.bones[bone_name]
        bone_head_world = armature.matrix_world @ pbone.head
        bone_tail_world = armature.matrix_world @ pbone.tail
        anchor_world = 0.5 * (bone_head_world + bone_tail_world)

        offset_tuple = manifest_offsets.get(
            acc_path.name, _DEFAULT_SOCKET_OFFSETS_M.get(socket_name, (0.0, 0.0, 0.0))
        )
        offset_vec = Vector(offset_tuple) * scale_ratio
        acc_obj.location = anchor_world + offset_vec
        bpy.context.view_layer.update()

        # Parent directly to the bone so glTF 2.0 nests the mesh under the joint node (Godot BoneAttachment3D)
        # while keeping skins[0].joints 100% identical across heights/builds.
        world_mat = acc_obj.matrix_world.copy()
        bone_matrix_world = armature.matrix_world @ pbone.matrix
        acc_obj.parent = armature
        acc_obj.parent_type = "BONE"
        acc_obj.parent_bone = bone_name
        acc_obj.matrix_parent_inverse = bone_matrix_world.inverted()
        acc_obj.matrix_world = world_mat
        acc_obj["socket_name"] = socket_name
        acc_obj["socket_bone"] = bone_name

        attached_objs.append(acc_obj)
        attached_sockets.append(socket_name)

    bpy.context.view_layer.update()
    return attached_objs, attached_sockets, warnings


def enforce_game_ready_weights(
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


def validate_gltf_materials(mesh_objs: list[bpy.types.Object]) -> list[str]:
    """Check assigned materials use glTF-exportable Principled BSDF graphs."""
    warnings: list[str] = []
    seen_materials: set[str] = set()
    for obj in mesh_objs:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen_materials:
                continue
            seen_materials.add(mat.name)
            if not getattr(mat, "use_nodes", True) or mat.node_tree is None:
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


def mesh_counts(mesh_objs: list[bpy.types.Object]) -> tuple[int, int]:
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


def export_glb(
    out_path: Path,
    mesh_objs: list[bpy.types.Object],
    armature: bpy.types.Object | None,
    *,
    pack_unused_masks: bool = False,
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
        export_extras=True,
        export_attributes=True,
        export_unused_images=bool(pack_unused_masks),
        export_unused_textures=bool(pack_unused_masks),
    )


def export_fbx(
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


__all__ = [
    "MAX_BONE_INFLUENCES",
    "SOCKET_BONE_CANDIDATES",
    "apply_hide_helpers_modifier",
    "attach_socket_accessories",
    "bake_shape_keys",
    "cleanup_custom_bone_shapes",
    "enforce_game_ready_weights",
    "evaluated_world_bounds",
    "export_fbx",
    "export_glb",
    "mesh_counts",
    "normalize_rigged_objects_to_height",
    "purge_orphan_collections_and_data",
    "resolve_socket_bone_name",
    "validate_gltf_materials",
]
