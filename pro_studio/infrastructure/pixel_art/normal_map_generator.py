"""CPU-only 2D tangent-space normal map generator for Godot/Unity pixel art sprites.

Strictly 2D (`Pillow` + `NumPy`): combines a smooth silhouette bevel distance field
with interior perceptual luminance relief, computes per-frame Sobel gradients so
spritesheet cells never bleed across frame boundaries, and preserves strict binary
alpha (`{0, 255}` with zeroed transparent RGB).
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_fx import NormalMapConfig

_DIAG_STEP: float = float(np.sqrt(2.0))


def _silhouette_bevel_height(opaque: np.ndarray) -> np.ndarray:
    """Compute a smooth dome-like bevel heightfield in [0, 1] inside an opaque mask."""
    h, w = opaque.shape
    bevel_radius = max(2, min(10, min(h, w) // 4))
    dist = np.where(opaque, float(bevel_radius + 1), 0.0).astype(np.float32)

    for _ in range(bevel_radius):
        padded = np.pad(dist, 1, mode="constant", constant_values=0.0)
        orth = np.minimum(
            np.minimum(padded[:-2, 1:-1], padded[2:, 1:-1]),
            np.minimum(padded[1:-1, :-2], padded[1:-1, 2:]),
        ) + 1.0
        diag = np.minimum(
            np.minimum(padded[:-2, :-2], padded[:-2, 2:]),
            np.minimum(padded[2:, :-2], padded[2:, 2:]),
        ) + _DIAG_STEP
        updated = np.minimum(dist, np.minimum(orth, diag))
        dist = np.where(opaque, updated, 0.0)

    normalized = np.clip(dist / float(bevel_radius), 0.0, 1.0)
    return np.where(opaque, np.sin(normalized * (np.pi * 0.5)), 0.0).astype(np.float32)


def _luminance_height(rgb: np.ndarray, opaque: np.ndarray) -> np.ndarray:
    """Compute normalized perceptual luminance in [0, 1] across opaque pixels."""
    luma = (
        rgb[..., 0].astype(np.float32) * 0.299
        + rgb[..., 1].astype(np.float32) * 0.587
        + rgb[..., 2].astype(np.float32) * 0.114
    ) / 255.0
    values = luma[opaque]
    lo = float(values.min())
    hi = float(values.max())
    if hi - lo > 1e-5:
        scaled = (luma - lo) / (hi - lo)
    else:
        scaled = np.full_like(luma, 0.5, dtype=np.float32)
    return np.where(opaque, scaled, 0.0).astype(np.float32)


def _generate_frame_normal(frame_rgba: np.ndarray, config: NormalMapConfig) -> np.ndarray:
    """Generate a single-frame RGBA tangent-space normal map with strict binary alpha."""
    h, w, _ = frame_rgba.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    opaque = frame_rgba[..., 3] >= 128
    if not np.any(opaque):
        return out

    bevel = _silhouette_bevel_height(opaque)
    luma = _luminance_height(frame_rgba[..., :3], opaque)
    w_bevel = float(config.bevel_weight)
    height = np.where(
        opaque,
        w_bevel * bevel + (1.0 - w_bevel) * luma,
        0.0,
    ).astype(np.float32)

    p = np.pad(height, 1, mode="constant", constant_values=0.0)
    gx = (
        (p[0:-2, 2:] + 2.0 * p[1:-1, 2:] + p[2:, 2:])
        - (p[0:-2, :-2] + 2.0 * p[1:-1, :-2] + p[2:, :-2])
    ) / 8.0
    gy = (
        (p[2:, 0:-2] + 2.0 * p[2:, 1:-1] + p[2:, 2:])
        - (p[0:-2, 0:-2] + 2.0 * p[0:-2, 1:-1] + p[0:-2, 2:])
    ) / 8.0

    strength = float(config.strength)
    nx = -gx * strength
    # OpenGL (+Y up, Godot 4 & Unity 2D default): downward image gradient points up (+Y).
    # DirectX (-Y / invert_y=True): flips green channel.
    ny = (-gy if config.invert_y else gy) * strength
    nz = np.ones_like(nx, dtype=np.float32)

    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    r = np.clip(np.rint((nx * 0.5 + 0.5) * 255.0), 0.0, 255.0).astype(np.uint8)
    g = np.clip(np.rint((ny * 0.5 + 0.5) * 255.0), 0.0, 255.0).astype(np.uint8)
    b = np.clip(np.rint((nz * 0.5 + 0.5) * 255.0), 0.0, 255.0).astype(np.uint8)

    out[..., 0] = np.where(opaque, r, 0)
    out[..., 1] = np.where(opaque, g, 0)
    out[..., 2] = np.where(opaque, b, 0)
    out[..., 3] = np.where(opaque, 255, 0)
    return out


class NormalMapGenerator:
    """Implements Pro's ``NormalMapGeneratorPort`` using pure Pillow + NumPy on CPU."""

    def generate(
        self,
        image: Image.Image,
        config: NormalMapConfig,
        *,
        frame_width: Optional[int] = None,
        frame_height: Optional[int] = None,
    ) -> Image.Image:
        if not isinstance(image, Image.Image):
            raise ProValidationError("NormalMapGenerator requires a PIL Image.")
        if not isinstance(config, NormalMapConfig):
            raise ProValidationError("NormalMapGenerator requires a NormalMapConfig.")

        rgba = image.convert("RGBA")
        arr = np.asarray(rgba, dtype=np.uint8)
        height, width, _ = arr.shape

        if frame_width is None and frame_height is None:
            result = _generate_frame_normal(arr, config)
            return Image.fromarray(result, mode="RGBA")

        fw = int(frame_width if frame_width is not None else width)
        fh = int(frame_height if frame_height is not None else height)
        if fw <= 0 or fh <= 0 or width % fw != 0 or height % fh != 0:
            raise ProValidationError(
                f"Frame dimensions {fw}x{fh} must evenly divide image size {width}x{height}."
            )

        out = np.zeros_like(arr)
        for row_y in range(0, height, fh):
            for col_x in range(0, width, fw):
                tile = arr[row_y : row_y + fh, col_x : col_x + fw]
                out[row_y : row_y + fh, col_x : col_x + fw] = _generate_frame_normal(tile, config)
        return Image.fromarray(out, mode="RGBA")


__all__ = ["NormalMapGenerator"]
