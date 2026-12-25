"""CPU-only indexed palette recolorer (Skins 2D) for clean pixel art sprites.

Strictly 2D (`Pillow` + `NumPy`): extracts the exact unique opaque RGB palette,
builds a deterministic index-to-color lookup table (preset ramp and/or explicit
per-color swaps), and recolors both `sprite_base.png` and `spritesheet.png`
preserving exact dimensions and strict binary alpha (`{0, 255}` with zeroed
transparent RGB).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_fx import PaletteRecolorSpec, rgb_to_hex

_PURE_BLACK: tuple[int, int, int] = (0, 0, 0)


def _luminance_sort_key(color: tuple[int, int, int]) -> tuple[int, int, int, int]:
    return (color[0] * 299 + color[1] * 587 + color[2] * 114, color[0], color[1], color[2])


def extract_indexed_palette(image: Image.Image) -> tuple[tuple[int, int, int], ...]:
    """Return unique opaque RGB colors sorted deterministically from darkest to lightest."""
    if not isinstance(image, Image.Image):
        raise ProValidationError("Palette extraction requires a PIL Image.")
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    opaque = arr[..., 3] >= 128
    if not np.any(opaque):
        return ()
    rgb = arr[opaque, :3]
    packed = (
        (rgb[:, 0].astype(np.int32) << 16)
        | (rgb[:, 1].astype(np.int32) << 8)
        | rgb[:, 2].astype(np.int32)
    )
    unique_packed = np.unique(packed)
    colors = [
        (int((key >> 16) & 0xFF), int((key >> 8) & 0xFF), int(key & 0xFF))
        for key in unique_packed
    ]
    colors.sort(key=_luminance_sort_key)
    return tuple(colors)


def build_indexed_color_mapping(
    source_colors: tuple[tuple[int, int, int], ...],
    spec: PaletteRecolorSpec,
) -> dict[tuple[int, int, int], tuple[int, int, int]]:
    """Build a deterministic RGB->RGB lookup mapping for preset and/or explicit swaps."""
    if not source_colors:
        raise ProValidationError("Sprite contains no opaque pixels to recolor.")
    if not isinstance(spec, PaletteRecolorSpec):
        raise ProValidationError("Palette recoloring requires a PaletteRecolorSpec.")

    mapping: dict[tuple[int, int, int], tuple[int, int, int]] = {
        color: color for color in source_colors
    }

    target_palette = spec.resolved_preset_palette
    if target_palette is not None:
        sorted_target = sorted(target_palette.colors, key=_luminance_sort_key)
        keep_black = (
            spec.preserve_outline
            and _PURE_BLACK in source_colors
            and len(source_colors) > 1
        )
        mappable = [c for c in source_colors if not (keep_black and c == _PURE_BLACK)]
        t_count = len(sorted_target)
        m_count = len(mappable)
        if m_count == 1:
            mapping[mappable[0]] = sorted_target[t_count // 2]
        elif m_count > 1:
            for idx, src_color in enumerate(mappable):
                target_idx = int(round(idx * (t_count - 1) / (m_count - 1)))
                mapping[src_color] = sorted_target[target_idx]

    for src_rgb, dst_rgb in spec.color_map:
        mapping[src_rgb] = dst_rgb

    return mapping


def apply_indexed_color_mapping(
    image: Image.Image,
    mapping: dict[tuple[int, int, int], tuple[int, int, int]],
) -> Image.Image:
    """Recolor an RGBA image via exact RGB lookup, preserving size and binary alpha."""
    if not isinstance(image, Image.Image):
        raise ProValidationError("apply_indexed_color_mapping requires a PIL Image.")
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    out = np.zeros_like(arr)
    opaque = arr[..., 3] >= 128
    if not np.any(opaque):
        return Image.fromarray(out, mode="RGBA")

    out[opaque, :3] = arr[opaque, :3]
    out[opaque, 3] = 255

    if not mapping:
        return Image.fromarray(out, mode="RGBA")

    src_keys_list = sorted(
        ((r << 16) | (g << 8) | b, dst) for (r, g, b), dst in mapping.items()
    )
    src_keys = np.array([entry[0] for entry in src_keys_list], dtype=np.int32)
    dst_rgb = np.array([entry[1] for entry in src_keys_list], dtype=np.uint8)

    opaque_rgb = arr[opaque, :3]
    pixel_keys = (
        (opaque_rgb[:, 0].astype(np.int32) << 16)
        | (opaque_rgb[:, 1].astype(np.int32) << 8)
        | opaque_rgb[:, 2].astype(np.int32)
    )
    positions = np.searchsorted(src_keys, pixel_keys)
    valid = positions < src_keys.size
    matched = np.zeros_like(valid)
    matched[valid] = src_keys[positions[valid]] == pixel_keys[valid]

    recolored_rgb = opaque_rgb.copy()
    recolored_rgb[matched] = dst_rgb[positions[matched]]
    out[opaque, :3] = recolored_rgb
    return Image.fromarray(out, mode="RGBA")


@dataclass(frozen=True)
class RecoloredSpriteResult:
    """In-memory outputs of an indexed palette skin recolor operation."""

    base_image: Image.Image
    spritesheet_image: Image.Image
    source_palette: tuple[str, ...]
    target_palette: tuple[str, ...]
    applied_map: dict[str, str]


class PaletteRecolorer:
    """Implements Pro's ``PaletteRecolorerPort`` using pure Pillow + NumPy on CPU."""

    def extract_palette(self, image: Image.Image) -> tuple[tuple[int, int, int], ...]:
        return extract_indexed_palette(image)

    def recolor(
        self,
        *,
        base_image: Image.Image,
        spritesheet_image: Image.Image,
        spec: PaletteRecolorSpec,
    ) -> RecoloredSpriteResult:
        if not isinstance(base_image, Image.Image) or not isinstance(spritesheet_image, Image.Image):
            raise ProValidationError("PaletteRecolorer requires PIL Images for base and spritesheet.")
        if not isinstance(spec, PaletteRecolorSpec):
            raise ProValidationError("PaletteRecolorer requires a PaletteRecolorSpec.")

        base_colors = extract_indexed_palette(base_image)
        if not base_colors:
            raise ProValidationError("Base sprite contains no opaque pixels to recolor.")
        sheet_colors = extract_indexed_palette(spritesheet_image)
        combined_source = tuple(
            sorted(set(base_colors) | set(sheet_colors), key=_luminance_sort_key)
        )

        mapping = build_indexed_color_mapping(combined_source, spec)
        recolored_base = apply_indexed_color_mapping(base_image, mapping)
        recolored_sheet = apply_indexed_color_mapping(spritesheet_image, mapping)

        source_hex = tuple(rgb_to_hex(color) for color in base_colors)
        target_colors = extract_indexed_palette(recolored_base)
        target_hex = tuple(rgb_to_hex(color) for color in target_colors)
        applied_hex_map = {
            rgb_to_hex(src): rgb_to_hex(mapping[src]) for src in combined_source
        }

        return RecoloredSpriteResult(
            base_image=recolored_base,
            spritesheet_image=recolored_sheet,
            source_palette=source_hex,
            target_palette=target_hex,
            applied_map=applied_hex_map,
        )


__all__ = [
    "PaletteRecolorer",
    "RecoloredSpriteResult",
    "apply_indexed_color_mapping",
    "build_indexed_color_mapping",
    "extract_indexed_palette",
]
