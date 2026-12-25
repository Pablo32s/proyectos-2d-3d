"""RGB Color ID team-color baker (pure NumPy) and glTF-safe Blender material builder.

NumPy baking helpers import zero Blender modules so they can be unit-tested on CPU.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import numpy as np

from pro_studio.domain.humanoid_vos import (
    DEFAULT_ACCENT_HEX,
    DEFAULT_PRIMARY_HEX,
    DEFAULT_SECONDARY_HEX,
    hex_to_rgb_tuple,
)


def hex_to_rgb_unit(hex_color: str) -> tuple[float, float, float]:
    """Convert ``#RRGGBB`` to float RGB channels in ``[0.0, 1.0]``."""
    r, g, b = hex_to_rgb_tuple(hex_color)
    return (r / 255.0, g / 255.0, b / 255.0)


def bake_team_colors_array(
    albedo_neutral: np.ndarray,
    color_mask: np.ndarray,
    *,
    primary_hex: str = DEFAULT_PRIMARY_HEX,
    secondary_hex: str = DEFAULT_SECONDARY_HEX,
    accent_hex: str = DEFAULT_ACCENT_HEX,
) -> np.ndarray:
    """Combine grayscale/neutral albedo (folds + AO) with RGB Color ID mask in NumPy.

    Mask channels:
      - ``R`` -> ``primary_hex``
      - ``G`` -> ``secondary_hex``
      - ``B`` -> ``accent_hex``
    Pixels where ``R=G=B=0`` keep their neutral albedo untouched.
    """
    albedo = np.asarray(albedo_neutral, dtype=np.float32)
    mask = np.asarray(color_mask, dtype=np.float32)
    if albedo.ndim != 3 or albedo.shape[2] < 3:
        raise ValueError("albedo_neutral must have shape (H, W, 3) or (H, W, 4).")
    if mask.ndim != 3 or mask.shape[2] < 3:
        raise ValueError("color_mask must have shape (H, W, 3) or (H, W, 4).")
    if albedo.shape[:2] != mask.shape[:2]:
        raise ValueError(
            f"albedo_neutral shape {albedo.shape[:2]} does not match color_mask shape {mask.shape[:2]}."
        )

    albedo_rgb = albedo[:, :, :3] / 255.0
    mask_rgb = np.clip(mask[:, :, :3] / 255.0, 0.0, 1.0)

    r = mask_rgb[:, :, 0:1]
    g = mask_rgb[:, :, 1:2]
    b = mask_rgb[:, :, 2:3]
    channel_sum = r + g + b
    blend_weight = np.clip(channel_sum, 0.0, 1.0)
    denom = np.maximum(channel_sum, 1.0)

    primary = np.array(hex_to_rgb_unit(primary_hex), dtype=np.float32).reshape((1, 1, 3))
    secondary = np.array(hex_to_rgb_unit(secondary_hex), dtype=np.float32).reshape((1, 1, 3))
    accent = np.array(hex_to_rgb_unit(accent_hex), dtype=np.float32).reshape((1, 1, 3))

    weighted_tint = (r * primary + g * secondary + b * accent) / denom
    final_tint = (1.0 - blend_weight) + weighted_tint
    baked = np.clip(albedo_rgb * final_tint * 255.0, 0.0, 255.0).astype(np.uint8)
    return baked


def bake_team_colors_file(
    albedo_path: Path,
    mask_path: Path,
    out_path: Path,
    *,
    primary_hex: str = DEFAULT_PRIMARY_HEX,
    secondary_hex: str = DEFAULT_SECONDARY_HEX,
    accent_hex: str = DEFAULT_ACCENT_HEX,
) -> Path:
    """Load neutral albedo + RGB mask PNGs, bake team colors with NumPy, and write PNG."""
    from PIL import Image

    with Image.open(albedo_path) as albedo_img:
        albedo_rgb = albedo_img.convert("RGB")
        with Image.open(mask_path) as mask_img:
            mask_rgb = mask_img.convert("RGB")
            if mask_rgb.size != albedo_rgb.size:
                mask_rgb = mask_rgb.resize(albedo_rgb.size, Image.Resampling.NEAREST)
            baked_arr = bake_team_colors_array(
                np.asarray(albedo_rgb, dtype=np.uint8),
                np.asarray(mask_rgb, dtype=np.uint8),
                primary_hex=primary_hex,
                secondary_hex=secondary_hex,
                accent_hex=accent_hex,
            )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(baked_arr, mode="RGB").save(out_path, format="PNG")
    return out_path


def _load_packed_blender_image(bpy_module: Any, path: Path, name: str, colorspace: str) -> Any:
    img = bpy_module.data.images.load(str(path), check_existing=False)
    img.name = name
    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    img.pack()
    return img


