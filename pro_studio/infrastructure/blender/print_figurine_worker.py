#!/usr/bin/env python3
"""Standalone headless Blender 5.2.3 worker for B3 Print-Ready Figurines (SLA / FDM).

Runs strictly inside Blender's embedded Python runtime with:
    blender --background --factory-startup --python-exit-code 1 --python print_figurine_worker.py -- ...

Zero external add-ons required (uses built-in bpy/bmesh and native Blender 5.2 operators:
``wm.obj_import``, ``import_scene.gltf``, ``wm.stl_export``, ``export_scene.gltf``).

Coordinate & unit convention:
- Scene unit scale is configured with ``scale_length = 0.001`` (``length_unit = 'MILLIMETERS'``)
  and geometry is processed directly at ``1.0 Blender Unit == 1.0 mm``.
- STL files are exported with ``use_scene_unit=False`` and ``global_scale=1.0`` so slicers
  (PrusaSlicer, OrcaSlicer, Chitubox, Lychee) read exact millimeter coordinates.
- Preview ``figurine.glb`` is exported scaled by ``0.001`` (glTF 2.0 standard meters) with a
  neutral matte Principled BSDF material after STL export and metrics capture.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

import bmesh
import bpy
from mathutils import Vector

_PROFILE_SETTINGS: dict[str, dict[str, Any]] = {
    "sla_resin": {
        "default_height_mm": 120.0,
        "default_relief_strength": 0.35,
        "default_base_thickness_mm": 3.5,
        "voxel_min_mm": 0.18,
        "voxel_max_mm": 0.25,
        "voxel_height_divisor": 600.0,
        "relief_scale_mm": 0.45,
        "smooth_factor": 0.35,
        "smooth_iterations": 2,
        "max_tris": 350_000,
        "base_margin_mm": 14.0,
        "bottom_chamfer_mm": 0.25,
        "preview_color": (0.76, 0.78, 0.81, 1.0),
    },
    "fdm_filament": {
        "default_height_mm": 160.0,
        "default_relief_strength": 0.45,
        "default_base_thickness_mm": 5.0,
        "voxel_min_mm": 0.35,
        "voxel_max_mm": 0.45,
        "voxel_height_divisor": 420.0,
        "relief_scale_mm": 0.75,
        "smooth_factor": 0.50,
        "smooth_iterations": 4,
        "max_tris": 200_000,
        "base_margin_mm": 18.0,
        "bottom_chamfer_mm": 0.60,
        "preview_color": (0.70, 0.73, 0.77, 1.0),
    },
}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare a 3D-printable figurine in Blender 5.2.")
    parser.add_argument("--input", required=True, help="Path to input .glb or .obj mesh.")
    parser.add_argument("--config", required=True, help="Path to JSON print configuration.")
    parser.add_argument("--out-dir", required=True, help="Directory for exported artifacts.")
    parser.add_argument("--metrics", required=True, help="Path to output metrics JSON.")
    raw = argv[argv.index("--") + 1 :] if "--" in argv else argv
    return parser.parse_args(raw)


def _select_only(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _configure_mm_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.001
    scene.unit_settings.length_unit = "MILLIMETERS"


def _import_mesh_objects(input_path: Path) -> list[bpy.types.Object]:
    ext = input_path.suffix.lower()
    if ext == ".glb":
        bpy.ops.import_scene.gltf(filepath=str(input_path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(input_path))
    else:
        raise RuntimeError(f"Unsupported input mesh extension: {ext!r}")

    bpy.context.view_layer.update()
    mesh_objs = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError("Imported file contains no mesh objects.")

    # Bake evaluated world-space geometry cleanly (handles parent hierarchies / armatures)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in mesh_objs:
        world_mat = obj.matrix_world.copy()
        evaluated = obj.evaluated_get(depsgraph)
        baked_mesh = bpy.data.meshes.new_from_object(
            evaluated,
            preserve_all_data_layers=True,
            depsgraph=depsgraph,
        )
        baked_mesh.transform(world_mat)
        obj.parent = None
        obj.modifiers.clear()
        old_data = obj.data
        obj.data = baked_mesh
        obj.matrix_world.identity()
        if old_data is not None and old_data.users == 0:
            bpy.data.meshes.remove(old_data)

    # Remove cameras, lights, empties, armatures, etc.
    for obj in list(bpy.context.scene.objects):
        if obj.type != "MESH":
            bpy.data.objects.remove(obj, do_unlink=True)

    valid_meshes = [obj for obj in mesh_objs if len(obj.data.vertices) > 0 and len(obj.data.polygons) > 0]
    if not valid_meshes:
        raise RuntimeError("Imported mesh objects contain zero vertices or faces.")
    return valid_meshes


def _find_image_in_node_socket(socket: Any, visited: set[int]) -> Optional[bpy.types.Image]:
    if socket is None or not getattr(socket, "is_linked", False):
        return None
    for link in socket.links:
        node = link.from_node
        if node is None or id(node) in visited:
            continue
        visited.add(id(node))
        if node.type == "TEX_IMAGE":
            img = getattr(node, "image", None)
            if img is not None and img.size[0] > 0 and img.size[1] > 0:
                return img
        for inp in getattr(node, "inputs", ()):
            found = _find_image_in_node_socket(inp, visited)
            if found is not None:
                return found
    return None


def _extract_primary_albedo_image(mesh_objs: list[bpy.types.Object]) -> Optional[bpy.types.Image]:
    """Locate the first valid embedded diffuse/albedo image texture across imported materials."""
    fallback: Optional[bpy.types.Image] = None
    for obj in mesh_objs:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or not mat.use_nodes or mat.node_tree is None:
                continue
            nodes = mat.node_tree.nodes
            for node in nodes:
                if node.type == "BSDF_PRINCIPLED":
                    base_color = node.inputs.get("Base Color")
                    found = _find_image_in_node_socket(base_color, set())
                    if found is not None:
                        return found
            if fallback is None:
                for node in nodes:
                    if node.type == "TEX_IMAGE":
                        img = getattr(node, "image", None)
                        if img is not None and img.size[0] > 0 and img.size[1] > 0:
                            fallback = img
                            break
    return fallback


def _join_meshes(mesh_objs: list[bpy.types.Object]) -> bpy.types.Object:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objs:
        obj.select_set(True)
    primary = mesh_objs[0]
    bpy.context.view_layer.objects.active = primary
    if len(mesh_objs) > 1:
        bpy.ops.object.join()
    primary.name = "Figurine"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return primary


def _mesh_bounds(mesh: bpy.types.Mesh) -> tuple[Vector, Vector]:
    if not mesh.vertices:
        raise RuntimeError("Mesh contains zero vertices.")
    xs = [v.co.x for v in mesh.vertices]
    ys = [v.co.y for v in mesh.vertices]
    zs = [v.co.z for v in mesh.vertices]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def _align_and_scale_to_height_mm(obj: bpy.types.Object, target_height_mm: float) -> None:
    """Center X/Y at 0, place feet flat on Z=0, and scale uniformly to target_height_mm."""
    mesh = obj.data
    bmin, bmax = _mesh_bounds(mesh)
    height = bmax.z - bmin.z
    if height <= 1e-6:
        raise RuntimeError("Imported figurine has degenerate zero height along Z.")
    scale = target_height_mm / height
    cx = 0.5 * (bmin.x + bmax.x)
    cy = 0.5 * (bmin.y + bmax.y)
    min_z = bmin.z
    for vert in mesh.vertices:
        vert.co.x = (vert.co.x - cx) * scale
        vert.co.y = (vert.co.y - cy) * scale
        vert.co.z = (vert.co.z - min_z) * scale
    mesh.update()
    obj.location = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = (1.0, 1.0, 1.0)


def _ground_z_zero(obj: bpy.types.Object, *, recenter_xy: bool = False) -> None:
    mesh = obj.data
    bmin, bmax = _mesh_bounds(mesh)
    dx = -0.5 * (bmin.x + bmax.x) if recenter_xy else 0.0
    dy = -0.5 * (bmin.y + bmax.y) if recenter_xy else 0.0
    dz = -bmin.z
    if abs(dx) > 1e-9 or abs(dy) > 1e-9 or abs(dz) > 1e-9:
        for vert in mesh.vertices:
            vert.co.x += dx
            vert.co.y += dy
            vert.co.z += dz
        mesh.update()


def _recalc_normals_outward(obj: bpy.types.Object) -> None:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.to_mesh(obj.data)
    finally:
        bm.free()
    obj.data.update()


def _apply_modifier(obj: bpy.types.Object, mod_name: str) -> None:
    _select_only(obj)
    bpy.ops.object.modifier_apply(modifier=mod_name)


def _apply_texture_relief(
    obj: bpy.types.Object,
    albedo_image: Optional[bpy.types.Image],
    relief_strength: float,
    relief_scale_mm: float,
    warnings: list[str],
) -> bool:
    """Convert embedded texture luminance into subtle physical relief; safe no-op if untextured."""
    if relief_strength <= 0.0:
        return False
    if albedo_image is None or len(obj.data.uv_layers) == 0:
        warnings.append(
            "No embedded image texture or UV map found; skipped optional texture relief pass."
        )
        return False

    poly_count = len(obj.data.polygons)
    subdiv_levels = 2 if poly_count < 25_000 else (1 if poly_count < 100_000 else 0)
    if subdiv_levels > 0:
        subsurf = obj.modifiers.new(name="ReliefSubsurf", type="SUBSURF")
        subsurf.subdivision_type = "SIMPLE"
        subsurf.levels = subdiv_levels
        subsurf.render_levels = subdiv_levels
        _apply_modifier(obj, subsurf.name)

    tex = bpy.data.textures.new(name="FigurineReliefTex", type="IMAGE")
    tex.image = albedo_image
    uv_layer = obj.data.uv_layers.active or obj.data.uv_layers[0]

    displace = obj.modifiers.new(name="TextureRelief", type="DISPLACE")
    displace.texture = tex
    displace.texture_coords = "UV"
    displace.uv_layer = uv_layer.name
    displace.direction = "NORMAL"
    displace.mid_level = 0.5
    displace.strength = relief_strength * relief_scale_mm
    _apply_modifier(obj, displace.name)
    _ground_z_zero(obj, recenter_xy=True)
    return True


def _estimate_tri_count(mesh: bpy.types.Mesh) -> int:
    total = 0
    for poly in mesh.polygons:
        n = len(poly.vertices)
        if n >= 3:
            total += n - 2
    return total


def _apply_voxel_remesh_and_cleanup(
    obj: bpy.types.Object,
    target_height_mm: float,
    profile_cfg: dict[str, Any],
) -> float:
    voxel_size_mm = round(
        max(
            float(profile_cfg["voxel_min_mm"]),
            min(
                float(profile_cfg["voxel_max_mm"]),
                target_height_mm / float(profile_cfg["voxel_height_divisor"]),
            ),
        ),
        4,
    )

    remesh = obj.modifiers.new(name="WatertightVoxel", type="REMESH")
    remesh.mode = "VOXEL"
    remesh.voxel_size = voxel_size_mm
    remesh.adaptivity = 0.0
    remesh.use_smooth_shade = False
    _apply_modifier(obj, remesh.name)

    _recalc_normals_outward(obj)

    smooth_iters = int(profile_cfg["smooth_iterations"])
    if smooth_iters > 0:
        smooth = obj.modifiers.new(name="PrintSmooth", type="SMOOTH")
        smooth.factor = float(profile_cfg["smooth_factor"])
        smooth.iterations = smooth_iters
        _apply_modifier(obj, smooth.name)

    max_tris = int(profile_cfg["max_tris"])
    current_tris = _estimate_tri_count(obj.data)
    if current_tris > max_tris:
        decimate = obj.modifiers.new(name="SlicerCap", type="DECIMATE")
        decimate.decimate_type = "COLLAPSE"
        decimate.ratio = max(0.05, min(1.0, max_tris / float(current_tris)))
        decimate.use_collapse_triangulate = True
        _apply_modifier(obj, decimate.name)
        _recalc_normals_outward(obj)

    # Restore exact height and Z=0 grounding after voxel remesh / smoothing shrinkage
    _align_and_scale_to_height_mm(obj, target_height_mm)
    return voxel_size_mm


def _compute_auto_base_diameter_mm(
    obj: bpy.types.Object,
    target_height_mm: float,
    margin_mm: float,
) -> float:
    verts = obj.data.vertices
    foot_cutoff = target_height_mm * 0.15
    foot_radii = [math.hypot(v.co.x, v.co.y) for v in verts if v.co.z <= foot_cutoff]
    all_radii = [math.hypot(v.co.x, v.co.y) for v in verts]
    foot_r = max(foot_radii) if foot_radii else (max(all_radii) if all_radii else 10.0)
    full_r = max(all_radii) if all_radii else 10.0
    auto_diam = max(2.0 * foot_r + margin_mm, 2.0 * full_r * 0.72, 30.0)
    return round(min(auto_diam, 320.0), 2)


def _create_circular_base_object(
    diameter_mm: float,
    thickness_mm: float,
    bottom_chamfer_mm: float,
    segments: int = 64,
) -> bpy.types.Object:
    """Construct a guaranteed-manifold circular plinth at Z in [0, thickness_mm]."""
    radius = diameter_mm * 0.5
    b_chamfer = min(bottom_chamfer_mm, thickness_mm * 0.35, radius * 0.25)
    t_chamfer = min(0.25, thickness_mm * 0.20, radius * 0.15)

    ring_specs: list[tuple[float, float]] = []
    if b_chamfer > 1e-4:
        ring_specs.append((0.0, radius - b_chamfer))
        ring_specs.append((b_chamfer, radius))
    else:
        ring_specs.append((0.0, radius))

    if t_chamfer > 1e-4 and (thickness_mm - t_chamfer) > ring_specs[-1][0] + 1e-4:
        ring_specs.append((thickness_mm - t_chamfer, radius))
        ring_specs.append((thickness_mm, radius - t_chamfer))
    else:
        ring_specs.append((thickness_mm, radius))

    bm = bmesh.new()
    try:
        rings: list[list[bmesh.types.BMVert]] = []
        for z_val, r_val in ring_specs:
            ring: list[bmesh.types.BMVert] = []
            for idx in range(segments):
                angle = (2.0 * math.pi * idx) / segments
                ring.append(bm.verts.new((r_val * math.cos(angle), r_val * math.sin(angle), z_val)))
            rings.append(ring)

        # Side walls between consecutive rings
        for r_idx in range(len(rings) - 1):
            lower = rings[r_idx]
            upper = rings[r_idx + 1]
            for idx in range(segments):
                nxt = (idx + 1) % segments
                bm.faces.new((lower[idx], lower[nxt], upper[nxt], upper[idx]))

        # Bottom triangle fan around center (0, 0, 0)
        bottom_center = bm.verts.new((0.0, 0.0, 0.0))
        bottom_ring = rings[0]
        for idx in range(segments):
            nxt = (idx + 1) % segments
            bm.faces.new((bottom_center, bottom_ring[nxt], bottom_ring[idx]))

        # Top triangle fan around center (0, 0, thickness_mm)
        top_center = bm.verts.new((0.0, 0.0, thickness_mm))
        top_ring = rings[-1]
        for idx in range(segments):
            nxt = (idx + 1) % segments
            bm.faces.new((top_center, top_ring[idx], top_ring[nxt]))

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        mesh = bpy.data.meshes.new("FigurineBaseMesh")
        bm.to_mesh(mesh)
    finally:
        bm.free()

    base_obj = bpy.data.objects.new("FigurineBase", mesh)
    bpy.context.scene.collection.objects.link(base_obj)
    return base_obj


def _count_non_manifold_edges(mesh: bpy.types.Mesh) -> int:
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        return sum(1 for edge in bm.edges if not edge.is_manifold)
    finally:
        bm.free()


def _merge_base_with_boolean(
    figurine_obj: bpy.types.Object,
    base_obj: bpy.types.Object,
    base_thickness_mm: float,
    voxel_size_mm: float,
    warnings: list[str],
) -> None:
    """Boolean-union circular base at Z=0 with small vertical overlap to avoid coplanar artifacts."""
    overlap_mm = min(0.4, base_thickness_mm * 0.25)
    z_shift = base_thickness_mm - overlap_mm
    for vert in figurine_obj.data.vertices:
        vert.co.z += z_shift
    figurine_obj.data.update()

    bool_mod = figurine_obj.modifiers.new(name="BaseUnion", type="BOOLEAN")
    bool_mod.operation = "UNION"
    bool_mod.object = base_obj
    bool_mod.solver = "EXACT"
    bool_mod.use_self = True
    bool_mod.use_hole_tolerant = True
    _apply_modifier(figurine_obj, bool_mod.name)

    bpy.data.objects.remove(base_obj, do_unlink=True)
    _recalc_normals_outward(figurine_obj)

    if _count_non_manifold_edges(figurine_obj.data) > 0:
        bm = bmesh.new()
        try:
            bm.from_mesh(figurine_obj.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-4)
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
            bm.to_mesh(figurine_obj.data)
        finally:
            bm.free()
        figurine_obj.data.update()

    if _count_non_manifold_edges(figurine_obj.data) > 0:
        remesh = figurine_obj.modifiers.new(name="MergedWatertightFallback", type="REMESH")
        remesh.mode = "VOXEL"
        remesh.voxel_size = voxel_size_mm
        remesh.adaptivity = 0.0
        _apply_modifier(figurine_obj, remesh.name)
        _recalc_normals_outward(figurine_obj)
        warnings.append(
            "Exact boolean union left non-manifold edges; applied watertight voxel fallback."
        )

    _ground_z_zero(figurine_obj, recenter_xy=False)


def _compute_bmesh_metrics(obj: bpy.types.Object) -> dict[str, Any]:
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        non_manifold = sum(1 for edge in bm.edges if not edge.is_manifold)
        verts_count = len(bm.verts)
        tris_count = len(bm.faces)
        is_manifold = non_manifold == 0 and tris_count > 0

        if verts_count == 0:
            raise RuntimeError("Processed figurine has zero vertices.")
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        dims = {
            "x": round(max(xs) - min(xs), 2),
            "y": round(max(ys) - min(ys), 2),
            "z": round(max(zs) - min(zs), 2),
        }
        volume_mm3 = abs(float(bm.calc_volume(signed=False)))
        volume_cm3 = round(volume_mm3 / 1000.0, 3)
        return {
            "is_manifold": is_manifold,
            "non_manifold_edges": non_manifold,
            "verts": verts_count,
            "tris": tris_count,
            "dimensions_mm": dims,
            "volume_cm3": volume_cm3,
        }
    finally:
        bm.free()


def _export_stl(obj: bpy.types.Object, filepath: Path) -> None:
    """Export binary STL at exact 1 BU == 1 mm coordinates via Blender 5.2 wm.stl_export."""
    _select_only(obj)
    bpy.ops.wm.stl_export(
        filepath=str(filepath),
        export_selected_objects=True,
        apply_modifiers=True,
        global_scale=1.0,
        use_scene_unit=False,
        ascii_format=False,
    )
    if not filepath.is_file() or filepath.stat().st_size == 0:
        raise RuntimeError(f"STL export failed or produced an empty file: {filepath.name}")


def _assign_preview_material(obj: bpy.types.Object, rgba: tuple[float, float, float, float]) -> None:
    mat = bpy.data.materials.new(name="FigurinePrintPreview")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = 0.55
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def _export_preview_glb(
    obj: bpy.types.Object,
    filepath: Path,
    preview_color: tuple[float, float, float, float],
) -> None:
    """Export glTF 2.0 preview scaled to standard meters (mm * 0.001) with matte material."""
    _assign_preview_material(obj, preview_color)
    for vert in obj.data.vertices:
        vert.co *= 0.001
    obj.data.update()

    _select_only(obj)
    bpy.ops.export_scene.gltf(
        filepath=str(filepath),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
    )
    if not filepath.is_file() or filepath.stat().st_size == 0:
        raise RuntimeError(f"GLB preview export failed or produced an empty file: {filepath.name}")


def _run(input_path: Path, config: dict[str, Any], out_dir: Path, metrics_path: Path) -> None:
    profile = str(config.get("printer_profile", "sla_resin")).strip().lower()
    if profile not in _PROFILE_SETTINGS:
        raise RuntimeError(f"Unsupported printer_profile: {profile!r}")
    profile_cfg = _PROFILE_SETTINGS[profile]

    target_height_mm = float(config.get("target_height_mm") or profile_cfg["default_height_mm"])
    relief_strength = float(
        profile_cfg["default_relief_strength"]
        if config.get("relief_strength") is None
        else config["relief_strength"]
    )
    add_base = bool(config.get("add_base", True))
    base_mode = str(config.get("base_mode", "merged")).strip().lower()
    base_diameter_raw = config.get("base_diameter_mm")
    base_thickness_mm = float(
        config.get("base_thickness_mm") or profile_cfg["default_base_thickness_mm"]
    )
    export_3mf = bool(config.get("export_3mf", False))

    warnings: list[str] = []

    _configure_mm_scene()
    mesh_objs = _import_mesh_objects(input_path)
    albedo_image = _extract_primary_albedo_image(mesh_objs)
    figurine_obj = _join_meshes(mesh_objs)

    # Step 1: Align feet to Z=0, center X/Y, scale uniformly to target_height_mm
    _align_and_scale_to_height_mm(figurine_obj, target_height_mm)

    # Step 2: Optional texture luminance displacement relief (safe no-op if untextured)
    relief_applied = _apply_texture_relief(
        figurine_obj,
        albedo_image=albedo_image,
        relief_strength=relief_strength,
        relief_scale_mm=float(profile_cfg["relief_scale_mm"]),
        warnings=warnings,
    )

    # Step 3: Watertight Voxel Remesh, outward normals, profile smoothing, slicer decimate cap
    voxel_size_mm = _apply_voxel_remesh_and_cleanup(
        figurine_obj,
        target_height_mm=target_height_mm,
        profile_cfg=profile_cfg,
    )

    # Step 4: Optional circular base at Z=0 (boolean merged or separate export)
    separate_base_obj: Optional[bpy.types.Object] = None
    if add_base:
        base_diameter_mm = (
            float(base_diameter_raw)
            if base_diameter_raw is not None
            else _compute_auto_base_diameter_mm(
                figurine_obj,
                target_height_mm=target_height_mm,
                margin_mm=float(profile_cfg["base_margin_mm"]),
            )
        )
        base_obj = _create_circular_base_object(
            diameter_mm=base_diameter_mm,
            thickness_mm=base_thickness_mm,
            bottom_chamfer_mm=float(profile_cfg["bottom_chamfer_mm"]),
        )
        if base_mode == "merged":
            _merge_base_with_boolean(
                figurine_obj,
                base_obj,
                base_thickness_mm=base_thickness_mm,
                voxel_size_mm=voxel_size_mm,
                warnings=warnings,
            )
        elif base_mode == "separate":
            separate_base_obj = base_obj
        else:
            raise RuntimeError(f"Unsupported base_mode: {base_mode!r}")

    # Step 5: bmesh watertight / manifold / volume validation metrics
    geom_metrics = _compute_bmesh_metrics(figurine_obj)
    if not geom_metrics["is_manifold"]:
        warnings.append(
            f"Final mesh reported {geom_metrics['non_manifold_edges']} non-manifold edge(s)."
        )

    # Step 6: Export STL(s) + preview GLB
    out_dir.mkdir(parents=True, exist_ok=True)
    exported_files: list[str] = []

    figurine_stl = out_dir / "figurine.stl"
    _export_stl(figurine_obj, figurine_stl)
    exported_files.append("figurine.stl")

    if separate_base_obj is not None:
        base_stl = out_dir / "base.stl"
        _export_stl(separate_base_obj, base_stl)
        exported_files.append("base.stl")

    if export_3mf:
        warnings.append(
            "3MF export requested, but built-in Blender 5.2 (--factory-startup) has no native 3MF exporter; exported STL instead."
        )

    figurine_glb = out_dir / "figurine.glb"
    _export_preview_glb(figurine_obj, figurine_glb, tuple(profile_cfg["preview_color"]))
    exported_files.append("figurine.glb")

    metrics = {
        **geom_metrics,
        "files": exported_files,
        "warnings": warnings,
        "relief_applied": relief_applied,
    }
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def main() -> int:
    args = _parse_args(sys.argv)
    input_path = Path(args.input).resolve()
    config_path = Path(args.config).resolve()
    out_dir = Path(args.out_dir).resolve()
    metrics_path = Path(args.metrics).resolve()

    if not input_path.is_file():
        print(f"Input mesh not found: {input_path}", file=sys.stderr)
        return 1
    if not config_path.is_file():
        print(f"Config file not found: {config_path}", file=sys.stderr)
        return 1

    config = json.loads(config_path.read_text(encoding="utf-8"))
    _run(input_path, config, out_dir, metrics_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
