"""Bloque A pixel cleaner: binary alpha, crop, pixel snapping, palette quantization, outline.

Pure Pillow + NumPy implementation with no 3D or GPU dependency.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art import (
    AssetCategory,
    DitheringMode,
    PalettePreset,
    PixelArtConfig,
    SpriteResolution,
)
from pro_studio.domain.pixel_art_palettes import Palette

BAYER_4X4: tuple[tuple[int, ...], ...] = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)
_NEAREST_CHUNK = 4096


def _as_rgba_array(image: Image.Image) -> np.ndarray:
    if not isinstance(image, Image.Image):
        raise ProValidationError("Pixel Art cleaner expects a PIL Image.")
    return np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()


def binarize_alpha(image: Image.Image, threshold: int = 128) -> Image.Image:
    """Force strict binary alpha (0 or 255) using ``alpha >= threshold`` as opaque."""
    arr = _as_rgba_array(image)
    mask = arr[..., 3] >= int(threshold)
    if not np.any(mask):
        raise ProValidationError("Image contains no opaque foreground pixels after alpha thresholding.")
    arr[~mask] = 0
    arr[mask, 3] = 255
    return Image.fromarray(arr, mode="RGBA")


def autocrop_sprite(image: Image.Image) -> Image.Image:
    """Crop to the tight bounding box of opaque pixels."""
    arr = _as_rgba_array(image)
    opaque = arr[..., 3] > 0
    if not np.any(opaque):
        raise ProValidationError("Image contains no opaque foreground pixels to crop.")
    ys, xs = np.where(opaque)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    return Image.fromarray(arr[y0:y1, x0:x1].copy(), mode="RGBA")


def _nearest_palette_indices(pixels: np.ndarray, palette: np.ndarray) -> np.ndarray:
    """Vectorized nearest-color lookup (squared RGB distance) in bounded chunks."""
    count = pixels.shape[0]
    result = np.empty(count, dtype=np.int32)
    for start in range(0, count, _NEAREST_CHUNK):
        chunk = pixels[start : start + _NEAREST_CHUNK]
        diff = chunk[:, None, :] - palette[None, :, :]
        dist = np.sum(diff * diff, axis=2)
        result[start : start + _NEAREST_CHUNK] = np.argmin(dist, axis=1)
    return result


def _dominant_resize(arr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Grid-snapping resize without blur: block-majority alpha + dominant color."""
    h, w = arr.shape[:2]
    if (w, h) == (target_w, target_h):
        return arr.copy()
    if target_w >= w and target_h >= h:
        # Nearest-neighbor upscaling keeps crisp pixel blocks.
        x_idx = np.minimum(w - 1, np.arange(target_w) * w // target_w)
        y_idx = np.minimum(h - 1, np.arange(target_h) * h // target_h)
        return arr[y_idx][:, x_idx].copy()

    out = np.zeros((target_h, target_w, 4), dtype=np.uint8)
    for ty in range(target_h):
        sy0 = (ty * h) // target_h
        sy1 = max(sy0 + 1, ((ty + 1) * h) // target_h)
        sy1 = min(h, sy1)
        for tx in range(target_w):
            sx0 = (tx * w) // target_w
            sx1 = max(sx0 + 1, ((tx + 1) * w) // target_w)
            sx1 = min(w, sx1)
            block = arr[sy0:sy1, sx0:sx1]
            a = block[..., 3] > 0
            opaque_count = int(a.sum())
            if opaque_count == 0 or opaque_count * 2 < a.size:
                continue
            rgb = block[..., :3][a]
            first = rgb[0]
            if np.all(rgb == first):
                color = first
            else:
                colors, counts = np.unique(rgb, axis=0, return_counts=True)
                color = colors[int(np.argmax(counts))]
            out[ty, tx, :3] = color
            out[ty, tx, 3] = 255
    return out


def normalize_canvas(
    sprite: Image.Image,
    resolution: SpriteResolution,
    category: AssetCategory,
    *,
    outline_enabled: bool = False,
) -> Image.Image:
    """Scale the cropped sprite onto the exact NxN canvas with pivot-aware placement."""
    if not isinstance(resolution, SpriteResolution):
        resolution = SpriteResolution.parse(resolution)
    if not isinstance(category, AssetCategory):
        category = AssetCategory.parse(category)
    arr = _as_rgba_array(sprite)
    h, w = arr.shape[:2]
    n = int(resolution.value)
    if category.is_character:
        top_margin = 3 if outline_enabled else 2
        bottom_margin = 1 if outline_enabled else 0
        side_margin = 3 if outline_enabled else 2
        max_w = max(1, n - 2 * side_margin)
        max_h = max(1, n - top_margin - bottom_margin)
    else:
        margin = 1
        max_w = max(1, n - 2 * margin)
        max_h = max(1, n - 2 * margin)

    scale = min(max_w / float(w), max_h / float(h))
    tw = max(1, min(max_w, int(round(w * scale))))
    th = max(1, min(max_h, int(round(h * scale))))
    resized = _dominant_resize(arr, tw, th)

    canvas = np.zeros((n, n, 4), dtype=np.uint8)
    x0 = (n - tw) // 2
    if category.is_character:
        y0 = n - bottom_margin - th
    else:
        y0 = (n - th) // 2
    x0 = max(0, min(n - tw, x0))
    y0 = max(0, min(n - th, y0))
    canvas[y0 : y0 + th, x0 : x0 + tw] = resized
    canvas[canvas[..., 3] == 0] = 0
    return Image.fromarray(canvas, mode="RGBA")


def _extract_palette(
    opaque_rgb: np.ndarray,
    limit: int,
    preset: Optional[Palette],
) -> list[tuple[int, int, int]]:
    if preset is not None:
        return list(preset.colors)
    unique = np.unique(opaque_rgb.reshape(-1, 3), axis=0)
    if len(unique) <= limit:
        return [tuple(int(channel) for channel in color) for color in unique]

    strip = Image.fromarray(opaque_rgb.reshape(1, -1, 3), mode="RGB")
    quantized = strip.quantize(
        colors=limit,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )
    raw_palette = quantized.getpalette() or []
    counts = quantized.getcolors(maxcolors=256) or []
    used_indices = sorted({index for _, index in counts})
    palette: list[tuple[int, int, int]] = []
    for index in used_indices:
        base = index * 3
        if base + 2 < len(raw_palette):
            entry = (
                int(raw_palette[base]),
                int(raw_palette[base + 1]),
                int(raw_palette[base + 2]),
            )
            if entry not in palette:
                palette.append(entry)
        if len(palette) >= limit:
            break
    if not palette:
        palette = [tuple(int(channel) for channel in color) for color in unique[:limit]]
    return palette


def _quantize_pixels(
    arr: np.ndarray,
    palette: list[tuple[int, int, int]],
    dithering: DitheringMode,
) -> np.ndarray:
    n = arr.shape[0]
    opaque = arr[..., 3] == 255
    if not np.any(opaque):
        return arr
    pal_int = np.asarray(palette, dtype=np.int32)
    out = arr.copy()

    if dithering is DitheringMode.NONE:
        pixels = arr[opaque, :3].astype(np.int32)
        indices = _nearest_palette_indices(pixels, pal_int)
        out[opaque, :3] = pal_int[indices].astype(np.uint8)
        return out

    if dithering is DitheringMode.BAYER:
        matrix = np.asarray(BAYER_4X4, dtype=np.float32)
        tile = (matrix / 16.0 - 0.5) * 32.0
        reps = int(np.ceil(n / 4.0))
        tiled = np.tile(tile, (reps, reps))[:n, :n]
        adjusted = np.clip(
            arr[..., :3].astype(np.float32) + tiled[..., None],
            0.0,
            255.0,
        )
        pixels = np.rint(adjusted[opaque]).astype(np.int32)
        indices = _nearest_palette_indices(pixels, pal_int)
        out[opaque, :3] = pal_int[indices].astype(np.uint8)
        return out

    # Floyd-Steinberg error diffusion over opaque pixels only.
    pal_float = np.asarray(palette, dtype=np.float32)
    work = arr[..., :3].astype(np.float32).copy()
    kernel = ((1, 0, 7.0 / 16.0), (-1, 1, 3.0 / 16.0), (0, 1, 5.0 / 16.0), (1, 1, 1.0 / 16.0))
    for y in range(n):
        for x in range(n):
            if not opaque[y, x]:
                continue
            old = work[y, x]
            diff = pal_float - old
            idx = int(np.argmin(np.sum(diff * diff, axis=1)))
            new = pal_float[idx]
            out[y, x, :3] = new.astype(np.uint8)
            error = old - new
            for dx, dy, weight in kernel:
                nx, ny = x + dx, y + dy
                if 0 <= nx < n and 0 <= ny < n and opaque[ny, nx]:
                    work[ny, nx] = np.clip(work[ny, nx] + error * weight, 0.0, 255.0)
    return out


def _apply_outline(
    arr: np.ndarray,
    palette: list[tuple[int, int, int]],
    *,
    darkest: bool,
) -> np.ndarray:
    opaque = arr[..., 3] == 255
    if not np.any(opaque):
        return arr
    if darkest and palette:
        rgb = np.asarray(palette, dtype=np.int32)
        luminance = rgb[:, 0] * 299 + rgb[:, 1] * 587 + rgb[:, 2] * 114
        chosen = rgb[int(np.argmin(luminance))]
        outline_color = (int(chosen[0]), int(chosen[1]), int(chosen[2]))
    else:
        outline_color = (0, 0, 0)

    neighbor = np.zeros_like(opaque)
    neighbor[1:, :] |= opaque[:-1, :]
    neighbor[:-1, :] |= opaque[1:, :]
    neighbor[:, 1:] |= opaque[:, :-1]
    neighbor[:, :-1] |= opaque[:, 1:]
    ring = neighbor & ~opaque

    out = arr.copy()
    out[ring, :3] = outline_color
    out[ring, 3] = 255
    out[out[..., 3] == 0] = 0
    return out


class PixelCleaner:
    """Implements Pro's ``PixelArtCleanerPort`` (Bloque A: pixelado real)."""

    def clean(self, image: Image.Image, config: PixelArtConfig) -> Image.Image:
        if not isinstance(config, PixelArtConfig):
            raise ProValidationError("PixelCleaner requires a PixelArtConfig.")
        arr = _as_rgba_array(image)
        mask = arr[..., 3] >= int(config.alpha_threshold)
        if not np.any(mask):
            raise ProValidationError(
                "Image contains no opaque foreground pixels after alpha thresholding."
            )
        arr[~mask] = 0
        arr[mask, 3] = 255

        ys, xs = np.where(mask)
        cropped = arr[int(ys.min()) : int(ys.max()) + 1, int(xs.min()) : int(xs.max()) + 1].copy()
        canvas = normalize_canvas(
            Image.fromarray(cropped, mode="RGBA"),
            config.resolution,
            config.category,
            outline_enabled=config.outline_enabled,
        )
        carr = np.asarray(canvas, dtype=np.uint8).copy()
        opaque = carr[..., 3] == 255
        preset = config.resolved_palette
        limit = preset.size if preset is not None else int(config.colors)
        palette = _extract_palette(carr[opaque, :3], limit, preset)
        carr = _quantize_pixels(carr, palette, config.dithering)
        if config.outline_enabled:
            carr = _apply_outline(carr, palette, darkest=config.outline_darkest)
        carr[carr[..., 3] == 0] = 0
        return Image.fromarray(carr, mode="RGBA")


__all__ = [
    "PixelCleaner",
    "autocrop_sprite",
    "binarize_alpha",
    "normalize_canvas",
]