def _bake_in_blender_without_pil(
    bpy_module: Any,
    albedo_path: Path,
    mask_path: Path,
    out_path: Path,
    *,
    primary_hex: str,
    secondary_hex: str,
    accent_hex: str,
) -> Path:
    """Fallback NumPy baker using Blender's built-in image API when Pillow isn't installed in Blender Python."""
    a_img = bpy_module.data.images.load(str(albedo_path), check_existing=False)
    m_img = bpy_module.data.images.load(str(mask_path), check_existing=False)
    try:
        w, h = a_img.size
        a_buf = np.empty(w * h * 4, dtype=np.float32)
        a_img.pixels.foreach_get(a_buf)
        a_arr = np.clip(a_buf.reshape((h, w, 4))[:, :, :3] * 255.0, 0.0, 255.0).astype(np.uint8)

        mw, mh = m_img.size
        if (mw, mh) != (w, h):
            m_img.scale(w, h)
        m_buf = np.empty(w * h * 4, dtype=np.float32)
        m_img.pixels.foreach_get(m_buf)
        m_arr = np.clip(m_buf.reshape((h, w, 4))[:, :, :3] * 255.0, 0.0, 255.0).astype(np.uint8)

        baked_rgb = bake_team_colors_array(
            a_arr,
            m_arr,
            primary_hex=primary_hex,
            secondary_hex=secondary_hex,
            accent_hex=accent_hex,
        )
        rgba = np.ones((h, w, 4), dtype=np.float32)
        rgba[:, :, :3] = baked_rgb.astype(np.float32) / 255.0

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_img = bpy_module.data.images.new(name=out_path.stem, width=w, height=h, alpha=False)
        try:
            out_img.pixels.foreach_set(rgba.ravel())
            out_img.filepath_raw = str(out_path)
            out_img.file_format = "PNG"
            out_img.save()
        finally:
            bpy_module.data.images.remove(out_img)
    finally:
        bpy_module.data.images.remove(a_img)
        bpy_module.data.images.remove(m_img)
    return out_path


def apply_garment_material(
    obj: Any,
    *,
    piece_id: str,
    albedo_neutral_path: Path,
    color_mask_path: Path,
    team_colors: Mapping[str, Any],
    roughness: float,
    work_dir: Path,
) -> None:
    """Assign a glTF-safe Principled BSDF material with baked colors or packed RGB Color ID mask."""
    import bpy

    primary_hex = str(team_colors.get("primary_hex", DEFAULT_PRIMARY_HEX))
    secondary_hex = str(team_colors.get("secondary_hex", DEFAULT_SECONDARY_HEX))
    accent_hex = str(team_colors.get("accent_hex", DEFAULT_ACCENT_HEX))
    bake_colors = bool(team_colors.get("bake_team_colors", False))

    mat = bpy.data.materials.new(name=f"Mat_{piece_id}")
    if not getattr(mat, "use_nodes", True):
        mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out_node = nodes.new(type="ShaderNodeOutputMaterial")
    out_node.location = (300, 0)
    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    bsdf.location = (0, 0)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    if bake_colors:
        baked_path = work_dir / f"{piece_id}_baked_albedo.png"
        try:
            bake_team_colors_file(
                albedo_neutral_path,
                color_mask_path,
                baked_path,
                primary_hex=primary_hex,
                secondary_hex=secondary_hex,
                accent_hex=accent_hex,
            )
        except ImportError:
            _bake_in_blender_without_pil(
                bpy,
                albedo_neutral_path,
                color_mask_path,
                baked_path,
                primary_hex=primary_hex,
                secondary_hex=secondary_hex,
                accent_hex=accent_hex,
            )
        albedo_img = _load_packed_blender_image(bpy, baked_path, f"{piece_id}_AlbedoBaked", "sRGB")
        tex_albedo = nodes.new(type="ShaderNodeTexImage")
        tex_albedo.location = (-320, 0)
        tex_albedo.image = albedo_img
        links.new(tex_albedo.outputs["Color"], bsdf.inputs["Base Color"])
        mat["bake_team_colors"] = True
    else:
        albedo_img = _load_packed_blender_image(
            bpy, albedo_neutral_path, f"{piece_id}_AlbedoNeutral", "sRGB"
        )
        tex_albedo = nodes.new(type="ShaderNodeTexImage")
        tex_albedo.location = (-320, 120)
        tex_albedo.image = albedo_img
        links.new(tex_albedo.outputs["Color"], bsdf.inputs["Base Color"])

        # Pack intact RGB Color ID mask into the material graph (exported via export_unused_images=True)
        # while keeping Principled BSDF 100% glTF-clean (zero unsupported shader nodes).
        mask_img = _load_packed_blender_image(
            bpy, color_mask_path, f"{piece_id}_ColorIDMask", "Non-Color"
        )
        tex_mask = nodes.new(type="ShaderNodeTexImage")
        tex_mask.name = "ColorIDMask"
        tex_mask.label = "ColorIDMask"
        tex_mask.location = (-320, -180)
        tex_mask.image = mask_img
        mat["bake_team_colors"] = False
        mat["color_id_mask_image"] = mask_img.name

    mat["team_primary_hex"] = primary_hex
    mat["team_secondary_hex"] = secondary_hex
    mat["team_accent_hex"] = accent_hex

    obj.data.materials.clear()
    obj.data.materials.append(mat)


__all__ = [
    "apply_garment_material",
    "bake_team_colors_array",
    "bake_team_colors_file",
    "hex_to_rgb_unit",
]
