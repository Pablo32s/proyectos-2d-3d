#!/usr/bin/env python3
"""Headless Blender 5.2 PBR baker for `game_creature` (Pro).

High-to-low bake (Cycles CPU):
  * Normal Map 2048x2048 Non-Color: type='NORMAL', use_selected_to_active=True,
    cage_extrusion=0.02, max_ray_distance=0.05.
  * Ambient Occlusion 2048x2048 Non-Color: type='AO', samples=16.
  * Final PBR material: Albedo (sRGB) + Normal Map + Roughness base + glTF Occlusion.
  * Export: pivot (0,0,0), applied scale (1,1,1), GLB (export_yup=True, export_apply=True),
    optional FBX (path_mode='COPY' + embedded textures).

Low-poly input (mutually exclusive):
  --projected-blend <file.blend>  Preferred: UVMap + low-poly from Free's 4-view projection.
  --low-poly <file.obj|.glb>      Hunyuan3D-Paint path: mesh carries its own UV layout.

Runs strictly inside Blender's Python (``blender --background --factory-startup --python``).
Standalone by design: imports only ``bpy``/mathutils/stdlib, never ``pro_studio``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

import bpy
from mathutils import Vector  # noqa: F401  (imported for parity with scene helpers)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bake PBR Normal/AO High-to-Low and export game-ready GLB/FBX.")
    parser.add_argument("--projected-blend", default="")
    parser.add_argument("--low-poly", default="")
    parser.add_argument("--high-poly", default="")
    parser.add_argument("--albedo", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--out-normal", required=True)
    parser.add_argument("--out-ao", required=True)
    parser.add_argument("--out-fbx", default="")
    parser.add_argument("--roughness", type=float, default=0.55)
    parser.add_argument("--height-m", type=float, default=1.0)
    parser.add_argument("--normal-size", type=int, default=2048)
    parser.add_argument("--ao-size", type=int, default=2048)
    parser.add_argument("--ao-samples", type=int, default=16)
    parser.add_argument("--cage-extrusion", type=float, default=0.02)
    parser.add_argument("--max-ray-distance", type=float, default=0.05)
    parser.add_argument("--bake-margin", type=int, default=8)
    parser.add_argument("--keep-blend", action="store_true")
    raw = argv[argv.index("--") + 1 :] if "--" in argv else argv
    return parser.parse_args(raw)


def _import_mesh_as_object(mesh_path: Path, object_name: str) -> bpy.types.Object:
    """Import OBJ/GLB into the active scene, join the NEW objects, and apply transforms."""
    existing_names = {obj.name for obj in bpy.context.scene.objects}
    ext = mesh_path.suffix.lower()
    if ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(mesh_path))
        else:
            bpy.ops.import_scene.obj(filepath=str(mesh_path))
    elif ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(mesh_path))
    else:
        raise RuntimeError(f"Unsupported mesh extension for {mesh_path.name}: {ext}")
    mesh_objs = [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and obj.name not in existing_names
    ]
    if not mesh_objs:
        raise RuntimeError(f"No mesh object imported from {mesh_path.name}")
    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_objs[0]
    if len(mesh_objs) > 1:
        bpy.ops.object.join()
    target = bpy.context.view_layer.objects.active
    target.name = object_name
    target.data.name = f"{object_name}Mesh"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return target


def _mesh_bounds(obj: bpy.types.Object) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _normalize_low_poly(low: bpy.types.Object, height_m: float) -> None:
    """Scale to height_m, center XY at 0 and place the base at Z = 0 (pivot at feet)."""
    bmin, bmax = _mesh_bounds(low)
    dz = max(bmax[2] - bmin[2], 1e-6)
    factor = float(height_m) / dz
    cx = 0.5 * (bmin[0] + bmax[0])
    cy = 0.5 * (bmin[1] + bmax[1])
    for v in low.data.vertices:
        v.co.x = (v.co.x - cx) * factor
        v.co.y = (v.co.y - cy) * factor
        v.co.z = (v.co.z - bmin[2]) * factor
    low.data.update()
    low.location = (0.0, 0.0, 0.0)


def _align_high_poly(high: bpy.types.Object, low: bpy.types.Object) -> None:
    """Map the high-poly bounding box exactly onto the normalized low-poly bounding box."""
    lmin, lmax = _mesh_bounds(low)
    hmin, hmax = _mesh_bounds(high)
    ldz = max(lmax[2] - lmin[2], 1e-6)
    hdz = max(hmax[2] - hmin[2], 1e-6)
    scale = ldz / hdz
    lcx, lcy = 0.5 * (lmin[0] + lmax[0]), 0.5 * (lmin[1] + lmax[1])
    hcx, hcy = 0.5 * (hmin[0] + hmax[0]), 0.5 * (hmin[1] + hmax[1])
    ox = lcx - hcx * scale
    oy = lcy - hcy * scale
    oz = lmin[2] - hmin[2] * scale
    for v in high.data.vertices:
        v.co.x = v.co.x * scale + ox
        v.co.y = v.co.y * scale + oy
        v.co.z = v.co.z * scale + oz
    high.data.update()
    high.location = (0.0, 0.0, 0.0)


def _keep_single_uv_layer(obj: bpy.types.Object, preferred_name: str = "") -> str:
    """Keep one UV layer (preferred/active-render), remove the rest, and return its name."""
    uv_layers = obj.data.uv_layers
    chosen = uv_layers.get(preferred_name) if preferred_name else None
    if chosen is None:
        chosen = uv_layers.active_render or uv_layers.active or (uv_layers[0] if len(uv_layers) else None)
    if chosen is None:
        raise RuntimeError("Low-poly mesh has no UV map.")
    keep_name = chosen.name
    for name in [layer.name for layer in uv_layers]:
        if name != keep_name:
            uv_layers.remove(uv_layers[name])
    layer = uv_layers[keep_name]
    layer.active = True
    layer.active_render = True
    uv_layers.active_index = uv_layers.find(keep_name)
    return keep_name


def _load_projected_blend(blend_path: Path) -> tuple[bpy.types.Object, str]:
    """Open Free's projected .blend and keep only its UV-mapped low-poly mesh."""
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    mesh_objs = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError("Projected .blend contains no mesh object.")
    has_uv = lambda obj: len(getattr(obj.data, "uv_layers", [])) > 0
    low = (
        next((o for o in mesh_objs if o.name == "TargetMesh" and has_uv(o)), None)
        or next((o for o in mesh_objs if has_uv(o)), None)
        or mesh_objs[0]
    )
    for obj in list(bpy.context.scene.objects):
        if obj is not low:
            bpy.data.objects.remove(obj, do_unlink=True)
    try:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    low.modifiers.clear()
    uv_name = _keep_single_uv_layer(low, preferred_name="UVMap")
    return low, uv_name


def _load_low_poly_mesh(mesh_path: Path) -> tuple[bpy.types.Object, str]:
    """Import a low-poly OBJ/GLB (Hunyuan3D-Paint path) and guarantee a UV layer exists."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    low = _import_mesh_as_object(mesh_path, "LowPolyMesh")
    low.modifiers.clear()
    if len(low.data.uv_layers) == 0:
        low.data.uv_layers.new(name="UVMap")
        bpy.ops.object.select_all(action="DESELECT")
        low.select_set(True)
        bpy.context.view_layer.objects.active = low
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        try:
            bpy.ops.uv.smart_project(
                angle_limit=math.radians(66.0), island_margin=0.002,
                area_weight=0.0, correct_aspect=True, scale_to_bounds=False,
            )
        except TypeError:
            bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.002)
        bpy.ops.object.mode_set(mode="OBJECT")
    return low, _keep_single_uv_layer(low)


def _build_pbr_material(
    low: bpy.types.Object, albedo_path: Path, roughness: float, uv_name: str
) -> bpy.types.Material:
    """Create the final Principled PBR material with Albedo (sRGB) and base Roughness."""
    mat = bpy.data.materials.new(name="GamePbrMat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (620, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "GamePbrBsdf"
    bsdf.location = (280, 0)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    uv_src = nt.nodes.new("ShaderNodeUVMap")
    uv_src.name = "UVMapSource"
    uv_src.uv_map = uv_name
    uv_src.location = (-940, 0)

    albedo_img = bpy.data.images.load(str(albedo_path), check_existing=False)
    try:
        albedo_img.colorspace_settings.name = "sRGB"
    except Exception:
        pass
    albedo_tex = nt.nodes.new("ShaderNodeTexImage")
    albedo_tex.name = "GameAlbedo"
    albedo_tex.image = albedo_img
    albedo_tex.location = (-620, 300)
    nt.links.new(uv_src.outputs["UV"], albedo_tex.inputs["Vector"])
    nt.links.new(albedo_tex.outputs["Color"], bsdf.inputs["Base Color"])

    low.data.materials.clear()
    low.data.materials.append(mat)
    for poly in low.data.polygons:
        poly.material_index = 0
    return mat


def _bake_selected_to_active(
    low: bpy.types.Object,
    high: Optional[bpy.types.Object],
    mat: bpy.types.Material,
    *,
    bake_type: str,
    size: int,
    samples: int,
    out_png: Path,
    cage_extrusion: float,
    max_ray_distance: float,
    margin: int,
) -> bpy.types.Image:
    """Bake one PBR map from high-poly onto the low-poly UVs (Cycles CPU, Non-Color target)."""
    nt = mat.node_tree
    img = bpy.data.images.new(
        name=f"Game{bake_type.title()}Map_{size}",
        width=int(size),
        height=int(size),
        alpha=False,
        float_buffer=False,
    )
    try:
        img.colorspace_settings.name = "Non-Color"
    except Exception:
        pass
    target = nt.nodes.new("ShaderNodeTexImage")
    target.name = f"_BakeTarget_{bake_type}"
    target.image = img
    target.location = (280, -560)
    uv_src = nt.nodes.get("UVMapSource")
    if uv_src is not None:
        nt.links.new(uv_src.outputs["UV"], target.inputs["Vector"])
    nt.nodes.active = target
    target.select = True

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = max(1, int(samples))
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    try:
        scene.render.bake.use_selected_to_active = high is not None
        scene.render.bake.cage_extrusion = float(cage_extrusion)
        scene.render.bake.max_ray_distance = float(max_ray_distance)
        scene.render.bake.margin = int(margin)
        scene.render.bake.use_clear = True
    except Exception:
        pass

    bpy.ops.object.select_all(action="DESELECT")
    if high is not None:
        high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    kwargs: dict[str, Any] = {
        "type": bake_type,
        "use_selected_to_active": high is not None,
        "cage_extrusion": float(cage_extrusion),
        "max_ray_distance": float(max_ray_distance),
        "margin": int(margin),
        "use_clear": True,
    }
    if bake_type == "NORMAL":
        kwargs["normal_space"] = "TANGENT"
    try:
        bpy.ops.object.bake(**kwargs)
    except TypeError:
        bpy.ops.object.bake(type=bake_type)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.filepath_raw = str(out_png)
    img.file_format = "PNG"
    img.save()
    try:
        img.pack()
    except Exception:
        pass
    nt.nodes.remove(target)
    return img


def _wire_normal_map(
    mat: bpy.types.Material, normal_img: bpy.types.Image, uv_name: str
) -> None:
    nt = mat.node_tree
    bsdf = nt.nodes["GamePbrBsdf"]
    uv_src = nt.nodes.get("UVMapSource")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.name = "GameNormal"
    tex.image = normal_img
    tex.location = (-620, 20)
    if uv_src is not None:
        nt.links.new(uv_src.outputs["UV"], tex.inputs["Vector"])
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.name = "GameNormalMap"
    nmap.uv_map = uv_name
    nmap.location = (-280, 20)
    nmap.inputs["Strength"].default_value = 1.0
    nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])


def _wire_gltf_occlusion(
    mat: bpy.types.Material, ao_img: bpy.types.Image
) -> None:
    """Attach AO through the glTF exporter 'glTF Material Output' group (Occlusion input)."""
    nt = mat.node_tree
    group = bpy.data.node_groups.get("glTF Material Output")
    if group is None:
        group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        try:
            group.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        except Exception:
            try:
                group.inputs.new("NodeSocketFloat", "Occlusion")
            except Exception:
                return
    group_node = nt.nodes.new("ShaderNodeGroup")
    group_node.name = "glTFMaterialOutput"
    group_node.node_tree = group
    group_node.location = (280, -320)
    if "Occlusion" not in group_node.inputs:
        return
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.name = "GameAO"
    tex.image = ao_img
    tex.location = (-620, -520)
    uv_src = nt.nodes.get("UVMapSource")
    if uv_src is not None:
        nt.links.new(uv_src.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], group_node.inputs["Occlusion"])


def _select_only(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _export_glb(low: bpy.types.Object, out_glb: Path) -> None:
    """Export GLB with pivot (0,0,0), applied scale (1,1,1), Y-up and PBR textures packed."""
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    _select_only(low)
    low.location = (0.0, 0.0, 0.0)
    low.rotation_euler = (0.0, 0.0, 0.0)
    low.scale = (1.0, 1.0, 1.0)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    kwargs: dict[str, Any] = {
        "filepath": str(out_glb),
        "export_format": "GLB",
        "use_selection": True,
        "export_yup": True,
        "export_apply": True,
        "export_normals": True,
        "export_texcoords": True,
        "export_materials": "EXPORT",
        "export_image_format": "AUTO",
        "export_cameras": False,
        "export_lights": False,
    }
    try:
        bpy.ops.export_scene.gltf(**kwargs)
    except TypeError:
        bpy.ops.export_scene.gltf(
            filepath=str(out_glb), export_format="GLB",
            use_selection=True, export_yup=True, export_apply=True,
        )


def _export_fbx(low: bpy.types.Object, out_fbx: Path) -> None:
    """Export optional FBX with path_mode='COPY' and embedded textures (Unity/Unreal)."""
    out_fbx.parent.mkdir(parents=True, exist_ok=True)
    _select_only(low)
    try:
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
    except Exception:
        pass
    kwargs: dict[str, Any] = {
        "filepath": str(out_fbx),
        "use_selection": True,
        "path_mode": "COPY",
        "embed_textures": True,
        "apply_scale_options": "FBX_SCALE_ALL",
        "object_types": {"MESH"},
        "use_mesh_modifiers": True,
    }
    try:
        bpy.ops.export_scene.fbx(**kwargs)
    except TypeError:
        bpy.ops.export_scene.fbx(
            filepath=str(out_fbx), use_selection=True,
            path_mode="COPY", embed_textures=True,
        )


def main() -> None:
    args = parse_args(list(sys.argv))
    if not args.projected_blend and not args.low_poly:
        raise RuntimeError("Provide --projected-blend or --low-poly.")
    if args.projected_blend:
        low, uv_name = _load_projected_blend(Path(args.projected_blend))
    else:
        low, uv_name = _load_low_poly_mesh(Path(args.low_poly))
    _normalize_low_poly(low, float(args.height_m))

    high: Optional[bpy.types.Object] = None
    if args.high_poly:
        high = _import_mesh_as_object(Path(args.high_poly), "HighPolyMesh")
        _align_high_poly(high, low)

    mat = _build_pbr_material(low, Path(args.albedo), float(args.roughness), uv_name)
    normal_img = _bake_selected_to_active(
        low, high, mat, bake_type="NORMAL", size=int(args.normal_size), samples=1,
        out_png=Path(args.out_normal), cage_extrusion=float(args.cage_extrusion),
        max_ray_distance=float(args.max_ray_distance), margin=int(args.bake_margin),
    )
    _wire_normal_map(mat, normal_img, uv_name)
    ao_img = _bake_selected_to_active(
        low, high, mat, bake_type="AO", size=int(args.ao_size), samples=int(args.ao_samples),
        out_png=Path(args.out_ao), cage_extrusion=float(args.cage_extrusion),
        max_ray_distance=float(args.max_ray_distance), margin=int(args.bake_margin),
    )
    _wire_gltf_occlusion(mat, ao_img)

    if high is not None:
        bpy.data.objects.remove(high, do_unlink=True)
    try:
        bpy.data.orphans_purge(do_recursive=True)
    except Exception:
        pass

    _export_glb(low, Path(args.out))
    if args.out_fbx:
        _export_fbx(low, Path(args.out_fbx))
    if args.keep_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.out).with_suffix(".blend")))
    print("GAME_CREATURE_BAKE_OK " + json.dumps({
        "glb": str(args.out),
        "low_poly_faces": len(low.data.polygons),
        "normal": str(args.out_normal),
        "ao": str(args.out_ao),
        "fbx": str(args.out_fbx) if args.out_fbx else None,
    }))


if __name__ == "__main__":
    main()
